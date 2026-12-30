"""Compact, frame-indexed skin patches and intersection segments for replay."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os
import numpy as np

from .contact import Detector
from .kinematics import Sample,unit,norm
from .patches import PatchMap


def extract(data,t,patches):
    """Save the same patches used for the report, including wholly contained parts."""
    faces=[]
    segments=[]
    for patch in patches:
        if patch['kind']=='joint':
            continue
        suffix='a' if patch['side']==patch['a'] else 'b'
        ids=patch['faces_'+suffix]
        points=data.x[t,data.f[t,ids]]
        area=.5*norm(np.cross(points[:,1]-points[:,0],points[:,2]-points[:,0]))
        sel=(area>1e-8)&(patch['values_'+suffix][:,0]>.35*area)
        if sel.any(): faces.append(ids[sel])
        hits=patch['hits']
        if len(hits):
            radius=unit(np.cross(hits['na'],hits['nb']))*hits['length'][:,None]*.5
            segments.append(np.stack((hits['a']-radius,hits['a']+radius),axis=1))
    return (np.asarray(np.unique(np.concatenate(faces)),dtype='<i4') if faces else np.empty(0,'<i4'),
            np.ascontiguousarray(np.concatenate(segments),dtype='<f4') if segments else np.empty((0,2,3),'<f4'))


def compact(patches):
    for e in patches:
        for name in ('faces_a','faces_b','values_a','values_b','hits'):
            e.pop(name,None)
    return patches


def write(directory,marks):
    arrays={}
    for k,name in enumerate(('faces','lines')):
        parts=[item[k] for item in marks]
        arrays[name]=np.concatenate(parts,axis=0)
        arrays[name+'_start']=np.r_[0,np.cumsum([len(p) for p in parts],dtype=np.int64)]
    old=Path(directory)/'Overlay.npz'
    tmp=old.with_suffix('.new')
    with tmp.open('wb') as fh: np.savez(fh,**arrays)
    tmp.replace(old)


class Overlay:
    def __init__(self,directory):
        with np.load(Path(directory)/'Overlay.npz',allow_pickle=False) as z:
            self.faces=z['faces']
            self.lines=z['lines']
            self.face_start=z['faces_start']
            self.line_start=z['lines_start']

    def frame(self,t):
        a,b=self.face_start[t:t+2]
        i,j=self.line_start[t:t+2]
        return self.faces[a:b],self.lines[i:j]


def rebuild(directory,spacing=1.35,progress=None):
    """Read legacy 0.3 captures without touching the original rig or its animation."""
    d=Sample(directory)
    pm=PatchMap(d,step=spacing)
    det=Detector(d.f[0],d.weld,d.region)
    def one(i):
        h=det.contacts(d.x[i],d.f[i])
        return extract(d,i,pm.measure(i,h,detail=True))
    items=[]
    with ThreadPoolExecutor(max_workers=min(6,os.cpu_count() or 1)) as pool:
        for t,marks in enumerate(pool.map(one,range(d.n)),1):
            items.append(marks)
            if progress and (t%30==0 or t==d.n):
                progress(t,d.n)
    write(directory,items)
