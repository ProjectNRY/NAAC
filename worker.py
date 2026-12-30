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
from .contact import Detector
from .kinematics import Sample, norm
from . import markers
from .patches import PatchMap
from .anatomy import records, severity, changed, EDGES
from .motion import MotionFit, movers
from .priority import summarize


def save(path,data):
    tmp=path.with_suffix('.new')
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf8')
    tmp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def read_series(folder):
    return [{(e['a'],e['b']):e for e in rows} for rows in load(folder/'Pairs.json')]


def measure(d,progress,spacing):
    pm=PatchMap(d,step=spacing)
    det=Detector(d.f[0],d.weld,d.region)
    def one(t):
        h=det.contacts(d.x[t],d.f[t])
        patches=pm.measure(t,h,detail=True)
        overlay=markers.extract(d,t,patches)
        return records(pm,t,h,patches),markers.compact(patches),overlay
    rows,patches,marks=[],[],[]
    with ThreadPoolExecutor(max_workers=min(6,os.cpu_count() or 1)) as pool:
        for i,(frame,areas,overlay) in enumerate(pool.map(one,range(d.n)),1):
            rows.append(frame)
            patches.append(areas)
            marks.append(overlay)
            if i%15==0 or i==d.n: progress('全身复查',i,d.n)
    markers.write(d.src,marks)
    return rows,patches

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
    return dict(cross=count(primary,'crossing'),danger=count(primary,'danger'),
                watch=count(primary,'watch'),all_cross=count(events,'crossing'),
                far_cross=count([e for e in primary if e['distance']>2],'crossing'),
                far_danger=count([e for e in primary if e['distance']>2],'danger'),
                joint=count([e for e in events if e['kind']=='joint'],'crossing'),
                axilla=count([e for e in events if e['kind']=='axilla'],'crossing'),
                new_cross=count(new,'crossing'),new_danger=count(new,'danger'),
                worse_cross=count(worse,'crossing'),
                largest_cm2=max((e['area']*.01 for e in primary),default=0.))


def cost(series,original):
    # Include transitions. No camera or named animation is part of the score.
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


def run(folder,step):
    start=time.perf_counter()
    def progress(name,i=0,n=0):
        save(folder/'Worker.json',dict(step=step,phase=name,done=i,total=n))
    progress('读取采样')
    config=load(folder/'Run.json')
    src=folder/str(step)
    d=Sample(src)
    base=Sample(folder/'0') if step else d
    if step: base.assert_same(d)
    series,patches=measure(d,progress,config['spacing'])
    save(src/'Pairs.json',[list(g.values()) for g in series])
    save(src/'Patches.json',patches)
    original=read_series(folder/'0') if step else series
    stats=metrics(series,original,config['motion_start'])
    stats.update(step=step,cost=cost(series,original),samples=d.n,
                 area_bands=summarize(patches,config['motion_start']),
                 capture_seconds=d.meta['seconds'],scan_seconds=time.perf_counter()-start)
    best=step
    if step:
        history=[load(folder/str(i)/'Metrics.json') for i in range(step)]
        best=min([*history,stats],key=lambda e:e['cost'])['step']
        previous=read_series(folder/str(step-1)) if step>1 else original
        changes=[(t,*k,changed(previous[t].get(k),e)) for t,g in enumerate(series)
                 for k,e in g.items() if severity(e)>=2 and changed(previous[t].get(k),e) in ('new','worse')]
        save(src/'Regressions.json',changes)
        stats['new_vs_previous']=sum(1 for *_,c in changes if c=='new')
    stats['best']=best
    stats['next']=False
    stats['reason']='达到迭代上限'
    if step<config['iterations']:
        progress('联合求解骨骼')
        # Keep the best complete take, but also feed a new regression into
        # the next proposal so an intermediate conflict can be repaired.
        prior={}
        if step:
            with np.load(src/'Edits.npz') as z: prior={k:z[k] for k in z.files}
        protected=np.array([frame.get(('LHand','RHand'),{}).get('finger_contact',False)
                            for frame in series],dtype=bool)
        if step:
            protected[np.asarray(load(src/'Protected.json'),dtype=np.intp)]=True
        stats['protected_frames']=int(protected.sum())
        fit=MotionFit(d,base,series,config['controls'],prior,step+1,protected=protected)
        edits=fit.plan()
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
        run(folder,int(sys.argv[2]))
