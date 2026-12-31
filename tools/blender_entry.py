"""Blender discovers one top-level add-on. The API lives under live.nyirusu.naac."""
import importlib
from pathlib import Path
import sys

MODULE = "live.nyirusu.naac"
_implementation = None


def register():
    global _implementation
    root = Path(__file__).resolve().parent
    package = root.joinpath(*MODULE.split("."))
    # Use a short-lived import path and leave the two parent namespaces shared.
    sys.path.insert(0, str(root))
    try:
        importlib.invalidate_caches()
        module = importlib.import_module(MODULE)
    finally:
        sys.path.remove(str(root))
    if Path(module.__file__).resolve().parent != package:
        raise ImportError(f"{MODULE} is already loaded from another installation")
    module.register()
    _implementation = module


def unregister():
    global _implementation
    if _implementation is None:
        return
    _implementation.unregister()
    _implementation = None
    for name in tuple(sys.modules):
        if name == MODULE or name.startswith(MODULE + "."):
            del sys.modules[name]
    parent = sys.modules.get("live.nyirusu")
    if parent is not None and hasattr(parent, "naac"):
        del parent.naac
