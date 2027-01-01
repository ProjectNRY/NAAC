# NAAC-Plugin User Guide

English | [简体中文](Usage.zh-CN.md)

NAAC detects and repairs body clipping on MMD (PMX) characters inside Blender 4.4 or newer. This guide covers installation, scene preparation, repair workflows, configuration options, and report review.

> **Note:** The Blender add-on panel and offline report UI currently display Chinese labels. Matching UI labels are shown in parentheses below for easy reference.

## Installation and Upgrading

Each release provides two cross-platform ZIP packages shared by Windows x64 and Linux x86_64:

| Package | Contents |
| --- | --- |
| `NAAC-Plugin-0.9.7.zip` | Blender sidebar panel, body scope check, frame sampling, action write-back, and action reconstruction |
| `NAAC-Solver-0.9.7.zip` | Exact collision detection, motion solver, and offline interactive comparison report |

### Installation Steps

1. In Blender 4.4 or newer, install and enable **MMD Tools**.
2. Open **Preferences → Add-ons → Install from Disk**, select `NAAC-Plugin-0.9.7.zip`, and enable the add-on.
   - With only NAAC-Plugin installed, you can check body scope, export captures, and reconstruct actions from existing reports under **Tools** (`工具`).
3. To enable exact collision detection and automatic repair, extract the matching version of `NAAC-Solver-0.9.7.zip` to a dedicated directory while keeping the entire `NAACSolver` folder intact.
4. In either the add-on preferences or the sidebar's **Solver** (`求解器`) field, select `NAACSolver.py`. The solver automatically loads `NAACSolver.dll` on Windows or `NAACSolver.so` on Linux using Blender's bundled Python and NumPy.

If your installation package already bundles `live_nyirusu_naac/NAACSolver/NAACSolver.py` (for example, a merged package built with `tools/merge.py`), skip steps 3–4 and leave the solver path empty for automatic detection. A manually configured path always takes precedence; clearing it restores automatic lookup.

### Upgrading

Stop or finish any active job, disable NAAC-Plugin, update the plugin and solver to matching versions, then enable the plugin again. If you overwrite an enabled add-on, Preferences may show the new version while the sidebar still runs the old code.

If the sidebar looks outdated or asks you to fix the reference mesh first (`请先处理基准网格`), check the installation. Since 0.9.3, intersections present at F0 are reported without requiring model edits.

1. Save your work, quit all Blender processes, and reopen the Blender installation you updated. In 0.9.5, **Tools** (`工具`) includes **Export Last Report** (`导出最后一次报告`). From 0.9.6 onward, the sidebar title shows the running version.
2. If the mismatch persists, note the **File** path in **Preferences → Add-ons → NAAC-Plugin**, uninstall the add-on and quit Blender. Look for remaining `live_nyirusu_naac` folders at that path and under `addons` in any custom script directories. Move leftover copies outside Blender's script directories for safekeeping.
3. Open Blender and install a single copy using the steps above. Leave the solver path blank for a merged package or select the matching `NAACSolver.py` for a separate solver.

## Quick Start and Workflow

### Scene Preparation

1. Open a PMX character imported with MMD Tools that retains original Japanese bone names. NAAC identifies characters via the MMD Tools bone properties `上半身` (upper body) and `下半身` (lower body); Blender's bone display names may differ.
2. Place the neutral reference pose at **frame 0 (F0)** and ensure an editable active action slot is bound to the armature.
3. Switch to **Object Mode** and pause timeline playback.
4. Press `N` in the 3D Viewport to open the **NAAC-Plugin** sidebar. If multiple characters exist in the scene, select the target **Armature** (`骨架`), and set the **Report Directory** (`报告目录`).

### Review the skin selection first

Open **Surface bindings** (`蒙皮绑定`) and click **Check F0 coverage** (`检查 F0 覆盖`). This works without a solver or active action. Expand **All regions** (`全部部位覆盖`) to see triangle and cross-section counts for all 15 regions. Pick a region to inspect its bones and material slots.

