# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Analyze a captured motion, optionally while the producer is writing it."""
import os
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from .contact import BaselineCrossings, Detector, StaticNear, crossing_locations
from .kinematics import Sample, norm
from . import markers
from .patches import PatchMap
from .anatomy import records, severity, changed, repeat_warning
from .motion import MotionFit
from .guidance import Screen
from .priority import summarize
from .protection import check_protected_frames
from .jobs import load, save, repair_bounds


def read_series(folder):
    return [{(e['a'],e['b']):e for e in rows} for rows in load(folder/'Pairs.json')]


def measure(d,progress,spacing,*,stream=False,base=None,clearance_normals=False):
    # Once available, use the full source track to initialise the joint map.
    # For an unknown clip start from structural pairs, never the first pose.
    progress('建立人体分区',1,4)
    pm=PatchMap(d,step=spacing,joint_source=base if stream else None,
                provisional=stream and base is None)
    # Match records() exactly: Hip and Torso form one reporting region.
    # The unmerged names remain in the source for per-face warnings.
    progress('建立碰撞索引',2,4)
    det=Detector(d.f[0],d.weld,pm.region)
    if stream:
        # The prefix contains complete rest geometry, weights and enough poses
        # for provisional joint classification. Read only published mesh rows.
        d.x=np.load(d.src/'Positions.npy',mmap_mode='r')
        d.n=len(d.x)
    source=base if base is not None else d
    progress('定位 F0 初始相交',3,4)
    initial_start=time.perf_counter()
    initial=det.contacts(source.x[0],source.f[0])
    initial_seconds=time.perf_counter()-initial_start
    reference=StaticNear(source.f[0],initial)
    baseline=BaselineCrossings(source.f[0],initial,source.region)
    progress('全身复查',0,d.n)
    initial_stats = det.local.stats
    # Candidates with an unchanged F0 can share the exact hit list already
    # computed for this pass. Even in-tolerance movement gets its own query.
    same_f0 = source is d or (np.array_equal(source.f[0],d.f[0])
                              and np.array_equal(source.x[0],d.x[0]))
    motion_keys=(baseline.keys,reference.keys)
    counters = np.zeros(11, np.uint64)
    timings = np.zeros(4)
    peak_hits=0
    def one(t):
        start=time.perf_counter()
        faces=d.f[t]
        raw=initial if not t and same_f0 else det.contacts(d.x[t],faces,
                                                            motion_keys=motion_keys if t else None)
        contacted=time.perf_counter()
        if t:
            h,muted,warnings,guards=baseline.select(t,faces,raw)
            matched=time.perf_counter()
            patches=pm.measure(t,h,detail=True,physical_hits=raw if muted else None)
            stats=pm.local.stats
        else:
            # Keep F0 in the raw reference rows, outside repair and area targets.
            h,muted,warnings,patches,stats,guards=raw,0,[],[],np.zeros(5,np.uint64),()
            matched=contacted
        measured=time.perf_counter()
        overlay=markers.extract(d,t,patches)
        frame=records(pm,t,h,patches,clearance_normals=clearance_normals,reference=reference)
        detail=(contacted-start,matched-contacted,measured-matched,time.perf_counter()-measured)
        contacts=initial_stats if not t and same_f0 else det.local.stats
        return frame,markers.compact(patches),overlay,contacts,stats,muted,warnings,guards,detail,len(raw)
    rows,patches,marks=[],[],[]
    repeats,alerts=0,[]
    baseline_guards={}
    waiting=0.
    ready=0 if stream else d.n
    finished=not stream
    stamp=time.monotonic()
    workers=min(d.n,6,os.cpu_count() or 1)
    reported=stamp
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while len(rows)<d.n or not finished:
            if stream and not finished:
                marker=load(d.src/'Ready.json')
                count,finished=marker['ready'],marker['finished']
                if count<ready or count>d.n or (finished and count!=d.n):
                    raise ValueError('已发布采样范围异常')
                if count>ready: stamp=time.monotonic()
                ready=count
                if not finished and ready==len(rows):
                    if time.monotonic()-stamp>180:
                        raise TimeoutError('采样进度长时间未更新')
                    start=time.perf_counter()
                    time.sleep(.055)
                    waiting+=time.perf_counter()-start
                    continue
            for result in pool.map(one,range(len(rows),ready)):
                frame,areas,overlay,contacts,shells,muted,warnings,guards,detail,hits=result
                timings+=detail
                peak_hits=max(peak_hits,hits)
                for key in guards:
                    if key not in baseline_guards:
                        baseline_guards[key]=np.zeros(d.n,dtype=bool)
                    baseline_guards[key][len(rows)]=True
                repeats+=muted
                alerts.extend(warnings)
                counters[:6] += contacts
                counters[6:] += shells
                rows.append(frame)
                patches.append(areas)
                marks.append(overlay)
                now=time.monotonic()
                if now-reported>=.45 or len(rows)==ready:
                    progress('全身复查',len(rows),d.n)
                    reported=now
    if stream:
        # A control may be stationary throughout a clip or start moving due to
        # a repair. Only publish after checking the complete evaluated pose.
        full=Sample(d.src)
        if not pm.matches_joints(full):
            progress('关节活动范围更新，重新复查',0,full.n)
            rows,patches,full,_,_=measure(full,lambda _,i,n:progress('关节变化，重新复查',i,n),
                                           spacing,base=base,clearance_normals=clearance_normals)
            return rows,patches,full,waiting,True
        d=full
    d.bvh = dict(zip(('builds','refits','visited_nodes','tested_pairs',
                      'build_ns','refit_ns','area_builds','area_refits','area_reuses',
                      'area_build_ns','area_refit_ns'),map(int,counters)))
    d.scan_detail=dict(workers=workers,initial_seconds=initial_seconds,initial_hits=len(initial),
                       peak_records=peak_hits,buffered=det.buffered is not None,
                       **dict(zip(('contacts','baseline','patches','records'),map(float,timings))))
    markers.write(d.src,marks)
    # Also cover jobs started from an exported sample, without a UI inspection.
    with np.load(source.src/'Surface.npz',allow_pickle=False) as surface:
        if base is None:
            save(source.src/'InitialCrossings.json',crossing_locations(initial,source.region,surface))
        if alerts:
            objects,ids=surface['objects'],surface['triangle_ids']
            for row in alerts:
                for side,index in (('a','i'),('b','j')):
                    k=row.pop(index)
                    row['object_'+side]=str(objects[k])
                    row['triangle_'+side]=int(ids[k])
    save(d.src/'SelfWarnings.json',alerts)
    d.baseline_guards=baseline_guards
    d.crossing_summary=dict(baseline_crossings=len(baseline.keys),baseline_repeats=repeats,
                            self_warning_frames=len({r['frame'] for r in alerts}))
    return rows,patches,d,waiting,False

