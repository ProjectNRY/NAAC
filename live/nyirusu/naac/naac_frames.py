# SPDX-License-Identifier: GPL-3.0-or-later
"""Lossless mesh capture format shared by Blender and the solver."""
import json
from threading import local

import numpy as np

FORMAT = 'character-collision-v3'
PROTECTED_MM = 1.0


def check_vertex_drift(original, evaluated, frame, *, vertex_label=None):
    """Bound each protected vertex's world-space displacement, already in mm."""
    if original.shape != evaluated.shape:
        raise ValueError(f'区间外 F{frame} 的主体顶点数量发生变化，已拒绝修正')
    if np.array_equal(original, evaluated) and np.isfinite(original).all():
        return 0.
    delta = evaluated - original
    squared = np.einsum('ij,ij->i', delta, delta)
    peak = float(np.sqrt(squared.max(initial=0.)))
    if not np.isfinite(peak):
        raise ValueError(f'区间外 F{frame} 的主体顶点坐标无效，已拒绝修正')
    if peak > PROTECTED_MM:
        index = int(squared.argmax())
        where = vertex_label(index) if vertex_label else f'主体顶点 {index}'
        raise ValueError(f'F{frame} 顶点偏移 {peak:.8g} mm，超过 {PROTECTED_MM:g} mm，'
                         f'已拒绝修正。位置为{where}')
    return peak


class FaceWriter:
    """Store F0 once. A row holds a byte offset and a count (-1 for a dense row)."""
    def __init__(self, folder, n, first, fixed):
        self.first = np.ascontiguousarray(first, dtype='<i4')
        self.fixed = fixed
        self.changed = 0
        np.save(folder/'Faces.npy', self.first[None], allow_pickle=False)
        self.ranges = self.delta = None
        if not fixed:
            self.ranges = np.lib.format.open_memmap(folder/'FaceRanges.npy', mode='w+',
                                                     dtype='<i8', shape=(n, 2))
            self.ranges[:] = 0
            self.delta = (folder/'FaceDeltas.bin').open('wb')

    def write(self, index, faces):
        if self.fixed:
            # The producer verified corner and material arrays before reusing F0.
            if faces is not self.first and not np.array_equal(faces, self.first):
                raise ValueError('三角面索引变化，请检查采样网格')
            return
        ids = np.flatnonzero(np.any(self.first != faces, axis=1))
        if not len(ids):
            return
        self.changed += 1
        offset = self.delta.tell()
        if 4 * len(ids) >= self.first.size:
            self.delta.write(np.ascontiguousarray(faces, dtype='<i4'))
            count = -1
        else:
            data = np.empty((len(ids), 4), dtype='<i4')
            data[:, 0], data[:, 1:] = ids, faces[ids]
            self.delta.write(data)
            count = len(ids)
        self.ranges[index] = (offset, count)

    def flush(self):
        if self.delta is not None and not self.delta.closed:
            self.delta.flush()

    def close(self):
        if self.delta is not None and not self.delta.closed:
            self.delta.close()
            self.ranges.flush()
            self.ranges = None


class DeltaFaces:
    """Reconstruct only the last requested frame per worker, never the full clip."""
    def __init__(self, folder, first, count):
        self.first = first
        self.ranges = np.load(folder/'FaceRanges.npy', mmap_mode='r', allow_pickle=False)
        self.delta = folder/'FaceDeltas.bin'
        self.shape = (count, *first.shape)
        self.cache = local()
        if self.ranges.shape != (count, 2) or self.ranges.dtype != np.dtype('<i8'):
            raise ValueError('面表索引尺寸错误')

    def __len__(self):
        return self.shape[0]

    def __getitem__(self, key):
        if isinstance(key, tuple):
            return self[key[0]][key[1:]]
        index = int(key)
        if index == getattr(self.cache, 'index', None):
            return self.cache.faces
        offset, count = map(int, self.ranges[index])
        if count == 0:
            return self.first
        if offset < 0 or count < -1 or count > len(self.first):
            raise ValueError('面表索引超出范围')
        size = self.first.size if count == -1 else count * 4
        with self.delta.open('rb') as stream:
            stream.seek(offset)
            raw = np.frombuffer(stream.read(size * 4), dtype='<i4')
        if len(raw) != size:
            raise ValueError('面表增量数据不完整')
        if count == -1:
            faces = raw.reshape(self.first.shape)
        else:
            changes = raw.reshape(-1, 4)
            if np.any(changes[:, 0] < 0) or np.any(changes[:, 0] >= len(self.first)):
                raise ValueError('面表增量三角形编号错误')
            faces = self.first.copy()
            faces[changes[:, 0]] = changes[:, 1:]
            faces.flags.writeable = False
        self.cache.faces = faces
        self.cache.index = index
        return faces


def load_capture(folder, *, prefix=False):
    meta = json.loads((folder/'Sample.json').read_text(encoding='utf8'))
    if meta.get('format') != FORMAT:
        raise ValueError('采样格式不匹配，请重新导出 v3 采样')
    states = ('running','complete') if prefix else ('complete',)
    if meta.get('status') not in states or meta.get('units') != 'mm':
        raise ValueError('需要有效的毫米制人体采样')
    xyz = np.load(folder/'Positions.npy', mmap_mode='r', allow_pickle=False)
    count = meta['end'] + 1
    if (meta['start'] != 0 or xyz.shape != (count, meta['vertices'], 3) or xyz.dtype != np.float64
            or (meta['status']=='complete' and meta['samples']!=count)):
        raise ValueError('顶点采样与帧范围不一致')
    tables = np.load(folder/'Faces.npy', mmap_mode='r', allow_pickle=False)
    if tables.shape != (1, meta['triangles'], 3) or tables.dtype != np.dtype('<i4'):
        raise ValueError('三角面表格式错误')
    if meta['face_format'] == 'constant':
        faces = np.broadcast_to(tables, (count, *tables.shape[1:]))
    elif meta['face_format'] == 'delta' and (folder/'FaceDeltas.bin').is_file():
        faces = DeltaFaces(folder, tables[0], count)
    else:
        raise ValueError('采样面表模式错误或缺少增量数据')
    return meta, xyz, faces
