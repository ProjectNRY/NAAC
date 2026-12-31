# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Read a completed capture. Keep capture and verification times separate."""
import csv
import json
import os
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import CREDIT
from .contact import Detector


def _save(path, header, rows):
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        table = csv.writer(f)
        table.writerow(header.split('|'))
        table.writerows(rows)


def _segments(rows):
    pairs = defaultdict(list)
    for item in rows:
        pairs[item['pair']].append(item)
    segments = []
    for rows in pairs.values():
        start = 0
        for i in range(1, len(rows)+1):
            if i < len(rows) and rows[i]['frame'] == rows[i-1]['frame'] + 1:
                continue
            part = rows[start:i]
            peak = min(part, key=lambda r: (r['distance'], -r['length'], -r['crossings']))
            segments.append([peak['name'], peak['grade'], part[0]['frame'], part[-1]['frame'],
                             len(part), peak['frame'], round(peak['distance'], 6),
                             sum(r['crossings'] > 0 for r in part),
                             sum(r['distance'] < 2. for r in part), peak['pair']])
            start = i
    return sorted(segments, key=lambda row: (row[2], row[0]))

def analyze(directory, motion_start=0, workers=None, *, save_hits=False, priority=None,
            step_mm=1.35, threshold_cm2=0.):
    src = Path(directory)
    from naac_frames import load_capture
    meta, xyz, faces = load_capture(src)
    with np.load(src/'Surface.npz', allow_pickle=False) as sel:
        weld, regions = sel['weld'], sel['regions']
        objects, ids = sel['objects'], sel['triangle_ids']
    total = meta['samples']
    has_pose = total > 1
    if priority is None:
        priority = has_pose and 0<=motion_start<total
    if priority and not has_pose:
        raise ValueError('关节分析需要多帧采样')
    if priority:
        with np.load(src/'Weights.npz',allow_pickle=False) as weights:
            if 'control_roles' not in weights:
                raise ValueError('采样缺少 MMD 控制骨数据，请重新导出')
    save_hits = save_hits or priority
    if xyz.shape != (total, len(weld), 3) or faces.shape != (total, len(regions), 3):
        raise ValueError('采样尺寸与索引不符')
    t0 = time.perf_counter()
    det = Detector(faces[0], weld, regions)
    if save_hits:
        (src/'Hits').mkdir(exist_ok=True)
    def one(i):
        path = src/'Hits'/f'{i:06}.npy' if save_hits else None
        return det.scan(xyz[i], faces[i], i, objects, ids, save_hits=path)
    with ThreadPoolExecutor(max_workers=min(total, workers or min(6, os.cpu_count() or 1))) as pool:
        frames = list(pool.map(one, range(total)))
    duration = time.perf_counter() - t0
    rows = [r for fr in frames for r in fr['rows']]
    out = src/'Recheck'
    out.mkdir(exist_ok=True)
    _save(out/'Frames.csv', '帧|相交面对|不足2mm的非相交部位组|检测秒',
          ((fr['frame'], fr['crossings'], fr['near_pairs'], round(fr['seconds'], 6)) for fr in frames))
    _save(out/'Contacts.csv', '帧|部位|等级|最小距离mm|相交面对|不足2mm非相交面对|交线合长mm|对象A|求值三角面A|对象B|求值三角面B|Xmm|Ymm|Zmm|代码',
          ((r['frame'], r['name'], r['grade'], round(r['distance'], 6), r['crossings'], r['near'],
            round(r['length'], 6), r['object_a'], r['triangle_a'], r['object_b'], r['triangle_b'],
            *(round(n, 6) for n in r['midpoint']), r['pair']) for r in rows))
    title = '部位|最高级别|起帧|末帧|帧数|代表帧|最小距离mm|相交帧数|不足2mm帧数含相交|代码'
    for before, filename in [(True, 'Transition.csv'), (False, 'Intervals.csv')]:
        part = [r for r in rows if (r['frame'] < motion_start) == before and r['distance'] < 2.]
        _save(out/filename, title, _segments(part))
    report = dict(source=meta['source'], frames=total, sampling_seconds=meta['seconds'],
                  detection_seconds=duration, frames_with_crossing=sum(f['crossings'] > 0 for f in frames),
                  total_triangle_pairs=sum(f['crossings'] for f in frames), baseline=frames[0])
    if priority:
        from .priority import measure_capture
        report['area'] = measure_capture(src, motion_start, workers=workers,
                                         step_mm=step_mm, threshold_cm2=threshold_cm2)
    (out/'Metrics.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    (out/'Credits.txt').write_text(CREDIT + '\n', encoding='utf8')
    return report
