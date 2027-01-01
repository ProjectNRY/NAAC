"""Record the same control hierarchy for a one-frame inspection or a motion pass."""
import numpy as np
from .kinematics import control
from .mmd_surface import bone_map, pmx_name


class RigTrack:
    def __init__(self, obj, graph, frames, *, include_weights=False):
        self.obj=obj
        rig=obj.rig
        roles,_=bone_map(rig)
        reviewed=set()
        for b in rig.pose.bones:
            if b.name not in obj.sources and not control(pmx_name(b)):
                continue
            cur=b
            while cur and cur.name not in reviewed:
                reviewed.add(cur.name)
                cur=cur.parent
        bones=[b for b in rig.pose.bones if b.name in reviewed]
        self.names=[b.name for b in bones]
        self.aliases=[pmx_name(b) for b in bones]
        self.control_roles=[control(name) for name in self.aliases]
        tagged=[k for k in self.control_roles if k]
        if len(set(tagged))!=len(tagged):
            raise ValueError('MMD 控制骨日文原名重复，请检查 MMD Tools 骨骼属性')
        indices={name:i for i,name in enumerate(self.names)}
        self.parents=np.asarray([indices.get(b.parent.name,-1) if b.parent else -1 for b in bones],int)
        self.rest=np.array([b.bone.matrix_local[:] for b in bones],float)
        self.bone_lengths=np.array([b.bone.length for b in bones],float)
        self.roles=np.array([roles.get(n,'') for n in self.names])
        self.pose=np.empty((frames,len(bones),4,4),np.float64)
        self.basis=np.empty_like(self.pose)
        self.world=np.array(rig.matrix_world)
        self.weights=None
        self.deform=np.asarray([b.bone.use_deform for b in bones],dtype=bool)
        self.skin_limits=set()
        if include_weights:
            if any(b.bone.bbone_segments>1 for b in bones if b.bone.use_deform):
                self.skin_limits.add('bendy_bones')
            if rig.animation_data and rig.animation_data.drivers:
                self.skin_limits.add('rig_drivers')
            self.weights=np.zeros((len(obj.xyz),len(bones)),'f4')
            for mesh,_,_,used,remap in obj.parts:
                ev=mesh.evaluated_get(graph)
                mods=[m for m in mesh.modifiers if m.show_viewport]
                if len(mods)!=1 or mods[0].type!='ARMATURE' or mods[0].object!=rig:
                    self.skin_limits.add('modifier_stack')
                for m in mods:
                    if m.type!='ARMATURE': continue
                    if m.use_deform_preserve_volume:
                        self.skin_limits.add('preserve_volume')
                    if m.vertex_group or m.use_bone_envelopes or not m.use_vertex_groups:
                        self.skin_limits.add('masked_or_envelope')
                if mesh.data.shape_keys:
                    self.skin_limits.add('shape_keys')
                if any(ad and ad.drivers for ad in (mesh.animation_data,mesh.data.animation_data)):
                    self.skin_limits.add('mesh_drivers')
                selected={group.index:indices[group.name] for group in ev.vertex_groups
                          if group.name in indices}
                missing={g.index for g in ev.vertex_groups if g.name not in indices
                         and g.name in rig.data.bones and rig.data.bones[g.name].use_deform}
                for i in used:
                    for item in ev.data.vertices[int(i)].groups:
                        if item.group in selected:
                            self.weights[remap[i],selected[item.group]]=item.weight
                        elif item.group in missing and item.weight>0:
                            self.skin_limits.add('untracked_weights')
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
                                bone_lengths=self.bone_lengths,
                                bones=self.names,aliases=self.aliases,control_roles=self.control_roles,parents=self.parents,
                                world=self.world,roles=self.roles,scale=self.obj.scale,deform=self.deform,
                                skin_limits=np.asarray(sorted(self.skin_limits),dtype='U'))
        if prefix:
            np.savez(directory/'Prefix.npz',pose=self.pose[:prefix],basis=self.basis[:prefix])
        else:
            np.savez(directory/'Pose.npz',pose=self.pose,basis=self.basis)
