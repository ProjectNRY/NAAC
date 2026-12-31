"""Render one original or a pair of sampled meshes in one Workbench draw."""
from pathlib import Path
import time
import traceback
import numpy as np
import bpy
import gpu
from mathutils import Matrix
from .playback import MeshFrames,Projection,Writer
from .bridge import load,save


def _viewport():
    for window in bpy.context.window_manager.windows:
        if window.scene!=bpy.context.scene or window.view_layer!=bpy.context.view_layer:
            continue
        for area in window.screen.areas:
            if area.type!='VIEW_3D': continue
            sp=area.spaces.active
            if sp.local_view or sp.region_3d.use_clip_planes: continue
            region=next((r for r in area.regions if r.type=='WINDOW'),None)
            if region: return sp,region
    raise ValueError('需要一个未启用局部视图或裁剪区的 3D 视口')


class Workbench:
    """Temporary review meshes exist only during a synchronous drawing batch."""
    def __init__(self,folder,best,check,progress,done):
        self.started=time.perf_counter()
        self.root=Path(folder)
        self.data=[MeshFrames(self.root/str(k)) for k in ((0,best) if best else (0,))]
        self.cam=load(self.root/'View.json')
        # Older View.json files always reserve the width of two panels.
        self.cam['width']=self.cam['width']//self.cam.get('columns',2)*len(self.data)
        self.cam['columns']=len(self.data)
        self.proj=Projection(self.cam)
        self.w,self.h=self.proj.w,self.proj.h
        self.scene=bpy.context.scene
        self.check,self.progress,self.done=check,progress,done
        self.prior=None
        self.i=0
        self.writer=None
        self.objects=[]
        self.cam['renderer']='Workbench'
        self.n=self.data[0].n
        self.count=len(self.data[0].x[0])
        self.where=(43.,57.,37.)
        x,y,z=self.where
        self.view=Matrix(((1,0,0,-x),(0,0,1,-z),(0,-1,0,y-2.),(0,0,0,1)))
        self.matrix=Matrix(((2000/self.w,0,0,0),(0,2000/self.h,0,0),
                            (0,0,-2/4.9,-5.1/4.9),(0,0,0,1)))

    def new(self,name,color):
        mesh=bpy.data.meshes.new(name)
        obj=bpy.data.objects.new(name,mesh)
        self.objects.append(obj)
        obj.color=(*color,1.)
        obj.hide_select=True
        obj.hide_render=True
        obj.location=self.where
        self.scene.collection.objects.link(obj)
        return mesh

    def build(self):
        self.prior=None
        self.mesh=self.new('CollisionReviewPair',(.68,.76,.83))
        wall=self.new('CollisionReviewBackground',(.085,.109,.145))
        wall.from_pydata([(-3,1.4,-2),(3,1.4,-2),(3,1.4,2),(-3,1.4,2)],[],[(0,1,2,3)])
        wall.update()

    def clear(self):
        for obj in self.objects:
            mesh=obj.data
            bpy.data.objects.remove(obj,do_unlink=True)
            if not mesh.users: bpy.data.meshes.remove(mesh)
        self.objects.clear()
        self.mesh=self.prior=None
        bpy.context.view_layer.update()

    def geometry(self,t):
        mesh=self.mesh
        if len(self.data)==1:
            a=self.data[0]
            faces=np.ascontiguousarray(a.f[t],dtype='i4')
            points=self.proj.mesh(a.x[t],t,.5)
        else:
            a,b=self.data
            faces=np.ascontiguousarray(np.vstack((a.f[t],b.f[t]+self.count)),dtype='i4')
            points=np.vstack([self.proj.mesh(dat.x[t],t,j) for j,dat in enumerate(self.data)])
        points[:,1]*=min(1.,900./max(1.,np.max(abs(points[:,1]))))
        vertices=np.ascontiguousarray(points*.001,dtype='f4')
        if self.prior is None or not np.array_equal(faces,self.prior):
            mesh.clear_geometry()
            mesh.vertices.add(len(vertices))
            mesh.vertices.foreach_set('co',vertices.ravel())
            mesh.loops.add(faces.size)
            mesh.loops.foreach_set('vertex_index',faces.ravel())
            mesh.polygons.add(len(faces))
            mesh.polygons.foreach_set('loop_start',np.arange(0,faces.size,3,dtype='i4'))
            mesh.polygons.foreach_set('use_smooth',np.ones(len(faces),dtype=np.bool_))
            mesh.update(calc_edges=True)
            self.prior=faces
        else:
            mesh.vertices.foreach_set('co',vertices.ravel())
            mesh.update()
        bpy.context.view_layer.update()

    def draw(self,buffer,sp,region,t):
        self.geometry(t)
        buffer.draw_view3d(self.scene,bpy.context.view_layer,sp,region,self.view,self.matrix,
                           do_color_management=True,draw_background=False)
        with buffer.bind():
            frame=gpu.state.active_framebuffer_get()
            content=frame.read_color(0,0,self.w,self.h,4,0,'UBYTE')
            rgb=np.frombuffer(content,dtype='u1').reshape(self.h,self.w,4)[::-1,:,:3].copy()
        if t==0 and any(np.ptp(view[:,:,0])<8 for view in np.hsplit(rgb,len(self.data))):
            raise RuntimeError('当前视口没有绘出人台')
        if len(self.data)==2:
            rgb[:,self.w//2-1:self.w//2+1]=[29,36,46]
        self.writer.write(rgb)
    def batch(self):
        sp,region=_viewport()
        opts=[(sp.shading,'type','SOLID'),(sp.shading,'light','STUDIO'),
              (sp.shading,'color_type','OBJECT'),(sp.overlay,'show_overlays',False),
              (sp.shading,'show_xray',False),(sp.shading,'show_object_outline',False),
              (sp.shading,'show_cavity',False),(sp.shading,'show_shadows',False),
              (sp.shading,'show_specular_highlight',False),(sp.shading,'show_backface_culling',False)]
        previous=[]
        buffer=None
        try:
            for obj,key,target in opts:
                value=getattr(obj,key)
                if value!=target:
                    previous.append((obj,key,value))
                    setattr(obj,key,target)
            self.build()
            buffer=gpu.types.GPUOffScreen(self.w,self.h)
            until=time.perf_counter()+.18
            initial=self.i
            while self.i<self.n and (self.i==initial or time.perf_counter()<until):
                self.draw(buffer,sp,region,self.i)
                self.i+=1
        finally:
            try:
                if buffer: buffer.free()
                self.clear()
            finally:
                for obj,key,value in reversed(previous): setattr(obj,key,value)

    def tick(self):
        try:
            self.check()
            if self.writer is None:
                self.writer=Writer(self.root,self.w,self.h)
            self.batch()
            self.progress('制作左右回放' if len(self.data)==2 else '制作动作回放',self.i,self.n)
            if self.i<self.n: return .012
            self.writer.close()
            self.cam.update(ext=self.writer.ext,seconds=time.perf_counter()-self.started)
            save(self.root/'Camera.json',self.cam)
        except Exception:
            error=traceback.format_exc()
            if self.writer:
                try: self.writer.close(abort=True)
                except Exception: pass
            self.done(error)
            return None
        self.done('')
        return None

    def start(self):
        self.progress('制作左右回放' if len(self.data)==2 else '制作动作回放',0,self.n)
        bpy.app.timers.register(self.tick,first_interval=.06)
