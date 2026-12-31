# Technical Reference

English | [简体中文](Reference.zh-CN.md)

This document describes the architecture, algorithms, Python API, body-scope rules, and measurement semantics of NAAC 0.9.3.

## Module and Operator Naming

The Python package `live.nyirusu.naac` is structured as a namespace package. Its Blender add-on entry point and operator prefix use `live_nyirusu_naac` (for example, `bpy.ops.live_nyirusu_naac.repair()`). Installing the ZIP occupies only a single top-level directory (`live_nyirusu_naac/`) and does not overwrite other `live.nyirusu` add-ons.

## Architecture and Responsibilities

### Blender Add-on (`NAAC-Plugin`)

The [Blender add-on](../live/nyirusu/naac/__init__.py) handles [body surface identification](../live/nyirusu/naac/mmd_surface.py), [per-frame sampling](../live/nyirusu/naac/capture.py), [action write-back](../live/nyirusu/naac/action_edit.py), and [Workbench playback rendering](../live/nyirusu/naac/workbench.py).

The [temporary staging scene](../live/nyirusu/naac/stage.py) creates a full duplicate of the current scene in the foreground window, isolates rigid-body physics and unrelated meshes inside the duplicate, and removes all datablocks created by the job upon completion or cancellation. Keep the temporary scene open during sampling, review, and playback without saving it, editing actions, or moving the playhead. Automatic action application runs only after archiving, full-range review, and action fingerprint checks all succeed. In `Action.json`, `action` records the original action name, `backup_name` and `applied_name` record the scene action names after first application, and `archive` records the names stored inside `Actions.blend`.

### Solver Bridge and Discovery

The [file interface bridge](../live/nyirusu/naac/bridge.py) invokes **NAAC-Solver**. A manually configured solver path always takes precedence. When left blank, NAAC-Plugin searches these locations in order:

1. `<addon_root>/NAACSolver/NAACSolver.py`
2. `<repo_root>/private/NAAC-Solver/NAACSolver.py`
3. `<addon_parent>/NAACSolver/NAACSolver.py`

NAAC-Plugin launches `NAACSolver.py` using Blender's embedded Python in isolated mode (`-I -B`), and the solver loads `naac_solver/NAACSolver.dll` (Windows x64) or `naac_solver/NAACSolver.so` (Linux x86_64) automatically.

F0 and single-frame inspections exchange NPZ and JSON files. Full-motion jobs publish sampled frame batches under Protocol v3, and the review worker reconstructs per-frame triangulations from the F0 face table plus incremental deltas. See the [NAAC-Solver File Protocol v3](../private/NAAC-Solver/PROTOCOL.md) for exact schemas.

### Standalone Solver (`NAAC-Solver`)

NAAC-Solver performs contact detection, penetration-area measurement, motion planning, solving, software preview rendering, and offline report generation:

- Each worker thread maintains its own reusable BVH, refitting bounding boxes to current-frame vertices and rebuilding the tree whenever topology changes or tree quality degrades.
- During interior testing, if a sample point is equidistant from a real skin triangle and a temporary closure-cap face under a refitted BVH, the worker lazily rebuilds the BVH so tie-breaking matches the exact order of a full rebuild.
- Report playback prefers Blender's Workbench renderer and falls back to the CPU software preview renderer when needed. System FFmpeg is used for frame compression if available; otherwise frames are encoded as PNG.

## Finger Pose Protection

Finger bone identities come from MMD Tools' original Japanese PMX bone names. Even if bones are renamed in Blender, NAAC locates finger FCurves via their original PMX identities.

Candidate edits may only write to permitted limb channels. On every pass, NAAC compares the keyframe coordinates and left/right Bézier handles of all MMD finger bones against the original action and discards any candidate that alters them.

Intra-hand finger compression is reported separately because whole-arm motion cannot alter the relative positions of fingers on the same hand. When bilateral hand contact involves faces carrying at least 25% finger weight on both hands—with either actual intersection or separation below 2 mm—the solver prioritizes avoidance via the upper arms, forearms, and shoulders. On those frames, wrist rotation cost is increased and proposed local wrist rotations relative to the original action are capped at 5°, transitioning smoothly across neighboring frames. Note that the report's maximum wrist rotation spans the entire animation, so non-finger-contact frames may exceed 5°.

