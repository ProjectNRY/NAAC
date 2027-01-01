# NAAC-Solver File Protocol v3

English | [简体中文](PROTOCOL.zh-CN.md)

## Command-Line Interface

```sh
python -I -B NAACSolver.py --protocol 3 <command>
```

Each job uses its own isolated directory. File paths may contain spaces and Unicode characters. Inputs use UTF-8 JSON and numeric or text NumPy arrays only—pickle is disabled (`allow_pickle=False`). Commands exit with a non-zero status code on failure. Worker processes communicate strictly via files and never access Blender datablocks directly.

### Subcommands

- **`check`**: Prints JSON reporting the solver version, protocol version, and native library ABI (`0.9.7` uses protocol `3` and ABI `5`).
- **`skin-check <Capture> [--candidate <OtherCapture>]`**: Compares CPU linear blend skinning against Blender's actual evaluated meshes. By default, predicts every frame from F0; when `--candidate` is supplied, predicts each candidate frame from the corresponding frame of the original capture. Prints RMSE and peak error (mm), unbound vertex count, skin limits, and estimated time per frame. Read-only diagnostic tool.
- **`inspect <Frame.npz> <Frame.json>`**: Reads F0 and optionally a second pose, writing intersecting faces and proximity groups to `Frame.json`. Required keys: `positions`, `faces`, `weld`, `regions`, `objects`, `triangle_ids`. Two-frame requests must also supply `frame`, `subframe`, `scale`, `bones`, `aliases`, `control_roles`, `parents`, `pose`, and `basis`.
- **`analyze <Capture> [--motion-start 1]`**: Generates `Recheck/` tables from a completed capture directory. Optional flags: `--save-hits`, `--spacing 1.35`, `--threshold 0`, `--workers 6`, and `--no-priority` (when no armature is present).
- **`solve <Job> --pass <N> [--stream]`**: Inspects `<Job>/<N>` and generates next-pass edits according to `Run.json`. The caller applies those edits to a fresh copy of the original action, evaluates the new action, and writes the resulting capture to `<Job>/<N+1>`, incrementing `<N>` until `Metrics.json` reports `"next": false`.
- **`report <Job> --pass <N>`**: Builds the offline report for the last fully verified pass `N`. Renders software preview playback by default, or reuses existing `Camera.json` and `Frames/` if provided.

The report directory holds independent images under `Frames/` and a full movie (`Playback.webm` for VP8 WebP or `Playback.mov` for PNG). `Action.json.playback` records `frame_dir`, `video`, and `columns` (one or two). Paths are relative to the report. `Review.html` loads `ReviewData.js` and chunks of vector marks in `Overlays/` locally. A repeated export may select distinct subdirectory names. Keep the directory intact when distributing the interactive viewer.

## Capture Format (v3)

All coordinates are in world-space millimeters. Frame indices are 0-based and always include the reference frame F0. Below, `T`, `V`, `F`, and `B` denote the numbers of frames, vertices, triangles, and bones, respectively.

| File | Contents |
| --- | --- |
| `Sample.json` | Metadata with `format: "character-collision-v3"`, plus `status`, `units` (`mm`), `samples`, `fps`, `seconds`, and `timings` |
| `Positions.npy` | `float64 [T, V, 3]` vertex positions |
| `Faces.npy` | `int32 [1, F, 3]` reference triangle table at F0 |
| `FaceRanges.npy` | `int64 [T, 2]` giving `[byte_offset, record_count]` per frame |
| `FaceDeltas.bin` | Little-endian `int32` records read by byte offset: if `record_count > 0`, each record stores `[face_id, v0, v1, v2]`; if `0`, reuse F0 faces; if `-1`, read a full `F × 3` face table |
| `Surface.npz` | `weld [V]`, plus `regions`, `objects`, `triangle_ids`, `materials`, and optional evaluated F0 polygon indices `polygon_ids`, each of shape `[F]` |
| `Weights.npz` | `weights [V, B]`, `bones`, `aliases`, `roles`, `control_roles`, `deform`, `parents [B]`, `rest [B, 4, 4]`, `world [4, 4]`, `scale`, `skin_limits`, and optional rest lengths `bone_lengths [B]` in armature units |
| `Pose.npz` | `pose` and `basis [T, B, 4, 4]` (world-space and local-space bone transforms) |
| `Guidance.npz` | Optional reference camera `matrices [T, 3, 4]` and `near [T]` |

### Bone Metadata and Validation Rules

