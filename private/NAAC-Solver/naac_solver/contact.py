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
        if hasattr(lib, 'cc_pairs_view'):
            lib.cc_pairs_view.restype = ct.c_int
            lib.cc_pairs_view.argtypes = ([ct.c_int]*4 + [ct.c_double] + [ct.c_void_p]*7 +
                [ct.POINTER(ct.c_void_p), ct.c_int, ct.c_void_p,
                 ct.c_void_p, ct.c_int, ct.c_void_p, ct.c_int])
        _LIB = lib
    return _LIB


def _pair_keys(hits, count):
    i, j = hits['i'], hits['j']
    return np.minimum(i, j).astype(np.int64)*count + np.maximum(i, j)


def _same_table(a, b):
    # Constant captures broadcast the exact same rows over the whole action.
    return a is b or (a.ctypes.data == b.ctypes.data and a.strides == b.strides
                      and a.shape == b.shape and a.dtype == b.dtype)


def _gap_units(gaps):
    """Match round(float(mm), 5), including representational half-way cases."""
    scaled = gaps*100000.
    units = np.rint(scaled)
    for i in np.flatnonzero(np.abs(units-scaled) == .5):
        units[i] = round(round(float(gaps[i]), 5)*100000.)
    return units


def crossing_locations(hits, regions, surface):
    """Every F0 intersection, in the original evaluated objects' numbering."""
    objects, ids = surface['objects'], surface['triangle_ids']
    polygons = surface.get('polygon_ids')
    materials = surface.get('materials')
    rows = []
    for h in hits[hits['length'] > 0]:
        i, j = int(h['i']), int(h['j'])
        if (regions[i], i) > (regions[j], j):
            i, j = j, i
        a, b = str(regions[i]), str(regions[j])
        row = dict(name=CN[a] + ('自身' if a == b else ' / ' + CN[b]),
                   length=float(h['length']), midpoint=((h['a'] + h['b']) * .5).tolist())
        for side, k in (('a', i), ('b', j)):
            row['object_' + side] = str(objects[k])
            row['triangle_' + side] = int(ids[k])
            row['polygon_' + side] = int(polygons[k]) if polygons is not None else None
            row['material_' + side] = str(materials[k]) if materials is not None else ''
        rows.append(row)
    return sorted(rows, key=lambda r: (r['name'], -r['length'], r['triangle_a'], r['triangle_b']))


class BaselineCrossings:
    """Immutable F0 triangle pairs shared by all frame workers and repair passes."""
    # Intersection-line length is in mm. Ignore sub-0.01 mm evaluation noise.
    tolerance = .01

    def __init__(self, faces, hits, regions):
        self.faces = faces
        self.regions = regions
        cuts = hits[hits['length'] > 0]
        keys = _pair_keys(cuts, len(faces))
        order = np.argsort(keys)
        self.keys = keys[order]
        self.lengths = cuts['length'][order]

    def select(self, frame, faces, raw):
        """Remove repeats before measuring patches. Keep new hits on either face."""
        reference = np.zeros(len(raw), dtype=np.float64)
        if len(self.keys):
            keys = _pair_keys(raw, len(self.faces))
            # Native contacts are in (i,j) order. Probe the smaller F0 set
            # when a dense region contributes thousands of clearance rows.
            if len(keys)>len(self.keys) and np.all(keys[1:]>keys[:-1]):
                pos = np.minimum(np.searchsorted(keys, self.keys), len(keys)-1)
                source = np.flatnonzero(keys[pos] == self.keys)
                matched = pos[source]
            else:
                pos = np.minimum(np.searchsorted(self.keys, keys), len(self.keys)-1)
                matched = np.flatnonzero(self.keys[pos] == keys)
                source = pos[matched]
            # A polygon can change its triangulation without changing slot IDs.
            if not _same_table(faces, self.faces):
                for side in ('i', 'j'):
                    ids = raw[side][matched]
                    same = np.all(np.sort(faces[ids], axis=1) == np.sort(self.faces[ids], axis=1), axis=1)
                    matched, source = matched[same], source[same]
            reference[matched] = self.lengths[source]
        # Never move the rig to correct an existing model defect, even if its
        # intersection length grows. Growth is a warning, not a repair target.
        muted = reference > 0
        repeated = int(np.count_nonzero(muted & (raw['length'] > 0)))
        active = raw
        guards = set()
        if muted.any():
            active = raw[~muted]
            # The proxy solver groups the hip with the torso. A baseline contact
            # can constrain regression but must not by itself request a gap.
            ii, jj = raw['i'][muted], raw['j'][muted]
            mixed = self.regions[ii] != self.regions[jj]
            for i, j in zip(ii[mixed], jj[mixed]):
                a, b = self.regions[i], self.regions[j]
                pair = tuple(sorted('Torso' if r == 'Hip' else str(r) for r in (a,b)))
                if pair[0] != pair[1]:
                    guards.add(pair)
        cuts = np.flatnonzero(raw['length'] > np.where(muted, reference + self.tolerance, 0.))
        warnings = []
        if len(cuts):
            a = self.regions[raw['i'][cuts]]
            b = self.regions[raw['j'][cuts]]
            # New cross-part contacts stay in the normal repair path. New
            # intra-region cuts and worsened baseline pairs only need a warning.
            same = (a == b) | (np.isin(a, ('Hip', 'Torso')) & np.isin(b, ('Hip', 'Torso')))
            groups = {}
            for k in cuts[same | muted[cuts]]:
                pair = tuple(sorted((str(self.regions[raw['i'][k]]), str(self.regions[raw['j'][k]]))))
                groups.setdefault(pair, []).append(k)
            for (left, right), ids in sorted(groups.items()):
                grown = int(np.count_nonzero(reference[ids]))
                k = ids[np.argmax(raw['length'][ids] - reference[ids])]
                hit = raw[k]
                name = CN[left] + ('自身' if left == right else ' / ' + CN[right])
                warnings.append(dict(frame=int(frame), name=name,
                                     new=len(ids)-grown, worse=grown,
                                     i=int(hit['i']), j=int(hit['j']),
                                     length=float(hit['length']), previous=float(reference[k]),
                                     midpoint=((hit['a'] + hit['b']) * .5).tolist()))
        return active, repeated, warnings, guards


