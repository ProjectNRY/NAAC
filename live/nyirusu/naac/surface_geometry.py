# SPDX-License-Identifier: GPL-3.0-or-later
"""F0 geometry shared by automatic selection and the coverage inspector."""
from time import perf_counter

import numpy as np

from .surface_sections import DIRECTIONS, RINGS, Sections, covered, direction_counts, frame, sufficient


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


def drain(steps):
    """Run the same preparation synchronously for non-timer API callers."""
    while True:
        try:
            next(steps)
        except StopIteration as end:
            return end.value


def seam_ids(p, precision=.005):
    return drain(_seams(p, precision))


def _seams(p, precision=.005):
    # Only sub-pixel duplicates of a UV seam are topological neighbours.
    # These IDs never override a test for an actual interior crossing.
    from mathutils.kdtree import KDTree
    tree = KDTree(len(p))
    for i, pos in enumerate(p):
        tree.insert(pos, i)
    tree.balance()
    edges = []
    start = perf_counter()
    for i, pos in enumerate(p):
        for _, j, _ in tree.find_range(pos, precision):
            if i < j:
                delta = pos-p[j]
                if delta @ delta <= precision ** 2:
                    edges.append((i, j))
        if i % 4096 == 4095 and perf_counter()-start >= .08:
            yield '匹配 F0 接缝', i+1, len(p)
            start = perf_counter()
    return _labels(len(p), np.asarray(edges, dtype=np.int32).reshape(-1, 2))


