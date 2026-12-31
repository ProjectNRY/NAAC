# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Human and machine-readable review of actually evaluated poses (not proxies)."""
from collections import Counter,defaultdict
from html import escape
from pathlib import Path
import json
import numpy as np
from . import CREDIT
from .anatomy import EDGES,KINDS,LABELS,changed,label,repeat_warning
from .kinematics import Sample,norm,location_delta
from .guidance import Screen
from .motion import matrix_vector,movers,LIMITS
from .priority import write_csv,runs
from .worker import read_series
from .jobs import load, save, repair_bounds

OUTCOME={'resolved':'已达标','new':'新增','worse':'加重','reduced':'减轻','unchanged':'未改善','watch':'观察'}
GROUP={'resolved':'已修正','residual':'已尝试仍有风险','blocked':'缺少可用控制骨',
       'untried':'尚未尝试','local':'关节及内部单列','watch':'观察区','reference':'参考姿态'}
POLICY={'strict':'优先','soft':'轻修','local':'关节局部','seam':'接缝','same':'分区内部','reference':'参考姿态'}
GROUP['outside']='修正范围外'
OUTCOME['outside']='仅复查'


def _grade(e):
    return LABELS[e['grade'] if e else 'clear']


def _area(e):
    return round(e['area']*.01,4) if e else 0.


def _gap(e):
    return round(e['gap'],5) if e else None


def _summary(before,after,requested,controls,window):
    for t,(old,new) in enumerate(zip(before,after)):
        for key in sorted(set(old)|set(new)):
            a,b=old.get(key),new.get(key)
            event=b or a
            outcome=changed(a,b)
            if outcome=='resolved': event=a
            policy=event['policy']
            tried=requested.get((t,*key),[])
            if not t: state='reference'
            elif not window[0]<=t<=window[1]:
                state=outcome='outside'
            elif policy in ('local','same','seam') and not (a and a['policy']=='strict'):
                state='local'
            elif outcome=='watch': state='watch'
            elif outcome=='resolved': state='resolved'
            elif tried: state='residual'
            elif not movers(event,controls): state='blocked'
            else: state='untried'
            yield dict(frame=t,pair=list(key),name=label(key),state=state,result=outcome,
                       distance=event['distance'],kind=event['kind'],policy=policy,
                       static_near=repeat_warning(a,b),
                       before=_grade(a),after=_grade(b),before_area=_area(a),after_area=_area(b),
                       before_gap=_gap(a),after_gap=_gap(b),tried=tried,center=event['center'],
                       priority=event['priority'],before_kind=a['kind'] if a else None,
                       after_kind=b['kind'] if b else None)


def pack_round(original, measured, requested, controls, window):
    """Actual per-frame contacts for a previous pass, without duplicating geometry.

    Store one definition per distinct classification and numeric measurements
    per frame. A solver request alone is never evidence that a contact exists.
    """
    if len(original)!=len(measured):
        raise ValueError('轮次复查帧数不一致')
    index={}
    legend=[]
    rows=[[] for _ in measured]
    fields=('name','distance','kind','policy','state','result','before','after','static_near')
    for e in _summary(original,measured,requested,controls,window):
        key=(*e['pair'],*(e[k] for k in fields))
        code=index.get(key)
        if code is None:
            code=index[key]=len(legend)
            legend.append({k:e[k] for k in ('pair',*fields)})
        rows[e['frame']].append([code,e['before_area'],e['after_area'],e['before_gap'],
                                 e['after_gap'],round(e['priority'],6)])
    return dict(legend=legend,rows=rows)