## Report Files

| File(s) | Purpose |
| --- | --- |
| `Review.html`, `README.md` | Interactive offline side-by-side playback with red X-ray overlay, per-pass summaries, penetration-area curves, risk filters, and displacement/jerk rankings |
| `Actions.blend` | Archived original and retained repaired actions, ready to append individually to the target armature in Blender |
| `Review.csv`, `Motion.csv`, `Motion.json` | World-space joint displacements, local control-bone rotations, and first/second finite differences of displacement relative to the original action, helping humans or automated agents locate noteworthy motion edits |
| `Contacts.csv`, `Intervals.csv` | Frame-by-frame and region-pair before/after comparisons, anatomical graph distances, handling statuses, contiguous intervals, and representative frames |
| `Remaining.csv`, `Regressions.csv` | Intervals still above target after repair, lacking control bones, or not yet attempted, plus contacts newly introduced or worsened relative to the original action |
| `Iterations.csv`, `IterationChanges.csv` | Per-pass timing, measured clipping totals, and locations that became new or worsened compared to the previous pass |
| `Keys.csv` | Edited channels in the selected action copy, distinguishing existing vs. inserted keyframes and recording neighboring original keyframes |
| `Projection.csv`, `Elbows.csv`, `Deferred.csv`, `Timing.csv` | Per-frame projection errors, frames where elbow compensation exceeded standard deflection budgets, deferred IK joint-fold edits, and detailed sampling/review/BVH timing breakdowns |
| `Report.json`, `Original.json`, `Selected.json` | Machine-readable severity grades, contiguous intervals, per-frame/per-pair raw records, and connected penetration patches (areas stored in mm²; displayed in cm² in `Report.json` summaries and CSV tables) |
| `Action.json`, `Repair.npz` | Written when improvement occurs; stores action source, control-bone mapping, fingerprints, timing, and local repair deltas. Reconstruction rebuilds curves only—if meshes, constraints, or other actions change, re-run verification |
| `Credits.txt` | Required NGPLv3 attribution text for sharing or delivering solver outputs |

## Iteration and Priority Principles

### Contact Grading and Anatomical Graph

Contacts are measured directly on the actual evaluated body mesh. Actual skin intersections are prioritized by penetrated patch area, with full containment tracked separately. Non-intersecting opposing faces closer than 2 mm enter the danger zone; gaps of 2–5 mm form the watch zone; "clear" (`无命中`) means no candidate met the 5 mm radius and facing criteria. For a given region pair on a given frame, proximity and intersection are mutually exclusive, though both may occur simultaneously on different pairs within the same frame.

The directed anatomical graph in `naac_solver/anatomy.py` contains direct edges from Torso to Head, Upper Arm, Forearm, and Thigh, while limbs connect proximal-to-distal (Upper Arm → Forearm → Hand; Thigh → Shin → Foot). Graph distance is the sum of the shortest directed path lengths from a common ancestor to each of the two regions:

- Torso–Upper Arm, Torso–Forearm, and ipsilateral Upper Arm–Forearm: **1**
- Bilateral Forearms: **2**
- Left Hand–Right Forearm: **3**
- Bilateral Hands: **4**

Contacts with graph distance greater than 2 receive elevated priority. Relaxation applies only to confirmed articulated joints where both sides remain within the local joint neighborhood; the axilla (armpit) remains under strict inspection. Local joint folds receive a gentle repair pass only when the fold covers at least 12% of the smaller region's reference surface area and reaches at least 1 cm²; smaller local folds are listed separately without modification.

### Control Bones and Solving Loop

Shoulder, upper arm, elbow, wrist, and available leg FK or foot IK control bones may participate in solving. On hand–leg contacts, foot support is prioritized over hand position. Locked, driven, incomplete, or unsupported curves are recorded under `skipped` in the report. Solving requires an editable, full-weight active action and does not rewrite blended NLA tracks, layered actions, or non-integer keyframes. Both quaternion and Euler rotations are supported, with no SciPy dependency.

