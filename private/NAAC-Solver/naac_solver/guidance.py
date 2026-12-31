# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Frozen source camera and frame-dependent projection derivatives in mm."""
from pathlib import Path
import numpy as np
from .kinematics import norm,unit,mul


def frontal_basis(data):
    """One fixed frontal direction from the neutral rig, including rotated imports."""
    up=np.array([0.,0.,1.])
    right=np.array([1.,0.,0.])
    for region in ('Arm','Thigh','Shoulder'):
        if 'L'+region in data.tags and 'R'+region in data.tags:
            vec=data.pivot('L'+region)[0]-data.pivot('R'+region)[0]
            vec[2]=0.
            if norm(vec)>1.e-5:
                right=unit(vec)
                break
    return np.stack([right,np.cross(up,right),up])


def palm(data,side):
    """Track the fingers as a group without editing their local controls."""
    digits=[k for k in data.tags if k.startswith(side+'Digit')]
    if digits:
        return np.mean([data.pivot(k) for k in digits],axis=0)
    indices=data.vi.get(side+'Hand')
    if indices is not None and len(indices):
        return np.stack([frame[indices].mean(0) for frame in data.x])
    return None


class Screen:
    """Project to pixels, with strength normalised at the reference subject distance."""
    def __init__(self,base):
        self.base=base
        self.front=frontal_basis(base)[[0,2]]
        path=Path(base.src)/'Guidance.npz'
        self.camera=path.exists()
        self.factor=1.
        if self.camera:
            with np.load(path,allow_pickle=False) as z:
                self.m,self.near=z['matrices'],z['near']
            if self.m.shape!=(base.n,3,4) or self.near.shape!=(base.n,):
                raise ValueError('原动作和主采样摄像机帧数不匹配')
            tags=[k for k in ('Hip','Torso','Neck') if k in base.tags]
            center=(np.mean([base.pivot(k) for k in tags],axis=0) if tags
                    else np.mean(base.p,axis=1))
            _,jac,valid=self.project(center)
            magnification=norm(jac).mean(1)
            ok=valid & (magnification>1.e-9)
            if ok.any():
                self.factor=1./float(np.median(magnification[ok]))
        else:
            self.m=np.zeros((base.n,3,4))
            self.m[:,:2,:3]=self.front
            self.m[:,2,3]=1.
            self.near=np.zeros(base.n)

    def project(self,points):
        """Return 2-D points, exact quotient Jacobians and a valid-depth mask."""
        a=self.m[:,:,:3]
        h=mul(a,points)+self.m[:,:,3]
        valid=h[:,2]>self.near
        z=np.where(valid,h[:,2],1.)
        uv=h[:,:2]/z[:,None]
        jac=(a[:,:2]-uv[:,:,None]*a[:,2:3])/z[:,None,None]
        uv[~valid]=0.
        jac[~valid]=0.
        return uv,jac,valid

    def difference(self,original,current):
        old,_,ok=self.project(original)
        pos,jac,valid=self.project(current)
        mask=valid & ok
        return (pos-old)*mask[:,None],jac*mask[:,None,None],mask

    def changes(self,data):
        """Measured movements from the original frame, including bilateral gestures."""
        deltas={}
        valid={}
        for key in self.base.tags:
            if key[1:] not in ('Arm','Fore','Hand','Shin','Foot') or key not in data.tags:
                continue
            delta,_,mask=self.difference(self.base.pivot(key),data.pivot(key))
            deltas[key]=delta
            valid[key]=mask
        for side in 'LR':
            a,b=palm(self.base,side),palm(data,side)
            if a is not None and b is not None:
                delta,_,mask=self.difference(a,b)
                deltas[side+'Palm']=delta
                valid[side+'Palm']=mask
        for end in ('Hand','Palm','Foot'):
            left,right='L'+end,'R'+end
            if left in deltas and right in deltas:
                deltas[end+'Pair']=deltas[left]-deltas[right]
                valid[end+'Pair']=valid[left]&valid[right]
        return {key:np.where(valid[key],norm(value),np.nan) for key,value in deltas.items()}
