# Classroom attendance (offline face recognition)

A local, offline attendance panel for MARK LVIII. The vision engine lives in this
package (`classroom_attendance`), separate from the thin HUD plugin
(`plugins/classroom_attendance.py`) so plugin discovery stays fast and a core
reinstall cannot break it.

**Privacy:** frames are processed in memory only. No photo of a face, embedding,
name or attendance record leaves this computer. Enrollment stores encrypted
embeddings and a consent record, never photos. Unknown faces are not stored.
Face templates and decisions are written under `memory/attendance/` (git-ignored).
The camera indicator registers with the app sensor strip as
`classroom_attendance`; the HUD attendance panel shows a "recognition active" state.

## Install (opt-in)

Default dependencies are unchanged. ONNX Runtime is **not** installed by default.
To use the plugin or CLI:

```
pip install onnxruntime pyyaml
```

`opencv-python` is already in `requirements.txt`. Models are bundled in
`models/face/`. On a machine where ONNX Runtime is missing, the plugin reports
the exact `pip install` command through the app's loader.

## Run

All commands run from the repository root.

```
# 1. Probe hardware, providers and camera modes (measured on your machine)
python -m classroom_attendance.cli probe --cameras

# 2. Enroll a student (5-10 photos, several angles and lighting; consent required)
python -m classroom_attendance.cli enroll --person "Asha" --images "photos/asha/*.jpg" --consent --consent-by "Teacher name"

# 3. Run a live session (HUD plugin or CLI)
python -m classroom_attendance.cli run --seconds 60
python -m classroom_attendance.cli run --roster Asha --no-camera --seconds 5

# 4. Export the active or most recently finished session
python -m classroom_attendance.cli export --format csv
python -m classroom_attendance.cli export --format sqlite --out memory/attendance/attendance.sqlite

# 5. Delete one person and all their templates, or wipe everything (kernel CLI only)
python -m classroom_attendance.cli delete --person "Asha"
python -m classroom_attendance.cli --config classroom_attendance/config.yaml run

# 6. Evaluate on your own labelled folder-per-person dataset
python -m classroom_attendance.evalharness --dataset "D:/classroom_eval" --out classroom_attendance/eval_report.json
```

`--config` is a global flag and goes before the subcommand. The default config is
`classroom_attendance/config.yaml`; every path is relative to the repo root unless
absolute. From the HUD the same actions are available through the
`classroom_attendance` plugin; enroll, delete and wipe always go through the HUD
confirmation gate, and the model has no `confirmed` parameter.

### Plugin actions

`enroll`, `start_session`, `stop_session`, `status`, `who_is_present`, `export`,
`delete_person`, `wipe_all`. `start_session` returns `started` immediately and
runs on a worker thread; progress and the live panel arrive through events.
Roster names in `who_is_present` are wrapped as untrusted data.

## How it works (chosen operating point)

The three goals conflict, so the default is a measured balance, not "maximum" on
all three:

- **Accuracy first:** identity is accepted only when top-1 cosine similarity is
  at least `match_threshold` **and** top-1 minus top-2 is at least `match_margin`;
  otherwise the face is `unknown`. A track must also win temporal voting (`vote_k`
  of the last `vote_m` recognition checks). A false identity is treated as worse
  than "unknown".
- **Capture:** a dedicated reader thread keeps only the newest frame (stale frames
  are dropped, never queued). USB uses `cv2.CAP_DSHOW` with MJPG; RTSP uses FFmpeg
  with buffer size 1. The camera is opened through `core.cameras` claims, never
  directly by the plugin.
- **Detection:** full-frame YuNet at native resolution, plus one rotating
  overlapping tile (2x2 grid, 20% overlap, NMS merge) every N frames. 1080p is
  never downscaled for the full-frame pass, so back rows are not thrown away.
- **Quality gate before embedding:** minimum face width in pixels, blur, landmark
  pose (yaw/pitch proxy), detector score. The best K crops per track are kept and
  the best one is embedded. Faces below `min_face_px` get `too_far`; no GAN or
  super-resolution restoration is used.
- **Tracking:** IoU plus constant-velocity prediction; a face is recognised once
  per track and re-verified every `reverify_seconds`, not on every frame.
- **Recognition:** 5-point similarity alignment to 112x112, L2-normalised
  embeddings, cosine matching. All faces in a frame go through one `embed_batch`
  call. **SFace has a fixed batch dimension of 1**, so for SFace the call loops
  inside the batch function; models with a dynamic batch axis run one
  `session.run`. ONNX Runtime providers are tried in order TensorRT, CUDA,
  DirectML, OpenVINO, CPU, filtered to what the installed runtime actually
  exposes. On this machine only CPU was available.
