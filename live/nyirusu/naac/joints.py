"""Local joint folds vs. contacts between independent body parts."""
import numpy as np
from .kinematics import norm, unit, mul

LABELS = ('External', 'Axilla', 'Elbow', 'Hip', 'Knee', 'Fingers', 'Face', 'Seam')
DISPLAY = ('跨部位', '腋下', '肘部', '髋部', '膝盖', '同手', '头部自身', '接缝精度')


class JointMap:
    """Each side of a contact must lie in the same rest-pose joint neighbourhood."""
    def __init__(self, data):
        self.d = d = data
        self.zones = {}
        centers = d.x[0, d.f[0]].mean(1)
        self.dist = {}
        for side in 'LR':
            thigh, shin, foot = (side+k for k in ('Thigh','Shin','Foot'))
            arm, fore, hand = (side+k for k in ('Arm','Fore','Hand'))
            for k, origin, other, groups, limit in [
                (1, arm, fore, ['Torso',arm], .70),
                (2, fore, arm, [arm,fore], .71),
                (3, thigh, shin, ['Hip',thigh,'Torso'], .66),
                (4, shin, thigh, [thigh,shin], .67)]:
                if origin not in d.tags or other not in d.tags: continue
                pivot = d.pivot(origin)[0]
                scale = max(float(norm(pivot-d.pivot(other)[0])), 1.e-3)
                length = norm(centers-pivot)/scale
                self.zones[side,k] = (length < limit) & np.isin(d.region,groups)
                self.dist[side,k] = length

    def classify(self, frame, h, separate_seams=True):
        d = self.d
        a,b = h['i'],h['j']
        labels = np.zeros(len(a), np.int8)
        sides = np.zeros(len(a), np.int8)
        sdist = np.full(len(a), np.inf)
        for (s,k),mask in self.zones.items():
            dist = self.dist[s,k]
            distance = np.maximum(dist[a],dist[b])
            here = mask[a]&mask[b]&(distance < sdist)
            if k==3:
                here &= ~((d.region[a]=='Torso') & (d.region[b]=='Torso'))
            labels[here] = k
            sdist[here] = distance[here]
            sides[here] = 1 if s=='L' else -1
        for s in 'LR':
            sel = (d.region[a]==s+'Hand') & (d.region[b]==s+'Hand')
            labels[sel] = 5
            sides[sel] = 1 if s=='L' else -1
        labels[(d.region[a]=='Head') & (d.region[b]=='Head')] = 6
        if separate_seams:
            labels[t_junctions(d,frame,h)] = 7
        return labels, sides


def t_junctions(d, frame, h, tolerance=.001):
    # A duplicated seam vertex plus an edge midpoint from local subdivision.
    # Keep these records and their raw counts. A tiny unrelated contact is NOT a seam.
    a, b = d.f[frame,h['i']], d.f[frame,h['j']]
    share = (d.weld[a][:,:,None] == d.weld[b][:,None,:]).any((1,2))
    sel = np.flatnonzero(share & (h['length']>0))
    mask = np.zeros(len(a), bool)
    if not len(sel): return mask
    def touches(x,f,g):
        p = x[f][:,:,None]
        q = x[g][:,None]
        u = np.roll(q,-1,axis=2)-q
        r = p-q
        s = (r*u).sum(-1)/np.maximum((u*u).sum(-1),1e-15)
        return ((s > .01)&(s < .99)&(norm(r-s[...,None]*u)<tolerance)).any((1,2))
    f,g = a[sel], b[sel]
    for a,b in ((f,g),(g,f)):
        mask[sel] |= touches(d.x[0],a,b)&touches(d.x[frame],a,b)
    return mask


def penetration(x, first, second):
    """Separating-axis translation depth (mm) for a pair of intersecting triangles.
    Half is a lower bound on maximum point travel when both triangles can move.
    """
    a,b = x[first], x[second]
    e,f = np.roll(a,1,axis=1)-a, np.roll(b,1,axis=1)-b
    normal = np.stack([np.cross(e[:,0],e[:,1]),np.cross(f[:,0],f[:,1])],1)
    axes = np.concatenate([normal, np.cross(e[:,:,None],f[:,None,:]).reshape(len(e),9,3)],1)
    valid = norm(axes)>1.e-9
    axes = unit(axes)
    va = np.einsum('nij,nkj->nik',axes,a)
    vb = np.einsum('nij,nkj->nik',axes,b)
    right = vb.max(-1) - va.min(-1)
    left = va.max(-1) - vb.min(-1)
    depth = np.where(valid, np.minimum(left,right),np.inf)
    i = np.arange(len(e))
    j = depth.argmin(1)
    n = axes[i,j]*np.where(right[i,j]<=left[i,j],1.,-1.)[:,None]
    return depth[i,j], n
