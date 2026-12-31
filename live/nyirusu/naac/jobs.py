"""Atomic status files and the background job launcher for Blender."""
import json
from pathlib import Path
import subprocess
import sys
import time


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


def python_path():
    """Use Blender's own Python and NumPy, including versioned Linux installs."""
    folder = Path(sys.prefix) / "bin"
    names = ("python.exe",) if sys.platform == "win32" else (
        f"python{sys.version_info.major}.{sys.version_info.minor}", "python3", "python")
    for name in names:
        path = folder / name
        if path.is_file():
            return path
    raise RuntimeError(f"未找到 Blender 自带的 Python（{folder}）")


def start_job(work, step, *, report, stream):
    # An isolated Python process keeps the UI responsive and can be cancelled
    # even while a native call is running. Blender RNA stays in the main process.
    script = Path(__file__).resolve().with_name("background.py")
    args = [str(python_path()), "-I", "-B", "-u", str(script),
            "report" if report else "solve", str(work), str(step)]
    if stream:
        args.append("--stream")
    with (work / "Worker.log").open("ab") as log:
        return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
