# 0.9.1 Validation Record

English | [简体中文](Validation.zh-CN.md)

This document summarizes the functional verification, performance measurements, and CPU skinning comparison recorded during NAAC 0.9.1 development.

## Repair Range Verification

### Test Setup

- **Environment**: Windows x64, Blender 5.3.1
- **Asset**: `CyanFalse v10 × Dystopia` (original action: `Dance`)
- **Scope**: `F0–F750` (751 integer frames verified per pass), 15,282 body vertices, 28,552 triangles
- **Parameters**: 5 mm detection radius, 2 mm danger threshold, 1.35 mm area sampling spacing

### Results

| Input | Outcome |
| --- | --- |
| Full action, 3 passes | Key intersecting frames: `582 → 414 → 247 → 148`; distal intersecting frames: `196 → 46 → 11 → 1`; danger-proximity frames: `231 → 301 → 416 → 490`. |
| `F620–F621`, statistics start `F700` | Only local bone matrices on F620 and F621 changed per pass. Max single-patch penetration area: `244.03 → 36.69 cm²` (contacts remained on both frames). The other 580 intersecting frames were listed separately. |
| Single frame `F620`, auto-apply off | Non-zero edits appeared on F620 only. Max single-patch penetration area: `177.42 → 33.56 cm²`. Action fingerprints matched between the loaded archive and report reconstruction. |
| First frame `F1`, last frame `F750` | Neither frame had repairable contacts. Original action name and binding were preserved, and no repair archive was created. |
| Reversed, out-of-bounds, missing endpoint, or non-integer range | Rejected before starting a job. |

### Out-of-Range Protection, 0.9.0 Comparison, and Linux Check

- Across all three custom-range passes, out-of-range world bone matrices, local bone matrices, vertices, and face tables were checked frame by frame. Maximum vertex deviation on `F619` and `F622` was `0 mm`. Keyframe coordinates, left/right handles, and interpolation settings outside the range remained identical, and all 30 finger bones (210 curves, 151,620 keyframes) passed protection checks. Auto-applied actions, manually loaded archives, and report reconstructions produced identical action fingerprints for both the full action and `F620–F621`.
- Compared against existing three-pass records from 0.9.0, frame-by-frame original contacts and penetration patches matched identically, as did final key-contact grading on every frame. Because 0.9.1 restores original F0 Bézier handles, the final pose differs slightly during the opening transition, with a maximum key-contact separation difference of approximately `0.010 mm`. Verification covers integer frames only; subframe continuous collision detection and cloth simulation are outside scope.
- Linux x86_64 verification during 0.9.1 development ran in an Ubuntu 24.04 virtual machine with Blender 5.3.1, Xvfb, and software OpenGL using separately installed plugin and solver packages. A five-frame clip composed of `F0` and `F619–F622` from `Dance` verified the sidebar UI, custom-range repair, Workbench playback, action application, switching, and archive reconstruction. This check was completed prior to tightening the MMD Tools interface.

## Timing Methodology and Benchmarks

Windows benchmarks ran on an Intel Core i5-13600KF with background Blender limited to 8 threads, sequentially executing the timer callbacks used by foreground sampling while retaining each requested inter-batch wait. NAAC-Solver used 6 review worker threads. Primary wall-clock timing covers launch through completion of the final review pass; software playback rendering and report generation are timed separately. Process-tree working set (including shared pages) and temporary file sizes were sampled once per second, so reported peaks are approximate.

### Dystopia Full Action (`F0–F750`, 3 Passes)

| Stage | Time |
| --- | ---: |
| Startup and staging scene copy | 0.58 s |
| 4 sampling passes total (default 50 ms wait) | 128.95 s |
| — Scene evaluation / Mesh read / Intentional wait | 74.22 / 26.92 / 23.15 s |
| Parallel review (excluding sampling wait) | 82.24 s |
| — Post-final-batch review tail total | 0.75 s |
| Solving and related I/O | 14.57 s |
| **Actual detection and repair time** | **150.68 s** |
| Archiving, software playback, and report (separate) | 37.04 s |

Sampling and review overlap concurrently. BVH construction and refit accumulated `25.75` and `0.96` thread-seconds, respectively. Peak process-tree working set was approximately `1.66 GiB`, and peak temporary file storage was approximately `1.18 GiB`. Direct wall-clock waiting on collision review was very short; offloading review to a GPU might still reduce CPU contention with Blender, which would require separate measurement.

### Long Action (`Cinderella`, `F0–F4220`, 3 Passes)

Measured on the same character with `Cinderella` (`F0–F4220`, statistics `F30–F4220`, 3 passes, `0 ms` inter-batch wait, MMD Tools loaded, original camera retained). Note that the raw `Janus` reference model contains 242 real hip intersections at F0 and is therefore unsuitable for unfiltered repair benchmarks; the table below represents characters that pass F0 validation.

| Stage | Time |
| --- | ---: |
| 4 sampling passes total | 600.97 s |
| — Scene evaluation / Mesh read | 431.20 / 153.16 s |
| Parallel review (excluding sampling wait) | 490.93 s |
| Post-final-batch review tail total | 8.25 s |
| Solving and related I/O | 107.02 s |
| **Actual detection and repair time** | **732.26 s** |
| Archiving, software playback, and report (separate) | 183.31 s |

Key intersecting frames dropped from `3,425 → 2,259 → 1,666 → 1,190`, distal intersecting frames dropped from `1,451 → 110`, and danger-proximity frames changed from `1,415 → 2,490`. The review tail on pass 0 accounted for `7.07 s`. Because the four sampling passes alone exceeded 10 minutes, further acceleration should prioritize scene evaluation and mesh reading.

### Development Notes and C++ Contact-Check Ordering

- The full short- and long-action timings above were collected during development before final bone-identity propagation and contact-check ordering adjustments. Timings cannot be extrapolated directly across different motions, thread counts, or report rendering modes.
- On the Windows development build with MMD Tools loaded, region assignments, original triangle IDs, and object names for all 28,552 triangles—plus seam markers for all 15,282 vertices—matched the established baseline. Single-frame inspection, cancellation, scan-only runs, five-frame repair and action switching, and full/partial report reconstructions were also verified (prior to the final protocol cleanup).
- C++ contact-detection check ordering was benchmarked independently on 12 evenly spaced frames per dataset (warmed up, single-threaded, 3 runs each; raw face hits matched item for item):
  - **Dystopia**: `69.58 → 58.55 ms`/frame
  - **Cinderella (301-frame sample)**: `62.19 → 51.64 ms`/frame
  - **Janus (raw capture)**: `240.31 → 221.64 ms`/frame
  *(Measurements cover contact detection only.)*

## CPU Linear Skinning Comparison

`NAACSolver.py skin-check` was used to compare C++ linear blend skinning estimates against Blender's actual evaluated meshes on `Dystopia` (whose body mesh uses shape keys and multiple modifiers):

- **Predicting the full sequence from F0**: RMSE `2.27 mm`, peak error `31.87 mm`.
- **Predicting pass 3 from each corresponding frame of the original action**: RMSE `0.33 mm`, peak error `12.95 mm` (at `F619`).

Although standalone CPU skinning takes only about `0.5 ms` per frame, these errors are large enough to alter collision outcomes. Consequently, all official verification passes and reports rely on Blender's actual evaluated meshes.
