# Technical Reference

English | [简体中文](Reference.zh-CN.md)

This document describes the architecture, algorithms, Python API, body-scope rules, and measurement semantics of NAAC 0.9.7.

## Module and Operator Naming

The Python package `live.nyirusu.naac` is structured as a namespace package. Its Blender add-on entry point and operator prefix use `live_nyirusu_naac` (for example, `bpy.ops.live_nyirusu_naac.repair()`). Installing the ZIP occupies only a single top-level directory (`live_nyirusu_naac/`) and does not overwrite other `live.nyirusu` add-ons.

## Architecture and Responsibilities

### Blender Add-on (`NAAC-Plugin`)

The [Blender add-on](../live/nyirusu/naac/__init__.py) handles [body surface identification](../live/nyirusu/naac/mmd_surface.py), [per-frame sampling](../live/nyirusu/naac/capture.py), [action write-back](../live/nyirusu/naac/action_edit.py), and [Workbench playback rendering](../live/nyirusu/naac/workbench.py).

The [temporary staging scene](../live/nyirusu/naac/stage.py) duplicates the active scene in the foreground window and isolates physics and unrelated meshes according to the task settings. Keep playback paused and avoid editing or switching the staging scene. Background mode releases the copy after action archiving. Workbench releases it after drawing. Automatic application checks the scene, rig, slot and action fingerprints. If you resume playback or change scenes during output, the archive remains available for manual application. In `Action.json`, `action` records the original action name, `backup_name` and `applied_name` record the scene action names after first application, and `archive` records the names stored inside `Actions.blend`.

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
- Default playback uses the captured meshes and final camera framing in a background process. Up to six threads render frames in parallel and the writer emits them in order. Optional Workbench mode reuses the temporary mesh and offscreen target and falls back to the background renderer on failure. FFmpeg compresses frames when available, with PNG as a fallback.

## Finger Pose Protection

Finger bone identities come from MMD Tools' original Japanese PMX bone names. Even if bones are renamed in Blender, NAAC locates finger FCurves via their original PMX identities.

Candidate edits may only write to permitted limb channels. On every pass, NAAC compares the keyframe coordinates and left/right Bézier handles of all MMD finger bones against the original action and discards any candidate that alters them.

Intra-hand finger compression is reported separately because whole-arm motion cannot alter the relative positions of fingers on the same hand. When bilateral hand contact involves faces carrying at least 25% finger weight on both hands—with either actual intersection or separation below 2 mm—the solver prioritizes avoidance via the upper arms, forearms, and shoulders. On those frames, wrist rotation cost is increased and proposed local wrist rotations relative to the original action are capped at 5°, transitioning smoothly across neighboring frames. Note that the report's maximum wrist rotation spans the entire animation, so non-finger-contact frames may exceed 5°.

## Report Files

| File(s) | Purpose |
| --- | --- |
| `Review.html`, `README.md` | Interactive offline side-by-side playback with red X-ray overlay, per-pass summaries, penetration-area curves, risk filters, and displacement/jerk rankings |
| `Frames/`, `Playback.webm` or `Playback.mov` | F0 starts at `000000.webp` or `000000.png`. The full movie reuses the VP8 or PNG frames at the original frame rate |
| `ReviewData.js`, `Overlays/` | Offline index and vector overlay chunks of 32 frames each. Keep the whole directory together when sharing the viewer |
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

### Original motion warm-up and separation direction

The solver prepares its reference once after the complete pass-zero capture arrives. For VMD, it estimates the starting frame and linear time scale from key times and joint rotation amplitudes, then applies the per-channel Bézier curves and spherical quaternion interpolation. The statistics start frame has no effect on alignment. With the original PMX, evaluation follows bone parents and append transforms and approximates standard two-link leg IK. Custom IK, physics, bone morphs and nonlinear retiming may cause differences from the author's pose.

Without PMX, a manual selection uses one reference skeleton and Auto uses all eight. Without VMD, warm-up transfers evaluated Blender bone orientations to those skeletons. Rest distance from the hip midpoint to the neck sets the length scale. Relative positions are compared in the chest frame, with per-axis confidence derived from agreement between templates and neighbouring frames. For hands near the torso the reference point lies on the spine near the height of the hand.

