# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Rig-independent inputs, motion functions and neutral-body masks. Units are mm."""
from pathlib import Path
import numpy as np


def norm(x):
    return np.linalg.norm(x, axis=-1)


def unit(x):
    return x / np.maximum(norm(x)[..., None], 1.e-12)


def mul(m, v):
    return np.einsum('...ij,...j->...i', m, v)


def turn(v):
    """Exponential map, preserving the local basis of the animated bone."""
    x, y, z = np.moveaxis(v, -1, 0)
    a = norm(v)
    m = np.zeros(a.shape+(3, 3))
    m[..., 0, 1], m[..., 1, 0] = -z, z
    m[..., 0, 2], m[..., 2, 0] = y, -y
    m[..., 1, 2], m[..., 2, 1] = -x, x
    return np.eye(3)+np.sinc(a/np.pi)[..., None, None]*m+(
        .5*np.sinc(a/(2*np.pi))**2)[..., None, None]*(m@m)


def bound(x, size):
    return x * np.minimum(1., size/np.maximum(norm(x), 1e-12))[..., None]


def location_delta(data,role,vectors):
    """World mm to parent-relative Blender bone location."""
    i=data.tags[role]
    parent=data.parents[i]
    if parent>=0:
        rest=np.linalg.inv(data.rest[parent])@data.rest[i]
        frame=data.pose[:,parent,:3,:3]@rest[:3,:3]
    else:
        frame=np.broadcast_to(data.world[:3,:3]@data.rest[i,:3,:3],(len(vectors),3,3))
    return np.linalg.solve(frame,(vectors/data.scale)[...,None])[...,0]


def _control_indices(bones, roles):
    """Use the roles captured from MMD Tools. A Blender name is an opaque ID."""
    if roles.shape != bones.shape or roles.ndim != 1:
        raise ValueError('MMD 控制骨数量与采样不一致')
    tags = {}
    for i, role in enumerate(roles):
        if not role:
            continue
        if role in tags:
            raise ValueError(f'MMD 控制骨重复 {role}')
        tags[str(role)] = i
    if not {'Hip', 'Torso'}.issubset(tags):
        raise ValueError('缺少 MMD 上半身或下半身控制骨')
    return tags


class Sample:
    def __init__(self, directory, *, prefix=False):
        self.src = src = Path(directory)
        from naac_frames import load_capture
        self.meta, self.x, self.f = load_capture(src, prefix=prefix)
        with np.load(src/'Surface.npz') as z:
            self.weld, self.region = z['weld'], z['regions']
        with np.load(src/'Weights.npz') as z:
            if 'control_roles' not in z:
                raise ValueError('缺少 MMD 控制骨数据，请启用 MMD Tools 后用新版插件重新导出采样')
            self.bones, self.aliases = z['bones'], z['aliases']
            self.control_roles = z['control_roles']
            self.weights, self.roles, self.parents = z['weights'], z['roles'], z['parents']
            self.scale = float(z['scale'])
            self.world, self.rest = z['world'], z['rest']
            self.bone_lengths = z.get('bone_lengths')  # Optional in earlier v3 captures.
        with np.load(src/('Prefix.npz' if prefix else 'Pose.npz')) as z:
            self.pose, self.basis = z['pose'], z['basis']
        if prefix:
            self.x=self.x[:len(self.pose)]
        self.fps = float(self.meta['fps'])
        self._map_controls()

    def _map_controls(self):
        self.tags = _control_indices(self.bones, self.control_roles)
        self.n = len(self.x)
        self.r = self.pose[..., :3, :3].copy()
        self.r /= np.maximum(np.linalg.norm(self.r, axis=-2, keepdims=True), 1.e-10)
        self.p = self.pose[..., :3, 3]*self.scale
        self.vi = {k: np.unique(self.f[0, self.region == k]) for k in set(self.region)}

    def pivot(self, name):
        return self.p[:, self.tags[name]]

    def orientation(self, name):
        return self.r[:, self.tags[name]]

    def hits(self, frame):
        return np.load(self.src/'Hits'/f'{frame:06}.npy')

    def relative(self, a, b):
        """Normalized axial coordinate on the reference bone segment."""
        p = self.pivot(a)[0]
        v = self.pivot(b)[0]-p
        return ((self.x[0]-p)@v)/max(v@v, 1e-8)

    def assert_same(self, other):
        from naac_frames import check_vertex_drift
        if (self.x.shape!=other.x.shape or not np.array_equal(self.f[0], other.f[0]) or
            not np.array_equal(self.region, other.region) or not np.array_equal(self.bones, other.bones)):
            raise ValueError("两次采样的主体、骨架或起始姿态不同")
        check_vertex_drift(self.x[0], other.x[0], 0)