Each pass jointly estimates rotations and translations on both colliding sides while bounding cumulative drift, velocity change, and acceleration relative to the original action. Sustained crossings attempt a consistent bypass direction. Later passes incorporate blended-weight shoulder roots, whole-hand geometry, and real contact surface normals. The solver adjusts existing keyframes and handles first, inserting new keyframes only where interpolation deviation remains substantial. After writing edits to a copy of the action, Blender re-evaluates the full sequence and re-verifies every integer frame from F0 to the scene end frame across all body regions and adjacent keyframe intervals. The final pass that completes full-range verification is adopted. Simplified proxy shapes are used strictly for generating proposals; NAAC never installs skin modifiers or invokes cloth solvers.

## Python API

### Full and Custom-Range Repair

```python
import bpy
from live.nyirusu.naac import repair

# Full action repair (F1 to scene end)
repair.start(
    bpy.context,
    directory,
    iterations=3,
    motion_start=1,
    auto_apply=True,
    disable_rigid_body=True,
    mute_other_meshes=True,
    sample_wait_ms=50,
)

# Custom inclusive range (pass identical values to repair a single frame)
repair.start(bpy.context, directory, repair_start=620, repair_end=621)
```

- `directory` must be a new or empty directory.
- Omitting `repair_start` and `repair_end` repairs F1 through the scene end frame; F0 is always protected.
- During custom-range runs, every pass generates non-zero edits only inside the selected range and preserves keyframes and left/right handles outside the range. Verification compares Blender's evaluated bone matrices, body vertices, and face tables for all out-of-range integer frames and rejects candidates if validation fails.
- Monitor progress through `repair.current.state` or `Status.json` in the job directory, and inspect the final summary in `repair.last`.
- Pass `cache_root` to retain numerical capture files for further analysis; otherwise large files in the default temporary directory are released when the job finishes.

### Timing and Range Metrics

- `Action.json` records active range bounds along with startup, scene-duplication, detection/repair, and report generation timings.
- In `Timing.csv`, the post-sampling review column (`采样完成后复查秒`) measures elapsed time from publication of the final sampling batch to completion of review.
- BVH build and update timings are summed across worker threads (thread-seconds) and cannot be added directly to wall-clock durations.
- `Iterations.csv` reports whole-motion counts (starting from `motion_start`), selected-range counts, and outside-range counts simultaneously. `Contacts.csv` retains all frames, whereas `Remaining.csv` lists only pending risks inside the selected range.

## Single-Frame, Batch Capture, and Offline Analysis

Switch to Object Mode, pause playback, and expand **Tools** (`工具`) in the NAAC-Plugin panel:

