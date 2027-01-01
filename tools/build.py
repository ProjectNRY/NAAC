"""Build NAAC-Plugin and NAAC-Solver for Windows x64 and Linux x86_64."""
import argparse
import ast
from contextlib import contextmanager
from hashlib import sha256
from importlib.util import find_spec
import os
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import sys
import time
import zipfile


@contextmanager
def staging(parent):
    """Create a staging directory with normal inherited permissions.

    tempfile.mkdtemp() applies a restricted DACL on Windows, and an atomic
    replace would carry that ACL onto the release archive.
    """
    path = parent / f".staging-{os.getpid()}-{secrets.token_hex(6)}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


ROOT = Path(__file__).resolve().parents[1]
MODULE = "live.nyirusu.naac"
ADDON = MODULE.replace(".", "_")
PACKAGE = ROOT.joinpath(*MODULE.split("."))
DIST = ROOT / "dist"
SOLVER = ROOT / "private" / "NAAC-Solver"
NATIVE = ROOT / "build" / "native"
PLATFORMS = {"win32": ("windows-x64", "NAACSolver.dll"), "linux": ("linux-x64", "NAACSolver.so")}


def cmake_path():
    found = shutil.which("cmake")
    if found:
        return found
    if sys.platform == "win32":
        vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        if vswhere.is_file():
            paths = subprocess.check_output([
                vswhere, "-latest", "-products", "*", "-utf8", "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "Microsoft.VisualStudio.Component.VC.CMake.Project", "-find",
                "Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe",
            ], encoding="utf-8").splitlines()
            if paths:
                return paths[0]
    raise SystemExit("Install CMake 3.21+ and a C++17 compiler.")


def compile_library(target, stage):
    cmake = cmake_path()
    build = ROOT / "build" / ("solver-" + target)
    configure = [cmake, "-S", SOLVER, "-B", build]
    if sys.platform == "win32":
        configure += ["-A", "x64"]
    else:
        configure.append("-DCMAKE_BUILD_TYPE=Release")
    subprocess.run(configure, check=True)
    subprocess.run([cmake, "--build", build, "--config", "Release", "--parallel"], check=True)
    subprocess.run([cmake, "--install", build, "--config", "Release", "--prefix", stage], check=True)


def addon_files():
    for name in ("LICENSE", "NOTICE", "README.md", "README.zh-CN.md",
                 "tools/build.py", "tools/blender_entry.py",
                 "docs/Usage.md", "docs/Usage.zh-CN.md",
                 "docs/Reference.md", "docs/Reference.zh-CN.md"):
        yield ROOT / name, name
    for path in sorted(PACKAGE.glob("*.py")):
        yield path, path.relative_to(ROOT).as_posix()


def solver_files(native):
    for name in ("LICENSE", "LICENSE.zh-CN", "NOTICE", "README.md", "README.zh-CN.md",
                 "CMakeLists.txt", "NAACSolver.py", "PROTOCOL.md", "PROTOCOL.zh-CN.md"):
        yield SOLVER / name, name
    yield PACKAGE / "naac_frames.py", "naac_frames.py"
    for name in ("LICENSE", "NOTICE"):
        yield ROOT / name, f"licenses/naac_frames/{name}"
    for profile in metadata(SOLVER / "naac_solver/reference_pose.py", "PROFILES"):
        name = f"naac_solver/calibration/Art_{profile}.npz"
        yield SOLVER / name, name
    for pattern in ("native/*.cpp", "naac_solver/*.py", "naac_solver/review.css",
                    "naac_solver/review.html", "naac_solver/review.js", "naac_solver/video_export.js"):
        for path in sorted(SOLVER.glob(pattern)):
            yield path, path.relative_to(SOLVER).as_posix()
    for _, name in PLATFORMS.values():
        yield native / name, f"naac_solver/{name}"
    for notice in sorted((native / "licenses").glob("*.txt")):
        yield notice, f"licenses/{notice.name}"


