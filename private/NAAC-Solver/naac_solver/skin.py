# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Measure a CPU skin estimate against Blender without changing either capture."""
import ctypes as ct
from time import perf_counter

import numpy as np
from .kinematics import Sample, norm
from .native import kernels


class Skin:
    def __init__(self, sample):
        with np.load(sample.src/'Weights.npz', allow_pickle=False) as z:
            self.limits = set(z['skin_limits'].tolist())
            deform = z['deform']
        weights = np.array(sample.weights, dtype=np.float64, copy=True)
        if (weights.shape != (sample.x.shape[1], len(sample.bones)) or
                deform.shape != (len(sample.bones),) or not np.isfinite(weights).all()
                or (weights < 0.).any()):
            raise ValueError('无效的蒙皮权重或骨骼映射')
        weights[:, ~deform.astype(bool)] = 0.
        self.vertices, self.bones = weights.shape
        rows, cols = np.nonzero(weights)
        if len(rows) > np.iinfo(np.int32).max:
            raise ValueError('蒙皮权重数量超出范围')
        counts = np.bincount(rows, minlength=self.vertices)
        self.unweighted = int(np.count_nonzero(counts == 0))
        self.offsets = np.r_[0, counts.cumsum()].astype(np.int32)
        self.joints = np.ascontiguousarray(cols, np.int32)
        self.weights = np.ascontiguousarray(weights[rows, cols])
        self.call = kernels().cc_skin
        self.call.argtypes = [ct.c_int]*3 + [ct.c_void_p]*6
        self.call.restype = ct.c_int

    def predict(self, points, transforms):
        xyz = np.ascontiguousarray(points, np.float64)
        matrix = np.ascontiguousarray(transforms, np.float64)
        if xyz.shape != (self.vertices, 3) or matrix.shape != (self.bones, 3, 4):
            raise ValueError('独立蒙皮输入尺寸不匹配')
        result = np.empty_like(xyz)
        arrays = xyz, matrix, self.offsets, self.joints, self.weights, result
        status = self.call(self.vertices, self.bones, len(self.weights), *(a.ctypes.data for a in arrays))
        if status:
            raise ValueError(f'独立蒙皮计算失败 ({status})')
        return result


def compare(folder, candidate=None):
    src = Sample(folder)
    dst = Sample(candidate) if candidate else src
    src.assert_same(dst)
    if (src.scale != dst.scale or not np.array_equal(src.weights, dst.weights)
            or not np.array_equal(src.rest, dst.rest) or not np.array_equal(src.parents, dst.parents)):
        raise ValueError('两次采样的骨架、权重或单位不同')
    skin = Skin(src)
    if candidate:
        skin.limits.update(Skin(dst).limits)
    peak, frame, vertex, squared, over, elapsed = -1., 0, 0, 0., 0, 0.
    inv = np.linalg.inv(src.pose[0]) if not candidate else None
    for t in range(dst.n):
        ref = t if candidate else 0
        start = perf_counter()
        transform = dst.pose[t] @ (np.linalg.inv(src.pose[t]) if candidate else inv)
        transform[:, :3, 3] *= src.scale
        estimate = skin.predict(src.x[ref], transform[:, :3])
        elapsed += perf_counter() - start
        error = norm(estimate - dst.x[t])
        k = int(error.argmax())
        if error[k] > peak:
            peak, frame, vertex = float(error[k]), t, k
        squared += float(error @ error)
        over += int(np.count_nonzero(error > .1))
    count = dst.n * skin.vertices
    return dict(mode='pass_delta' if candidate else 'reference_pose', frames=dst.n,
                vertices=skin.vertices, unweighted=skin.unweighted, limits=sorted(skin.limits),
                rms_mm=(squared/count)**.5, peak_mm=peak, peak_frame=frame, peak_vertex=vertex,
                over_0_1_mm=over, samples=count, prediction_ms_per_frame=elapsed*1000/dst.n)