- For a missing forearm, choose the affected side and click **Add** (`补选`) beside the material. If both arms share one material, change the target to **Both arms** (`双臂`). Hands have a separate **Both hands** (`双手`) target. To include seams crossing into the torso, use **All regions** (`全部部位`) with **Add**.
- **Exclude** (`排除`) removes an unwanted layer. **Replace** (`替换`) clears the base selection for a region. To add a face while retaining the neck, use **Add** since both belong to the same region.
- If one material covers both clothes and skin, create a vertex group on the mesh. Use **Add rule** (`添加蒙皮规则`) to choose the mesh, region and vertex group. If the original weights give the wrong region, select one region and turn on **Assign entire selection** (`整片归入所选部位`).

Check F0 coverage again after editing. Rules persist on the armature when the project is saved and can be disabled individually. For recognition issues, use **Export last coverage** (`导出上次覆盖明细`) to share `Surface.json`. A full scan also writes the file to the report directory. The **F0 coverage** section of the report lists the materials actually used.

The head and neck have separate directional coverage readings. Even if all nine skull sections are hit, one side of the head can remain open. Each candidate slot shows the average direct weight to the skull bone. If the outer face cannot be confirmed, check whether hair displaced the face and adjust the bindings. For models that omit the scalp under the hair, bind a proxy mesh to the head bone and include that mesh or a vertex group in the head selection.

### Original motion warm-up (`原动作预热`)

When a hand is inside the torso, the closest exit can be behind the character. Warm-up uses the original hand position relative to the chest to help choose a direction. Both file fields are optional.

| Available material | Sidebar settings | Reference |
| --- | --- | --- |
| Original VMD and the PMX it was authored on | Choose VMD first, then PMX | Replay VMD on the original skeleton. The body selector is disabled. |
| VMD only | Leave PMX empty | Replay the VMD on the selected reference skeletons. |
| Blender action only | Leave both paths empty | Transfer evaluated bone orientations to the reference skeletons. |

**Source body proportions** (`原动作适配体型`) describes the character the motion was made for. Choose a matching preset if known. **Auto** combines eight skeletons and neighbouring frames, reducing guidance where they disagree. A VMD alone cannot uniquely identify the original proportions.

Warm-up runs once before the first repair proposal. All passes reuse the result. Scan-only jobs skip this step. NAAC reads the files outside Blender and omits the files and their paths from reports. The run record shows the source mode, usable frames, estimated timing and limitations. Check key moments manually for rearranged clips or custom IK.

### Repair Range (`修正范围`)

The **Task Settings** (`任务配置`) section is expanded by default:

- **Full Action** (`完整动作`): Repairs frames from F1 through the scene end frame while protecting F0.
- **Custom Range** (`自定义区间`): Repairs only the specified inclusive integer frame span (`起始帧` to `结束帧`). For example, entering `620` and `621` repairs only those two frames; entering `620` in both fields repairs only F620. The start frame must be at least 1, and the end frame must lie between the start frame and the scene end frame. You do not need to modify the scene timeline range.

When **Task Settings** is collapsed, the active armature, action, and effective range remain visible at the top of the panel.

Every pass still performs full-body verification from F0 through the scene end frame:

- When using a custom range, primary panel and report summaries cover only the selected range. Contacts on other frames remain available under **Contact Details → Outside Repair Range** (`碰撞明细 → 修正范围外`) and are marked **Review Only** (`仅复查`).
- **Statistics Start Frame** (`统计起帧`) under **Advanced Settings** (`高级设置`) controls whole-motion statistical summaries independently; placing it after the custom range does not prevent repairing the selected range.
- At F0 and outside the repair range, keyframes, handles, and integer-frame control curve values must match exactly. Each pass compares the evaluated bones and body vertices against the original action. Differences up to **1 mm** produce a warning and a `ProtectedDrift.csv` report. Larger displacements or changes to triangle indices stop the repair and identify the affected frame.

### Temporary Sampling Scene

The preparation bar tracks scene duplication, F0 evaluation, weights, seam matching, topology analysis, coverage and sampling setup. Blender may pause during a large scene copy. Repair jobs also show original motion calibration before the first solve.

