"""MMD control names and world-to-local conversion for writing action curves."""
from pathlib import Path
import re
import numpy as np
from .mmd_surface import normal


def norm(x):
    return np.linalg.norm(x, axis=-1)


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


class ReferencePose:
    """Read the reference bone mapping and poses, without the per-frame mesh."""
    def __init__(self, directory):
        with np.load(Path(directory) / "Weights.npz", allow_pickle=False) as weights:
            self.bones = weights["bones"]
            self.parents = weights["parents"]
            self.rest, self.world = weights["rest"], weights["world"]
            self.scale = float(weights["scale"])
            self.tags = {}
            for i, (name, alias) in enumerate(zip(self.bones, weights["aliases"])):
                role = control(alias) or control(name)
                if role and (role not in self.tags or str(alias).startswith(("左", "右"))):
                    self.tags[role] = i
        with np.load(Path(directory) / "Pose.npz", allow_pickle=False) as poses:
            self.pose = poses["pose"]
