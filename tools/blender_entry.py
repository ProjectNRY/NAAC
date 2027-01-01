"""Blender discovers one top-level add-on. The API lives under live.nyirusu.naac."""
import importlib
from pathlib import Path
import sys

MODULE = "live.nyirusu.naac"
_ROOT = Path(__file__).resolve().parent
_PACKAGE = _ROOT.joinpath(*MODULE.split("."))
# importlib.reload() reuses this dictionary. Keep the registered classes'
# owner until Blender calls unregister(), even after an entry-only reload.
_implementation = globals().get("_implementation")


def _require_local(module):
    path = getattr(module, "__file__", None)
    if not path or not Path(path).resolve().is_relative_to(_PACKAGE):
        raise ImportError(f"NAAC 存在重复安装，当前模块来自 {path}，预期目录为 {_PACKAGE}。请保留一份并重启 Blender。")


def _clear_modules():
    # Blender can reload just the entry point. Finder invalidation alone
    # doesn't evict a previous implementation or its cached submodules.
    cached = {name: mod for name, mod in tuple(sys.modules.items())
              if name == MODULE or name.startswith(MODULE + ".")}
    for mod in cached.values():
        if mod is not None:
            _require_local(mod)
    parent = sys.modules.get("live.nyirusu")
    linked = getattr(parent, "naac", None)
    if linked is not None:
        _require_local(linked)
    panel = getattr(cached.get(MODULE) or linked, "LIVE_NYIRUSU_NAAC_PT_body", None)
    if getattr(panel, "is_registered", False):
        raise RuntimeError("NAAC 上一次加载的面板仍在运行，请完全退出并重启 Blender。")
    if linked is not None:
        del parent.naac
    for name in cached:
        sys.modules.pop(name, None)


def register():
    global _implementation
    _clear_modules()
    # Use a short-lived import path and leave the two parent namespaces shared.
    sys.path.insert(0, str(_ROOT))
    try:
        importlib.invalidate_caches()
        module = importlib.import_module(MODULE)
    finally:
        sys.path.remove(str(_ROOT))
    _require_local(module)
    # tools/build.py appends the same bl_info that Blender reads for Preferences.
    expected = ".".join(map(str, bl_info["version"]))
    if module.bl_info["version"] != bl_info["version"] or module.bridge.VERSION != expected:
        _clear_modules()
        raise ImportError(f"NAAC {expected} 的安装文件版本不一致。请卸载后重启 Blender，并重新安装完整插件。")
    module.register()
    _implementation = module


def unregister():
    global _implementation
    if _implementation is None:
        return
    _implementation.unregister()
    _implementation = None
    _clear_modules()
