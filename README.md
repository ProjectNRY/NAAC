# N-MMDAutoAntiClipping

Blender 的 MMD 人物自碰撞工具。按角色采样，在动作副本上迭代修正穿模，保留原动作，生成带红色高亮和左右回放的离线报告。

## 安装

1. 选择与机器匹配的插件 ZIP。Windows x64 使用 `windows-x64.zip`，Linux x86_64 使用 `linux-x64.zip`。
2. 在 Blender 4.3 或更新版本中，打开「偏好设置 → 插件 → 从磁盘安装」，选中完整 ZIP 并启用。
3. 将参考姿势放在 F0，切到物体模式并暂停播放。按 N 打开 **N-MMDAutoAntiClipping**，选择角色骨架，点击「检测并修复」。

[使用说明](docs/Usage.md) 和 [技术参考](docs/Reference.md)

## 构建

在仓库根目录或解压后的 `live_nyirusu_naac` 目录中，使用 Python 3.11+、CMake 3.21+ 和 C++17 编译器构建。

| 目标 | 工具链 | 命令 |
| --- | --- | --- |
| Windows x64 | Visual Studio 的 C++ x64 和 CMake 组件 | `py -3.13 tools/build.py` |
| Linux x86_64 | GCC 或 Clang，CMake | `python3 tools/build.py` |

脚本将四个 C++ 模块编译成一个动态库，随插件、对应源码和构建脚本一起放入 `dist/` 下的平台 ZIP，并生成 SHA-256 校验文件。GitHub Actions 在两个平台分别构建，版本标签 `vX.Y.Z` 与插件版本匹配时发布两个安装包。

## 许可

插件、C++ 求解器和报告代码统一采用 [GPL-3.0-or-later](LICENSE)。作者为 CyanFalse (ProjectNRY)，见 [NOTICE](NOTICE)。

我们希望再分发者优先链接原项目，避免直接转售未经改动的安装包。也欢迎在作品中提及本项目。这些是自愿倡议，不限制 GPL 授予的权利。
