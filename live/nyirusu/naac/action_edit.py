"""Edit a private copy of one active MMD action. All angles are local."""
from bisect import bisect_left,bisect_right
import hashlib
from pathlib import Path
import bpy
import numpy as np
from mathutils import Quaternion,Vector,Euler
from .mmd_surface import pmx_name
from .kinematics import control,norm,location_delta
from .bridge import load, PROTOCOL

EDITABLE = {"Shoulder", "Arm", "Fore", "Hand", "Thigh", "Shin", "Foot", "IK"}


def repair_range(end, start=None, stop=None):
    """Inclusive integer frames. A missing pair denotes the complete motion."""
    if start is None and stop is None:
        start, stop = 1, end
    if any(type(i) is not int for i in (start, stop, end)):
        raise ValueError('请同时指定整数起始帧和结束帧')
    if start < 1:
        raise ValueError('起始帧须 ≥ 1，F0 为参考姿态')
    if stop < start:
        raise ValueError('结束帧不能早于起始帧')
    if stop > end:
        raise ValueError(f'结束帧不能超过场景末帧 F{end}')
    return start, stop


def bounds(info):
    mode = info.get('range_mode')
    if mode not in ('FULL', 'CUSTOM') or info.get('repair_start') is None or info.get('repair_end') is None:
        raise ValueError('修正范围记录不完整')
    pair = repair_range(info['end'], info['repair_start'], info['repair_end'])
    if mode == 'FULL' and pair != (1, info['end']):
        raise ValueError('完整动作与指定修正范围不一致')
    return pair


def load_repair(folder):
    info = load(Path(folder)/'Action.json')
    if info.get('protocol') != PROTOCOL:
        raise ValueError(f'报告协议不匹配，需要协议 {PROTOCOL}')
    if not all(info.get(k) for k in ('slot','source_hash','source_style','preview_hash','preview_style','preview')):
        raise ValueError('报告缺少已复查的修复动作或完整指纹')
    bounds(info)
    return info


def active_slot(rig):
    slot = rig.animation_data.action_slot
    if slot is None:
        raise ValueError('请先选择活动动作槽')
    return slot.identifier


def channelbag(action,identifier):
    if len(action.layers)!=1 or len(action.layers[0].strips)!=1:
        raise ValueError('请使用单层动作')
    slot=next((s for s in action.slots if s.identifier==identifier),None)
    if slot is None: raise ValueError('找不到原动作槽')
    bag=action.layers[0].strips[0].channelbag(slot)
    if bag is None: raise ValueError('动作槽没有曲线')
    return bag


def fingerprint(action,identifier):
    h=hashlib.sha256()
    for c in channelbag(action,identifier).fcurves:
        h.update(f"{c.data_path}/{c.array_index}".encode())
        for field in ('co','handle_left','handle_right'):
            x=np.empty(2*len(c.keyframe_points),'f4')
            c.keyframe_points.foreach_get(field,x)
            h.update(x.tobytes())
    return h.hexdigest()


def _curve_style(h, curve):
    """Include how Blender evaluates the keys, independent of their coordinates."""
    points=curve.keyframe_points
    h.update(f'{curve.data_path}/{curve.array_index}/{len(points)}/{curve.extrapolation}/{curve.auto_smoothing}'.encode())
    for names,dt in ((('interpolation','handle_left_type','handle_right_type','easing','type'),'i4'),
                     (('back','amplitude','period'),'f4')):
        values=np.empty(len(points),dt)
        for field in names:
            points.foreach_get(field,values)
            h.update(values)


def style_hash(action,slot):
    h=hashlib.sha256()
    for curve in channelbag(action,slot).fcurves:
        _curve_style(h,curve)
    return h.hexdigest()


def guard_style(action, info, key):
    if style_hash(action,info['slot'])!=info[key]:
        raise ValueError(f'{action.name} 的插值或手柄类型与复查记录不一致')


def bind(rig,act,identifier):
    ad=rig.animation_data
    ad.action=act
    ad.action_slot=next(slot for slot in act.slots if slot.identifier==identifier)


def reference_timing(rig, action, identifier):
    """A few original key times distinguish import padding from a retimed VMD."""
    bag=channelbag(action,identifier)
    result={}
    for pb in rig.pose.bones:
        role=control(pmx_name(pb))
        if not role or 'Digit' in role:
            continue
        prop='location' if role.endswith('IK') else (
            'rotation_quaternion' if pb.rotation_mode=='QUATERNION' else 'rotation_euler')
        curve=bag.fcurves.find(pb.path_from_id(prop),index=0)
        if curve is None or len(curve.keyframe_points)<2:
            continue
        pts=curve.keyframe_points
        result[role]=[len(pts),pts[0].co.x,pts[1].co.x,pts[-1].co.x]
    return result