When rigid body simulation is enabled, each repair pass starts with a fresh copy of the source scene and reuses the original skin selection. Advanced Settings shows the active displacement tolerance. If F0 exceeds it, the panel and log identify the peak displacement, object and evaluated vertex index. Modifiers can change vertex numbering relative to Edit Mode.

Sampling runs inside a temporary duplicate scene in the foreground window so your original scene remains untouched; you do not need to save your project beforehand. When the job completes or stops, Blender returns to your original scene and removes temporary datablocks.

Saving the project, loading another `.blend` file, or disabling the add-on terminates an active job and cleans up the staging copy. Do not switch scenes or edit the temporary copy while sampling is in progress.

## Main Actions and Tools

- **Detect & Repair** (`检测并修复`): Samples from F0 through the scene end frame. The background worker uses the original F0 as a reference and skips existing intersecting triangle pairs during each repair pass. The final pass that completes full-range verification is adopted. Afterward, use **Original** (`原动作`) and **Repaired** (`修复版`) to toggle between actions; if auto-apply was unchecked, click **Apply Repaired** (`应用修复版`) first.
- **Scan Only** (`仅检测`): Runs full-range collision detection and exports a report without altering the configured iteration count for future repairs or creating a repaired action.
- **Stop & Restore** (`停止并恢复`): Cancels the running job. If neither the scene nor the active action was externally changed, Blender restores the original action and playhead position.
- **Tools** (`工具`):
  - **Check Body Scope** (`检查主体范围`): Locally verifies the armature, anatomical regions, and body mesh size without invoking the solver.
  - **Inspect Current Frame** (`检查当前帧`) / **Inspect F0** (`检查 F0`): Runs a single-frame collision check without modifying the model or action.
  - **Export Sample** (`导出采样`): Evaluates and exports mesh/skeleton capture data for standalone solver analysis without running collision checks.
  - **Export Last Report** (`导出最后一次报告`) saves the current project's most recent completed report, including images, video, and archived actions, as a ZIP beside its `Run_…` folder. Windows Explorer opens with the ZIP selected. Extract the entire archive before opening `Review.html`.
  - **Rebuild from Report** (`从报告重建`): Reconstructs a repaired action copy from a verified `Repair.npz`. Keep `Action.json` in the same folder and ensure the matching original action is active on the target armature.
- **Open Report** (`打开报告`) opens `Review.html` in your default browser. Keep the entire report folder together when moving or sharing it. Extract it before opening the page. The offline viewer reads the index from `ReviewData.js` and loads images from `Frames/` and overlay geometry from `Overlays/` on demand. Import actions from `Actions.blend` with Blender’s **File → Append**.

## Settings and Advanced Options

### Core Settings

