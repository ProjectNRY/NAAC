"""Edit a private copy of one active MMD action. All angles are local."""
from bisect import bisect_left,bisect_right
import hashlib
import numpy as np
from mathutils import Quaternion,Vector,Euler
from .mmd_surface import _names
from .kinematics import control,norm,location_delta

EDITABLE = {"Shoulder", "Arm", "Fore", "Hand", "Thigh", "Shin", "Foot", "IK"}


def channelbag(action,identifier):
    if hasattr(action,'slots') and len(action.slots):
        if len(action.layers)!=1 or len(action.layers[0].strips)!=1:
            raise ValueError('暂不自动改写多层动作')
        slot=next((s for s in action.slots if s.identifier==identifier),None)
        if slot is None: raise ValueError('找不到原动作槽')
        bag=action.layers[0].strips[0].channelbag(slot)
        if bag is None: raise ValueError('动作槽没有曲线')
        return bag
    if not hasattr(action,'fcurves'): raise ValueError('没有可编辑动作曲线')
    return action


def fingerprint(action,identifier):
    h=hashlib.sha256()
    for c in channelbag(action,identifier).fcurves:
        h.update(f"{c.data_path}/{c.array_index}".encode())
        for field in ('co','handle_left','handle_right'):
            x=np.empty(2*len(c.keyframe_points),'f4')
            c.keyframe_points.foreach_get(field,x)
            h.update(x.tobytes())
    return h.hexdigest()


def bind(rig,act,identifier):
    ad=rig.animation_data
    ad.action=act
    if identifier:
        ad.action_slot=next(slot for slot in act.slots if slot.identifier==identifier)


def describe(rig,action,identifier,end):
    bag=channelbag(action,identifier)
    controls,skipped={},{}
    bones={}
    for pb in rig.pose.bones:
        role=next((control(n) for n in _names(pb,'mmd_bone') if control(n)),None)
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


def _anchors(f,raw,goal,tol):
    # First move the original knots and their handles. Only insert at the
    # worst deviation within a gap if the updated endpoints cannot express it.
    points=f.keyframe_points
    keys=[int(round(k.co.x)) for k in points]
    end=len(goal)-1
    touched=[]
    for k,t in zip(points,keys):
        diff=float(goal[t]-raw[t])
        if not t or abs(diff)<1.e-8: continue
        left,right=k.handle_left.y,k.handle_right.y
        k.co.y=goal[t]
        k.handle_left.y=left+diff
        k.handle_right.y=right+diff
        touched.append((t,*_window(keys,t,end),'key'))
    if touched: f.update()
    existing=set(keys)
    if not len(existing): return touched
    while len(existing)<len(goal):
        current=sorted(existing)
        gaps={}
        for t in range(len(goal)):
            if t in existing: continue
            error=abs(f.evaluate(float(t))-goal[t])
            if error>tol or (t==0 and error>1.e-8):
                span=_window(current,t,end)
                if span not in gaps or gaps[span][0]<error: gaps[span]=(error,t)
        if not gaps: break
        for span,(_,t) in gaps.items():
            k=points.insert(t,float(goal[t]),options={'FAST'})
            k.interpolation='LINEAR'
            existing.add(t)
            touched.append((t,*_window(keys,t,end),'insert'))
        f.update()
    return touched

def apply(action,config,base,edits):
    bag=channelbag(action,config['slot'])
    changes=[]
    for role,vectors in edits.items():
        if role[:1] not in ('L','R') or role[1:] not in EDITABLE:
            raise ValueError('禁止修改手指或非肢体控制骨 '+role)
        spec=config['controls'][role]
        if base is not None and spec['name']!=str(base.bones[base.tags[role]]):
            raise ValueError('骨骼映射不一致 '+role)
        if vectors.shape!=(config['end']+1,3) or not np.isfinite(vectors).all() or np.any(vectors[0]):
            raise ValueError('候选格式或参考帧异常')
        fc=[bag.fcurves.find(spec['path'],index=i) for i in range(spec['count'])]
        raw,values=_values(spec,fc,vectors,base,role)
        for i,f in enumerate(fc):
            tol=.05/(base.scale if base is not None else config['scale']) if spec['location'] else .0002
            changes.extend([role,i,*row] for row in _anchors(f,raw[:,i],values[:,i],tol))
    action.update_tag()
    return changes


def recover(context,path):
    """Re-create the reviewed action against a matching, unchanged source."""
    import json
    import bpy
    from pathlib import Path
    from .mmd_surface import find_rig
    src=Path(path)
    if src.name!='Repair.npz':
        raise ValueError('请选择报告目录中的 Repair.npz')
    info=json.loads((src.parent/'Action.json').read_text(encoding='utf8'))
    rig=find_rig(context)
    if not rig.animation_data or not rig.animation_data.action:
        raise ValueError('请先选择原始动作')
    src_action=rig.animation_data.action
    slot=rig.animation_data.action_slot.identifier if getattr(rig.animation_data,'action_slot',None) else ''
    if slot!=info['slot'] or fingerprint(src_action,slot)!=info['source_hash']:
        raise ValueError('原曲线、手柄或动作槽与复核记录不一致')
    controls,_=describe(rig,src_action,slot,info['end'])
    with np.load(src,allow_pickle=False) as z:
        if not z.files or any(k not in controls or info['controls'].get(k)!=controls[k] for k in z.files):
            raise ValueError('骨骼、旋转模式或控制通道与复核记录不一致')
        edits={k:z[k] for k in z.files}
    candidate=src_action.copy()
    candidate.use_fake_user=False
    try:
        apply(candidate,info,None,edits)
        guard_fingers(rig,src_action,candidate,slot)
        expected=info.get('preview_hash')
        if expected and fingerprint(candidate,slot)!=expected:
            raise ValueError('重建后的关键帧与记录不一致')
        candidate.name='CollisionRepair'
        candidate.use_fake_user=True
        return candidate
    except Exception:
        if not candidate.users: bpy.data.actions.remove(candidate)
        raise

def finger_audit(rig,source,selected,slot):
    """The arm is movable; fine finger keys, values and handles are not."""
    from .kinematics import control
    from .mmd_surface import _names
    digit_bones=[b for b in rig.pose.bones if any('Digit' in control(name) for name in _names(b,'mmd_bone'))]
    prefix=tuple(b.path_from_id() for b in digit_bones)
    def snapshot(action):
        curves=[c for c in channelbag(action,slot).fcurves if c.data_path.startswith(prefix)]
        digest=hashlib.sha256()
        for c in sorted(curves,key=lambda f:(f.data_path,f.array_index)):
            digest.update((c.data_path+'/'+str(c.array_index)+'/'+str(len(c.keyframe_points))).encode())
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
