# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-rig surface bindings and the last F0 coverage snapshot."""
import json
from pathlib import Path
import bpy

from . import repair
from .mmd_surface import CN, find_rig
from .stage import prepare_stage


REGIONS = [(role, label, '') for role, label in CN.items()]
TARGETS = [
    ('ALL', '全部部位', '按原有变形权重分区，适合一个材质包含多个部位'),
    ('ARMS', '双臂', '左右肩、上臂与前臂，按权重区分左右'),
    ('HANDS', '双手', '左右手和手指，按权重区分左右'),
    ('LEGS', '双腿和足', '左右大腿、小腿和足，按权重区分左右'),
] + REGIONS


def _bound_mesh(self, obj):
    return obj.type == 'MESH' and obj.find_armature() == self.id_data


class NAAC_SurfaceBinding(bpy.types.PropertyGroup):
    enabled: bpy.props.BoolProperty(name='启用', default=True, options=set())
    target: bpy.props.EnumProperty(name='部位', items=TARGETS, options=set())
    mode: bpy.props.EnumProperty(name='方式', options=set(), items=[
        ('ADD', '补选', '在现有范围上增加指定面，保留其它部位'),
        ('REPLACE', '替换', '清除目标部位的基础范围，仅保留手动选入的面。多条规则取并集'),
        ('EXCLUDE', '排除', '从最终结果移除指定面，优先于补选和替换')])
    mesh: bpy.props.PointerProperty(name='网格', type=bpy.types.Object, poll=_bound_mesh, options=set())
    source: bpy.props.EnumProperty(name='来源', options=set(), items=[
        ('MATERIAL', '材质', '选用网格上使用这个材质的面'),
        ('GROUP', '顶点组', '可用骨骼同名组或自定义蒙皮遮罩'),
        ('MESH', '整个网格', '选用网格中属于该部位的所有面')])
    material: bpy.props.StringProperty(name='材质', options=set())
    group: bpy.props.StringProperty(name='顶点组', options=set())
    threshold: bpy.props.FloatProperty(name='最小权重', min=.001, max=1., default=.5,
        description='三个顶点在该组中的权重均须达到此值', options=set())
    assign: bpy.props.BoolProperty(name='整片归入所选部位', options=set(),
        description='忽略所选范围的原分区，直接指定为这个部位。仅影响碰撞面，不重写骨骼或顶点权重')