- **Attendance:** per-session roster; a person becomes `present` after
  `confirmations` marks (each at least 2 s apart) inside `present_window_minutes`;
  after `late_after_minutes` the status is `late`; everyone else is `absent` when
  the session closes. Every confirmed decision, similarity, margin and face width
  is logged to `decisions.jsonl`. CSV and SQLite export work for the active
  session and the most recently finished one.
- **Enrollment:** 5-10 images, quality feedback for rejected images, duplicate
  check against already enrolled people, multiple templates, consent flag
  (`consent`, `consent_by`, timestamp) required. Images are not saved.

## Models and licences

| Model | Where | Licence | Status here |
|---|---|---|---|
| YuNet face detector | `models/face/face_detection_yunet_2023mar.onnx` | MIT | Bundled, measured |
| SFace recognizer (int8) | `models/face/face_recognition_sface_2021dec_int8.onnx` | Apache-2.0 | Bundled, measured |
| SCRFD detector (optional adapter) | `models/face/scrfd_*.onnx` (not bundled) | InsightFace model zoo: **non-commercial research use only** | Adapter present, weights absent, **not measured** |
| ArcFace recognizer (optional adapter) | `models/face/w600k_*.onnx` (not bundled) | InsightFace model zoo: **non-commercial research use only** | Adapter present, weights absent, **not measured** |
| MiniFASNet-style liveness (optional) | path in `pipeline.liveness_model` (not bundled) | Depends on the model you supply | No model bundled, **not validated** |

The repository itself (MARK LVIII) is CC BY-NC 4.0 (personal/non-commercial).
Check the InsightFace terms before adding SCRFD/ArcFace weights, and do not use
non-commercial models in a commercial product. YuNet and SFace notices are in
`models/face/NOTICE.md`.

## Evaluation (measured on this machine, 19 Dec 2026)

Machine: Windows 11, Intel Pentium Silver J5005 (4 cores), 7.7 GB RAM, Intel UHD 605,
Python 3.14.6, OpenCV 5.0.0, ONNX Runtime 1.27.0 with **CPUExecutionProvider only**.
Models: YuNet + SFace (int8), threshold 0.50, margin 0.08, vote 4 of 6, min face 48 px.
Raw JSON: `classroom_attendance/eval_report.json`.

**Dataset and method (not classroom footage):** 9 identities from the public
`robaita/introduction_to_machine_learning` face dataset (50 photos each). 6 were
enrolled with 8 photos each (5 people got 8 templates, one got 7); 3 were
non-enrolled impostors. Test probes were photos 9-12 of each enrolled identity,
pasted at known widths into synthetic textured 1920x1080 frames. Each width band
used 12 probes (2 per enrolled identity). Treat all numbers as indicative.

### Detection and recognition by face width (12 probes per band, 1080p)

| Face width (px) | Full-frame detected | Full + all 4 tiles detected | Quality gate passed | Correct identity |
|---:|---:|---:|---:|---:|
| 24 | 8/12 | 9/12 | 0/12 | 0 |
| 32 | 10/12 | 11/12 | 0/12 | 0 |
| 40 | 10/12 | 12/12 | 0/12 | 0 |
| 48 | 12/12 | 12/12 | 0/12 | 0 |
| 56 | 12/12 | 12/12 | 4/12 | 4/4 |
| 64 | 12/12 | 12/12 | 11/12 | 11/11 |
| 80 | 12/12 | 12/12 | 12/12 | 12/12 |
| 96 | 12/12 | 12/12 | 12/12 | 12/12 |
| 128 | 12/12 | 12/12 | 12/12 | 12/12 |

The quality gate is the limiting factor below 64 px (face width, blur and pose
checks), not raw detection. Tiling helps detection at 24-40 px but those faces do
not pass the gate and are reported as `too_far`/low quality, not silently accepted.

### Identification scores and ROC (cosine similarity, no voting/margin applied)

- Genuine probes: 51, min 0.509, max 0.8601, mean 0.664.
- Non-enrolled impostor probes: 70, min 0.1761, max 0.4354, mean 0.300.
- Lowest zero-FAR threshold in the sweep: **0.445** (FAR 0.0, FRR 0.0 on this sample).
- Configured threshold **0.50**; nearest measured sweep points: threshold 0.48 ->
  FAR 0.0 / FRR 0.0; threshold 0.515 -> FAR 0.0 / FRR 0.0196 (1/51).
- Other sweep points: 0.34 -> FAR 0.2714/FRR 0; 0.375 -> 0.1286/0; 0.41 ->
  0.0286/0; 0.55 -> 0/0.1373; 0.62 -> 0/0.3333.

