# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Compare evaluated poses against the original action in physical units."""
import numpy as np

from .kinematics import norm


def _angle_deg(a, b):
    """Remove scale and shear before measuring the relative turn for the log."""
    u, _, vt = np.linalg.svd(np.stack((a, b))[:, :3, :3])
    left, right = u @ vt
    r = left.T @ right
    skew = r - r.T
    sine = norm(skew[[2, 0, 1], [1, 2, 0]])
    return float(np.degrees(np.arctan2(sine, np.trace(r) - 1.)))


def _bone_drift(original, evaluated, scale, lengths, axes):
    # The origin and +Y tip measure head and tail. X and Z probes at the
    # same radius also catch roll about the bone and transverse scaling.
    delta = evaluated[:, :3, :] - original[:, :3, :]
    if axes is not None:
        # Local channels use armature units. Account for the rig's object
        # transform and rest orientation. World pose already includes both.
        delta = axes @ delta
    delta *= scale
    head = delta[:, :, 3]
    tips = head[:, :, None] + delta[:, :, :3] * lengths[:, None, None]
    return np.maximum(norm(head), np.linalg.norm(tips, axis=1).max(axis=1))


def check_protected_frames(base, data, first, last):
    """Return a compact warning for accepted drift. Always compare to pass zero."""
    from naac_frames import PROTECTED_MM, check_vertex_drift

    if (not np.isfinite(base.scale) or base.scale <= 0 or base.scale != data.scale
            or not all(np.array_equal(getattr(base, k), getattr(data, k))
                       for k in ('weld', 'parents', 'rest', 'roles', 'aliases', 'control_roles', 'weights'))):
        raise ValueError('骨架、权重、接缝或分区映射与原动作不一致')
    axes = base.world[:3, :3] @ base.rest[:, :3, :3]
    lengths = base.bone_lengths
    if lengths is not None and data.bone_lengths is not None and not np.array_equal(lengths, data.bone_lengths):
        raise ValueError('骨长与原动作不一致')
    if lengths is None:
        # Older v3 exports lack rest lengths. Use a 100 mm reference radius.
        lengths = 100. / (base.scale * np.maximum(norm(axes[:, :, 1]), 1.e-12))
    if lengths.shape != (len(base.bones),) or not np.isfinite(lengths).all() or (lengths <= 0).any():
        raise ValueError('无效的骨长数据')

    peaks = {}
    mesh_mm, mesh_frame, frames = 0., None, 0
    for t in (*range(first), *range(last + 1, data.n)):
        if not np.array_equal(base.f[t], data.f[t]):
            raise ValueError(f'区间外 F{t} 的三角面发生变化，已拒绝修正')
        vertex_mm = check_vertex_drift(base.x[t], data.x[t], t)
        if vertex_mm > mesh_mm:
            mesh_mm, mesh_frame = vertex_mm, t
        changed = vertex_mm > 0
        for key, label in (('basis', '局部变换'), ('pose', '世界姿态')):
            a, b = getattr(base, key)[t], getattr(data, key)[t]
            if (not np.isfinite(a).all() or not np.isfinite(b).all()
                    or not np.array_equal(a[:, 3, :], b[:, 3, :])):
                raise ValueError(f'区间外 F{t} 的骨骼{label}矩阵无效，已拒绝修正')
            ids = np.flatnonzero(np.any(a != b, axis=(1, 2)))
            if not len(ids):
                continue
            mm = _bone_drift(a[ids], b[ids], base.scale, lengths[ids],
                             axes[ids] if key == 'basis' else None)
            if not np.isfinite(mm).all():
                raise ValueError(f'区间外 F{t} 的骨骼{label}偏移无效，已拒绝修正')
            k = int(mm.argmax())
            if mm[k] > PROTECTED_MM:
                i = ids[k]
                angle = _angle_deg(a[i], b[i])
                raise ValueError(f'区间外 F{t} 骨骼 {base.bones[i]} 的{label}偏移 {mm[k]:.8g} mm，'
                                 f'超过 {PROTECTED_MM:g} mm（转角 {angle:.6g}°），已拒绝修正')
            changed = True
            for i, distance in zip(ids, mm):
                if (key, i) not in peaks or distance > peaks[key, i][0]:
                    peaks[key, i] = float(distance), t
        frames += int(changed)

    if not frames:
        return None
    bones = []
    for (key, i), (mm, t) in peaks.items():
        angle = _angle_deg(getattr(base, key)[t, i], getattr(data, key)[t, i])
        bones.append(dict(bone=str(base.bones[i]), space=key, frame=t, mm=mm, degrees=angle))
    bones.sort(key=lambda row: -row['mm'])
    peak = max(mesh_mm, bones[0]['mm'] if bones else 0.)
    message = f'{frames} 个保护帧有求值偏差，最大 {peak:.6g} mm，未超过 {PROTECTED_MM:g} mm'
    return dict(message=message, frames=frames, limit_mm=PROTECTED_MM, peak_mm=peak,
                mesh_mm=mesh_mm, mesh_frame=mesh_frame, bones=bones)
