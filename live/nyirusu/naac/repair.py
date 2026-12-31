"""Timer-driven repair session. Only the main thread may touch Blender RNA."""
import tempfile
import time
import traceback
from pathlib import Path
from datetime import datetime

import bpy
import numpy as np

from .action_edit import describe,bind,apply,fingerprint,guard_fingers
from .capture import capture
from .kinematics import ReferencePose
from .mmd_surface import find_rig
from . import bridge
from .bridge import save,load

current=None
last=None


def _refresh():
    for w in bpy.context.window_manager.windows:
        for area in w.screen.areas:
            if area.type=='VIEW_3D':
                area.tag_redraw()


def start(context,directory,iterations=3,motion_start=1,*,cache_root=None,spacing=1.35,
          camera=None,fidelity=.35,visual=1.):
    global current,last
    if current is not None: raise RuntimeError('已有动作任务正在运行')
    if context.mode!='OBJECT' or (context.screen and context.screen.is_animation_playing):
        raise ValueError('请在物体模式下暂停播放')
    if context.scene.frame_end<1 or not 0<=motion_start<=context.scene.frame_end:
        raise ValueError('请检查动作起帧与场景结束帧')
    if not 0<=iterations<=10 or not .2<=spacing<=5.:
        raise ValueError('请检查迭代上限与面积采样间距')
    directory=Path(directory).resolve()
    if directory.exists() and any(directory.iterdir()):
        raise ValueError('请为本次报告使用空目录')
    if camera is not None and (camera.type!='CAMERA' or camera.data.type not in ('PERSP','ORTHO')
                               or context.scene.objects.get(camera.name)!=camera):
        raise ValueError('请指定本场景的透视或正交摄像机')
    if not (0.<=fidelity<=1. and 0.<=visual<=3.): raise ValueError('请检查动作保真参数')
    job=Session(context,directory,iterations,motion_start,cache_root,spacing,camera,fidelity,visual)
    current=job
    last=None
    try:
        job.begin_scan()
    except Exception:
        job.finish(traceback.format_exc())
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

    def guard(self, _frame):
        if self.cancel:
            raise RuntimeError("已取消导出")

    def progress(self, done, total):
        self.state.update(done=done, total=total)
        _refresh()

    def complete(self, meta):
        global current, last
        current = None
        last = dict(project=self.project, rig=meta.get("rig"), work=str(self.folder),
                    output=str(self.folder), exported=meta.get("status")=="complete",
                    error=meta.get("error"), phase="已取消" if self.cancel else "导出采样")
        _refresh()


def export_sample(context, folder):
    global current
    if current is not None or context.scene.frame_end < 1:
        raise ValueError("请先结束当前任务并设置动画帧范围")
    job = SampleExport(context, folder)
    current = job
    try:
        capture(context, folder, context.scene.frame_end, rig=job.rig, guard=job.guard,
                progress=job.progress, on_finish=job.complete, check_baseline=False,
                camera=context.scene.live_nyirusu_naac_camera)
    except Exception:
        current = None
        raise


