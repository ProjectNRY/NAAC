# N-MMDAutoAntiClipping

Blender 的 MMD 人物自碰撞工具，Python 模块名为 `live.nyirusu.naac`。按角色采样，检查动作中的穿模，在动作副本上迭代修正。保留原动作，支持左右回放、红色高亮和离线报告。

## 安装

1. 在 Blender 4.3 或更新版本中，打开「偏好设置 → 插件 → 从磁盘安装」，选择 `N-MMDAutoAntiClipping-版本号.zip` 并启用。
2. 需要检测和修复时，另行解压 [NAAC-Solver](https://github.com/ProjectNRY/NAAC-Solver/releases) 的对应平台包，在插件偏好设置中选择 Windows 的 `NAAC-Solver.exe` 或 Linux 的 `NAAC-Solver`。
3. 把参考姿势放在 F0，切到物体模式并暂停播放。按 N 打开 **N-MMDAutoAntiClipping**，选择角色骨架，点击「检测并修复」。

[使用说明](docs/Usage.md) 和 [技术参考](docs/Reference.md)

## 构建

运行 `python tools/build.py`，安装包输出到 `dist/`。插件可独立构建。开发时可用 `git submodule update --init NAAC-Solver` 取回对应版本的求解器源码。推送与插件版本一致的 `vX.Y.Z` 标签时，GitHub Actions 构建并发布插件。

## 许可

插件采用 [GPL-3.0-or-later](LICENSE)，保留[原始署名](NOTICE)。独立的 NAAC-Solver 采用自己的许可证。
