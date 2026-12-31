# Nyirusu Auto Anti Clipping

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/banner-light.svg" />
    <img src="./docs/assets/banner-light.svg" alt="NAAC — Automatic body anti-clipping for MMD in Blender" width="100%" />
  </picture>
</div>

English | [简体中文](README.zh-CN.md)

NAAC is a Blender add-on for automatically detecting and repairing body clipping on MMD characters.

> NAAC uses distance-based collision checks on the skinned meshes driven by MMD bones during animation playback, automatically deflecting colliding motions via keyframes while applying camera-priority guidance to preserve visual consistency—preventing body clipping while staying as faithful as possible to the original animation.
>
> Designed as an automated pre-pass before cloth simulation, NAAC operates only on the bare body mesh of MMD character models by default, ignoring existing clothing.


https://github.com/user-attachments/assets/57c088b5-9679-4872-bb88-3706d181d7bd

[Watch Demo Video](./demo/01.mp4)

<details>
<summary>Credits</summary>

- **Motion**: Dystopia (by Dystopia)
- **Character Model**: CyanFalse (by CyanFalse)
- **Anti-Clipping Solver**: ProjectNRY/NAAC (by CyanFalse)

</details>

## Build

### Prerequisites

- Python 3.11+
- CMake 3.21+

### Build Commands

Run from the repository root:

```shell
python tools/build.py
```

Build artifacts and checksum files are written to `dist/`.

To compile only the `NAAC-Solver` C++ native library directly with CMake, run inside `private/NAAC-Solver/`:

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --parallel
cmake --install build --config Release --prefix naac_solver
```

## Documentation

- [User Guide](docs/Usage.md)
- [Technical Reference](docs/Reference.md)
- [Validation Record](docs/Validation.md)
- [NAAC-Solver Guide](private/NAAC-Solver/README.md) & [File Protocol v3](private/NAAC-Solver/PROTOCOL.md)

## License

- Both the solver and the Blender add-on are open source, under different licenses:
- **NAAC-Plugin & build tools**: Licensed under [GPL-3.0-or-later](LICENSE) (see [NOTICE](NOTICE)).
- **NAAC-Solver** (including native libraries, Python solver, and report viewer): Licensed under [NGPLv3](private/NAAC-Solver/LICENSE).
    - **Without additional authorization, all works produced using this project must credit ProjectNRY/NAAC (or at least ProjectNRY/NAAC/NAAC-Solver); failure to do so constitutes a violation of the license.**
    - **Individuals may monetize output works under the license terms, but selling the software to enterprises or using it for enterprise commercial purposes requires separate authorization from the author.**
    - Forking and integration are permitted, provided that projects built on this project are open-sourced under NGPL or a more permissive open-source license.
    - Selling compiled builds in any form is prohibited. When developing products based on this project, do not reuse precompiled binaries—you must build from source.
- To request a GPL license, a more permissive license, or a commercial license for NAAC-Solver, please contact CyanFalse (chenyf#cyfan.top).

> NAAC-Solver (ProjectNRY/NAAC) by CyanFalse (ProjectNRY)
