"""MMD skin collision inspection and iterative action-copy repair."""
bl_info = {
    "name": "Character Collision • 人物自碰撞",
    "author": "ProjectNRY",
    "version": (0, 5, 1),
    "blender": (4, 3, 0),
    "location": "View3D > Sidebar > Character",
    "description": "MMD 素体自碰撞检测与迭代修复，存档两版动作并生成左右同步的 HTML 穿模回放",
    "category": "Animation",
}

import time

from .mmd_surface import BodySurface, seam_ids
from .contact import Detector


def inspect_frame(context, current=False):
    """Use frame zero as the selection reference and always restore the playhead."""
    scene = context.scene
    if context.mode != 'OBJECT' or (context.screen and context.screen.is_animation_playing):
        raise ValueError("请在物体模式下停播后检查")
    start = time.perf_counter()
    f, sub = scene.frame_current, scene.frame_subframe
    try:
        if (f, sub) != (0, 0.0):
            scene.frame_set(0)
        mesh = BodySurface(context)
        weld = seam_ids(mesh.xyz)
        det = Detector(mesh.faces, weld, mesh.regions)
        base = det.scan(mesh.xyz, mesh.faces, 0, mesh.objects, mesh.tri_ids)
        result = base
        if current and (f != 0 or sub):
            from .rig_track import RigTrack
            from .patches import PatchMap
            track = RigTrack(mesh,context.evaluated_depsgraph_get(),2)
            scene.frame_set(f, subframe=sub)
            graph = context.evaluated_depsgraph_get()
            xyz, faces = mesh.read(graph)
            track.record(1,graph)
            result,hits = det.scan(xyz,faces,f,mesh.objects,mesh.tri_ids,with_hits=True)
            result['subframe'] = sub
            sample = track.frame_data(xyz,faces,weld)
            patches = PatchMap(sample).measure(1,hits)
            for item in patches:
                item['frame'] = f
            result['patches'] = patches
        result['rig'] = mesh.rig.name
        result['baseline_hits'] = base['crossings']
        result['elapsed'] = time.perf_counter() - start
        return result
    finally:
        if (scene.frame_current, scene.frame_subframe) != (f, sub):
            scene.frame_set(f, subframe=sub)


# The command line analyser imports the same package without requiring Blender.
try:
    import bpy
except ImportError:
    bpy = None

_last = None


def _scene_key(context):
    return bpy.data.filepath, context.scene.as_pointer()


if bpy:
    from . import panel

    class CC_OT_scan_body(bpy.types.Operator):
        bl_idname = "character_collision.scan_body"
        bl_label = "扫描人物自碰撞"
        bl_description = "从第 0 帧提取头壳、躯干和四肢，检查后恢复播放头"

        current: bpy.props.BoolProperty(name="也检查当前帧", default=False)

        def execute(self, context):
            global _last
            if panel.repair.current:
                self.report({'ERROR'},'请先结束动作复查')
                return {'CANCELLED'}
            _last = None
            try:
                info = inspect_frame(context, self.current)
            except Exception as exc:
                self.report({'ERROR'}, str(exc))
                return {'CANCELLED'}
            _last = _scene_key(context), info
            if 'patches' in info:
                from .priority import peaks
                major = peaks(info['patches'])
                area = max((e['area'] for e in major.values()), default=0.)*.01
                message = f"{len(major)} 组优先复核 · 最大单片约 {area:.1f} cm²"
            else:
                message = f"{info['crossings']} 对相交 · {info['near_pairs']} 组近距"
            self.report({'INFO'}, f"F{info['frame']} · {message}")
            return {'FINISHED'}

    class CC_PT_body(bpy.types.Panel):
        bl_idname = "CC_PT_body"
        bl_label = "人物自碰撞"
        bl_space_type = 'VIEW_3D'
        bl_region_type = 'UI'
        bl_category = "Character"

        def draw(self, context):
            layout = self.layout
            layout.label(text="MMD · 头壳、躯干、四肢")
            row = layout.row(align=True)
            row.enabled = not panel.repair.current
            row.operator("character_collision.scan_body", text="扫描 F0").current = False
            row.operator("character_collision.scan_body", text="当前帧").current = True
            panel.draw(layout,context)
            if not _last or _last[0] != _scene_key(context):
                return
            data = _last[1]
            box = layout.box()
            box.label(text=f"上次 F{data['frame']} · {data['rig']} · {data['faces']:,} 面")
            if 'patches' in data:
                from .priority import peaks, title, CLASSES
                from .anatomy import distance
                primary = peaks(data['patches'])
                joints = peaks(data['patches'],True)
                box.label(text=f"按陷入面积 · {len(primary)} 组优先复核")
                for e in sorted(primary.values(),key=lambda z:-z['area']):
                    box.label(text=f"{title(e)}　{e['area']*.01:.1f} cm² · 图距 {distance(e['a'],e['b'])}")
                    if e['kind']!='independent':
                        box.label(text=CLASSES[e['kind']], icon='INFO')
                if joints:
                    box.label(text=f"关节局部折叠另列 {len(joints)} 组")
                box = layout.box()
                box.label(text="原始三角面记录")
            box.label(text=f"相交 {data['crossings']} 对 · 近距 {data['near_pairs']} 组")
            if data['frame'] != 0 and data['baseline_hits']:
                box.label(text=f"F0 另有 {data['baseline_hits']} 对相交", icon='ERROR')
            for r in data['rows']:
                if not r['crossings'] and r['distance'] >= 2:
                    continue
                message = f"相交 {r['crossings']} 对" if r['crossings'] else f"{r['distance']:.3f} mm"
                box.label(text=f"{r['name']}　{message}")
            box.label(text=f"总用时 {data['elapsed']:.2f} s · 检测 {data['seconds']:.3f} s")
            layout.label(text="小于 2 mm 的非相交近距单列")


def register():
    for cls in panel.CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.character_collision=bpy.props.PointerProperty(type=panel.CC_Settings)
    bpy.types.Scene.character_collision_camera=bpy.props.PointerProperty(
        name="主采样摄像机",type=bpy.types.Object,
        poll=lambda scene,obj:obj.type=='CAMERA' and obj.data.type in {'ORTHO','PERSP'} and
                              scene.objects.get(obj.name)==obj,
        description="记录原动作逐帧的相机位置、朝向和镜头。留空时按参考姿态的正面计算")
    for cls in (CC_OT_scan_body, CC_PT_body):
        bpy.utils.register_class(cls)


def unregister():
    global _last
    _last = None
    if panel.repair.current:
        panel.repair.current.cancel=True
    for cls in (CC_PT_body, CC_OT_scan_body):
        bpy.utils.unregister_class(cls)
    del bpy.types.WindowManager.character_collision
    del bpy.types.Scene.character_collision_camera
    for cls in reversed(panel.CLASSES):
        bpy.utils.unregister_class(cls)
