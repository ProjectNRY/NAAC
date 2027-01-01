"""Blender sampling entry. F0 is evaluated before any requested action range."""
import json
import time
import traceback
from pathlib import Path

import numpy as np

from .mmd_surface import BodySurface
from . import bridge
from .naac_frames import FaceWriter, FORMAT


def capture(context, directory, end=0, *, rig=None, guard=None, progress=None, on_finish=None,
            camera=None, stream=None, check_baseline=True, program=None,
            stage=None, sample_wait_ms=0, on_surface=None):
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
    wait_ms=max(0,min(200,int(sample_wait_ms)))
    timings.update(batches=0,requested_wait=0.,scheduler_overhead=0.)
    yielded=None
    triangles=None
    meta = dict(format=FORMAT, status='running', source=project, start=0, end=end,
                sample_wait_ms=wait_ms,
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
        obj = stage.surface(context, capture=True) if stage else BodySurface(context, rig=rig)
        meta['coverage'] = obj.coverage
        if on_surface:
            on_surface(obj.coverage)
        if stage:
            meta.update(f0_peak_mm=stage.f0_peak_mm,
                        skipped_uv=stage.skipped_uv,simulated_meshes=stage.simulated_meshes,
                        disable_rigid_body=stage.disable_rigid_body, mute_other_meshes=stage.mute_other_meshes,
                        hidden_meshes=stage.hidden, muted_meshes=stage.muted, fallback=stage.fallback)
        weld = obj.weld
        baseline = None
        if check_baseline:
            baseline = bridge.inspect(obj, weld, program=program)
            bridge.save(out / "Baseline.json", baseline)
            # Existing F0 intersections are reported separately. Keep the full
            # surface so new contacts on the same body parts remain detectable.
            meta['baseline_crossings'] = baseline['crossings']
        meta.update(rig=stage.names[obj.rig.name] if stage else obj.rig.name, regions=sorted(set(obj.regions)), bone_keys=obj.sources,
                    vertices=len(obj.xyz), triangles=len(obj.faces))
        np.savez(out/'Surface.npz', weld=weld, regions=obj.regions, **bridge.surface_ids(obj))
        xyz = np.lib.format.open_memmap(out/'Positions.npy', mode='w+', dtype=np.float64,
                                        shape=(end+1, *obj.xyz.shape))
        triangles = FaceWriter(out, end+1, obj.faces, obj.fixed)
        xyz[0] = obj.xyz
        status('running', face_format='constant' if obj.fixed else 'delta')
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
        if triangles is not None: triangles.close()
        status('failed', error=traceback.format_exc())
        restore()
        raise

    def tick():
        nonlocal cursor,prefix,yielded,xyz,triangles
        if triangles is None: return None
        try:
            if yielded is not None:
                delay=time.perf_counter()-yielded
                remaining=wait_ms/1000.-delay
                if remaining>0.:
                    if guard: guard(cursor-1)
                    return remaining
                timings['between_ticks']+=delay
                timings['scheduler_overhead']+=max(0.,delay-wait_ms/1000.)
            if bpy.data.filepath != project or bpy.context.scene != scene:
                raise RuntimeError('采样时切换了场景')
            if bpy.context.mode != 'OBJECT' or (bpy.context.screen and bpy.context.screen.is_animation_playing):
                raise RuntimeError('采样中止，播放或编辑状态已改变')
            if guard:
                guard(cursor-1)
            timings['batches']+=1
            # Amortize longer requested waits while keeping the foreground responsive.
            until = time.perf_counter()+min(.40,.16+wait_ms*.001)
            while cursor <= end and time.perf_counter() < until:
                begin=time.perf_counter()
                scene.frame_set(cursor)
                graph = bpy.context.evaluated_depsgraph_get()
                evaluated=time.perf_counter()
                sample, faces = obj.read(graph, xyz[cursor])
                del sample
                triangles.write(cursor, faces)
                measured=time.perf_counter()
                track.record(cursor,graph)
                if camera_track:
                    camera_track.record(cursor,graph)
                timings['evaluate']+=evaluated-begin
                timings['mesh']+=measured-evaluated
                timings['pose_camera']+=time.perf_counter()-measured
                cursor += 1
            triangles.flush()
            # Joint classification is provisional until the final full pose
            # check. Start the worker early on slow rigs and short actions.
            if stream and not prefix and 16<=cursor<=end:
                prefix=cursor
                track.save(out,prefix=prefix)
                stream(cursor)
            if progress:
                progress(cursor,end+1)
            if cursor <= end:
                yielded=time.perf_counter()
                timings['requested_wait']+=wait_ms/1000.
                return wait_ms/1000.
            xyz.flush()
            xyz=None
            triangles.close()
            meta.update(changed_face_frames=triangles.changed)
            if track:
                track.save(out,weights=not prefix)
            if camera_track:
                camera_track.save(out)
            status('complete', seconds=time.perf_counter()-t0, samples=cursor,timings=timings)
        except Exception as exc:
            if stage: stage.release_capture=None
            triangles.close()
            xyz=triangles=None
            if isinstance(exc,InterruptedError):
                status('cancelled', samples=cursor)
            else:
                status('failed', error=traceback.format_exc(), samples=cursor)
            restore()
            if on_finish:
                on_finish(meta.copy())
                return None
            raise
        if stage: stage.release_capture=None
        restore()
        if on_finish:
            on_finish(meta.copy())
        return None

    def interrupt():
        nonlocal xyz,triangles
        if bpy.app.timers.is_registered(tick):
            bpy.app.timers.unregister(tick)
        if triangles is not None:
            triangles.close()
        xyz=triangles=None
        try:
            status('cancelled',samples=cursor)
        except OSError:
            pass

    if end:
        if stage: stage.release_capture=interrupt
        bpy.app.timers.register(tick, first_interval=0.)
    else:
        tick()
    return baseline