The operating choice keeps false accepts on non-enrolled probes at zero, then
accepts an FRR under 2 % in the nearest measured row above the configured
threshold. The runtime also requires a 0.08 top-1/top-2 margin and 4-of-6 temporal
votes, which are stricter than this cosine-only ROC and will reject more genuine
faces than the FRR shown here; the exact combined FRR was not measured separately.

### Per-stage latency (ms, 1080p)

| Stage | p50 | p95 |
|---|---:|---:|
| YuNet full frame | 641.67 | 1128.29 |
| YuNet full + all four tiles | 1034.10 | 1349.99 |
| Quality gate | 0.42 | 0.88 |
| 5-point alignment | 0.78 | 2.76 |
| SFace embed, 1 face | 449.22 | 671.98 |
| Match against gallery | 0.14 | 0.55 |

Capture latency is not in this table (camera probe runs separately; camera modes
are below). `quality`, `align`, `embed_1` and `match` are measured with
`time.perf_counter()` around each call.

### End-to-end throughput (1080p, tiled every frame, steady state)

Faces are the same identity replicated on a grid; frames 1-2 are warm-up and the
next 4 frames are measured. "Detected" is the maximum active tracks in a frame.

| Faces requested | Detected tracks | p50 ms | p95 ms | Mean FPS |
|---:|---:|---:|---:|---:|
| 1 | 1 | 689.58 | 725.94 | 1.5 |
| 10 | 10 | 584.91 | 609.77 | 1.7 |
| 30 | 30 | 658.05 | 664.71 | 1.54 |
| 60 | 64 | 672.54 | 1089.60 | 1.3 |

**This is not real-time on this machine.** In steady state the pipeline is about
1.3-1.7 frames/s because 1080p YuNet detection is ~0.6 s and tile work adds more.
Worse, the first appearance of each new face costs ~449 ms for SFace on this CPU
and SFace has a fixed batch size of 1, so a frame with many new faces serialises
embeddings (roughly 27 s for 60 new faces). Tracking avoids repeat embeddings on
later frames, but the initial pass is slow. The 60-face test produced 64 tracks
for 60 pasted faces, showing duplicate/mis-associated boxes under this synthetic
overload; the count is not exact. Faster hardware, a GPU provider, or a batched
recognizer (ArcFace) would be needed for real-time multi-face throughput, and none
of those was measured.

### Maximum reliable range (estimate, not a measured distance)

- Detection recall >= 90 %: down to **32 px** face width with tiling; full-frame
  alone reaches 12/12 at 48 px and 10/12 at 40 px.
- Quality + correct identity >= 90 %: **64 px** (11/12; 80 px and above 12/12).
  The configured 48 px minimum is therefore conservative only for detection; the
  quality gate is what truly rejects smaller faces here.
- Estimated range at 64 px with **assumed** 65 deg horizontal FOV, 1920 px frame
  and 0.16 m face width: **3.77 m**. At 80 px the same formula gives ~3.0 m.
  This is a calibration estimate; measure your camera's HFOV and farthest seat
  before using it as a room limit.

### Camera modes measured (ZEB LIVE PRO USB camera)

| Requested | Actual opened | Reported FPS | Measured FPS (15-16 frame probe) |
|---|---|---|---:|
| 640x480@30 | 640x480 | -1 (not reported) | 12.46 |
| 1280x720@30 | 1280x720 | -1 | 12.17 |
| 1920x1080@30 | 1920x1080 | -1 | 12.75 |
| 2560x1440@30 | 1920x1080 (clamped) | -1 | 11.52 |
| 3840x2160@30 | 1920x1080 (clamped) | -1 | 11.53 |

The camera is the USB 2.0 throughput limit here (~12 fps at every resolution),
below the 30 fps request. The latest-frame capture thread drops stale frames.

### Benchmark matrix: detector x recognizer x provider

| Detector | Recognizer | Provider | Measured? | Result |
|---|---|---|---|---|
| YuNet | SFace int8 | CPU | **Yes** | All tables above: 1.3-1.7 FPS steady 1080p; 64 px quality+ID floor; cosine-only zero-FAR at 0.445 |
| YuNet | SFace | CUDA / TensorRT / DirectML / OpenVINO | No | Not available on this machine (only CPU + Azure providers exposed); no numbers |
| SCRFD | SFace | CPU | No | Adapter exists; weights not bundled/downloaded; not measured |
| YuNet | ArcFace | CPU | No | Adapter exists; weights not bundled/downloaded; not measured |
| SCRFD | ArcFace | Any | No | Adapters exist; weights and non-CPU providers absent; not measured |

**Justification:** YuNet + SFace + CPU is the only row that is fully runnable with
the bundled, permissively licensed models and the installed runtime, so it is the
chosen operating point. SCRFD/ArcFace may improve accuracy or batching, but their
InsightFace weights are non-commercial research-only and were not evaluated here;
do not assume they are better without running the harness on your hardware and
labelled classroom data.

