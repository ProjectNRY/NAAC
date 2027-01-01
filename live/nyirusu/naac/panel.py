"""Non-blocking operators for the Character sidebar."""
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import bpy

from . import ADDON_ID, repair, report_export, surface_panel
from .action_edit import bind, repair_range, load_repair
from .mmd_surface import CN, find_rig, rig_choices, mmd_ready
from .naac_frames import PROTECTED_MM
from .bridge import executable, python_path, PROGRAM_NAME, SolverUnavailable, VERSION


class NAAC_Preferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID
    solver_path: bpy.props.StringProperty(
        name="求解器", subtype="FILE_PATH",
        description="选择 NAAC-Solver 包中的 NAACSolver.py，留空时自动查找")

    def draw(self, context):
        # The legacy installer can refresh bl_info without replacing the
        # running panel. Use the same metadata cache as Blender's add-on list.
        import addon_utils
        installed = next((".".join(map(str, mod.bl_info["version"]))
                          for mod in addon_utils.modules(refresh=False) if mod.__name__ == ADDON_ID), None)
        if installed and installed != VERSION:
            self.layout.label(text=f"当前运行 NAAC {VERSION}，请重启 Blender 加载 {installed}", icon='ERROR')
        self.layout.prop(self, "solver_path")


def _default_range(self, context):
    if self.range_mode == 'CUSTOM' and not self.is_property_set('repair_end'):
        self.repair_end = context.scene.frame_end


def _range_args(opts):
    if opts.range_mode == 'CUSTOM':
        return dict(repair_start=opts.repair_start, repair_end=opts.repair_end)
    return {}


def _span(first, last):
    return f'F{first}' if first == last else f'F{first} – F{last}'


def _source_changed(self, context):
    if not self.source_vmd.strip():
        self.source_pmx = ''


class NAAC_Settings(bpy.types.PropertyGroup):
    surface_region: bpy.props.EnumProperty(name='部位', items=surface_panel.REGIONS)
    surface_overview: bpy.props.BoolProperty(name='全部部位覆盖', default=False)
    surface_all_slots: bpy.props.BoolProperty(name='显示全部候选槽', default=False)
    range_mode: bpy.props.EnumProperty(name='修正范围', default='FULL', update=_default_range,
        items=[('FULL', '完整动作', '从 F1 修正至场景结束帧，保留 F0 参考姿态'),
               ('CUSTOM', '自定义区间', '仅修正指定的整数帧，始终复查整段动作')])
    repair_start: bpy.props.IntProperty(name='起始帧', default=1, soft_min=1,
        description='包含此帧，F0 为参考姿态')
    repair_end: bpy.props.IntProperty(name='结束帧', default=1, soft_min=1,
        description='包含此帧。与起始帧相同时只修正一帧')
    source_vmd: bpy.props.StringProperty(name='原始 VMD', subtype='FILE_PATH', update=_source_changed,
        description='可选。用于判断原动作中身体各部位的相对位置。留空时使用当前 Blender 原动作')
    source_pmx: bpy.props.StringProperty(name='原始 PMX', subtype='FILE_PATH',
        description='可选。选择制作这份 VMD 时所用的模型，预热时优先采用它的骨架')
    source_profile: bpy.props.EnumProperty(name='原动作适配体型', default='AUTO',
        description='选择原动作适配的人物比例，预热完成后各轮共用同一份位置参考',
        items=[('AUTO', '自动', '综合八套参考骨架，方向判断不一致时降低引导强度'),
               ('Kid', '小孩 · Kid', '小孩体型'), ('Girl', '女孩 · Girl', '女孩体型'),
               ('Maid', '少女 · Maid', '少女体型'), ('Miss', '小姐 · Miss', '小姐体型'),
               ('Lady', '女士 · Lady', '女士体型'), ('Boy', '男孩 · Boy', '男孩体型'),
               ('Lad', '小伙 · Lad', '小伙体型'), ('Male', '男子 · Male', '男子体型')])
    auto_apply: bpy.props.BoolProperty(name='自动应用修复后的动作',default=True,
        description='成功后备份原动作并切换到修复版。关闭时可稍后手动应用')
    disable_rigid_body: bpy.props.BoolProperty(name='解算时禁用刚体世界',default=True,
        description='在采样副本中暂停刚体模拟，避免缓存干扰。依赖刚体驱动身体时可关闭')
    mute_other_meshes: bpy.props.BoolProperty(name='解算时静音其它网格',default=True,
        description='仅显示当前角色的主体网格，跳过无关网格动画，保留人体形变和相机依赖')
    sample_wait_ms: bpy.props.IntProperty(name='采样批次间等待（毫秒）',min=0,max=200,default=0,
        description='默认每批让出界面后立即继续。需要更长的操作间隔时可增加等待时间')
    report_renderer: bpy.props.EnumProperty(name='报告回放',default='NATIVE',
        description='逐帧生成完整回放及对比视频，使用同一套采样网格与构图',
        items=[('NATIVE','后台并行','在后台用采样网格绘制，无需 Blender 视口'),
               ('WORKBENCH','Blender Workbench','使用 Blender 的工作室光照，在复杂场景中可能较慢')])
    iterations: bpy.props.IntProperty(name='迭代轮次',min=1,max=10,default=3,
        description='采用最后完成复查的一轮，可提前结束')
    motion_start: bpy.props.IntProperty(name='统计起帧',min=0,default=1,
        description='仅用于分段统计。始终复查从 F0 到场景结束帧的动作')
    fidelity: bpy.props.FloatProperty(name='偏离约束',min=0.,max=1.,default=.35,precision=2,
        description='每轮用同一份原动作衡量累计骨骼偏转与三维位移。0 仅约束本轮增量')
    visual: bpy.props.FloatProperty(name='投影权重',min=0.,max=3.,default=1.,precision=2,
        description='尽量保留原动作在镜头中的关节与双手相对位置。0 关闭投影引导，始终检查全身')
    directory: bpy.props.StringProperty(name='报告目录',subtype='DIR_PATH',default='//NAAC',
        description='为每次报告建立单独目录。大文件写入临时目录')


