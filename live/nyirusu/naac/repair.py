"""Timer-driven repair session. Only the main thread may touch Blender RNA."""
import subprocess
import tempfile
import time
import traceback
from pathlib import Path
from datetime import datetime

import bpy
import numpy as np

from .action_edit import (describe,bind,apply,fingerprint,guard_fingers,guard_range,activate,
                          repair_range,style_hash,guard_style,active_slot,load_repair)
from .stage import open_stage
from .capture import capture
from .kinematics import ReferencePose
from .mmd_surface import CoverageError, find_rig
from . import bridge
from .bridge import save,load

current=None
last=None
_surface=None


def remember_surface(scene, rig, coverage):
    """Store plain metadata only. Never keep a sampled Blender object alive."""
    global _surface
    _surface = (scene.session_uid, rig.session_uid, coverage)


def last_surface(scene, rig):
    if _surface and _surface[:2] == (scene.session_uid, rig.session_uid):
        return _surface[2]


def _refresh():
    for w in bpy.context.window_manager.windows:
        for area in w.screen.areas:
            if area.type=='VIEW_3D':
                area.tag_redraw()


def start(context,directory,iterations=3,motion_start=1,*,cache_root=None,spacing=1.35,
          camera=None,fidelity=.35,visual=1.,auto_apply=True,sample_wait_ms=50,
          disable_rigid_body=True,mute_other_meshes=True,repair_start=None,repair_end=None):
    global current,last
    if current is not None: raise RuntimeError('已有动作任务正在运行')
    if context.mode!='OBJECT' or (context.screen and context.screen.is_animation_playing):
        raise ValueError('请在物体模式下暂停播放')
    range_mode='FULL' if repair_start is None and repair_end is None else 'CUSTOM'
    first,stop=repair_range(context.scene.frame_end,repair_start,repair_end)
    if type(motion_start) is not int or not 0<=motion_start<=context.scene.frame_end:
        raise ValueError('统计起帧超出场景范围')
    if not 0<=iterations<=10 or not .2<=spacing<=5.:
        raise ValueError('请检查迭代上限与面积采样间距')
    directory=Path(directory).resolve()
    if directory.exists() and any(directory.iterdir()):
        raise ValueError('请为本次报告使用空目录')
    if camera is not None and (camera.type!='CAMERA' or camera.data.type not in ('PERSP','ORTHO')
                               or context.scene.objects.get(camera.name)!=camera):
        raise ValueError('请指定本场景的透视或正交摄像机')
    if not (0.<=fidelity<=1. and 0.<=visual<=3.): raise ValueError('请检查动作保真参数')
    settings = dict(auto_apply=bool(auto_apply and iterations), sample_wait_ms=max(0,min(int(sample_wait_ms),200)),
                    range_mode=range_mode,repair_start=first,repair_end=stop,
                    disable_rigid_body=bool(disable_rigid_body), mute_other_meshes=bool(mute_other_meshes))
    job=Session(context,directory,iterations,motion_start,cache_root,spacing,camera,fidelity,visual,settings)
    current=job
    last=None
    try:
        staging=time.perf_counter()
        job.stage=open_stage(context,job.rig,camera,disable_rigid_body,mute_other_meshes)
        job.info.update(muted_meshes=job.stage.muted,hidden_meshes=job.stage.hidden,
                        startup_seconds=staging-job.started,snapshot_seconds=time.perf_counter()-staging,
                        isolation_fallback=job.stage.fallback)
        save(job.work/'Run.json',job.info)
        job.begin_scan()
    except Exception as exc:
        error = traceback.format_exc()
        try:
            if isinstance(exc, CoverageError):
                job.record_surface(exc.coverage)
        finally:
            job.finish(error)
        raise
    return job



class SampleExport:
    exporting = True
    cancel = False

    def __init__(self, context, folder):
        self.folder = folder
        self.project = bpy.data.filepath
        self.rig = find_rig(context)
        self.state = dict(done=0, total=context.scene.frame_end+1)
        self.stage = None

    def guard(self, _frame):
        if self.cancel:
            raise InterruptedError("已取消导出")
        self.stage.guard()

    def progress(self, done, total):
        self.state.update(done=done, total=total)
        _refresh()

    def complete(self, meta):
        global current, last
        if current is not self: return
        self.stage.close()
        current = None
        if meta.get('coverage') and self.project == bpy.data.filepath:
            remember_surface(self.stage.source, self.rig, meta['coverage'])
        last = dict(project=self.project, rig=meta.get("rig"), work=str(self.folder),
                    output=str(self.folder), exported=meta.get("status")=="complete",
                    error=meta.get("error"), phase="已取消" if self.cancel else "导出采样")
        _refresh()