Each pass reads the frozen direction tracks from `0/Reference.npz`. Only actionable penetrations between independent body chains receive guidance. The native kernel finds a geometric separating plane first, then gives a bounded preference to candidates pointing toward the reference. The actual geometry still determines the reported gap and support points. F0, frames outside the repair range and frames outside the aligned VMD receive no direct guidance.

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
    source_vmd='',
    source_pmx='',
    source_profile='AUTO',
    auto_apply=True,
    disable_rigid_body=True,
    mute_other_meshes=True,
    sample_wait_ms=0,
    report_renderer='NATIVE',  # or 'WORKBENCH'
)

# Custom inclusive range (pass identical values to repair a single frame)
repair.start(bpy.context, directory, repair_start=620, repair_end=621)
```

- `directory` must be a new or empty directory.
- `source_pmx` requires `source_vmd`. Leave both empty for the Blender action. Without PMX, `source_profile` accepts `AUTO`, `Kid`, `Girl`, `Maid`, `Miss`, `Lady`, `Boy`, `Lad`, or `Male`. Scan-only jobs skip warm-up.
- Omitting `repair_start` and `repair_end` repairs F1 through the scene end frame; F0 is always protected.
- Each pass generates nonzero edits only inside the repair range. Keyframes, handles, integer-frame control curve values, and triangle indices must match the original at F0 and outside the range.
- Each pass measures 3D Euclidean displacement against the original action, with a **1 mm** limit for every body vertex and bone. For both local and world transforms, NAAC checks the bone head, tail, and two points one bone length along local X and Z to catch axial roll. If any drift is accepted, `ProtectedDrift.csv` lists the peak displacement, frame, and corresponding bone angle per pass.
- Monitor progress through `repair.current.state` or `Status.json` in the job directory, and inspect the final summary in `repair.last`. The `plugin_version` field records the loaded plugin version in the job's `Run.json` and `Status.json` and the report's `Action.json`.
- Pass `cache_root` to retain numerical capture files for further analysis; otherwise large files in the default temporary directory are released when the job finishes.

### Timing and Range Metrics

- `Action.json` records active range bounds along with startup, scene-duplication, detection/repair, and report generation timings.
- In `Timing.csv`, the post-sampling review column (`采样完成后复查秒`) measures elapsed time from publication of the final sampling batch to completion of review.
- `Timing.csv` also lists worker count, F0 detection time and hits, and the peak record count returned for one frame. Contact detection, baseline matching, patch measurement, summary/markers and BVH build/refit times are summed across workers. BVH times overlap their respective processing stages. These sums cannot be added directly to wall time.
- Workers use growable result buffers. Within one reporting region the solver retains the closest gap and the evidence needed to classify repeated F0 contacts. Once it finds a new internal crossing, only the remaining intersections matter for that region. Cross-region contacts, F0 and individual frame inspection retain the full search.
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

### Automatic selection and coverage

1. At F0, sum the three vertices' deform weights per anatomical region and assign the triangle to the strongest region. Retain the fraction of weight from directly identified bones to distinguish those from helpers that inherited a region.
2. Match seams within 0.005 mm in world space. Remove duplicate triangles within each region before counting edge incidence. When welding overlapping layers creates a fan, preserve unambiguous pairs from the original vertex indices first, then unique pairs within a material slot. Unresolved or inconsistently wound edges remain boundaries. Across objects or material slots, require at least two paired edges and check normal continuity and direct bone support.
3. Prefer sheets connected to the trunk and adjacent regions. Measure the remaining border length relative to surface area to avoid penalizing finer tessellation. At nine planes along each bone segment, intersect triangles with the plane and measure the directions covered by the resulting line segments out of 16 possible directions. Material names and opacity provide weak hints.
4. When multiple plausible sheets can affect the choice, cast up to 9 × 16 outward rays using one BVH for that region. The fraction of first hits and the number of sections wrapped by each sheet provide an additional score. Disconnected pieces that cover additional bands of a limb with little overlap can be included. Regions replaced by manual bindings skip ray weighting.
5. Aggregate coverage again after applying manual bindings. Four or more covered directions count as a covered section. Warn if fewer than five sections are covered, the middle three sections are all uncovered, or the total directional coverage is below 28%. The head check starts at the head pivot so that neck fragments alone cannot pass it. Missing axes and close layer scores also prompt review.
6. Coverage warnings allow processing to continue. If a required region has no triangles, motion scanning stops and the inspector remains available. Check the selection manually where clothing exactly coincides with skin or the underlying body was removed. Each task reuses the F0 selection for subsequent frames and repair passes.

Eye positions indicate forward direction, with shoulder positions as a fallback. The facial anchor requires at least 67% direct skull weight by both triangle and area averages, plus outward coverage in at least four frontal sections including two of the middle five. A qualifying face takes priority over hair driven by helper bones. Inward caps receive no first-hit votes when an anchor is available. Otherwise the general ranking is used with a review warning. The selector checks for neck surfaces connected to the torso, then records nine neck sections separately in `neck_sections`. A warning appears if at least five skull sections cover fewer than eight directions each. Automatic selection uses existing triangles only.


### Manual bindings and legacy scopes

Rules in **Surface bindings** (`蒙皮绑定`) are stored on the armature object. Choose one region, both arms, both hands, both legs and feet, or all regions. Select a material, a vertex group (all three vertices must reach the specified threshold), or an entire mesh. Region filters follow the weights. For a single region, **Assign entire selection** (`整片归入所选部位`) overrides the collision label without editing deform weights or controls.

**Replace** clears the base selection for the target region. All **Add** and **Replace** selections are combined, followed by **Exclude**. Manual inclusions bypass island filtering. If both arms share a material, limit the rule to one side or use a separate vertex group.

The following legacy scopes still replace the automatic base selection. Panel rules can refine that base.

1. Set the armature custom property `BodyCollisionScope` to a JSON string such as `{"MeshName":{"slots":[0,1]}}` (zero-based slots) or `{"MeshName":{"all":true}}`. Slot-only rules retain the main connected component for each region.
2. When that property is absent, the `CollisionBody` vertex group includes triangles with all three vertex weights ≥ 0.5. Group and whole-object scopes include the selected faces directly.

`Surface.json` contains bone names, candidate slots, selected triangle counts, areas, section coverage and manual rules. Export a snapshot with **Surface bindings → Export last coverage** (`蒙皮绑定 → 导出上次覆盖明细`) or find it in the report directory.

- `topology` describes candidate edges and islands after duplicate removal. `sources` lists duplicates, joined edges and first hits per material slot. A region can be selected without casting any rays.
- `regions[].selection` records the initial selection method and ray count per region. `regions[].sections` contains final directional coverage per plane. `ray_casts` is the total number of rays actually cast.
- `timing_ms.selection` covers the whole F0 selection and coverage check, including bone, mesh and weight reads. Its subtotals `topology`, `sections` and `rays` measure topology processing, section construction and ray weighting (including BVH construction). They do not include every operation.


## Measurement Semantics and Limitations

- **Intersections**: Non-coplanar intersection segments passing through triangle interiors count as intersections. Real crossings are computed first, excluding ordinary contact at shared vertices or adjacent faces. Duplicate vertices along seams are welded strictly to determine topological adjacency without altering the Blender mesh.
- **Proximity**: Only non-local, mutually facing triangles are counted. Gaps below 2 mm are tallied as danger proximity; 2–5 mm is watch-only. Both intersections and proximity are paired per triangle and aggregated by anatomical region.
- **Penetration Area (`naac_solver/patches.py`)**: Starting from real intersection lines, measurement walks edge-connected triangles and uses subdivided seam triangles to link both sides. Interior classification uses directed ray casting with temporary caps across region boundaries. Only original skin surface area is counted, taking the larger patch between the two colliding sides. Torso and pelvis are merged into one continuous region. When no external intersection lines exist, solid angles on the original surface and region coverage verify full containment. Intra-region intersections remain in raw tables.
- **Articulated Joint Relaxation**: Evaluated along the parent bone chain. A contact is relaxed if the weighted 90th-percentile distances from the joint at F0 for both intersection lines and penetrated patches are less than half the reference bone segment length; the axilla stays strictly prioritized. Contacts extending beyond the joint return to strict priority. Joint activity is determined from the pose change between F0 and the target frame in single-frame checks, or across the full sequence in batch runs.
- **Estimation Caveats**: All metrics are sampling-based estimates. Eyes/mouth openings, the top of the head, temporary boundary caps, and non-manifold geometry can influence accuracy. Distance to the nearest boundary assists scale estimation only. NAAC does not perform inter-frame continuous collision detection, pure coplanar overlap detection, or exact volumetric integration. Passing body collision criteria does not guarantee that clothing will not clip or snag, and naturalness in the actual camera view always requires human review.
