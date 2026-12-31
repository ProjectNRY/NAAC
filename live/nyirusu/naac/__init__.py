# SPDX-License-Identifier: GPL-3.0-or-later
"""MMD skin collision inspection and iterative action-copy repair."""
bl_info = {
    "name": "NAAC-Plugin",
    "author": "CyanFalse (ProjectNRY)",
    "version": (0, 9, 5),
    "blender": (4, 4, 0),
    "location": "View3D > Sidebar > NAAC-Plugin",
    "description": "MMD 动作穿模检测与修复",
    "category": "Animation",
}

import time

ADDON_ID = __package__.replace(".", "_")

from .mmd_surface import BodySurface, CoverageError, seam_ids, character_rig
from . import bridge


def inspect_frame(context, current=False):
    """Use frame zero as the selection reference and always restore the playhead."""
    scene = context.scene
    if context.mode != 'OBJECT' or (context.screen and context.screen.is_animation_playing):
        raise ValueError("请在物体模式下停播后检查")
    from .mmd_surface import find_rig
    from .stage import open_stage
    program = bridge.check()
    start = time.perf_counter()
    f, sub = scene.frame_current, scene.frame_subframe
    options = context.window_manager.live_nyirusu_naac
    rig = find_rig(context)
    stage = open_stage(context, rig, None, options.disable_rigid_body, options.mute_other_meshes)
    try:
        mesh = stage.surface(context)
        weld = mesh.weld
        pair = None
        if current and (f != 0 or sub):
            from .rig_track import RigTrack
            track = RigTrack(mesh, context.evaluated_depsgraph_get(), 2)
            stage.scene.frame_set(f, subframe=sub)
            graph = context.evaluated_depsgraph_get()
            xyz, faces = mesh.read(graph)
            track.record(1, graph)
            pair = (f, sub, xyz, faces, track)
        result = bridge.inspect(mesh, weld, current=pair, program=program)
        result['rig'] = rig.name
        panel.repair.remember_surface(stage.source, rig, mesh.coverage)
        result['elapsed'] = time.perf_counter() - start
        return result
    finally:
        stage.close()


try:
    import bpy
except ImportError:
    bpy = None

_last = None


def _scene_key(context):
    return bpy.data.filepath, context.scene.as_pointer()


if bpy:
    from . import panel

    class LIVE_NYIRUSU_NAAC_OT_scan_body(bpy.types.Operator):
        bl_idname = "live_nyirusu_naac.scan_body"
        bl_label = "检查单帧"
        @classmethod
        def description(cls, context, properties):
            if properties.current:
                return "对照 F0 检查当前帧，折叠未加重的重复近距"
            return "检查参考姿态。完成后回到当前位置"

        current: bpy.props.BoolProperty(name="也检查当前帧", default=False)

        def execute(self, context):
            global _last
            if panel.repair.current:
                self.report({'ERROR'},'请先结束动作复查')
                return {'CANCELLED'}
            _last = None
            try:
                info = inspect_frame(context, self.current)
            except CoverageError as exc:
                from .mmd_surface import find_rig
                panel.repair.remember_surface(context.scene, find_rig(context), exc.coverage)
                self.report({'ERROR'}, str(exc))
                return {'CANCELLED'}
            except bridge.SolverUnavailable as exc:
                self.report({'INFO'}, str(exc))
                return {'CANCELLED'}
            except Exception as exc:
                self.report({'ERROR'}, str(exc))
                return {'CANCELLED'}
            _last = _scene_key(context), info
            self.report({'INFO'}, f"F{info['frame']}  相交 {info['crossings']} 对  近距 {info['near_pairs']-info['folded']} 组")
            return {'FINISHED'}

    class LIVE_NYIRUSU_NAAC_PT_body(bpy.types.Panel):
        bl_idname = "LIVE_NYIRUSU_NAAC_PT_body"
        bl_label = bl_info["name"]
        bl_space_type = 'VIEW_3D'
        bl_region_type = 'UI'
        bl_category = bl_info["name"]

        def draw(self, context):
            scan = _last[1] if _last and _last[0] == _scene_key(context) else None
            panel.draw(self.layout, context, scan)


def register():
    for cls in panel.CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.live_nyirusu_naac=bpy.props.PointerProperty(type=panel.NAAC_Settings)
    bpy.types.Object.live_nyirusu_naac_bindings = bpy.props.CollectionProperty(
        type=panel.surface_panel.NAAC_SurfaceBinding, name='NAAC 蒙皮绑定')
    bpy.types.Scene.live_nyirusu_naac_target=bpy.props.PointerProperty(
        name="角色骨架",type=bpy.types.Object,poll=character_rig,
        description="多个角色时指定本次检查的骨架")
    bpy.types.Scene.live_nyirusu_naac_camera=bpy.props.PointerProperty(
        name="参考相机",type=bpy.types.Object,
        poll=lambda scene,obj:obj.type=='CAMERA' and obj.data.type in {'ORTHO','PERSP'} and
                              scene.objects.get(obj.name)==obj,
        description="记录原动作逐帧的相机位置、朝向和镜头。留空时按参考姿态的正面计算")
    for cls in (LIVE_NYIRUSU_NAAC_OT_scan_body, LIVE_NYIRUSU_NAAC_PT_body):
        bpy.utils.register_class(cls)
    for handlers in (bpy.app.handlers.load_pre,bpy.app.handlers.save_pre):
        handlers.append(panel.repair.interrupt_job)


def unregister():
    global _last
    _last = None
    for handlers in (bpy.app.handlers.load_pre,bpy.app.handlers.save_pre):
        if panel.repair.interrupt_job in handlers:
            handlers.remove(panel.repair.interrupt_job)
    panel.repair.interrupt_job()
    for cls in (LIVE_NYIRUSU_NAAC_PT_body, LIVE_NYIRUSU_NAAC_OT_scan_body):
        bpy.utils.unregister_class(cls)
    del bpy.types.WindowManager.live_nyirusu_naac
    del bpy.types.Object.live_nyirusu_naac_bindings
    del bpy.types.Scene.live_nyirusu_naac_target
    del bpy.types.Scene.live_nyirusu_naac_camera
    for cls in reversed(panel.CLASSES):
        bpy.utils.unregister_class(cls)
