"""Non-blocking operators for the Character sidebar."""
from datetime import datetime
from pathlib import Path
import bpy

from . import ADDON_ID, repair
from .action_edit import bind
from .mmd_surface import CN, find_rig, rig_choices
from .bridge import load, executable, PROGRAM_NAME


class NAAC_Preferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID
    solver_path: bpy.props.StringProperty(
        name="求解器", subtype="FILE_PATH",
        description="选择 NAAC-Solver 或兼容的命令行程序")

    def draw(self, context):
        self.layout.prop(self, "solver_path")


class NAAC_Settings(bpy.types.PropertyGroup):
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
            return '从 F0 检查到场景末帧并生成报告，不创建修复版'
        return '逐轮复查全段，显示最后一轮，保留原动作'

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
                         camera=context.scene.live_nyirusu_naac_camera,
                         fidelity=opts.fidelity,visual=opts.visual)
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
        if not status or repair.current or context.mode!='OBJECT' or context.screen.is_animation_playing:
            self.report({'ERROR'},'请先停播并完成当前任务')
            return {'CANCELLED'}
        try:
            info=load(Path(status['output'])/'Action.json')
            rig=context.scene.objects.get(info['rig'])
            if (bpy.data.filepath!=info['project'] or not rig or find_rig(context)!=rig or not rig.animation_data or
                    not rig.animation_data.action or rig.animation_data.action.name not in
                    {status.get('original'),status.get('preview')}):
                raise ValueError('场景或活动动作已变化，请在动作编辑器选择动作')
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
            if repair.current or context.mode!='OBJECT' or context.screen.is_animation_playing:
                raise ValueError('请先暂停播放并结束当前任务')
            copy=recover(context,self.filepath)
            self.report({'INFO'},'请在动作编辑器选择 '+copy.name)
        except Exception as err:
            self.report({'ERROR'},str(err))
            return {'CANCELLED'}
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
            repair.export_sample(context, folder)
        except Exception as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


CLASSES=(NAAC_Preferences,NAAC_Settings,LIVE_NYIRUSU_NAAC_OT_repair,LIVE_NYIRUSU_NAAC_OT_stop,LIVE_NYIRUSU_NAAC_OT_show_motion,LIVE_NYIRUSU_NAAC_OT_recover,
         LIVE_NYIRUSU_NAAC_OT_export_sample)


def _line(layout, title, value, icon='NONE'):
    row=layout.row(align=True)
    row.label(text=title,icon=icon)
    right=row.row(align=True)
    right.alignment='RIGHT'
    right.label(text=str(value),translate=False)


def _section(layout,name,title):
    header,body=layout.panel('live_nyirusu_naac_'+name,default_closed=True)
    header.label(text=title)
    return body


def _progress(layout,job):
    state=job.state
    if getattr(job, "exporting", False):
        layout.progress(factor=state["done"] / state["total"], type="BAR", text="导出采样")
        layout.operator("live_nyirusu_naac.cancel", text="停止并恢复", icon="CANCEL")
        return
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
    seconds=int(state['seconds'])
    _line(layout,title,f'{seconds//60:02d}:{seconds%60:02d}','TIME')
    box=layout.box()
    def bar(name,done,total):
        if not total:
            box.label(text=name)
            return
        fraction=min(1.,max(0.,done/total))
        box.progress(factor=fraction,type='BAR',text=f'{name}  {fraction:.0%}')
    if phase=='采样与复查':
        bar('采样',state['done'],state['total'])
        bar('复查',job.measured,state['total'])
    else:
        bar(labels.get(phase,phase),state['done'],state['total'])
    row=layout.row()
    row.scale_y=1.25
    row.enabled=not job.cancel
    row.operator('live_nyirusu_naac.cancel',text='正在停止' if job.cancel else '停止并恢复',icon='CANCEL')


