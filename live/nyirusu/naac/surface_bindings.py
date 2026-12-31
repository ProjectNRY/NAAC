# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve local surface corrections against the source objects before FULL_COPY."""
import numpy as np


GROUPS = {
    'ARMS': ('LArm', 'LFore', 'RArm', 'RFore'),
    'HANDS': ('LHand', 'RHand'),
    'LEGS': ('LThigh', 'LShin', 'LFoot', 'RThigh', 'RShin', 'RFoot'),
}


def replaced_regions(rules, regions):
    """Do not spend rays ranking a base selection the user has replaced."""
    replaced = set()
    for rule in rules:
        if rule['mode'] == 'REPLACE':
            target = rule['target']
            replaced.update(regions if target == 'ALL' else GROUPS.get(target, (target,)))
    return replaced


def resolve_bindings(scene, rig):
    """Snapshot only plain data. Material names may change on the sampling copy."""
    rules = []
    for i, row in enumerate(getattr(rig, 'live_nyirusu_naac_bindings', ()), 1):
        if not row.enabled:
            continue
        obj = row.mesh
        prefix = f'蒙皮绑定第 {i} 条'
        if (not obj or obj.type != 'MESH' or scene.objects.get(obj.name) != obj
                or obj.find_armature() != rig):
            raise ValueError(f'{prefix}，请选择当前骨架的网格')
        rule = dict(number=i, object=obj.name, target=row.target, mode=row.mode,
                    source=row.source, assign=row.assign and row.target not in GROUPS
                    and row.target != 'ALL' and row.mode != 'EXCLUDE')
        if row.source == 'MATERIAL':
            slots = [n for n, slot in enumerate(obj.material_slots)
                     if slot.material and slot.name == row.material]
            if not slots:
                raise ValueError(f'{prefix}，请重新选择 {obj.name} 的材质')
            rule.update(material=row.material, slots=slots)
        elif row.source == 'GROUP':
            if not row.group or obj.vertex_groups.get(row.group) is None:
                raise ValueError(f'{prefix}，请重新选择 {obj.name} 的顶点组')
            rule.update(group=row.group, threshold=row.threshold)
        rules.append(rule)
    return rules


def _mask(mesh, rule):
    if 'slots' in rule:
        return np.isin(mesh.materials, rule['slots'])
    if 'group' in rule:
        ob = mesh.evaluated
        group = ob.vertex_groups.get(rule['group'])
        if group is None:
            raise ValueError(f"求值后的网格缺少顶点组 {rule['group']}")
        threshold = rule['threshold']
        selected = np.fromiter((any(w.group == group.index and w.weight >= threshold
                                    for w in v.groups) for v in ob.data.vertices),
                               bool, len(ob.data.vertices))
        return selected[mesh.faces].all(axis=1)
    return np.ones(len(mesh.faces), dtype=bool)


def apply_bindings(meshes, rules):
    """Union replacements across objects. Exclusions win regardless of row order."""
    by_name = {mesh.name: mesh for mesh in meshes}
    for mesh in meshes:
        mesh.manual = np.zeros(len(mesh.faces), dtype=bool)
        mesh.blocked = np.zeros(len(mesh.faces), dtype=bool)
    overrides, selections = {}, []
    for rule in rules:
        mesh = by_name.get(rule['object'])
        if mesh is None:
            raise ValueError(f"蒙皮绑定第 {rule['number']} 条，采样副本中缺少 {rule['object']}")
        mask = _mask(mesh, rule)
        selections.append((rule, mesh, mask))
        if rule['assign']:
            assigned = overrides.setdefault(mesh, np.zeros(len(mask), dtype=bool))
            if np.any(mask & assigned & (mesh.regions != rule['target'])):
                raise ValueError(f"蒙皮绑定第 {rule['number']} 条，同一三角面不能指定给两个部位")
            mesh.regions[mask] = rule['target']
            assigned |= mask
    for rule, mesh, mask in selections:
        target = rule['target']
        roles = GROUPS.get(target, (target,))
        if target != 'ALL':
            mask &= np.isin(mesh.regions, roles)
        if not mask.any():
            raise ValueError(f"蒙皮绑定第 {rule['number']} 条没有匹配的完整三角面，请核对部位或顶点组")
        if rule['mode'] == 'EXCLUDE':
            mesh.blocked |= mask
            continue
        if np.any(mesh.regions[mask] == ''):
            raise ValueError(f"蒙皮绑定第 {rule['number']} 条含未分区的面，请指定单个部位并启用整片归入")
        if rule['mode'] == 'REPLACE':
            for other in meshes:
                if target == 'ALL':
                    other.keep[:] = False
                else:
                    other.keep[np.isin(other.regions, roles)] = False
        mesh.manual |= mask
    for mesh in meshes:
        mesh.manual &= ~mesh.blocked
        mesh.keep = (mesh.keep | mesh.manual) & ~mesh.blocked
