"""Non-blocking operators for the Character sidebar."""
from datetime import datetime
from pathlib import Path
import bpy

from . import repair
from .action_edit import bind
from .worker import load


class CC_Settings(bpy.types.PropertyGroup):
    iterations: bpy.props.IntProperty(name='迭代上限',min=0,max=10,default=3,
        description='0 仅检测。每轮均重新求值并复查全身全部整数帧')
    motion_start: bpy.props.IntProperty(name='正式动作起帧',min=0,default=1,
        description='仅用于分段统计。始终复查从 F0 到场景结束帧的动作')
    fidelity: bpy.props.FloatProperty(name='累计偏离惩罚',min=0.,max=1.,default=.35,precision=2,
        description='每轮用同一份原动作衡量累计骨骼偏转与三维位移。0 仅约束本轮增量')
    visual: bpy.props.FloatProperty(name='投影保真',min=0.,max=3.,default=1.,precision=2,
        description='尽量保留原动作在镜头中的关节与双手相对位置。0 关闭投影引导，始终检查全身')
    directory: bpy.props.StringProperty(name='报告目录',subtype='DIR_PATH',default='//CharacterCollision',
        description='为每次报告建立单独目录。大文件写入临时目录')


class CC_OT_repair(bpy.types.Operator):
    bl_idname='character_collision.repair'
    bl_label='全段检测与修复'
    bl_description='先查 F0，再迭代生成动作副本。自动复查全段，完成时恢复原动作'

    def execute(self,context):
        opts=context.window_manager.character_collision
        path=opts.directory
        if not path or (path.startswith('//') and not bpy.data.filepath):
            self.report({'ERROR'},'请指定绝对报告目录，或先保存当前工程')
            return {'CANCELLED'}
        output=Path(bpy.path.abspath(path))/datetime.now().strftime('Run_%Y%m%d_%H%M%S_%f')
        try:
            repair.start(context,output,iterations=opts.iterations,motion_start=opts.motion_start,
                         camera=context.scene.character_collision_camera,
                         fidelity=opts.fidelity,visual=opts.visual)
        except Exception as err:
            self.report({'ERROR'},str(err))
            return {'CANCELLED'}
        return {'FINISHED'}


class CC_OT_stop(bpy.types.Operator):
    bl_idname='character_collision.cancel'
    bl_label='停止并恢复原动作'
    bl_description='停止后台计算，恢复原动作及播放头'
    def execute(self,context):
        if repair.current: repair.current.cancel=True
        return {'FINISHED'}


class CC_OT_show_motion(bpy.types.Operator):
    bl_idname='character_collision.show_motion'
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
            if (bpy.data.filepath!=info['project'] or not rig or not rig.animation_data or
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


class CC_OT_recover(bpy.types.Operator):
    bl_idname='character_collision.recover'
    bl_label='从报告重建副本'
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


CLASSES=(CC_Settings,CC_OT_repair,CC_OT_stop,CC_OT_show_motion,CC_OT_recover)


def draw(layout,context):
    opts=context.window_manager.character_collision
    box=layout.box()
    box.label(text='动作复查     F0 – '+str(context.scene.frame_end))
    job=repair.current
    if job:
        st=job.state
        solving=st['phase']=='联合求解骨骼'
        stage=job.step+int(solving)
        box.label(text=(f"第 {stage} / {job.info['iterations']} 轮" if stage else '原动作')+'　'+st['phase'])
        if st['total']:
            frac=st['done']/st['total']
            prefix='采样 ' if st['phase']=='采样与复查' else ('求解 ' if solving else '')
            box.progress(factor=frac,type='BAR',text=f"{prefix}{st['done']} / {st['total']}　{frac:.0%}")
            if st['phase']=='采样与复查':
                box.progress(factor=job.measured/st['total'],type='BAR',
                             text=f"复查 {job.measured} / {st['total']}　{job.measured/st['total']:.0%}")
        box.label(text='请暂停编辑和播放，等待复查结束')
        box.operator('character_collision.cancel',icon='CANCEL')
        return
    box.prop(opts,'iterations')
    box.prop(opts,'motion_start')
    if opts.iterations:
        box.prop(context.scene,'character_collision_camera',text='主采样摄像机')
        if not context.scene.character_collision_camera and opts.visual:
            box.label(text='未绑定时使用 F0 正面正交视图',icon='CAMERA_DATA')
        row=box.row(align=True)
        row.prop(opts,'fidelity',text='累计惩罚')
        row.prop(opts,'visual')
    box.prop(opts,'directory',text='')
    box.operator('character_collision.repair',text='修复动作副本' if opts.iterations else '只扫描全段',
                 icon='ACTION')
    box.operator('character_collision.recover',icon='FILE_FOLDER')
    box.label(text='自动存档动作 · HTML 左右对比')
    box.label(text='穿模 · 危险 < 2 mm · 观察 2–5 mm')
    st=repair.last
    if not st: return
    panel=layout.box()
    panel.label(text=f"{st['phase']}　{st['seconds']:.1f} s")
    if st.get('error'):
        panel.label(text=st['error'].strip().splitlines()[-1][:64],icon='ERROR')
        panel.operator('wm.path_open',text='任务日志').filepath=st['work']
    else:
        panel.label(text=f"保留第 {st['best']} 轮 · 已恢复原动作" if st.get('source_restored')
                    else '请检查当前活动动作')
        if st.get('summary'):
            brief=st['summary']
            panel.label(text=f"相交 {brief['cross']['frames']} 帧 · 近距 {brief['danger']['frames']} 帧")
            panel.label(text=f"图距 > 2 相交 {brief['far_cross']['frames']} 帧")
        panel.operator('wm.path_open',text='播放左右对比与报告',icon='PLAY').filepath=str(Path(st['output'])/'Review.html')
        panel.operator('wm.path_open',text='打开动作与报告目录',icon='FILE_FOLDER').filepath=st['output']
        if st.get('preview'):
            row=panel.row(align=True)
            row.operator('character_collision.show_motion',text='原动作').preview=False
            row.operator('character_collision.show_motion',text='修复副本').preview=True