def metrics(series,original,motion_start,*,include=None):
    events=[e for t,g in enumerate(series) if t>=motion_start and (include is None or include(t))
            for e in g.values()]
    primary=[e for e in events if e['policy']=='strict']
    def count(data,grade):
        items=[e for e in data if e['grade']==grade]
        return dict(pairs=len(items),frames=len({e['frame'] for e in items}))
    def diff(e):
        return changed(original[e['frame']].get((e['a'],e['b'])),e)
    new=[e for e in primary if diff(e)=='new' or
         (e['grade']=='crossing' and severity(original[e['frame']].get((e['a'],e['b'])))<3)]
    worse=[e for e in primary if diff(e)=='worse' and
           severity(original[e['frame']].get((e['a'],e['b'])))==3]
    def repeat(e):
        return repeat_warning(original[e['frame']].get((e['a'],e['b'])),e)
    return dict(cross=count(primary,'crossing'),danger=count(primary,'danger'),
                alerts=count([e for e in primary if e['grade']=='danger' and not repeat(e)],'danger'),
                static_near=count([e for e in events if e['grade']=='danger' and repeat(e)],'danger'),
                watch=count(primary,'watch'),all_cross=count(events,'crossing'),
                far_cross=count([e for e in primary if e['distance']>2],'crossing'),
                far_danger=count([e for e in primary if e['distance']>2],'danger'),
                joint=count([e for e in events if e['kind']=='joint'],'crossing'),
                axilla=count([e for e in events if e['kind']=='axilla'],'crossing'),
                new_cross=count(new,'crossing'),new_danger=count(new,'danger'),
                worse_cross=count(worse,'crossing'),
                largest_cm2=max((e['area']*.01 for e in primary),default=0.))


