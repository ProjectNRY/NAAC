"""File interface for independent protocol v1 solvers. No native code is loaded."""
from pathlib import Path
import json
import os
import subprocess
import tempfile
import time

import numpy as np

from . import ADDON_ID


PROGRAM_NAME = "NAAC-Solver.exe" if os.name == "nt" else "NAAC-Solver"


def executable():
    """An executable must come from user preferences, never from a .blend file."""
    try:
        import bpy
    except ImportError:
        addon = None
    else:
        addon = bpy.context.preferences.addons.get(ADDON_ID)
    location = getattr(getattr(addon, "preferences", None), "solver_path", "")
    bundled = Path(__file__).resolve().parents[3]
    if location:
        candidates = [Path(location).expanduser()]
    else:
        candidates = [bundled / name / PROGRAM_NAME for name in ("NAAC-Solver", "NAACSolver")]
        if os.environ.get("NAAC_SOLVER"):
            candidates.append(Path(os.environ["NAAC_SOLVER"]).expanduser())
        if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
            candidates.append(Path(os.environ["LOCALAPPDATA"]) / "ProjectNRY" /
                              "NAAC-Solver" / PROGRAM_NAME)
        elif os.name == "posix":
            candidates.extend([Path.home() / ".local/opt/NAAC-Solver" / PROGRAM_NAME,
                               Path("/opt/NAAC-Solver") / PROGRAM_NAME])
    for path in candidates:
        if path.is_absolute() and (os.name != "nt" or path.suffix.lower() == ".exe") and path.is_file():
            if os.name == "posix" and not os.access(path, os.X_OK):
                raise ValueError(f"求解器缺少执行权限，请检查 {path}")
            return path.resolve()
    raise ValueError(f"请在插件偏好设置中选择 {PROGRAM_NAME}")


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
    return [str(program), "--protocol", "1", *map(str, args)]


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


def inspect(mesh, weld, *, current=None, program=None, cache=None):
    """Transfer one reference mesh or a pair of poses in a single request."""
    program = program or executable()
    data = dict(positions=mesh.xyz[None], faces=mesh.faces[None], regions=mesh.regions,
                weld=weld, objects=mesh.objects, triangle_ids=mesh.tri_ids)
    if current is not None:
        frame, subframe, xyz, triangles, track = current
        data.update(positions=np.stack((mesh.xyz, xyz)), faces=np.stack((mesh.faces, triangles)),
                    frame=frame, subframe=subframe, scale=mesh.scale, bones=track.names,
                    aliases=track.aliases, parents=track.parents, pose=track.pose, basis=track.basis)
    elif cache and all(np.array_equal(value, cache["input"][key]) for key, value in data.items()):
        return cache["result"]
    with tempfile.TemporaryDirectory(prefix="NAAC_Inspect_") as folder:
        request = Path(folder) / "Frame.npz"
        result = Path(folder) / "Frame.json"
        np.savez(request, **data)
        invoke(program, "inspect", request, result)
        value = load(result)
    if current is None and cache is not None:
        cache.update(input={key: v.copy() for key, v in data.items()}, result=value)
    return value
