"""Compile NAAC and assemble a complete, rebuildable Blender add-on ZIP."""
import argparse
import ast
from hashlib import sha256
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
MODULE = "live.nyirusu.naac"
ADDON = MODULE.replace(".", "_")
PACKAGE = ROOT.joinpath(*MODULE.split("."))
DIST = ROOT / "dist"
PLATFORMS = {"win32": ("windows-x64", "NAAC.dll"), "linux": ("linux-x64", "NAAC.so")}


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
    build = ROOT / "build" / target
    configure = [cmake, "-S", ROOT, "-B", build]
    if sys.platform == "win32":
        configure += ["-A", "x64"]
    else:
        configure.append("-DCMAKE_BUILD_TYPE=Release")
    subprocess.run(configure, check=True)
    subprocess.run([cmake, "--build", build, "--config", "Release", "--parallel"], check=True)
    subprocess.run([cmake, "--install", build, "--config", "Release", "--prefix", stage], check=True)


def sources():
    # Preserve the build tree inside the installed directory. Only public
    # source files and runtime assets are eligible, never local build outputs.
    paths = [ROOT / name for name in (
        "LICENSE", "NOTICE", "README.md", "CMakeLists.txt", "tools/build.py",
        "tools/blender_entry.py", "docs/Usage.md", "docs/Reference.md")]
    paths += sorted((ROOT / "native").glob("*.cpp"))
    paths += sorted(PACKAGE.glob("*.py"))
    paths += [PACKAGE / name for name in ("review.html", "review.css", "review.js", "video_export.js")]
    return [(path, path.relative_to(ROOT).as_posix()) for path in paths]


def metadata():
    tree = ast.parse((PACKAGE / "__init__.py").read_text(encoding="utf-8"))
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(
            isinstance(name, ast.Name) and name.id == "bl_info" for name in stmt.targets
        ):
            return ast.literal_eval(stmt.value)
    raise ValueError("No bl_info found")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Require the release tag to match bl_info")
    args = parser.parse_args()
    if sys.platform not in PLATFORMS or platform.machine().lower() not in ("amd64", "x86_64"):
        parser.error("Build natively on Windows x64 or Linux x86_64.")
    target, library = PLATFORMS[sys.platform]
    info = metadata()
    version = ".".join(map(str, info["version"]))
    if args.tag and args.tag != "v" + version:
        parser.error(f"Expected v{version}, got {args.tag}")
    DIST.mkdir(exist_ok=True)
    output = DIST / f"{info['name']}-{version}-{target}.zip"
    loader = (ROOT / "tools/blender_entry.py").read_text(encoding="utf-8")
    loader += f"\n\nbl_info = {info!r}\n\n"
    with tempfile.TemporaryDirectory(dir=DIST) as temp:
        stage = Path(temp) / "native"
        compile_library(target, stage)
        files = sources()
        files.append((stage / library, (PACKAGE / library).relative_to(ROOT).as_posix()))
        pending = Path(temp) / output.name
        with zipfile.ZipFile(pending, "w") as archive:
            # The explicit directory entry lets Blender replace the full previous package.
            archive.mkdir(ADDON + "/")
            archive.writestr(zipfile.ZipInfo(f"{ADDON}/__init__.py"), loader.encode("utf-8"),
                             compress_type=zipfile.ZIP_DEFLATED)
            for path, relative in files:
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"Expected a regular file: {path}")
                entry = zipfile.ZipInfo(f"{ADDON}/{relative}")
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED,
                                 compresslevel=9)
        pending.replace(output)
    digest = sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".zip.sha256").write_bytes(f"{digest}  {output.name}\n".encode("ascii"))
    print(output)


if __name__ == "__main__":
    main()
