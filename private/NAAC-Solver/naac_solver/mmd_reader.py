# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Read the skeletal subset of VMD and PMX without importing a scene or mesh."""
from dataclasses import dataclass
from pathlib import Path
import mmap
import re
import struct
import unicodedata

import numpy as np

from .kinematics import norm, unit, turn

# PMX/VMD's +Z points behind the body. Rotation axes are pseudovectors.
_TO_BODY = np.array([1., 1., -1.])


def key(name):
    name = unicodedata.normalize('NFKC', str(name)).strip()
    side = re.fullmatch(r'(.+)[_.-]([LR])', name, re.I)
    if side:
        name = side[1] if side[1].startswith(('左', '右')) else (
            ('左' if side[2].upper() == 'L' else '右') + side[1])
    return name.replace('ひじ', '肘').replace('ひざ', '膝').replace('捻', '捩').replace('ik', 'IK')


def _name(raw):
    return key(raw.split(b'\0', 1)[0].decode('cp932', errors='replace'))


class _Cursor:
    """Memory mapped input. Never size a buffer from an unchecked file count."""
    def __init__(self, data):
        self.data, self.pos = data, 0

    def skip(self, size):
        start = self.pos
        if size < 0 or size > len(self.data) - start:
            raise ValueError('数据长度超出文件范围')
        self.pos += size
        return start

    def read(self, size):
        start = self.skip(size)
        return self.data[start:self.pos]

    def byte(self):
        return self.data[self.skip(1)]

    def number(self, fmt):
        return struct.unpack_from('<' + fmt, self.data, self.skip(struct.calcsize('<' + fmt)))[0]

    def count(self, stride=1):
        n = self.number('I')
        if n > (len(self.data) - self.pos) // stride:
            raise ValueError('数据条目数超出文件范围')
        return n

    def xyz(self):
        v = np.asarray(struct.unpack_from('<3f', self.data, self.skip(12)))
        if not np.isfinite(v).all():
            raise ValueError('骨骼坐标无效')
        return v * _TO_BODY


def _parse(path, parser, kind):
    try:
        with Path(path).open('rb') as stream:
            with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                return parser(_Cursor(data))
    except (ValueError, OSError, OverflowError, struct.error) as exc:
        raise ValueError(f'无法读取原始 {kind}，{exc}') from exc


@dataclass
class Bone:
    name: str
    point: np.ndarray
    parent: int
    flags: int = 0
    inherit: int = -1
    factor: float = 0.
    axis: np.ndarray | None = None
    ik: tuple | None = None


def read_pmx(path):
    return _parse(path, _bones, 'PMX')


def _bones(c):
    if c.read(4) != b'PMX ' or round(c.number('f'), 3) not in (2., 2.1):
        raise ValueError('需要 PMX 2.0 或 2.1 文件')
    header = c.read(c.byte())
    if (len(header) < 8 or header[0] > 1 or header[1] > 4
            or any(v not in (1, 2, 4) for v in header[2:8])):
        raise ValueError('PMX 索引或编码无效')
    encoding = 'utf-8' if header[0] else 'utf-16-le'
    uv, vertex, texture, _, bone = header[1:6]
    index = {1: 'b', 2: 'h', 4: 'i'}[bone]

    def skip_text():
        c.skip(c.count())

    for _ in range(4):
        skip_text()
    # Skip deform records in place, including SDEF and PMX 2.1 QDEF.
    stride = 32 + 16 * uv
    sizes = (bone, 2*bone + 4, 4*bone + 16, 2*bone + 40, 4*bone + 16)
    for _ in range(c.count(stride + 6)):
        c.skip(stride)
        mode = c.byte()
        if mode >= len(sizes):
            raise ValueError('不支持的 PMX 蒙皮记录')
        c.skip(sizes[mode] + 4)
    c.skip(c.count(vertex) * vertex)
    for _ in range(c.count(4)):
        skip_text()
    for _ in range(c.count(83)):
        skip_text()
        skip_text()
        c.skip(65 + 2*texture + 1)
        c.skip(1 if c.byte() else texture)
        skip_text()
        c.skip(4)
    bones = []
    count = c.count(26)
    if not 0 < count <= 100000:
        raise ValueError('PMX 骨骼数无效')
    for _ in range(count):
        name = key(c.read(c.count()).decode(encoding, errors='replace'))
        skip_text()
        pos, parent = c.xyz(), c.number(index)
        c.skip(4)
        flags = c.number('H')
        b = Bone(name, pos, parent, flags)
        c.skip(bone if flags & 1 else 12)
        if flags & 0x0300:
            b.inherit, b.factor = c.number(index), c.number('f')
            if not np.isfinite(b.factor):
                raise ValueError('PMX 付与比例无效')
        if flags & 0x0400:
            b.axis = unit(c.xyz())
        if flags & 0x0800:
            c.skip(24)
        if flags & 0x2000:
            c.skip(4)
        if flags & 0x0020:
            target = c.number(index)
            c.skip(8)
            links = []
            for _ in range(c.count(bone+1)):
                links.append(c.number(index))
                if c.byte():
                    c.skip(24)
            b.ik = target, tuple(links)
        if any(v < -1 or v >= count for v in (parent, b.inherit)):
            raise ValueError('PMX 骨骼引用越界')
        bones.append(b)
    return bones


