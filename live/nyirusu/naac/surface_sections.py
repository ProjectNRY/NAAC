# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-section coverage at F0. A cut through a triangle gives a line segment."""
import numpy as np


RINGS = 9
DIRECTIONS = 16
_MIN_DIRECTIONS = DIRECTIONS // 4
_BYTE_BITS = np.unpackbits(np.arange(256, dtype=np.uint8)[:, None], axis=1).sum(1, dtype=np.uint8)


def frame(axis, role):
    """Use identical planes and limits for section coverage and first-hit ranking."""
    start, end = axis
    length = np.linalg.norm(end - start)
    tangent = (end - start) / length
    u = np.cross(tangent, np.eye(3)[np.argmin(np.abs(tangent))])
    u /= np.linalg.norm(u)
    basis = np.column_stack((u, np.cross(tangent, u)))
    reach = length * (1.65 if role in ('Hip', 'Head') or role.endswith('Hand') else .85)
    return tangent * ((RINGS + 1) / length), basis, reach


def _angular_masks(a, b, reach):
    """Clip segments to the section disk and rasterize their short arcs into 16 bits."""
    delta = b - a
    norm2 = (delta * delta).sum(1)
    den = np.maximum(norm2, 1.e-20)
    mid = -(a * delta).sum(1) / den
    closest = a + mid[:, None] * delta
    square = (reach**2 - (closest * closest).sum(1)) / den
    radius = np.sqrt(np.maximum(square, 0.))
    low, high = np.maximum(0., mid - radius), np.minimum(1., mid + radius)
    # A segment through the axis has no well-defined angular extent.
    valid = ((norm2 > 1.e-20) & (high > low) &
             (np.abs(a[:, 0]*b[:, 1] - a[:, 1]*b[:, 0]) > 1.e-12))
    left = a + low[:, None] * delta
    right = a + high[:, None] * delta
    angle = np.arctan2(left[:, 1], left[:, 0])
    other = np.arctan2(right[:, 1], right[:, 0])
    sweep = (other - angle + np.pi) % (2*np.pi) - np.pi
    scale = DIRECTIONS / (2*np.pi)
    first = np.ceil((angle + np.minimum(sweep, 0.))*scale - 1.e-8).astype(np.int32)
    last = np.floor((angle + np.maximum(sweep, 0.))*scale + 1.e-8).astype(np.int32)
    bits = ((1 << np.maximum(last - first + 1, 0)) - 1) << (first % DIRECTIONS)
    bits[~valid] = 0
    return (bits | (bits >> DIRECTIONS)).astype(np.uint16)


class Sections:
    """Keep only the faces crossing a sampled plane. No BVH is needed for coverage."""
    def __init__(self, xyz, triangles, faces, axis, role):
        self.pool = faces
        normal, basis, reach = frame(axis, role)
        corners = triangles[faces]
        heights = (xyz[corners] - axis[0]) @ normal
        # Use half-open intervals so an edge lying on a plane is counted once.
        first = np.ceil(heights.min(1).clip(1, RINGS + 1)).astype(np.int32)
        stop = np.ceil(heights.max(1).clip(1, RINGS + 1)).astype(np.int32)
        counts = stop - first
        source = np.repeat(np.arange(len(faces)), counts)
        plane = np.arange(len(source)) + np.repeat(stop - np.cumsum(counts), counts)
        h = heights[source]
        lo, hi = h.argmin(1), h.argmax(1)
        mid = 3 - lo - hi
        row = np.arange(len(source))
        lower = plane < h[row, mid]
        tri = corners[source]

        def intersect(i, j):
            t = (plane - h[row, i]) / (h[row, j] - h[row, i])
            p, q = xyz[tri[row, i]], xyz[tri[row, j]]
            return (p - axis[0] + t[:, None] * (q-p)) @ basis

        a = intersect(lo, hi)
        b = intersect(np.where(lower, lo, mid), np.where(lower, mid, hi))
        bits = _angular_masks(a, b, reach)
        valid = bits != 0
        self.faces = faces[source[valid]]
        self.rings = plane[valid] - 1
        self.bits = bits[valid]

    def by_island(self, owners, count):
        masks = np.zeros((count, RINGS), dtype=np.uint16)
        owner = owners[self.faces]
        valid = owner >= 0
        np.bitwise_or.at(masks, (owner[valid], self.rings[valid]), self.bits[valid])
        return masks

    def selected(self, keep):
        masks = np.zeros(RINGS, dtype=np.uint16)
        valid = keep[self.faces]
        np.bitwise_or.at(masks, self.rings[valid], self.bits[valid])
        return masks


def direction_counts(masks):
    return _BYTE_BITS[masks & 255] + _BYTE_BITS[masks >> 8]


def covered(counts):
    return counts >= _MIN_DIRECTIONS


def sufficient(counts):
    support = covered(counts)
    return ((support.sum(axis=-1) >= 5) & support[..., 3:6].any(axis=-1)
            & (counts.sum(axis=-1) >= RINGS * DIRECTIONS * .28))