def export_sample(context, folder, *, sample_wait_ms=50, disable_rigid_body=True, mute_other_meshes=True):
    global current
    if current is not None or context.scene.frame_end < 1:
        raise ValueError("请先结束当前任务并设置动画帧范围")
    job = SampleExport(context, folder)
    current = job
    try:
        job.stage=open_stage(context, job.rig, context.scene.live_nyirusu_naac_camera,
                             disable_rigid_body,mute_other_meshes)
        capture(context, folder, context.scene.frame_end, rig=job.stage.rig, guard=job.guard,
                progress=job.progress, on_finish=job.complete, check_baseline=False,
                camera=job.stage.camera, stage=job.stage, sample_wait_ms=sample_wait_ms)
    except Exception as exc:
        if job.stage: job.stage.close()
        current = None
        if isinstance(exc, CoverageError):
            remember_surface(context.scene, job.rig, exc.coverage)
        raise


class Session:
    def __init__(self,context,dest,iterations,motion_start,cache_root,spacing,camera,fidelity,visual,settings):
        self.started=time.perf_counter()
        self.program=bridge.check()
        self.stage=None
        self.scene=context.scene
        self.project=bpy.data.filepath
        self.rig=find_rig(context)
        ad=self.rig.animation_data
        if not ad or not ad.action: raise ValueError('主骨架没有活动动作')
        if ad.use_nla and any(not tr.mute and len(tr.strips) for tr in ad.nla_tracks):
            raise ValueError('动作存在 NLA 混合，请先提供独立动作')
        if self.scene.is_nla_tweakmode or ad.action_influence!=1. or ad.action_blend_type!='REPLACE':
            raise ValueError('请先退出 NLA 微调并使用完整权重的替换动作')
        if not self.rig.is_editable: raise ValueError('主骨架未本地化或没有可写的库覆盖')
        self.orig=ad.action
        self.slot=active_slot(self.rig)
        self.end=self.scene.frame_end
        controls,skipped=describe(self.rig,self.orig,self.slot,self.end)
        self.hash=fingerprint(self.orig,self.slot)
        self.output=dest
        self.retain_samples=cache_root is not None
        dest.mkdir(parents=True,exist_ok=True)
        if cache_root: Path(cache_root).mkdir(parents=True,exist_ok=True)
        self.work=Path(tempfile.mkdtemp(prefix='Collision_',dir=cache_root))
        self.info=dict(protocol=bridge.PROTOCOL, **settings, project=self.project,rig=self.rig.name,action=self.orig.name,
                       slot=self.slot,source_hash=self.hash,source_style=style_hash(self.orig,self.slot),
                       iterations=iterations,
                       motion_start=motion_start,end=self.end,output=str(dest),
                       fps=self.scene.render.fps/self.scene.render.fps_base,
                       controls=controls,skipped=skipped,spacing=spacing,
                       camera=camera.name if camera else None,fidelity=fidelity,visual=visual,
                       adaptive_flex=bool(visual),
                       created=datetime.now().isoformat(timespec='seconds'))
        save(self.work/'Run.json',self.info)
        self.preview=self.best=None
        self.best_index=0
        self.step=0
        self.cancel=False
        self.process=None
        self.capture_active=False
        self.candidate_hash=''
        self.state={}
        self.stamp=0.
        self.update('准备采样')

    def update(self,phase,done=0,total=0):
        now=time.perf_counter()
        if phase==self.state.get('phase') and now-self.stamp<.45 and (not total or done!=total): return
        self.stamp=now
        self.state=dict(step=self.step,maximum=self.info['iterations'],phase=phase,
                        repair_start=self.info['repair_start'],repair_end=self.info['repair_end'],
                        range_mode=self.info['range_mode'],motion_start=self.info['motion_start'],
                        done=done,total=total,best=self.best_index,work=str(self.work),
                        output=str(self.output),seconds=round(now-self.started,2))
        if phase=='采样与复查': self.state['scanned']=self.measured
        save(self.work/'Status.json',self.state)
        _refresh()

    def guard(self,frame=None):
        if self.cancel: raise InterruptedError('任务已取消')
        ctx=bpy.context
        self.stage.guard()
        if (self.scene.frame_end!=self.end or self.stage.scene.frame_end!=self.end
                or self.rig.name != self.info['rig']):
            raise RuntimeError('场景、文件或结束帧已改变')
        if ctx.mode!='OBJECT' or (ctx.screen and ctx.screen.is_animation_playing):
            raise RuntimeError('请保持物体模式并暂停播放')
        if (not self.rig.animation_data or self.rig.animation_data.action!=self.orig
                or self.orig.name!=self.info['action']
                or self.stage.rig.animation_data.action!=(self.preview or self.stage.action)):
            raise RuntimeError('活动动作已改变')
        if frame is not None and (self.stage.scene.frame_current!=frame or self.stage.scene.frame_subframe!=0.):
            raise RuntimeError('采样期间播放头被移走')
        if frame is None and fingerprint(self.orig,self.slot)!=self.hash:
            raise RuntimeError('原动作已被编辑，停止任务')

    def record_surface(self, coverage):
        remember_surface(self.scene, self.rig, coverage)
        self.info['coverage'] = coverage
        save(self.output/'Surface.json', coverage)
        save(self.work/'Run.json', self.info)

    def begin_scan(self):
        self.guard()
        self.streaming=False
        self.published=0
        self.measured=0
        self.update('采样动作副本' if self.step else '采样原动作',0,self.end+1)
        self.capture_active=True
        capture(bpy.context,self.work/str(self.step),self.end,rig=self.stage.rig,guard=self.guard,
                progress=self.capture_progress,stream=self.begin_stream,
                program=self.program,
                on_surface=self.record_surface if self.step == 0 else None,
                camera=None if self.step else self.stage.camera,on_finish=self.captured,
                stage=self.stage,sample_wait_ms=self.info['sample_wait_ms'])

    def publish(self,i,finished=False):
        save(self.work/str(self.step)/'Ready.json',dict(ready=i,finished=finished,
                                                        published_at=time.perf_counter()))
        self.published=i

    def begin_stream(self,i):
        self.publish(i)
        self.spawn(False,stream=True)
        self.streaming=True

    def capture_progress(self,i,n):
        if not self.streaming:
            self.update('采样动作副本' if self.step else '采样原动作',i,n)
            return
        if self.process.poll() is not None:
            raise RuntimeError('并行检测异常退出，见 '+str(self.work/'Worker.log'))
        if i-self.published>=10: self.publish(i)
        status=load(self.work/'Worker.json',optional=True)
        if status and status['step']==self.step and status['phase']=='全身复查':
            self.measured=status['done']
        self.update('采样与复查',i,n)

    def restore(self):
        if self.preview is not None and self.stage and self.stage.scene is not None:
            if self.stage.rig.animation_data.action == self.preview:
                bind(self.stage.rig,self.stage.action,self.slot)

    def captured(self,meta):
        self.capture_active=False
        if self.cancel:
            self.finish()
            return
        if meta['status']!='complete':
            self.finish(meta.get('error') or '采样未完成')
            return
        try:
            self.guard()
            if self.preview and (fingerprint(self.preview,self.slot)!=self.candidate_hash
                                 or style_hash(self.preview,self.slot)!=self.candidate_style):
                raise RuntimeError('采样时副本被编辑，已停止')
            self.restore()
            self.publish(self.end+1,finished=True)
            if not self.streaming:
                self.spawn(False)
            bpy.app.timers.register(self.poll,first_interval=.3)
        except Exception:
            self.finish(traceback.format_exc())

    def begin_review(self):
        from .archive import archive_actions
        self.guard()
        self.info.update(best=self.best_index,preview=self.best.name if self.best else None,
                         preview_style=style_hash(self.best,self.slot) if self.best else None,
                         applied=False,backup_name=None,applied_name=None,
                         preview_hash=fingerprint(self.best,self.slot) if self.best else None,
                         source_restored=self.rig.animation_data.action==self.orig,
                         wall_seconds=time.perf_counter()-self.started)
        self.update('存档原动作和复核动作')
        guard_style(self.orig,self.info,'source_style')
        self.info['fingers']=guard_fingers(self.rig,self.orig,self.best,self.slot)
        guard_range(self.orig,self.best,self.info)
        archive_actions(self.info,self.orig,self.best)
        save(self.work/'Run.json',self.info)
        save(self.output/'Action.json',self.info)
        try:
            from .workbench import Workbench
            self.player=Workbench(self.work,self.best_index,self.review_guard,
                                  self.update,self.review_done)
            self.player.start()
        except Exception:
            self.review_done(traceback.format_exc())

    def review_guard(self):
        if self.cancel: raise RuntimeError('用户已停止回放输出')
        self.stage.guard()
        if bpy.context.mode!='OBJECT' or (bpy.context.screen and bpy.context.screen.is_animation_playing):
            raise RuntimeError('回放输出期间请勿播放或编辑')

    def review_done(self,error):
        if current is not self: return
        self.player=None
        if self.cancel:
            self.finish()
            return
        try:
            self.guard()
            if error:
                (self.work/'Workbench.log').write_text(error,encoding='utf8')
                self.info['workbench_error']=error.strip().splitlines()[-1]
                save(self.work/'Run.json',self.info)
            self.spawn(True)
            bpy.app.timers.register(self.poll,first_interval=.2)
        except Exception:
            self.finish(traceback.format_exc())


    def spawn(self,report,*,stream=False):
        self.reporting=report
        self.update('整理复核报告' if report else '启动全身复查')
        self.process=bridge.start_job(self.program,self.work,self.step,report=report,stream=stream)

    def drop(self,act):
        if act is not None and act!=self.orig and not act.users:
            bpy.data.actions.remove(act)

    def release_samples(self):
        # Keep explicit caches and reports. Remove only large numerical scratch
        # files created by this session. Retain logs even after cancellation.
        if self.retain_samples: return
        root=self.work.resolve()
        if root.parent!=Path(tempfile.gettempdir()).resolve() or not root.name.startswith('Collision_'):
            return
        for step in range(self.step+1):
            sub=root/str(step)
            if sub.resolve()!=sub: continue
            for name in ('Faces.npy','FaceRanges.npy','FaceDeltas.bin','Positions.npy','Pose.npz','Weights.npz','Surface.npz',
                         'Pairs.json','Patches.json','Requested.json','Keys.json','Regressions.json','Edits.npz',
                         'Overlay.npz','Protected.json','Prefix.npz','Ready.json','Guidance.npz',
                          'Deferred.json','SelfWarnings.json','InitialCrossings.json'):
                p=sub/name
                if p.resolve()!=p: continue
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
        frames=root/'Frames'
        if frames.is_dir() and frames.resolve()==frames:
            for t in range(self.end+1):
                for ext in ('webp','png'):
                    p=frames/f'{t:06d}.{ext}'
                    if p.resolve()!=p: continue
                    try: p.unlink(missing_ok=True)
                    except OSError: pass

    def poll(self):
        if current is not self: return None
        try:
            if self.cancel:
                self.finish()
                return None
            code=self.process.poll()
            if code is None:
                info=load(self.work/'Worker.json',optional=True)
                if info and info['step']==self.step and (not self.reporting or info['phase']!='本轮完成'):
                    self.update(info['phase'],info['done'],info['total'])
                return .35
            self.process=None
            if code:
                log=self.work/'Worker.log'
                with log.open('rb') as stream:
                    stream.seek(max(0,log.stat().st_size-4096))
                    tail=stream.read().decode('utf-8',errors='replace').strip().splitlines()
                raise RuntimeError(tail[-1] if tail else '后台处理失败，请查看 '+str(log))
            if self.reporting:
                self.guard()
                info=load(self.output/'Action.json')
                info['report_seconds']=time.perf_counter()-self.started-self.info['wall_seconds']
                save(self.output/'Action.json',info)
                self.finish()
                return None
            stats=load(self.work/str(self.step)/'Metrics.json')
            if (stats['step']!=self.step or stats['samples']!=self.end+1 or
                    (stats.get('repair_start'),stats.get('repair_end')) !=
                    (self.info['repair_start'],self.info['repair_end'])):
                raise RuntimeError('全段复查未完成或修正范围与任务不符')
            if self.preview:
                if (fingerprint(self.preview,self.slot)!=self.candidate_hash
                        or style_hash(self.preview,self.slot)!=self.candidate_style):
                    raise RuntimeError('复查时副本被编辑，已停止')
                self.drop(self.best)
                self.best,self.best_index=self.preview,self.step
                self.preview=None
            self.guard()
            if not stats['next']:
                if self.best is not None and fingerprint(self.best,self.slot)==self.hash:
                    self.drop(self.best)
                    self.best=None
                if self.best is not None:
                    self.best.name='CollisionGesture' if self.info['adaptive_flex'] else 'CollisionRepair'
                    self.best.use_fake_user=False
                self.begin_review()
                return None
            self.step+=1
            self.update('调整关键帧')
            sub=self.work/str(self.step)
            self.preview=self.orig.copy()
            self.candidate_hash=''
            self.preview.use_fake_user=False
            self.preview.name='CollisionCandidate'
            with np.load(sub/'Edits.npz') as z:
                edits={k:z[k] for k in z.files}
            base=ReferencePose(self.work/'0')
            changes=apply(self.preview,self.info,base,edits)
            guard_range(self.orig,self.preview,self.info)
            guard_fingers(self.rig,self.orig,self.preview,self.slot)
            save(sub/'Keys.json',changes)
            self.candidate_hash=fingerprint(self.preview,self.slot)
            self.candidate_style=style_hash(self.preview,self.slot)
            bind(self.stage.rig,self.preview,self.slot)
            self.stage.scene.frame_set(0)
            self.begin_scan()
            return None
        except Exception:
            self.finish(traceback.format_exc())
            return None

    def finish(self,error=''):
        global current,last
        if current is not self:
            return
        try:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            if self.stage:
                self.stage.close()
            if self.preview and (not self.candidate_hash or fingerprint(self.preview,self.slot)==self.candidate_hash):
                self.drop(self.preview)
            notice=''
            selected=self.best
            if error or self.cancel:
                self.drop(selected)
                selected=None
            if selected and self.info['auto_apply']:
                try:
                    if (bpy.context.scene!=self.scene or bpy.data.filepath!=self.project
                            or find_rig(bpy.context)!=self.rig):
                        raise ValueError('当前场景或骨架已改变')
                    _apply_result(bpy.context,self.rig,self.orig,selected,self.output)
                except Exception as exc:
                    notice=str(exc)
            showing=selected is not None and self.rig.animation_data.action==selected
            name=selected.name if selected else None
            if selected and not showing and fingerprint(selected,self.slot)==self.info['preview_hash']:
                # An unchecked result lives in Actions.blend until explicitly applied.
                self.drop(selected)
            self.update('已取消' if self.cancel else ('中止' if error else '完成'))
            self.state.update(error=error,notice=notice,original=self.orig.name,
                              rig=self.rig.name,project=self.project,slot=self.slot,
                              scan_only=not self.info['iterations'],showing_preview=showing,
                              preview=name,stored_only=bool(name and not showing),
                              source_restored=self.rig.animation_data.action==self.orig,
                              unchanged=fingerprint(self.orig,self.slot)==self.hash)
            if not error and not self.cancel:
                self.state['summary']=load(self.work/str(self.best_index)/'Metrics.json')
                self.state['before']=load(self.work/'0'/'Metrics.json')
            self.release_samples()
            save(self.work/'Status.json',self.state)
            if error and not self.cancel:
                print('[NAAC-Plugin]',error.strip().splitlines()[-1])
        finally:
            current=None
            last=self.state.copy()
            _refresh()