### Performance trade-offs

- **Speed vs range:** full-frame 1080p detection costs ~0.6 s p50 and each extra
  tile adds ~0.1-0.2 s. Default `tile_every: 2` rotates one tile every other frame
  to bound cost; setting it to `0` is faster but loses the small-face detection
  gain shown in the width table.
- **Accuracy vs false accepts:** threshold 0.50 + margin 0.08 + 4/6 voting favors
  "unknown" over a false identity. Raising the threshold lowers FAR further but
  raises FRR; the ROC table gives the trade-off on this sample.
- **Privacy vs convenience:** only embeddings + consent are stored, encrypted
  with Windows DPAPI (`dpapi1:` observed in this run; AES-GCM fallback elsewhere).
  No photos are saved; unknown faces are never persisted.



## Limitations and what is not verified

- **No labelled classroom footage was available.** Evaluation uses a public
  9-identity face-photo folder dataset from `robaita/introduction_to_machine_learning`
  pasted into synthetic 1080p canvases. It measures the pipeline, not a real
  classroom's lighting, seating or camera lens. Run the harness on your own
  labelled classroom frames before trusting the numbers for your room.
- **Metre range is an estimate, not a measurement.** It comes from measured face
  width in pixels plus assumed horizontal field of view (65°) and face width
  (0.16 m). You must calibrate HFOV/seat distances for your camera.
- **Only YuNet + SFace + CPU ONNX Runtime was measured.** This machine has an
  Intel UHD 605 / Pentium Silver J5005 with only `CPUExecutionProvider` (plus
  `AzureExecutionProvider` in the runtime list). TensorRT/CUDA/DirectML/OpenVINO
  rows and SCRFD/ArcFace rows were not measured because the hardware, runtime
  providers and weights were absent. They must not be read as benchmark results.
- **Not real-time on this machine.** Measured steady-state throughput is
  1.3-1.7 FPS at 1080p, and each new face costs ~0.45 s to embed sequentially
  because SFace has a fixed batch size of 1. A frame with 60 new faces would take
  tens of seconds on first sight. Faster hardware, a GPU provider or a batched
  recognizer is needed for real-time multi-face use; none was available here.
- **Liveness is unvalidated.** With `liveness: true` and no working model, faces
  are marked `unverified` instead of being accepted. A real anti-spoof model was
  not tested.
- **Camera measured ~12 fps** on the ZEB LIVE PRO USB camera at 640x480,
  1280x720 and 1920x1080; 2560x1440/3840x2160 requests were clamped to 1920x1080.
  The app's latest-frame design means capture above the pipeline rate is dropped,
  not queued.
- **Face Lock, Gesture Control and Holo Desk were not exercised directly** (not
  present as runnable plugins in this tree). Camera arbitration is implemented in
  `core.cameras` and tested with claims and the sensor strip; live coexistence
  with those features is unverified.
- **The HUD attendance panel was compile-checked and wired, not visually
  reviewed** in a running app. The plugin UI confirmation gate was tested with a
  bound fake HUD callback, not by clicking the real overlay.
- **Plugin discovery** stayed lazy: importing the plugin loads no heavy modules.
  Measured median discovery cost baseline 1.27 ms vs 2.52 ms with the plugin
  (+1.24 ms, 30 runs), i.e. practically unchanged.
- Pre-existing repo test `tests.test_approval.TestLoaderApproval` expects 20
  actions but this copied working tree contains 21 action files; it fails
  independently of this plugin.

## Files added / integration

- `classroom_attendance/` — engine package (config, capture, detectors,
  recognizers, align, tracker, quality, store, attendance, CLI, probe, eval
  harness). Heavy imports are lazy.
- `plugins/classroom_attendance.py` — thin `PLUGIN` + `TOOL` plugin.
- `gui/attendance_panel.py` — `AttendancePanel` overlay; `gui/window.py` signal
  `_attendance_sig` and `_show_attendance`; `ui.py` `show_attendance` shim.
- `core/cameras.py` — appended camera claim/release/arbitration and USB/RTSP
  open helpers using `cv2.CAP_DSHOW` + MJPG.
- `locales/en.json` — attendance panel/log keys.
- `.gitignore` — `memory/attendance/`.
- `requirements.txt` — comment-only opt-in instructions (no ONNX Runtime by
  default).
- `tests/test_classroom_attendance.py` (plus `memory/attendance/*` added to
  `tests/test_gitignore.py`).

Run focused checks:

```
python -m unittest tests.test_gitignore tests.test_classroom_attendance -v
```
