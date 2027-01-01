"""Read the F0 body shell from MMD rigs without changing the source mesh."""
import re
import unicodedata
from collections import defaultdict
from functools import cached_property
from time import perf_counter

import numpy as np

from .surface_bindings import apply_bindings, replaced_regions, resolve_bindings
from .surface_geometry import SurfaceGeometry, _labels, drain, seam_ids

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


def _anatomical_name(name_j):
    name = unicodedata.normalize('NFKC', name_j).strip()
    match = _SIDE_SUFFIX.fullmatch(name)
    if match:
        stem, side = match.groups()
        if stem.startswith(('左', '右')):
            name = stem
        else:
            name = ('左' if side.upper() == 'L' else '右') + stem
    return name


def region(name_j):
    """Classify deform weights only. Never rewrite PMX identities or controls."""
    name = _anatomical_name(name_j)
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


def bone_map(rig, *, landmarks=None):
    roles, keys = {}, {}
    joints = defaultdict(set)
    for bone in rig.pose.bones:
        if not bone.bone.use_deform:
            continue
        original = pmx_name(bone)
        name = original
        value = region(name)
        # MMD Tools may keep the side only in the Blender bone/group suffix.
        # The PMX role always wins, even if the Blender name was edited.
        if value is None and _SIDE_SUFFIX.fullmatch(bone.name):
            name = bone.name
            value = region(name)
        if value is not None:
            if landmarks is not None:
                landmarks.setdefault(_anatomical_name(name), bone.name)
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


def _axes(rig, landmarks, scale):
    """Sample the length of a limb between pivots, not along display bone tails."""
    points = {}
    for key, name in landmarks.items():
        bone = rig.pose.bones.get(name)
        if bone:
            points[key] = np.array([rig.matrix_world @ bone.head,
                                    rig.matrix_world @ bone.tail], dtype=float) * scale
    axes = {}

    def segment(role, starts, ends):
        src = next((points[k] for k in starts if k in points), None)
        if src is None:
            return
        end = next((points[k][0] for k in ends if k in points), src[1])
        if np.linalg.norm(end - src[0]) > 1.e-5:
            axes[role] = (src[0], end)

    segment('Torso', ['上半身'], ['首', '首根元', '上半身2'])
    segment('Hip', ['下半身', '腰'], [])
    segment('Head', ['頭'], [])
    if '首' in points and '頭' in points:
        # Neck weights alone must never pass the head check. A PMX head tail
        # can be a tiny display handle, so estimate the skull from the neck.
        head = points['頭'][0]
        up = head - points['首'][0]
        if np.linalg.norm(up) > 1.e-5:
            axes['Neck'] = (points['首'][0], head)
            axes['Head'] = (head, head + 1.65 * up)
            # Eye pivots can be non-deforming MMD controls. They indicate the
            # direction of the face even when the head is turned at F0.
            eyes = {}
            for bone in rig.pose.bones:
                key = _anatomical_name(pmx_name(bone))
                if key not in ('左目', '右目'):
                    key = _anatomical_name(bone.name)
                if key in ('左目', '右目'):
                    eyes[key] = np.asarray(rig.matrix_world @ bone.head, float)*scale
            front = None
            if len(eyes) == 2:
                offset = (eyes['左目'] + eyes['右目'])*.5 - head
                front = offset - up*((offset @ up)/(up @ up))
                if np.linalg.norm(front) < .1*np.linalg.norm(up):
                    front = None
            if front is None and '左腕' in points and '右腕' in points:
                front = np.cross(points['左腕'][0]-points['右腕'][0], up)
                if rig.matrix_world.to_3x3().determinant() < 0:
                    front *= -1
            if front is not None and np.linalg.norm(front) > 1.e-5:
                axes['HeadFront'] = front/np.linalg.norm(front)
    for side, prefix in (('L', '左'), ('R', '右')):
        def limb(role, starts, ends):
            segment(side + role, [prefix + n for n in starts], [prefix + n for n in ends])
        limb('Arm', ['腕'], ['ひじ'])
        limb('Fore', ['ひじ'], ['手首'])
        limb('Hand', ['手首'], ['中指2', '中指1', '人指2', '手先'])
        limb('Thigh', ['足', '足D'], ['ひざ', 'ひざD'])
        limb('Shin', ['ひざ', 'ひざD'], ['足首', '足首D'])
        limb('Foot', ['足首', '足首D'], ['つま先', '足先EX', '足先'])
    return axes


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