- NAAC-Plugin reads original Japanese PMX bone names via MMD Tools and records them in `aliases`. `bones` stores actual Blender bone names, `roles` stores anatomical deform regions, and `control_roles` stores explicit solver control identities (empty string if not assigned a control role). NAAC-Solver relies exclusively on explicit `control_roles`. `deform` flags bones participating in skinning, and `skin_limits` records scene features that limit standalone linear skinning accuracy.
- Only v3 captures are accepted. In `Sample.json`, `start` must be `0`, `end` must be `T - 1`, `vertices` must equal `V`, and `triangles` must equal `F`.
- When `face_format` is `"constant"`, every frame uses `Faces.npy` from F0. When `face_format` is `"delta"`, both `FaceRanges.npy` and `FaceDeltas.bin` must be present.
- Action reconstruction requires a Protocol v3 `Action.json` paired with its corresponding `Repair.npz`, containing complete action slot, repair range, and original/repaired action fingerprints.

## Job Configuration and Streaming

### `Run.json` and Per-Pass Artifacts

`Run.json` must specify `range_mode`, `repair_start`, and `repair_end` (inclusive integer endpoints):

- `FULL`: spans F1 through `end`.
- `CUSTOM`: must satisfy `1 <= repair_start <= repair_end <= end`.

`motion_start` independently controls segmented whole-motion statistics. Every pass still receives full captures from F0 through `end`, and edits outside the selected range must be zero. In `Metrics.json`, `selected` and `outside` report statistics for in-range and out-of-range motion frames separately, while F0 is reported on its own. `review_tail_seconds` measures elapsed time from final batch publication to completion of review, including full capture verification.

`Run.json` also records `protocol`, `iterations` (`0` for scan-only), `motion_start`, `end`, `spacing`, `controls`, `output`, `fidelity`, `visual`, and an optional `camera` block.

During execution:

- `Worker.json` reports the active pass and progress.
- Each pass outputs `Metrics.json`, `Pairs.json`, `Patches.json`, and `Overlay.npz`.
- When drift at F0 or outside the repair range is nonzero and at most 1 mm, `protected_drift` in `Metrics.json` records the affected frame count, peak displacement in mm, and each bone's angle in degrees at its peak. Each pass uses the original bone lengths, with a 100 mm reference radius for older captures without lengths.
- Next-pass `Edits.npz` provides `[T, 3]` per-role local rotation vectors (radians) or world-space IK translations (millimeters), all relative to the original action.
- Report generation also reads action names, fingerprints, bone channels, per-pass `Keys.json`, and the final adopted pass index `best`.

### Original motion warm-up

Only repair pass zero reads the optional job-level `WarmupInput.json`, after the original capture is complete. The `vmd` and `pmx` fields are absolute paths or empty strings. The `profile` field accepts `AUTO` or one of `Kid / Girl / Maid / Miss / Lady / Boy / Lad / Male`. PMX requires VMD and overrides the profile. Optional `timing` lists key count, first, second and last frame per control role. The default uses the Blender action with automatic proportions. Scan-only jobs skip this step.

The solver atomically publishes `0/Reference.npz` with the original action fingerprint in `source_hash` and `version` set to 1. P counts pairs on different chains and J counts reference joints.

| Field | Meaning |
| --- | --- |
| `joints`, `positions_mm [T,J,3]` | Joint names and positions mapped to target world space |
| `axes [T,3,3]` | Chest basis with left, up and forward columns |
| `pairs [P,2]`, `relative_mm [T,P,3]` | Region pairs and A minus B in the chest frame |
| `confidence [T,P,3]` | Confidence per frame, pair and local axis |
| `direction [T,P,3]`, `budget_mm` | World separation preference with length encoding weight, and a cost limit |

Subsequent proposals use only the fixed pairs, directions and cost limit. Missing target anchors yield an empty pair list and geometric solving. Input paths stay in the warm-up request. Pass-zero `Metrics.json` and the report's `Action.json` include a `warmup` summary with mode, elapsed time, usable frames and notes. Each proposing pass records `guided_pairs`, counting penetrations offered guidance by frame and region pair.

### Streaming Mode (`--stream`)

When invoking `solve <Job> --pass <N> --stream`:

1. Write F0 data, `Weights.npz`, and the initial `Prefix.npz` before starting streaming updates.
2. After writing each frame batch and flushing face deltas to disk, atomically publish the updated `ready` frame count in `Ready.json`. Previously published frames must never be overwritten.
3. Once sampling finishes, write the completed `Pose.npz` and `Sample.json`, then update `Ready.json` with `ready = T` and `finished = true`.
4. Adopt worker outputs only after the process exits with status code `0`.