class LIVE_NYIRUSU_NAAC_OT_repair(bpy.types.Operator):
    bl_idname='live_nyirusu_naac.repair'
    bl_label='检测并修复'
    scan_only: bpy.props.BoolProperty(default=False,options={'HIDDEN','SKIP_SAVE'})

    @classmethod
    def description(cls,context,properties):
        if properties.scan_only:
            return '检查全段并生成报告。F0 初始相交仅记录位置，不中止检测'
        return '保留原动作并逐轮复查。F0 初始相交不参与修正，可在报告的网格警告中定位'

    def execute(self,context):
        opts=context.window_manager.live_nyirusu_naac
        path=opts.directory
        if not path or (path.startswith('//') and not bpy.data.filepath):
            self.report({'ERROR'},'请指定绝对报告目录，或先保存当前工程')
            return {'CANCELLED'}
        output=Path(bpy.path.abspath(path))/datetime.now().strftime('Run_%Y%m%d_%H%M%S_%f')
        try:
            repair.start(context,output,iterations=0 if self.scan_only else opts.iterations,
                         motion_start=opts.motion_start,
                         source_vmd=opts.source_vmd,source_pmx=opts.source_pmx,
                         source_profile=opts.source_profile,
                         camera=context.scene.live_nyirusu_naac_camera,
                         fidelity=opts.fidelity,visual=opts.visual,auto_apply=opts.auto_apply,
                         report_renderer=opts.report_renderer,
                         disable_rigid_body=opts.disable_rigid_body,mute_other_meshes=opts.mute_other_meshes,
                         sample_wait_ms=opts.sample_wait_ms, **_range_args(opts))
        except SolverUnavailable as exc:
            self.report({'INFO'},str(exc))
            return {'CANCELLED'}
        except Exception as err:
            self.report({'ERROR'},str(err))
            return {'CANCELLED'}
        return {'FINISHED'}