def _result(layout,context,rig,state,ready):
    if not state or state.get('project',bpy.data.filepath)!=bpy.data.filepath:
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
        for line in textwrap.wrap(message,width=max(11,context.region.width//15),max_lines=3,placeholder='…'):
            box.label(text=line,translate=False)
        box.operator('wm.path_open',text='打开日志',icon='FILE_FOLDER').filepath=state['work']
        return
    if state.get("exported"):
        box.operator("wm.path_open",text="打开采样目录",icon="FILE_FOLDER").filepath=state["output"]
        return
    selected=state.get('preview')
    title='检测结果' if state.get('scan_only') else ('已采用第 %d 轮'%state['best'] if selected else '保留原动作')
    seconds=round(state['seconds'])
    duration=f'{seconds//60} 分 {seconds%60:02d} 秒' if seconds>=60 else f'{seconds} 秒'
    _line(box,title,duration,'CHECKMARK')
    if selected:
        action=rig.animation_data.action if rig and rig.animation_data else None
        active=action.name if action else ''
        row=box.row(align=True)
        row.enabled=ready and active in {state['original'],selected}
        for name,text,preview in ((state['original'],'原动作',False),(selected,'修复版',True)):
            cell=row.row(align=True)
            cell.enabled=name in bpy.data.actions and name!=active
            cell.operator('live_nyirusu_naac.show_motion',text=text,depress=name==active).preview=preview
        if state.get('notice'):
            box.label(text='未自动切换动作',icon='INFO')
    brief=state.get('summary')
    if brief:
        before=state.get('before',{})
        for key,name in [('cross','相交'),('alerts','危险近距')]:
            field=key if key in brief else 'danger'
            orig=before.get(field,{}).get('frames')
            new=brief[field]['frames']
            value=f'{orig:,} → {new:,} 帧' if selected and orig is not None else f'{new:,} 帧'
            _line(box,name,value)
        folded=brief.get('static_near',{}).get('pairs',0)
        if folded:
            _line(box,'重复近距已折叠',f'{folded:,} 组')
    row=box.row(align=True)
    row.scale_y=1.15
    report=state.get('report_file') or Path(state['output'])/'Review.html'
    row.operator('wm.path_open',text='打开报告',icon='FILE_TEXT').filepath=str(report)
    row.operator('wm.path_open',text='',icon='FILE_FOLDER').filepath=state['output']


def _single(layout,info):
    box=layout.box()
    _line(box,f"F{info['frame']}  单帧检查",f"{info['elapsed']:.2f} 秒")
    _line(box,'相交',f"{info['crossings']:,} 对")
    folded=info.get('folded',0)
    _line(box,'危险近距',f"{info['near_pairs']-folded} 组")
    if info['frame'] and info.get('baseline_hits'):
        box.label(text=f"F0 相交 {info['baseline_hits']} 对",icon='ERROR')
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
            if r.get('static_near') or (not r['crossings'] and r['distance']>=2):
                continue
            value=f"{r['crossings']:,} 对" if r['crossings'] else f"{r['distance']:.3f} mm"
            _line(details,r['name'].replace(' / ','与'),value)
    if folded:
        static=_section(layout,'StaticNear',f'重复近距  {folded} 组')
        if static is not None:
            for r in info['rows']:
                if r.get('static_near'):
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
    _line(top,'范围',f'F0 – F{scene.frame_end}','PREVIEW_RANGE')
    layout.separator(factor=.5)
    config=layout.column(align=True)
    config.use_property_split=True
    config.prop(opts,'iterations')
    config.prop(scene,'live_nyirusu_naac_camera',text='参考相机')
    if not scene.live_nyirusu_naac_camera and opts.visual:
        row=config.row()
        row.alignment='RIGHT'
        row.label(text='正面视图',icon='ORIENTATION_VIEW')
    try:
        executable()
        configured = True
    except ValueError as exc:
        missing = str(exc)
        configured = False
    reason=''
    if not configured:
        addon = context.preferences.addons.get(ADDON_ID)
        if addon:
            layout.prop(addon.preferences, "solver_path", text="求解器")
        reason=missing if "权限" in missing else f"请选择 {PROGRAM_NAME}"
    elif not ready:
        reason='请切到物体模式' if context.mode!='OBJECT' else '请暂停播放'
    elif not rig:
        reason='请选择角色骨架' if choices else '未找到角色骨架'
    elif not action:
        reason='请先绑定动作'
    elif scene.frame_end<max(1,opts.motion_start):
        reason='统计起帧超出范围'
    elif not opts.directory or (opts.directory.startswith('//') and not bpy.data.filepath):
        reason='请设置报告目录'
    if reason:
        layout.label(text=reason,icon='INFO')
    buttons=layout.column(align=True)
    buttons.enabled=not reason
    primary=buttons.row(align=True)
    primary.scale_y=1.45
    primary.operator('live_nyirusu_naac.repair',icon='PLAY').scan_only=False
    buttons.operator('live_nyirusu_naac.repair',text='仅检测',icon='VIEWZOOM').scan_only=True
    _result(layout,context,rig,repair.last,ready)
    advanced=_section(layout,'Options','高级设置')
    if advanced is not None:
        col=advanced.column(align=True)
        col.use_property_split=True
        col.prop(opts,'fidelity',slider=True)
        col.prop(opts,'visual',slider=True)
        col.prop(opts,'motion_start')
        advanced.label(text='报告目录')
        advanced.prop(opts,'directory',text='')
    tools=_section(layout,'Tools','工具')
    if tools is not None:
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
        if scan and rig and scan['rig']==rig.name:
            _single(tools,scan)
