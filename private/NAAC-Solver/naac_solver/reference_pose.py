# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Source skeletons evaluated only while warming up the unedited action."""
from collections import Counter
from pathlib import Path

import numpy as np

from .kinematics import mul, norm, turn, unit
from .mmd_reader import Bone, Motion, read_pmx
from .motion import matrix_vector


PROFILES = ('Kid', 'Girl', 'Maid', 'Miss', 'Lady', 'Boy', 'Lad', 'Male')
NAMES = {'Hip': '下半身', 'Torso': '上半身', 'Chest': '上半身2',
         'Neck': '首', 'Head': '頭', 'Center': 'センター', 'Groove': 'グルーブ',
         'Root': '全ての親', 'Waist': '腰'}
MARKERS = {'Hip': 'Root_M', 'Torso': 'Spine1_M', 'Chest': 'Chest_M',
           'Neck': 'Neck_M', 'Head': 'Head_M'}
# The reference skeleton's pelvis is the midpoint of the two leg roots.
# MMD upper and lower body controls rotate independently about the waist.
PARENT = {'Hip': 'Waist', 'Torso': 'Waist', 'Chest': 'Torso', 'Neck': 'Chest', 'Head': 'Neck'}
for side, prefix in (('L', '左'), ('R', '右')):
    for role, jp, node, parent in (
        ('Shoulder', '肩', 'Scapula', 'Chest'), ('Arm', '腕', 'Shoulder', 'Shoulder'),
        ('Fore', '肘', 'Elbow', 'Arm'), ('Hand', '手首', 'Wrist', 'Fore'),
        ('Thigh', '足', 'Hip', 'Hip'), ('Shin', '膝', 'Knee', 'Thigh'),
        ('Foot', '足首', 'Ankle', 'Shin'), ('Toe', 'つま先', 'Toes', 'Foot')):
        NAMES[side+role] = prefix+jp
        MARKERS[side+role] = node+'_'+side
        PARENT[side+role] = parent if parent in ('Hip', 'Chest') else side+parent
    for role, jp in (('IK', '足IK'), ('IKRoot', '足IK親'), ('ToeIK', 'つま先IK'),
                     ('ArmTwist', '腕捩'), ('ForeTwist', '手捩'), ('ShoulderP', '肩P')):
        NAMES[side+role] = prefix+jp
    for digit, jp, node in ((0, '親指', 'Thumb'), (1, '人指', 'Index'), (2, '中指', 'Middle'),
                            (3, '薬指', 'Ring'), (4, '小指', 'Pinky')):
        for joint in (1, 2, 3):
            role = f'{side}Digit{digit}{joint-1 if digit == 0 else joint}'
            NAMES[role] = prefix+jp+role[-1]
            MARKERS[role] = f'{node}Finger{joint}_{side}'
            PARENT[role] = side+'Hand' if joint == 1 else role[:-1]+str(int(role[-1])-1)


def _angle(m):
    return np.arccos(np.clip((np.trace(m, axis1=-2, axis2=-1)-1.)*.5, -1., 1.))


