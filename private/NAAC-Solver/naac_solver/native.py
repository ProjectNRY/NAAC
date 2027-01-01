# SPDX-License-Identifier: LicenseRef-NGPL-3.0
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
        raise RuntimeError("NAAC-Solver 支持 Windows x64 和 Linux x86_64")
    path = Path(__file__).resolve().with_name("NAACSolver" + extension)
    if not path.is_file():
        raise RuntimeError(f"缺少 {path.name}，请完整解压 NAAC-Solver 包")
    try:
        lib = ct.CDLL(str(path))
    except OSError as error:
        if getattr(error, "winerror", None) == 193 or "ELFCLASS" in str(error):
            raise RuntimeError(f"{path.name} 架构错误或文件损坏，请重新解压 NAAC-Solver 包") from error
        raise RuntimeError(f"无法加载 {path.name}，请检查文件和运行依赖。{error}") from error
    if not all(hasattr(lib, name) for name in
               ("cc_version", "cc_pairs", "cc_skin", "cc_patches", "cc_support", "cc_band", "cc_preview")):
        raise RuntimeError(f"{path.name} 缺少求解接口，请重新安装 NAAC-Solver 包")
    lib.cc_version.argtypes = []
    lib.cc_version.restype = ct.c_int
    if lib.cc_version() != 5:
        from . import __version__
        raise RuntimeError(f"{path.name} 与 NAAC-Solver {__version__} 不匹配")
    return lib