def _neighbors(welded, vertex_count, triangles, slots):
    """Preserve native manifold edges when overlapping layers share a seam."""
    v = welded.astype(np.int64)
    a, b = v.ravel(), v[:, (1, 2, 0)].ravel()
    codes = np.minimum(a, b)*vertex_count + np.maximum(a, b)
    order = np.argsort(codes)
    starts = np.flatnonzero(np.r_[True, np.diff(codes[order]) != 0, True])
    degree = np.diff(starts)
    matched = starts[:-1][degree == 2]
    first, second = order[matched], order[matched+1]
    oriented = a[first] == b[second]
    stats = dict(open_edges=int((degree == 1).sum()),
                 nonmanifold_edges=int((degree > 2).sum()),
                 reversed_edges=int((~oriented).sum()))
    first, second = first[oriented], second[oriented]
    # Two face variants can coincide along only part of their borders. A
    # four-way welded fan there must not cut a valid edge INSIDE either face.
    # Resolve only unambiguous pairs, never join across an unresolved fan.
    fan = order[np.repeat(degree > 2, degree)]
    recovered = []
    if len(fan):
        src = triangles.astype(np.int64, copy=False)
        x, y = src.ravel()[fan], src[:, (1, 2, 0)].ravel()[fan]
        native = np.minimum(x, y)*vertex_count + np.maximum(x, y)
        paired = np.zeros(len(fan), bool)
        for keys in ((native,), (slots[fan // 3], codes[fan])):
            order = np.lexsort(keys)
            change = np.logical_or.reduce([np.diff(key[order]) != 0 for key in keys])
            start = np.flatnonzero(np.r_[True, change, True])
            pair = start[:-1][np.diff(start) == 2]
            left, right = order[pair], order[pair+1]
            ok = (a[fan[left]] == b[fan[right]]) & ~paired[left] & ~paired[right]
            paired[left[ok]] = paired[right[ok]] = True
            recovered.append((fan[left[ok]], fan[right[ok]]))
        first = np.concatenate([first, *(x for x, _ in recovered)])
        second = np.concatenate([second, *(y for _, y in recovered)])
    stats['preserved_edges'] = sum(len(left) for left, _ in recovered)
    return first, second, stats


def _layer_keys(a, b):
    return (np.minimum(a,b).astype(np.int64) << 32) | np.maximum(a,b)


def _islands(welded, xyz, triangles, slots, normals, direct, area, overlapping):
    """Grow patches through compatible open borders before considering any rays."""
    first, second, stats = _neighbors(welded, len(xyz), triangles, slots)
    i, j = first // 3, second // 3
    # A second facial expression mesh can share a border AND a substantial
    # patch with the active one. Stitching at that border mixes both faces.
    if len(overlapping):
        cross = np.flatnonzero(slots[i] != slots[j])
        split = np.zeros(len(i), bool)
        split[cross] = np.isin(_layer_keys(slots[i[cross]],slots[j[cross]]),overlapping)
        stats['overlapping_edges'] = int(split.sum())
        first, second = first[~split], second[~split]
        i, j = first // 3, second // 3
    dot = (normals[i]*normals[j]).sum(1)
    # An inward fold should not get a free pass because it uses the same atlas.
    interior = (slots[i] == slots[j]) & (dot >= -.25)
    patch = _labels(len(welded), np.column_stack((i[interior], j[interior])))
    external = patch[i] != patch[j]
    join = ~external
    if external.any():
        # Assess a boundary as a whole. Only a compatible chain of at least
        # two paired edges can extend the shell into another patch.
        border = np.sort(np.column_stack((patch[i[external]], patch[j[external]])), axis=1)
        links, ids, count = np.unique(border, axis=0, return_inverse=True, return_counts=True)
        ids = ids.ravel()
        continuity = np.bincount(ids, weights=dot[external]) / count
        support = np.bincount(patch, weights=area*direct, minlength=len(patch))
        support /= np.maximum(np.bincount(patch, weights=area, minlength=len(patch)), 1.e-12)
        smooth = (count >= 2) & (continuity >= .55)
        smooth &= (np.min(support[links], axis=1) >= .04) | (continuity >= .90)
        join[external] = smooth[ids]
        patch = _labels(len(patch), links[smooth])[patch]

    _, owner = np.unique(patch, return_inverse=True)
    owner = owner.ravel()
    # Measure remaining open borders in mm. Counting triangle edges alone
    # penalizes a dense face much more than a coarse sleeve at the same seam.
    boundary = np.ones(len(welded)*3, dtype=bool)
    boundary[first[join]] = boundary[second[join]] = False
    edge = np.flatnonzero(boundary)
    face = edge // 3
    a = xyz[triangles[face, edge % 3]]
    b = xyz[triangles[face, (edge+1) % 3]]
    size = np.bincount(owner, weights=area)
    length = np.bincount(owner[face], weights=np.linalg.norm(b-a, axis=1), minlength=len(size))
    compactness = 1. / (1. + length / (4. * np.sqrt(size)))
    seams = external & join
    stats.update(islands=len(size), joined_edges=int(seams.sum()),
                 rejected_edges=int((external & ~join).sum()))
    joined = np.bincount(np.concatenate((i[seams], j[seams])), minlength=len(welded))
    return owner, compactness, joined, stats


def _probe(xyz, triangles, ids, axis, role):
    """Measure the closest layer only when the topology leaves a real choice."""
    from mathutils.bvhtree import BVHTree
    hits = np.full((RINGS, DIRECTIONS), -1, dtype=np.int32)
    _, basis, reach = frame(axis, role)
    angles = np.arange(DIRECTIONS) * (2*np.pi/DIRECTIONS)
    directions = np.column_stack((np.cos(angles), np.sin(angles))) @ basis.T
    used, local = np.unique(triangles[ids], return_inverse=True)
    tree = BVHTree.FromPolygons(xyz[used].tolist(), local.reshape(-1, 3).tolist(),
                                all_triangles=True)
    for ring, origin in enumerate(np.linspace(axis[0], axis[1], RINGS+2)[1:-1]):
        for column, direction in enumerate(directions):
            _, _, index, _ = tree.ray_cast(origin, direction, float(reach))
            if index is not None:
                hits[ring, column] = ids[index]
    return hits


# A broad sheet following the expected joints is stronger evidence of a body
# than an arbitrary component whose vertices inherit the same bone names.
_NEIGHBORS = {'Head': ('Torso',), 'Torso': ('Hip', 'Head', 'LArm', 'RArm'),
              'Hip': ('Torso', 'LThigh', 'RThigh')}
for _side in ('L', 'R'):
    for _chain in (('Torso', _side+'Arm', _side+'Fore', _side+'Hand'),
                   ('Hip', _side+'Thigh', _side+'Shin', _side+'Foot')):
        for _i in range(1, len(_chain)):
            _NEIGHBORS[_chain[_i]] = _chain[_i-1:_i] + _chain[_i+1:_i+2]


class SurfaceGeometry:
    """Index per-object arrays together without merging or renumbering source faces."""
    def __init__(self, meshes, axes):
        self.axes = axes
        self.ranges = []
        self.slots = []
        vertices = []
        triangles = []
        slot_ids = []
        vertex_offset = face_offset = 0
        for mesh in meshes:
            n = len(mesh.faces)
            self.ranges.append((mesh, slice(face_offset, face_offset+n)))
            vertices.append(mesh.xyz)
            triangles.append(mesh.faces + vertex_offset)
            slot_ids.append(mesh.materials + len(self.slots))
            self.slots.extend(mesh.slots)
            vertex_offset += len(mesh.xyz)
            face_offset += n
        self.xyz = np.vstack(vertices) if vertices else np.empty((0, 3))
        self.tri = np.vstack(triangles) if triangles else np.empty((0, 3), dtype=np.int32)
        self.slot = np.concatenate(slot_ids) if slot_ids else np.empty(0, dtype=np.int32)
        self.direct = self._field('direct', float)
        self.skull = self._field('skull', float)
        self.head_evidence = {}
        a, b, c = self.xyz[self.tri].transpose(1, 0, 2)
        n = np.cross(b-a, c-a)
        norm = np.linalg.norm(n, axis=1)
        self.area = .5 * norm
        self.normals = n / np.maximum(norm[:, None], 1.e-12)
        for mesh, section in self.ranges:
            if mesh.mirrored:
                self.normals[section] *= -1
        self.ambiguous = set()
        self.copies = None
        self.overlapping = ()
        self.duplicates = 0
        self.first_hits = np.zeros(len(self.slots), dtype=np.int32)
        self.duplicate_slots = np.zeros(len(self.slots), dtype=np.int32)
        self.joined_slots = np.zeros(len(self.slots), dtype=np.int32)
        self.topology = None
        self.sections = {}
        self.decisions = {}
        self.ray_casts = 0
        self.ray_seconds = self.section_seconds = self.topology_seconds = 0.

    def _field(self, key, dtype):
        if not self.ranges:
            return np.empty(0, dtype=dtype)
        return np.concatenate([getattr(m, key) for m, _ in self.ranges])

    def _unique(self, ids, roles, hints, visible):
        # Collapse matching triangles before counting incident edges. A copied
        # face material would otherwise make each seam non-manifold.
        # A PMX may collapse thousands of hidden vertices to the same point.
        # Merge exact copies first so the radius query stays bounded there.
        points, inverse = np.unique(self.xyz, axis=0, return_inverse=True)
        yield '匹配 F0 接缝', 0, len(points)
        seams = yield from _seams(points)
        weld = seams[inverse.ravel()[self.tri[ids]]]
        yield '去除重叠三角面'
        keys = np.sort(weld, axis=1)
        valid = (keys[:, 0] != keys[:, 1]) & (keys[:, 1] != keys[:, 2])
        ids, weld, keys = ids[valid], weld[valid], keys[valid]
        # Coincident surfaces belonging to different limbs may separate later.
        _, region_ids = np.unique(roles[ids], return_inverse=True)
        keys = np.column_stack((keys, region_ids.ravel()))
        priority = np.lexsort((ids, -hints[ids], -self.direct[ids], ~visible[ids]))
        # One stable sort of fixed-width integer keys. Avoid Python object
        # comparisons when a PMX contains hundreds of thousands of triangles.
        row = np.dtype((np.void, keys.shape[1]*keys.itemsize))
        packed = np.ascontiguousarray(keys[priority]).view(row).ravel()
        _, unique, inverse = np.unique(packed, return_index=True, return_inverse=True)
        chosen = np.sort(priority[unique])
        self.duplicates = len(ids) - len(chosen)
        if self.duplicates:
            self.copies = (ids[priority], inverse.ravel(), len(unique))
            ordered = ids[priority]
            winner = ordered[unique][inverse.ravel()]
            duplicate = np.flatnonzero((roles[ordered]=='Head') & (self.slot[ordered]!=self.slot[winner]))
            if len(duplicate):
                a = self.slot[ordered[duplicate]]
                b = self.slot[winner[duplicate]]
                layers, copies = np.unique(_layer_keys(a,b), return_counts=True)
                self.overlapping = layers[copies >= 3]
            self.duplicate_slots = (np.bincount(self.slot[ids], minlength=len(self.slots)) -
                                    np.bincount(self.slot[ids[chosen]], minlength=len(self.slots)))
        return ids[chosen], weld[chosen]

    def prefer_manual(self):
        """An explicitly chosen copy supersedes its coincident automatic original."""
        if self.copies is None:
            return
        ids, inverse, n = self.copies
        marked = self._field('manual', bool)[ids]
        if not marked.any():
            return
        # Keep one manually requested copy in the same deterministic order as
        # the automatic pass. A second overlapping rule must not double the skin.
        winners = np.full(n, len(ids), dtype=np.int64)
        np.minimum.at(winners, inverse[marked], np.flatnonzero(marked))
        drop = np.zeros(len(self.tri), dtype=bool)
        drop[ids] = (winners[inverse] < len(ids)) & (winners[inverse] != np.arange(len(ids)))
        for mesh, s in self.ranges:
            mesh.keep &= ~drop[s]
            mesh.manual &= ~drop[s]

    def _cuts(self, role, pool):
        """Reuse plane cuts after mask edits. Recut only if the user relabelled faces."""
        if role not in self.axes:
            return None
        cuts = self.sections.get(role)
        if cuts is None or not np.array_equal(cuts.pool, pool):
            start = perf_counter()
            cuts = Sections(self.xyz, self.tri, pool, self.axes[role], role)
            self.sections[role] = cuts
            self.section_seconds += perf_counter() - start
        return cuts

    def _ray_bonus(self, role, faces, owner, count):
        """One tree for all plausible layers. A first hit cannot vote for two layers."""
        start = perf_counter()
        hits = _probe(self.xyz, self.tri, faces, self.axes[role], role)
        self.ray_casts += hits.size
        valid = hits >= 0
        np.add.at(self.first_hits, self.slot[hits[valid]], 1)
        grid = np.full_like(hits, -1)
        grid[valid] = owner[hits[valid]]
        votes = np.bincount(grid[valid], minlength=count)
        wrap = np.zeros(count)
        for row in grid:
            wrap += covered(np.bincount(row[row >= 0], minlength=count))
        self.ray_seconds += perf_counter() - start
        # This bonus can break a close choice of layers, but cannot outweigh
        # a complete, broadly connected shell with a clear topology lead.
        return .20 * votes / grid.size + .10 * wrap / RINGS

    def _head_layers(self, faces, pieces, area, opacity):
        """Find the skin in front of the eye pivots, independently of the neck."""
        start, end = self.axes['Head']
        length = np.linalg.norm(end-start)
        up = (end-start)/length
        centers = self.xyz[self.tri[faces]].mean(axis=1) - start
        height = centers @ up
        radial = centers - height[:, None]*up
        radius = np.linalg.norm(radial, axis=1)
        cosine = np.einsum('ij,ij->i', radial, self.normals[faces])/np.maximum(radius, 1.e-9)
        nearby = (height > -.45*length) & (height < 1.45*length) & (radius < 1.65*length)
        # Normalize by the full patch area. Long hair that continues below
        # the shoulders should gain little from grazing a skull section.
        weight = self.area[faces]*nearby
        facing = np.bincount(pieces, weights=weight*cosine, minlength=len(area))
        facing /= np.maximum(area, 1.e-12)
        # An inherited head role on a hair chain is only a candidate. Measure
        # the actual weight to the skull over both broad and finely split faces.
        per_face = np.bincount(pieces, weights=self.skull[faces], minlength=len(area))
        per_face /= np.maximum(np.bincount(pieces, minlength=len(area)), 1)
        by_area = np.bincount(pieces, weights=self.area[faces]*self.skull[faces], minlength=len(area))
        by_area /= np.maximum(area, 1.e-12)
        attachment = np.minimum(per_face, by_area)
        probe = (cosine > .08) & nearby
        outside = np.full(len(self.tri), -1, np.int32)
        outside[faces[probe]] = pieces[probe]
        masks = self.sections['Head'].by_island(outside, len(area))
        front = self.axes.get('HeadFront')
        sector = np.uint16(0xffff)
        if front is not None:
            _, basis, _ = frame(self.axes['Head'], 'Head')
            angles = np.arange(DIRECTIONS)*(2*np.pi/DIRECTIONS)
            directions = np.column_stack((np.cos(angles), np.sin(angles))) @ basis.T
            sector = np.uint16(sum(1 << int(i) for i in np.flatnonzero(directions @ front >= .4)))
        forward = direction_counts(masks & sector)
        bands = (forward >= 2).sum(axis=1)
        spread = (bands >= 4) & ((forward[:, 2:7] >= 2).sum(axis=1) >= 2)
        strong = spread & (attachment >= .67) & (facing > .1)
        visible = strong & (opacity > .5)
        redundant = np.zeros(len(area),bool)
        if visible.any():
            coverage = np.bitwise_or.reduce(masks[visible], axis=0)
            overlap = direction_counts(masks & coverage).sum(axis=1)
            redundant = (opacity < .1) & (overlap >= .8*direction_counts(masks).sum(axis=1))
            probe &= ~redundant[pieces]
        strength = np.minimum(bands/5., 1.)
        bonus = strength*(.34*facing + .24*attachment) - .10*redundant
        # Only fall back to the general layer ranking if the rig cannot give
        # a reliable facial anchor. A neck or a fringe is not a facial anchor.
        eligible = strong & ~redundant
        complement = ((attachment >= .75) & (facing > .32) & ~redundant
                      & ((direction_counts(masks) >= 3).sum(axis=1) >= 3))
        return bonus, probe, eligible, complement, masks, bands, attachment

    def _neck(self, groups, owner, keep, count):
        """Include the neck even when the face already spans every skull ring."""
        if 'Neck' not in self.axes or 'Head' not in groups or 'Torso' not in groups:
            return
        torso = groups['Torso'][0]
        shared = np.unique(owner[torso[keep[torso]]])
        faces = groups['Head'][0]
        neck = faces[np.isin(owner[faces], shared)]
        if not len(neck):
            return
        cuts = self._cuts('Neck', neck)
        counts = direction_counts(cuts.by_island(owner, count))
        wrap = (counts >= DIRECTIONS//2).sum(axis=1)
        valid = shared[wrap[shared] >= 3]
        if not len(valid):
            return
        best = valid[counts[valid].sum(axis=1).argmax()]
        part = neck[owner[neck] == best]
        decision = self.decisions['Head']
        decision['neck_added'] = int((~keep[part]).sum())
        decision['selected_islands'] += int(not keep[part].any())
        decision['adjacent'] = True
        keep[part] = True

    def select(self, replaced=()):
        return drain(self.select_steps(replaced))

    def select_steps(self, replaced=()):
        yield '整理 F0 顶点'
        roles = self._field('regions', str)
        ids = np.flatnonzero((roles != '') & (self.area > 1.e-10))
        if not len(ids):
            return
        hints = np.asarray([s['hint'] for s in self.slots], dtype=float)[self.slot]
        visible = np.asarray([s['visible'] for s in self.slots], dtype=bool)[self.slot]
        start = perf_counter()
        ids, weld = yield from self._unique(ids, roles, hints, visible)
        if not len(ids):
            return
        yield '分析网格连通性'
        labels, compactness, seams, self.topology = _islands(
            weld, self.xyz, self.tri[ids], self.slot[ids], self.normals[ids],
            self.direct[ids], self.area[ids], self.overlapping)
        np.add.at(self.joined_slots, self.slot[ids], seams)
        owner = np.full(len(roles), -1, dtype=np.int32)
        owner[ids] = labels
        count = len(compactness)
        seams_per_island = np.bincount(labels, weights=seams, minlength=count) / 2.
        self.topology_seconds = perf_counter() - start
        yield '筛选各部位蒙皮'

        # Establish the anatomical footprint of each connected sheet first.
        # Small remnants around the shoulder or wrist cannot anchor a limb.
        groups, spans = {}, {}
        breadth = np.zeros(count, dtype=np.int32)
        for role in np.unique(roles[ids]):
            pool = np.flatnonzero(roles == role)
            faces = pool[owner[pool] >= 0]
            area = np.bincount(owner[faces], weights=self.area[faces], minlength=count)
            cuts = self._cuts(role, pool)
            masks = cuts.by_island(owner, count) if cuts is not None else None
            if masks is None:
                spans[role] = area >= .25 * area.max()
            else:
                spans[role] = sufficient(direction_counts(masks))
            breadth += spans[role]
            groups[role] = faces, area, masks

        trunk = np.zeros(count, dtype=bool)
        for role in ('Torso', 'Hip'):
            if role in spans:
                trunk |= spans[role]
        keep = np.zeros(len(roles), dtype=bool)
        for role, (faces, area, masks) in groups.items():
            if role in replaced:
                continue
            pieces = owner[faces]
            linked = np.zeros(count, dtype=bool)
            for neighbor in _NEIGHBORS.get(role, ()):
                if neighbor in spans:
                    linked |= spans[neighbor]
            other_regions = breadth - spans[role].astype(np.int32)
            topology = (.20 * linked + .12 * np.minimum(other_regions / 3., 1.)
                        + .08 * trunk + .11 * compactness)

            def average(values):
                total = np.bincount(pieces, weights=self.area[faces]*values[faces], minlength=count)
                return total / np.maximum(area, 1.e-12)

            direct = average(self.direct)
            # Names and opacity are deliberately weaker than even one supported
            # cross section. Large sheets of hair cannot win on area alone.
            opacity = average(visible)
            prior = (.12 * direct + .045 * np.sqrt(area / area.max())
                     + .015 * opacity + .01 * average(hints))
            all_candidates = candidates = np.flatnonzero(area > 0)
            head = role == 'Head' and masks is not None
            used_rays = False
            if masks is None:
                score = topology + prior
            else:
                counts = direction_counts(masks)
                bands = covered(counts).sum(1)
                directions = counts.sum(1)
                span = np.minimum(bands / 5., 1.)
                score = (topology * (.20 + .80 * span) + .22 * bands / RINGS
                         + .10 * directions / (RINGS * DIRECTIONS) + prior)
                exterior = None
                if head:
                    (bonus, exterior, eligible, complement, outside,
                     front_bands, skull_share) = self._head_layers(faces, pieces, area, opacity)
                    if eligible.any():
                        candidates = np.flatnonzero(eligible)
                    else:
                        exterior = None
                    score += bonus
                leader = candidates[score[candidates].argmax()]
                # A single coherent surface needs no BVH. Consider substantial
                # competing layers, a disjoint band, or a close alternative.
                plausible = (bands >= 2) & (directions >= DIRECTIONS)
                plausible |= (score >= score[leader] - .12) & (directions >= DIRECTIONS // 2)
                if head and eligible.any():
                    plausible &= eligible
                if bands[leader] == RINGS:
                    # Even a perfect ray bonus (.30) cannot put a distant
                    # candidate inside the ambiguity margin (.10).
                    plausible &= score >= score[leader] - .40
                plausible[leader] = True
                if np.count_nonzero(plausible) > 1:
                    probe = plausible[pieces]
                    if exterior is not None:
                        probe &= exterior
                    if probe.any():
                        score += self._ray_bonus(role, faces[probe], owner, count)
                        used_rays = True

            ranked = candidates[np.argsort(-score[candidates], kind='stable')]
            best = ranked[0]
            chosen = [best]
            if len(ranked) > 1 and score[best] - score[ranked[1]] < .10:
                self.ambiguous.add(str(role))
            if head:
                self.head_evidence = dict(face_anchor=bool(eligible[best]),
                                          direct_head=round(float(skull_share[best]),3),
                                          front_rings=int(front_bands[best]))
                if eligible[best]:
                    # A split scalp may add new angular sectors at the same
                    # height. Do not fill missing bands with a loose hair sheet.
                    occupied = outside[best].copy()
                    others = np.flatnonzero(complement)
                    for other in others[np.argsort(-score[others], kind='stable')]:
                        added = direction_counts(outside[other] & ~occupied)
                        overlap = direction_counts(outside[other] & occupied)
                        if (added >= 3).sum() >= 3 and 3*overlap.sum() < added.sum():
                            chosen.append(other)
                            occupied |= outside[other]
            elif masks is not None:
                # A separated hand or sleeve-shaped forearm may occupy a new
                # band. Check full section overlap, including surfaces hidden
                # behind the first layer, without casting another set of rays.
                occupied = covered(counts[best])
                remaining = ranked[1:]
                for other in remaining[(bands[remaining] >= 2) & (direct[remaining] >= .35)]:
                    if occupied.all():
                        break
                    band = counts[other] >= DIRECTIONS // 2
                    if (band & ~occupied).sum() < 2:
                        continue
                    if (occupied & band).sum() >= 2:
                        self.ambiguous.add(str(role))
                        continue
                    chosen.append(other)
                    occupied |= band
            keep[faces[np.isin(pieces, chosen)]] = True
            self.decisions[str(role)] = dict(
                method='topology_rays' if used_rays else 'topology',
                islands=len(all_candidates), selected_islands=len(chosen),
                joined_edges=int(seams_per_island[chosen].sum()),
                adjacent=bool(linked[best]), ray_casts=RINGS*DIRECTIONS if used_rays else 0)
        if 'Head' in self.decisions:
            self.decisions['Head'].update(self.head_evidence)
            self._neck(groups, owner, keep, count)
        for mesh, s in self.ranges:
            mesh.keep = keep[s].copy()

    def describe(self, names, bindings, explicit):
        """Measure the final selection again, including manual and legacy masks."""
        roles = self._field('regions', str)
        keep = self._field('keep', bool)
        manual = self._field('manual', bool)
        rows = []
        for role, label in names.items():
            pool = roles == role
            selected = np.flatnonzero(pool & keep)
            total = np.bincount(self.slot[pool], minlength=len(self.slots))
            included = np.bincount(self.slot[selected], minlength=len(self.slots))
            forced = np.bincount(self.slot[pool & manual], minlength=len(self.slots))
            if role == 'Head':
                direct_head = np.bincount(self.slot[pool], weights=self.skull[pool],
                                          minlength=len(self.slots)) / np.maximum(total,1)
            slots = []
            for index in np.flatnonzero(total):
                s = self.slots[index]
                slots.append(dict(object=s['object'], slot=s['slot'], material=s['material'],
                                  candidates=int(total[index]), selected=int(included[index]),
                                  manual=int(forced[index])))
                if role == 'Head':
                    slots[-1]['head_weight'] = round(float(direct_head[index]), 3)
            slots.sort(key=lambda s: (-s['selected'], -s.get('head_weight',0.), -s['candidates']))
            rings = directions = None
            neck_sections = []
            sections = []
            warnings = []
            if not len(selected):
                warnings.append('未选中表面' if pool.any() else '没有对应权重')
            elif role in self.axes:
                cuts = self._cuts(role, np.flatnonzero(pool))
                counts = direction_counts(cuts.selected(keep))
                rings = int(covered(counts).sum())
                directions = int(counts.sum())
                sections = counts.tolist()
                if not sufficient(counts):
                    middle = covered(counts)[3:6].any()
                    warnings.append('骨段覆盖不足' if middle else '骨段中部缺面')
                elif role == 'Head' and (counts < DIRECTIONS//2).sum() >= RINGS//2+1:
                    warnings.append('头壳周向覆盖不足')
                if role == 'Head' and 'Neck' in self.axes:
                    neck = self._cuts('Neck', selected)
                    neck_counts = direction_counts(neck.selected(keep))
                    neck_sections = neck_counts.tolist()
                    if not sufficient(neck_counts):
                        warnings.append('颈部覆盖不足')
            else:
                warnings.append('无法确定骨段')
            if role in self.ambiguous and not manual[selected].any():
                warnings.append('多层候选接近')
            if len(selected) and not explicit and not manual[selected].any():
                if role == 'Head':
                    if not self.head_evidence.get('face_anchor'):
                        warnings.append('未确认面部外层，请复核头壳绑定')
                    if np.mean(self.skull[selected]) < .5:
                        warnings.append('头骨直接权重偏低，可能包含头发或饰品')
                if np.average(self.direct[selected], weights=self.area[selected]) < .08:
                    warnings.append('主要由辅助骨驱动')
                if all(not self.slots[i]['visible'] for i in np.flatnonzero(included)):
                    warnings.append('所选材质均为透明')
            decision = self.decisions.get(role, dict(
                method='explicit' if explicit else 'manual' if manual[selected].any() else 'none',
                ray_casts=0))
            rows.append(dict(role=role, label=label, triangles=len(selected), selection=decision,
                             area_cm2=round(float(self.area[selected].sum()) / 100., 3),
                             rings=rings, covered_directions=directions, sections=sections,
                             warnings=warnings, slots=slots))
            if neck_sections:
                rows[-1]['neck_sections'] = neck_sections
        sources = []
        for i, slot in enumerate(self.slots):
            sources.append(dict(**slot, first_hits=int(self.first_hits[i]),
                                joined_edges=int(self.joined_slots[i]),
                                duplicates=int(self.duplicate_slots[i])))
        return dict(triangles=int(keep.sum()), meshes=sum(bool(m.keep.any()) for m, _ in self.ranges),
                    vertices=sum(len(np.unique(m.faces[m.keep])) for m, _ in self.ranges),
                    sources=sources, unassigned=int((keep & (roles == '')).sum()),
                    topology=self.topology, ray_casts=self.ray_casts, coverage_method='sections',
                    timing_ms=dict(topology=round(self.topology_seconds*1000, 2),
                                   sections=round(self.section_seconds*1000, 2),
                                   rays=round(self.ray_seconds*1000, 2)),
                    regions=rows, rings=RINGS, directions=DIRECTIONS, duplicates=self.duplicates,
                    base='explicit' if explicit else 'automatic', bindings=bindings)