def _intervals(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[(*r['pair'],r['state'],r['after'],r['kind'],r['result'],r['static_near'])].append(r)
    result=[]
    for group in groups.values():
        table={e['frame']:e for e in group}
        for first,last in runs(sorted(table)):
            part=[table[t] for t in range(first,last+1)]
            fixed=part[0]['state']=='resolved'
            which='before' if fixed else 'after'
            def rank(r):
                gap=r[which+'_gap']
                return r[which+'_area'],-(gap if gap is not None else 5.),r['before_area']
            e=max(part,key=rank)
            result.append(dict(e,first=first,last=last,count=len(part),
                               old_max=max(v['before_area'] for v in part),
                               new_max=max(v['after_area'] for v in part)))
    return sorted(result,key=lambda e:(-e['priority'],-e['new_max'],-e['old_max'],e['first']))


def _motion(base,fit,config):
    by_frame=[]
    names=[k for k in config['controls'] if k in base.tags]
    if not names: return [],[]
    joints=[k for k in base.tags if k[1:] in ('Arm','Fore','Hand','Thigh','Shin','Foot')]
    if not joints: return [],[]
    displacement=np.stack([fit.pivot(k)-base.pivot(k) for k in joints],axis=1)
    movement=norm(displacement)
    speed=norm(np.diff(displacement,axis=0,prepend=displacement[:1]))
    acceleration=np.zeros_like(movement)
    acceleration[1:-1]=norm(np.diff(displacement,n=2,axis=0))
    angles=[]
    for tag in names:
        i=base.tags[tag]
        relative=base.basis[:,i,:3,:3].transpose(0,2,1)@fit.basis[:,i,:3,:3]
        angles.append(np.degrees(norm(matrix_vector(relative))))
    angles=np.stack(angles,axis=1)
    for t,d in enumerate(movement):
        j=int(d.argmax())
        k=int(angles[t].argmax())
        by_frame.append(dict(frame=t,mm=round(float(d[j]),4),joint=joints[j],
                             angle=round(float(angles[t,k]),4),control=names[k],
                             velocity=round(float(speed[t].max()),4),
                             accel=round(float(acceleration[t].max()),4),
                             accel_joint=joints[int(acceleration[t].argmax())],
                             per_joint_mm=dict(zip(joints,d.round(4).tolist())),
                             per_control_deg=dict(zip(names,angles[t].round(4).tolist()))))
    # NMS keeps adjacent frames of one gesture from crowding out other events.
    peaks=[]
    for metric in ('mm','angle','accel'):
        keep=[]
        for event in sorted(by_frame,key=lambda r:-r[metric]):
            if event[metric]<.001: break
            if all(abs(event['frame']-t)>config['fps']*.4 for t in keep):
                keep.append(event['frame'])
                peaks.append(dict(event,rank=len(keep),metric=metric))
            if len(keep)==12: break
    return by_frame,peaks


def pack_motion(frames):
    """Include every measured frame, independently of the short CSV peak list."""
    # The four screen-space series used in the viewer are already in screen_delta.
    return [{k:v for k,v in row.items() if k!='projection'} for row in frames]


def _csv(out,rows,intervals,history,frames,peaks,keys):
    fields='帧|部位|图距离|类别|策略|结果|处理状态|原等级|现等级|原面积cm²|现面积cm²|原间距mm|现间距mm|尝试轮次|甲|乙|世界Xmm|世界Ymm|世界Zmm|F0重复近距'
    def columns(e):
        return [e['frame'],e['name'],e['distance'],KINDS[e['kind']],POLICY[e['policy']],
                OUTCOME[e['result']],GROUP[e['state']],e['before'],e['after'],
                e['before_area'],e['after_area'],e['before_gap'],e['after_gap'],
                ' '.join(map(str,e['tried'])),*e['pair'],*[round(c,3) for c in e['center']],
                int(e['static_near'])]
    write_csv(out/'Contacts.csv',fields,(columns(e) for e in rows))
    header='开始帧|结束帧|帧数|原区间最大cm²|现区间最大cm²|'+fields
    def event(e):
        return [e['first'],e['last'],e['count'],e['old_max'],e['new_max'],*columns(e)]
    write_csv(out/'Intervals.csv',header,(event(e) for e in intervals))
    write_csv(out/'Regressions.csv',fields,(columns(e) for e in rows if e['result'] in ('new','worse')))
    write_csv(out/'Remaining.csv',header,(event(e) for e in intervals if _pending(e)))
    write_csv(out/'Iterations.csv','轮次|扫描帧数|实际相交帧|危险距离帧|仅统计图距大于2的相交帧|新增相交帧对|最大单片cm²|采样秒|检测秒|求解及读写秒|已采用|修正起帧|修正末帧|选区相交帧|选区危险近距帧|区间外相交帧|区间外危险近距帧',
              ([s['step'],s['samples'],s['cross']['frames'],s['danger']['frames'],s['far_cross']['frames'],
                s['new_cross']['pairs'],round(s['largest_cm2'],4),round(s['capture_seconds'],3),
                round(s['scan_seconds'],3),round(s['solve_seconds'],3),
                int(s['step']==history[-1]['step']),s['repair_start'],s['repair_end'],
                *(s[key][grade]['frames'] for key in ('selected','outside')
                  for grade in ('cross','danger'))] for s in history))
    write_csv(out/'Keys.csv','控制骨|通道|关键帧|上一个原帧|下一个原帧|处理',
              ([k,i,t,lo,hi,'补帧' if kind=='insert' else '原关键帧'] for k,i,t,lo,hi,kind in keys))
    def motion(r):
        return [r['frame'],r['mm'],r['joint'],r['angle'],r['control'],r['velocity'],r['accel'],r['accel_joint']]
    header='帧|最大位移mm|关节|最大旋转度|控制骨|位移一阶差分mm每帧|二阶差分mm每帧²|二阶差分关节'
    write_csv(out/'Motion.csv',header,(motion(r) for r in frames))
    write_csv(out/'Review.csv','排名依据|排名|'+header,([r['metric'],r['rank'],*motion(r)] for r in peaks))

def _pending(e):
    return (not e['static_near'] and e['after'] in ('穿模','危险距离')
            and e['state'] in ('residual','untried','blocked'))


def _markdown(info,history,rows,intervals,peaks):
    best=info['best']
    end=history[best]
    custom=info['range_mode']=='CUSTOM'
    start,stop=repair_bounds(info) if custom else (info['motion_start'],info['end'])
    span=f'F{start}' if start==stop else f'F{start}–{stop}'
    if custom:
        history=[{**h,**h['selected']} for h in history]
        end=history[best]
    subset=[e for e in rows if start<=e['frame']<=stop and e['policy']=='strict']
    events=[e for e in intervals if _pending(e) and e['last']>=start]
    summary=Counter(e['state'] for e in subset)
    flow=info['flow']
    lines=[
      '# NAAC-Solver',
      '',
      '[查看交互报告](Review.html)',
      '',
      f"原动作 `{info['action']}`。已复查 {len(history)-1} 轮，保留第 {best} 轮"
      + (f" `{info['preview']}`。" if info['preview'] else '，沿用原动作。'),
      f"全身复查 F0–{info['end']}，每轮求值 {info['end']+1} 帧。下表统计 {span}，耗时覆盖全段。"
      f" 帧率 {info['fps']:.3g} fps。原动作及手柄指纹 `{info['source_hash']}`。",
      '',
      '| 轮次 | 相交帧 | 危险近距帧 | 图距 >2 相交帧 | 新增穿模帧对 | 最大单片 cm² | 采样 s | 检测 s | 求解及读写 s |',
      '|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    if custom:
        lines.insert(-3,f"选区 {span}，区间外另有 {end['outside']['cross']['frames']} 帧相交、"
                     f"{end['outside']['danger']['frames']} 帧危险近距，仅复查。整段分段统计从 F{info['motion_start']} 开始，见 Iterations.csv。")
    for s in history:
        solve=s['solve_seconds']
        lines.append(f"| {s['step']} | {s['cross']['frames']} | {s['danger']['frames']} | {s['far_cross']['frames']} | {s['new_cross']['pairs']} | {s['largest_cm2']:.2f} | {s['capture_seconds']:.2f} | {s['scan_seconds']:.2f} | {solve:.2f} |")
    if any(s['pipelined'] for s in history):
        lines+=['','采样与检测并行，表中耗时有重叠。检测时间已扣除等待新帧的时长。每行的求解耗时用于生成下一轮候选。']
    lines+=['','[采样分项耗时](Timing.csv) 区分 Blender 切帧与求值、读取网格、骨骼与镜头、批次间的等待。计时器间隔已包含请求的等待及调度开销。其余采样用时包括起始检查、磁盘写入与回调开销。']
    if info.get('deferred_ik'):
        lines+=['',f"为保留已分开的跨部位接触，共 {info['deferred_ik']} 次暂缓仅能由同一个末端 IK 控制的相邻关节修正。见 [暂缓明细](Deferred.csv)。"]
    view=info.get('camera') or 'F0 正面正交'
    lines+=['',f"主采样视图为 `{view}`。累计偏离惩罚 {info['fidelity']:.2f}，投影保真 {info['visual']:.2f}。"
            '画面按原动作逐帧投影，保持双手关系的权重随手间距与手部尺度变化。回放固定为正面全身视图。',
            '',f"[逐帧投影偏移](Projection.csv) 以 {end['screen_units']} 计。HandPair 为左右腕向量的变化量，PalmPair 为两手指骨中心连线的变化量。无指骨时取手部网格中心，镜头后方留空。"]
    lines+=['',f"检测与修复用时 {info['wall_seconds']:.1f} 秒，含后台启动、关键帧写入和通信，不含整理报告。停止原因「{history[-1]['reason']}」。",
            '',f"重点接触按帧和部位组合计数。已达标 {summary['resolved']}，尝试后仍有风险 {summary['residual']}，无可用控制骨 {summary['blocked']}，尚未尝试 {summary['untried']}。",
            '',f"原穿模中有 {flow['cross_to_danger']} 组已分离但不足 2 mm。新出现 {flow['new_danger']} 组危险近距，原有近距仍未达标 {flow['danger_to_danger']} 组。观察区 {end['watch']['pairs']} 组，不计入待修。",
            '',f"图距大于 2 的部位组合还剩 {end['far_cross']['pairs']} 组穿模、{end['far_danger']['pairs']} 组危险近距。重点相交共 {end['cross']['pairs']} 组，其中腋下 {end['axilla']['pairs']} 组。",
            '', '## 仍需复核的接触', '',
            '| 帧段 | 部位 | 级别 | 图距离 | 峰值帧 | 该帧原面积 → 现面积 cm² | 现间距 mm |','|---|---|---|---:|---:|---:|---:|']
    important=[e for e in events if e['distance']>2]
    for e in (important+[e for e in events if e['distance']<=2])[:12]:
        lines.append(f"| {e['first']}–{e['last']} | {e['name']} | {e['after']} | {e['distance']} | {e['frame']} | {e['before_area']:.2f} → {e['after_area']:.2f} | {e['after_gap']:.3f} |")
    lines+=['','## 动作改动幅度','','| 帧 | 关节 | 最大位移 mm | 单帧最大旋转 | 控制骨 |','|---:|---|---:|---:|---|']
    for r in [e for e in peaks if e['metric']=='mm'][:8]:
        lines.append(f"| {r['frame']} | {r['joint']} | {r['mm']:.1f} | {r['angle']:.1f}° | {r['control']} |")
    lines+=['','## 统计口径','',
        '每帧先查人体真实三角交线和完全没入，再估计皮肤在另一分区内的面积。按部位对取最大连通片两侧的较大值。面积受分区开口、封口和采样间距影响。未计算精确体积。',
        '危险距离指未交叉且不足 2 mm。2–5 mm 为观察区，允许通过。无命中表示 5 mm 搜索范围内没有符合朝向、邻接规则的接触，不代表测得精确间距。空白距离不按零计算。',
        '表内重点统计含腋下及延伸出关节的接触。关节局部、分区内部和接缝另列在逐帧表。一个动作帧可能同时有多组穿模和近距，帧数不能相加。新增相对原动作计算，各轮相较上一轮的变化见 [IterationChanges.csv](IterationChanges.csv)。',
        '图距离为最近共同起点到两端的有向最短路长度和。躯干到前臂额外有直接关系。放宽还需要实际活动关节和两侧局部性。仅改可编辑骨骼通道，保留原动作。',
        'Review.csv 分别按关节位移、骨骼转角和位移二阶差分排序，同一指标附近 0.4 秒只保留最高峰。位移以求值关节中心计算，转角是相对原动作的局部旋转量。建议结合实际镜头看动作是否自然。',
        '检查涵盖全部整数帧，包括补帧和相邻关键帧区间。未覆盖连续时间、纯共面重叠、衣服厚度及布料动力学。']
    if info.get('archive'):
        clip=info['playback']
        lines+=['','## 动作存档与回放','',
                f"[左右同步回放](Review.html) 包含 {clip['frames']} 帧 {clip['renderer']} 画面，{clip['width']} × {clip['height']}，制作画面用时 {clip['seconds']:.1f} 秒。空格播放，左右键逐帧，H 切换红色透视。红色是重点穿入的三角面近似投影和相交线，关节局部、分区内部和接缝保留在明细中。",
                f"在 Blender 使用「文件 → 追加 → [Actions.blend](Actions.blend) → Action」可取回原动作 `{info['archive']['before']}` 和保留动作 `{info['archive']['after']}`。两者相同时只存一条。此库仅存动作，请在匹配的骨架上使用。"]
    if info.get('fingers'):
        hand=info['fingers']
        wrist=hand['max_wrist_deg']
        lines+=['','## 手指与手腕','',
                f"识别 {hand['controls']} 根手指骨，共 {hand['curves']} 条曲线、{hand['keys']:,} 个关键帧。原动作和保留动作的手指关键帧与左右手柄{'一致' if hand['unchanged'] else '不一致'}。",
                f"整段手腕相对原动作的最大局部转角为左 {wrist['L']:.2f}°、右 {wrist['R']:.2f}°。手指的局部动作和整只手的朝向需要分别判断。"]
    if info.get('adaptive_flex') and info.get('elbow_review') is not None:
        e=info['elbow_review']
        lines+=['','## 屈肘补偿','',
                f"手势投影引导允许肘部沿原动作展示过的屈伸方向增加补偿。正式段有 {e['frames']} 帧的单侧或双侧肘部修正超过常规 {e['limit_deg']:g}°，最大 {e['peak_deg']:.2f}°。"
                '可用 [肘部复核表](Elbows.csv) 定位，旋转量为求值后的相对原动作偏角。']
    if best and info['preview']:
        lines+=['','## 重建动作','',
                '在同一骨架启用原动作，选择 NAAC-Plugin → 工具 → 从报告重建，打开 [Repair.npz](Repair.npz)。请将 [Action.json](Action.json) 与它放在同一目录。插件检查原曲线与手柄、骨骼映射后创建可编辑动作。']
    return '\n'.join(lines)+'\n'

def page_template():
    """Keep the installed sources editable and every exported report offline."""
    root=Path(__file__).parent
    page=(root/'review.html').read_text(encoding='utf8')
    for token,filename in [('__STYLE__','review.css'),('__SCRIPT__','review.js'),
                           ('__EXPORT__','video_export.js')]:
        if page.count(token)!=1:
            raise ValueError('报告模板缺少 '+filename)
        page=page.replace(token,(root/filename).read_text(encoding='utf8'))
    # The offline viewer contains solver code. Keep its terms with the HTML.
    page=page.replace('__CREDIT__',escape(CREDIT))
    for token,name in [('__NGPL_EN__','LICENSE'),('__NGPL_ZH__','LICENSE.zh-CN')]:
        page=page.replace(token,escape((root.parent/name).read_text(encoding='utf8')))
    return page


def publish(folder,last,*,progress=None):
    from . import playback
    folder=Path(folder)
    info=load(folder/'Run.json')
    window=repair_bounds(info)
    custom=info['range_mode']=='CUSTOM'
    start,stop=window if custom else (info['motion_start'],info['end'])
    history=[load(folder/str(i)/'Metrics.json') for i in range(last+1)]
    best=info['best']
    if best!=last:
        raise ValueError('回放动作与最后完成复查的轮次不一致')
    if any(not (folder/str(step)/'Overlay.npz').is_file() for step in {0,best}):
        raise ValueError('缺少回放所需的 Overlay.npz，请重新复查')
    out=Path(info['output'])
    out.mkdir(exist_ok=True,parents=True)
    original=read_series(folder/'0')
    requested=defaultdict(list)
    contact_rounds={}
    if last:
        if progress: progress('整理轮次明细',0,last+1)
        contact_rounds[0]=pack_round(original,original,requested,info['controls'],window)
        if progress: progress('整理轮次明细',1,last+1)
    changes=[]
    deferred=[]
    prev=original
    for i in range(1,last+1):
        skipped=folder/str(i-1)/'Deferred.json'
        deferred.extend([i,t,label((a,b)),a,b] for t,a,b in load(skipped))
        for t,a,b in load(folder/str(i-1)/'Requested.json'):
            requested[t,a,b].append(i)
        updated=read_series(folder/str(i))
        if i!=last:
            contact_rounds[i]=pack_round(original,updated,requested,info['controls'],window)
        if progress: progress('整理轮次明细',i+1,last+1)
        for t,a,b,change in load(folder/str(i)/'Regressions.json'):
            key=a,b
            u,v=prev[t].get(key),updated[t][key]
            changes.append([i,t,label(key),v['distance'],KINDS[v['kind']],OUTCOME[change],_grade(u),_grade(v),
                            _area(u),_area(v),_gap(u),_gap(v),a,b])
        prev=updated
    final=prev
    write_csv(out/'IterationChanges.csv',
              '轮次|帧|部位|图距|类别|变化|上轮等级|现等级|上轮面积cm²|现面积cm²|上轮间距mm|现间距mm|甲|乙',
              changes)
    if deferred:
        info['deferred_ik']=len(deferred)
        write_csv(out/'Deferred.csv','轮次|帧|同一 IK 链关节|甲|乙',deferred)
    keys=load(folder/str(best)/'Keys.json') if best else []
    base,fit=Sample(folder/'0'),Sample(folder/str(best))
    base.assert_same(fit)
    if 'fingers' in info:
        digits=[index for k,index in base.tags.items() if 'Digit' in k]
        if digits:
            info['fingers']['max_basis_delta']=float(np.max(abs(base.basis[:,digits]-fit.basis[:,digits])))
    cam=playback.prepare(folder,base,fit,progress)
    info['playback']={k:cam[k] for k in ('frames','width','height','fps','ext','renderer','seconds')}
    info['scale']=base.scale
    if best and info['preview']:
        with np.load(folder/str(best)/'Edits.npz') as z:
            offsets={role:location_delta(base,role,z[role]) if role.endswith('IK')
                     else z[role] for role in z.files}
        np.savez_compressed(out/'Repair.npz',**offsets)
    rows=list(_summary(original,final,requested,info['controls'],window))
    main=[r for r in rows if r['policy']=='strict' and start<=r['frame']<=stop]
    info['flow']=dict(
        cross_to_danger=sum(r['before']=='穿模' and r['after']=='危险距离' for r in main),
        danger_to_danger=sum(r['before']==r['after']=='危险距离' for r in main),
        new_danger=sum(r['result']=='new' and r['after']=='危险距离' for r in main),
        resolved=sum(r['state']=='resolved' for r in main),
        untried=sum(r['state']=='untried' for r in main),
        blocked=sum(r['state']=='blocked' for r in main))
    intervals=_intervals(rows)
    frames,peaks=_motion(base,fit,info)
    if info.get('adaptive_flex'):
        elbows=[(r['frame'],*(r['per_control_deg'].get(s+'Fore',0.) for s in 'LR'))
                for r in frames if start<=r['frame']<=stop]
        over=[e for e in elbows if max(e[1:])>LIMITS['Fore']]
        info['elbow_review']=dict(frames=len(over),limit_deg=LIMITS['Fore'],
                                  peak_deg=max((max(e[1:]) for e in elbows),default=0.))
        write_csv(out/'Elbows.csv','帧|左肘偏转度|右肘偏转度',over)
    screen=Screen(base)
    if screen.camera:
        np.savez_compressed(out/'ProjectionCamera.npz',matrices=screen.m,near=screen.near)
    errors=screen.changes(fit)
    unit='px' if screen.camera else 'mm'
    def projected(t,k):
        x=errors[k][t] if k in errors else np.nan
        return round(float(x),4) if np.isfinite(x) else None
    write_csv(out/'Projection.csv','帧'+''.join('|'+k+' '+unit for k in errors),
              ([t,*(projected(t,k) for k in errors)] for t in range(base.n)))
    info['projection_unit']=unit
    for event in frames:
        event['projection']={k:projected(event['frame'],k) for k in errors}
    if 'fingers' in info:
        info['fingers']['max_wrist_deg']={s:max((r['per_control_deg'].get(s+'Hand',0.) for r in frames),default=0.) for s in 'LR'}
    if best:
        info['protected_frames']=load(folder/str(best)/'Protected.json')
    save(out/'Action.json',info)
    _csv(out,rows,intervals,history,frames,peaks,keys)
    timing_fields=('evaluate','mesh','pose_camera','between_ticks','batches','requested_wait','scheduler_overhead')
    write_csv(out/'Timing.csv','轮次|帧数|采样总秒|切帧及依赖图秒|网格秒|骨骼及镜头秒|计时器间隔秒|批次数|请求等待秒|调度额外秒|并行复查秒|下一轮求解与读写秒|采样完成后复查秒|BVH构建累计秒|BVH更新累计秒',
              ([s['step'],s['samples'],s['capture_seconds'],
                *(s['capture_detail'][k] for k in timing_fields),
                s['scan_seconds'],s['solve_seconds'],s['review_tail_seconds'],
                *[sum(s['bvh'][prefix+key] for prefix in ('','area_'))/1.e9
                  for key in ('build_ns','refit_ns')]] for s in history))
    by_frame=[[] for _ in original]
    for e in rows: by_frame[e['frame']].append(e)
    plot=[[max((v['area']*.01 for v in frame.values() if v['policy']=='strict'),default=0.)
           for frame in pair] for pair in zip(original,final)]
    vectors={e['frame']:f"{e['joint']} 位移 {e['mm']:.1f} mm　{e['control']} 转角 {e['angle']:.1f}°" for e in frames}
    data=dict(format='character-collision-6',config=info,history=history,graph=EDGES,
              contact_rounds=contact_rounds,motion_frames=pack_motion(frames),
              intervals=intervals,peaks=peaks,rows=by_frame,plot=plot,vectors=vectors,
              kinds=KINDS,outcome=OUTCOME,groups=GROUP,policies=POLICY)
    data['trace']=[[e['per_joint_mm'].get(s+'Hand') for s in 'LR'] for e in frames]
    data['screen_delta']=[[projected(t,k) for k in ('LHand','RHand','HandPair','PalmPair')] for t in range(base.n)]
    save(out/'Report.json',data)
    save(out/'Motion.json',frames)
    # Store exact original and final measurements, including each connected
    # patch and containment hosts. Do not require a live Blender file to read.
    for which,i in [('Original',0),('Selected',best)]:
        save(out/(which+'.json'),dict(pairs=load(folder/str(i)/'Pairs.json'),
             patches=load(folder/str(i)/'Patches.json')))
    page=page_template()
    payload=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    playback.render_page(folder,out/'Review.html',page,payload,base,fit,cam,progress)
    (out/'Credits.txt').write_text(CREDIT+'\n',encoding='utf8')
    (out/'README.md').write_text(_markdown(info,history,rows,intervals,peaks)
                                 +'\n## 求解器署名\n\n'+CREDIT+'\n',encoding='utf8')
