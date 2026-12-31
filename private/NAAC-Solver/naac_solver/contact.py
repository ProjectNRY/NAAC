# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Full-body triangle contacts in world millimetres. Shared by UI and batch."""
import ctypes as ct
import os
from threading import local
import time

import numpy as np
from .native import kernels
from .regions import CN

_HIT = np.dtype([('i', 'i4'), ('j', 'i4'), ('d', 'f8'), ('length', 'f8'),
                 ('a', 'f4', 3), ('b', 'f4', 3), ('na', 'f4', 3), ('nb', 'f4', 3)])
_LIB = None


def _core():
    global _LIB
    if _LIB is None:
        lib = kernels()
        if _HIT.itemsize != 72:
            raise RuntimeError("碰撞模块版本不匹配，请重新构建")
        lib.cc_pairs.restype = ct.c_int
        lib.cc_pairs.argtypes = [ct.c_int] * 4 + [ct.c_double] + [ct.c_void_p] * 8 + [ct.c_int, ct.c_int, ct.c_void_p]
        _LIB = lib
    return _LIB.cc_pairs


class StaticNear:
    """Match every close face pair in a region to the same two F0 triangles.

    This is for display only. A single new pair, a smaller gap or a changed
    tessellation keeps the entire warning visible. Never filter intersections.
    """
    def __init__(self, faces, hits):
        self.gaps = {}
        self.triangles = {}
        for h in hits[(hits['length'] <= 0) & (hits['d'] < 2.)]:
            key = tuple(sorted((int(h['i']), int(h['j']))))
            self.gaps[key] = min(float(h['d']), self.gaps.get(key, 2.))
            for index in key:
                self.triangles[index] = tuple(sorted(faces[index]))

    def repeats(self, faces, hits):
        if not self.gaps or (hits['length'] > 0).any():
            return False
        close = hits[hits['d'] < 2.]
        if not len(close):
            return False
        for h in close:
            key = tuple(sorted((int(h['i']), int(h['j']))))
            gap = self.gaps.get(key)
            # Exported clearances use five decimal places in millimetres.
            if gap is None or round(float(h['d']), 5) < round(gap, 5):
                return False
            if any(tuple(sorted(faces[i])) != self.triangles[i] for i in key):
                return False
        return True


class Detector:
    """Only the topology of the neutral frame is used to identify neighbours."""

    def __init__(self, faces, weld, regions):
        self.call = _core()
        self.reuse = os.environ.get("NAAC_BVH_REBUILD") != "1"
        self.local = local()
        self.weld = np.ascontiguousarray(weld, dtype=np.int32)
        self.tags, ids = np.unique(regions, return_inverse=True)
        self.ids = np.ascontiguousarray(ids.ravel(), dtype=np.int32)
        self.n = len(self.tags)
        if (not self.n or self.weld.ndim != 1 or faces.shape != (len(self.ids), 3) or
                faces.min() < 0 or faces.max() >= len(self.weld) or self.weld.min() < 0 or
                self.weld.max() >= len(self.weld)):
            raise ValueError("无效的主体网格索引")
        t = self.weld[faces]
        e = np.column_stack((t.ravel(), t[:, [1, 2, 0]].ravel()))
        e = np.unique(np.vstack([e, e[:, ::-1]]), axis=0)
        self.ind = np.zeros(len(self.weld) + 1, dtype=np.int32)
        self.ind[1:] = np.bincount(e[:, 0], minlength=len(self.weld)).cumsum()
        self.edges = np.ascontiguousarray(e[:, 1], dtype=np.int32)
        # All pairs, including same-region folds, go through the crossing test.
        # Only clearances require opposing, locally non-adjacent surfaces.
        self.policy = np.full((self.n, self.n), 2, np.uint8)

    def contacts(self, positions, faces, radius=5.0):
        p = np.ascontiguousarray(positions, dtype=np.float64)
        f = np.ascontiguousarray(faces, dtype=np.int32)
        if p.shape != (len(self.weld), 3) or f.shape != (len(self.ids), 3):
            raise ValueError("网格采样与基准不匹配")
        size = 16384
        stats = np.zeros(6, np.uint64)
        self.local.stats = stats
        while True:
            hits = np.empty(size, dtype=_HIT)
            ptrs = [v.ctypes.data for v in (p, f, self.weld, self.ind, self.edges, self.ids, self.policy, hits)]
            n = self.call(len(p), len(f), len(self.edges), self.n, radius, *ptrs, size, self.reuse, stats.ctypes.data)
            if n < 0:
                raise ValueError(f"无效几何数据或索引，检测终止 ({n})")
            if n <= size:
                return hits[:n]
            size = n

    def scan(self, positions, faces, frame, objects, indices, *, save_hits=None, with_hits=False,
             reference=None):
        t = time.perf_counter()
        hits = self.contacts(positions, faces)
        elapsed = time.perf_counter() - t
        if save_hits is not None:
            np.save(save_hits, hits, allow_pickle=False)
        a, b = self.ids[hits["i"]], self.ids[hits["j"]]
        group = np.minimum(a, b) * self.n + np.maximum(a, b)
        rows = []
        for code in np.unique(group):
            subset = hits[group == code]
            cross = subset['length'] > 0
            near = (~cross) & (subset['d'] < 2.)
            first = subset[subset['length'].argmax() if cross.any() else subset['d'].argmin()]
            i, j = int(first['i']), int(first['j'])
            u, v = str(self.tags[code // self.n]), str(self.tags[code % self.n])
            name = CN[u] + ('自身' if u == v else ' / ' + CN[v])
            rows.append(dict(frame=int(frame), pair=u + '_' + v, name=name,
                             grade='相交' if cross.any() else ('不足 2 mm' if near.any() else '2–5 mm'),
                             distance=float(first['d']), crossings=int(cross.sum()),
                             length=float(subset['length'].sum()), near=int(near.sum()),
                             static_near=bool(reference and reference.repeats(faces, subset)),
                             object_a=str(objects[i]), triangle_a=int(indices[i]),
                             object_b=str(objects[j]), triangle_b=int(indices[j]),
                             midpoint=((first['a'] + first['b']) * .5).tolist()))
        rows.sort(key=lambda r: (-r['crossings'], r['distance'], r['pair']))
        report = dict(frame=int(frame), faces=len(faces), vertices=len(positions), seconds=elapsed,
                    crossings=sum(r['crossings'] for r in rows),
                    near_pairs=sum(r['distance'] < 2 and not r['crossings'] for r in rows),
                    rows=rows)
        return (report, hits) if with_hits else report
