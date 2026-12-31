# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Offline review of articulated contacts. Standalone NumPy + native library."""
import csv
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import defaultdict
from itertools import groupby
from .kinematics import Sample
from .patches import PatchMap

DISPLAY = {'Torso':'躯干与骨盆','Head':'头颈'}
for side,prefix in [('L','左'),('R','右')]:
    for key,title in dict(Arm='上臂',Fore='前臂',Hand='手',Thigh='大腿',Shin='小腿',Foot='足').items():
        DISPLAY[side+key]=prefix+title
CLASSES = dict(joint='活动关节局部',axilla='腋下',independent='独立部位',
               extended='延伸出关节',contained='完全没入')

def write_csv(path, header, rows):
    with Path(path).open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.writer(stream)
        writer.writerow(header.split('|'))
        writer.writerows(rows)


def pair(e):
    return e['a'],e['b']


def title(e):
    return ' / '.join(DISPLAY[k] for k in pair(e))


def runs(times):
    """Return contiguous inclusive intervals. Never silently bridge a missing frame."""
    for _,items in groupby(enumerate(times),key=lambda z:z[1]-z[0]):
        seq=[v for _,v in items]
        yield seq[0],seq[-1]


def peaks(rows, relaxed=False):
    return max_per_pair(p for p in rows if (p['kind']=='joint')==relaxed)


def max_per_pair(rows):
    ans={}
    for r in rows:
        key=pair(r)
        if key not in ans or ans[key]['area']<r['area']:
            ans[key]=r
    return ans


def ranked(series, start=0, threshold=0., relaxed=False):
    """The filter is for reporting only. Never discard the unscreened measurements."""
    by_pair=defaultdict(dict)
    for i in range(start,len(series)):
        for key,row in peaks(series[i],relaxed).items():
            if row['area']>0 and row['area']>=threshold*100:
                by_pair[key][i]=row
    events=[]
    for key,lookup in by_pair.items():
        for lo,hi in runs(sorted(lookup)):
            peak=max((lookup[t] for t in range(lo,hi+1)),key=lambda row:row['area'])
            events.append((lo,hi,peak))
    return sorted(events,key=lambda z:(-z[2]['area'],z[0],pair(z[2])))


def summarize(series,start,levels=(10,25,50,100,200)):
    result=[]
    for val in levels:
        frames=[i for i in range(start,len(series))
                if any(e['kind']!='joint' and e['area']>=val*100 for e in series[i])]
        result.append(dict(cm2=val,frames=len(frames),runs=len(list(runs(frames)))))
    return result


def _event_record(e):
    return [title(e),CLASSES[e['kind']],e['frame'],round(e['area']*.01,3),DISPLAY[e['side']],
            round(e['area_a']*.01,3),round(e['area_b']*.01,3),round(e['depth'],3),
            round(e['length'],3),round(e['cap_a']*.01,3),round(e['cap_b']*.01,3),
            *[round(c,3) for c in e['center']],e['a'],e['b'],
            ' / '.join(DISPLAY[k] for k in e.get('hosts',[]))]


def export(series,dest,start=0,threshold=0.):
    dest=Path(dest)
    dest.mkdir(exist_ok=True,parents=True)
    fields=('部位|分类|帧|单片较大侧cm²|较大侧|甲侧cm²|乙侧cm²|内部样点最大边界距mm|交线长度mm|'
            '甲侧近封口cm²|乙侧近封口cm²|中心Xmm|中心Ymm|中心Zmm|甲|乙|完全包含所在区域')
    write_csv(dest/'Patches.csv',fields,(_event_record(e) for g in series for e in g))
    for relaxed,name in [(False,'Priority'),(True,'JointReview')]:
        write_csv(dest/(name+'.csv'),'开始帧|结束帧|连续帧数|'+fields,
                  ([i,j,j-i+1,*_event_record(e)] for i,j,e in ranked(series,start,threshold,relaxed)))
    if start:
        write_csv(dest/'BeforeMotion.csv',fields,
                  (_event_record(e) for g in series[:start] for e in g))


def measure_capture(directory, motion_start=0, *, workers=None, step_mm=1.35, threshold_cm2=0.):
    """Call after batch.analyze(...,save_hits=True) or use the combined analyze() entry."""
    ts=time.perf_counter()
    d=Sample(directory)
    if not 0<=motion_start<d.n or not .05<=step_mm<=10 or threshold_cm2<0:
        raise ValueError('请检查正式动作起帧、交线采样间距与回看面积')
    job=PatchMap(d,step=step_mm)
    with ThreadPoolExecutor(max_workers=min(d.n,workers or min(5,os.cpu_count() or 1))) as pool:
        frames=list(pool.map(job.measure,range(d.n)))
    elapsed=time.perf_counter()-ts
    result=dict(frame_count=d.n,motion_start=motion_start,seconds=elapsed,
                step_mm=step_mm,threshold_cm2=threshold_cm2,area_bands=summarize(frames,motion_start),
                completely_inside=[i for i,g in enumerate(frames) if any(e['kind']=='contained' for e in g)])
    out=d.src/'Recheck'
    export(frames,out,motion_start,threshold_cm2)
    (out/'AreaMetrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    (out/'Patches.json').write_text(json.dumps(frames,ensure_ascii=False),encoding='utf8')
    return result
