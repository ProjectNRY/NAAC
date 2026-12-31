"""Read-only selection of the body shell from MMD rigs in Blender.

Bone names establish anatomy. Skin materials and connected surface islands
constrain the geometry. No project paths, object names, or vertex indices.
"""
import re
import unicodedata
from collections import Counter, defaultdict

import numpy as np

CN = {"Head": "头壳与颈", "Torso": "躯干", "Hip": "髋部"}
for _s, _t in [('L', '左'), ('R', '右')]:
    for _part, _name in dict(Arm='肩与上臂', Fore='前臂', Hand='手', Thigh='大腿', Shin='小腿', Foot='足').items():
        CN[_s + _part] = _t + _name


def normal(name):
    return re.sub(r"[\s_.\-:]+", "", unicodedata.normalize("NFKC", str(name or ""))).casefold()


def _names(item, attr):
    # mmd_tools RNA, its saved ID properties if the add-on is unavailable,
    # custom importer properties, then Blender's own name.
    out = []
    for data in (getattr(item, attr, None), item.get(attr), item):
        if data is None:
            continue
        for key in ("name_j", "mmd_name_j", attr + ".name_j", "name_e"):
            val = getattr(data, key, None) or (data.get(key) if hasattr(data, "get") else None)
            if val and val not in out:
                out.append(val)
    if item.name not in out:
        out.append(item.name)
    return out


def region(name):
    n = normal(name)
    if n in ("頭", "首", "首根元", "头", "颈", "脖子", "头部", "head", "neck"):
        return "Head"
    if re.fullmatch(r"(上半身|上半身先|胸|脊柱|脊椎|躯干|spine|chest|upperchest)\d*", n):
        return "Torso"
    if n in ("腰", "下半身", "骨盆", "胯", "hips", "hip", "pelvis"):
        return "Hip"
    if n[:1] in ("左", "右"):
        side, b = ("L" if n[0] == "左" else "R"), n[1:]
        for pattern, role in (
            (r"(肩[pc]?|肩膀|手臂|大臂|腕|腕[捩ねじ]+[0-9]*|二の腕|上腕)", "Arm"),
            (r"(ひじ|肘|前腕|小臂|前臂|手[捩ねじ]+\d*)", "Fore"),
            (r"(手首|手先|手|手腕|手掌|(?:親|人差し?|人|中|薬|小)指\d*先?)", "Hand"),
            (r"(足|太もも|大腿)d?", "Thigh"),
            (r"(ひざ|膝|膝盖|小腿|すね|脛)d?", "Shin"),
            (r"(脚|脚踝|脚尖|足首d?|足先(?:ex)?|つま先|爪先|足指.*)", "Foot"),
        ):
            if re.fullmatch(pattern, b):
                return side + role
        return None
    side = ""
    for marker, value in (("left", "L"), ("right", "R")):
        if n.startswith(marker):
            n, side = n[len(marker):], value
            break
    if not side and n.startswith(("l","r")) and re.match(r"^[lr](?:arm|upperarm|forearm|hand|wrist|leg|thigh|knee|ankle|foot|shoulder|elbow|toe)", n):
        side, n = n[0].upper(), n[1:]
    if not side and n.endswith(("l", "r")):
        side, n = n[-1].upper(), n[:-1]
    if side:
        for pattern, role in (
            (r"(shoulder|clavicle|upperarm|arm|sleevearm|armtwist|shoulderarc|shouldercancel)\d*", "Arm"),
            (r"(forearm|lowerarm|elbow|wristtwist|elbowarc)\d*", "Fore"),
            (r"(wrist|wristarc|hand|thumb(?:arc)?|(?:little|ring|middle|index|pinky)(?:finger)?(?:arc)?)\d*", "Hand"),
            (r"(thigh|upperleg|upleg)", "Thigh"),
            (r"(knee|shin|leg|lowerleg|kneearc|calf)", "Shin"),
            (r"(ankle|anklearc|foot|toe|toes|toebase)\d*", "Foot"),
        ):
            if re.fullmatch(pattern, n):
                return side + role
    return None


