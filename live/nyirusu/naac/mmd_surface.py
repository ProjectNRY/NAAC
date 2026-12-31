"""Read-only selection of the body shell from MMD rigs in Blender.

Bone names and weights establish anatomy before material and seam filtering.
No project paths, object names, or vertex indices.
"""
import re
import unicodedata
from collections import defaultdict

import numpy as np

CN = {"Head": "头壳与颈", "Torso": "躯干", "Hip": "髋部"}
for _s, _t in [('L', '左'), ('R', '右')]:
    for _part, _name in dict(Arm='肩与上臂', Fore='前臂', Hand='手', Thigh='大腿', Shin='小腿', Foot='足').items():
        CN[_s + _part] = _t + _name


def normal(name):
    return re.sub(r"[\s_.\-:]+", "", unicodedata.normalize("NFKC", str(name or ""))).casefold()


def mmd_ready():
    import bpy
    return hasattr(bpy.types.PoseBone, 'mmd_bone')


def pmx_name(bone):
    """Read only the PMX identity registered by MMD Tools."""
    data = getattr(bone, 'mmd_bone', None)
    if data is None:
        raise ValueError('请先启用 MMD Tools，再选择 PMX 角色')
    return data.name_j.strip()


_SIDE_SUFFIX = re.compile(r'(.+)[._-]([LR])$', re.IGNORECASE)


def region(name_j):
    """Classify deform weights only. Never rewrite PMX identities or controls."""
    name = unicodedata.normalize('NFKC', name_j).strip()
    match = _SIDE_SUFFIX.fullmatch(name)
    if match:
        stem, side = match.groups()
        if stem.startswith(('左', '右')):
            name = stem
        else:
            name = ('左' if side.upper() == 'L' else '右') + stem
    if name in ('頭', '首', '首根元'):
        return 'Head'
    if re.fullmatch(r'上半身(?:先|[0-9]+)?|胸', name):
        return 'Torso'
    if name in ('腰', '下半身'):
        return 'Hip'
    if not name.startswith(('左','右')):
        return None
    side = 'L' if name[0]=='左' else 'R'
    for pattern, role in (
            (r'肩[PC]?|腕|腕捩[0-9]*', 'Arm'),
            (r'ひじ|手捩[0-9]*', 'Fore'),
            (r'手首|手先|(?:親|人|中|薬|小)指[0-9]*先?', 'Hand'),
            (r'足D?', 'Thigh'),
            (r'ひざD?', 'Shin'),
            (r'足首D?|足先(?:EX)?|つま先|足指.*', 'Foot')):
        if re.fullmatch(pattern, name[1:]):
            return side+role
    return None


def bone_map(rig):
    roles, keys = {}, {}
    joints = defaultdict(set)
    for bone in rig.pose.bones:
        if not bone.bone.use_deform:
            continue
        original = pmx_name(bone)
        value = region(original)
        # MMD Tools may keep the side only in the Blender bone/group suffix.
        # The PMX role always wins, even if the Blender name was edited.
        if value is None and _SIDE_SUFFIX.fullmatch(bone.name):
            value = region(bone.name)
        if value is not None:
            roles[bone.name] = value
            keys[bone.name] = original
            joints[tuple(bone.bone.head_local)].add(value)
    # Only for weighting the candidate faces. Helpers sharing one anatomical
    # joint contribute to that joint. Otherwise follow the actual parent chain.
    # No helper acquires a control identity or a synthesized PMX name.
    direct = roles.copy()
    for bone in rig.pose.bones:
        if not bone.bone.use_deform or bone.name in direct:
            continue
        matches = joints.get(tuple(bone.bone.head_local), ())
        if len(matches)==1:
            value = next(iter(matches))
        else:
            parent = bone.parent
            while parent and parent.name not in direct:
                parent = parent.parent
            if not parent:
                continue
            value = direct[parent.name]
        roles[bone.name] = value
        keys[bone.name] = pmx_name(bone)
    return roles, keys


def character_rig(scene, obj):
    if (not obj or obj.type!='ARMATURE' or not obj.pose or
            scene.objects.get(obj.name)!=obj or not mmd_ready()):
        return False
    missing={'上半身', '下半身'}
    for pb in obj.pose.bones:
        if pb.bone.use_deform:
            missing.discard(pmx_name(pb))
            if not missing:
                return True
    return False


def rig_choices(scene):
    return [obj for obj in scene.objects if obj.type=='ARMATURE' and character_rig(scene,obj)]


