# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolate sampling in a temporary, fully duplicated scene in the foreground."""
from copy import copy
from time import perf_counter

import bpy
import numpy as np

from .mmd_surface import BodySurface, _scope_for
from .naac_frames import check_vertex_drift
from .surface_bindings import resolve_bindings
from .surface_geometry import drain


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
        self.skipped_uv = []
        self.simulated_meshes = 0
        self.fallback = ''
        self.scope = _scope_for(context, rig, None)
        self.bindings = resolve_bindings(self.source, rig)
        self._surface = None
        self._sampled = False
        self.f0_peak_mm = 0.
        self.rig = rig
        self.camera = camera
        self.names = {}
        self.release_capture = None

    def prepare(self, *, select=False, template=None, diagnose=False):
        yield '复制采样场景'
        started = perf_counter()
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
            self.action = self.rig.animation_data.action if self.rig.animation_data else None
            yield '求值 F0 参考姿态'
            self.guard()
            self.scene.frame_set(0)
            self.guard()
            self.snapshot_seconds = perf_counter()-started
            if template is not None:
                self._restore_surface(template)
            elif select:
                self._surface = yield from self._prepare_surface(diagnose)
            if self.mute_other_meshes:
                yield '隔离其他网格'
                self.guard()
                self._isolate(users)
        except BaseException:
            # Closing a suspended preparation (cancel, save, load or unload)
            # sends GeneratorExit. Its partial copy belongs to this stage.
            self.close()
            raise
        return self

    def _prepare_surface(self, diagnose):
        steps = BodySurface.prepare(bpy.context, self, diagnose=diagnose)
        while True:
            self.guard()
            if self.scene.frame_current != 0 or self.scene.frame_subframe:
                raise RuntimeError('建立蒙皮范围期间播放头被移走')
            try:
                phase = next(steps)
            except StopIteration as done:
                return done.value
            yield phase

    @property
    def coverage(self):
        return self._surface.coverage

    def surface_template(self):
        """Detach the fixed F0 selection before dropping a simulated scene."""
        body = copy(self._surface)
        body.rig = None
        body.parts = [(self.names[obj.name], *part) for obj, *part in body.parts]
        return body

    def _restore_surface(self, template):
        objects = {self.names[obj.name]: obj for obj in self.scene.objects}
        body = copy(template)
        body.rig = self.rig
        body.parts = []
        for name, layout, *part in template.parts:
            if (name not in objects or
                    tuple(s.name for s in self.source.objects[name].material_slots) != layout.source_slots):
                raise RuntimeError(f'{name} 的原网格或材质槽已变化')
            obj = objects[name]
            # Blender may assign different numeric suffixes to copied materials.
            # The source slots and all per-face indices must still match.
            local = copy(layout)
            local.slots = tuple(s.name for s in obj.material_slots)
            body.parts.append((obj, local, *part))
        self._surface = body
        self._sampled = True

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

    def _vertex_label(self, index):
        for obj, _, _, used, _ in self._surface.parts:
            if index < len(used):
                return f'「{self.names[obj.name]}」的求值顶点 {used[index]}'
            index -= len(used)
        raise ValueError('找不到 F0 主体顶点映射')

    def surface(self, context, *, capture=False):
        """Share one selection across isolation, sampling and all repair passes."""
        if self.scene.frame_current != 0 or self.scene.frame_subframe:
            raise RuntimeError('请在 F0 建立蒙皮范围')
        if self._surface is None:
            self._surface = BodySurface(context, stage=self)
        else:
            xyz, faces = self._surface.read(context.evaluated_depsgraph_get())
            if not np.array_equal(faces, self._surface.faces):
                raise RuntimeError('F0 三角面发生变化，请重新检查覆盖')
            peak = check_vertex_drift(self._surface.xyz, xyz, 0, vertex_label=self._vertex_label)
            if capture:
                self.f0_peak_mm = peak
            if peak:
                # Capture the actual evaluated F0, keeping the original reference
                # and seam mapping fixed across all subsequent passes.
                current = copy(self._surface)
                current.xyz = xyz
                current.weld = self._surface.weld
                if self._sampled or not capture:
                    return current
                # Pin later comparisons to the positions actually published in
                # sample zero, including any in-tolerance drift during setup.
                self._surface = current
        if capture:
            self._sampled = True
        return self._surface

    def _isolate(self, users):
        body = self.surface(bpy.context)
        visible = {part[0] for part in body.parts}
        keep = _dependencies(users, visible | {self.rig} | ({self.camera} if self.camera else set()))
        # With physics enabled every rigid body may influence another body.
        world = self.scene.rigidbody_world
        if world and world.enabled:
            keep |= _dependencies(users, {x for x in (world.collection, world.constraints) if x})
        # MMD Tools commonly appends a chain of UV morphs after skinning.
        # Only bypass a trailing UV stack in a private, single-body copy.
        # Never skip one upstream of a geometry consumer such as Geometry Nodes.
        if len(visible) == 1:
            mesh, = visible
            if (mesh in self.owned and not any(
                    mod.type == 'NODES' for ob in keep if isinstance(ob, bpy.types.Object)
                    for mod in ob.modifiers)):
                for mod in reversed(list(mesh.modifiers)):
                    if mod.type not in ('UV_WARP', 'UV_PROJECT'):
                        break
                    if mod.show_viewport:
                        mod.show_viewport = False
                        self.skipped_uv.append(mod.name)
        for obj in self.scene.objects:
            if obj.type != 'MESH' or obj in visible:
                continue
            if obj.name in self.layer.objects:
                obj.hide_set(True, view_layer=self.layer)
            self.hidden.append(self.names[obj.name])
            if world and world.enabled and obj.rigid_body and obj in keep:
                self.simulated_meshes += 1
            if obj in keep or obj not in self.owned:
                continue
            for data in (obj, obj.data, getattr(obj.data, 'shape_keys', None)):
                if data is not None and data in self.owned and data not in keep:
                    _mute_animation(data)
            obj.hide_viewport = True
            self.muted.append(self.names[obj.name])
        if self.hidden or self.skipped_uv:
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


def prepare_stage(context, rig, camera, disable_rigid_body, mute_other_meshes,
                  *, select=True, template=None, diagnose=False):
    stage = Stage(context, rig, camera, disable_rigid_body=disable_rigid_body,
                  mute_other_meshes=mute_other_meshes)
    try:
        return (yield from stage.prepare(select=select, template=template, diagnose=diagnose))
    except ScopeChanged as exc:
        complete = Stage(context, rig, camera, disable_rigid_body=disable_rigid_body,
                         mute_other_meshes=False)
        complete.fallback = str(exc)
        return (yield from complete.prepare(select=select, template=template, diagnose=diagnose))


def open_stage(context, rig, camera, disable_rigid_body, mute_other_meshes):
    return drain(prepare_stage(context, rig, camera, disable_rigid_body, mute_other_meshes, select=False))