def bone_map(rig):
    roles, keys = {}, {}
    for bone in rig.pose.bones:
        if not bone.bone.use_deform:
            continue
        for alias in _names(bone, "mmd_bone"):
            value = region(alias)
            if value is not None:
                roles[bone.name] = value
                keys[bone.name] = alias
                break
    # Only unnamed deformation helpers in a known limb chain can inherit.
    for bone in rig.pose.bones:
        if bone.name in roles or not bone.bone.use_deform:
            continue
        if not re.search(r"twist|roll|arc|bend|deform|捩|補助", bone.name, re.I):
            continue
        parent = bone.parent
        while parent:
            if parent.name in roles:
                roles[bone.name] = roles[parent.name]
                keys[bone.name] = keys[parent.name]
                break
            parent = parent.parent
    return roles, keys


def character_rig(scene, obj):
    """Stop as soon as the two required deform roles are known."""
    if not obj or obj.type!='ARMATURE' or not obj.pose or scene.objects.get(obj.name)!=obj:
        return False
    missing={'Hip','Torso'}
    for pb in obj.pose.bones:
        if not pb.bone.use_deform:
            continue
        for name in _names(pb,'mmd_bone'):
            role=region(name)
            if role:
                missing.discard(role)
                break
        if not missing:
            return True
    return False


def rig_choices(scene):
    return [obj for obj in scene.objects if obj.type=='ARMATURE' and character_rig(scene,obj)]


def find_rig(context,choices=None):
    scene=context.scene
    if choices is None:
        choices=rig_choices(scene)
    if len(choices)==1:
        return choices[0]
    if not choices:
        raise ValueError("未找到 MMD 角色骨架")
    selected=getattr(scene,'character_collision_target',None)
    if selected not in choices:
        raise ValueError("多个角色，请在面板选择骨架")
    return selected


def skin_label(name):
    """Positive body semantics. Never infer anatomy from being non-clothing."""
    n = normal(re.sub(r"\.\d{3}$", "", str(name or "")))
    return bool(re.fullmatch(
        r"(?:mat|material|m)?(?:skin|bodyskin|body|face|faceskin|head|headskin|skinface|"
        r"(?:skin|bare)(?:body|head|arm|hand|foot|feet|leg|torso)s?|"
        r"(?:body|head|arm|hand|foot|feet|leg|torso)s?skin|"
        r"肌|肌色|肌身|顔|顔肌|肌顔|身体|体|素体|皮肤|皮膚|脸|臉|头部|四肢|肌手足|肌体|"
        r"肌腕|肌足|肌胴|肌頭|肌身体|素肌|全身|"
        r"(?:躯干|軀幹|身体|身體|体|胴体|頭|脸部|面部|头部|(?:双|兩|両)?(?:臂|手臂|腕|腿|脚|腳|足|手)|赤足|脚踝|四肢)(?:肌肤|肌膚|皮肤|皮膚|肌)|"
        r"(?:双腿|雙腿)?裸腿|裸手|素手|素足|裸足|赤足|裸脚|裸臂)\d*", n))


def skin_material(material):
    # An English translation such as "Body" may be shared by many slots.
    # Only consider the primary PMX label or, if absent, the actual slot name.
    if not material:
        return False
    for data in (getattr(material, "mmd_material", None), material.get("mmd_material"), material):
        if data is not None:
            for key in ("name_j", "mmd_name_j", "mmd_material.name_j"):
                val = getattr(data, key, None) or (data.get(key) if hasattr(data, "get") else None)
                if val and str(val).strip():
                    return skin_label(val)
    return skin_label(material.name)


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


def _selected(o, rule, faces, materials):
    m = o.data
    if rule is None:
        slots = [i for i, slot in enumerate(o.material_slots) if skin_material(slot.material)]
        return np.flatnonzero(np.isin(materials, slots))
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
    return np.flatnonzero(keep)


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