def find_rig(context,choices=None):
    scene=context.scene
    if not mmd_ready():
        raise ValueError('请先启用 MMD Tools，再选择 PMX 角色')
    if choices is None:
        choices=rig_choices(scene)
    if len(choices)==1:
        return choices[0]
    if not choices:
        raise ValueError("未找到 MMD 角色骨架，请核对 MMD Tools 的上半身和下半身原名")
    selected=getattr(scene,'live_nyirusu_naac_target',None)
    if selected not in choices:
        raise ValueError("多个角色，请在面板选择骨架")
    return selected


def skin_label(name):
    """Recognize skin labels, including split materials such as 肌足.L.001."""
    label = re.sub(r"\.\d{3}$", "", unicodedata.normalize("NFKC", str(name or "")).strip())
    n = normal(_SIDE_SUFFIX.sub(r'\1', label))
    return bool(re.fullmatch(
        r"(?:mat|material|m)?(?:skin|bodyskin|body|face|faceskin|head|headskin|skinface|"
        r"(?:skin|bare)(?:body|head|arm|hand|foot|feet|leg|torso)s?|"
        r"(?:body|head|arm|hand|foot|feet|leg|torso)s?skin|"
        r"肌|肌色|肌身|顔|顔肌|肌顔|身体|体|素体|皮肤|皮膚|脸|臉|头部|四肢|肌手足|肌体|"
        r"肌腕|肌足|肌胴|肌頭|肌身体|素肌|全身|"
        r"(?:躯干|軀幹|身体|身體|体|胴体|頭|脸部|面部|头部|(?:双|兩|両)?(?:臂|手臂|腕|腿|脚|腳|足|手)|赤足|脚踝|四肢)(?:肌肤|肌膚|皮肤|皮膚|肌)|"
        r"(?:双腿|雙腿)?裸腿|裸手|素手|素足|裸足|赤足|裸脚|裸臂)\d*", n))


def skin_material(material):
    if not material:
        return False
    return skin_label(material.mmd_material.name_j.strip() or material.name)


_NON_SKIN = re.compile(
    r'靴|鞋|袜|襪|足袋|手袋|手套|袖|衣|服|裙|裤|褲|髪|头发|頭髮|飾|饰|汗|'
    r'ソックス|ストッキング|タイツ|ブーツ|シューズ|グローブ|パンツ|スカート|エプロン|リボン|'
    r'sock|stocking|tights|shoe|boot|glove|sleeve|cloth|dress|skirt|pants|underwear|'
    r'hair|accessor|ornament|ribbon|sweat')


def _excluded_material(material):
    """Veto clothing and accessories even when they use normal limb weights."""
    if not material:
        return False
    data = material.mmd_material
    return any(_NON_SKIN.search(normal(name)) for name in
               (data.name_j, getattr(data, 'name_e', ''), material.name))


def _scope_for(context, rig, scope):
    """Explicit object whitelist replaces automatic inference, never augments it."""
    if scope is None:
        scope = rig.get("BodyCollisionScope")
    if isinstance(scope, str):
        import json
        scope = json.loads(scope)
    if scope is None:
        # A body mask is useful when a merged PMX uses one atlas for everything.
        marked = {o.name: {"group": "CollisionBody"} for o in context.scene.objects
                  if o.type == 'MESH' and o.find_armature() == rig and
                  o.vertex_groups.get("CollisionBody") is not None}
        scope = marked or None
    if scope is not None:
        if hasattr(scope, 'to_dict'):
            scope = scope.to_dict()
        if not isinstance(scope, dict) or not scope:
            raise ValueError("主体范围必须是非空的对象与材质槽或顶点组映射")
        for name, rule in scope.items():
            o = context.scene.objects.get(name)
            if not o or o.type != 'MESH' or o.find_armature() != rig:
                raise ValueError(f"该骨架下找不到指定的主体网格 {name}")
            if not isinstance(rule, dict) or set(rule)-{'slots', 'group', 'all'}:
                raise ValueError(f"{name} 主体规则只接受 slots、group 或 all")
            if (rule.get('all') is not True and not rule.get('slots') and not rule.get('group')) or (
                    'all' in rule and (len(rule) != 1 or rule['all'] is not True)):
                raise ValueError(f"{name} 请指定材质槽、顶点组或单独指定 all=true")
    return scope


