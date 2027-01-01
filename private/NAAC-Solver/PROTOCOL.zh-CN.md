# NAAC-Solver 文件接口协议 v3

[English](PROTOCOL.md) | 简体中文

## 命令行调用规范

```sh
python -I -B NAACSolver.py --protocol 3 <命令>
```

每个任务使用独立的工作目录，路径可包含空格及 Unicode 字符。所有输入文件均仅采用 UTF-8 编码的 JSON 以及数值或文本类型的 NumPy 数组，禁用 pickle 反序列化（`allow_pickle=False`）。命令执行失败时返回非零退出码。工作进程仅通过磁盘文件交换数据，不直接访问 Blender 内部数据块。

### 子命令

- **`check`**：以 JSON 格式输出程序版本、文件协议版本及原生动态库 ABI 版本（0.9.7 使用协议 `3` 与 ABI `5`）。
- **`skin-check <采样目录> [--candidate <候选采样目录>]`**：将 CPU 线性蒙皮估算结果与 Blender 实际求值网格进行对照。默认从 F0 推算全部帧；指定 `--candidate` 时，则由原动作各帧推算同帧的候选网格。输出均方根误差与峰值误差（毫米）、未绑定顶点数、形变限制及单帧估算耗时。该命令为只读评估工具。
- **`inspect <Frame.npz> <Frame.json>`**：读取 F0 及可选的当前姿态，将相交面与近距分组写入 `Frame.json`。必须提供 `positions`、`faces`、`weld`、`regions`、`objects` 与 `triangle_ids`；双帧检查时还须提供 `frame`、`subframe`、`scale`、`bones`、`aliases`、`control_roles`、`parents`、`pose` 与 `basis`。
- **`analyze <采样目录> [--motion-start 1]`**：针对已完成的采样目录生成 `Recheck/` 复查表格。可选参数包括 `--save-hits`、`--spacing 1.35`、`--threshold 0`、`--workers 6`，无骨架数据时可附加 `--no-priority`。
- **`solve <任务目录> --pass <N> [--stream]`**：检测 `<任务目录>/<N>` 中的采样数据，并依据 `Run.json` 生成下一轮修正量。调用方需将修正量应用至原动作的新副本，并将重新求值得到的采样数据写入 `<任务目录>/<N+1>`，依次递增轮次 `<N>`，直至 `Metrics.json` 中的 `next` 字段为 `false`。
- **`report <任务目录> --pass <N>`**：为最后一轮完成全段复查的第 `N` 轮生成离线报告。默认使用 CPU 软件预览渲染回放画面，也可直接复用已生成的 `Camera.json` 与 `Frames/`。

报告目录保存独立的 `Frames/` 帧图和完整视频，VP8 WebP 对应 `Playback.webm`，PNG 对应 `Playback.mov`。`Action.json` 的 `playback` 中，`frame_dir` 和 `video` 记录相对报告目录的路径，`columns` 记录画面列数（1 或 2）。`Review.html` 在本地加载 `ReviewData.js` 及 `Overlays/` 中的分段矢量标记。重复导出时可以生成不同名称的子目录。分享交互报告时请保留完整目录。

## 采样数据格式（v3）

所有空间坐标均以世界空间毫米（mm）为单位；帧索引从 0 开始，且始终包含参考姿态帧 F0。下表中 `T`、`V`、`F`、`B` 分别表示总帧数、顶点数、三角面数与骨骼数。

| 文件 | 内容说明 |
| --- | --- |
| `Sample.json` | 采样元数据，`format` 固定为 `"character-collision-v3"`，记录 `status`、`units`（`mm`）、`samples`、`fps`、`seconds` 与 `timings` |
| `Positions.npy` | `float64 [T, V, 3]`，逐帧顶点世界坐标 |
| `Faces.npy` | `int32 [1, F, 3]`，F0 参考帧的三角面表 |
| `FaceRanges.npy` | `int64 [T, 2]`，每帧记录 `[字节偏移, 记录数]` |
| `FaceDeltas.bin` | 按字节偏移读取小端序 `int32` 数据：记录数为正时，每条记录包含 `[面编号, v0, v1, v2]`；为 `0` 时沿用 F0 面表；为 `-1` 时读取完整的 `F × 3` 面表 |
| `Surface.npz` | `weld [V]`，以及 `regions`、`objects`、`triangle_ids`、`materials` 和可选的 F0 求值网格面号 `polygon_ids`，后五项形状均为 `[F]` |
| `Weights.npz` | `weights [V, B]`、`bones`、`aliases`、`roles`、`control_roles`、`deform`、`parents [B]`、`rest [B, 4, 4]`、`world [4, 4]`、`scale`、`skin_limits`，以及可选的静置骨长 `bone_lengths [B]`（骨架空间单位） |
| `Pose.npz` | `pose` 与 `basis [T, B, 4, 4]`，分别为骨骼的世界变换矩阵与局部变换矩阵 |
| `Guidance.npz` | 可选的参考相机投影数据：`matrices [T, 3, 4]` 与 `near [T]` |

### 骨骼元数据与校验规则