_NON_SKIN = re.compile(
    r'靴|鞋|袜|襪|足袋|手袋|手套|袖|衣|服|裙|裤|褲|髪|髮|头发|頭髮|飾|饰|汗|'
    r'ソックス|ストッキング|タイツ|ブーツ|シューズ|グローブ|パンツ|スカート|エプロン|リボン|'
    r'sock|stocking|tights|shoe|boot|glove|sleeve|cloth|dress|skirt|pants|underwear|'
    r'hair|accessor|ornament|ribbon|sweat')


def _material_hint(material):
    """A small preference between geometric candidates, never a selection mask."""
    if not material:
        return 0
    data = getattr(material, 'mmd_material', None)
    names = (getattr(data, 'name_j', ''), getattr(data, 'name_e', ''), material.name)
    if any(_NON_SKIN.search(normal(name)) for name in names):
        return -1
    return int(any(skin_label(name) for name in names))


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


def _components(tri, co):
    ids = seam_ids(co)
    fv = ids[tri]
    edge = np.concatenate([fv[:, :2], fv[:, 1:]])
    return _labels(len(ids), edge)[fv[:, 0]]


def _mesh_roles(o, faces, mapping, landmarks):
    """Vote on every evaluated triangle before considering its material."""
    names = list(CN)
    groups = {g.index: names.index(mapping[g.name]) for g in o.vertex_groups if g.name in mapping}
    scores = np.zeros((len(o.data.vertices), len(names)), dtype=np.float32)
    named = set(landmarks.values())
    primary = {g.index for g in o.vertex_groups if g.name in named}
    head = next((g.index for g in o.vertex_groups if g.name == landmarks.get('頭')), -1)
    direct = np.zeros(len(scores), dtype=np.float32)
    skull = np.zeros_like(direct)
    for i, vertex in enumerate(o.data.vertices):
        for w in vertex.groups:
            if w.group in groups and w.weight > 1e-7:
                scores[i, groups[w.group]] += w.weight
                if w.group in primary:
                    direct[i] += w.weight
                if w.group == head:
                    skull[i] += w.weight
    score = scores[faces[:, 0]]
    score += scores[faces[:, 1]]
    score += scores[faces[:, 2]]
    role = np.array(names)[np.argmax(score, axis=1)]
    total = score.sum(axis=1)
    role[total < 1e-6] = ''
    denominator = np.maximum(total, 1.e-6)
    return role, direct[faces].sum(axis=1)/denominator, skull[faces].sum(axis=1)/denominator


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
        self.triangle_buffers = None
        if self.fixed and not self.direct:
            # Some PMX imports expose no material_index attribute. Read the
            # actual polygon arrays in that case without requesting a fresh
            # Blender tessellation of an already triangular mesh each frame.
            try:
                starts = field(mesh.polygons, 'loop_start')
                indices = field(mesh.polygons, 'material_index')
                if (np.array_equal(starts, np.arange(0, len(self.corners), 3, dtype=np.int32))
                        and np.array_equal(indices, materials)):
                    self.triangle_buffers = (starts, np.empty_like(starts),
                                             np.empty_like(self.corners), indices)
            except (AttributeError, TypeError, RuntimeError):
                pass
        self.coords = np.empty(3 * self.vertices, np.float32)
        self.poly_ids = np.empty_like(self.polygons)
        self.tri_loops = None
        self.loop_access = False
        if self.buffers is not None and not self.fixed:
            self.tri_loops = np.empty_like(faces)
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
        elif self.triangle_buffers is not None:
            starts, current, corners, materials = self.triangle_buffers
            mesh.polygons.foreach_get('loop_start', current)
            if not np.array_equal(current, starts):
                raise RuntimeError(error)
            mesh.loops.foreach_get('vertex_index', corners)
            mesh.polygons.foreach_get('material_index', materials)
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
        if (self.fixed and bulk is None and self.triangle_buffers is None
                and not np.array_equal(faces, self.corners.reshape(-1, 3))):
            raise RuntimeError(error)
        return faces


