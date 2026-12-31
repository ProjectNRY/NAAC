"""Record the same control hierarchy for a one-frame inspection or a motion pass."""
import numpy as np
from .kinematics import control, Sample
from .mmd_surface import bone_map, _names


class RigTrack:
    def __init__(self, obj, graph, frames, *, include_weights=False):
        self.obj=obj
        rig=obj.rig
        roles,_=bone_map(rig)
        reviewed=set()
        for b in rig.pose.bones:
            names=_names(b,'mmd_bone')
            if b.name not in roles and not any(control(n) for n in names):
                continue
            cur=b
            while cur and cur.name not in reviewed:
                reviewed.add(cur.name)
                cur=cur.parent
        bones=[b for b in rig.pose.bones if b.name in reviewed]
        self.names=[b.name for b in bones]
        self.aliases=[]
        for b in bones:
            keys=_names(b,'mmd_bone')
            self.aliases.append(next((k for k in keys if control(k)),keys[0]))
        indices={name:i for i,name in enumerate(self.names)}
        self.parents=np.asarray([indices.get(b.parent.name,-1) if b.parent else -1 for b in bones],int)
        self.rest=np.array([b.bone.matrix_local[:] for b in bones],float)
        self.roles=np.array([roles.get(n,'') for n in self.names])
        self.pose=np.empty((frames,len(bones),4,4),np.float64)
        self.basis=np.empty_like(self.pose)
        self.world=np.array(rig.matrix_world)
        self.weights=None
        if include_weights:
            self.weights=np.zeros((len(obj.xyz),len(bones)),'f4')
            for mesh,_,_,used,remap in obj.parts:
                ev=mesh.evaluated_get(graph)
                selected={group.index:indices[group.name] for group in ev.vertex_groups
                          if group.name in indices}
                for i in used:
                    for item in ev.data.vertices[int(i)].groups:
                        if item.group in selected:
                            self.weights[remap[i],selected[item.group]]=item.weight
        self.record(0,graph)

    def record(self,i,graph):
        rig=self.obj.rig.evaluated_get(graph)
        controls=[rig.pose.bones[n] for n in self.names]
        self.pose[i]=[(rig.matrix_world@b.matrix)[:] for b in controls]
        self.basis[i]=[b.matrix_basis[:] for b in controls]

    def save(self,directory,*,prefix=0,weights=True):
        if self.weights is None:
            raise ValueError('缺少变形权重')
        if weights:
            np.savez_compressed(directory/'Weights.npz',weights=self.weights,rest=self.rest,
                                bones=self.names,aliases=self.aliases,parents=self.parents,
                                world=self.world,roles=self.roles,scale=self.obj.scale)
        if prefix:
            np.savez(directory/'Prefix.npz',pose=self.pose[:prefix],basis=self.basis[:prefix])
        else:
            np.savez(directory/'Pose.npz',pose=self.pose,basis=self.basis)

    def frame_data(self, xyz, faces, weld):
        """Create a two-sample in-memory view without writing a capture directory."""
        data=Sample.__new__(Sample)
        data.x=np.stack((self.obj.xyz,xyz))
        data.f=np.stack((self.obj.faces,faces))
        data.region=self.obj.regions
        data.weld=weld
        data.scale=self.obj.scale
        data.bones=np.array(self.names)
        data.aliases=np.array(self.aliases)
        data.parents=self.parents
        data.pose=self.pose
        data.basis=self.basis
        data._map_controls()
        return data