def describe(rig,action,identifier,end):
    bag=channelbag(action,identifier)
    controls,skipped={},{}
    bones={}
    for pb in rig.pose.bones:
        role=control(pmx_name(pb))
        if role and role[1:] in EDITABLE:
            bones.setdefault(role,[]).append(pb)
    ik=set()
    for pb in rig.pose.bones:
        for c in pb.constraints:
            if c.type!='IK' or not c.influence or c.mute: continue
            node=pb if c.use_tail else pb.parent
            for _ in range(c.chain_count or len(rig.pose.bones)):
                if node is None: break
                ik.add(node.name)
                node=node.parent
    targets={c.subtarget for b in rig.pose.bones for c in b.constraints if c.type=='IK'
             and c.target==rig and not c.mute and c.influence>0}
    for key,choices in bones.items():
        pb=choices[0]
        loc=key.endswith('IK')
        mode=pb.rotation_mode
        prop='location' if loc else ('rotation_quaternion' if mode=='QUATERNION' else 'rotation_euler')
        path=pb.path_from_id(prop)
        count=4 if prop=='rotation_quaternion' else 3
        fc=[bag.fcurves.find(path,index=i) for i in range(count)]
        message=None
        if len(choices)>1: message='主骨映射不唯一'
        elif pb.name in ik: message='IK 驱动骨'
        elif loc and pb.name not in targets: message='未启用足 IK'
        elif not loc and mode=='AXIS_ANGLE': message='轴角曲线'
        elif any(pb.lock_location if loc else pb.lock_rotation): message='骨骼通道锁定'
        elif any(d.data_path==path for d in rig.animation_data.drivers): message='驱动器控制'
        elif any(f is None or not len(f.keyframe_points) for f in fc): message='缺少完整的动作通道'
        elif any(f.lock or f.mute or len(f.modifiers) or (f.group and (f.group.lock or f.group.mute)) for f in fc):
            message='曲线锁定、静音或含修改器'
        elif any(abs(p.co.x-round(p.co.x))>1.e-5 for f in fc for p in f.keyframe_points):
            message='含非整数关键帧'
        elif any(p.co.x<0 or p.co.x>end for f in fc for p in f.keyframe_points):
            message='关键帧超出扫描范围'
        if message:
            skipped[key]=message
            continue
        controls[key]=dict(name=pb.name,mode=mode,path=path,count=count,location=loc)
    return controls,skipped


def _values(spec,curves,vectors,data,role):
    count=len(vectors)
    raw=np.array([[c.evaluate(float(t)) for c in curves] for t in range(count)])
    if spec['location']:
        delta=location_delta(data,role,vectors) if data is not None else vectors
        return raw,raw+delta
    target=raw.copy()
    for t in np.flatnonzero(norm(vectors)>1.e-7):
        angle=float(norm(vectors[t]))
        delta=Quaternion(Vector(vectors[t]/angle),angle)
        if spec['mode']=='QUATERNION':
            q=Quaternion(raw[t])
            if q.magnitude<1.e-6: raise ValueError('零长度四元数 '+spec['name'])
            target[t]=(q@delta)[:]
        else:
            ea=Euler(raw[t],spec['mode'])
            target[t]=(ea.to_quaternion()@delta).to_euler(spec['mode'],ea)[:]
    return raw,target

def _window(keys,t,end):
    i,j=bisect_left(keys,t),bisect_right(keys,t)
    return (keys[i-1] if i else 0,keys[j] if j<len(keys) else end)


