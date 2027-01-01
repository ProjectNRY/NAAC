# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""One immutable calibration per original action, computed before proposal one."""
from itertools import combinations
from time import perf_counter

import numpy as np

from .anatomy import CHAINS
from .jobs import load
from .kinematics import norm, unit
from .reference_pose import ANCHORS, PROFILES, Sources, Target


def _segments(p):
    """Region centre lines, in the source chest frame and in torso units."""
    segments = {'Torso': (np.zeros_like(p['Neck']), p['Neck'])}
    if 'Head' in p:
        # The head pivot is at the base of the skull.
        top = p['Head'] + (p['Head']-p['Neck'])*1.5
        segments['Head'] = (p['Neck'], top)
    for s in 'LR':
        for a, b in (('Arm','Fore'), ('Fore','Hand'), ('Thigh','Shin'), ('Shin','Foot'), ('Foot','Toe')):
            if s+a in p and s+b in p:
                segments[s+a] = p[s+a], p[s+b]
        if s+'Foot' in p and s+'Foot' not in segments:
            segments[s+'Foot'] = (p[s+'Foot'],)*2
        if s+'Hand' in p:
            wrist = p[s+'Hand']
            palm = [p[k] for k in (s+'Digit'+str(d)+'1' for d in range(1,5)) if k in p]
            end = np.mean(palm, axis=0) if palm else wrist
            segments[s+'Hand'] = wrist, end
    return segments


def _closest(x, a, b):
    axis = b-a
    f = ((x-a)*axis).sum(-1)/np.maximum((axis*axis).sum(-1), 1.e-10)
    return a+np.clip(f, 0., 1.)[:, None]*axis


def _relative(segments, p, pair):
    """A minus B. Compare a hand to the spine at its own height, not to the waist."""
    a, b = pair
    x0, x1 = segments[a]
    y0, y1 = segments[b]
    if b == 'Torso':
        x = (x0+x1)*.5
        chest = p.get('Chest', y0+(y1-y0)*.55)
        lower, upper = _closest(x, y0, chest), _closest(x, chest, y1)
        spine = np.where((norm(x-lower)<norm(x-upper))[:, None], lower, upper)
        return x-spine
    # Project the two centres onto their opposite segments. Separating crossed
    # forearms along their shared normal is preferable to following either arm.
    x = _closest((y0+y1)*.5, x0, x1)
    y = _closest((x0+x1)*.5, y0, y1)
    return (_closest(y, x0, x1) - _closest(x, y0, y1))


def _smooth(values, valid, fps):
    """Short, symmetric temporal vote. Never borrow from F0 or uncovered frames."""
    radius = min(len(values)-1, max(1, round(.075*fps)))
    w = valid.astype(float)[:, None, None]
    result = values*w
    total = w.copy()
    for k in range(1, radius+1):
        gain = .5*(1.-k/(radius+1))
        for dest, src in ((slice(k, None), slice(None, -k)), (slice(None, -k), slice(k, None))):
            result[dest] += gain*values[src]*w[src]
            total[dest] += gain*w[src]
    return result/np.maximum(total, 1.)


def _depth_bridge(depth, vote, quality, fps):
    """Resolve a short ambiguous pause between two reliable same-side poses.

    Never bridge an intentional front/back transition, a cut, or an uncovered
    interval. Both anchors must come from the original motion, outside F0.
    """
    t = np.arange(len(depth))
    valid = quality >= .5
    stable = valid & (abs(depth) >= .08) & (abs(vote) >= .55) & (depth*vote > 0.)
    anchor = stable | ~valid
    prev = np.maximum.accumulate(np.where(anchor, t, 0))
    nxt = np.minimum.accumulate(np.where(anchor, t, len(t)-1)[::-1])[::-1]
    span = nxt-prev
    ok = (valid & ~stable & stable[prev] & stable[nxt] & (span <= max(3, round(.65*fps)))
          & (vote[prev]*vote[nxt] > 0.) & (abs(vote) < .5) & (abs(depth) < .08))
    evidence = np.sign(vote[prev])*np.minimum(abs(vote[prev]), abs(vote[nxt]))
    return ok, evidence*(1.-.35*np.clip(span/max(1., .65*fps), 0., 1.))