class _WeightedMesh:
    """Keep source triangle IDs, including candidates rejected by the automatic pass."""
    def __init__(self, obj, evaluated, source, mapping, landmarks, scale, rule):
        self.obj, self.name = obj, source.name
        self.faces = field(evaluated.data.loop_triangles, 'vertices', 3)
        self.regions, self.direct, self.skull = _mesh_roles(evaluated, self.faces, mapping, landmarks)
        self.materials = field(evaluated.data.loop_triangles, 'material_index')
        self.xyz = world_mm(evaluated, slice(None), scale)
        self.mirrored = evaluated.matrix_world.to_3x3().determinant() < 0.
        self.slots = []
        for index in range(max(len(evaluated.material_slots), int(self.materials.max(initial=0))+1)):
            slot = evaluated.material_slots[index] if index < len(evaluated.material_slots) else None
            mat = slot.material if slot else None
            # FULL_COPY can append .001 to names. UI rules refer to source slots.
            if index < len(source.material_slots):
                mat = source.material_slots[index].material
            self.slots.append(dict(object=self.name, slot=index, material=mat.name if mat else '',
                                   hint=_material_hint(mat),
                                   visible=getattr(getattr(mat, 'mmd_material', None), 'alpha', 1.) > .001))
        self.exact = rule is not None and ('group' in rule or 'all' in rule)
        self.keep = (_explicit_mask(evaluated, rule, self.faces, self.materials) if rule is not None
                     else np.zeros(len(self.faces), dtype=bool))


def _legacy_islands(meshes):
    """Preserve the original slots-only scope contract. Group and all are exact."""
    best, parts = {}, []
    for mesh in meshes:
        ids = np.flatnonzero(mesh.keep)
        if not len(ids):
            continue
        used, local = np.unique(mesh.faces[ids], return_inverse=True)
        tri = local.reshape(-1, 3)
        xyz = mesh.xyz[used]
        cc = np.zeros(len(ids), np.int32) if mesh.exact else _components(tri, xyz)
        a, b, c = xyz[tri].transpose(1, 0, 2)
        area = np.linalg.norm(np.cross(b-a, c-a), axis=1) * .5
        roles = mesh.regions[ids]
        for label in np.unique(cc):
            mask = cc == label
            for role in set(roles[mask]) - {''}:
                size = float(area[mask & (roles == role)].sum())
                if size > best.get(role, (0, None))[0]:
                    best[role] = size, (mesh, int(label))
        if not mesh.exact:
            parts.append((mesh, ids, cc))
    for mesh, ids, cc in parts:
        mesh.keep[ids] = np.isin(cc, [n for _, (m, n) in best.values() if m is mesh])


class CoverageError(ValueError):
    """Keep all candidate rows available even when a required region is missing."""
    def __init__(self, coverage):
        self.coverage = coverage
        missing = [r for r in coverage['regions'] if not r['triangles']]
        reason = '、'.join(r['label'] for r in missing if not r['slots'])
        empty = '、'.join(r['label'] for r in missing if r['slots'])
        details = [s for s in (reason and f'{reason}未找到对应的蒙皮三角面',
                                empty and f'{empty}有权重但未选中表面') if s]
        if coverage['unassigned']:
            details.append(f"{coverage['unassigned']:,} 个选中面未分区，请使用整片归入")
        super().__init__('未识别完整人台。' + '。'.join(details) +
                         '。请在「蒙皮绑定」中检查 F0 覆盖并指定范围。')


