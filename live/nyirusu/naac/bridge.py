"""Run NAAC-Solver through its versioned file interface."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import time

import numpy as np

from . import ADDON_ID, bl_info

PROGRAM_NAME = 'NAACSolver.py'
PROTOCOL = 3
VERSION = '.'.join(map(str, bl_info['version']))


class SolverUnavailable(ValueError):
    pass


def executable():
    """Only explicit user preferences or a well-known install location."""
    try:
        import bpy
    except ImportError:
        addon = None
    else:
        addon = bpy.context.preferences.addons.get(ADDON_ID)
    location = getattr(getattr(addon, 'preferences', None), 'solver_path', '')
    root = Path(__file__).resolve().parents[3]
    candidates = [Path(location).expanduser()] if location else [
        root / 'NAACSolver' / PROGRAM_NAME,
        root / 'private' / 'NAAC-Solver' / PROGRAM_NAME,
        root.parent / 'NAACSolver' / PROGRAM_NAME]
    for path in candidates:
        if path.is_dir():
            path /= PROGRAM_NAME
        if path.is_absolute() and path.name == PROGRAM_NAME and path.is_file():
            return path.resolve()
    raise SolverUnavailable(f"请解压 NAAC-Solver {VERSION}，选择其中的 {PROGRAM_NAME}。仍可检查主体和导出采样。")


def python_path():
    if 'bpy' not in sys.modules:
        return Path(sys.executable)
    folder = Path(sys.prefix) / 'bin'
    for name in ('python.exe', f'python{sys.version_info.major}.{sys.version_info.minor}', 'python3'):
        if (folder / name).is_file():
            return folder / name
    raise SolverUnavailable('未找到 Blender 自带的 Python')


def check():
    program = executable()
    try:
        meta = json.loads(invoke(program, 'check'))
    except (OSError, ValueError, RuntimeError) as exc:
        raise SolverUnavailable(f"NAAC-Solver 不可用，{exc}") from exc
    if meta != dict(version=VERSION, protocol=PROTOCOL, abi=4):
        raise SolverUnavailable(f'请使用与插件匹配的 NAAC-Solver {VERSION}')
    return program


def save(path, data):
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf8")
    for attempt in range(12):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 11:
                raise
            time.sleep(.01)


def load(path, *, optional=False):
    for attempt in range(12):
        try:
            return json.loads(path.read_text(encoding="utf8"))
        except (FileNotFoundError, PermissionError):
            if optional:
                return None
            if attempt == 11:
                raise
            time.sleep(.01)


def command(program, *args):
    return [str(python_path()), "-I", "-B", str(program), "--protocol", str(PROTOCOL), *map(str, args)]


def invoke(program, *args):
    result = subprocess.run(command(program, *args), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail.splitlines()[-1] if detail else
                           f"求解器退出，返回码 {result.returncode}")
    return result.stdout


def start_job(program, work, step, *, report, stream):
    args = command(program, "report" if report else "solve", work, "--pass", step)
    if stream:
        args.append("--stream")
    with (work / "Worker.log").open("ab") as log:
        return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def surface_ids(mesh):
    """Map collision triangles to the evaluated F0 mesh, including n-gons."""
    return dict(objects=mesh.objects, triangle_ids=mesh.tri_ids, materials=mesh.materials,
                polygon_ids=np.concatenate([layout.polygons[ids]
                                            for _, layout, ids, _, _ in mesh.parts]))


def inspect(mesh, weld, *, current=None, program=None):
    """Transfer one reference mesh or a pair of poses in a single request."""
    program = program or executable()
    data = dict(positions=mesh.xyz[None], faces=mesh.faces[None], regions=mesh.regions,
                weld=weld, **surface_ids(mesh))
    if current is not None:
        frame, subframe, xyz, triangles, track = current
        data.update(positions=np.stack((mesh.xyz, xyz)), faces=np.stack((mesh.faces, triangles)),
                    frame=frame, subframe=subframe, scale=mesh.scale, bones=track.names,
                    aliases=track.aliases, control_roles=track.control_roles,
                    parents=track.parents, pose=track.pose, basis=track.basis)
    with tempfile.TemporaryDirectory(prefix="NAAC_Inspect_") as folder:
        request = Path(folder) / "Frame.npz"
        result = Path(folder) / "Frame.json"
        np.savez(request, **data)
        invoke(program, "inspect", request, result)
        return load(result)