def run(folder,step,*,stream=False):
    start=time.perf_counter()
    def progress(name,i=0,n=0):
        save(folder/'Worker.json',dict(step=step,phase=name,done=i,total=n))
    progress('读取采样',0,4)
    config=load(folder/'Run.json')
    first,last=repair_bounds(config)
    src=folder/str(step)
    d=Sample(src,prefix=stream)
    base=Sample(folder/'0') if step else None
    if base and stream:
        if (not np.array_equal(base.bones,d.bones) or not np.array_equal(base.f[0],d.f[0])
                or not np.array_equal(base.region,d.region)):
            raise ValueError('动作副本的骨架或人体网格与原动作不一致')
    series,patches,d,waiting,rescanned=measure(d,progress,config['spacing'],stream=stream,base=base,
                                              clearance_normals=bool(step))
    measured_at=time.perf_counter()
    published=load(src/'Ready.json',optional=True) or {}
    if d.n!=config['end']+1:
        raise ValueError('复查帧数与场景范围不符')
    drift=None
    if not step: base=d
    if step:
        base.assert_same(d)
        drift=check_protected_frames(base,d,first,last)
        if drift:
            print(f"警告：第 {step} 轮，{drift['message']}", flush=True)
    save(src/'Pairs.json',[list(g.values()) for g in series])
    save(src/'Patches.json',patches)
    original=read_series(folder/'0') if step else series
    screen=Screen(base)
    if config.get('camera') and not screen.camera:
        raise ValueError('未找到原动作的主采样摄像机轨迹')
    errors=screen.changes(d)
    projection={}
    for k,v in errors.items():
        values=v[config['motion_start']:]
        values=values[np.isfinite(values)]
        if len(values):
            projection[k]=dict(mean=float(values.mean()),peak=float(values.max()),
                               p95=float(np.percentile(values,95)))
    stats=metrics(series,original,config['motion_start'])
    stats.update(d.crossing_summary)
    if drift:
        stats['protected_drift']=drift
    stats.update(repair_start=first,repair_end=last,
                 selected=metrics(series,original,first,include=lambda t:t<=last),
                 outside=metrics(series,original,1,include=lambda t:t<first or t>last),
                 review_tail_seconds=max(0.,measured_at-published['published_at'])
                 if published.get('finished') and 'published_at' in published else None)
    stats.update(step=step,samples=d.n,
                 area_bands=summarize(patches,config['motion_start']),
                 capture_seconds=d.meta['seconds'],scan_seconds=time.perf_counter()-start,
                 capture_detail=d.meta['timings'],bvh=d.bvh,scan_detail=d.scan_detail,
                 pipelined=stream,waiting_seconds=waiting,rescanned=rescanned,
                 screen=projection,screen_units='px' if screen.camera else 'mm')
    if step:
        previous=read_series(folder/str(step-1)) if step>1 else original
        changes=[(t,*k,changed(previous[t].get(k),e)) for t,g in enumerate(series)
                 for k,e in g.items() if first<=t<=last and severity(e)>=2
                 and changed(previous[t].get(k),e) in ('new','worse')]
        save(src/'Regressions.json',changes)
        stats['new_vs_previous']=sum(1 for *_,c in changes if c=='new')
    stats['next']=False
    stats['reason']='达到迭代上限'
    if step<config['iterations']:
        from .reference import Reference
        source_hash=config.get('source_hash','')
        if not step:
            # measure() has joined the stream and returned the complete original.
            from .warmup import prepare
            stats['warmup']=prepare(folder,base,source_hash,progress)
        reference=Reference(folder,base.n,source_hash)
        progress('联合求解骨骼',0,100)
        # Continue from the latest measured pose, including its regressions.
        prior={}
        if step:
            with np.load(src/'Edits.npz') as z: prior={k:z[k] for k in z.files}
        protected=np.array([t>0 and frame.get(('LHand','RHand'),{}).get('finger_contact',False)
                            for t,frame in enumerate(series)],dtype=bool)
        if step:
            protected[np.asarray(load(src/'Protected.json'),dtype=np.intp)]=True
        stats['protected_frames']=int(protected.sum())
        # Remember all previous high-priority conflicts even after they leave
        # the detector's search radius. Include regressions of intermediate takes.
        protected_pairs=[set() for _ in series]
        for index in range(step):
            past=original if not index else previous if index==step-1 else read_series(folder/str(index))
            for t,frame in enumerate(past):
                protected_pairs[t].update(pair for pair,e in frame.items()
                    if e['policy']=='strict' and severity(e)>=2)
        fit=MotionFit(d,base,series,config['controls'],prior,step+1,protected=protected,
                      fidelity=config['fidelity'],visual=config['visual'],screen=screen,
                      previous_risks=protected_pairs,repair_range=(first,last),reference=reference)
        edits=fit.plan(lambda i,n:progress('联合求解骨骼',i,n))
        stats['guided_pairs']=sum(int(np.count_nonzero(np.any(v,axis=1))) for v in fit.intent.values())
        stats['guarded_ik']=len(fit.deferred)
        save(src/'Deferred.json',fit.deferred)
        stats['requested']=len(fit.requested)
        save(src/'Requested.json',fit.requested)
        stats['reason']='未发现可继续修复的部位，或受骨骼限制'
        if edits:
            delta=max(float(norm(value-prior.get(k,0.)).max()) for k,value in edits.items())
            if delta>1.e-6:
                dst=folder/str(step+1)
                dst.mkdir(exist_ok=True)
                save(dst/'Protected.json',np.flatnonzero(protected).tolist())
                np.savez(dst/'Edits.npz',**edits)
                stats['next']=True
                stats['reason']='下一轮'
            else:
                stats['reason']='候选未改变'
    stats['elapsed']=time.perf_counter()-start
    stats['solve_seconds']=stats['elapsed']-stats['scan_seconds']
    stats['scan_seconds']-=waiting
    if not stats['next']:
        framing_start=time.perf_counter()
        from .playback import camera
        progress('计算回放构图')
        save(folder/'View.json', camera(base,d))
        stats['framing_seconds']=time.perf_counter()-framing_start
    save(src/'Metrics.json',stats)
    progress('本轮完成',d.n,d.n)
