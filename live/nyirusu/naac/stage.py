# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolate sampling in a temporary, fully duplicated scene in the foreground."""
import bpy
import numpy as np

from .mmd_surface import BodySurface, _scope_for
from .surface_bindings import resolve_bindings


def _dependencies(users, roots):
    """Keep animation, constraints, modifier operands and their transitive inputs."""
    inputs = {}
    for data, consumers in users.items():
        for consumer in consumers:
            inputs.setdefault(consumer, []).append(data)
    keep = set(roots)
    todo = list(roots)
    while todo:
        node = todo.pop()
        for dep in inputs.get(node, ()):
            if dep not in keep and not isinstance(dep, bpy.types.Scene):
                keep.add(dep)
                todo.append(dep)
    return keep


def _mute_animation(data):
    animation = getattr(data, 'animation_data', None)
    if animation is None:
        return
    animation.use_nla = False
    if animation.action:
        animation.action = None
    for curve in animation.drivers:
        curve.mute = True


class Stage:
    """Only the cloned scene and datablocks owned by this job may be edited."""
    def __init__(self, context, rig, camera, *, disable_rigid_body, mute_other_meshes):
        self.window = context.window
        self.source = context.scene
        self.source_layer = context.view_layer
        self.project = bpy.data.filepath
        self.scene = None
        self.owned = set()
        self.disable_rigid_body = disable_rigid_body
        self.mute_other_meshes = mute_other_meshes
        self.muted = []
        self.hidden = []
        self.fallback = ''
        self.scope = _scope_for(context, rig, None)
        self.bindings = resolve_bindings(self.source, rig)
        self._surface = None
        self.rig = rig
        self.camera = camera
        self.names = {}
        self.release_capture = None

    def open(self):
        if not self.window or self.window.scene != self.source:
            raise RuntimeError('需要当前 Blender 窗口才能建立临时采样场景')
        before = set(bpy.data.user_map())
        if 'FINISHED' not in bpy.ops.scene.new(type='FULL_COPY'):
            raise RuntimeError('无法创建临时采样场景')
        self.scene = self.window.scene
        if self.scene == self.source:
            self.scene = None
            raise RuntimeError('无法隔离采样场景')
        try:
            users = bpy.data.user_map()
            self.owned = set(users).difference(before)
            self.scene.name = 'NAAC · 采样'
            if self.source_layer.name in self.scene.view_layers:
                self.window.view_layer = self.scene.view_layers[self.source_layer.name]
            self.layer = self.window.view_layer
            self._map_objects()
            world = self.scene.rigidbody_world
            if self.disable_rigid_body and world:
                if world == self.source.rigidbody_world:
                    raise RuntimeError('刚体世界未隔离，已停止采样')
                world.enabled = False
            self.scene.frame_set(0)
            self.guard()
            if self.mute_other_meshes:
                self._isolate(users)
            self.action = self.rig.animation_data.action if self.rig.animation_data else None
        except Exception:
            self.close()
            raise
        return self

    def _map_objects(self):
        # Blender duplicates the scene's collection hierarchy in traversal order.
        # Preserve original names in sampling metadata, even for numbered objects.
        src, dst = list(self.source.objects), list(self.scene.objects)
        if len(src) != len(dst):
            raise RuntimeError('副本对象数量与原场景不匹配')
        pairs = dict(zip(src, dst))
        for a, b in pairs.items():
            if (a.type != b.type or (a != b and b not in self.owned) or
                    (a.parent in pairs and pairs[a.parent] != b.parent)):
                raise RuntimeError('无法确认采样副本的对象映射')
            self.names[b.name] = a.name
        if self.scope:
            self.scope = {pairs[self.source.objects[name]].name: rule
                          for name, rule in self.scope.items()}
        self.rig = pairs[self.rig]
        if self.rig not in self.owned:
            raise RuntimeError('无法独立复制目标骨架')
        if self.camera:
            self.camera = pairs[self.camera]

    def surface(self, context):
        """Share one selection across isolation, sampling and all repair passes."""
        if self.scene.frame_current != 0 or self.scene.frame_subframe:
            raise RuntimeError('请在 F0 建立蒙皮范围')
        if self._surface is None:
            self._surface = BodySurface(context, stage=self)
        else:
            xyz, faces = self._surface.read(context.evaluated_depsgraph_get())
            if (not np.array_equal(faces, self._surface.faces)
                    or not np.allclose(xyz, self._surface.xyz, atol=1.e-4, rtol=0)):
                raise RuntimeError('F0 蒙皮或起始姿态已变化，请重新检查覆盖')
        return self._surface

    def _isolate(self, users):
        body = self.surface(bpy.context)
        visible = {part[0] for part in body.parts}
        keep = _dependencies(users, visible | {self.rig} | ({self.camera} if self.camera else set()))
        # With physics enabled every rigid body may influence another body.
        world = self.scene.rigidbody_world
        if world and world.enabled:
            keep |= _dependencies(users, {x for x in (world.collection, world.constraints) if x})
        for obj in self.scene.objects:
            if obj.type != 'MESH' or obj in visible:
                continue
            if obj.name in self.layer.objects:
                obj.hide_set(True, view_layer=self.layer)
            self.hidden.append(self.names[obj.name])
            if obj in keep or obj not in self.owned:
                continue
            for data in (obj, obj.data, getattr(obj.data, 'shape_keys', None)):
                if data is not None and data in self.owned and data not in keep:
                    _mute_animation(data)
            obj.hide_viewport = True
            self.muted.append(self.names[obj.name])
        if self.hidden:
            self.layer.update()
            xyz, faces = body.read(bpy.context.evaluated_depsgraph_get())
            if not np.array_equal(xyz, body.xyz) or not np.array_equal(faces, body.faces):
                raise ScopeChanged('静音改变了主体网格，改用完整副本')

    def guard(self):
        if (bpy.data.filepath != self.project or self.window.scene != self.scene or
                self.window.view_layer != self.layer or bpy.context.scene != self.scene):
            raise RuntimeError('采样窗口、场景或视图层已切换')
        if self.disable_rigid_body and self.scene.rigidbody_world and self.scene.rigidbody_world.enabled:
            raise RuntimeError('采样期间刚体世界重新启用，已停止任务')

    def close(self):
        if self.scene is None:
            return
        try:
            if self.release_capture:
                self.release_capture()
                self.release_capture = None
            if self.window.scene == self.scene:
                self.window.scene = self.source
                self.window.view_layer = self.source_layer
            # Never remove IDs linked into another scene by the user.
            users = bpy.data.user_map()
            owned = self.owned.intersection(users)
            protected = {item for item in owned if users[item].difference(owned)}
            if protected:
                owned.difference_update(_dependencies(users, protected))
            if owned:
                bpy.data.batch_remove(ids=list(owned))
        except ReferenceError:
            # A newly loaded file invalidates all RNA references from the old job.
            pass
        finally:
            self._surface = None
            self.scene = None
            self.owned.clear()


class ScopeChanged(RuntimeError):
    pass


def open_stage(context, rig, camera, disable_rigid_body, mute_other_meshes):
    stage = Stage(context, rig, camera, disable_rigid_body=disable_rigid_body,
                  mute_other_meshes=mute_other_meshes)
    try:
        return stage.open()
    except ScopeChanged as exc:
        complete = Stage(context, rig, camera, disable_rigid_body=disable_rigid_body,
                         mute_other_meshes=False)
        complete.fallback = str(exc)
        return complete.open()