def _mesh_roles(o, tri, used, mapping, aliases):
    names = list(CN)
    g = {group.index: (names.index(mapping[group.name]), group.name)
         for group in o.vertex_groups if group.name in mapping}
    scores = np.zeros((len(used), len(names)), dtype=np.float32)
    sources = {}
    for n, i in enumerate(used):
        for w in o.data.vertices[int(i)].groups:
            if w.group in g and w.weight > 1e-7:
                region_no, name = g[w.group]
                scores[n, region_no] += w.weight
                sources[name] = (aliases[name], mapping[name])
    score = scores[tri].sum(axis=1)
    role = np.array(names)[np.argmax(score, axis=1)]
    role[score.sum(axis=1) < 1e-6] = ''
    return role, sources


def _triangle_attributes(mesh):
    """Read the two evaluated Blender attributes only when every face is a triangle."""
    count = len(mesh.polygons)
    attrs = getattr(mesh, 'attributes', None)
    if attrs is None or not count or len(mesh.loops) != 3 * count:
        return None
    corners = attrs.get('.corner_vert')
    materials = attrs.get('material_index')
    if (corners is None or corners.domain != 'CORNER' or corners.data_type != 'INT'
            or len(corners.data) != 3 * count or materials is None
            or materials.domain != 'FACE' or materials.data_type != 'INT'
            or len(materials.data) != count):
        return None
    try:
        return field(corners.data, 'value'), field(materials.data, 'value')
    except (AttributeError, TypeError, RuntimeError):
        # Fall back to Blender's triangle API if a layer cannot be read in bulk.
        return None


class _MeshLayout:
    """Keep Blender's F0 triangle numbering and validate each evaluated mesh against it."""
    def __init__(self, ob, faces):
        mesh = ob.data
        self.vertices = len(mesh.vertices)
        self.slots = tuple(slot.name for slot in ob.material_slots)
        self.corners = field(mesh.loops, 'vertex_index')
        self.polygons = field(mesh.loop_triangles, 'polygon_index')
        self.materials = field(mesh.loop_triangles, 'material_index')
        # Check the actual evaluated order once per object. A material slot
        # or triangle ID must mean the same thing in every frame of the report.
        bulk = _triangle_attributes(mesh)
        self.direct = (bulk is not None
                       and np.array_equal(self.polygons, np.arange(len(mesh.polygons), dtype=np.int32))
                       and np.array_equal(self.corners, bulk[0])
                       and np.array_equal(faces, bulk[0].reshape(-1, 3))
                       and np.array_equal(self.materials, bulk[1]))

    def triangles(self, ob):
        mesh = ob.data
        error = f"{ob.name} 求值拓扑或材质发生变化，已停止采样"
        if (len(mesh.vertices) != self.vertices or len(mesh.loops) != len(self.corners)
                or tuple(slot.name for slot in ob.material_slots) != self.slots):
            raise RuntimeError(error)
        bulk = _triangle_attributes(mesh) if self.direct else None
        if bulk is not None:
            corners, materials = bulk
            faces = corners.reshape(-1, 3)
        else:
            # A quad or n-gon can change its diagonal as the pose changes.
            tr = mesh.loop_triangles
            if not np.array_equal(field(tr, 'polygon_index'), self.polygons):
                raise RuntimeError(error)
            corners = field(mesh.loops, 'vertex_index')
            materials = field(tr, 'material_index')
            faces = field(tr, 'vertices', 3)
        if not np.array_equal(corners, self.corners) or not np.array_equal(materials, self.materials):
            raise RuntimeError(error)
        return faces


