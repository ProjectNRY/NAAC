# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Human and machine-readable review of actually evaluated poses (not proxies)."""
from collections import Counter,defaultdict
from html import escape
from pathlib import Path
import json
import time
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
    return _pack_rows(_summary(original,measured,requested,controls,window),len(measured))


def _pack_rows(entries, count, *, current=False):
    index={}
    legend=[]
    rows=[[] for _ in range(count)]
    fields=('name','distance','kind','policy','state','result','before','after','static_near')
    if current:
        fields+=('before_kind','after_kind')
    for e in entries:
        key=(*e['pair'],*(e[k] for k in fields))
        code=index.get(key)
        if code is None:
            code=index[key]=len(legend)
            legend.append({k:e[k] for k in ('pair',*fields)})
        rows[e['frame']].append([code,e['before_area'],e['after_area'],e['before_gap'],
                                 e['after_gap'],e['priority'] if current else round(e['priority'],6)])
    return dict(legend=legend,rows=rows)


def viewer_payload(data):
    """The full precision, expanded report remains available in Report.json."""
    view={k:data[k] for k in ('config','history','warnings','contact_rounds','motion_frames',
                              'plot','kinds','outcome','groups','policies','trace','screen_delta')}
    view['contacts']=_pack_rows((e for row in data['rows'] for e in row),len(data['rows']),current=True)
    later=data['warnings']['later']
    if later:
        fields=list(dict.fromkeys(k for r in later for k in r))
        view['warnings']=dict(initial=data['warnings']['initial'],fields=fields,
                              later=[[r.get(k) for k in fields] for r in later])
    if not data['config'].get('preview'):
        view.update(motion_frames=[],trace=[],screen_delta=[])
    return json.dumps(view,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')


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


def _csv_text(value):
    # Spreadsheet readers must treat user-provided names as text.
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value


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
    drift_rows = []
    for step in history:
        drift = step.get('protected_drift')
        if not drift:
            continue
        if drift['mesh_frame'] is not None:
            drift_rows.append([step['step'], drift['mesh_frame'], '主体顶点', '', drift['mesh_mm'], ''])
        for row in drift['bones']:
            space = '世界姿态' if row['space'] == 'pose' else '局部变换'
            drift_rows.append([step['step'], row['frame'], space, _csv_text(row['bone']), row['mm'], row['degrees']])
    if drift_rows:
        write_csv(out/'ProtectedDrift.csv','轮次|峰值帧|检查项|骨骼|最大偏移mm|该帧转角度',drift_rows)

def _pending(e):
    return (not e['static_near'] and e['after'] in ('穿模','危险距离')
            and e['state'] in ('residual','untried','blocked'))


def _warning_report(folder, out, best, cam):
    """Retain all F0 face pairs and one example per later frame and body region."""
    from .playback import Projection
    projection = Projection(cam)
    initial = load(folder/'0'/'InitialCrossings.json', optional=True)
    if initial is None:
        baseline = load(folder/'0'/'Baseline.json', optional=True) or {}
        initial = baseline.get('baseline_locations', [])
    later = []
    for step in sorted({0, best}):
        for row in load(folder/str(step)/'SelfWarnings.json', optional=True) or []:
            later.append(dict(row, step=step))
    for group in (initial, later):
        for row in group:
            xy = projection.screen(np.asarray(row['midpoint']), row.get('frame', 0), 0)
            row['screen'] = (xy.astype(float) / 16.).tolist()

    def faces(r):
        for side in ('a', 'b'):
            yield _csv_text(r['object_'+side])
            yield _csv_text(r['material_'+side])
            yield r['polygon_'+side]
            yield r['triangle_'+side]
    write_csv(out/'InitialCrossings.csv',
              '部位|对象甲|材质甲|面甲|三角面甲|对象乙|材质乙|面乙|三角面乙|世界Xmm|世界Ymm|世界Zmm|交线长度mm',
              ([r['name'], *faces(r), *r['midpoint'], r['length']] for r in initial))
    write_csv(out/'SelfWarnings.csv',
              '轮次|帧|部位|新增对数|加重对数|示例对象甲|三角面甲|示例对象乙|三角面乙|世界Xmm|世界Ymm|世界Zmm|示例F0交线mm|示例当前交线mm',
              ([r['step'], r['frame'], r['name'], r['new'], r['worse'],
                _csv_text(r['object_a']), r['triangle_a'], _csv_text(r['object_b']), r['triangle_b'],
                *r['midpoint'], r['previous'], r['length']] for r in later))
    return dict(initial=initial, later=later)


def _markdown(info,history,rows,intervals,peaks,warnings):
    best=info['best']
    end=history[best]
    custom=info['range_mode']=='CUSTOM'
    scan_only=not info['iterations']
    start,stop=repair_bounds(info) if custom else (info['motion_start'],info['end'])
    span=f'F{start}' if start==stop else f'F{start}–F{stop}'
    if custom:
        history=[{**h,**h['selected']} for h in history]
        end=history[best]
    subset=[e for e in rows if start<=e['frame']<=stop and e['policy']=='strict']
    events=[e for e in intervals if _pending(e) and e['last']>=start]
    summary=Counter(e['state'] for e in subset)
    flow=info['flow']
    if scan_only:
        overview=f"本次任务针对原动作 `{info['action']}` 执行全段检测，未创建修复版动作。"
        scope_line=f"本次检测覆盖 F0–F{info['end']} 共 {info['end']+1} 个整数帧（帧率 {info['fps']:.3g} fps）。下表统计区间为 {span}，各阶段耗时覆盖全段求值。原动作曲线与手柄指纹为 `{info['source_hash']}`。"
    elif info['preview']:
        overview=f"原动作 `{info['action']}` 共完成 {len(history)-1} 轮修复复查，最终保留第 {best} 轮结果 `{info['preview']}`。"
        scope_line=f"每轮复查均覆盖 F0–F{info['end']} 共 {info['end']+1} 个整数帧（帧率 {info['fps']:.3g} fps）。下表统计区间为 {span}，各阶段耗时覆盖全段求值。原动作曲线与手柄指纹为 `{info['source_hash']}`。"
    else:
        rounds_done=len(history)-1
        overview=(f"原动作 `{info['action']}` 共完成 {rounds_done} 轮复查，未生成新的修改版本，沿用原动作。" if rounds_done
                  else f"原动作 `{info['action']}` 在初始检测后未生成新的修改版本，沿用原动作。")
        scope_line=f"复查覆盖 F0–F{info['end']} 共 {info['end']+1} 个整数帧（帧率 {info['fps']:.3g} fps）。下表统计区间为 {span}，各阶段耗时覆盖全段求值。原动作曲线与手柄指纹为 `{info['source_hash']}`。"
    lines=[
      '# NAAC-Solver 复核报告',
      '',
      '[打开交互式报告](Review.html) · [下载完整视频]('+info['playback']['video']+') · '
      '[逐帧图片]('+info['playback']['frame_dir']+'/)',
      '',
      '视频为原帧率的无标记回放。逐帧定位和红色透视层请打开网页查看。分享交互报告时请保留整个目录，包括 ReviewData.js、帧图和透视标记文件夹。',
      '',
      overview,
      '',
      scope_line]
    coverage = info.get('coverage')
    if coverage:
        issues = ['{}（{}）'.format(r['label'], '、'.join(r['warnings']))
                  for r in coverage['regions'] if r['warnings']]
        lines += ['', '## F0 蒙皮覆盖', '',
                  f"参与检测的主体共 {coverage['triangles']:,} 个三角面。"
                  "在[覆盖明细](Surface.json)中查看各部位的候选材质、入选面数与绑定规则。"]
        if coverage.get('topology'):
            lines.append(f"拓扑分析接合了 {coverage['topology']['joined_edges']:,} 条边，"
                         f"共使用 {coverage['ray_casts']:,} 条射线辅助选择表面。")
        if issues:
            lines.append('建议在 Blender 的「蒙皮绑定」中复核' + '、'.join(issues) + '。')
    drift = [f"- 第 {h['step']} 轮有 {h['protected_drift']['message']}" for h in history if h.get('protected_drift')]
    if drift:
        lines += ['', '## 保护帧求值偏差', '', *drift, '',
                  '[偏差明细](ProtectedDrift.csv)列出各轮主体顶点和各骨骼的最大偏移、对应帧及骨骼转角。']
    initial, later = warnings['initial'], warnings['later']
    if initial or later:
        lines+=['', '## 网格警告', '']
    if initial:
        lines+=[f"F0 有 {len(initial):,} 对三角面相交。求解器会跳过这些三角面组合。"
                "在[交互式报告](Review.html#F0)中展开「网格警告」，点击「定位」查看交点。", '',
                '| 部位 | 三角面对数 | 示例面编号 | 示例交线中点 XYZ（mm） |',
                '|---|---:|---|---|']
        for name, count in Counter(r['name'] for r in initial).items():
            r=next(row for row in initial if row['name']==name)
            xyz=', '.join(f'{v:.3f}' for v in r['midpoint'])
            lines.append(f"| {name} | {count} | {r['polygon_a']} / {r['polygon_b']} | {xyz} |")
        lines+=['', '[初始相交明细](InitialCrossings.csv)列出双方的对象、材质、面编号和世界坐标。'
                '在 Blender 回到 F0，先核对参考姿态，再检查标记附近是否有重复面、局部折叠或蒙皮权重异常。'
                '面编号从 0 开始，来自求值网格。修改器改变拓扑时请以回放标记和坐标为准。']
    if later:
        lines+=['', '新增的分区内部自交和加重的初始相交只警告，任务继续。'
                '同一对三角面的交线比 F0 增长超过 0.01 mm 时记为加重。'
                '[动作警告明细](SelfWarnings.csv)按帧和部位列出数量与示例位置。']
        for step in sorted({r['step'] for r in later}):
            frames={r['frame'] for r in later if r['step']==step}
            title='原动作' if step==0 else f'第 {step} 轮'
            lines.append(f"- {title}有 {len(frames):,} 帧出现网格警告，首次出现在 F{min(frames)}。")
    if custom:
        lines+=['',
                f"本次任务仅修正选区 {span}。选区之外另有 {end['outside']['cross']['frames']} 帧存在穿模、{end['outside']['danger']['frames']} 帧存在危险近距，均仅作复查而不修改。自 F{info['motion_start']} 起的整段统计记录在 [Iterations.csv](Iterations.csv) 中。"]
    lines+=[
      '',
      '## 各轮结果',
      '',
      '| 轮次 | 穿模帧 | 危险近距帧 | 远端穿模帧（图距 > 2） | 新增穿模组数 | 最大单片面积（cm²） | 采样（s） | 复查（s） | 下轮求解与读写（s） |',
      '|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for s in history:
        solve=s['solve_seconds']
        lines.append(f"| {s['step']} | {s['cross']['frames']} | {s['danger']['frames']} | {s['far_cross']['frames']} | {s['new_cross']['pairs']} | {s['largest_cm2']:.2f} | {s['capture_seconds']:.2f} | {s['scan_seconds']:.2f} | {solve:.2f} |")
    if any(s['pipelined'] for s in history):
        pipe_note='本次运行启用了流式并行处理，采样与复查阶段存在时间重叠；表中复查耗时已扣除等待采样帧的时长。'
        if not scan_only:
            pipe_note+='每行的「下轮求解与读写」耗时对应基于本轮结果生成下一轮候选动作的用时。'
        lines+=['',pipe_note]
    lines+=['','[Timing.csv](Timing.csv) 列出切帧、网格读取、骨骼与相机、批次等待等采样耗时。复查分项包括接触检测、基准匹配、穿入面积与汇总标记。累计秒按工作线程累加，不能直接与整轮用时相加。']
    if info.get('deferred_ik'):
        lines+=['',f"为保持先前已分离的跨部位接触，求解器共有 {info['deferred_ik']} 次暂缓了仅能通过同一末端 IK 控制器调整的相邻关节修正，详见 [Deferred.csv](Deferred.csv)。"]
    view=info.get('camera') or 'F0 正面正交视图'
    lines+=['','## 视图与运行汇总','']
    if scan_only:
        lines.append(f"参考视图为 `{view}`；报告中的回放画面采用基于 F0 解剖朝向生成的正面全身视图。")
    else:
        lines+=[f"投影引导视图为 `{view}`，偏离约束为 {info['fidelity']:.2f}，投影权重为 {info['visual']:.2f}。投影约束依据原动作逐帧计算，双手相对位置的保持权重随腕距与手部尺度自适应调整；报告中的回放画面统一采用正面全身视图。",
                '',f"逐帧投影偏移记录在 [Projection.csv](Projection.csv) 中，单位为 {end['screen_units']}。其中，`HandPair` 表示左右手腕连线向量的变化量，`PalmPair` 表示双手指骨中心连线向量的变化量（无指骨时改用手部网格中心）；目标点位于相机后方而无有效投影时留空。"]
    run_line=(f"全段检测总耗时 {info['wall_seconds']:.1f} 秒" if scan_only
              else f"检测与修复总耗时 {info['wall_seconds']:.1f} 秒")
    run_line+='（含后台进程启动、关键帧写入与数据通信，不含回放渲染与报告打包）'
    run_line+=('。' if scan_only else f"，结束原因：{history[-1]['reason']}。")
    lines+=['',run_line]
    playback=info['playback']
    lines+=['',f"回放以{playback['renderer']}生成，用时 {playback['seconds']:.2f} 秒，"
              f"平均每秒生成 {playback['render_fps']:.1f} 帧。"
              f"帧图保存和视频封装用时 {playback['publish_seconds']:.2f} 秒。"]
    if info.get('warmup'):
        ref=info['warmup']
        lines+=['',f"原动作预热采用 {ref['label']}，耗时 {ref['seconds']:.2f} 秒。"
                f"共 {ref['frames']} 帧获得可用方向，首轮向 {history[0].get('guided_pairs',0)} 组穿模提供方向参考。"]
        lines.extend('提示：'+s for s in ref['notes'])
    if scan_only:
        lines+=['',f"在统计区间 {span} 内，重点接触按「帧 × 部位对」计数：共检出重点穿模 {end['cross']['pairs']} 组（其中腋下 {end['axilla']['pairs']} 组）、危险近距 {end['danger']['pairs']} 组、观察区 {end['watch']['pairs']} 组；解剖图距大于 2 的跨部位组合包含 {end['far_cross']['pairs']} 组穿模与 {end['far_danger']['pairs']} 组危险近距。"]
    else:
        lines+=['',f"在统计区间 {span} 内，重点接触按「帧 × 部位对」计数：已达标 {summary['resolved']} 组，尝试后仍有风险 {summary['residual']} 组，缺少可用控制骨 {summary['blocked']} 组，尚未尝试 {summary['untried']} 组。",
                '',f"接触状态变化中，原有穿模已有 {flow['cross_to_danger']} 组分离但间距仍小于 2 mm（转为危险近距），原有危险近距仍有 {flow['danger_to_danger']} 组未达标，新增危险近距 {flow['new_danger']} 组；观察区共 {end['watch']['pairs']} 组，不计入待处理风险。",
                '',f"最终结果中，重点穿模共剩 {end['cross']['pairs']} 组（其中腋下 {end['axilla']['pairs']} 组）；解剖图距大于 2 的跨部位组合剩余 {end['far_cross']['pairs']} 组穿模与 {end['far_danger']['pairs']} 组危险近距。"]
    lines+=['', '## 待复核接触', '']
    important=[e for e in events if e['distance']>2]
    pending_rows=(important+[e for e in events if e['distance']<=2])[:12]
    compared=bool(best and info['preview'])
    if pending_rows:
        if compared:
            lines+=['| 帧段 | 部位 | 级别 | 图距 | 峰值帧 | 原面积 → 现面积（cm²） | 现间距（mm） |','|---|---|---|---:|---:|---:|---:|']
        else:
            lines+=['| 帧段 | 部位 | 级别 | 图距 | 峰值帧 | 穿入面积（cm²） | 最小间距（mm） |','|---|---|---|---:|---:|---:|---:|']
        for e in pending_rows:
            seg=f"F{e['first']}" if e['first']==e['last'] else f"F{e['first']}–F{e['last']}"
            grade='危险近距' if e['after']=='危险距离' else e['after']
            area_cell=f"{e['before_area']:.2f} → {e['after_area']:.2f}" if compared else f"{e['after_area']:.2f}"
            lines.append(f"| {seg} | {e['name']} | {grade} | {e['distance']} | F{e['frame']} | {area_cell} | {e['after_gap']:.3f} |")
    else:
        lines.append(f"统计区间 {span} 内无待复核的重点接触。")
    motion_peaks=[e for e in peaks if e['metric']=='mm'][:8]
    if not scan_only:
        lines+=['','## 动作改动幅度','']
        if motion_peaks:
            lines+=['| 帧 | 关节 | 最大位移（mm） | 单帧最大转角 | 控制骨 |','|---:|---|---:|---:|---|']
            for r in motion_peaks:
                lines.append(f"| F{r['frame']} | {r['joint']} | {r['mm']:.1f} | {r['angle']:.1f}° | {r['control']} |")
        else:
            lines.append('本次运行未产生骨骼动作改动。')
    method=[
        '- **相交与面积估算**：每帧先检测人体皮肤表面的真实三角面交线与完全没入情形，再按分区估算穿入另一区域内部的表面面积。对同一对部位，取最大连通穿入片在相交两侧中较大一侧的面积作为代表值。面积按表面采样估算，受分区开口、临时封口及采样间距影响。',
        '- **接触分级**：表面相交或完全没入记为「穿模」；表面未相交但法向相对且最小间距小于 2 mm 记为「危险近距」；间距在 2–5 mm 之间记为「观察区」，不计入待处理风险。「无命中」表示在 5 mm 搜索半径与朝向、邻接规则内未检出接触，对应间距留空。',
        '- **重点统计与去重**：重点统计包含跨部位、腋下及延伸出活动关节范围的接触；局部关节折叠、单一分区内部接触与网格接缝单独记录在逐帧明细表中。穿模帧数与危险近距帧数各自独立统计，同一帧的不同部位可同时计入两项。'+('' if scan_only else '报告中的「新增」均相对原动作计算，各轮相较上一轮的变化记录在 [IterationChanges.csv](IterationChanges.csv) 中。'),
        '- **解剖图距'+( '' if scan_only else '与编辑范围')+'**：人体解剖有向图以躯干为起点连接头颈及四肢各段（躯干直接指向头颈、上臂、前臂与大腿），两部位的图距为从最近共同上游节点到两者的最短有向路径长度之和。相邻部位是否按局部关节折叠归类，另依据实际关节活动情况与接触位置判定。'+('' if scan_only else '求解器仅修改可编辑的肢体骨骼通道，原始动作数据块保持不变。')]
    if not scan_only:
        method.append('- **动作偏移峰值**：[Review.csv](Review.csv) 分别按关节位移、控制骨局部转角与位移二阶差分排序，同一指标在相邻 0.4 秒窗口内仅保留峰值帧。关节位移基于求值后的关节中心世界坐标计算，转角为同一控制骨相对原动作的局部旋转差。')
    method.append('- **检测范围**：检测覆盖 F0 至场景末帧的全部整数帧（含补帧与关键帧插值区间），对象为角色自身皮肤表面，不包含帧间插值时刻、纯共面重叠与衣物模拟。')
    lines+=['','## 统计口径与检测范围','',*method]
    if info.get('archive'):
        clip=info['playback']
        playback_label='左右同步回放' if compared else '动作回放'
        arch=info['archive']
        if arch['before']==arch['after']:
            archive_line=f"动作归档文件 [Actions.blend](Actions.blend) 保存了动作 `{arch['before']}`，可在 Blender 中通过「文件 → 追加 → Actions.blend → Action」导入至结构匹配的骨架。"
        else:
            archive_line=f"动作归档文件 [Actions.blend](Actions.blend) 保存了原动作 `{arch['before']}` 与保留动作 `{arch['after']}`，可在 Blender 中通过「文件 → 追加 → Actions.blend → Action」导入至结构匹配的骨架。"
        lines+=['','## 动作存档与回放','',
                f"[{playback_label}](Review.html) 包含 {clip['frames']} 帧 {clip['renderer']} 渲染画面（分辨率 {clip['width']} × {clip['height']}，渲染耗时 {clip['seconds']:.1f} 秒）。浏览器内支持空格键播放或暂停、左右方向键逐帧切换以及 H 键开关红色透视层。红色透视层标示重点穿入区域的近似投影与表面交线；局部关节折叠、分区内部与接缝接触保留在碰撞明细中。",
                '',archive_line]
    if info.get('fingers') and not scan_only:
        hand=info['fingers']
        wrist=hand['max_wrist_deg']
        lines+=['','## 手指与手腕','',
                f"共识别 {hand['controls']} 根 MMD 手指骨骼，涉及 {hand['curves']} 条动作曲线、{hand['keys']:,} 个关键帧。经校验，保留动作与原动作的手指关键帧及左右手柄数据{'完全一致' if hand['unchanged'] else '存在差异'}。",
                '',
                f"整段动作中，手腕相对原动作的最大局部转角为左腕 {wrist['L']:.2f}°、右腕 {wrist['R']:.2f}°。手指校验仅核对 MMD 手指骨骼的局部曲线与手柄数据；手臂与手腕的旋转会改变整只手的空间位置与朝向，但不改变手指自身的局部曲线。"]
    if info.get('adaptive_flex') and info.get('elbow_review') is not None:
        e=info['elbow_review']
        lines+=['','## 屈肘补偿','',
                f"启用投影引导时，求解器允许肘部沿原动作已呈现的屈伸方向提供额外补偿。在统计区间 {span} 内，共有 {e['frames']} 帧的单侧或双侧肘部偏转超过常规上限 {e['limit_deg']:g}°，最大偏转角为 {e['peak_deg']:.2f}°。具体帧号及求值后的相对原动作偏转角记录在 [Elbows.csv](Elbows.csv) 中。"]
    if best and info['preview']:
        lines+=['','## 重建动作','',
                '如需依据报告数据重新生成修复版动作，请在结构匹配的骨架上启用原动作，于 Blender 侧栏依次选择「NAAC-Plugin → 工具 → 从报告重建」，并打开 [Repair.npz](Repair.npz)（需确保 [Action.json](Action.json) 位于同一目录）。插件在校验原始曲线、手柄及骨骼映射一致后，会生成对应的可编辑动作副本。']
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
    from .media import publish_media
    folder=Path(folder)
    info=load(folder/'Run.json')
    window=repair_bounds(info)
    custom=info['range_mode']=='CUSTOM'
    start,stop=window if custom else (info['motion_start'],info['end'])
    history=[load(folder/str(i)/'Metrics.json') for i in range(last+1)]
    if 'warmup' in history[0]:
        info['warmup']=history[0]['warmup']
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
    base=Sample(folder/'0')
    fit=Sample(folder/str(best)) if best else base
    if best: base.assert_same(fit)
    if 'fingers' in info:
        digits=[index for k,index in base.tags.items() if 'Digit' in k]
        if digits:
            info['fingers']['max_basis_delta']=float(np.max(abs(base.basis[:,digits]-fit.basis[:,digits])))
    cam=playback.prepare(folder,base,fit,progress)
    warnings=_warning_report(folder,out,best,cam)
    info['playback']={k:cam[k] for k in ('frames','width','height','fps','ext','renderer','seconds')}
    info['playback']['columns']=cam.get('columns',2)
    info['playback']['workers']=cam.get('workers',1)
    info['playback']['render_fps']=cam['frames']/max(cam['seconds'],1.e-6)
    frames_path=folder/'Frames'
    images=((frames_path/f"{t:06d}.{cam['ext']}").read_bytes() for t in range(base.n))
    media_start=time.perf_counter()
    info['playback'].update(publish_media(out,cam,images,progress))
    info['playback']['publish_seconds']=time.perf_counter()-media_start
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
    if info.get('coverage'):
        save(out/'Surface.json',info['coverage'])
    _csv(out,rows,intervals,history,frames,peaks,keys)
    timing_fields=('evaluate','mesh','pose_camera','between_ticks','batches','requested_wait','scheduler_overhead')
    scan_fields=('workers','initial_seconds','initial_hits','peak_records','contacts','baseline','patches','records')
    write_csv(out/'Timing.csv','轮次|帧数|采样总秒|切帧及依赖图秒|网格秒|骨骼及镜头秒|计时器间隔秒|批次数|请求等待秒|调度额外秒|并行复查秒|下一轮求解与读写秒|采样完成后复查秒|BVH构建累计秒|BVH更新累计秒|复查线程数|F0检测秒|F0命中数|单帧返回记录峰值|接触检测累计秒|基准匹配累计秒|穿入面积累计秒|汇总及标记累计秒|其中原动作预热秒|提供方向参考组数',
              ([s['step'],s['samples'],s['capture_seconds'],
                *(s['capture_detail'][k] for k in timing_fields),
                s['scan_seconds'],s['solve_seconds'],s['review_tail_seconds'],
                *[sum(s['bvh'][prefix+key] for prefix in ('','area_'))/1.e9
                  for key in ('build_ns','refit_ns')],
                *(s.get('scan_detail',{}).get(k) for k in scan_fields),
                s.get('warmup',{}).get('seconds',0.),s.get('guided_pairs',0)] for s in history))
    by_frame=[[] for _ in original]
    for e in rows: by_frame[e['frame']].append(e)
    plot=[[max((v['area']*.01 for v in frame.values() if v['policy']=='strict'),default=0.)
           for frame in pair] for pair in zip(original,final)]
    vectors={e['frame']:f"{e['joint']} 位移 {e['mm']:.1f} mm　{e['control']} 转角 {e['angle']:.1f}°" for e in frames}
    data=dict(format='character-collision-6',config=info,history=history,graph=EDGES,warnings=warnings,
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
    playback.render_page(out/'Review.html',page,viewer_payload(data),
                         playback.overlay_frames(base,fit,cam,progress),base.n)
    (out/'Credits.txt').write_text(CREDIT+'\n',encoding='utf8')
    (out/'README.md').write_text(_markdown(info,history,rows,intervals,peaks,warnings)
                                 +'\n## 求解器署名\n\n'+CREDIT+'\n',encoding='utf8')