def _anchors(f,raw,goal,tol,first,last):
    # First move the original knots and their handles. Only insert at the
    # worst deviation within a gap if the updated endpoints cannot express it.
    points=f.keyframe_points
    keys=[int(round(k.co.x)) for k in points]
    end=len(goal)-1
    # Blender recalculates every AUTO handle during update(), even at F0
    # hundreds of frames away. Snapshot coordinates, never RNA references:
    # inserting a point can reallocate the entire key array.
    protected={t:(tuple(k.handle_left),tuple(k.handle_right))
               for k,t in zip(points,keys) if not first<=t<=last}
    def update():
        f.update()
        if protected:
            for k in points:
                saved=protected.get(k.co.x)
                if saved is None: continue
                if tuple(k.handle_left)!=saved[0]: k.handle_left=saved[0]
                if tuple(k.handle_right)!=saved[1]: k.handle_right=saved[1]
    touched=[]
    for k,t in zip(points,keys):
        diff=float(goal[t]-raw[t])
        if not first<=t<=last or abs(diff)<1.e-8: continue
        left,right=k.handle_left.y,k.handle_right.y
        k.co.y=goal[t]
        k.handle_left.y=left+diff
        k.handle_right.y=right+diff
        touched.append((t,*_window(keys,t,end),'key'))
    if touched: update()
    existing=set(keys)
    if not len(existing): return touched
    while len(existing)<len(goal):
        current=sorted(existing)
        gaps={}
        for t in range(first,last+1):
            if t in existing: continue
            error=abs(f.evaluate(float(t))-goal[t])
            if error>tol:
                span=_window(current,t,end)
                if span not in gaps or gaps[span][0]<error: gaps[span]=(error,t)
        if not gaps: break
        for span,(_,t) in gaps.items():
            k=points.insert(t,float(goal[t]),options={'FAST'})
            k.interpolation='LINEAR'
            existing.add(t)
            touched.append((t,*_window(keys,t,end),'insert'))
        update()
    return touched


def _key_shape(key):
    return (tuple(key.co), tuple(key.handle_left), tuple(key.handle_right),
            key.handle_left_type, key.handle_right_type, key.interpolation,
            key.easing, key.amplitude, key.back, key.period, key.type)


def guard_range(source, candidate, info):
    """Reject edits that leaked through automatic handles or a sparse key span."""
    if candidate is None:
        return
    first, last = bounds(info)
    old, new = (channelbag(a, info['slot']) for a in (source, candidate))
    outside = (*range(first), *range(last+1, info['end']+1))
    for spec in info['controls'].values():
        for i in range(spec['count']):
            path = spec['path']
            a, b = (bag.fcurves.find(path, index=i) for bag in (old, new))
            channel = f'{path}[{i}]'
            if not a or not b or a.extrapolation != b.extrapolation:
                raise ValueError(f'{channel} 曲线或外推方式已变化')
            def protected(curve):
                return [_key_shape(k) for k in curve.keyframe_points
                        if not first <= k.co.x <= last]
            if protected(a) != protected(b):
                raise ValueError(f'{channel} 的区间外关键帧、插值或手柄发生变化，已拒绝修正')
            for t in outside:
                if a.evaluate(t) != b.evaluate(t):
                    raise ValueError(f'{channel} 在区间外 F{t} 的插值发生变化，已拒绝修正')


def apply(action,config,base,edits):
    first,last=bounds(config)
    bag=channelbag(action,config['slot'])
    changes=[]
    for role,vectors in edits.items():
        if role[:1] not in ('L','R') or role[1:] not in EDITABLE:
            raise ValueError('禁止修改手指或非肢体控制骨 '+role)
        spec=config['controls'][role]
        if base is not None and spec['name']!=str(base.bones[base.tags[role]]):
            raise ValueError('骨骼映射不一致 '+role)
        if (vectors.shape!=(config['end']+1,3) or not np.isfinite(vectors).all()
                or np.any(vectors[:first]) or np.any(vectors[last+1:])):
            raise ValueError(f'{role} 的候选格式异常或修正量超出 F{first}–F{last}')
        fc=[bag.fcurves.find(spec['path'],index=i) for i in range(spec['count'])]
        raw,values=_values(spec,fc,vectors,base,role)
        for i,f in enumerate(fc):
            tol=.05/(base.scale if base is not None else config['scale']) if spec['location'] else .0002
            changes.extend([role,i,*row] for row in _anchors(f,raw[:,i],values[:,i],tol,first,last))
    action.update_tag()
    return changes