def _align(base, motion, hints, notes):
    """Estimate scene_frame = offset + rate * VMD_frame, independently of statistics."""
    votes = Counter()
    for role, (count, first, second, last) in hints.items():
        track = motion.tracks.get(NAMES.get(role))
        if track is None or len(track) < 2 or count not in (len(track), len(track)+1):
            continue
        start = second if count > len(track) else first
        t = track['t']
        rate = (last - start)/float(t[-1]-t[0])
        if .05 <= rate <= 10.:
            votes[round(start-rate*float(t[0]), 4), round(rate, 8)] += 1

    # Basis angles are unchanged by the MMD-to-Blender bone axis conversion.
    # Evaluate bounded probes even for a VMD with sparse, very large key times.
    frames = np.unique(np.linspace(1, base.n-1, min(160, base.n-1)).round().astype(int))
    probes = {}
    for role in ('LArm', 'RArm', 'LFore', 'RFore', 'Torso', 'Chest', 'LHand', 'RHand', 'Head'):
        name = NAMES[role]
        if role in base.tags and name in motion.tracks and len(motion.tracks[name]) > 1:
            angles = _angle(base.basis[frames, base.tags[role], :3, :3])
            if np.ptp(angles) > .02:
                probes[name] = angles
    candidates = dict(votes.most_common(6))
    for start in (1, 0, 5, 6):
        candidates.setdefault((start, 1.), 0)
    if probes and motion.end and base.n > 2:
        ratio = (base.n-2)/motion.end
        if .1 <= ratio <= 10.:
            candidates.setdefault((1, ratio), 0)
    if probes and .1 < base.fps/30. < 10.:
        candidates.setdefault((1, base.fps/30.), 0)
    best, chosen = np.inf, (1, 1.)
    for (offset, rate), count in candidates.items():
        times = (frames-offset)/rate
        valid = (times >= 0.) & (times <= motion.end + 1.e-5)
        if not valid.any():
            continue
        errors = [abs(_angle(motion.sample(name, times[valid])[1]) - target[valid])
                  for name, target in probes.items()]
        difference = float(np.minimum(errors, 1.).mean()) if errors else 0.
        score = difference + .03*(1.-valid.mean()) - .08*count/max(1, sum(votes.values()))
        if not count and abs(rate-1.) > 1.e-5:
            score += .035
        if score < best:
            best, chosen = score, (offset, rate)
    offset, rate = chosen
    times = (np.arange(base.n, dtype=float)-offset)/rate
    valid = (times >= -1.e-5) & (times <= motion.end+1.e-5)
    valid[0] = False
    quality = valid.astype(float)
    if not probes and not votes:
        notes.append('可用的对齐标记不足，按导入起帧估计，已降低参考权重')
        quality *= .65
    elif best > .25:
        notes.append('VMD 与当前动作的旋转差异较大，已降低参考权重')
        quality *= np.clip(1.-best, .05, .55)
    if not valid.any():
        notes.append('VMD 与当前动作没有重叠帧，保留几何解算')
    return times, quality, dict(offset=float(offset), rate=float(rate), frames=int(valid.sum()))


def body_axes(points):
    """Columns are anatomical left, up and front, in the input coordinate system."""
    left = points['LArm'] - points['RArm']
    up = unit(points['Neck'] - pelvis(points))
    front = unit(np.cross(left, up))
    if norm(up) < .99 or norm(front) < .99:
        raise ValueError('参考骨架的肩、髋或颈位置退化，无法确定身体朝向')
    return np.column_stack((np.cross(up, front), up, front))


def pelvis(points):
    return (points['LThigh'] + points['RThigh'])*.5


def torso(points):
    return float(norm(points['Neck'] - pelvis(points)))


def _ortho(m):
    x = unit(m[..., 0])
    z = unit(np.cross(x, m[..., 1]))
    return np.stack((x, np.cross(z, x), z), axis=-1)


class Target:
    """Calibrate once from actual rig rest transforms, independent of the F0 pose."""
    def __init__(self, base):
        self.base = base
        rest = base.world @ base.rest
        self.rest = {k: rest[i, :3, 3]*base.scale for k, i in base.tags.items()}
        self.axes = body_axes(self.rest)
        self.size = torso(self.rest)
        self.center = pelvis({k: base.pivot(k) for k in ('LThigh', 'RThigh')})
        self.chest = 'Chest' if 'Chest' in base.tags else 'Torso'
        self.rot = {}
        for role in MARKERS:
            if role in base.tags:
                i = base.tags[role]
                self.rot[role] = _ortho(base.r[:, i]) @ _ortho(rest[i, :3, :3]).T @ self.axes
            elif role != 'Hip':
                parent = PARENT[role]
                if parent in self.rot:
                    self.rot[role] = self.rot[parent]
        self.world = self.rot[self.chest]
        # Preserve animated offsets from helper bones, translations or IK.
        # Subtract the target's rotated rest vector first: adding the whole
        # observed vector would reintroduce the very proportions being varied.
        self.offsets = {}
        for role, parent in PARENT.items():
            if role not in self.rest or parent not in self.rest or parent not in self.rot:
                continue
            neutral = self.axes.T @ (self.rest[role]-self.rest[parent])
            observed = base.pivot(role)-base.pivot(parent)
            self.offsets[role] = (observed-mul(self.rot[parent], neutral))/self.size

    def retarget(self, rest):
        """Apply evaluated segment rotations to the virtual skeleton in rest space.

        Evaluated rotations already include Blender constraints, twists and IK.
        Using those transforms also avoids adding the A-pose rest angle twice.
        """
        points = {'Torso': np.zeros((self.base.n, 3)), 'Hip': np.zeros((self.base.n, 3))}
        for role, parent in PARENT.items():
            if parent == 'Waist' or role not in rest or parent not in points or parent not in self.rot:
                continue
            points[role] = (points[parent] + mul(self.rot[parent], rest[role]-rest[parent])
                            + self.offsets.get(role, 0.))
        return points, self.world


