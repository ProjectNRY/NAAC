# NAAC-Solver 0.9.7

[English](README.md) | 简体中文

NAAC-Solver 是独立运行的 CPU 碰撞检测、动作修复求解与离线报告程序，支持 Windows x64 与 Linux x86_64。它接收按帧导出的网格、骨架及可选相机数据，输出碰撞检测记录、骨骼修正量与离线交互式对比报告。

## 从源码编译

在 NAAC 仓库的 `private/NAAC-Solver/` 目录或求解器解压目录中执行以下命令。编译需要 **CMake 3.21 及以上版本**与 **C++17** 编译器（Windows 使用 MSVC x64，Linux x86_64 使用 GCC 或 Clang）。在 Windows 平台上，请在第一条命令中附加 `-A x64`：

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --parallel
cmake --install build --config Release --prefix naac_solver
```

如需将双平台原生库一同打包为跨平台的 `NAAC-Solver` 压缩包，请在 NAAC 仓库根目录运行 `python tools/build.py`。Linux 原生库亦可在 Windows 上通过 Zig 0.14.1 交叉编译，分发时请保留随包附带的运行库许可声明。标准 CPython、NumPy 以及可选的系统 FFmpeg 均由运行环境提供。

## 与 Blender（NAAC-Plugin）配合使用

将 `NAAC-Solver-0.9.7.zip` 解压至独立目录并保持完整的 `NAACSolver` 文件夹结构，随后在同版本的 NAAC-Plugin 中选择其中的 `NAACSolver.py`。若求解器已放置在 `live_nyirusu_naac/NAACSolver/` 目录中，保持路径留空即可自动识别。求解器使用 Blender 自带的 Python 与 NumPy 运行，并根据操作系统自动加载 `NAACSolver.dll`（Windows）或 `NAACSolver.so`（Linux）。

## 独立命令行运行

独立运行需准备 64 位 Python 3.11 及以上版本与 NumPy，无需启动 Blender。以下命令在求解器解压目录中执行（Windows 平台可将 `python3` 替换为 `python`）：

```sh
python3 -I -B NAACSolver.py check
python3 -I -B NAACSolver.py analyze /path/to/Capture --motion-start 1
```

完整子命令与文件格式请参阅 [文件接口协议 v3](PROTOCOL.zh-CN.md)。设置环境变量 `NAAC_BVH_REBUILD=1` 可强制每次检测均完整重建 BVH 空间树，以便复核结果。

## 许可协议与署名

NAAC-Solver 的启动脚本、Python 实现、C++ 原生内核与报告程序均采用 [NGPLv3](LICENSE) 许可协议，另附 [中文译本](LICENSE.zh-CN) 与 [署名声明](NOTICE)。按本许可分发软件或提供在线服务时，须免费公开对应版本的完整源码；禁止转售原版软件成品；向企业销售软件或用于企业商业用途均须另行取得作者授权。

个人可按许可条款对输出作品收费。发布、分享或交付由求解器生成的输出作品时，请在作品本体、简介、制作名单或随附说明中保留下方署名（如有衍生版作者亦须一并标注），无需添加水印或公开创作工程文件：

> NAAC-Solver (ProjectNRY/NAAC) by CyanFalse (ProjectNRY)

Blender 插件以及随求解器包分发的共享文件 `naac_frames.py` 保持 GPL-3.0-or-later 许可协议，其许可文本与声明位于源码仓库根目录及求解器 ZIP 内的 `licenses/naac_frames/` 目录。第三方运行库各自保留其原有许可。
