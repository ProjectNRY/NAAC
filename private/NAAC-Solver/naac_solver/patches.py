# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Rank individual areas of skin inside another moving segment, in millimetres.

Real intersection curves seed partial patches. Fully engulfed segments use
a separate open-surface winding check. Analysis-only boundary fans
are never rendered, listed as intersections, or counted as source surface.
"""
import ctypes as ct
import os
from threading import local
from collections import defaultdict
import numpy as np
from .native import kernels
from .kinematics import norm
from .regions import _labels, t_junctions

_LIB = None


def core():
    global _LIB
    if _LIB is None:
        lib = kernels()
        lib.cc_patches.argtypes = [ct.c_int]*3 + [ct.c_double] + [ct.c_void_p]*4 + [ct.c_int, ct.c_void_p]
        lib.cc_patches.restype = ct.c_int
        _LIB = lib
    return _LIB.cc_patches


def _boundaries(f):
    # Keep the winding of the outside surface. Splits at a T-junction give
    # a short triangular loop and must not get bridged to a different hole.
    edges = np.vstack([f[:, :2], f[:, 1:], f[:, [2, 0]]])
    edges = edges[edges[:, 0] != edges[:, 1]]
    counts = defaultdict(int)
    for a, b in edges.tolist():
        if counts.get((b, a), 0):
            counts[b, a] -= 1
        else:
            counts[a, b] += 1
    graph = defaultdict(list)
    for (a, b), n in counts.items():
        if n:
            graph[a].extend([b]*n)
    loops = []
    for a in tuple(graph):
        for b in list(graph[a]):
            if b not in graph[a]:
                continue
            for c in graph.get(b, ()):
                if a in graph.get(c, ()):
                    loops.append(np.asarray((a,b,c),np.int32))
                    graph[a].remove(b)
                    graph[b].remove(c)
                    graph[c].remove(a)
                    break
    for a in tuple(graph):
        while graph[a]:
            walk, where = [a], {a: 0}
            while walk:
                i = walk[-1]
                if not graph.get(i):
                    if len(walk) == 1:
                        break
                    raise ValueError("分区边界无法闭合，请检查网格朝向")
                j = graph[i].pop()
                if j not in where:
                    where[j] = len(walk)
                    walk.append(j)
                    continue
                loop = walk[where[j]:]
                if len(loop) >= 3:
                    loops.append(np.asarray(loop, np.int32))
                while walk[-1] != j:
                    del where[walk.pop()]
                if len(walk) == 1 and not graph[j]:
                    break
    return loops


class Shell:
    def __init__(self, selected, f0, rest):
        self.faces = selected
        self.local = np.full(len(f0), -1, np.int32)
        self.local[selected] = np.arange(len(selected))
        fs = f0[selected]
        self.vertices = np.unique(fs)
        loops = _boundaries(fs)
        self.loops = tuple(len(p) for p in loops)
        direct = [p[::-1] for p in loops if len(p)==3]
        holes = [p for p in loops if len(p)>3]
        self.small = np.array(direct, np.int32).reshape(-1,3)
        self.caps = np.array([(b,a) for p in holes for a,b in zip(p, np.roll(p,-1))],
                             np.int32).reshape(-1,2)
        self.lengths = np.asarray([len(p) for p in holes],np.int32)
        self.begin = np.cumsum(self.lengths)-self.lengths
        self.repeat = np.repeat(np.arange(len(holes)), self.lengths)
        x = rest[fs]
        side = self.surface(rest,fs)
        a,b,c = (side-side[0,0]).transpose(1,0,2)
        self.reversed = np.einsum('ij,ij->',a,np.cross(b,c)) < 0
        self.area0 = float(.5*norm(np.cross(x[:,1]-x[:,0],x[:,2]-x[:,0])).sum())

    def surface(self, x, faces):
        real = x[faces]
        if not self.loops:
            return real
        if len(self.caps):
            edges = x[self.caps]
            centers = np.add.reduceat(edges[:,0],self.begin,axis=0)/self.lengths[:,None]
            return np.vstack((real,x[self.small],np.concatenate((edges,centers[self.repeat,None]),axis=1)))
        return np.vstack((real,x[self.small]))


def _sample(src, other, nreal, ids, step, slot=-1, stats=None):
    cut = np.zeros(len(src), np.uint8)
    cut[ids] = 1
    out = np.empty((len(src),9))
    err = core()(len(src),len(other),nreal,step,src.ctypes.data,other.ctypes.data,
                 cut.ctypes.data,out.ctypes.data,int(slot),None if stats is None else stats.ctypes.data)
    if err:
        raise ValueError(f"接触面积计算错误 {err}")
    return out


def _islands(ids,cuts,faces,bridges=()):
    """Match entire edges, including the two edge halves at a split seam."""
    chosen = np.union1d(ids,cuts)
    original = len(chosen)
    if len(bridges):
        chosen = np.r_[chosen,np.arange(len(faces),len(faces)+len(bridges))]
        faces = np.vstack((faces,bridges))
    f = faces[chosen]
    e = np.vstack([f[:, :2], f[:, 1:], f[:, [2, 0]]])
    e.sort(axis=1)
    key = (e[:,0].astype('i8')<<32) | e[:,1]
    perm = np.argsort(key)
    good = np.diff(key[perm])==0
    adj = np.column_stack((perm[:-1][good],perm[1:][good])) % len(chosen)
    lab = _labels(len(chosen),adj)
    return chosen[:original],lab[:original]


def _winding(points,triangles):
    a,b,c=(triangles[None,:,:]-points[:,None,None,:]).transpose(2,0,1,3)
    def dot(u,v):
        return np.einsum('...i,...i->...',u,v)
    x,y,z=norm(a),norm(b),norm(c)
    return np.arctan2(dot(a,np.cross(b,c)),x*y*z+dot(a,b)*z+dot(b,c)*x+dot(c,a)*y).sum(1)/(2*np.pi)


class PatchMap:
    """Generate disjoint cut-seeded components and measure both sides separately."""
    def __init__(self, data, step=1.35, *, joint_source=None, provisional=False):
        self.d = data
        self.step = float(step)
        self.reuse = os.environ.get("NAAC_BVH_REBUILD") != "1"
        self.local = local()
        self.region = np.where(data.region=='Hip', 'Torso', data.region)
        self.names, self.parts = np.unique(self.region, return_inverse=True)
        self.parts = self.parts.ravel()
        f0 = data.weld[data.f[0]]
        self.shells = [Shell(np.flatnonzero(self.parts==k),f0,data.x[0])
                       for k in range(len(self.names))]
        self.rest = data.x[0,data.f[0]].mean(1)
        self.joints = self._joint_table(joint_source,provisional)
        self.adjacent=[np.array([frozenset((a,b)) in self.joints for b in self.names])
                       for a in self.names]
        core()

    def matches_joints(self, full):
        """Check the complete pose track without rebuilding identical F0 shells."""
        return self._joint_table(full).keys()==self.joints.keys()

    def _joint_table(self,joint_source=None,provisional=False):
        d=self.d if joint_source is None else joint_source
        result={}
        # Follow the PMX chain through twist, compensation and helper bones.
        # If the putative hinge cannot be verified, never relax its contacts.
        def articulates(child, parents):
            if child not in d.tags:
                return False
            i=d.tags[child]
            chain={d.tags[k] for k in parents if k in d.tags}
            primary={v for k,v in d.tags.items() if k in ('Hip','Chest','Torso','Head','Neck')
                     or k[1:] in ('Arm','Fore','Hand','Thigh','Shin','Foot')}
            cur=d.parents[i]
            seen=set()
            while cur>=0 and cur not in seen:
                if cur in chain:
                    # A static opening is not evidence that the joint is fixed.
                    # A streaming scan is provisional until the full track has
                    # confirmed precisely this set of articulated neighbours.
                    if provisional: return True
                    local=d.basis[:,i,:3,:3]
                    # Rotation and translation at a deforming joint are both valid.
                    parent=d.parents[i]
                    relative=d.r[:,parent].transpose(0,2,1)@d.r[:,i]
                    return bool(np.max(abs(relative-relative[0]))>1.e-4 or
                                np.max(abs(local-local[0]))>1.e-4 or
                                np.max(abs(d.basis[:,i,:3,3]-d.basis[0,i,:3,3]))>1.e-6)
                if cur in primary:
                    break
                seen.add(cur)
                cur=d.parents[cur]
            return False
        for s in 'LR':
            for parent,child,end,name in (
                    ('Torso',s+'Arm',s+'Fore','Shoulder'),
                    (s+'Arm',s+'Fore',s+'Hand','Elbow'),
                    (s+'Fore',s+'Hand',s+'Fore','Wrist'),
                    ('Torso',s+'Thigh',s+'Shin','Hip'),
                    (s+'Thigh',s+'Shin',s+'Foot','Knee'),
                    (s+'Shin',s+'Foot',s+'Shin','Ankle')):
                parents=('Torso','Chest','Hip') if parent=='Torso' else (parent,)
                if end in d.tags and articulates(child,parents):
                    p=d.pivot(child)[0]
                    size=float(norm(d.pivot(end)[0]-p))
                    if size>.1:
                        result[frozenset((parent,child))]=(name,p,size,s)
        if 'Head' in d.tags and articulates('Neck',('Torso','Chest')):
            p=d.pivot('Neck')[0]
            result[frozenset(('Head','Torso'))]=('Neck',p,2*float(norm(d.pivot('Head')[0]-p)),'')
        return result

    def _classification(self, first, second, a, b, lengths, samples):
        d=self.d
        joint=self.joints.get(frozenset((first,second)))
        if not joint:
            return 'independent','',None
        name,pivot,size,s=joint
        left,right=self.rest[a],self.rest[b]
        extent=np.maximum(norm(left-pivot),norm(right-pivot))/size
        # Opposite sides of a bent hinge can be far apart in the rest pose.
        order=np.argsort(extent)
        end=np.searchsorted(np.cumsum(lengths[order]),.90*lengths.sum())
        quantile=float(extent[order[min(end,len(order)-1)]])
        # A whole limb may be engulfed, leaving only a small cut near the pivot.
        # Use the extent of the interior as well as the actual intersection curve.
        for ids, weights in samples:
            if weights.sum() <= 1.e-8:
                continue
            distance=norm(self.rest[ids]-pivot)/size
            order=np.argsort(distance)
            end=np.searchsorted(np.cumsum(weights[order]),.90*weights.sum())
            quantile=max(quantile,float(distance[order[min(end,len(order)-1)]]))
        local=quantile<.50
        if name=='Shoulder' and local:
            # Keep the underside of the shoulder strict, including short creases.
            torso=left if first=='Torso' else right
            if 'Torso' in d.tags and 'Neck' in d.tags:
                up=d.pivot('Neck')[0]-d.pivot('Torso')[0]
                if np.average((torso-pivot)@up,weights=lengths)<0:
                    return 'axilla',name,quantile
            else:
                return 'axilla',name,quantile
        return ('joint' if local else 'extended'),name,quantile

    def _contained(self,t,h,detail):
        """Screen for whole segments inside a different skin without a cut.

        Probe all available regions, including a boundary between two regions.
        Bounding boxes only reject candidates. Require both open-surface winding
        at widely separated vertices and full coverage on a closed analysis shell.
        """
        d=self.d
        x=d.x[t]
        lo,hi=[],[]
        for sh in self.shells:
            v=x[sh.vertices]
            lo.append(v.min(0))
            hi.append(v.max(0))
        lo,hi=np.array(lo),np.array(hi)
        ia,ib=self.parts[h['i']],self.parts[h['j']]
        rows=[]
        for a,sh in enumerate(self.shells):
            overlap=(np.minimum(hi[a],hi)>np.maximum(lo[a],lo)).all(1)
            overlap[a]=False
            excluded=self.adjacent[a]
            overlap[excluded]=False
            partners=np.flatnonzero(overlap)
            if not len(partners):
                continue
            actual=np.r_[ib[ia==a],ia[ib==a]]
            if overlap[actual].any():
                continue
            if np.any(lo[a]<lo[partners].min(0)-.01) or np.any(hi[a]>hi[partners].max(0)+.01):
                continue
            v=x[sh.vertices]
            probes=v[np.unique(np.r_[v.argmin(0),v.argmax(0)])]
            contains=((probes[:,None]>=lo[partners]-.01)&(probes[:,None]<=hi[partners]+.01)).all(2)
            if not contains.any(1).all():
                continue
            partners=partners[contains.any(0)]
            # Do not count an open cap alone as a containing surface.
            sel=np.concatenate([self.shells[k].faces for k in partners])
            tris=x[d.f[t,sel]]
            if np.min(np.abs(_winding(probes,tris)))<.55:
                continue
            f=d.weld[d.f[t]]
            source=x[f[sh.faces]]
            full=.5*norm(np.cross(source[:,1]-source[:,0],source[:,2]-source[:,0])).sum()
            if full<=1.e-8:
                continue
            parts=[]
            for k in partners:
                s=self.shells[k]
                closed=s.surface(x,f[s.faces])
                if s.reversed:
                    closed=closed[:,::-1].copy()
                vals=_sample(source,closed,len(s.faces),np.empty(0,np.int32),self.step,stats=self.local.stats)
                if vals[:,0].sum()>full*.001:
                    parts.append((vals[:,0].sum(),int(k)))
            if not parts:
                continue
            parts.sort(reverse=True)
            other=self.shells[parts[0][1]] if len(parts)==1 else Shell(
                np.sort(np.concatenate([self.shells[k].faces for _,k in parts])),
                d.weld[d.f[0]],d.x[0])
            closed=other.surface(x,f[other.faces])
            if other.reversed:
                closed=closed[:,::-1].copy()
            values=_sample(source,closed,len(other.faces),np.empty(0,np.int32),self.step,stats=self.local.stats)
            if values[:,0].sum()<.9999*full:
                continue
            u,w=sorted((a,parts[0][1]))
            row=dict(frame=int(t),a=str(self.names[u]),b=str(self.names[w]),kind='contained',
                     joint='',extent=None,side=str(self.names[a]),area=float(full),
                     depth=float(values[:,1].max()),length=0.,contact_pairs=0,
                     center=(values[:,3:6].sum(0)/full).tolist(),
                     hosts=[str(self.names[k]) for _,k in parts])
            for suffix,k in (('a',u),('b',w)):
                src=k==a
                row['area_'+suffix]=float(full) if src else 0.
                row['cap_'+suffix]=float(values[:,2].sum()) if src else 0.
                row['depth_'+suffix]=row['depth'] if src else 0.
                if detail:
                    row['hits']=h[:0]
                    row['faces_'+suffix]=sh.faces if src else sh.faces[:0]
                    row['values_'+suffix]=values if src else values[:0]
            rows.append(row)
        return rows

    def measure(self, t, hits=None, *, detail=False, physical_hits=None):
        d=self.d
        stats=self.local.stats=np.zeros(5,np.uint64)
        reuse=self.reuse and np.array_equal(d.f[t],d.f[0])
        h=d.hits(t) if hits is None else hits
        h=h[h['length']>0]
        if len(h):
            h=h[~t_junctions(d,t,h)]
        ia,ib=self.parts[h['i']],self.parts[h['j']]
        n=len(self.names)
        pair=np.minimum(ia,ib)*n+np.maximum(ia,ib)
        x=d.x[t]
        f=d.weld[d.f[t]]
        surfaces={}
        # A muted intersection still rules out complete containment. Never
        # seed an actionable patch with it or mistake it for a closed shell.
        physical = h
        if physical_hits is not None:
            physical = physical_hits[physical_hits['length'] > 0]
            physical = physical[~t_junctions(d,t,physical)]
        rows=self._contained(t,physical,detail)
        def geometry(k):
            if k not in surfaces:
                shell=self.shells[k]
                v=shell.surface(x,f[shell.faces])
                if shell.reversed:
                    v=v[:,::-1].copy()
                surfaces[k]=np.ascontiguousarray(v,dtype='f8')
            return surfaces[k]
        for q in np.unique(pair):
            a,b=divmod(int(q),n)
            if a==b:
                continue
            idx=np.flatnonzero(pair==q)
            first,second=str(self.names[a]),str(self.names[b])
            i,j=h['i'][idx],h['j'][idx]
            forward=ia[idx]==a
            left=np.where(forward,i,j)
            right=np.where(forward,j,i)
            sa,sb=self.shells[a],self.shells[b]
            ka,kb=sa.local[left],sb.local[right]
            ma,mb=len(sa.faces),len(sb.faces)
            ra=_sample(geometry(a)[:ma],geometry(b),mb,ka,self.step,b if reuse else -1,stats)
            rb=_sample(geometry(b)[:mb],geometry(a),ma,kb,self.step,a if reuse else -1,stats)
            fa,la=_islands(np.flatnonzero(ra[:,0]>0),ka,f[sa.faces],sa.small)
            fb,lb=_islands(np.flatnonzero(rb[:,0]>0),kb,f[sb.faces],sb.small)
            lb+=len(fa)
            links=np.column_stack((la[np.searchsorted(fa,ka)],lb[np.searchsorted(fb,kb)]))
            joined=_labels(len(fa)+len(fb),links)
            components=joined[links[:,0]]
            for island in np.unique(components):
                sub=components==island
                hits_idx=idx[sub]
                ha,hb=left[sub],right[sub]
                aa=fa[joined[la]==island]
                bb=fb[joined[lb]==island]
                va,vb=ra[aa],rb[bb]
                am,bm=va[:,0].sum(),vb[:,0].sum()
                area=max(am,bm)
                deep=va if am>=bm else vb
                length=h['length'][hits_idx]
                center=(va[:,3:6].sum(0)+vb[:,3:6].sum(0))/(am+bm) if area>0 else (
                    np.average(h['a'][hits_idx],axis=0,weights=length))
                kind,joint,extent=self._classification(first,second,ha,hb,length,
                    ((sa.faces[aa],va[:,0]),(sb.faces[bb],vb[:,0])))
                row=dict(frame=int(t),a=first,b=second,kind=kind,joint=joint,extent=extent,
                         side=first if am>=bm else second,area=float(area),
                         area_a=float(am),area_b=float(bm),cap_a=float(va[:,2].sum()),
                         cap_b=float(vb[:,2].sum()),depth_a=float(va[:,1].max()),
                         depth_b=float(vb[:,1].max()),depth=float(deep[:,1].max()),
                         length=float(length.sum()),center=center.tolist(),
                         contact_pairs=int(len(hits_idx)))
                if detail:
                    row.update(hits=h[hits_idx],faces_a=sa.faces[aa],faces_b=sb.faces[bb],
                               values_a=va,values_b=vb)
                rows.append(row)
        return sorted(rows,key=lambda z:-z['area'])