def _explicit_mask(o, rule, faces, materials):
    m = o.data
    keep = np.ones(len(faces), dtype=bool)
    if 'slots' in rule:
        slots = rule['slots']
        if not isinstance(slots, (list, tuple)) or not slots or any(
                type(i) != int or i < 0 or i >= len(o.material_slots) for i in slots):
            raise ValueError(f"{o.name} 的材质槽编号无效")
        keep &= np.isin(materials, slots)
    if 'group' in rule:
        group = o.vertex_groups.get(rule['group'])
        if not group:
            raise ValueError(f"{o.name} 缺少主体顶点组 {rule['group']}")
        member = np.fromiter((any(w.group == group.index and w.weight >= .5 for w in v.groups)
                              for v in m.vertices), bool, len(m.vertices))
        keep &= member[faces].all(axis=1)
    if not keep.any():
        raise ValueError(f"{o.name} 选定的主体没有完整三角面")
    return keep


def field(seq, key, width=1, dt=np.int32):
    a = np.empty(len(seq) * width, dtype=dt)
    seq.foreach_get(key, a)
    return a if width == 1 else a.reshape(-1, width)


def world_mm(obj, indices, scale):
    co = field(obj.data.vertices, 'co', 3, np.float32)[indices].astype(np.float64)
    mat = np.asarray(obj.matrix_world, dtype=np.float64)
    return (co @ mat[:3, :3].T + mat[:3, 3]) * scale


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


def seam_ids(p, precision=.005):
    # Only sub-pixel duplicates of a UV seam are topological neighbours.
    # These IDs never override a test for an actual interior crossing.
    from mathutils.kdtree import KDTree
    tree = KDTree(len(p))
    for i, pos in enumerate(p):
        tree.insert(pos, i)
    tree.balance()
    edges = [(i, j) for i, pos in enumerate(p) for _, j, _ in tree.find_range(pos, precision)
             if i < j and np.dot(p[i]-p[j], p[i]-p[j]) <= precision ** 2]
    return _labels(len(p), np.asarray(edges, dtype=np.int32).reshape(-1, 2))


def _components(tri, co):
    ids = seam_ids(co)
    fv = ids[tri]
    edge = np.concatenate([fv[:, :2], fv[:, 1:]])
    return _labels(len(ids), edge)[fv[:, 0]]


def _mesh_roles(o, faces, mapping):
    """Vote on every evaluated triangle before considering its material."""
    names = list(CN)
    groups = {g.index: names.index(mapping[g.name]) for g in o.vertex_groups if g.name in mapping}
    scores = np.zeros((len(o.data.vertices), len(names)), dtype=np.float32)
    for i, vertex in enumerate(o.data.vertices):
        for w in vertex.groups:
            if w.group in groups and w.weight > 1e-7:
                scores[i, groups[w.group]] += w.weight
    score = scores[faces[:, 0]]
    score += scores[faces[:, 1]]
    score += scores[faces[:, 2]]
    role = np.array(names)[np.argmax(score, axis=1)]
    role[score.sum(axis=1) < 1e-6] = ''
    return role


def _mesh_sources(o, used, mapping, aliases):
    """Only final body vertices may contribute bones to the capture."""
    groups = {g.index: g.name for g in o.vertex_groups if g.name in mapping}
    names = {groups[w.group] for i in used for w in o.data.vertices[int(i)].groups
             if w.group in groups and w.weight > 1e-7}
    return {name: (aliases[name], mapping[name]) for name in sorted(names)}


def _triangle_attributes(mesh, buffers=None):
    """Read evaluated corner and polygon attributes without per-triangle RNA lookups."""
    count = len(mesh.polygons)
    attrs = mesh.attributes
    if not count:
        return None
    corners = attrs.get('.corner_vert')
    materials = attrs.get('material_index')
    if (corners is None or corners.domain != 'CORNER' or corners.data_type != 'INT'
            or len(corners.data) != len(mesh.loops) or materials is None
            or materials.domain != 'FACE' or materials.data_type != 'INT'
            or len(materials.data) != count):
        return None
    try:
        if buffers is None:
            return field(corners.data, 'value'), field(materials.data, 'value')
        corners.data.foreach_get('value', buffers[0])
        materials.data.foreach_get('value', buffers[1])
        return buffers
    except (AttributeError, TypeError, RuntimeError):
        # Fall back to Blender's triangle API if a layer cannot be read in bulk.
        return None