def _template(profile):
    path = Path(__file__).with_name('calibration') / f'Art_{profile}.npz'
    with np.load(path, allow_pickle=False) as z:
        data = dict(zip(z['keys'].tolist(), z['position_t'].astype(float)))
    rest = {role: data[name] for role, name in MARKERS.items() if name in data}
    rest['Hip'] = rest['Torso']
    return rest


def _virtual(rest, motion, span):
    """Place standard MMD pivots on the chosen rest graph, in MMD length units."""
    # Infer only the absolute unit for VMD translations. All proportions and
    # subsequent calibration use the independent, normalized template.
    points = dict(rest)
    points['Root'] = np.zeros(3)
    points['Center'] = points['Groove'] = points['Waist'] = rest['Torso']
    parents = dict(PARENT, Root=None, Center='Root', Groove='Center', Waist='Groove')
    for s in 'LR':
        for part, tip in (('Arm', 'Fore'), ('Fore', 'Hand')):
            twist = s+part+'Twist'
            points[twist] = (points[s+part] + points[s+tip])*.5
            parents[twist], parents[s+tip] = s+part, twist
        if NAMES[s+'ShoulderP'] in motion.tracks:
            points[s+'ShoulderP'] = points[s+'Shoulder']
            parents[s+'ShoulderP'], parents[s+'Shoulder'] = 'Chest', s+'ShoulderP'
        points[s+'IKRoot'] = points[s+'IK'] = points[s+'Foot']
        points[s+'ToeIK'] = points[s+'Toe']
        parents[s+'IKRoot'], parents[s+'IK'], parents[s+'ToeIK'] = 'Root', s+'IKRoot', s+'IK'
    roles = {role: i for i, role in enumerate(points)}
    factor = span / torso(rest)
    bones = [Bone(NAMES[role], value*factor, roles.get(parents[role], -1))
             for role, value in points.items()]
    for s in 'LR':
        if any(NAMES[s+k] in motion.tracks for k in ('IK', 'IKRoot')):
            bones[roles[s+'IK']].ik = roles[s+'Foot'], (roles[s+'Shin'], roles[s+'Thigh'])
    return bones, roles


def _roles(bones):
    lookup = {}
    for i, bone in enumerate(bones):
        lookup.setdefault(bone.name, i)
    roles = {role: lookup[name] for role, name in NAMES.items() if name in lookup}
    for s, jp in (('L', '左'), ('R', '右')):
        for part in ('Thigh', 'Shin', 'Foot'):
            name = NAMES[s+part]+'D'
            if s+part not in roles and name in lookup:
                roles[s+part] = lookup[name]
        if s+'Toe' not in roles and jp+'足先EX' in lookup:
            roles[s+'Toe'] = lookup[jp+'足先EX']
    return roles


def _order(bones, roles):
    """Only ancestors and append sources of the tracked skeletal landmarks."""
    from graphlib import TopologicalSorter, CycleError
    todo = list(roles.values())
    deps = {}
    while todo:
        i = todo.pop()
        if i in deps:
            continue
        b = bones[i]
        deps[i] = [j for j in (b.parent, b.inherit) if j >= 0]
        todo.extend(deps[i])
    try:
        return list(TopologicalSorter(deps).static_order())
    except CycleError as exc:
        raise ValueError('原始 PMX 中的骨骼父子或付与关系形成循环') from exc


def _rotation_between(a, b):
    axis = np.cross(a, b)
    angle = np.arctan2(norm(axis), (a*b).sum(-1))
    return turn(unit(axis)*angle[:, None])