- 插件通过 MMD Tools 读取 PMX 日文骨骼原名并写入 `aliases`；`bones` 记录 Blender 中的实际骨骼名，`roles` 记录变形分区，`control_roles` 记录参与解算的控制骨身份（未分配控制身份时为空字符串）。求解器严格依据显式记录的 `control_roles` 识别控制骨。`deform` 标记参与蒙皮的骨骼，`skin_limits` 记录可能影响独立线性蒙皮精度的场景特征。
- 求解器仅读取 v3 格式的采样数据。`Sample.json` 中必须满足 `start = 0`、`end = T - 1`、`vertices = V`、`triangles = F`。
- 当 `face_format` 为 `"constant"` 时，所有帧统一沿用 F0 面表；为 `"delta"` 时，必须同时提供 `FaceRanges.npy` 与 `FaceDeltas.bin`。
- 从报告重建动作须提供协议 v3 的 `Action.json` 及对应的 `Repair.npz`，且动作槽、修正区间与原动作/修复版动作指纹必须完整一致。

## 任务配置与流式协议

### `Run.json` 与单轮产物

`Run.json` 必须包含 `range_mode`、`repair_start` 与 `repair_end` 字段（起止帧均为整数且包含端点）：

- `FULL`：覆盖 F1 至 `end`。
- `CUSTOM`：必须满足 `1 <= repair_start <= repair_end <= end`。

`motion_start` 独立控制整段动作的分段统计。每轮仍须输入 F0 至 `end` 的完整采样，且选区之外的修正量必须为零。`Metrics.json` 中的 `selected` 与 `outside` 分别统计选区与选区外的动作帧，F0 单独统计；`review_tail_seconds` 计量最后一批采样发布完毕至复查完成（含完整采样核对）的耗时。

此外，`Run.json` 还记录 `protocol`、`iterations`（设为 `0` 表示仅检测）、`motion_start`、`end`、`spacing`、`controls`、`output`、`fidelity`、`visual` 以及可选的 `camera` 配置。

任务运行期间的产物包括：

- `Worker.json`：记录当前轮次与实时进度。
- 每轮交付文件：`Metrics.json`、`Pairs.json`、`Patches.json` 与 `Overlay.npz`。
- F0 及选区外出现不超过 1 mm 的求值偏差时，`Metrics.json` 的 `protected_drift` 记录偏差帧数、峰值毫米数和各骨骼峰值帧的转角（度）。各轮使用原动作的骨长，旧采样缺少骨长时采用 100 mm 参考半径。
- 下一轮修正量文件 `Edits.npz`：按控制骨角色提供 `[T, 3]` 的局部旋转向量（弧度）或世界空间 IK 位移（毫米），所有修正量均相对于原动作计算。
- 报告生成阶段还会读取动作名称、动作指纹、骨骼通道映射、各轮 `Keys.json` 以及最终采纳的轮次编号 `best`。

### 原动作预热

只有第 0 轮修复在原始采样完整后读取任务根目录的可选 `WarmupInput.json`。字段 `vmd`、`pmx` 为绝对路径或空字符串，`profile` 为 `AUTO` 或 `Kid / Girl / Maid / Miss / Lady / Boy / Lad / Male` 之一。PMX 依赖 VMD 并覆盖体型。可选的 `timing` 按控制骨角色记录关键帧数量、首帧、第二帧及末帧。缺省时使用 Blender 原动作与自动体型。仅检测跳过整个步骤。

预热以原子替换方式发布 `0/Reference.npz`。其中 `source_hash` 与任务动作指纹一致，`version` 为 1。设 P 为跨链部位对数，J 为参考关节数。

| 字段 | 含义 |
| --- | --- |
| `joints`、`positions_mm [T,J,3]` | 参考关节名与映射到目标角色世界坐标的位置 |
| `axes [T,3,3]` | 胸部坐标系，列方向依次为角色左、上、前 |
| `pairs [P,2]`、`relative_mm [T,P,3]` | 各部位对及胸部坐标系中的甲减乙位置差 |
| `confidence [T,P,3]` | 按帧、部位对和局部轴计算的置信度 |
| `direction [T,P,3]`、`budget_mm` | 世界空间分离方向，长度为引导权重，另存代价上限 |

后续修复轮次只需要固定的部位对、方向和代价上限。缺少目标定位骨时部位对为空，跳过方向引导。源文件路径仅在预热输入中使用。第 0 轮 `Metrics.json` 和报告 `Action.json` 的 `warmup` 记录预热方式、耗时、有效帧数和提示。每轮 `guided_pairs` 按帧和部位对累计提供参考的穿模组数。

### 流式复查模式（`--stream`）

调用 `solve <任务目录> --pass <N> --stream` 时，须遵循以下同步顺序：

1. 启动流式发布前，先写好 F0 数据、`Weights.npz` 以及初始的 `Prefix.npz`。
2. 每完成一批采样并将面表增量刷新至磁盘后，以原子方式更新 `Ready.json` 中的 `ready` 已就绪帧数；已经发布的帧数据不得再被覆盖。
3. 采样全部结束后，先完整写入 `Pose.npz` 与 `Sample.json`，再将 `Ready.json` 中的 `ready` 置为 `T` 并将 `finished` 置为 `true`。
4. 仅当工作进程以退出码 `0` 正常结束时，调用方才可采纳该轮结果。