- **Disable Rigid Body World During Solving** (`解算时禁用刚体世界`, default: on): Temporarily disables rigid-body physics inside the sampling duplicate without clearing original caches. Turn this off if the character's body relies on rigid-body simulation.
- **Mute Other Meshes During Solving** (`解算时静音其它网格`, default: on): Keeps only the target character's head, torso, and limb meshes visible, hides unrelated meshes, and pauses animations on unrelated objects while preserving required deformation, constraint, and camera dependencies. If clothing and body share one mesh object, the object stays active while detection remains restricted to body faces. Both isolation toggles also apply to full **Scan Only** and **Export Sample** runs.
- **Auto-Apply Repaired Action** (`自动应用修复后的动作`, default: on): Upon successful verification and archiving, renames the original action to `<OriginalName>_before_<RepairHash>` (derived from the repaired action; if the name exceeds Blender's length limit, the hash prefix is preserved) and binds the repaired copy. When unchecked, the original name and binding stay intact while the repaired action is saved in the archive. Auto-apply is skipped if no edits were made, the job was canceled, verification failed, or a shared action cannot be safely renamed.
- **Iterations** (`迭代轮次`, default: 3, range: 1–10): Maximum repair passes. The job stops early when no further repairable contacts remain. During execution, sampling, review, and solving progress are displayed separately: sampling and review run concurrently, and solver progress is estimated from internal compute stages.
- **Reference Camera** (`参考相机`): Supports perspective and orthographic cameras in the current scene. When left empty, NAAC constructs a frontal view from the F0 anatomical orientation. The camera constrains visual joint relationships during solving; report playback always uses a frontal full-body view.

### Advanced Settings (`高级设置`)

- **Deviation Constraint** (`偏离约束`, default: `0.35`, range: `0.00–1.00`): Controls cumulative bone rotation and 3D translation drift relative to the original action. Setting `0` constrains only the per-pass delta.
- **Projection Weight** (`投影权重`, default: `1.00`, range: `0.00–3.00`): Preserves relative joint and two-hand screen-space relationships seen from the reference camera. Set to `0` to disable projection guidance while still checking the whole body.
- **Statistics Start Frame** (`统计起帧`, default: `1`): Sets the starting frame for segmented whole-motion statistics without affecting which frames are checked.
- **Inter-Batch Sampling Wait (ms)** (`采样批次间等待（毫秒）`) defaults to `0` and accepts values from `0` to `200`. Blender handles input between batches. Increase this value to allow more time for interaction. The panel estimates throughput and time remaining for the current stage.
- **Report playback** (`报告回放`) defaults to parallel background rendering. After verification and action archiving, Blender returns to the source scene. The solver renders every frame at 768 × 960 for a scan or 1536 × 960 for a comparison and preserves the original video frame rate. Choose **Blender Workbench** for studio lighting in the temporary scene. Both modes use the same framing and overlay coordinates. The report lists rendering speed and playback frame rate separately.
- **Report Directory** (`报告目录`, default: `//NAAC`): Parent folder where each run creates its own timestamped subdirectory. Large intermediate files are written to temporary storage and released when the job finishes.

## F0 Reference, Mesh Reading, and Report Walkthrough

### Mesh Reading and Topology Validation

During sampling, NAAC selects the mesh reading path automatically for each mesh object:

- For pure triangle meshes, NAAC verifies vertex corner indices, triangle ordering, and material indices at F0, and then reads evaluated corner indices and material indices in bulk via mesh attributes on each subsequent frame.
- For meshes with quads/n-gons or where bulk attributes are unavailable, NAAC reads Blender's evaluated triangulation (`loop_triangles`) per frame.

Both paths validate mesh topology and material assignments on every frame and abort sampling if either changes.

### Locating F0 Intersections and Motion Warnings

Both detection and repair continue when skin triangles intersect at F0. NAAC records those pairs, preserves the F0 pose and mesh, and excludes matching pairs from repair on later frames. The match requires the same triangles and vertex IDs. Other contacts on either body part remain detectable.

In `Review.html`, expand **Mesh warnings** (`网格警告`), choose a region, and click **Locate** (`定位`). The player zooms in and marks the midpoint of the intersection line in orange. **Tools → Inspect F0 → F0 locations** (`工具 → 检查 F0 → F0 相交位置`) also lists objects, materials, zero-based evaluated face IDs, and world coordinates. Check the reference pose and body scope first, then look for duplicate faces, folds, or incorrect weights. If modifiers change topology, use the marker and world coordinates.

- `InitialCrossings.csv` lists every intersecting F0 triangle pair. Several pairs can belong to the same overlap.
- `SelfWarnings.csv` groups new intra-region intersections and worsened initial contacts by pass, frame, and region. Each row includes the pair with the greatest increase in intersection length. Pass 0 is the original action. Growth over 0.01 mm relative to F0 produces a warning without stopping the job. Line length does not measure penetration depth.
- New cross-part pairs follow the usual detection and repair policies. Unchanged F0 proximity warnings are folded in the UI and identified by the `F0重复近距` CSV column.

### Interactive Report (`Review.html`)

- **Playback controls**: Press `Space` to play or pause, `Left`/`Right` arrow keys to step by 1 frame (hold `Shift` to step by 10 frames), `H` to toggle the red X-ray clipping overlay, and `L` to loop the active segment. Append `#F<frame>` to the URL to jump directly to a specific frame.
- **Filtering and metadata**: Filter by **New Clipping** (`新增穿模`) to inspect intersections introduced after repair. Run parameters appear under **Run Log** (`运行记录`), and info icons beside each control explain metric definitions and usage.
- **Contact Details** (`碰撞明细`): By default, displays pending clipping and danger-proximity items from the final pass, and can be switched to the original action or any intermediate pass. When **Pending Only** (`只看待复核`) is checked, consecutive frames of the same severity on the same region pair are merged into one segment, represented by the frame with the largest penetration area or smallest separation gap. Enter a frame number to inspect a single frame in detail. The **Attempted Passes** (`尝试轮次`) column shows when the solver attempted to fix a pair; whether risk remains is always determined by full re-evaluation.
- **Motion Deviation** (`动作偏移`): Compares the original and final actions frame by frame. By default, it highlights frames where maximum joint displacement is ≥ 5 cm or maximum local bone rotation is ≥ 30°, merging consecutive hits and seeking playback to each segment's peak frame. Uncheck **Merge Consecutive Frames** (`合并连续帧`) for frame-by-frame inspection. Both thresholds can be adjusted or independently disabled, and **Reset** (`重置`) restores defaults. Click a row's info button to view individual joint and control-bone values. Playback deviation markers inherit these filter thresholds without changing the motion or solver settings.
- **Images and video** are saved with every report. The full movie uses the original frame rate without labels or overlays. WebP frames produce `Playback.webm`. The PNG fallback produces `Playback.mov`. **Scan Only** renders the original once. Comparison reports show both actions side by side. Use the files directly or select the movie or the current image under **Download**.
- **Export Video** (`导出视频`) in comparison reports lets you choose the full clip, the current segment or an inclusive frame range and add the red overlay, labels and frame numbers. Supported browsers can encode H.264 MP4 or WebM. For custom exports from a local page, select the report’s frame folder to grant local read access. The ready-made movie can be downloaded directly.

## Repair Behavior and Limitations

- **Contact severity tiers**: Actual skin intersections and non-intersecting gaps below **2 mm** (danger proximity) are tallied separately, while **2–5 mm** serves as a watch zone. Local joint folds, intra-region contacts, and seam contacts are listed separately from cross-part contacts.
- **Reference-anchored iterations**: Every solving pass starts from the latest Blender-evaluated pose while retaining the original action as the anchor for cumulative drift limits and camera projection targets. Constraints automatically scale to each frame's wrist spacing, hand size, and bone lengths.
- **Finger and elbow safeguards**: Finger curves and Bézier handles are verified prior to archiving. Elbow compensation stays within the flexion/extension range demonstrated in the original action; frames exceeding the standard deflection budget are logged in `Elbows.csv` for review.
- **Contact preservation and IK deferral**: Cross-part contacts that have already been separated constrain subsequent passes. When only a single end-effector IK control is available on a limb chain and repairing a joint fold on that chain would disturb an already separated contact, the solver defers that edit and logs the pass and region pair in `Deferred.csv`. All modified poses still undergo full-range verification.
- **Fewer iterations and diagnostics**: To use fewer iterations, switch back to the original action, reduce **Iterations** (`迭代轮次`), and rerun. Per-frame projection errors appear in `Projection.csv` (in pixels when a camera is bound, or frontal-projection millimeters otherwise). Bilateral wrist and hand relative errors measure changes in the left-to-right connecting vector relative to the original action, capturing left/right ordering reversals.
- **Scope limits**: Patch area estimates report the larger connected penetrated patch of the two colliding sides. Integer-frame verification does not cover subframe motion, clothing thickness, or cloth simulation; see the [Technical Reference](Reference.md) for measurement details.

## License and Attribution

**NAAC-Plugin** is licensed under [GPL-3.0-or-later](../LICENSE). The optional **NAAC-Solver** is licensed under [NGPLv3](https://github.com/ProjectNRY/NGPL) (project-specific English and Chinese license texts and notices are included in `private/NAAC-Solver/` and at the root of the solver ZIP), while its bundled `naac_frames.py` retains GPL-3.0-or-later.

When sharing or delivering outputs generated by the solver, retrieve `Credits.txt` from the report's **Downloads** (`下载`) section and include the attribution in your description, credits, or accompanying notes:

> NAAC-Solver (ProjectNRY/NAAC) by CyanFalse (ProjectNRY)

Selling the software to enterprises or using it for enterprise commercial purposes requires separate authorization outside NGPLv3.