class _MeshLayout:
    """Keep Blender's F0 triangle numbering and validate each evaluated mesh against it."""
    def __init__(self, ob, faces, materials):
        mesh = ob.data
        self.vertices = len(mesh.vertices)
        self.slots = tuple(slot.name for slot in ob.material_slots)
        self.corners = field(mesh.loops, 'vertex_index')
        self.polygons = field(mesh.loop_triangles, 'polygon_index')
        self.materials = materials
        # Check the actual evaluated order once per object. A material slot
        # or triangle ID must mean the same thing in every frame of the report.
        self.polygon_count = len(mesh.polygons)
        self.fixed = (len(self.corners) == 3 * self.polygon_count
                      and np.array_equal(self.polygons, np.arange(self.polygon_count, dtype=np.int32))
                      and np.array_equal(self.corners.reshape(-1, 3), faces))
        bulk = _triangle_attributes(mesh)
        if (bulk is not None and np.array_equal(self.corners, bulk[0])
                and np.array_equal(self.materials, bulk[1][self.polygons])):
            self.buffers = bulk
        else:
            self.buffers = None
        self.direct = self.fixed and self.buffers is not None
        self.coords = np.empty(3 * self.vertices, np.float32)
        self.poly_ids = np.empty_like(self.polygons)
        self.tri_loops = np.empty_like(faces)
        self.loop_access = False
        if self.buffers is not None and not self.fixed:
            try:
                mesh.loop_triangles.foreach_get('loops', self.tri_loops.ravel())
                self.loop_access = np.array_equal(self.corners[self.tri_loops], faces)
            except (AttributeError, TypeError, RuntimeError):
                pass

    def coordinates(self, mesh):
        attr = mesh.attributes.get('position')
        if (attr and attr.domain == 'POINT' and attr.data_type == 'FLOAT_VECTOR'
                and len(attr.data) == self.vertices):
            try:
                attr.data.foreach_get('vector', self.coords)
                return self.coords.reshape(-1, 3)
            except (AttributeError, TypeError, RuntimeError):
                pass
        mesh.vertices.foreach_get('co', self.coords)
        return self.coords.reshape(-1, 3)

    def triangles(self, ob):
        mesh = ob.data
        error = f"{ob.name} 求值拓扑或材质发生变化，已停止采样"
        if (len(mesh.vertices) != self.vertices or len(mesh.loops) != len(self.corners)
                or tuple(slot.name for slot in ob.material_slots) != self.slots):
            raise RuntimeError(error)
        if len(mesh.polygons) != self.polygon_count:
            raise RuntimeError(error)
        bulk = _triangle_attributes(mesh, self.buffers) if self.buffers is not None else None
        if self.direct and bulk is not None:
            corners, materials = bulk
            faces = corners.reshape(-1, 3)
        else:
            # A quad or n-gon can change its diagonal as the pose changes.
            tr = mesh.loop_triangles
            if len(tr) != len(self.polygons):
                raise RuntimeError(error)
            tr.foreach_get('polygon_index', self.poly_ids)
            if not np.array_equal(self.poly_ids, self.polygons):
                raise RuntimeError(error)
            if bulk is None:
                corners = field(mesh.loops, 'vertex_index')
                materials = field(tr, 'material_index')
            else:
                corners, by_polygon = bulk
                materials = by_polygon[self.poly_ids]
            if self.loop_access:
                tr.foreach_get('loops', self.tri_loops.ravel())
                faces = corners[self.tri_loops]
            else:
                faces = field(tr, 'vertices', 3)
        if not np.array_equal(corners, self.corners) or not np.array_equal(materials, self.materials):
            raise RuntimeError(error)
        if self.fixed and bulk is None and not np.array_equal(faces, self.corners.reshape(-1, 3)):
            raise RuntimeError(error)
        return faces


class _WeightedMesh:
    """Keep candidate masks in the original triangle order for frame capture."""
    def __init__(self, obj, evaluated, mapping, rule):
        self.obj = obj
        self.evaluated = evaluated
        self.faces = field(evaluated.data.loop_triangles, 'vertices', 3)
        self.regions = _mesh_roles(evaluated, self.faces, mapping)
        self.materials = field(evaluated.data.loop_triangles, 'material_index')
        self.exact = rule is not None and ('group' in rule or 'all' in rule)
        if rule is not None:
            self.keep = _explicit_mask(evaluated, rule, self.faces, self.materials)
            return

        skin, excluded = [], []
        for index, slot in enumerate(evaluated.material_slots):
            if skin_material(slot.material):
                skin.append(index)
            elif _excluded_material(slot.material):
                excluded.append(index)
        weighted = self.regions != ''
        self.keep = weighted & np.isin(self.materials, skin)
        self.unknown = weighted & ~self.keep & ~np.isin(self.materials, excluded)