def _leg_ik(points, rotations, bones, roles, motion, times, s, front):
    """Analytic two-link MMD leg IK. Preserve VMD disabled intervals."""
    ik, thigh, shin, foot, toe = (s+r for r in ('IK', 'Thigh', 'Shin', 'Foot', 'Toe'))
    if any(k not in points for k in (ik, thigh, shin, foot)):
        return False
    control = bones[roles[ik]]
    if not control.ik or control.ik[0] != roles[foot] or not {roles[shin], roles[thigh]}.issubset(control.ik[1]):
        return False
    enabled = motion.enabled(control.name, times)
    hip, knee, ankle = points[thigh], points[shin], points[foot]
    a, b = norm(knee-hip), norm(ankle-knee)
    goal = points[ik]-hip
    direction = unit(goal)
    reach = np.clip(norm(goal), np.abs(a-b)+1.e-7, a+b)
    enabled &= (np.minimum(a, b) > 1.e-6) & (norm(goal) > 1.e-6)
    height = (reach**2 + a*a - b*b)/(2.*np.maximum(reach, 1.e-7))
    side = np.sqrt(np.maximum(0., a*a-height*height))
    pole = mul(rotations[thigh], front)
    pole = unit(pole - direction*(direction*pole).sum(1, keepdims=True))
    enabled &= norm(pole) > .95
    bent = hip + height[:, None]*direction + side[:, None]*pole
    end = hip + reach[:, None]*direction
    if toe in points:
        offset = mul(_rotation_between(ankle-knee, end-bent), points[toe]-ankle)
        toe_ik = s+'ToeIK'
        if toe_ik in points and bones[roles[toe_ik]].name in motion.tracks:
            active = motion.enabled(bones[roles[toe_ik]].name, times)
            rel = points[toe_ik]-end
            use = active & (norm(rel) > 1.e-6)
            offset[use] = unit(rel[use])*norm(offset[use])[:, None]
        points[toe] = np.where(enabled[:, None], end+offset, points[toe])
    points[shin] = np.where(enabled[:, None], bent, knee)
    points[foot] = np.where(enabled[:, None], end, ankle)
    return bool(enabled.any())


def _evaluate(bones, roles, tracks, motion, times, axes):
    local, translations, global_r, global_p = {}, {}, {}, {}
    blank = np.zeros((len(times), 3)), np.broadcast_to(np.eye(3), (len(times), 3, 3))
    for i in _order(bones, roles):
        bone = bones[i]
        pos, rot = tracks.get(bone.name, blank)
        if bone.inherit >= 0:
            if bone.flags & 0x0100:
                rot = rot @ turn(matrix_vector(local[bone.inherit])*bone.factor)
            if bone.flags & 0x0200:
                pos = pos + translations[bone.inherit]*bone.factor
        if bone.axis is not None and norm(bone.axis) > .9:
            rot = turn((matrix_vector(rot) @ bone.axis)[:, None]*bone.axis)
        local[i], translations[i] = rot, pos
        j = bone.parent
        if j < 0:
            global_p[i], global_r[i] = bone.point + pos, rot
        else:
            global_p[i] = global_p[j] + mul(global_r[j], bone.point-bones[j].point+pos)
            global_r[i] = global_r[j] @ rot
    points = {k: global_p[i] for k, i in roles.items()}
    rotations = {k: global_r[i] for k, i in roles.items()}
    legs = [s for s in 'LR' if _leg_ik(points, rotations, bones, roles, motion, times, s, axes[:, 2])]
    return points, rotations.get('Chest', rotations['Torso']) @ axes, legs


ANCHORS = {'LArm', 'RArm', 'LThigh', 'RThigh', 'Neck', 'Torso', 'Hip'}


def _translation_scale(target, tracks, quality):
    """Estimate VMD units per torso using imported IK translations where available."""
    base = target.base
    samples = []
    for s in 'LR':
        role = s+'IK'
        name = NAMES[role]
        if name not in tracks or role not in base.tags:
            continue
        i = base.tags[role]
        converted = norm(base.basis[:, i, :3, 3])*base.scale
        converted *= np.mean(np.linalg.norm(base.world[:3, :3], axis=0))
        original = norm(tracks[name][0])
        mask = (quality > 0.) & (converted > target.size*.02) & (original > .01)
        if mask.any():
            samples.append(original[mask]/converted[mask])
    if samples:
        size = float(np.median(np.concatenate(samples))*target.size)
        if .1 < size < 1000.:
            return size
    # The VMD stores no authoring scale. This affects only translations, not FK angles.
    return None


