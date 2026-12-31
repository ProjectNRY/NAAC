# NAAC-Solver 0.9.2

English | [简体中文](README.zh-CN.md)

Standalone CPU collision detector, motion solver, and offline report generator for Windows x64 and Linux x86_64. It accepts per-frame exported mesh, rig, and optional camera captures, and outputs contact records, action repair deltas, and interactive comparison reports.

## Building from Source

Run from `private/NAAC-Solver/` in the NAAC repository or from the extracted solver directory. Requires **CMake 3.21+** and a **C++17** compiler (MSVC x64 on Windows; GCC or Clang on Linux x86_64). Add `-A x64` to the first command on Windows:

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --parallel
cmake --install build --config Release --prefix naac_solver
```

To package both platform libraries into one cross-platform `NAAC-Solver` ZIP, run `python tools/build.py` from the NAAC repository root. On Windows, the Linux `.so` can also be cross-compiled with Zig 0.14.1 while preserving the bundled runtime licenses. Standard CPython, NumPy, and optional system FFmpeg are supplied by the runtime environment.

## Using with Blender (`NAAC-Plugin`)

Extract `NAAC-Solver-0.9.2.zip` to a dedicated directory while keeping the `NAACSolver` folder intact, then select `NAACSolver.py` in the matching version of NAAC-Plugin. If the solver is already located at `live_nyirusu_naac/NAACSolver/`, leave the solver path blank for automatic discovery. The solver runs on Blender's bundled Python and NumPy and automatically loads `NAACSolver.dll` (Windows) or `NAACSolver.so` (Linux).

## Standalone CLI

Requires 64-bit Python 3.11+ and NumPy (Blender is not required). Run from the extracted solver directory (use `python` instead of `python3` on Windows if needed):

```sh
python3 -I -B NAACSolver.py check
python3 -I -B NAACSolver.py analyze /path/to/Capture --motion-start 1
```

See [File Protocol v3](PROTOCOL.md) for all subcommands and data formats. Set the environment variable `NAAC_BVH_REBUILD=1` to force full BVH rebuilds on every evaluation for verification.

## License and Attribution

The NAAC-Solver launcher, Python implementation, C++ kernels, and report viewer are licensed under [NGPLv3](LICENSE) (see [Chinese translation](LICENSE.zh-CN) and [NOTICE](NOTICE)). Distributing the software or offering it as an online service requires making the complete corresponding source of that version publicly available free of charge. Reselling original builds is not permitted, and selling the software to enterprises or using it for enterprise commercial purposes requires separate authorization.

Individuals may monetize output works under the license terms. When publishing, sharing, or delivering outputs, retain the following attribution (along with any applicable derivative authors) in the work, description, credits, or accompanying documentation; no watermark or disclosure of creative project files is required:

> NAAC-Solver (ProjectNRY/NAAC) by CyanFalse (ProjectNRY)

The Blender add-on and the shared `naac_frames.py` file bundled with NAAC-Solver remain licensed under GPL-3.0-or-later; its license and notice reside at the repository root and in `licenses/naac_frames/` inside the solver ZIP. Third-party runtime libraries retain their respective licenses.
