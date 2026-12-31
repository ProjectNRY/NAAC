"""Rig-independent inputs, motion functions and neutral-body masks. Units are mm."""
from pathlib import Path
import re
import json
import numpy as np
from .mmd_surface import normal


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


def control(name):
    """Map PMX *control* names. Twist/arc/deform bones are never edited."""
    n = normal(name)
    if n in ('下半身', 'hips', 'pelvis'):
        return 'Hip'
    if n in ('上半身', 'spine'):
        return 'Torso'
    if n in ('上半身2', '胸', 'chest', 'upperchest'):
        return 'Chest'
    if n in ('頭', '头', 'head'):
        return 'Head'
    if n in ('首', 'neck', '颈'):
        return 'Neck'
    if n.startswith(('左','右')):
        side, part = ('L' if n[0]=='左' else 'R'), n[1:]
    elif n.startswith(('left','right')):
        side, part = n[0].upper(), n[4 if n[0]=='l' else 5:]
    elif re.match(r'^[lr](?:shoulder|clavicle|lowerarm|upperarm|forearm|wrist|elbow|upperleg|lowerleg|shin|hand|arm|thigh|knee|ankle|foot|thumb|index|middle|ring|little|pinky)',n):
        side, part = n[0].upper(), n[1:]
    elif n.endswith(('l','r')):
        side, part = n[-1].upper(), n[:-1]
    elif n.startswith(('l','r')):
        side, part = n[0].upper(), n[1:]
    else:
        return ''
    for role, keys in (
        ('Shoulder', '肩 shoulder clavicle'),
        ('Arm', '腕 大臂 上臂 手臂 上腕 arm upperarm'),
        ('Fore', 'ひじ 肘 前臂 前腕 小臂 elbow forearm lowerarm'),
        ('Hand', '手首 手 手腕 手掌 wrist hand'),
        ('Thigh', '足 大腿 thigh upperleg upleg'),
        ('Shin', 'ひざ 膝 膝盖 小腿 knee shin calf lowerleg'),
        ('Foot', '足首 脚 脚踝 foot ankle'),
        ('IK', '足ik 脚ik footik legik ikfoot ikleg'),
    ):
        if part in keys.split():
            return side+role
    m = re.fullmatch(r'(親指|母指|拇指|人差し?指|人指|食指|中指|薬指|无名指|小指|thumb|index|middle|ring|pinky|little)(?:finger)?(\d)',part)
    if m:
        for k, keys in enumerate(['親指 母指 拇指 thumb', '人差し指 人差指 人指 食指 index',
                                  '中指 middle', '薬指 无名指 ring', '小指 pinky little']):
            if m[1] in keys.split():
                return f'{side}Digit{k}{m[2]}'
    return ''


def _control_indices(bones, aliases):
    tags = {}
    for i, (name, alias) in enumerate(zip(bones, aliases)):
        role = control(alias) or control(name)
        if role and (role not in tags or str(alias).startswith(("左", "右"))):
            tags[role] = i
    return tags


class Sample:
    def __init__(self, directory, *, prefix=False):
        self.src = src = Path(directory)
        self.meta = json.loads((src/'Sample.json').read_text(encoding='utf8'))
        if self.meta.get('status') not in (('running','complete') if prefix else ('complete',)) or self.meta['units'] != 'mm':
            raise ValueError("需要完整的毫米制人体动态采样")
        self.x = np.load(src/'Positions.npy', mmap_mode='r')
        self.f = np.load(src/'Faces.npy', mmap_mode='r')
        with np.load(src/'Surface.npz') as z:
            self.weld, self.region = z['weld'], z['regions']
        with np.load(src/'Weights.npz') as z:
            self.bones, self.aliases = z['bones'], z['aliases']
            self.weights, self.roles, self.parents = z['weights'], z['roles'], z['parents']
            self.scale = float(z['scale'])
            self.world, self.rest = z['world'], z['rest']
        with np.load(src/('Prefix.npz' if prefix else 'Pose.npz')) as z:
            self.pose, self.basis = z['pose'], z['basis']
        if prefix:
            self.x,self.f=self.x[:len(self.pose)],self.f[:len(self.pose)]
        self.fps = float(self.meta['fps'])
        self._map_controls()

    def _map_controls(self):
        self.tags = _control_indices(self.bones, self.aliases)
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
        if (self.x.shape!=other.x.shape or not np.array_equal(self.f[0], other.f[0]) or
            not np.array_equal(self.region, other.region) or not np.array_equal(self.bones, other.bones) or
            not np.allclose(self.x[0], other.x[0], atol=1.e-4, rtol=0)):
            raise ValueError("两次采样的主体、骨架或起始姿态不同")


class ReferencePose:
    """Read the reference bone mapping and poses, without the per-frame mesh."""
    def __init__(self, directory):
        with np.load(Path(directory) / "Weights.npz", allow_pickle=False) as weights:
            self.bones = weights["bones"]
            self.parents = weights["parents"]
            self.rest, self.world = weights["rest"], weights["world"]
            self.scale = float(weights["scale"])
            self.tags = _control_indices(self.bones, weights["aliases"])
        with np.load(Path(directory) / "Pose.npz", allow_pickle=False) as poses:
            self.pose = poses["pose"]