class BodySurface:
    """Construct the selection once at the neutral frame. Keep it fixed during motion."""
    def __init__(self, context, rig=None, *, scope=None, allow_partial=False):
        self.rig = rig or find_rig(context)
        self.scale = float(context.scene.unit_settings.scale_length) * 1000.
        self.parts = []
        self.sources = {}
        mapping, aliases = bone_map(self.rig)
        graph = context.evaluated_depsgraph_get()
        self.scope = scope = _scope_for(context, self.rig, scope)
        components, best = [], {}
        for obj in context.scene.objects:
            if obj.type != 'MESH' or obj.find_armature() != self.rig:
                continue
            if scope is not None and obj.name not in scope:
                continue
            if scope is None and not any(skin_material(s.material) for s in obj.material_slots):
                continue
            o = obj.evaluated_get(graph)
            faces = field(o.data.loop_triangles, 'vertices', 3)
            layout = _MeshLayout(o, faces)
            ids = _selected(o, scope[obj.name] if scope is not None else None, faces, layout.materials)
            if not len(ids):
                continue
            used, remap = np.unique(faces[ids], return_inverse=True)
            tri = remap.reshape(-1, 3)
            pos = world_mm(o, used, self.scale)
            regions, sources = _mesh_roles(o, tri, used, mapping, aliases)
            # A named material can include ornaments. A painted mask or an
            # explicitly designated whole mesh, by contrast, is authoritative.
            exact = scope is not None and ('group' in scope[obj.name] or 'all' in scope[obj.name])
            cc = np.zeros(len(ids), np.int32) if exact else _components(tri, pos)
            a, b, c = pos[tri].transpose(1, 0, 2)
            area = np.linalg.norm(np.cross(b - a, c - a), axis=1) * .5
            for label in np.unique(cc):
                mask = cc == label
                # Independent ornaments may share both the skin material and hip
                # weights. Only the principal surface for each human region wins.
                token = (obj.name, int(label))
                for role in set(regions[mask]) - {''}:
                    size = float(area[mask & (regions == role)].sum())
                    if size > best.get(role, (0, None))[0]:
                        best[role] = size, token
            components.append((obj, layout, ids, cc, regions, sources, exact, (used, tri, pos)))

        token_set = {token for _, token in best.values()}
        offset = 0
        objects, ids_all, regions_all, mats = [], [], [], []
        positions, triangles = [], []
        for obj, layout, ids, cc, regions, src, exact, sample in components:
            pick = (np.isin(cc, [i for name, i in token_set if name == obj.name]) if not exact
                    else np.ones(len(ids), dtype=bool))
            if not pick.any():
                continue
            ids = ids[pick]
            role = regions[pick]
            if (role == '').any():
                raise ValueError(f"{obj.name} 主体含未识别的变形骨，需核对骨骼映射")
            # Reuse the F0 sample after dropping unrelated surface islands.
            used, tri, pos = sample
            if not pick.all():
                keep, local = np.unique(tri[pick], return_inverse=True)
                used, tri, pos = used[keep], local.reshape(-1, 3), pos[keep]
            positions.append(pos)
            triangles.append(tri.astype(np.int32) + offset)
            remap = np.full(layout.vertices, -1, dtype=np.int32)
            remap[used] = np.arange(len(used), dtype=np.int32) + offset
            offset += len(used)
            self.parts.append((obj, layout, ids, used, remap))
            objects.extend([obj.name] * len(ids))
            mats.extend(np.asarray(layout.slots or ("",))[layout.materials[ids]])
            ids_all.extend(ids)
            regions_all.extend(role)
            self.sources.update(src)
        missing = set(CN) - set(regions_all)
        self.missing = sorted(missing)
        if not regions_all or (missing and not allow_partial):
            raise ValueError("未识别完整人台。可指定 CollisionBody 顶点组或 BodyCollisionScope。缺少 " +
                             "、".join(CN[x] for x in sorted(missing)))
        self.objects = np.array(objects)
        self.tri_ids = np.array(ids_all, dtype=np.int32)
        self.materials = np.array(mats)
        self.regions = np.array(regions_all)
        self.xyz, self.faces = np.vstack(positions), np.vstack(triangles)

    def read(self, graph):
        p, f = [], []
        for obj, layout, ids, used, remap in self.parts:
            ev = obj.evaluated_get(graph)
            tris = remap[layout.triangles(ev)[ids]]
            if (tris < 0).any():
                raise RuntimeError(f"{obj.name} 主体顶点映射发生变化")
            p.append(world_mm(ev, used, self.scale))
            f.append(tris)
        return np.vstack(p), np.vstack(f)
