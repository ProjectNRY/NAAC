# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Anatomical contact priority, independent of names and helper bone counts."""
from collections import defaultdict
from functools import lru_cache
import numpy as np
from .priority import DISPLAY
from .kinematics import norm
from .regions import t_junctions

# Directed relationships used only to assess how freely a pair can separate.
# The actual, evaluated parent chain and joint neighbourhood decide relaxation.
EDGES = {'Torso': ['Head']}
for _s in ('L','R'):
    EDGES['Torso'].extend(_s+p for p in ('Arm','Fore','Thigh'))
    for a,b in (('Arm','Fore'),('Fore','Hand'),('Thigh','Shin'),('Shin','Foot')):
        EDGES[_s+a] = [_s+b]


@lru_cache(None)
def branches(part):
    """Shortest directed path from each common origin to part, including itself."""
    dist = {part: 0}
    frontier = [part]
    while frontier:
        node = frontier.pop(0)
        for parent,children in EDGES.items():
            if node in children and parent not in dist:
                dist[parent] = dist[node]+1
                frontier.append(parent)
    return dist


@lru_cache(None)
def distance(a,b):
    p,q = branches(a), branches(b)
    return min(p[k]+q[k] for k in p.keys() & q.keys())


GRADES = ('clear','watch','danger','crossing')
LABELS = dict(clear='无命中', watch='观察', danger='危险距离', crossing='穿模')
KINDS = dict(independent='跨部位',joint='关节局部',extended='超出关节',
             axilla='腋下',contained='完全没入',same='分区内部',seam='接缝')
CHAINS = {s+p:s+kind for s in 'LR' for kind,parts in (
    ('Arm',('Arm','Fore','Hand')),('Leg',('Thigh','Shin','Foot'))) for p in parts}


def label(pair):
    a,b = pair
    return DISPLAY[a] + ('自身' if a==b else ' / '+DISPLAY[b])


def severity(e):
    if not e: return 0
    return GRADES.index(e['grade'])


def priority(e):
    """Largest connected patch dominates. Depth only breaks comparable areas."""
    if e['policy'] in ('local','reference','seam','same') or severity(e)<2:
        return 0.
    if e['grade']=='danger':
        size = (2.-e['gap'])*.02
    else:
        size = (.12 + e['area']*.01)*(1.+min(30.,e['depth'])/100.)
    tier = 1.4 if e['distance']>2 else 1.12 if e['distance']==2 else 1.
    return size*tier*(.1 if e['policy']=='soft' else 1.)


def policy(kind, frame, area, share):
    if not frame: return 'reference'
    if kind in ('same','seam'): return kind
    if kind=='joint':
        # Normal folding is local AND articulated. Only substantial folds get
        # a gentle request, scaled to the smaller region on the actual body.
        return 'soft' if share>=.12 and area>=100. else 'local'
    return 'strict'


def classify_near(pm, a,b, i,j):
    if a==b: return 'same'
    joint = pm.joints.get(frozenset((a,b)))
    if not joint: return 'independent'
    name, pivot, size, _ = joint
    if max(norm(pm.rest[i]-pivot),norm(pm.rest[j]-pivot))>=.50*size:
        return 'extended'
    if name=='Shoulder':
        d=pm.d
        torso=pm.rest[i if a=='Torso' else j]
        if 'Neck' not in d.tags or 'Torso' not in d.tags or (
                (torso-pivot)@(d.pivot('Neck')[0]-d.pivot('Torso')[0])<0):
            return 'axilla'
    return 'joint'


def finger_contact(data,frame,hits,contact):
    """Both hands must contribute finger-weighted faces to the same contact."""
    if contact is None or severity(contact)<2: return False
    ia,ib=hits['i'],hits['j']
    use=(hits['d']<2.)&(((data.region[ia]=='LHand')&(data.region[ib]=='RHand'))|
                       ((data.region[ia]=='RHand')&(data.region[ib]=='LHand')))
    if not use.any(): return False
    digits=[i for k,i in data.tags.items() if 'Digit' in k]
    if not digits: return False
    def influence(indices):
        vertices=data.f[frame,indices[use]]
        return data.weights[vertices[...,None],np.asarray(digits)].sum(2).mean(1)
    return bool(np.any((influence(ia)>=.25)&(influence(ib)>=.25)))