class StaticNear:
    """Match every close face pair in a region to the same two F0 triangles.

    This is for display only. A single new pair, a smaller gap or a changed
    tessellation keeps the entire warning visible. Never filter intersections.
    """
    def __init__(self, faces, hits):
        self.faces = faces
        close = hits[(hits['length'] <= 0) & (hits['d'] < 2.)]
        keys = _pair_keys(close, len(faces))
        if len(keys)<2 or np.all(keys[1:] > keys[:-1]):
            self.keys = keys
            self.gaps = _gap_units(close['d'])
        else:
            self.keys, index = np.unique(keys, return_inverse=True)
            gaps = np.full(len(self.keys), 2.)
            np.minimum.at(gaps, index.ravel(), close['d'])
            self.gaps = _gap_units(gaps)

    def repeats(self, faces, hits):
        if not len(self.keys) or (hits['length'] > 0).any():
            return False
        close = hits['d'] < 2.
        if not close.any():
            return False
        keys = _pair_keys(hits, len(self.faces))[close]
        pos = np.searchsorted(self.keys, keys)
        if pos.max() == len(self.keys) or np.any(self.keys[pos] != keys):
            return False
        if np.any(_gap_units(hits['d'][close]) < self.gaps[pos]):
            return False
        if not _same_table(faces, self.faces):
            ids = np.unique(np.r_[hits['i'][close], hits['j'][close]])
            return np.array_equal(np.sort(faces[ids], axis=1),np.sort(self.faces[ids], axis=1))
        return True


class Detector:
    """Only the topology of the neutral frame is used to identify neighbours."""

    def __init__(self, faces, weld, regions):
        lib = _core()
        self.call = lib.cc_pairs
        self.buffered = getattr(lib, 'cc_pairs_view', None)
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
        t = self.weld[faces].astype(np.int64)
        a, b = t.ravel(), t[:, [1, 2, 0]].ravel()
        # Integer codes retain lexicographic neighbour order without sorting
        # a two-column structured array on every pass.
        size = len(self.weld)
        edges = np.unique(np.concatenate((a*size+b,b*size+a)))
        self.ind = np.zeros(len(self.weld) + 1, dtype=np.int32)
        self.ind[1:] = np.bincount(edges//size, minlength=size).cumsum()
        self.edges = np.ascontiguousarray(edges%size, dtype=np.int32)
        # All pairs, including same-region folds, go through the crossing test.
        # Only clearances require opposing, locally non-adjacent surfaces.
        self.policy = np.full((self.n, self.n), 2, np.uint8)

    def contacts(self, positions, faces, radius=5.0, *, motion_keys=None):
        p = np.ascontiguousarray(positions, dtype=np.float64)
        f = np.ascontiguousarray(faces, dtype=np.int32)
        if p.shape != (len(self.weld), 3) or f.shape != (len(self.ids), 3):
            raise ValueError("网格采样与基准不匹配")
        stats = np.zeros(6, np.uint64)
        self.local.stats = stats
        ptrs = [v.ctypes.data for v in (p, f, self.weld, self.ind, self.edges, self.ids, self.policy)]
        args = (len(p), len(f), len(self.edges), self.n, radius, *ptrs)
        if self.buffered is not None:
            view = ct.c_void_p()
            bounds = (None, -1, None, 0)
            if motion_keys is not None:
                cuts, near = (np.ascontiguousarray(keys, dtype=np.int64).ravel() for keys in motion_keys)
                bounds = (cuts.ctypes.data, len(cuts), near.ctypes.data, len(near))
            n = self.buffered(*args, ct.byref(view), self.reuse, stats.ctypes.data, *bounds)
            if n < 0 or (n and not view.value):
                raise ValueError(f"无效几何数据或索引，检测终止 ({n})")
            # The native view expires at the next contact query on this
            # thread. Own the records, including F0 and retained CLI results.
            hits = np.empty(n, dtype=_HIT)
            if n:
                ct.memmove(hits.ctypes.data, view, hits.nbytes)
            return hits
        # Libraries without the optional buffered query use caller-owned storage.
        size = getattr(self.local, 'capacity', max(16384, len(f)))
        while True:
            hits = np.empty(size, dtype=_HIT)
            n = self.call(*args, hits.ctypes.data, size, self.reuse, stats.ctypes.data)
            if n < 0:
                raise ValueError(f"无效几何数据或索引，检测终止 ({n})")
            if n <= size:
                return hits[:n]
            size = self.local.capacity = n + n//4

    def scan(self, positions, faces, frame, objects, indices, *, save_hits=None, with_hits=False,
             reference=None):
        t = time.perf_counter()
        hits = self.contacts(positions, faces)
        elapsed = time.perf_counter() - t
        if save_hits is not None:
            np.save(save_hits, hits, allow_pickle=False)
        report = self.summarize(hits, positions, faces, frame, objects, indices, elapsed, reference)
        return (report, hits) if with_hits else report

    def summarize(self, hits, positions, faces, frame, objects, indices, elapsed, reference):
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
        return report