def _edge_neighbors(tri, points):
    """Pair faces only across full edges with exactly two incident triangles."""
    vertices = seam_ids(points)[tri]
    vertices.sort(axis=1)
    valid = (vertices[:, 0] < vertices[:, 1]) & (vertices[:, 1] < vertices[:, 2])
    v = vertices[valid].astype(np.int64)
    # Encode each undirected edge as one integer, keeping the original face ID.
    edges = (v[:, (0, 0, 1)] * len(points) + v[:, (1, 2, 2)]).ravel()
    order = np.argsort(edges)
    starts = np.flatnonzero(np.r_[True, np.diff(edges[order]) != 0, True])
    paired = starts[:-1][np.diff(starts) == 2]
    faces = np.flatnonzero(valid)[order // 3]
    return np.column_stack((faces[paired], faces[paired + 1]))


def _complete_skin(meshes, scale):
    """Extend a known skin boundary only into islands supplying missing regions."""
    covered = set()
    for mesh in meshes:
        covered.update(np.unique(mesh.regions[mesh.keep]))
    missing = sorted(set(CN) - covered)
    if not covered or not missing:
        return

    # A slot can span several regions. Keep its connecting faces (e.g. the
    # thigh above a missing shin) until the seam check, even across objects.
    chunks, positions, triangles, anchors, needed = [], [], [], [], []
    offset = 0
    for mesh in meshes:
        gap = mesh.unknown & np.isin(mesh.regions, missing)
        slots = np.unique(mesh.materials[gap])
        ids = np.flatnonzero(mesh.keep | (mesh.unknown & np.isin(mesh.materials, slots)))
        if not len(ids):
            continue
        used, remap = np.unique(mesh.faces[ids], return_inverse=True)
        positions.append(world_mm(mesh.evaluated, used, scale))
        triangles.append(remap.reshape(-1, 3) + offset)
        offset += len(used)
        anchors.append(mesh.keep[ids])
        needed.append(gap[ids])
        chunks.append((mesh, ids))

    if not any(mask.any() for mask in needed):
        return
    anchor = np.concatenate(anchors)
    pairs = _edge_neighbors(np.vstack(triangles), np.vstack(positions))
    a, b = pairs.T
    # Label unknown islands separately so touching the same skin patch cannot
    # join unrelated accessories. A point contact or one edge is insufficient.
    labels = _labels(len(anchor), pairs[~anchor[a] & ~anchor[b]])
    boundary = np.where(anchor[a], b, a)[anchor[a] != anchor[b]]
    shared = np.bincount(labels[boundary], minlength=len(anchor))
    fills_gap = np.zeros(len(anchor), dtype=bool)
    fills_gap[labels[np.concatenate(needed)]] = True
    include = (fills_gap & (shared >= 2))[labels]
    start = 0
    for mesh, ids in chunks:
        mesh.keep[ids] |= include[start:start + len(ids)]
        start += len(ids)


class BodySurface:
    """Construct the selection once at the neutral frame. Keep it fixed during motion."""
    def __init__(self, context, rig=None, *, scope=None):
        self.rig = rig or find_rig(context)
        self.scale = float(context.scene.unit_settings.scale_length) * 1000.
        self.parts = []
        self.sources = {}
        mapping, aliases = bone_map(self.rig)
        graph = context.evaluated_depsgraph_get()
        self.scope = scope = _scope_for(context, self.rig, scope)
        meshes = []
        for obj in context.scene.objects:
            if obj.type != 'MESH' or obj.find_armature() != self.rig:
                continue
            if scope is not None and obj.name not in scope:
                continue
            o = obj.evaluated_get(graph)
            if scope is None and not any(g.name in mapping for g in o.vertex_groups):
                continue
            rule = scope[obj.name] if scope is not None else None
            meshes.append(_WeightedMesh(obj, o, mapping, rule))
        if scope is None:
            _complete_skin(meshes, self.scale)

        components, best = [], {}
        for mesh in meshes:
            ids = np.flatnonzero(mesh.keep)
            if not len(ids):
                continue
            used, remap = np.unique(mesh.faces[ids], return_inverse=True)
            tri = remap.reshape(-1, 3)
            pos = world_mm(mesh.evaluated, used, self.scale)
            regions = mesh.regions[ids]
            # A named material can include ornaments. A painted mask or an
            # explicitly designated whole mesh, by contrast, is authoritative.
            cc = np.zeros(len(ids), np.int32) if mesh.exact else _components(tri, pos)
            a, b, c = pos[tri].transpose(1, 0, 2)
            area = np.linalg.norm(np.cross(b - a, c - a), axis=1) * .5
            for label in np.unique(cc):
                mask = cc == label
                # Independent ornaments may share both the skin material and hip
                # weights. Only the principal surface for each human region wins.
                token = (mesh.obj.name, int(label))
                for role in set(regions[mask]) - {''}:
                    size = float(area[mask & (regions == role)].sum())
                    if size > best.get(role, (0, None))[0]:
                        best[role] = size, token
            components.append((mesh, ids, cc, used, tri, pos))

        token_set = {token for _, token in best.values()}
        offset = 0
        objects, ids_all, regions_all, mats = [], [], [], []
        positions, triangles = [], []
        for mesh, ids, cc, used, tri, pos in components:
            obj = mesh.obj
            pick = (np.isin(cc, [i for name, i in token_set if name == obj.name]) if not mesh.exact
                    else np.ones(len(ids), dtype=bool))
            if not pick.any():
                continue
            ids = ids[pick]
            role = mesh.regions[ids]
            if (role == '').any():
                raise ValueError(f"{obj.name} 主体含未识别的变形骨，需核对骨骼映射")
            # Reuse the F0 sample after dropping unrelated surface islands.
            if not pick.all():
                keep, local = np.unique(tri[pick], return_inverse=True)
                used, tri, pos = used[keep], local.reshape(-1, 3), pos[keep]
            positions.append(pos)
            triangles.append(tri.astype(np.int32) + offset)
            # Allocate per-frame buffers only for meshes in the final surface.
            layout = _MeshLayout(mesh.evaluated, mesh.faces, mesh.materials)
            remap = np.full(layout.vertices, -1, dtype=np.int32)
            remap[used] = np.arange(len(used), dtype=np.int32) + offset
            offset += len(used)
            self.parts.append((obj, layout, ids, used, remap))
            objects.extend([obj.name] * len(ids))
            mats.extend(np.asarray(layout.slots or ("",))[layout.materials[ids]])
            ids_all.extend(ids)
            regions_all.extend(role)
            self.sources.update(_mesh_sources(mesh.evaluated, used, mapping, aliases))
        missing = set(CN) - set(regions_all)
        if missing:
            def describe(roles):
                return "、".join(CN[x] for x in sorted(roles))
            if scope is not None:
                raise ValueError("指定的主体范围未覆盖" + describe(missing) +
                                 "。请核对 CollisionBody 或 BodyCollisionScope。")
            weighted = {r for mesh in meshes for r in np.unique(mesh.regions)}
            details = []
            if missing - weighted:
                details.append(describe(missing - weighted) + "未找到对应的蒙皮三角面")
            if missing & weighted:
                details.append(describe(missing & weighted) + "有蒙皮权重，但未确认皮肤表面")
            raise ValueError("未识别完整人台。" + "。".join(details) +
                             "。可指定 CollisionBody 顶点组或 BodyCollisionScope。")
        self.objects = np.array(objects)
        self.tri_ids = np.array(ids_all, dtype=np.int32)
        self.materials = np.array(mats)
        self.regions = np.array(regions_all)
        self.xyz, self.faces = np.vstack(positions), np.vstack(triangles)

        self.fixed = all(part[1].fixed for part in self.parts)
        self._triangles = None if self.fixed else np.empty_like(self.faces)

    def read(self, graph, out=None):
        """Fill the caller's frame buffer and validate the entire evaluated layout."""
        xyz = np.empty_like(self.xyz) if out is None else out
        faces = self.faces if self.fixed else self._triangles
        start = first = 0
        for obj, layout, ids, used, remap in self.parts:
            ev = obj.evaluated_get(graph)
            evaluated = layout.triangles(ev)
            if not self.fixed:
                tris = remap[evaluated[ids]]
                if (tris < 0).any():
                    raise RuntimeError(f"{obj.name} 主体顶点映射发生变化")
                faces[first:first + len(ids)] = tris
            points = layout.coordinates(ev.data)[used].astype(np.float64)
            mat = np.asarray(ev.matrix_world, dtype=np.float64)
            dst = xyz[start:start + len(used)]
            np.matmul(points, mat[:3, :3].T, out=dst)
            dst += mat[:3, 3]
            dst *= self.scale
            start += len(used)
            first += len(ids)
        return xyz, faces if self.fixed or out is not None else faces.copy()
