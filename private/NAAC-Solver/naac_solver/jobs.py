# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Atomic task files shared with the producer."""
import json
import time


def repair_bounds(config):
    """The frame count always covers the complete clip, including F0."""
    end = config['end']
    mode = config.get('range_mode')
    if mode not in ('FULL', 'CUSTOM'):
        raise ValueError('修正范围模式须为 FULL 或 CUSTOM')
    first, last = config.get('repair_start'), config.get('repair_end')
    if (any(type(i) is not int for i in (first, last, end)) or
            not 1 <= first <= last <= end):
        raise ValueError('修正范围须满足 1 ≤ 起始帧 ≤ 结束帧 ≤ 场景末帧')
    if mode == 'FULL' and (first, last) != (1, end):
        raise ValueError('完整动作与指定修正范围不一致')
    return first, last


def save(path,data):
    tmp=path.with_suffix('.new')
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf8')
    # Another process can be reading the old status on Windows.
    for attempt in range(12):
        try:
            tmp.replace(path)
            break
        except PermissionError:
            if attempt==11:
                # Missing one UI update must not invalidate a complete sample.
                if path.name=='Worker.json': return
                raise
            time.sleep(.01)


def load(path,*,optional=False):
    # Windows may briefly deny opens while atomic replacement is in progress.
    # Progress reads are advisory. A missed one is retried on the next tick.
    for attempt in range(12):
        try:
            return json.loads(path.read_text(encoding='utf8'))
        except (PermissionError,FileNotFoundError):
            if optional: return None
            if attempt==11: raise
            time.sleep(.01)
