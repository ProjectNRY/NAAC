# SPDX-License-Identifier: GPL-3.0-or-later
"""Find a completed NAAC report and package it without loading Blender."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


def latest_report(last, project, directory):
    if last and last.get('project') == project and last.get('phase') == '完成':
        folder = Path(last['output'])
        if (folder / 'Review.html').is_file():
            return folder

    # A sample export, a cancelled job or a restart can replace repair.last.
    if directory and directory.is_dir():
        for folder in sorted(directory.glob('Run_????????_??????_??????'), reverse=True):
            if folder.resolve() != folder or not (folder / 'Review.html').is_file():
                continue
            try:
                action = json.loads((folder / 'Action.json').read_text(encoding='utf8'))
            except (OSError, ValueError):
                continue
            if (isinstance(action, dict) and 'report_seconds' in action
                    and isinstance(action.get('project'), str) and Path(action['project']) == Path(project)):
                return folder
    raise ValueError('未找到当前工程已完成的报告，请检查报告目录或先运行「仅检测」')


def archive_path(folder):
    name = 'NAAC-Report-' + folder.name.removeprefix('Run_')
    target = folder.with_name(name + '.zip')
    index = 1
    while target.exists():
        index += 1
        target = folder.with_name(f'{name} ({index}).zip')
    return target


def _files(folder):
    # Don't follow links or directory junctions outside the run.
    with os.scandir(folder) as entries:
        for entry in entries:
            path = Path(entry.path)
            if entry.is_file(follow_symlinks=False):
                yield path
            elif entry.is_dir(follow_symlinks=False) and path.resolve() == path:
                yield from _files(path)


def write_archive(folder, target):
    # Publish only after the ZIP has been closed, outside the report tree.
    if folder.resolve() != folder or not (folder / 'Review.html').is_file():
        raise ValueError('报告目录已移动或不存在')
    with TemporaryDirectory(dir=folder.parent, prefix='.naac-export-') as temp:
        pending = Path(temp) / target.name
        with ZipFile(pending, 'w', ZIP_DEFLATED, compresslevel=1) as archive:
            for path in _files(folder):
                method = ZIP_STORED if path.suffix.lower() in {
                    '.webp', '.png', '.webm', '.mov', '.blend', '.npz'
                } else ZIP_DEFLATED
                archive.write(path, path.relative_to(folder), compress_type=method)
        if target.exists():
            raise FileExistsError(f'同名压缩包已存在，请重新导出：{target.name}')
        pending.rename(target)


if __name__ == '__main__':
    try:
        write_archive(Path(sys.argv[1]), Path(sys.argv[2]))
    except Exception as exc:
        sys.exit(str(exc)[:1000])