class BodySurface:
    """Construct the selection once at the neutral frame. Keep it fixed during motion."""
    def __init__(self, context, rig=None, *, scope=None, stage=None, diagnose=False):
        drain(self._build(context, rig, scope, stage, diagnose))

    @classmethod
    def prepare(cls, context, stage, *, diagnose=False):
        body = cls.__new__(cls)
        yield from body._build(context, None, None, stage, diagnose)
        return body

    def _build(self, context, rig, scope, stage, diagnose):
        yield '读取骨骼与蒙皮权重'
        started = perf_counter()
        self.rig = stage.rig if stage else (rig or find_rig(context))
        self.scale = float(context.scene.unit_settings.scale_length) * 1000.
        self.parts = []
        self.sources = {}
        landmarks = {}
        mapping, aliases = bone_map(self.rig, landmarks=landmarks)
        graph = context.evaluated_depsgraph_get()
        axes = _axes(self.rig.evaluated_get(graph), landmarks, self.scale)
        self.scope = stage.scope if stage else _scope_for(context, self.rig, scope)
        rules = stage.bindings if stage else resolve_bindings(context.scene, self.rig)
        bound = {rule['object'] for rule in rules}
        meshes = []
        for obj in context.scene.objects:
            if obj.type != 'MESH' or obj.find_armature() != self.rig:
                continue
            source = stage.source.objects[stage.names[obj.name]] if stage else obj
            rule = self.scope.get(obj.name) if self.scope else None
            if self.scope and rule is None and source.name not in bound:
                continue
            o = obj.evaluated_get(graph)
            if rule is None and source.name not in bound and not any(g.name in mapping for g in o.vertex_groups):
                continue
            meshes.append(_WeightedMesh(obj, o, source, mapping, landmarks, self.scale, rule))
        # A redraw may invalidate evaluated RNA. Only retain the cloned source
        # objects and copied arrays while the topology work yields to Blender.
        graph = o = None
        yield '建立 F0 网格'
        geometry = SurfaceGeometry(meshes, axes)
        if self.scope:
            _legacy_islands(meshes)
        else:
            yield from geometry.select_steps(replaced_regions(rules, CN))
        yield '复核绑定与覆盖'
        graph = context.evaluated_depsgraph_get()
        for mesh in meshes:
            mesh.evaluated = mesh.obj.evaluated_get(graph)
            data = mesh.evaluated.data
            if (len(data.vertices) != len(mesh.xyz)
                    or not np.array_equal(field(data.loop_triangles, 'vertices', 3), mesh.faces)
                    or not np.array_equal(field(data.loop_triangles, 'material_index'), mesh.materials)):
                raise RuntimeError(f'{mesh.name} 准备期间的网格或材质发生变化')
        apply_bindings(meshes, rules)
        geometry.prefer_manual()
        self.coverage = geometry.describe(CN, rules, bool(self.scope))
        self.coverage['rig'] = stage.names[self.rig.name] if stage else self.rig.name
        for row in self.coverage['regions']:
            row['bones'] = [b for b in landmarks.values() if mapping[b] == row['role']]
        self.coverage['timing_ms']['selection'] = round((perf_counter() - started)*1000, 2)
        if diagnose:
            return
        if self.coverage['unassigned'] or any(not row['triangles'] for row in self.coverage['regions']):
            raise CoverageError(self.coverage)

        offset = 0
        objects, ids_all, regions_all, mats = [], [], [], []
        positions, triangles = [], []
        for mesh in meshes:
            obj = mesh.obj
            ids = np.flatnonzero(mesh.keep)
            if not len(ids):
                continue
            role = mesh.regions[ids]
            used, local = np.unique(mesh.faces[ids], return_inverse=True)
            positions.append(mesh.xyz[used])
            triangles.append(local.reshape(-1, 3).astype(np.int32) + offset)
            layout = _MeshLayout(mesh.evaluated, mesh.faces, mesh.materials)
            original = stage.source.objects[mesh.name] if stage else obj
            layout.source_slots = tuple(s.name for s in original.material_slots)
            remap = np.full(layout.vertices, -1, dtype=np.int32)
            remap[used] = np.arange(len(used), dtype=np.int32) + offset
            offset += len(used)
            self.parts.append((obj, layout, ids, used, remap))
            objects.extend([mesh.name] * len(ids))
            mats.extend(np.asarray([slot['material'] for slot in mesh.slots])[mesh.materials[ids]])
            ids_all.extend(ids)
            regions_all.extend(role)
            self.sources.update(_mesh_sources(mesh.evaluated, used, mapping, aliases))
        self.objects = np.array(objects)
        self.tri_ids = np.array(ids_all, dtype=np.int32)
        self.materials = np.array(mats)
        self.regions = np.array(regions_all)
        self.xyz, self.faces = np.vstack(positions), np.vstack(triangles)
        self.fixed = all(part[1].fixed for part in self.parts)
        self._triangles = None if self.fixed else np.empty_like(self.faces)

    @cached_property
    def weld(self):
        # Only the final body vertices are valid solver indices. Reuse this
        # mapping for the same F0 selection across repair passes.
        return seam_ids(self.xyz)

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
