# 技术参考

## 模块名

模块 `live.nyirusu.naac` 使用 Python 命名空间包。Blender 的安装入口和操作符前缀使用 `live_nyirusu_naac`。例如 `bpy.ops.live_nyirusu_naac.repair()`。安装包只占用一个顶层目录，不会覆盖其他 `live.nyirusu` 插件。

## 分工

[Blender 插件](../live/nyirusu/naac/__init__.py)负责[人体识别](../live/nyirusu/naac/mmd_surface.py)、[逐帧采样](../live/nyirusu/naac/capture.py)、[动作写回](../live/nyirusu/naac/action_edit.py)和 [Workbench 回放](../live/nyirusu/naac/workbench.py)。

[动态库](../CMakeLists.txt)包含[接触检测](../native/Contact.cpp)、[面积测量](../native/Patch.cpp)、[分离方向与平滑](../native/Separation.cpp)和[软件预览](../native/Preview.cpp)。[加载器](../live/nyirusu/naac/native.py)只读取模块目录内的 `NAAC.dll` 或 `NAAC.so`。单帧检查和 F0 检查直接传递内存中的网格。

[任务控制](../live/nyirusu/naac/repair.py)使用 [Blender 自带的 Python](../live/nyirusu/naac/jobs.py) 在后台执行[动作求解](../live/nyirusu/naac/motion.py)和[离线报告](../live/nyirusu/naac/review.py)。由 Blender 主线程操作场景，后台进程读取内存映射的采样文件，加载同一份动态库。采样可与复查并行，取消时可以结束后台进程。报告优先使用 Workbench，必要时回退到软件预览。可选用系统 FFmpeg 压缩画面，未安装时使用 PNG。

## 保护手型

候选只能写入允许的肢体通道。每轮对照 MMD 手指骨的关键帧坐标和左右手柄，出现变化则拒绝候选。同一只手的指间挤压单列，整条手臂运动无法改变同手指间的相对位置。双手接触面都含至少 25% 手指权重且实际相交或间距不足 2 mm 时，优先用上臂、前臂和肩部避让。对这类帧增加腕部转动代价，腕部相对于原动作的局部转角提案限制为 5°，相邻帧渐变过渡。报告中的最大腕部转角覆盖整段，其他帧可超过此值。

## 如何读报告

| 文件 | 用途 |
| --- | --- |
| Review.html、README.md | 离线观看连续左右回放及红色透视，查看每轮结果、面积曲线、风险筛选、位移和急变排名 |
| Actions.blend | 已存档的原动作和保留动作，可单独追加到对应骨架 |
| Review.csv、Motion.csv、Motion.json | 关节世界位移、控制骨局部角度、相对原动作的位移一阶和二阶差分。用于定位值得人或 Agent 复看的动作 |
| Contacts.csv、Intervals.csv | 同帧同部位对的修复前后对照、图距离、处理状态、所在区间和代表帧 |
| Remaining.csv、Regressions.csv | 尝试后仍未达标、缺少控制骨和尚未尝试的区间，以及相对原动作新增或加重的接触 |
| Iterations.csv、IterationChanges.csv | 每轮耗时、实测穿模规模，以及相对上一轮新增或加重的位置 |
| Keys.csv | 选定副本中调整过的通道、原关键帧或插入帧、相邻的两个原关键帧 |
| Report.json、Original.json、Selected.json | 机器可读的分级、连续区间、每帧每组原始数据与连通穿入片。面积以 mm² 保存，Report.json 及 CSV 的展示面积用 cm² |
| Action.json、Repair.npz | 有改善时写入动作来源、控制骨映射、校验值与局部修复量。恢复仅重建曲线，网格、约束或其他动作改变时需要复查 |

## 迭代原则

从主体实际求值网格测量接触。按穿入面积优先，完全没入单独记录。未相交且间距不足 2 mm 进入危险区。2–5 mm 属于可接受的观察区。无命中表示在 5 mm 半径和朝向规则下没有候选。近距与穿模按部位对互斥，同一帧可同时出现两者。

[有向图](../live/nyirusu/naac/anatomy.py) 含躯干到头、上臂、前臂、大腿的直接边，四肢按近端到远端连接。图距离取共同起点到两部位的最短有向路径长度之和。躯干到上臂、躯干到前臂以及同侧上臂到前臂均为 1。两侧前臂为 2，左手到右前臂为 3，双手为 4。距离大于 2 的接触提高优先级。只有确认活动关节且两侧都在局部范围的接触才放宽。腋下继续严格检查。局部折叠占较小部位参考表面至少 12% 且达到 1 cm² 时尝试轻修，其余单列。

肩、上臂、肘、腕和可用的腿部 FK 或足 IK 控制骨可参与求解。手与腿相碰时优先保留脚的支撑。锁定、驱动、不完整或不支持的曲线会在报告的 skipped 中注明。需要可编辑、完整权重的活动动作，暂不改写混合 NLA、多层动作和非整数关键帧。支持四元数和欧拉旋转。无需另装 SciPy。

