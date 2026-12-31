"""Load only the packaged C++ kernels. Importing the add-on does not load the DLL."""
import ctypes as ct
from functools import cache
from pathlib import Path
import platform
import sys


@cache
def kernels():
    extension = {"win32": ".dll", "linux": ".so"}.get(sys.platform)
    if not extension or platform.machine().lower() not in ("amd64", "x86_64") or ct.sizeof(ct.c_void_p) != 8:
        raise RuntimeError("当前插件支持 Windows x64 和 Linux x86_64")
    path = Path(__file__).resolve().with_name("NAAC" + extension)
    try:
        lib = ct.CDLL(str(path))
    except OSError as error:
        raise RuntimeError(f"无法加载 {path.name}，请安装对应平台的完整插件包。{error}") from error
    if not all(hasattr(lib, name) for name in
               ("cc_version", "cc_pairs", "cc_patches", "cc_support", "cc_band", "cc_preview")):
        raise RuntimeError(f"{path.name} 缺少求解接口，请重新安装完整插件包")
    lib.cc_version.argtypes = []
    lib.cc_version.restype = ct.c_int
    if lib.cc_version() != 2:
        raise RuntimeError(f"{path.name} 与插件版本不匹配")
    return lib