def compile_linux(zig, stage):
    zig = zig.resolve(strict=True)
    sources = sorted((SOLVER / "native").glob("*.cpp"))
    subprocess.run([zig, "c++", "-target", "x86_64-linux-gnu.2.31", "-O3", "-std=c++17",
                    "-fPIC", "-shared", "-pthread", "-g0", "-s", "-fvisibility=hidden", "-fvisibility-inlines-hidden",
                    "-ffp-contract=off", *sources, "-o", stage / PLATFORMS["linux"][1]], check=True)
    notices = stage / "licenses"
    notices.mkdir(exist_ok=True)
    for component in ("libcxx", "libcxxabi", "libunwind"):
        license_file, = (zig.parent / "lib" / component).glob("LICENSE*")
        shutil.copyfile(license_file, notices / f"{component}.txt")
    shutil.copyfile(zig.parent / "LICENSE", notices / "Zig.txt")


def windows_zig():
    executable = shutil.which("zig")
    if executable:
        return Path(executable)
    wheel = find_spec("ziglang")
    if wheel and wheel.origin:
        return Path(wheel.origin).with_name("zig.exe")


def package(output, prefix, files, loader=None):
    # ZipInfo defaults to 1980. An equal-size Python update would then match
    # the previous install's timestamp-based bytecode cache.
    built_at = time.localtime()[:6]
    with staging(DIST) as temp:
        pending = temp / output.name
        with zipfile.ZipFile(pending, "w") as archive:
            archive.mkdir(prefix + "/")
            if loader:
                archive.writestr(zipfile.ZipInfo(f"{prefix}/__init__.py", built_at), loader.encode("utf-8"),
                                 compress_type=zipfile.ZIP_DEFLATED)
            for path, relative in files:
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"Expected a regular file: {path}")
                entry = zipfile.ZipInfo(f"{prefix}/{relative}", built_at)
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED,
                                 compresslevel=9)
        pending.replace(output)
    digest = sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".zip.sha256").write_bytes(f"{digest}  {output.name}\n".encode("ascii"))
    print(output)


def metadata(path, key):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(
            isinstance(name, ast.Name) and name.id == key for name in stmt.targets
        ):
            return ast.literal_eval(stmt.value)
    raise ValueError(f"No {key} found in {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Require the release tag to match bl_info")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--addon-only", action="store_true", help="Package only NAAC-Plugin")
    mode.add_argument("--native-only", action="store_true", help="Compile the host library into build/native")
    mode.add_argument("--native-dir", type=Path, help="Package the DLL and SO from this directory without compiling")
    mode.add_argument("--linux-zig", type=Path, help="On Windows, also compile the Linux library using Zig")
    args = parser.parse_args()
    info = metadata(PACKAGE / "__init__.py", "bl_info")
    version = ".".join(map(str, info["version"]))
    if args.tag and args.tag != "v" + version:
        parser.error(f"Expected v{version}, got {args.tag}")
    if not args.addon_only and metadata(SOLVER / "naac_solver/__init__.py", "__version__") != version:
        parser.error("NAAC-Plugin and NAAC-Solver versions must match.")
    if args.native_only:
        if sys.platform not in PLATFORMS or platform.machine().lower() not in ("amd64", "x86_64"):
            parser.error("Build natively on Windows x64 or Linux x86_64.")
        compile_library(PLATFORMS[sys.platform][0], NATIVE)
        return
    DIST.mkdir(exist_ok=True)
    loader = (ROOT / "tools/blender_entry.py").read_text(encoding="utf-8")
    loader += f"\n\nbl_info = {info!r}\n\n"
    with staging(DIST) as temp:
        native = args.native_dir
        if not args.addon_only and native is None:
            if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
                parser.error("Build each platform with --native-only, then package both with --native-dir.")
            zig = args.linux_zig or windows_zig()
            if not zig or not zig.is_file():
                parser.error("Install ziglang==0.14.1, supply --linux-zig, or use --native-dir with both libraries.")
            native = temp
            compile_library(PLATFORMS["win32"][0], native)
            compile_linux(zig, native)
        if native:
            for _, name in PLATFORMS.values():
                if not (native / name).is_file():
                    parser.error(f"Missing {native / name}. NAAC-Solver requires both Windows and Linux libraries.")
            package(DIST / f"NAAC-Solver-{version}.zip", "NAACSolver", solver_files(native))
        package(DIST / f"{info['name']}-{version}.zip", ADDON, addon_files(), loader)


if __name__ == "__main__":
    main()