- **Inspect F0** (`检查 F0`): Evaluates the mesh at frame 0 (where the neutral reference pose should reside). Respects the rigid-body and mesh-isolation toggles.
- **Inspect Current Frame** (`检查当前帧`): Builds body scope at F0, evaluates the current frame, and restores the playhead. Results are sorted by largest single-patch penetration area per region pair, with full containment highlighted, local articulated folds listed separately, and proximity/raw intersection summaries at the bottom. Never modifies models, actions, or modifiers.
- **Batch Capture (Python)** uses `from live.nyirusu.naac.capture import capture`. Call `capture(bpy.context, directory, end=0)` with a dedicated cache directory and the last frame to capture. A positive `end` streams batches via Blender timers. Status goes to `Sample.json`. By default, capture writes F0 intersections to `Baseline.json` and continues. Keep the scene and playhead untouched during capture.
- **Baseline intersections** match unordered triangle pairs and their vertex sets against the original F0 on every pass. Matching pairs are excluded before repair targets are calculated. Other pairs remain eligible. New intra-region intersections and increases in intersection length over 0.01 mm relative to F0 generate non-blocking warnings. See [locating intersections](Usage.md#locating-f0-intersections-and-motion-warnings).
- **Export Sample** (`导出采样`): Evaluates and exports mesh/skeleton capture files without running collision checks. Also callable from Python via `repair.export_sample(bpy.context, directory)`.
- **Offline Analysis (CLI)**: From the solver directory, run:

  ```sh
  python -I -B NAACSolver.py analyze "/path/to/Capture" --motion-start 0
  ```

  Results are written to `<Capture>/Recheck/`. Use `--spacing` to set area sampling spacing in millimeters (default `1.35`) and `--threshold` to set the review table area threshold in cm².

## Rig Identification and Body Scope

NAAC first maps deform bones by their original PMX names in MMD Tools (`mmd_bone.name_j`). For example, `左足D`, `左ひざD`, and `左足首D` map to the left thigh, shin, and foot. Surface classification also accepts names such as `足D.L` and `ひざD.R`, with a dot, underscore, or hyphen before the side. When the PMX name gives no region, NAAC checks the Blender bone name for a side suffix. Control bones still use the PMX identities, and the solver locates them through the recorded control roles.

Deform weights partition the body surface into **15 anatomical regions**: head/neck, torso, pelvis/hip, and left/right upper arm, forearm, hand, thigh, shin, and foot.

Automatic selection processes meshes bound to the target armature in this order.

1. Sum the deform weights of each triangle's three vertices by region and choose the highest total. Both legs can share a material.
2. Identify known skin surfaces by material name, including split names such as `肌足.L`. Exclude remaining materials whose names indicate footwear, clothing, hair, or accessories.
3. If known skin covers only part of the body, examine unknown material slots containing missing regions. A candidate island must supply a missing region and share at least two edges with known skin. Seam matching uses a 0.005 mm tolerance in world space and can cross object boundaries. Matching weights, a single point, or a single edge alone cannot qualify an island.
4. Keep the main connected surface by area for each region and require all 15 regions. Errors distinguish missing weighted triangles from weighted regions with no confirmed skin.

If no skin material is recognized or separate surfaces cannot be confirmed by their seams, specify the scope explicitly.

1. **Armature custom property (`BodyCollisionScope`)**: Add a string custom property named `BodyCollisionScope` on the armature object containing JSON rules, such as `{"MeshName":{"slots":[0,1]}}` (0-based material slot indices) or `{"MeshName":{"all":true}}`.
2. **Vertex group (`CollisionBody`)**: Create a vertex group named `CollisionBody` only on body meshes; triangles whose three vertices all have weights ≥ 0.5 are included.

Explicit scope replaces automatic selection. Vertex groups and `{"MeshName":{"all":true}}` include all specified faces directly, whereas rules specifying only material `slots` still perform connected-component filtering.

## Measurement Semantics and Limitations

- **Intersections**: Non-coplanar intersection segments passing through triangle interiors count as intersections. Real crossings are computed first, excluding ordinary contact at shared vertices or adjacent faces. Duplicate vertices along seams are welded strictly to determine topological adjacency without altering the Blender mesh.
- **Proximity**: Only non-local, mutually facing triangles are counted. Gaps below 2 mm are tallied as danger proximity; 2–5 mm is watch-only. Both intersections and proximity are paired per triangle and aggregated by anatomical region.
- **Penetration Area (`naac_solver/patches.py`)**: Starting from real intersection lines, measurement walks edge-connected triangles and uses subdivided seam triangles to link both sides. Interior classification uses directed ray casting with temporary caps across region boundaries. Only original skin surface area is counted, taking the larger patch between the two colliding sides. Torso and pelvis are merged into one continuous region. When no external intersection lines exist, solid angles on the original surface and region coverage verify full containment. Intra-region intersections remain in raw tables.
- **Articulated Joint Relaxation**: Evaluated along the parent bone chain. A contact is relaxed if the weighted 90th-percentile distances from the joint at F0 for both intersection lines and penetrated patches are less than half the reference bone segment length; the axilla stays strictly prioritized. Contacts extending beyond the joint return to strict priority. Joint activity is determined from the pose change between F0 and the target frame in single-frame checks, or across the full sequence in batch runs.
- **Estimation Caveats**: All metrics are sampling-based estimates. Eyes/mouth openings, the top of the head, temporary boundary caps, and non-manifold geometry can influence accuracy. Distance to the nearest boundary assists scale estimation only. NAAC does not perform inter-frame continuous collision detection, pure coplanar overlap detection, or exact volumetric integration. Passing body collision criteria does not guarantee that clothing will not clip or snag, and naturalness in the actual camera view always requires human review.