def _apply_result(context,rig,original,selected,folder):
    path=folder/'Action.json'
    info=load_repair(folder)
    def commit(before,after):
        info.update(backup_name=before,applied_name=after,applied=True,source_restored=False)
        save(path,info)
    activate(context,rig,original,selected,info,commit)


def apply_stored(context,rig,status):
    folder=Path(status['output'])
    info=load_repair(folder)
    if (bpy.data.filepath!=info['project'] or rig.name!=info['rig'] or
            rig.animation_data.action.name!=info['action']):
        raise ValueError('原场景或活动动作不匹配')
    with bpy.data.libraries.load(str(folder/'Actions.blend'),link=False) as (library,request):
        name=info['archive']['after']
        if name not in library.actions:
            raise ValueError('找不到存档修复版')
        request.actions=[name]
    selected=request.actions[0]
    original=rig.animation_data.action
    try:
        _apply_result(context,rig,original,selected,folder)
    except Exception:
        if selected and selected.users<=int(selected.use_fake_user):
            bpy.data.actions.remove(selected)
        raise
    status.update(original=original.name,preview=selected.name,stored_only=False,
                  showing_preview=True,source_restored=False,notice='')

@bpy.app.handlers.persistent
def interrupt_job(*_):
    """Do not carry transient scenes or live numerical jobs across file operations."""
    job = current
    if job is None:
        return
    job.cancel = True
    player = getattr(job, "player", None)
    if player is not None and player.writer is not None:
        try:
            player.writer.close(abort=True)
        except (OSError, RuntimeError):
            pass
        player.writer = None
    if isinstance(job, SampleExport):
        job.complete(dict(status='cancelled'))
    else:
        job.finish()
