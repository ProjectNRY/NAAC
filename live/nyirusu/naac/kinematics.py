"""MMD control names and world-to-local conversion for writing action curves."""
from pathlib import Path
import unicodedata
import numpy as np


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


# Only PMX control identities supplied by MMD Tools. Blender object names
# remain opaque identifiers for resolving F-Curves and vertex groups.
CONTROLS = {'下半身':'Hip', '上半身':'Torso', '上半身2':'Chest', '首':'Neck', '頭':'Head'}
for _side, _prefix in (('左','L'),('右','R')):
    for _part, _tag in (('肩','Shoulder'),('腕','Arm'),('ひじ','Fore'),('手首','Hand'),
                        ('足','Thigh'),('ひざ','Shin'),('足首','Foot'),('足IK','IK')):
        CONTROLS[_side+_part]=_prefix+_tag
    for _digit, _part in enumerate(('親指','人指','中指','薬指','小指')):
        for _joint in range(4):
            CONTROLS[f'{_side}{_part}{_joint}']=f'{_prefix}Digit{_digit}{_joint}'


def control(name_j):
    return CONTROLS.get(unicodedata.normalize('NFKC',name_j).strip(),'')


class ReferencePose:
    """Read the reference bone mapping and poses, without the per-frame mesh."""
    def __init__(self, directory):
        with np.load(Path(directory) / "Weights.npz", allow_pickle=False) as weights:
            self.bones = weights["bones"]
            self.parents = weights["parents"]
            self.rest, self.world = weights["rest"], weights["world"]
            self.scale = float(weights["scale"])
            self.tags = {str(role):i for i,role in enumerate(weights['control_roles']) if role}
        with np.load(Path(directory) / "Pose.npz", allow_pickle=False) as poses:
            self.pose = poses["pose"]