_FRAME = np.dtype([('name', 'S15'), ('t', '<u4'), ('p', '<f4', 3),
                   ('q', '<f4', 4), ('curve', 'u1', (16, 4))])


def _bezier(x, controls):
    """Invert each of the four independent VMD cubic curves in parallel."""
    a, b, c, d = np.moveaxis(np.minimum(controls, 127) / 127., 1, 0)
    linear = (a == b) & (c == d)
    if linear.all():
        return x[:, None]

    def cubic(t, u, v):
        return t*(3*(1-t)*((1-t)*u + t*v) + t*t)

    lo, hi = np.zeros_like(a), np.ones_like(a)
    for _ in range(16):
        mid = (lo + hi) * .5
        left = cubic(mid, a, c) < x[:, None]
        lo, hi = np.where(left, mid, lo), np.where(left, hi, mid)
    return np.where(linear, x[:, None], cubic((lo + hi)*.5, b, d))


def _interpolate(track, times):
    # The incoming key defines the curve. Hit exact keys without approximation.
    t = track['t']
    i = np.clip(np.searchsorted(t, times, side='right') - 1, 0, len(t)-1)
    j = np.minimum(i+1, len(t)-1)
    x = np.clip((times - t[i]) / np.maximum(t[j] - t[i], 1), 0., 1.)
    w = np.broadcast_to(x[:, None], (len(x), 4)).copy()
    inner = (x > 0.) & (x < 1.)
    if inner.any():
        w[inner] = _bezier(x[inner], track['curve'][j[inner], :4])
    p = track['p']
    loc = p[i] + (p[j] - p[i])*w[:, :3]
    q = track['q'].astype(float)
    q[norm(q) < 1.e-10] = (0., 0., 0., 1.)
    q = unit(q)
    a, b = q[i], q[j]
    dot = (a*b).sum(1, keepdims=True)
    b = np.where(dot < 0., -b, b)
    angle = np.arccos(np.minimum(1., abs(dot))) / np.pi
    f = w[:, 3:]
    # Sinc gives the small-angle limit without a separate linear branch.
    value = unit((1.-f)*np.sinc((1.-f)*angle)*a + f*np.sinc(f*angle)*b)
    xyz = value[:, :3] * -_TO_BODY
    vector = unit(xyz) * (2*np.arctan2(norm(xyz), value[:, 3]))[:, None]
    return loc * _TO_BODY, turn(vector)


class Motion:
    def __init__(self, path):
        self.tracks, self.switches = _parse(path, _motion, 'VMD')
        self.end = max(int(x['t'][-1]) for x in self.tracks.values())

    def sample(self, name, times):
        return _interpolate(self.tracks[name], times)

    def enabled(self, name, times):
        values = sorted(self.switches.get(name, {}).items())
        if not values:
            return np.ones(len(times), bool)
        frames, states = zip(*values)
        return np.array((True, *states))[np.searchsorted(frames, times, side='right')]


def _motion(c):
    header = c.read(30)
    if header.startswith(b'Vocaloid Motion Data 0002'):
        c.skip(20)
    elif header.startswith(b'Vocaloid Motion Data file'):
        c.skip(10)
    else:
        raise ValueError('不支持的 VMD 文件头')
    count = c.count(_FRAME.itemsize)
    if not count:
        raise ValueError('VMD 中没有骨骼动作')
    # Copy the key block once so the file can close before calibration starts.
    values = np.frombuffer(c.read(count*_FRAME.itemsize), _FRAME)
    if not (np.isfinite(values['q']).all() and np.isfinite(values['p']).all()):
        raise ValueError('VMD 关键帧坐标或旋转无效')
    names, indices = np.unique(values['name'], return_inverse=True)
    names, remap = np.unique([_name(s) for s in names], return_inverse=True)
    keys = remap.ravel()[indices.ravel()]
    order = np.lexsort((values['t'], keys))
    groups = np.split(order, np.flatnonzero(np.diff(keys[order]))+1)
    tracks = {}
    for name, rows in zip(names, groups):
        frames = values['t'][rows]
        tracks[str(name)] = values[rows[np.r_[frames[1:] != frames[:-1], True]]]
    switches = {}
    for size in (23, 61, 28, 9):  # morph, camera, light, self-shadow
        if c.pos == len(c.data):
            return tracks, switches
        c.skip(c.count(size)*size)
    if c.pos < len(c.data):
        for _ in range(c.count(9)):
            t = c.number('I')
            c.skip(1)
            for _ in range(c.count(21)):
                name = _name(c.read(20)[:15])
                switches.setdefault(name, {})[t] = bool(c.byte())
    return tracks, switches
