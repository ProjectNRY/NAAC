# Nyirusu Auto Anti Clipping

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/banner-zh-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/banner-zh-light.svg" />
    <img src="./docs/assets/banner-zh-light.svg" alt="NAAC — 自动检测与修复 MMD 角色身体穿模的 Blender 插件" width="100%" />
  </picture>
</div>

[English](README.md) | 简体中文

NAAC 是用于自动检测与修复 MMD 角色身体穿模的 Blender 插件。

> NAAC通过距离算法校验MMD骨骼对应的蒙皮在播放动画时是否穿模，并通过KFrame方式对部分动作进行自动避让，同时辅以摄像机优先方式来达到视觉效果一致，以实现模型在尽可能还原原来动作的情况下防止身体穿模。
>
> NAAC被设计用来作为布料解算的前置自动避让，所以默认只对MMD人物模型裸模进行计算，原先的衣物会被忽略。

https://github.com/user-attachments/assets/57c088b5-9679-4872-bb88-3706d181d7bd

[观看演示视频](./demo/01.mp4)

<details>
<summary>借物表</summary>

- **动作**：Dystopia（作者：Dystopia）
- **人物模型**：CyanFalse（作者：CyanFalse）
- **AntiClipping解算器**： ProjectNRY/NAAC（作者：CyanFalse）

</details>

## 编译与构建

### 环境要求

- Python 3.11 及以上版本
- CMake 3.21 及以上版本

### 构建命令

在仓库根目录执行以下命令：

```shell
python tools/build.py
```

产物与校验文件均输出至 `dist/`。

如需单独编译 `NAAC-Solver` 的 C++ 原生库，可在 `private/NAAC-Solver/` 目录中直接使用 CMake 构建：

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release --parallel
cmake --install build --config Release --prefix naac_solver
```

## 文档

- [使用说明](docs/Usage.zh-CN.md)
- [技术参考](docs/Reference.zh-CN.md)
- [验收记录](docs/Validation.zh-CN.md)
- [NAAC-Solver 说明](private/NAAC-Solver/README.zh-CN.md) 与 [文件接口协议 v3](private/NAAC-Solver/PROTOCOL.zh-CN.md)

## 许可协议

- 求解器与Blender插件均开源，但两者使用的开源协议并不相同：
- **NAAC-Plugin 与构建工具**：采用 [GPL-3.0-or-later](LICENSE) 许可协议，详见 [NOTICE](NOTICE)。
- **NAAC-Solver**（含原生库、Python 求解器与报告程序）：采用 [NGPLv3](private/NAAC-Solver/LICENSE) 许可协议。
    - **若没有额外授权，所有使用本项目产出的作品必须注明使用 ProjectNRY/NAAC（或至少ProjectNRY/NAAC/NAAC-Solver），否则将视为违反使用协议。**
    - **个人可按条款对输出作品收费，但向企业销售软件或将其用于企业商业用途均须另行取得作者授权。**
    - 项目允许分叉和应用，但基于本项目开发的项目必须开源并使用NGPL，或比NGPL更宽松的开源协议。
    - 不允许以任何方式出售编译后的产品。同时若开发基于本项目的产品，也请不要将编译后的产物使用，必须从源代码开始编译。
- 若需要寻求GPL、其他更宽松的协议或商业授权的NAAC-Solver，请联系CyanFalse(chenyf#cyfan.top)

> NAAC-Solver (ProjectNRY/NAAC) by CyanFalse (ProjectNRY)