def finger_envelope(mask,fps):
    """Ramp wrist protection across neighbouring frames without abrupt limits."""
    fade=max(2,round(fps*.18))
    out=mask.astype(float)
    for i in range(1,min(fade,len(out))):
        weight=.5+.5*np.cos(np.pi*i/fade)
        out[:-i]=np.maximum(out[:-i],mask[i:]*weight)
        out[i:]=np.maximum(out[i:],mask[:-i]*weight)
    return out


def records(pm,t,h,patches,*,clearance_normals=False,reference=None):
    """Reduce to one actionable worst contact per frame/pair, preserving raw counts."""
    group=defaultdict(list)
    for e in patches:
        group[e['a'],e['b']].append(e)
    parts=pm.parts
    u,v=parts[h['i']],parts[h['j']]
    n=len(pm.names)
    pair_ids=np.minimum(u,v)*n+np.maximum(u,v)
    idx={}
    for code in np.unique(pair_ids):
        a,b=divmod(int(code),n)
        key=str(pm.names[a]),str(pm.names[b])
        idx[key]=np.flatnonzero(pair_ids==code)
    result={}
    for key in sorted(set(idx)|set(group)):
        a,b=key
        entries=group.get(key,[])
        patches_main=[e for e in entries if e['kind']!='joint']
        e=max(patches_main or entries,key=lambda r:r['area'],default=None)
        raw=h[idx[key]] if key in idx else h[:0]
        cut=raw[raw['length']>0]
        ncut=len(cut)
        if e:
            area,depth,kind,center=e['area'],e['depth'],e['kind'],e['center']
            grade,gap='crossing',0.
        else:
            area=depth=0.
            if ncut:
                seam=t_junctions(pm.d,t,cut)
                k=cut['length'].argmax()
                kind='seam' if seam.all() else ('same' if a==b else 'independent')
                center=cut['a'][k].tolist()
                grade,gap='crossing',0.
            else:
                closest=raw[raw['d'].argmin()]
                i,j=int(closest['i']),int(closest['j'])
                if pm.names[parts[i]]!=a: i,j=j,i
                kind=classify_near(pm,a,b,i,j)
                gap=float(closest['d'])
                grade='danger' if gap<2. else 'watch'
                center=((closest['a']+closest['b'])*.5).tolist()
        small=min(pm.shells[pm.names.tolist().index(k)].area0 for k in key)
        share=area/max(1.e-6,small)
        item=dict(frame=t,a=a,b=b,kind=kind,distance=distance(a,b),center=center,
                  area=float(area),depth=float(depth),share=share,crossings=ncut,
                  grade=grade,gap=gap,policy=policy(kind,t,area,share))
        item['priority']=priority(item)
        if (t and grade=='danger' and reference is not None
                and reference.repeats(pm.d.f[t],raw)):
            item['static_near']=True
        # Normal of B minus normal of A approximates the shortest direction
        # for separating A from B. Use the actual contact, not a fitted hull.
        if (item['priority'] or (clearance_normals and grade=='watch' and item['policy']=='strict')) and kind!='contained':
            if ncut:
                sign=np.where(pm.names[parts[cut['i']]]==a,1.,-1.)
                w=cut['length']/(1.+(norm(cut['a']-np.asarray(center))/22.)**2)
                axis=np.average((cut['nb']-cut['na'])*sign[:,None],axis=0,weights=w)
            else:
                axis=(closest['a']-closest['b'])*(1. if pm.names[parts[closest['i']]]==a else -1.)
            if norm(axis)>1.e-4: item['direction']=(axis/norm(axis)).tolist()
        result[key]=item
    hand=result.get(('LHand','RHand'))
    if hand:
        hand['finger_contact']=finger_contact(pm.d,t,h,hand)
    return result


def changed(before,after):
    """Classify independent from the solver's decision to attempt a repair."""
    a,b=severity(before),severity(after)
    if b>=2 and a<2: return 'new'
    if a>=2 and b<2: return 'resolved'
    if a<2 and b<2: return 'watch'
    if b>a: return 'worse'
    if b<a: return 'reduced'
    delta=(after['area']-before['area'] if b==3 else before['gap']-after['gap'])
    eps=.5 if b==3 else .005
    return 'worse' if delta>eps else 'reduced' if delta<-eps else 'unchanged'


def repeat_warning(before,after):
    """Only fold unchanged baseline warnings, never a regression or crossing."""
    return bool(before and after and before.get('static_near') and after.get('static_near')
                and before['grade']==after['grade']=='danger'
                and round(after['gap'],5)>=round(before['gap'],5))
