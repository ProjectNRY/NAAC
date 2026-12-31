"""Blender sampling entry. F0 is evaluated before any requested action range."""
import json
import time
import traceback
from pathlib import Path

import numpy as np

from .mmd_surface import BodySurface, seam_ids
from .contact import Detector
from .jobs import save


def _baseline(mesh, weld, cache):
    """Only reuse F0 within a session when the entire detector input matches."""
    data = (mesh.xyz, mesh.faces, weld, mesh.regions, mesh.objects, mesh.tri_ids)
    if cache and all(np.array_equal(a, b) for a, b in zip(data, cache["input"])):
        return cache["result"]
    detector = Detector(mesh.faces, weld, mesh.regions)
    result = detector.scan(mesh.xyz, mesh.faces, 0, mesh.objects, mesh.tri_ids)
    result.update(folded=0, baseline_hits=result["crossings"])
    if cache is not None:
        cache.update(input=tuple(np.copy(item) for item in data), result=result)
    return result


def capture(context, directory, end=0, *, rig=None, guard=None, progress=None, on_finish=None,
            camera=None, stream=None, check_baseline=True, baseline_cache=None):
    import bpy
    scene, project = context.scene, bpy.data.filepath
    if context.mode != 'OBJECT' or (context.screen and context.screen.is_animation_playing):
        raise RuntimeError("请在物体模式下停播")
    if not 0 <= end <= scene.frame_end:
        raise ValueError("结束帧超出场景范围")
    out = Path(directory)
    out.mkdir(exist_ok=True, parents=True)
    marker = out / 'Sample.json'
    if marker.exists():
        info = json.loads(marker.read_text(encoding='utf8'))
        if info.get('status') == 'running':
            raise RuntimeError(f"上次采样尚未结束，请检查 {marker}")
    original = (scene.frame_current, scene.frame_subframe)
    t0 = time.perf_counter()
    timings=dict(evaluate=0.,mesh=0.,pose_camera=0.,between_ticks=0.)
    yielded=None
    meta = dict(format='character-collision-v1', status='running', source=project, start=0, end=end,
                fps=scene.render.fps/scene.render.fps_base, units='mm')
    def status(state, **extra):
        meta.update(status=state, **extra)
        tmp = marker.with_suffix('.tmp')
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf8')
        tmp.replace(marker)

    def restore():
        if (bpy.data.filepath == project and bpy.context.scene == scene and
                not (bpy.context.screen and bpy.context.screen.is_animation_playing) and
                (scene.frame_current, scene.frame_subframe) != original):
            scene.frame_set(original[0], subframe=original[1])

    status('running')
    try:
        if original != (0, 0.):
            scene.frame_set(0)
        obj = BodySurface(context,rig=rig)
        weld = seam_ids(obj.xyz)
        baseline = None
        if check_baseline:
            baseline = _baseline(obj, weld, baseline_cache)
            save(out / "Baseline.json", baseline)
            if end and baseline["crossings"]:
                raise RuntimeError(f"F0 存在 {baseline['crossings']} 对相交，请先处理基准网格")
        meta.update(rig=obj.rig.name, regions=sorted(set(obj.regions)), bone_keys=obj.sources,
                    vertices=len(obj.xyz), triangles=len(obj.faces))
        np.savez(out/'Surface.npz', weld=weld, regions=obj.regions, objects=obj.objects,
                 triangle_ids=obj.tri_ids, materials=obj.materials)
        xyz = np.lib.format.open_memmap(out/'Positions.npy', mode='w+', dtype=np.float64,
                                        shape=(end+1, *obj.xyz.shape))
        triangles = np.lib.format.open_memmap(out/'Faces.npy', mode='w+', dtype=np.int32,
                                              shape=(end+1, *obj.faces.shape))
        xyz[0], triangles[0] = obj.xyz, obj.faces
        track = camera_track = None
        if end:
            from .rig_track import RigTrack
            track = RigTrack(obj,context.evaluated_depsgraph_get(),end+1,include_weights=True)
            meta['control_track'] = True
            if camera is not None:
                from .guidance import CameraTrack
                camera_track=CameraTrack(camera,scene,obj.scale,end+1)
                camera_track.record(0,context.evaluated_depsgraph_get())
        prefix=0
        cursor = 1
    except Exception:
        status('failed', error=traceback.format_exc())
        restore()
        raise

    def tick():
        nonlocal cursor,prefix,yielded
        try:
            if yielded is not None:
                timings['between_ticks']+=time.perf_counter()-yielded
            if bpy.data.filepath != project or bpy.context.scene != scene:
                raise RuntimeError('采样时切换了场景')
            if bpy.context.mode != 'OBJECT' or (bpy.context.screen and bpy.context.screen.is_animation_playing):
                raise RuntimeError('采样中止，播放或编辑状态已改变')
            if guard:
                guard(cursor-1)
            until = time.perf_counter()+.16
            while cursor <= end and time.perf_counter() < until:
                begin=time.perf_counter()
                scene.frame_set(cursor)
                graph = bpy.context.evaluated_depsgraph_get()
                evaluated=time.perf_counter()
                xyz[cursor], triangles[cursor] = obj.read(graph)
                measured=time.perf_counter()
                track.record(cursor,graph)
                if camera_track:
                    camera_track.record(cursor,graph)
                timings['evaluate']+=evaluated-begin
                timings['mesh']+=measured-evaluated
                timings['pose_camera']+=time.perf_counter()-measured
                cursor += 1
            if stream and not prefix and 90<=cursor<=end:
                prefix=cursor
                track.save(out,prefix=prefix)
                stream(cursor)
            if progress:
                progress(cursor,end+1)
            if cursor <= end:
                yielded=time.perf_counter()
                return .015
            xyz.flush()
            triangles.flush()
            if track:
                track.save(out,weights=not prefix)
            if camera_track:
                camera_track.save(out)
            status('complete', seconds=time.perf_counter()-t0, samples=cursor,timings=timings)
        except Exception:
            status('failed', error=traceback.format_exc(), samples=cursor)
            restore()
            if on_finish:
                on_finish(meta.copy())
                return None
            raise
        restore()
        if on_finish:
            on_finish(meta.copy())
        return None

    if end:
        bpy.app.timers.register(tick, first_interval=.05)
    else:
        tick()
    return baseline
