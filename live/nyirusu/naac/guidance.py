"""Export animated camera matrices for external processing."""
import numpy as np


class CameraTrack:
    """Capture original camera constraints and lens animation exactly once in Blender."""
    def __init__(self,camera,scene,scale,count):
        self.camera=camera
        self.scale=scale
        self.scene=scene
        self.matrices=np.empty((count,3,4))
        self.near=np.empty(count)

    def record(self,t,graph):
        obj=self.camera.evaluated_get(graph)
        if obj.type!='CAMERA' or obj.data.type not in {'ORTHO','PERSP'}:
            raise ValueError('主采样摄像机须为正交或透视相机')
        r=self.scene.render
        w=max(1,r.resolution_x*r.resolution_percentage//100)
        h=max(1,r.resolution_y*r.resolution_percentage//100)
        clip=obj.calc_matrix_camera(graph,x=w,y=h,scale_x=r.pixel_aspect_x,scale_y=r.pixel_aspect_y)
        view=obj.matrix_world.normalized().inverted()
        m=np.asarray(clip@view,dtype=float)[[0,1,3]].copy()
        m[:,:3]/=self.scale
        m[0]*=w*.5
        m[1]*=h*.5
        self.matrices[t]=m
        self.near[t]=obj.data.clip_start if obj.data.type=='PERSP' else 1.e-8

    def save(self,directory):
        if not np.isfinite(self.matrices).all():
            raise ValueError('相机轨迹中存在无效矩阵')
        np.savez(directory/'Guidance.npz',matrices=self.matrices,near=self.near)