class Sources:
    """Input-specific work ends here. Yield positions in the target's moving chest frame."""
    def __init__(self, target, options, report):
        self.target = target
        self.report = report
        self.notes = report['notes']
        self.motion = None
        self.bones = None
        self.quality = np.ones(target.base.n)
        self.quality[0] = 0.
        vmd, pmx = options.get('vmd'), options.get('pmx')
        profile = options.get('profile', 'AUTO')
        if pmx and not vmd:
            raise ValueError('原始 PMX 必须与原始 VMD 一起使用')
        if not pmx and profile not in (*PROFILES, 'AUTO'):
            raise ValueError('未知的原动作适配体型')
        self.profiles = ('PMX',) if pmx else PROFILES if profile == 'AUTO' else (profile,)
        body = 'PMX' if pmx else '自动 · 8 种体型' if profile == 'AUTO' else profile
        report.update(label=('VMD + ' if vmd else 'Blender + ')+body, count=len(self.profiles))
        if not vmd:
            return
        self.motion = motion = Motion(vmd)
        if pmx:
            self.bones = read_pmx(pmx)
            self.roles = _roles(self.bones)
            if not ANCHORS.issubset(self.roles):
                missing = '、'.join(NAMES[k] for k in sorted(ANCHORS-self.roles.keys()))
                raise ValueError(f'原始 PMX 缺少参考骨骼 {missing}')
            relevant = {self.bones[i].name for i in _order(self.bones, self.roles)}
        else:
            relevant = set(NAMES.values())
        names = relevant.intersection(motion.tracks)
        if not names:
            raise ValueError('原始 VMD 中没有匹配的 MMD 身体骨骼，请检查动作文件')
        self.times, self.quality, report['alignment'] = _align(
            target.base, motion, options.get('timing', {}), self.notes)
        self.tracks = {name: motion.sample(name, self.times) for name in names}
        # Do not let a globally good time fit protect a locally cut or
        # reordered section of the clip. Several joints must agree on a cut.
        mismatch = []
        for role in ('LArm', 'RArm', 'LFore', 'RFore', 'Torso', 'Chest', 'Head'):
            name = NAMES[role]
            if role in target.base.tags and name in names and len(motion.tracks[name]) > 1:
                i = target.base.tags[role]
                current = _angle(target.base.basis[:, i, :3, :3])
                if np.ptp(current[1:]) > .02:
                    mismatch.append(abs(_angle(self.tracks[name][1])-current))
        if len(mismatch) >= 2:
            residual = np.sqrt(np.mean(np.square(mismatch), axis=0))
            confidence = np.clip((.85-residual)/.55, 0., 1.)
            reduced = int(np.sum((confidence < .5) & (self.quality > 0.)))
            if reduced:
                self.notes.append(f'{reduced} 帧与 VMD 的骨骼旋转差异较大，已降低引导强度')
            self.quality *= confidence
        report['tracks'] = len(names)
        if not pmx:
            self.span = _translation_scale(target, self.tracks, self.quality)
            if self.span is None:
                self.span = 5.
                if any(NAMES[s+'IK'] in names for s in 'LR'):
                    self.notes.append('足 IK 缺少可比位移，使用估算的虚拟骨架尺度')
        for s, cn in (('L', '左'), ('R', '右')):
            if not any(NAMES[s+role] in names for role in ('Arm', 'Fore', 'Hand', 'Shoulder')):
                self.notes.append(cn+'臂缺少 VMD 通道，已降低该侧参考权重')

    def _strength(self, bones, roles, legs):
        strength = {}
        for s, cn in (('L', '左'), ('R', '右')):
            for chain, controls in (('Arm', ('Arm','Fore','Hand','Shoulder')),
                                    ('Leg', ('Thigh','Shin','Foot','IK'))):
                gain = 1.
                if self.motion:
                    if not any(NAMES[s+r] in self.tracks for r in controls):
                        gain = .2
                    if chain == 'Leg' and s in legs and self.bones is None:
                        gain *= .7
                    if self.bones:
                        active = {roles[s+r] for r in controls[:3] if s+r in roles}
                        for b in bones:
                            if b.ik and active.intersection(b.ik[1]) and not (
                                    chain == 'Leg' and ((s in legs and b.name == NAMES[s+'IK'])
                                    or (b.name == NAMES[s+'ToeIK'] and b.ik[0] == roles.get(s+'Toe')))):
                                if not self.motion.enabled(b.name, self.times).any():
                                    continue
                                gain *= .25
                                self.notes.append(cn+('臂' if chain == 'Arm' else '腿')+'有非标准 IK，已降低参考权重')
                                break
                else:
                    gain = .85
                for part in controls[:3]:
                    strength[s+part] = gain
        return strength

    def poses(self):
        for profile in self.profiles:
            bones, roles, legs = None, None, ()
            if not self.motion:
                rest = _template(profile)
                points, frame = self.target.retarget(rest)
            else:
                if self.bones:
                    bones, roles = self.bones, self.roles
                else:
                    bones, roles = _virtual(_template(profile), self.motion, self.span)
                rest = {k: bones[i].point for k, i in roles.items()}
                points, frame, legs = _evaluate(bones, roles, self.tracks, self.motion,
                                                self.times, body_axes(rest))
                self.report['leg_ik'] = legs
            center = pelvis(points)
            local = frame.transpose(0, 2, 1)
            calibrated = {k: mul(local, p-center)/torso(rest)
                          for k, p in points.items() if k in MARKERS}
            yield calibrated, self._strength(bones, roles, legs)