class Session:
    def __init__(self,context,dest,iterations,motion_start,cache_root,spacing,camera,fidelity,visual):
        self.program=bridge.executable()
        self.baseline_cache={}
        self.started=time.perf_counter()
        self.scene=context.scene
        self.project=bpy.data.filepath
        self.frame=(self.scene.frame_current,self.scene.frame_subframe)
        self.rig=find_rig(context)
        ad=self.rig.animation_data
        if not ad or not ad.action: raise ValueError('主骨架没有活动动作')
        if ad.use_nla and any(not tr.mute and len(tr.strips) for tr in ad.nla_tracks):
            raise ValueError('动作存在 NLA 混合，请先提供独立动作')
        if self.scene.is_nla_tweakmode or ad.action_influence!=1. or ad.action_blend_type!='REPLACE':
            raise ValueError('请先退出 NLA 微调并使用完整权重的替换动作')
        if not self.rig.is_editable: raise ValueError('主骨架未本地化或没有可写的库覆盖')
        self.orig=ad.action
        self.camera=camera
        self.slot=ad.action_slot.identifier if getattr(ad,'action_slot',None) else ''
        self.end=self.scene.frame_end
        controls,skipped=describe(self.rig,self.orig,self.slot,self.end)
        self.hash=fingerprint(self.orig,self.slot)
        self.output=dest
        self.retain_samples=cache_root is not None
        dest.mkdir(parents=True,exist_ok=True)
        if cache_root: Path(cache_root).mkdir(parents=True,exist_ok=True)
        self.work=Path(tempfile.mkdtemp(prefix='Collision_',dir=cache_root))
        self.info=dict(protocol=1, prepare_view=True, project=self.project,rig=self.rig.name,action=self.orig.name,
                       slot=self.slot,source_hash=self.hash,iterations=iterations,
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
                        done=done,total=total,best=self.best_index,work=str(self.work),
                        output=str(self.output),seconds=round(now-self.started,2))
        if phase=='采样与复查': self.state['scanned']=self.measured
        save(self.work/'Status.json',self.state)
        _refresh()

    def guard(self,frame=None):
        if self.cancel: raise RuntimeError('任务已取消')
        ctx=bpy.context
        if ctx.scene!=self.scene or bpy.data.filepath!=self.project or self.scene.frame_end!=self.end:
            raise RuntimeError('场景、文件或结束帧已改变')
        if ctx.mode!='OBJECT' or (ctx.screen and ctx.screen.is_animation_playing):
            raise RuntimeError('请保持物体模式并暂停播放')
        if self.rig.animation_data.action!=(self.preview or self.orig):
            raise RuntimeError('活动动作已改变')
        if frame is not None and (self.scene.frame_current!=frame or self.scene.frame_subframe!=0.):
            raise RuntimeError('采样期间播放头被移走')
        if frame is None and fingerprint(self.orig,self.slot)!=self.hash:
            raise RuntimeError('原动作已被编辑，停止任务')

    def begin_scan(self):
        self.guard()
        self.streaming=False
        self.published=0
        self.measured=0
        self.update('采样动作副本' if self.step else '采样原动作',0,self.end+1)
        self.capture_active=True
        capture(bpy.context,self.work/str(self.step),self.end,rig=self.rig,guard=self.guard,
                progress=self.capture_progress,stream=self.begin_stream,
                program=self.program,baseline_cache=self.baseline_cache,
                camera=None if self.step else self.camera,on_finish=self.captured)

    def publish(self,i,finished=False):
        save(self.work/str(self.step)/'Ready.json',dict(ready=i,finished=finished))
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
        if self.preview is not None and bpy.context.scene==self.scene and bpy.data.filepath==self.project:
            if self.rig.animation_data.action==self.preview:
                bind(self.rig,self.orig,self.slot)
                if not (bpy.context.screen and bpy.context.screen.is_animation_playing):
                    self.scene.frame_set(self.frame[0],subframe=self.frame[1])

    def captured(self,meta):
        self.capture_active=False
        try:
            if meta['status']!='complete': raise RuntimeError(meta['error'])
            self.guard()
            if self.preview and fingerprint(self.preview,self.slot)!=self.candidate_hash:
                raise RuntimeError('采样时副本被编辑，已停止')
            self.restore()
            if self.streaming:
                self.publish(self.end+1,finished=True)
            else:
                self.spawn(False)
            bpy.app.timers.register(self.poll,first_interval=.3)
        except Exception:
            self.finish(traceback.format_exc())

    def begin_review(self):
        from .archive import archive_actions
        self.guard()
        self.info.update(best=self.best_index,selection='last_completed',preview=self.best.name if self.best else None,
                         fold_static=True,
                         preview_hash=fingerprint(self.best,self.slot) if self.best else None,
                         source_restored=self.rig.animation_data.action==self.orig,
                         wall_seconds=time.perf_counter()-self.started)
        self.update('存档原动作和复核动作')
        self.info['fingers']=guard_fingers(self.rig,self.orig,self.best,self.slot)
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
        if bpy.data.filepath!=self.project or bpy.context.scene!=self.scene:
            raise RuntimeError('工程已切换')
        if bpy.context.mode!='OBJECT' or (bpy.context.screen and bpy.context.screen.is_animation_playing):
            raise RuntimeError('回放输出期间请勿播放或编辑')

    def review_done(self,error):
        self.player=None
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
        # files created by this session, and only after a successful export.
        if self.retain_samples or not (self.output/'Report.json').is_file(): return
        root=self.work.resolve()
        if root.parent!=Path(tempfile.gettempdir()).resolve() or not root.name.startswith('Collision_'):
            return
        for step in range(self.step+1):
            sub=root/str(step)
            if sub.resolve()!=sub: continue
            for name in ('Faces.npy','Positions.npy','Pose.npz','Weights.npz','Surface.npz',
                         'Pairs.json','Patches.json','Requested.json','Keys.json','Regressions.json','Edits.npz',
                         'Overlay.npz','Protected.json','Prefix.npz','Ready.json','Guidance.npz',
                         'Deferred.json'):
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
        try:
            if self.cancel: raise RuntimeError('任务已取消')
            code=self.process.poll()
            if code is None:
                info=load(self.work/'Worker.json',optional=True)
                if info and info['step']==self.step and (not self.reporting or info['phase']!='本轮完成'):
                    self.update(info['phase'],info['done'],info['total'])
                return .35
            self.process=None
            if code: raise RuntimeError('后台处理失败，请查看 '+str(self.work/'Worker.log'))
            if self.reporting:
                self.finish()
                return None
            stats=load(self.work/str(self.step)/'Metrics.json')
            if self.preview:
                if stats['step']!=self.step or stats['samples']!=self.end+1:
                    raise RuntimeError('本轮全段复查未完成')
                if fingerprint(self.preview,self.slot)!=self.candidate_hash:
                    raise RuntimeError('复查时副本被编辑，已停止')
                self.drop(self.best)
                self.best,self.best_index=self.preview,self.step
                self.preview=None
            self.guard()
            if not stats['next']:
                if self.best is not None:
                    self.best.name='CollisionGesture' if self.info['adaptive_flex'] else 'CollisionRepair'
                    self.best.use_fake_user=True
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
            guard_fingers(self.rig,self.orig,self.preview,self.slot)
            save(sub/'Keys.json',changes)
            self.candidate_hash=fingerprint(self.preview,self.slot)
            bind(self.rig,self.preview,self.slot)
            self.scene.frame_set(0)
            self.begin_scan()
            return None
        except Exception:
            self.finish(traceback.format_exc())
            return None

    def show_result(self):
        """Switch only after publishing and only if the user still has our source."""
        if self.best is None:
            return
        self.guard()
        if fingerprint(self.best,self.slot)!=self.info['preview_hash']:
            raise RuntimeError('修复版已被编辑，请手动切换动作')
        if not self.orig.library:
            self.orig.use_fake_user=True
        try:
            bind(self.rig,self.best,self.slot)
            self.scene.frame_set(self.frame[0],subframe=self.frame[1])
        except Exception:
            bind(self.rig,self.orig,self.slot)
            self.scene.frame_set(self.frame[0],subframe=self.frame[1])
            raise

    def finish(self,error=''):
        global current,last
        try:
            if self.process and self.process.poll() is None:
                self.process.terminate()
            self.restore()
            if self.preview and (not self.candidate_hash or fingerprint(self.preview,self.slot)==self.candidate_hash):
                self.drop(self.preview)
            if self.best is not None:
                self.best.use_fake_user=True
            notice=''
            if not error and not self.cancel and self.best is not None:
                try:
                    self.show_result()
                except Exception as exc:
                    notice=str(exc)
            self.update('已取消' if self.cancel else ('中止' if error else '完成'))
            self.state.update(error=error,notice=notice,original=self.orig.name,
                              rig=self.rig.name,project=self.project,slot=self.slot,
                              scan_only=not self.info['iterations'],
                              showing_preview=self.best is not None and self.rig.animation_data.action==self.best,
                              preview=self.best.name if self.best else None,
                              source_restored=self.rig.animation_data.action==self.orig,
                              unchanged=fingerprint(self.orig,self.slot)==self.hash)
            if not error:
                self.state['summary']=load(self.work/str(self.best_index)/'Metrics.json')
                self.state['before']=load(self.work/'0'/'Metrics.json')
                self.release_samples()
            save(self.work/'Status.json',self.state)
            if error: print('[N-MMDAutoAntiClipping]',error)
        finally:
            current=None
            last=self.state.copy()
            _refresh()
