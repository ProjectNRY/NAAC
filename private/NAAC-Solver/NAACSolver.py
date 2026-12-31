# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""File-based motion analysis, independent of the animation editor."""
import argparse
import json
from pathlib import Path
import sys

# This entry also works with Python -I, without searching the working directory.
SOLVER_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(SOLVER_ROOT))
if not (SOLVER_ROOT / "naac_frames.py").is_file():
    # In the repository private/NAAC-Solver shares the plug-in's format reader.
    sys.path.append(str(SOLVER_ROOT.parent.parent / "live/nyirusu/naac"))
from naac_solver import __version__, PROTOCOL
from naac_solver.jobs import load, save


def inspect(request, output):
    import time
    import numpy as np
    from naac_solver.contact import BaselineCrossings, Detector, StaticNear, crossing_locations
    from naac_solver.kinematics import Sample
    from naac_solver.patches import PatchMap

    with np.load(request, allow_pickle=False) as z:
        d = Sample.__new__(Sample)
        d.x, d.f, d.weld, d.region = z['positions'], z['faces'], z['weld'], z['regions']
        objects, ids = z['objects'], z['triangle_ids']
        if (d.x.shape != (len(d.x), len(d.weld), 3) or len(d.x) not in (1, 2)
                or d.f.shape != (len(d.x), len(ids), 3) or d.region.shape != ids.shape
                or objects.shape != ids.shape):
            raise ValueError("单帧人体采样尺寸不匹配")
        detector = Detector(d.f[0], d.weld, d.region)
        result, hits = detector.scan(d.x[0], d.f[0], 0, objects, ids, with_hits=True)
        baseline = result['crossings']
        locations = crossing_locations(hits, d.region, z)
        if len(d.x) == 2:
            frame = int(z['frame'])
            initial = BaselineCrossings(d.f[0], hits, d.region)
            reference = StaticNear(d.f[0], hits)
            start = time.perf_counter()
            raw = detector.contacts(d.x[1], d.f[1])
            hits, muted, warnings, _ = initial.select(frame, d.f[1], raw)
            result = detector.summarize(hits, d.x[1], d.f[1], frame, objects, ids,
                                        time.perf_counter() - start, reference)
            result.update(baseline_muted=muted, self_warnings=warnings)
            d.scale = float(z['scale'])
            d.bones, d.aliases, d.parents = z['bones'], z['aliases'], z['parents']
            d.control_roles = z['control_roles']
            d.pose, d.basis = z['pose'], z['basis']
            d._map_controls()
            result['subframe'] = float(z['subframe'])
            result['patches'] = PatchMap(d).measure(1, hits, physical_hits=raw if muted else None)
            for patch in result['patches']:
                patch['frame'] = frame
    result['baseline_hits'] = baseline
    result['baseline_locations'] = locations
    result['folded'] = sum(row['static_near'] for row in result['rows'])
    save(output, result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version', action='version', version=__version__)
    p.add_argument('--protocol', type=int, choices=[PROTOCOL], default=PROTOCOL)
    commands = p.add_subparsers(dest='task', required=True)
    commands.add_parser('check', help='check package, shared library and ABI')
    skin = commands.add_parser('skin-check', help='compare CPU skinning with Blender samples')
    skin.add_argument('folder', type=Path)
    skin.add_argument('--candidate', type=Path, help='compare a second evaluated pass with the source')
    single = commands.add_parser('inspect', help='inspect F0 and optionally one more pose')
    single.add_argument('request', type=Path)
    single.add_argument('output', type=Path)
    scan = commands.add_parser('analyze', help='inspect a completed motion capture')
    scan.add_argument('folder', type=Path)
    scan.add_argument('--motion-start', type=int, default=0)
    scan.add_argument('--spacing', type=float, default=1.35)
    scan.add_argument('--threshold', type=float, default=0.)
    scan.add_argument('--workers', type=int)
    scan.add_argument('--priority', action=argparse.BooleanOptionalAction, default=None)
    scan.add_argument('--save-hits', action='store_true')
    for name in ('solve', 'report'):
        sub = commands.add_parser(name)
        sub.add_argument('folder', type=Path)
        sub.add_argument('--pass', dest='step', type=int, required=True)
        if name == 'solve':
            sub.add_argument('--stream', action='store_true')
    args = p.parse_args()
    from naac_solver.native import kernels
    lib = kernels()
    if args.task == 'check':
        print(json.dumps(dict(version=__version__, protocol=PROTOCOL, abi=lib.cc_version())))
        return
    if args.task == 'inspect':
        inspect(args.request, args.output)
        return
    folder = args.folder.resolve()
    if args.task == 'skin-check':
        from naac_solver.skin import compare
        print(json.dumps(compare(folder, args.candidate), allow_nan=False))
        return
    if args.task == 'analyze':
        from naac_solver.batch import analyze
        result = analyze(folder, args.motion_start, args.workers, save_hits=args.save_hits,
                         priority=args.priority, step_mm=args.spacing, threshold_cm2=args.threshold)
        print(json.dumps(result, allow_nan=False))
        return
    config = load(folder / 'Run.json')
    if config.get('protocol') != PROTOCOL or not 0 <= args.step <= config['iterations']:
        raise ValueError('任务协议或迭代轮次与 NAAC-Solver 不匹配')
    if args.task == 'solve':
        from naac_solver.worker import run
        run(folder, args.step, stream=args.stream)
    else:
        from naac_solver.review import publish
        def progress(phase, done, total):
            save(folder / 'Worker.json', dict(step=args.step, phase=phase, done=done, total=total))
        publish(folder, args.step, progress=progress)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding='utf-8', errors='replace')
    main()
