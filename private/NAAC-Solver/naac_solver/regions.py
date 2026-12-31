# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Identifiers and component labels for mesh captures."""

import numpy as np
from .kinematics import norm

CN = {"Head": "头壳与颈", "Torso": "躯干", "Hip": "髋部"}
for _s, _t in [('L', '左'), ('R', '右')]:
    for _part, _name in dict(Arm='肩与上臂', Fore='前臂', Hand='手', Thigh='大腿', Shin='小腿', Foot='足').items():
        CN[_s + _part] = _t + _name


def _labels(count, edges):
    """Disjoint sets without modifying the Blender mesh."""
    labels = np.arange(count, dtype=np.int32)
    while True:
        a, b = labels[edges[:, 0]], labels[edges[:, 1]]
        sel = a != b
        if not sel.any():
            return labels
        np.minimum.at(labels, np.maximum(a[sel], b[sel]), np.minimum(a[sel], b[sel]))
        while True:
            u = labels[labels]
            if np.array_equal(labels, u):
                break
            labels = u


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