class LIVE_NYIRUSU_NAAC_OT_binding(bpy.types.Operator):
    bl_idname = 'live_nyirusu_naac.binding'
    bl_label = '编辑蒙皮绑定'
    bl_options = {'UNDO'}
    index: bpy.props.IntProperty(default=-1, options={'SKIP_SAVE'})
    obj: bpy.props.StringProperty(options={'SKIP_SAVE'})
    material: bpy.props.StringProperty(options={'SKIP_SAVE'})
    target: bpy.props.StringProperty(default='ALL', options={'SKIP_SAVE'})
    mode: bpy.props.StringProperty(default='ADD', options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.index >= 0:
            return '删除这条规则，保留模型和原有权重'
        if properties.obj:
            return ('补选' if properties.mode == 'ADD' else '排除') + '当前部位使用这一材质的所有面'
        return '为当前骨架添加一条规则，随工程保存'

    def execute(self, context):
        if repair.current:
            return {'CANCELLED'}
        try:
            rig = find_rig(context)
            if not rig.is_editable:
                raise ValueError('请先本地化角色骨架或建立可写的库覆盖')
            rules = rig.live_nyirusu_naac_bindings
            if self.index >= 0:
                if self.index >= len(rules):
                    raise ValueError('绑定列表已更改，请重新选择')
                rules.remove(self.index)
            else:
                choices = [o for o in context.scene.objects if o.type == 'MESH' and o.find_armature() == rig]
                obj = context.scene.objects.get(self.obj) if self.obj else None
                if self.obj and (obj not in choices or not any(
                        slot.material and slot.name == self.material for slot in obj.material_slots)):
                    raise ValueError('网格或材质已变化，请重新检查 F0 覆盖')
                if not obj:
                    active = context.active_object
                    obj = active if active in choices else (choices[0] if len(choices) == 1 else None)
                if self.target not in {k for k, _, _ in TARGETS} or self.mode not in {'ADD', 'EXCLUDE'}:
                    raise ValueError('绑定部位或方式无效')
                if self.obj:
                    for existing in rules:
                        if (existing.mesh == obj and existing.target == self.target
                                and existing.source == 'MATERIAL' and existing.material == self.material
                                and not existing.assign and existing.mode in {'ADD', 'EXCLUDE'}):
                            existing.enabled = True
                            existing.mode = self.mode
                            return {'FINISHED'}
                rule = rules.add()
                rule.mesh = obj
                rule.target = self.target
                rule.mode = self.mode
                rule.material = self.material
        except (ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def _rule(box, item, index):
    row = box.row(align=True)
    row.prop(item, 'enabled', text='')
    edits = row.row(align=True)
    edits.enabled = item.enabled
    edits.prop(item, 'target', text='')
    edits.prop(item, 'mode', text='')
    row.operator('live_nyirusu_naac.binding', text='', icon='X').index = index
    if not item.enabled:
        return
    box.prop(item, 'mesh', text='网格')
    mesh = item.mesh
    if not mesh or mesh.type != 'MESH':
        return
    box.prop(item, 'source', expand=True)
    if item.source == 'MATERIAL':
        box.prop_search(item, 'material', mesh, 'material_slots', text='材质', icon='MATERIAL')
    elif item.source == 'GROUP':
        box.prop_search(item, 'group', mesh, 'vertex_groups', text='顶点组', icon='GROUP_VERTEX')
        box.prop(item, 'threshold', slider=True)
    if item.target in CN and item.mode != 'EXCLUDE':
        box.prop(item, 'assign')
    if item.mode == 'REPLACE' and item.target == 'ALL':
        box.label(text='替换全身范围，保留手动选入的面', icon='INFO')


def _rings(row, coverage):
    return '未测' if row['rings'] is None else f"{row['rings']}/{coverage['rings']} 段"


def _slot_action(row, slot, role, mode, text):
    op = row.operator('live_nyirusu_naac.binding', text=text)
    op.obj, op.material = slot['object'], slot['material']
    op.target, op.mode = role, mode


def _coverage(layout, scene, rig, opts, coverage):
    from .surface_bindings import resolve_bindings
    rows = coverage['regions']
    layout.label(text=f"上次 F0 · {coverage['meshes']} 个网格 · {coverage['triangles']:,} 面")
    try:
        changed = coverage['bindings'] != resolve_bindings(scene, rig)
    except ValueError:
        changed = True
    if changed:
        layout.label(text='绑定有变化，请重新检查覆盖', icon='INFO')
    if coverage['duplicates']:
        layout.label(text=f"自动筛选已去重 {coverage['duplicates']:,} 面")
    topology = coverage.get('topology')
    if topology:
        layout.label(text=f"接合 {topology['joined_edges']:,} 条边 · 射线 {coverage['ray_casts']:,} 条")
    if coverage.get('timing_ms'):
        elapsed = coverage['timing_ms']
        layout.label(text=f"选面 {elapsed['selection']:.1f} ms · 其中射线 {elapsed['rays']:.1f} ms")
    layout.prop(opts, 'surface_overview', text='全部部位覆盖', emboss=False,
                icon='TRIA_DOWN' if opts.surface_overview else 'TRIA_RIGHT')
    if opts.surface_overview:
        col = layout.column(align=True)
        for r in rows:
            line = col.row(align=True)
            line.label(text=r['label'], icon='ERROR' if r['warnings'] else 'CHECKMARK')
            line.label(text=f"{r['triangles']:,} 面")
            line.label(text=_rings(r, coverage))
    current = next(r for r in rows if r['role'] == opts.surface_region)
    detail = layout.box()
    detail.prop(opts, 'surface_region', text='部位')
    decision = current.get('selection', {})
    if decision.get('method') in {'topology', 'topology_rays'}:
        method = '拓扑 + 射线加权' if decision['ray_casts'] else '拓扑'
        detail.label(text=f"{method} · 初选 {decision['selected_islands']} / {decision['islands']} 个连通片")
    elif decision.get('method') in {'manual', 'explicit'}:
        detail.label(text='手动指定范围')
    for warning in current['warnings']:
        detail.label(text=warning, icon='ERROR')
    detail.label(text=f"{_rings(current, coverage)} · {current['triangles']:,} 面 · {current['area_cm2']:.1f} cm²")
    if current.get('sections') and current['warnings']:
        detail.label(text='覆盖方向  ' + '  '.join(map(str, current['sections'])))
    if current.get('neck_sections'):
        detail.label(text='颈部方向  ' + '  '.join(map(str, current['neck_sections'])))
        if 'front_rings' in decision:
            detail.label(text=f"初选面部 {decision['front_rings']}/{coverage['rings']} 段 · 头骨权重 {decision['direct_head']:.0%}")
        if decision.get('neck_added'):
            detail.label(text=f"从躯干接续颈部 {decision['neck_added']:,} 面")
    if current.get('bones'):
        detail.label(text='、'.join(current['bones'][:5]), icon='BONE_DATA', translate=False)
    if not current['slots']:
        detail.label(text='可添加规则并将整片归入这个部位', icon='INFO')
        return
    detail.label(text='已选 / 候选三角面')
    slots = current['slots']
    if len(slots) > 6:
        detail.prop(opts, 'surface_all_slots', text=f'显示全部 {len(slots)} 个候选槽')
        if not opts.surface_all_slots:
            slots = slots[:6]
    for slot in slots:
        col = detail.column(align=True)
        material = slot['material'] or '无材质'
        if 'head_weight' in slot:
            col.label(text=f"{slot['slot']} · {material} · 头骨 {slot['head_weight']:.0%}",translate=False)
            if coverage['meshes'] > 1:
                col.label(text=slot['object'],translate=False)
        else:
            col.label(text=f"{slot['object']} · {slot['slot']} · {material}", translate=False)
        row = col.row(align=True)
        row.label(text=f"{slot['selected']:,} / {slot['candidates']:,}",
                  icon='PINNED' if slot['manual'] else 'NONE')
        if slot['material'] and rig.is_editable:
            if slot['selected'] < slot['candidates']:
                _slot_action(row, slot, current['role'], 'ADD', '补选')
            if slot['selected']:
                _slot_action(row, slot, current['role'], 'EXCLUDE', '排除')


def draw(layout, context, rig, opts, ready):
    if not rig:
        return
    bindings = rig.live_nyirusu_naac_bindings
    coverage = repair.last_surface(context.scene, rig)
    warnings = [row for row in coverage['regions'] if row['warnings']] if coverage else []
    header, body = layout.panel('live_nyirusu_naac_Surface', default_closed=True)
    count = sum(rule.enabled for rule in bindings)
    title = '蒙皮绑定' + (f' · {count} 条规则' if count else ' · 高级')
    if warnings:
        title += f' · {len(warnings)} 处待复核'
    if coverage and coverage['unassigned']:
        title += ' · 存在未分区面'
    header.label(text=title, icon='ERROR' if warnings or (coverage and coverage['unassigned']) else 'MESH_DATA')
    if body is None:
        return
    row = body.row()
    row.enabled = ready
    row.operator('live_nyirusu_naac.check_body', text='检查 F0 覆盖', icon='VIEWZOOM')
    if coverage:
        if coverage['unassigned']:
            body.label(text=f"{coverage['unassigned']:,} 面缺少分区，请整片归入部位", icon='ERROR')
        if warnings:
            body.label(text='、'.join(r['label'] for r in warnings), icon='INFO')
        body.operator('live_nyirusu_naac.export_surface', text='导出上次覆盖明细', icon='EXPORT')
        _coverage(body, context.scene, rig, opts, coverage)
    else:
        body.label(text='先检查各部位，也可直接指定蒙皮')
    body.separator(factor=.5)
    if coverage and coverage['base'] == 'explicit':
        body.label(text='以原有自定义范围为基础', icon='INFO')
    col = body.column(align=True)
    col.enabled = rig.is_editable
    for index, item in enumerate(bindings):
        _rule(col.box(), item, index)
    op = col.operator('live_nyirusu_naac.binding', text='添加蒙皮规则', icon='ADD')
    op.target = opts.surface_region if coverage else 'ALL'
    if bindings:
        body.label(text='补选与替换取并集，最后执行排除')


class LIVE_NYIRUSU_NAAC_OT_export_surface(bpy.types.Operator):
    bl_idname = 'live_nyirusu_naac.export_surface'
    bl_label = '导出蒙皮覆盖明细'
    bl_description = '导出上次 F0 检查的骨骼、对象、材质、覆盖统计与规则，不含模型坐标或动作'
    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default='*.json', options={'HIDDEN'})
    check_existing: bpy.props.BoolProperty(default=True, options={'HIDDEN'})

    def invoke(self, context, event):
        self.filepath = 'Surface.json'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            coverage = repair.last_surface(context.scene, find_rig(context))
            if not coverage:
                raise ValueError('请先检查 F0 覆盖')
            path = Path(bpy.path.abspath(self.filepath))
            if path.suffix.lower() != '.json':
                raise ValueError('请选择 .json 文件')
            path.write_text(json.dumps(coverage, ensure_ascii=False, indent=2), encoding='utf8')
        except (ValueError, OSError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, f'已导出 {path.name}')
        return {'FINISHED'}


class LIVE_NYIRUSU_NAAC_OT_check_body(repair.InspectionOperator, bpy.types.Operator):
    bl_idname = 'live_nyirusu_naac.check_body'
    bl_label = '检查主体范围'
    bl_description = '在临时场景核对 F0 蒙皮和骨段覆盖，不调用求解器。结果见「蒙皮绑定」'

    def inspect_steps(self, context):
        rig = find_rig(context)
        opts = context.window_manager.live_nyirusu_naac
        # Do not require complete coverage in order to inspect missing regions.
        stage = yield from prepare_stage(context, rig, None, opts.disable_rigid_body, False, diagnose=True)
        try:
            coverage = stage.coverage
        finally:
            stage.close()
        repair.remember_surface(stage.source, rig, coverage)
        warnings = [row for row in coverage['regions'] if row['warnings']]
        if warnings:
            opts.surface_region = warnings[0]['role']
        summary = f"{coverage['meshes']} 个网格 · {coverage['triangles']:,} 面"
        if coverage['unassigned']:
            self.report({'WARNING'}, f"{summary} · {coverage['unassigned']:,} 个面需手动分区")
        elif warnings:
            self.report({'WARNING'}, f'{summary} · {len(warnings)} 个部位需复核，见「蒙皮绑定」')
        else:
            self.report({'INFO'}, summary + ' · 详见「蒙皮绑定」')