class LIVE_NYIRUSU_NAAC_OT_stop(bpy.types.Operator):
    bl_idname='live_nyirusu_naac.cancel'
    bl_label='停止并恢复'
    bl_description='停止后台计算，恢复原动作及播放头'
    def execute(self,context):
        if repair.current: repair.current.cancel=True
        return {'FINISHED'}


class LIVE_NYIRUSU_NAAC_OT_show_motion(bpy.types.Operator):
    bl_idname='live_nyirusu_naac.show_motion'
    bl_label='查看动作'
    bl_description='切换同一骨架上的原动作与复核副本，保留两个动作数据块'
    preview: bpy.props.BoolProperty(default=True)
    def execute(self,context):
        status=repair.last
        if not status or repair.current or context.mode!='OBJECT' or (context.screen and context.screen.is_animation_playing):
            self.report({'ERROR'},'请先停播并完成当前任务')
            return {'CANCELLED'}
        try:
            info=load_repair(status['output'])
            rig=context.scene.objects.get(info['rig'])
            if (bpy.data.filepath!=info['project'] or not rig or find_rig(context)!=rig or not rig.animation_data or
                    not rig.animation_data.action or rig.animation_data.action.name not in
                    {status.get('original'),status.get('preview')}):
                raise ValueError('场景或活动动作已变化，请在动作编辑器选择动作')
            if status.get('stored_only'):
                if self.preview:
                    repair.apply_stored(context,rig,status)
                return {'FINISHED'}
            action=bpy.data.actions[status['preview'] if self.preview else status['original']]
            old=rig.animation_data.action
            if old.users==1 and not old.library:
                old.use_fake_user=True
            bind(rig,action,info['slot'])
            context.scene.frame_set(context.scene.frame_current,subframe=context.scene.frame_subframe)
        except Exception as err:
            self.report({'ERROR'},str(err))
            return {'CANCELLED'}
        return {'FINISHED'}


class LIVE_NYIRUSU_NAAC_OT_recover(bpy.types.Operator):
    bl_idname='live_nyirusu_naac.recover'
    bl_label='从报告重建'
    bl_description='从已复核的 Repair.npz 重新生成动作副本，原动作须与采样时一致'
    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default='*.npz',options={'HIDDEN'})

    def invoke(self,context,event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self,context):
        from .action_edit import recover
        try:
            if repair.current or context.mode!='OBJECT' or (context.screen and context.screen.is_animation_playing):
                raise ValueError('请先暂停播放并结束当前任务')
            copy=recover(context,self.filepath)
            self.report({'INFO'},'请在动作编辑器选择 '+copy.name)
        except Exception as err:
            self.report({'ERROR'},str(err))
            return {'CANCELLED'}
        return {'FINISHED'}


