"""Blender's bundled Python runs this numerical worker with no bpy access."""
import os
import sys
import json
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
    __package__=Path(__file__).resolve().parent.name

import numpy as np
from .contact import Detector, StaticNear
from .kinematics import Sample, norm
from . import markers
from .patches import PatchMap
from .anatomy import records, severity, changed, repeat_warning, EDGES
from .motion import MotionFit, movers
from .guidance import Screen
from .priority import summarize


def save(path,data):
    tmp=path.with_suffix('.new')
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf8')
    # Another process can be reading the old status on Windows.
    for attempt in range(12):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            if attempt==11:
                # Missing one UI update must not invalidate a complete sample.
                if path.name=='Worker.json': return
                raise
            time.sleep(.01)


def load(path,*,optional=False):
    # Windows may briefly deny opens while atomic replacement is in progress.
    # Progress reads are advisory. A missed one is retried on the next tick.
    for attempt in range(12):
        try:
            return json.loads(path.read_text(encoding='utf8'))
        except (PermissionError,FileNotFoundError):
            if optional: return None
            if attempt==11: raise
            time.sleep(.01)


def read_series(folder):
    return [{(e['a'],e['b']):e for e in rows} for rows in load(folder/'Pairs.json')]


def measure(d,progress,spacing,*,stream=False,base=None,clearance_normals=False):
    # Once available, use the full source track to initialise the joint map.
    # For an unknown clip start from structural pairs, never the first pose.
    pm=PatchMap(d,step=spacing,joint_source=base if stream else None,
                provisional=stream and base is None)
    det=Detector(d.f[0],d.weld,d.region)
    if stream:
        # The prefix contains complete rest geometry, weights and enough poses
        # for provisional joint classification. Read only published mesh rows.
        d.x=np.load(d.src/'Positions.npy',mmap_mode='r')
        d.f=np.load(d.src/'Faces.npy',mmap_mode='r')
        d.n=len(d.x)
    source=base if base is not None else d
    initial=det.contacts(source.x[0],source.f[0])
    reference=StaticNear(source.f[0],initial)
    def one(t):
        h=initial if not t and source is d else det.contacts(d.x[t],d.f[t])
        patches=pm.measure(t,h,detail=True)
        overlay=markers.extract(d,t,patches)
        return records(pm,t,h,patches,clearance_normals=clearance_normals,
                       reference=reference),markers.compact(patches),overlay
    rows,patches,marks=[],[],[]
    waiting=0.
    ready=0 if stream else d.n
    finished=not stream
    stamp=time.monotonic()
    with ThreadPoolExecutor(max_workers=min(6,os.cpu_count() or 1)) as pool:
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
            for frame,areas,overlay in pool.map(one,range(len(rows),ready)):
                rows.append(frame)
                patches.append(areas)
                marks.append(overlay)
                if len(rows)%15==0 or len(rows)==ready:
                    progress('全身复查',len(rows),d.n)
    if stream:
        # A control may be stationary throughout a clip or start moving due to
        # a repair. Only publish after checking the complete evaluated pose.
        full=Sample(d.src)
        verified=PatchMap(full,step=spacing)
        if set(verified.joints)!=set(pm.joints):
            progress('关节活动范围更新，重新复查',0,full.n)
            rows,patches,full,_,_=measure(full,lambda _,i,n:progress('关节变化，重新复查',i,n),
                                           spacing,base=base,clearance_normals=clearance_normals)
            return rows,patches,full,waiting,True
        d=full
    markers.write(d.src,marks)
    return rows,patches,d,waiting,False

def metrics(series,original,motion_start):
    events=[e for g in series[motion_start:] for e in g.values()]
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


def cost(series,original):
    # Include transitions and off-screen contacts in the physical score.
    total=0.
    for t,g in enumerate(series):
        for k,e in g.items():
            if not e['priority']: continue
            before=original[t].get(k)
            score=e['priority']
            if changed(before,e)=='new':
                score*=2.
            elif changed(before,e)=='worse':
                score+=max(0.,score-before['priority'])
            total+=score
    return total


def run(folder,step,*,stream=False):
    start=time.perf_counter()
    def progress(name,i=0,n=0):
        save(folder/'Worker.json',dict(step=step,phase=name,done=i,total=n))
    progress('读取采样')
    config=load(folder/'Run.json')
    src=folder/str(step)
    d=Sample(src,prefix=stream)
    base=Sample(folder/'0') if step else None
    if base and stream:
        if (not np.array_equal(base.bones,d.bones) or not np.array_equal(base.f[0],d.f[0])
                or not np.array_equal(base.region,d.region)):
            raise ValueError('动作副本的骨架或人体网格与原动作不一致')
    series,patches,d,waiting,rescanned=measure(d,progress,config['spacing'],stream=stream,base=base,
                                              clearance_normals=bool(step))
    if not step: base=d
    if step: base.assert_same(d)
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
    stats.update(step=step,cost=cost(series,original),samples=d.n,
                 area_bands=summarize(patches,config['motion_start']),
                 capture_seconds=d.meta['seconds'],scan_seconds=time.perf_counter()-start,
                 capture_detail=d.meta.get('timings'),
                 pipelined=stream,waiting_seconds=waiting,rescanned=rescanned,
                 screen=projection,screen_units='px' if screen.camera else 'mm')
    if step:
        previous=read_series(folder/str(step-1)) if step>1 else original
        changes=[(t,*k,changed(previous[t].get(k),e)) for t,g in enumerate(series)
                 for k,e in g.items() if severity(e)>=2 and changed(previous[t].get(k),e) in ('new','worse')]
        save(src/'Regressions.json',changes)
        stats['new_vs_previous']=sum(1 for *_,c in changes if c=='new')
    # Kept for existing report readers. Cost is diagnostic only.
    stats['best']=step
    stats['next']=False
    stats['reason']='达到迭代上限'
    if step<config['iterations']:
        progress('联合求解骨骼',0,100)
        # Continue from the latest measured pose, including its regressions.
        prior={}
        if step:
            with np.load(src/'Edits.npz') as z: prior={k:z[k] for k in z.files}
        protected=np.array([frame.get(('LHand','RHand'),{}).get('finger_contact',False)
                            for frame in series],dtype=bool)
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
                      fidelity=config.get('fidelity',.35),visual=config.get('visual',1.),screen=screen,
                      previous_risks=protected_pairs)
        edits=fit.plan(lambda i,n:progress('联合求解骨骼',i,n))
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
    save(src/'Metrics.json',stats)
    progress('本轮完成',d.n,d.n)


if __name__=='__main__':
    folder=Path(sys.argv[1])
    if sys.argv[2]=='report':
        from .review import publish
        last=int(sys.argv[3])
        def report_progress(phase,done,total):
            save(folder/'Worker.json',dict(step=last,phase=phase,done=done,total=total))
        publish(folder,last,progress=report_progress)
    else:
        run(folder,int(sys.argv[2]),stream='stream' in sys.argv[3:])