def recover(context,path):
    """Re-create the reviewed action against a matching, unchanged source."""
    from .mmd_surface import find_rig
    src=Path(path)
    if src.name!='Repair.npz':
        raise ValueError('请选择报告目录中的 Repair.npz')
    info=load_repair(src.parent)
    rig=find_rig(context)
    if not rig.animation_data or not rig.animation_data.action:
        raise ValueError('请先选择原始动作')
    src_action=rig.animation_data.action
    slot=active_slot(rig)
    if slot!=info['slot'] or fingerprint(src_action,slot)!=info['source_hash']:
        raise ValueError('原曲线、手柄或动作槽与复核记录不一致')
    guard_style(src_action,info,'source_style')
    controls,_=describe(rig,src_action,slot,info['end'])
    with np.load(src,allow_pickle=False) as z:
        if not z.files or any(k not in controls or info['controls'].get(k)!=controls[k] for k in z.files):
            raise ValueError('骨骼、旋转模式或控制通道与复核记录不一致')
        edits={k:z[k] for k in z.files}
    candidate=src_action.copy()
    candidate.use_fake_user=False
    try:
        apply(candidate,info,None,edits)
        guard_range(src_action,candidate,info)
        guard_fingers(rig,src_action,candidate,slot)
        if fingerprint(candidate,slot)!=info['preview_hash']:
            raise ValueError('重建后的关键帧与记录不一致')
        guard_style(candidate,info,'preview_style')
        candidate.name='CollisionRepair'
        candidate.use_fake_user=True
        return candidate
    except Exception:
        if not candidate.users: bpy.data.actions.remove(candidate)
        raise

def finger_audit(rig,source,selected,slot):
    """The arm is movable; fine finger keys, values and handles are not."""
    digit_bones=[b for b in rig.pose.bones if 'Digit' in control(pmx_name(b))]
    prefix=tuple(b.path_from_id() for b in digit_bones)
    def snapshot(action):
        curves=[c for c in channelbag(action,slot).fcurves if c.data_path.startswith(prefix)]
        digest=hashlib.sha256()
        for c in sorted(curves,key=lambda f:(f.data_path,f.array_index)):
            _curve_style(digest,c)
            array=np.empty(2*len(c.keyframe_points),dtype='f4')
            for field in ('co','handle_left','handle_right'):
                c.keyframe_points.foreach_get(field,array)
                digest.update(array.tobytes())
        return len(curves),sum(len(c.keyframe_points) for c in curves),digest.hexdigest()
    sa=snapshot(source)
    sb=snapshot(selected or source)
    return dict(controls=len(digit_bones),curves=sa[0],keys=sa[1],before=sa[2],after=sb[2],unchanged=sa==sb)


def guard_fingers(rig,source,selected,slot):
    result=finger_audit(rig,source,selected,slot)
    if not result['unchanged']:
        raise RuntimeError('候选改动了手指关键帧或手柄，停止采用该候选')
    return result

def _backup_name(original, corrected_hash):
    # ID.name length is in bytes including the trailing NUL.
    limit = bpy.types.ID.bl_rna.properties['name'].length_max - 1
    if len((original + '_before_' + corrected_hash).encode('utf-8')) > limit:
        corrected_hash = corrected_hash[:12]
    for number in range(10000):
        suffix = ('_%d' % number if number else '') + '_before_' + corrected_hash
        prefix = original.encode('utf-8')[:limit-len(suffix)].decode('utf-8', 'ignore')
        name = prefix + suffix
        if name not in bpy.data.actions:
            return name
    raise ValueError('无法生成唯一的原动作备份名')


def activate(context, rig, original, selected, info, commit):
    """Commit a verified action pair, rolling back names, slots and user flags together."""
    ad = rig.animation_data
    previous = ad.action
    if previous not in (original, selected) or active_slot(rig) != info['slot']:
        raise ValueError('当前动作或动作槽已变化')
    if (fingerprint(original, info['slot']) != info['source_hash'] or
            fingerprint(selected, info['slot']) != info['preview_hash']):
        raise ValueError('原动作或修复版已被编辑，请手动检查')
    guard_style(original, info, 'source_style')
    guard_style(selected, info, 'preview_style')
    if original != previous:
        raise ValueError('当前动作已切换')
    if original.name != info['action'] or not original.is_editable or original.library:
        raise ValueError('原动作已更名或只读，无法自动备份')
    if original.users - int(original.use_fake_user) > 1:
        raise ValueError('原动作有其他使用者，未改名或切换')
    guard_fingers(rig,original,selected,info['slot'])
    guard_range(original,selected,info)
    name = original.name
    flags = original.use_fake_user, selected.use_fake_user
    try:
        target = _backup_name(name, info['preview_hash'])
        original.name = target
        if original.name != target:
            raise RuntimeError('原动作备份名发生冲突')
        original.use_fake_user = selected.use_fake_user = True
        bind(rig,selected,info['slot'])
        context.view_layer.update()
        if ad.action != selected:
            raise RuntimeError('切换修复版失败')
        commit(original.name, selected.name)
    except Exception:
        original.name = name
        original.use_fake_user, selected.use_fake_user = flags
        bind(rig,previous,info['slot'])
        context.view_layer.update()
        raise