class LIVE_NYIRUSU_NAAC_OT_export_report(bpy.types.Operator):
    bl_idname = 'live_nyirusu_naac.export_report'
    bl_label = '导出最后一次报告'
    bl_description = '将当前工程最近完成的报告、图片、视频和动作存档打包为 ZIP，并打开所在文件夹'
    _process = None

    @classmethod
    def poll(cls, context):
        return not repair.current and (cls._process is None or cls._process.poll() is not None)

    def execute(self, context):
        directory = context.window_manager.live_nyirusu_naac.directory
        root = None
        try:
            if directory and (bpy.data.filepath or not directory.startswith('//')):
                root = Path(bpy.path.abspath(directory)).resolve()
            folder = report_export.latest_report(repair.last, bpy.data.filepath, root)
            self._target = report_export.archive_path(folder)
            # Large reports contain thousands of frames. Keep compression off the UI thread.
            self._job = subprocess.Popen(
                [str(python_path()), '-I', '-B', '-X', 'utf8', report_export.__file__,
                 str(folder), str(self._target)], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        type(self)._process = self._job
        self._timer = context.window_manager.event_timer_add(0.25, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type != 'TIMER' or self._job.poll() is None:
            return {'PASS_THROUGH'}
        context.window_manager.event_timer_remove(self._timer)
        if type(self)._process is self._job:
            type(self)._process = None
        _, error = self._job.communicate()
        if self._job.returncode or not self._target.is_file():
            message = error.decode('utf8', errors='replace').strip() or '未生成 ZIP 文件'
            self.report({'ERROR'}, '导出报告失败：' + message)
            return {'CANCELLED'}
        try:
            if sys.platform == 'win32':
                subprocess.Popen(['explorer.exe', '/select,', str(self._target)])
            else:
                bpy.ops.wm.path_open(filepath=str(self._target.parent))
        except (OSError, RuntimeError):
            self.report({'WARNING'}, f'报告已导出，无法打开文件夹：{self._target}')
            return {'FINISHED'}
        self.report({'INFO'}, f'已导出 {self._target.name}')
        return {'FINISHED'}


class LIVE_NYIRUSU_NAAC_OT_export_sample(bpy.types.Operator):
    bl_idname = "live_nyirusu_naac.export_sample"
    bl_label = "导出采样"
    bl_description = "仅导出动作网格和骨架数据，供独立求解器读取"

    def execute(self, context):
        opts = context.window_manager.live_nyirusu_naac
        if not opts.directory or (opts.directory.startswith("//") and not bpy.data.filepath):
            self.report({"ERROR"}, "请先保存工程或指定绝对报告目录")
            return {"CANCELLED"}
        folder = Path(bpy.path.abspath(opts.directory)) / datetime.now().strftime("Capture_%Y%m%d_%H%M%S_%f")
        try:
            repair.export_sample(context, folder, sample_wait_ms=opts.sample_wait_ms,
                                 disable_rigid_body=opts.disable_rigid_body, mute_other_meshes=opts.mute_other_meshes)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


CLASSES=(NAAC_Preferences, NAAC_Settings, surface_panel.NAAC_SurfaceBinding,
         surface_panel.LIVE_NYIRUSU_NAAC_OT_export_surface,
         surface_panel.LIVE_NYIRUSU_NAAC_OT_binding, surface_panel.LIVE_NYIRUSU_NAAC_OT_check_body,
         LIVE_NYIRUSU_NAAC_OT_repair,LIVE_NYIRUSU_NAAC_OT_stop,LIVE_NYIRUSU_NAAC_OT_show_motion,LIVE_NYIRUSU_NAAC_OT_recover,
         LIVE_NYIRUSU_NAAC_OT_export_sample, LIVE_NYIRUSU_NAAC_OT_export_report)


def _line(layout, title, value, icon='NONE'):
    row=layout.row(align=True)
    row.label(text=title,icon=icon)
    right=row.row(align=True)
    right.alignment='RIGHT'
    right.label(text=str(value),translate=False)


def _section(layout,name,title,*,closed=True):
    header,body=layout.panel('live_nyirusu_naac_'+name,default_closed=closed)
    header.label(text=title)
    return body


def _progress(layout,job):
    state=job.state
    if getattr(job, 'inspecting', False):
        _line(layout,'骨架',job.rig.name,'ARMATURE_DATA')
        fraction=state['done']/state['total']
        layout.progress(factor=fraction,type='BAR',text=f"{state['phase']}  {fraction:.0%}")
        layout.operator('live_nyirusu_naac.cancel',text='停止并恢复',icon='CANCEL')
        return
    if getattr(job, "exporting", False):
        _line(layout,'骨架',job.rig.name,'ARMATURE_DATA')
        action=job.rig.animation_data.action if job.rig.animation_data else None
        _line(layout,'动作',action.name if action else '未绑定','ACTION')
        _line(layout,'导出范围',_span(0,job.end),'PREVIEW_RANGE')
        fraction=state['done']/state['total']
        layout.progress(factor=fraction,type='BAR',text=f"{state['phase']}  {fraction:.0%}")
        layout.operator("live_nyirusu_naac.cancel", text="停止并恢复", icon="CANCEL")
        return
    _line(layout,'骨架',job.info['rig'],'ARMATURE_DATA')
    _line(layout,'动作',job.info['action'],'ACTION')
    _line(layout,'修正范围' if job.info['iterations'] else '检测选区',
          _span(job.info['repair_start'],job.info['repair_end']),'PREVIEW_RANGE')
    phase=state['phase']
    solving=phase=='联合求解骨骼'
    step=job.step+int(solving)
    labels={'采样原动作':'采样','采样动作副本':'采样','联合求解骨骼':'求解',
            '全身复查':'复查','调整关键帧':'写入关键帧','准备采样':'检查 F0',
            '启动全身复查':'准备复查','整理复核报告':'生成报告',
            '存档原动作和复核动作':'存档动作','制作左右回放':'生成回放'}
    publishing=bool(getattr(job,'reporting',False) or getattr(job,'player',None)
                    or phase=='存档原动作和复核动作')
    title='输出' if publishing else ('原动作' if not step else f'第 {step} 轮，共 {job.info["iterations"]} 轮')
    if job.preparing is not None:
        title='准备采样' if not step else f'准备第 {step} 轮复查'
    seconds=int(state['seconds'])
    _line(layout,title,f'{seconds//60:02d}:{seconds%60:02d}','TIME')
    box=layout.box()
    def bar(name,done,total):
        if not total:
            box.label(text=name)
            return
        fraction=min(1.,max(0.,done/total))
        box.progress(factor=fraction,type='BAR',text=f'{name}  {fraction:.0%}')
    if job.preparing is not None:
        bar('准备进度',state['done'],state['total'])
        box.label(text=phase,icon='TIME')
    elif phase=='采样与复查':
        bar('采样',state['done'],state['total'])
        if job.review_setup:
            prep=job.review_setup
            bar(prep['phase'],prep['done'],prep['total'])
        else:
            bar('复查',job.measured,state['total'])
    else:
        bar(labels.get(phase,phase),state['done'],state['total'])
    rate=state.get('frame_rate')
    if rate:
        text=f"{state['done']:,} / {state['total']:,} 帧"
        left=round((state['total']-state['done'])/rate)
        if left>0:
            text+=f" · 本阶段约余 {left//60}:{left%60:02d}"
        _line(box,text,f'{rate:.1f} 帧/秒')
    if phase.startswith('采样') and job.info.get('simulated_meshes'):
        box.label(text=f"保留 {job.info['simulated_meshes']} 个刚体网格参与模拟",icon='PHYSICS')
    row=layout.row()
    row.scale_y=1.25
    row.enabled=not job.cancel
    row.operator('live_nyirusu_naac.cancel',text='正在停止' if job.cancel else '停止并恢复',icon='CANCEL')


def _result(layout,context,rig,state,ready):
    if not state or state['project']!=bpy.data.filepath:
        return
    if state.get('rig') and (not rig or rig.name!=state['rig']):
        return
    box=layout.box()
    if state.get('phase')=='已取消':
        box.label(text='已停止' if not state.get('source_restored') else '已恢复原动作',icon='CANCEL')
        return
    if state.get('error'):
        box.label(text='任务中止',icon='ERROR')
        message=state['error'].strip().splitlines()[-1].split(': ',1)[-1]
        # Keep the short reason readable in a narrow sidebar.
        import textwrap
        for line in textwrap.wrap(message,width=max(11,context.region.width//15)):
            box.label(text=line,translate=False)
        if state.get('source_restored') and state.get('unchanged'):
            box.label(text='已恢复原动作，原曲线未改动',icon='CHECKMARK')
        box.operator('wm.path_open',text='打开日志',icon='FILE_FOLDER').filepath=state['work']
        return
    if state.get("exported"):
        box.operator("wm.path_open",text="打开采样目录",icon="FILE_FOLDER").filepath=state["output"]
        return
    selected=state.get('preview')
    title='检测结果' if state.get('scan_only') else ('已复查第 %d 轮'%state['best'] if selected else '保留原动作')
    seconds=round(state['seconds'])
    duration=f'{seconds//60} 分 {seconds%60:02d} 秒' if seconds>=60 else f'{seconds} 秒'
    _line(box,title,duration,'CHECKMARK')
    playback=state.get('playback')
    if playback:
        _line(box,playback['renderer']+'回放',f"{playback['seconds']:.1f} 秒",'RENDER_ANIMATION')
    if selected:
        action=rig.animation_data.action if rig and rig.animation_data else None
        active=action.name if action else ''
        row=box.row(align=True)
        row.enabled=ready and active in {state['original'],selected}
        for name,text,preview in ((state['original'],'原动作',False),(selected,'修复版',True)):
            cell=row.row(align=True)
            if preview and state.get('stored_only'):
                text='应用修复版'
            else:
                cell.enabled=name in bpy.data.actions and name!=active
            cell.operator('live_nyirusu_naac.show_motion',text=text,depress=name==active).preview=preview
        if state.get('notice'):
            box.label(text=state['notice'],icon='INFO')
    brief=state.get('summary')
    if brief:
        before=state['before']
        reference=before.get('warmup')
        if reference:
            _line(box,'原动作预热',reference['label'],'INFO')
            if reference.get('notes'):
                box.label(text='部分参考受限，详见报告运行记录',icon='INFO')
        if brief.get('protected_drift'):
            drift=brief['protected_drift']
            _line(box,'保护帧偏差 · 容差内',f"{drift['peak_mm']:.4g} mm",'INFO')
        if brief.get('baseline_crossings'):
            _line(box,'F0 初始相交 · 见报告定位',f"{brief['baseline_crossings']:,} 对",'INFO')
        if brief.get('self_warning_frames') or before.get('self_warning_frames'):
            frames=brief.get('self_warning_frames',0)
            value=f"{before.get('self_warning_frames',0):,} → {frames:,} 帧" if selected else f'{frames:,} 帧'
            _line(box,'新增自交或初始相交加重',value,'INFO')
        if state['range_mode']=='CUSTOM':
            _line(box,'本次选区',_span(state['repair_start'],state['repair_end']))
            outside=brief['outside']
            _line(box,'区间外相交',f"{outside['cross']['frames']:,} 帧")
            before,brief=before['selected'],brief['selected']
        for key,name in [('cross','相交'),('alerts','危险近距')]:
            orig=before[key]['frames']
            new=brief[key]['frames']
            value=f'{orig:,} → {new:,} 帧' if selected else f'{new:,} 帧'
            _line(box,name,value)
        folded=brief['static_near']['pairs']
        if folded:
            _line(box,'重复近距已折叠',f'{folded:,} 组')
    row=box.row(align=True)
    row.scale_y=1.15
    report=Path(state['output'])/'Review.html'
    row.operator('wm.path_open',text='打开报告',icon='FILE_TEXT').filepath=str(report)
    row.operator('wm.path_open',text='',icon='FILE_FOLDER').filepath=state['output']


def _single(layout,info):
    box=layout.box()
    _line(box,f"F{info['frame']}  单帧检查",f"{info['elapsed']:.2f} 秒")
    _line(box,'当前相交' if info['frame'] else 'F0 初始相交',f"{info['crossings']:,} 对")
    folded=info['folded']
    _line(box,'危险近距',f"{info['near_pairs']-folded} 组")
    if info.get('baseline_hits'):
        if info['frame']:
            _line(box,'已忽略的 F0 重复相交',f"{info.get('baseline_muted',0):,} 对",'INFO')
        else:
            box.label(text='初始相交仅记录，不阻止解算',icon='INFO')
    for warning in info.get('self_warnings',()):
        _line(box,warning['name'],f"新增 {warning['new']} 对 · 加重 {warning['worse']} 对",'INFO')
    if 'patches' in info:
        main = {}
        for patch in info["patches"]:
            pair = patch["a"], patch["b"]
            if patch["kind"] != "joint":
                main[pair] = max(main.get(pair, 0.), patch["area"])
        for pair, area in sorted(main.items(), key=lambda item: -item[1])[:3]:
            _line(box, "与".join(CN.get(k, k) for k in pair), f"{area*.01:.1f} cm²")
    details=_section(layout,'ContactDetails','单帧明细')
    if details is not None:
        _line(details,info['rig'],f"{info['faces']:,} 面")
        for r in info['rows']:
            if r['static_near'] or (not r['crossings'] and r['distance']>=2):
                continue
            value=f"{r['crossings']:,} 对" if r['crossings'] else f"{r['distance']:.3f} mm"
            _line(details,r['name'].replace(' / ','与'),value)
    if info.get('baseline_locations'):
        locations=_section(layout,'InitialCrossings',f"F0 相交位置  {info['baseline_hits']} 对")
        if locations is not None:
            locations.label(text='求值网格面编号从 0 开始，坐标单位为毫米')
            for row in info['baseline_locations']:
                location=locations.box()
                _line(location,row['name'],f"{row['length']:.3f} mm")
                for side in ('a','b'):
                    obj=row['object_'+side]
                    material=row['material_'+side]
                    face=row['polygon_'+side]
                    location.label(text=f"{obj} · {material}",translate=False)
                    location.label(text=f"面 {face} · 三角面 {row['triangle_'+side]}",translate=False)
                x,y,z=row['midpoint']
                location.label(text=f"X {x:.2f}   Y {y:.2f}   Z {z:.2f}",translate=False)
    if folded:
        static=_section(layout,'StaticNear',f'重复近距  {folded} 组')
        if static is not None:
            for r in info['rows']:
                if r['static_near']:
                    _line(static,r['name'].replace(' / ','与'),f"{r['distance']:.3f} mm")

def draw(layout,context,scan=None):
    layout.use_property_decorate=False
    if repair.current:
        _progress(layout,repair.current)
        return
    opts=context.window_manager.live_nyirusu_naac
    scene=context.scene
    choices=rig_choices(scene)
    try:
        rig=find_rig(context,choices)
    except ValueError:
        rig=None
    action=rig.animation_data.action if rig and rig.animation_data else None
    ready=context.mode=='OBJECT' and not (context.screen and context.screen.is_animation_playing)
    top=layout.column(align=True)
    if len(choices)>1:
        top.prop(scene,'live_nyirusu_naac_target',text='骨架',icon='ARMATURE_DATA')
    else:
        _line(top,'骨架',rig.name if rig else '未识别','ARMATURE_DATA')
    _line(top,'动作',action.name if action else '未绑定','ACTION')
    range_error=''
    try:
        args=_range_args(opts)
        first,last=repair_range(scene.frame_end,args.get('repair_start'),args.get('repair_end'))
        summary=_span(first,last)
    except ValueError as exc:
        range_error=str(exc)
        summary='范围无效'
    _line(top,'修正范围',summary,'PREVIEW_RANGE')
    layout.separator(factor=.5)
    try:
        executable()
        configured = True
    except SolverUnavailable:
        configured = False
    addon=context.preferences.addons.get(ADDON_ID)
    if not configured and addon:
        layout.prop(addon.preferences,'solver_path',text='求解器')
    reason=''
    if not mmd_ready():
        reason='请先启用 MMD Tools'
    elif range_error:
        reason=range_error
    elif not configured:
        reason=f'选择 {PROGRAM_NAME} 以启用精确检测与修复'
    elif not ready:
        reason='请切到物体模式' if context.mode!='OBJECT' else '请暂停播放'
    elif not rig:
        reason='请选择角色骨架' if choices else '请检查 MMD 骨架的日文原名'
    elif not action:
        reason='请先绑定动作'
    elif scene.frame_end<max(1,opts.motion_start):
        reason='统计起帧超出范围'
    elif not opts.directory or (opts.directory.startswith('//') and not bpy.data.filepath):
        reason='请设置报告目录'
    if reason:
        layout.label(text=reason,icon='ERROR' if range_error else 'INFO')
    task=_section(layout,'Task','任务配置',closed=False)
    if task is not None:
        config=task.column(align=True)
        config.use_property_split=True
        config.prop(opts,'range_mode')
        if opts.range_mode=='CUSTOM':
            config.prop(opts,'repair_start')
            config.prop(opts,'repair_end')
            config.label(text=f'全身复查 F0 – F{scene.frame_end}',icon='INFO')
        config.prop(opts,'iterations')
        config.prop(scene,'live_nyirusu_naac_camera',text='参考相机')
        if not scene.live_nyirusu_naac_camera and opts.visual:
            row=config.row()
            row.alignment='RIGHT'
            row.label(text='正面视图',icon='ORIENTATION_VIEW')
        toggles=task.column(align=True)
        toggles.prop(opts,'disable_rigid_body')
        toggles.prop(opts,'mute_other_meshes')
        toggles.prop(opts,'auto_apply')
        buttons=task.column(align=True)
        buttons.enabled=not reason
        primary=buttons.row(align=True)
        primary.scale_y=1.45
        primary.operator('live_nyirusu_naac.repair',icon='PLAY').scan_only=False
        buttons.operator('live_nyirusu_naac.repair',text='仅检测',icon='VIEWZOOM').scan_only=True
    source=_section(layout,'Warmup','原动作预热')
    if source is not None:
        col=source.column(align=True)
        col.use_property_split=True
        col.prop(opts,'source_vmd')
        has_vmd=bool(opts.source_vmd.strip())
        row=col.row()
        row.enabled=has_vmd
        row.prop(opts,'source_pmx')
        has_pmx=has_vmd and bool(opts.source_pmx.strip())
        row=col.row()
        row.enabled=not has_pmx
        row.prop(opts,'source_profile')
        if has_pmx:
            source.label(text='使用原始 PMX 骨架',icon='ARMATURE_DATA')
        elif not has_vmd:
            source.label(text='使用 Blender 原动作',icon='ACTION')
    surface_panel.draw(layout, context, rig, opts, ready)
    _result(layout,context,rig,repair.last,ready)
    advanced=_section(layout,'Options','高级设置')
    if advanced is not None:
        _line(advanced,'F0 与区间外求值容差',f'{PROTECTED_MM:g} mm','LOCKED')
        col=advanced.column(align=True)
        col.use_property_split=True
        col.prop(opts,'fidelity',slider=True)
        col.prop(opts,'visual',slider=True)
        col.prop(opts,'motion_start')
        col.prop(opts,'sample_wait_ms')
        col.prop(opts,'report_renderer')
        if configured and addon:
            advanced.prop(addon.preferences,'solver_path',text='求解器')
        advanced.label(text='报告目录')
        advanced.prop(opts,'directory',text='')
    tools=_section(layout,'Tools','工具')
    if tools is not None:
        row=tools.row()
        row.enabled=ready and bool(rig)
        row.operator('live_nyirusu_naac.check_body',icon='MESH_DATA')
        row=tools.row(align=True)
        row.enabled=ready and bool(rig) and configured
        row.operator('live_nyirusu_naac.scan_body',text='检查当前帧').current=True
        row.operator('live_nyirusu_naac.scan_body',text='检查 F0').current=False
        row=tools.row()
        row.enabled=ready and bool(action)
        row.operator('live_nyirusu_naac.recover',icon='RECOVER_LAST')
        row=tools.row()
        row.enabled=ready and bool(rig) and scene.frame_end>0
        row.operator('live_nyirusu_naac.export_sample',icon='EXPORT')
        exporting = LIVE_NYIRUSU_NAAC_OT_export_report._process
        tools.operator('live_nyirusu_naac.export_report', icon='PACKAGE',
                       text='正在导出报告…' if exporting and exporting.poll() is None else '导出最后一次报告')
        if scan and rig and scan['rig']==rig.name:
            _single(tools,scan)