def _calibrate(target, sources, progress):
    roles = pairs = None
    count = len(sources.profiles)
    n = target.base.n
    for index, (p, strength) in enumerate(sources.poses()):
        segments = _segments(p)
        if index == 0:
            roles = sorted(p)
            pairs = [(a, b) for a, b in combinations(sorted(segments), 2)
                     if CHAINS.get(a) != CHAINS.get(b)]
            points = np.zeros((n, len(roles), 3), np.float32)
            relative = np.zeros((n, len(pairs), 3), np.float32)
            votes = np.zeros_like(relative)
        # The templates share all MMD control anchors. Model-specific helper
        # nodes stay in the rest graphs and never enter the motion solver.
        for j, name in enumerate(roles):
            points[:, j] += p[name]/count
        for j, pair in enumerate(pairs):
            delta = _relative(segments, p, pair)
            relative[:, j] += delta/count
            gain = min(strength.get(k, 1.) for k in pair)
            votes[:, j] += np.clip(delta/.045, -1., 1.)*(gain/count)
        progress('原动作预热', index+3, count+3)

    # Keep each axis independent: seven votes for front must not be cancelled by
    # disagreement about left/right. A tie in all nearby frames has zero weight.
    consensus = _smooth(votes, sources.quality, target.base.fps)
    reach = np.clip(np.abs(relative), .025, .25)
    bridged = 0
    for i, (a, b) in enumerate(pairs):
        if b == 'Torso' and a.endswith(('Hand', 'Fore')):
            ok, inferred = _depth_bridge(relative[:, i, 2], consensus[:, i, 2],
                                         sources.quality, target.base.fps)
            consensus[ok, i, 2] = inferred[ok]
            reach[ok, i, 2] = .09
            bridged += int(ok.sum())
    sources.report['bridged_depths'] = bridged
    confidence = np.abs(consensus)*sources.quality[:, None, None]
    evidence = np.sign(consensus)*confidence*reach
    for i, pair in enumerate(pairs):
        if 'Torso' in pair:
            # The torso is wider than it is deep. Reduce lateral preference
            # close to its midline so that a near-side hand can stay in front.
            evidence[:, i, 0] *= .65
    weight = np.minimum(1., norm(evidence)/.075)*np.max(confidence, axis=2)
    # Reject very uncertain directions completely, keeping geometric tie-breaking.
    weight = np.clip((weight-.15)/.85, 0., 1.)
    local = unit(evidence)*weight[..., None]
    to_world = target.world.astype(np.float32)
    direction = np.einsum('tij,tkj->tki', to_world, local)
    points = (np.einsum('tij,tkj->tki', to_world, points)*target.size +
              target.center[:, None, :]).astype(np.float32)
    return dict(joints=np.asarray(roles), positions_mm=points, axes=to_world,
                pairs=np.asarray(pairs, dtype='U8').reshape(-1, 2),
                relative_mm=relative*target.size, confidence=confidence.astype(np.float32),
                direction=direction.astype(np.float32),
                budget_mm=np.float64(np.clip(.14*target.size, 2., 120.)))


def prepare(folder, base, source_hash, progress):
    """Publish only the numerical result, never source files or profile choices."""
    start = perf_counter()
    inputs = folder/'WarmupInput.json'
    options = load(inputs) if inputs.exists() else {}
    # Target calibration, source alignment, each profile, then freeze the result.
    auto = not options.get('pmx') and options.get('profile', 'AUTO') == 'AUTO'
    steps = 3 + (len(PROFILES) if auto else 1)
    progress('原动作预热', 0, steps)
    report = dict(notes=[])
    target = None
    if ANCHORS.issubset(base.tags):
        try:
            target = Target(base)
        except ValueError as exc:
            report['notes'].append(str(exc))
    else:
        report['notes'].append('目标骨架缺少肩臂、髋或颈部定位骨，无法建立稳定的原动作参考')
    if target is None:
        report.update(label='仅几何解算', count=0)
        data = dict(pairs=np.empty((0, 2), 'U8'), direction=np.empty((base.n, 0, 3), 'f4'),
                    budget_mm=np.float64(0.))
    else:
        progress('原动作预热', 1, steps)
        sources = Sources(target, options, report)
        progress('原动作预热', 2, steps)
        data = _calibrate(target, sources, progress)
    if any(not np.isfinite(v).all() for v in data.values() if v.dtype.kind == 'f'):
        raise ValueError('预热参考包含无效的骨骼位置，请检查原始动作和骨架')
    directory = folder/'0'
    pending = directory/'Reference.tmp'
    with pending.open('wb') as stream:
        np.savez(stream, version=1, source_hash=source_hash, **data)
    pending.replace(directory/'Reference.npz')
    report.update(seconds=round(perf_counter()-start, 4),
                  pairs=len(data['pairs']),
                  frames=int(np.count_nonzero(np.any(data['direction'], axis=(1, 2)))))
    progress('原动作预热', steps, steps)
    return report
