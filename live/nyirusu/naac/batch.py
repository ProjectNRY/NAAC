"""Compatibility entry point for offline capture analysis."""
import json
from pathlib import Path

from .bridge import executable, invoke


def analyze(directory, motion_start=0, workers=None, *, save_hits=False, priority=None,
            step_mm=1.35, threshold_cm2=0.):
    args = ["analyze", Path(directory).resolve(), "--motion-start", motion_start,
            "--spacing", step_mm, "--threshold", threshold_cm2]
    if workers is not None:
        args.extend(["--workers", workers])
    if save_hits:
        args.append("--save-hits")
    if priority is not None:
        args.append("--priority" if priority else "--no-priority")
    return json.loads(invoke(executable(), *args))