每轮先联合估算两侧的旋转和位移，限制相对原动作的偏移、速度变化和加速度。持续交叉可尝试一致的绕行方向。后续轮次纳入混合权重肩根、整体手部与真实接触面法线。先调整已有关键帧和手柄，再在插值偏差仍较大的地方补帧。对副本重新执行 Blender 求值，复查 F0 到结束帧的所有整数帧和全部主体分区，覆盖相邻关键帧区间，采用最后完成全段复查的一轮。简化形状只用于提议。不会安装皮肤修改器或调用布料求解器。

## Python 入口

在 Blender 中调用 `from live.nyirusu.naac import repair`，再执行 `repair.start(bpy.context, directory, iterations=3, motion_start=1)`。directory 应是新目录或空目录。通过 `repair.current.state` 或任务目录里的 Status.json 读取进度，完成后读取 `repair.last`。自定义 cache_root 可保留数值采样供进一步分析，默认临时目录于成功后释放大文件。

## 单帧与离线检查

停播并切到物体模式，在 N-MMDAutoAntiClipping 面板展开「工具」。

- **检查 F0** 读取帧 0 的求值网格。请把无动作参考姿态安排在第 0 帧。该按钮不会关闭已有动作或约束。
- **检查当前帧** 先按 F0 建立范围，随后读取当前帧并恢复播放头。按部位组合的最大单片陷入面积排序。完全没入也会显示。活动关节局部折叠另列，底部保留近距和原始相交统计。不会改模型、动作或安装修改器。
- **批量** 在 Blender Python 中使用 `from live.nyirusu.naac.capture import capture`，再调用 `capture(bpy.context, directory, end=0)`。目录是专用采样缓存路径。end 为所需末帧，正值时通过 Blender 计时器分批读取，F0 检出横穿会先停止。状态在 Sample.json，基准结果在 Baseline.json。采样过程中保持场景和播放头不变。
- **导出采样** 在 Blender 面板的「工具」中选择「导出采样」。插件只做求值和导出，不运行碰撞检查。也可在 Python 中调用 `capture(bpy.context, directory, end=bpy.context.scene.frame_end, check_baseline=False)`。
- **离线分析** 在 Blender 的 Python 控制台中使用 `from live.nyirusu.naac.batch import analyze`，再调用 `analyze(directory, motion_start=0)`，结果写入采样目录的 `Recheck/`。`step_mm` 控制面积采样间距，`threshold_cm2` 设定复核表的面积阈值。此调用同步运行。

## 识别与范围

优先读取 MMD Tools 的 mmd_bone.name_j 和对应的导入属性，兼容骨骼本身的日文名称、全角数字和英文别名。按变形骨权重划分头颈、躯干、骨盆、两侧上臂、前臂、手、大腿、小腿和足。辅助骨可通过已识别的父链定位。选择多个角色时先指定骨架。

只取绑定在该骨架上、匹配人体材质名的主体表面。静姿按分区面积选择主要连通片，默认要求 15 个人体分区。非标准材质可在骨架对象设置字符串自定义属性 BodyCollisionScope，如 `{"MeshName":{"slots":[0,1]}}`，材质槽从 0 开始。也可只在人体网格上创建 CollisionBody 顶点组，三个顶点权重均 ≥ 0.5 的面参加。显式范围取代自动选择。自定义面片组和 `{"MeshName":{"all":true}}` 使用指定的全部面，仅含材质槽时仍执行连通片筛选。

## 结果含义

- 穿越对方三角面内部的非共面交线记为相交。先算真实交叉，再排除共点和邻接面的普通接触。合并重复顶点只计算邻接关系，不改模型。
- 近距只统计非局部且相向的面。间距小于 2 mm 另列。2–5 mm 仅供查看。相交和近距都是按面配对，报告按人体区域汇总。
- [面积测量](../live/nyirusu/naac/patches.py) 以真实交线为起点，按边连通，细分接缝的小三角用于关联两侧。分区内部判定采用有向射线，对分区边界临时封口。只计原皮肤面积，单片取两侧较大值。躯干与骨盆合为一个连续分区。无外部交线时，另用原始表面的立体角及分区覆盖率复核完整没入。单个分区内部的相交保留在原始表。
- 沿骨骼父链检查活动关节。交线和陷入区域在 F0 距关节的加权 90 分位均小于参考骨段一半时放宽，腋下保持优先。延伸到关节以外时恢复优先。只比较单帧时，活动性依据 F0 与所选帧的相对姿态变化。批量时使用整段数据。
- 数值为采样估计。眼口、头顶、分区封口和非流形网格可能影响估计。样点到最近边界的距离只协助判断规模。未做帧间连续检测、纯共面重叠或精确体积积分。主体接触达标也不能证明衣物不会勾粘。相机中的动作自然度仍需人工复核。
