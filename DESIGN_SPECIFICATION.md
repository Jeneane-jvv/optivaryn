# Optivaryn technical specification

Visual Intelligence & Reliability Laboratory · v0.1.0

Created by **Jeneane Jansen van Vuuren**.

## 1. MVP summary

One end-to-end image workflow, using an Angular PWA, FastAPI, ONNX Runtime with YOLOX-S, and SQLite:

1. Open Optivaryn.
2. Upload an image.
3. View it.
4. Run real detection.
5. View the results.
6. Choose a transformation.
7. Generate the modified copy.
8. Run detection on the copy.
9. Compare the two results.
10. Register a trusted SHA-256 reference.
11. Verify a file against it.
12. Save the experiment.
13. Retrieve it from history.

**Deferred:** video, other transformations, PostgreSQL, user accounts, camera profiles, accuracy evaluation against labelled ground truth.

**Excluded:**
- Live CCTV.
- Facial recognition or biometrics.
- Hardware control.
- Forensic authentication claims.
- Model training.
- Payments.
- Native apps.
- Chatbots.
- Multi-tenancy.

---

## 2. Requirements

### 2.1 Functional requirements

| ID | Requirement | AC |
|---|---|---|
| FR01 | Upload one JPEG or PNG from a file picker or phone camera. Other formats (including HEIC/HEIF) are rejected with a message explaining how to export as JPEG | AC01 |
| FR02 | Enforce limits **at the request boundary** (section 3.8) and then validate content. A file is rejected if it fails any of these:<br>• request body of 10 MB or less;<br>• JPEG/PNG magic bytes;<br>• declared extension consistent with the content;<br>• header dimensions from 32×32 to 6000×6000;<br>• 36 MP or less;<br>• successful decoding.<br>Clear errors that reveal no internals | AC01 |
| FR03 | Preserve the **exact original uploaded bytes** (the basis for its SHA-256). EXIF/GPS is **not extracted into the database**. The UI tells users that the stored original may still contain metadata such as GPS. Display uses a separate **metadata-free, orientation-corrected preview** | AC01, AC03 |
| FR04 | Run YOLOX-S detection on the canonical (orientation-corrected) image. Return class, box (clipped to the image), confidence, count, inference time in ms, and the model's ID, checksum and settings | AC02, AC08 |
| FR05 | Transform a copy of the canonical image and save it as lossless, metadata-free PNG:<br>• Brightness: offset −100 to +100.<br>• Contrast: factor 0.2 to 3.0 around mid-grey (128).<br>• Gaussian blur: σ from 0.5 to 10.<br>Values must be finite and inside the range | AC03 |
| FR06 | Run detection on both images. Deterministic one-to-one IoU matching (section 3.9), at least 0.5 within the same class. Report:<br>• matched pairs with the change in confidence;<br>• baseline-only detections ("Not detected after transformation");<br>• experiment-only detections ("Newly detected after transformation");<br>• counts per class. | AC04 |
| FR07 | Before-and-after comparison (native range control) and side-by-side view, with overlays that can be toggled and observational summaries | AC04, AC07 |
| FR08 | Register a trusted reference from **exactly one** source, either an uploaded image's original-byte hash or a pasted SHA-256 (64 hex characters), with a label | AC05 |
| FR09 | Verify an uploaded file against a reference. Show match or mismatch with both hashes and persist the outcome. The candidate file is hashed while streaming and never stored | AC05 |
| FR10 | Each run creates a **draft** experiment. "Save" marks it **saved**, with optional notes | AC06 |
| FR11 | List saved experiments (newest first, paged) and view one in full. Delete one with the shared-reference-safe procedure (section 3.6.2): shared originals and baseline runs used by other experiments are kept, and integrity reference hashes are always kept | AC06, AC10 |
| FR12 | **On backend startup**, remove eligible drafts and unsaved uploads older than 24 hours, keeping media and records still required by retained experiments (section 3.6.3). Deletion is not guaranteed at exactly 24 hours | AC10 |

### 2.2 Non-functional requirements

| ID | Requirement | Verification |
|---|---|---|
| NFR01 | Inference takes 2 s or less per image on the development CPU (measured). Peak memory for a maximum-size image is measured, and limits are lowered (with evidence) if unsafe | Local timing and peak-memory measurements |
| NFR02 | Security boundaries enforced (section 3.8) | API and production HTTP checks |
| NFR03 | WCAG 2.2 AA contrast, full keyboard operation, touch targets of 44 px or more, status not shown by colour alone, `prefers-reduced-motion` respected | Browser and keyboard checks |
| NFR04 | Usable from 360 to 1920 px wide. Browser simulation is reported separately from real-device testing. Device support claimed only after real-device tests | Browser simulation and device checks |
| NFR05 | Honest output:<br>• confidence is "model confidence", not accuracy;<br>• a match means spatial correspondence of predictions, not confirmed object identity;<br>• a mismatch means only that the bytes differ;<br>• published benchmarks are labelled as the authors' figures. | UI review |
| NFR06 | Reproducibility: every experiment stores the transformation parameters, model name, model SHA-256, thresholds, input size and runtime version | AC06 test |
| NFR07 | Pinned dependencies, lock files, no unused code, all tests passing before each commit | Automated build and test workflow |

### 2.3 MVP acceptance criteria

| ID | Criterion | Verification |
|---|---|---|
| AC01 | A valid JPEG or PNG within limits is accepted and previewed. Rejected with a clear message and no internal details:<br>• oversized (including without `Content-Length`);<br>• wrong type;<br>• extension that doesn't match the content;<br>• over-dimension or decompression bomb;<br>• corrupted.<br>No temporary files are left behind | pytest API tests and a UI check |
| AC02 | The real model runs on an authorised test image and returns meaningful, **correctly positioned** boxes with classes, scores, count, time and model ID | pytest with the actual model and visual inspection |
| AC03 | The transformation creates a new image. The original's SHA-256 (of the stored bytes) is identical before and after | pytest |
| AC04 | The comparison is one-to-one and deterministic (identical inputs give identical output). It handles empty and invalid boxes, and its wording is observational | Unit tests and a UI check |
| AC05 | Identical bytes give "match". A one-byte change gives "mismatch". The result is persisted | pytest |
| AC06 | A saved experiment is retrievable after the backend restarts, with all fields intact | Integration test |
| AC07 | All 13 workflow steps complete in a desktop browser | Manual walkthrough, Playwright if time permits |
| AC08 | At least one automated test runs the actual model end to end | pytest |
| AC09 | Usable at phone width. Portrait, landscape and EXIF-rotated photos display with aligned overlays. Android and iPhone support recorded only after real-device tests | Responsive check, then device test |
| AC10 | Deletion and retention are safe | pytest |

### 2.4 Primary workflow

Upload → Validate → Baseline detection → Choose transformation → Run experiment → Compare → (Register / Verify reference) → Save → History

---

## 3. Architecture and system design

### 3.1 AI model

| Item | Decision |
|---|---|
| Model | YOLOX-S, standard FP32 ONNX export `object_detection_yolox_2022nov.onnx` (OpenCV Zoo) |
| Pinned download source | `https://huggingface.co/opencv/object_detection_yolox/resolve/78c368f74ce73ee28fc7a1be418a598c71b58b52/object_detection_yolox_2022nov.onnx`<br>Pinned revision `78c368f`. 35,858,002 bytes. **SHA-256 `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063`** |
| Licensing | Apache-2.0 **as stated by OpenCV Zoo** for all files in that repository. See section 3.1.1. Not committed to the repository. Attribution in `NOTICE` |
| Runtime | ONNX Runtime (MIT), CPU execution provider |
| Published figures | 9.0 M parameters, 26.8 GFLOPs, 640×640, 40.5 COCO mAP. **These are the authors' figures**, not Optivaryn measurements |
| Classes | 80 COCO categories. Objects outside the supported vocabulary may be missed or incorrectly classified |

**Alternatives rejected:**
- **Ultralytics YOLO:** its library code and weights are distributed under AGPL-3.0.
- **torchvision detectors:** they need PyTorch, which is several hundred MB on CPU.
- **OpenCV DNN without ONNX Runtime:** fallback only.

#### 3.1.1 Licensing position

| Aspect | Evidence | Status |
|---|---|---|
| YOLOX source code | Repository `LICENSE` is Apache-2.0 (upstream licence file) | Verified |
| Weights: Megvii release | No weights-specific licence. Issues #1684, #1865 and #1915 ask about it and have no maintainer reply | Unestablished. **Not used** |
| Weights: OpenCV Zoo copy (selected) | The README states "All files in this directory are licensed under Apache 2.0 License", which includes the ONNX file. The grant comes from a redistributor and derives from Megvii's upstream release | Explicit distributor licence. Upstream provenance uncertainty recorded. Upstream grant remains unverified |
| Weights: redistribution | **Not performed.** `scripts/download_model.py` fetches from the pinned upstream revision and verifies the SHA-256. The repository holds no weights | Avoided by design |
| GPL history | YOLOX v0.1.0 contained GPL-3.0 code, removed by PR #781 in October 2021 (issue #765). Any ported logic comes from current sources, not old tags | Current sources are used |
| Training data | COCO 2017: annotations CC BY 4.0, images from Flickr under various licences. Whether trained weights carry dataset obligations is legally unsettled. **This applies equally to essentially all COCO-pretrained detectors** (torchvision, Ultralytics and others), so switching model would not remove it | Uncertain, industry-wide. Recorded as a limitation |
| Upstream code ported | Preprocessing, grid decoding and the COCO class list come from YOLOX (Apache-2.0). Retain the Megvii copyright notice in the file header, mark the modifications, and list it in `NOTICE` | Notice and modifications in the `detection.py` header, entry in `NOTICE` |

#### 3.1.2 Inference contract and verification

The pinned ONNX file was inspected and exercised with the CPU provider.

| Item | Expected (upstream) | How it is verified |
|---|---|---|
| Input | Name `images`, `float32 [1,3,640,640]` | Verified: `images [1,3,640,640] tensor(float)` (onnxruntime 1.32.0) |
| Output | Name `output`, `[1,8400,85]`:<br>• 8400 = 80²+40²+20² grid cells;<br>• 85 = 4 box + 1 objectness + 80 class values. | Verified: `output [1,8400,85] tensor(float)` |
| Decode in graph? | Not expected (the upstream export defaults `decode_in_inference` to off). Box values are raw grid offsets | Observed (grey 640×640 frame): x/y between −1.9 and 3.3, w/h between −1.3 and 3.4. These are grid offsets and log-space sizes, not pixels, so **decoding is not in the graph** and Optivaryn applies it exactly once. Confirmed with the generated stop-sign fixture and a synthetic desk scene |
| Sigmoid | Expected to be applied in the graph to objectness and class values | Observed: objectness 0.000–0.002 and classes 0.000–0.500, inside [0,1], so the sigmoid is applied in the graph |
| Colour and normalisation | BGR, 0–255 float, no mean/std normalisation (upstream removed normalisation in 2021) | Local comparisons on two images favoured BGR over RGB; the exact channel contract of the pinned export is not independently confirmed |
| Resizing | Letterbox: scale `r = min(640/h, 640/w)`, place the image top-left, pad with 114 | Unit test of `r` and padding |
| Decode | `xy = (raw_xy + grid) × stride`, `wh = exp(raw_wh) × stride` for strides 8, 16 and 32. Converted to x1y1x2y2 | Unit test against a hand-computed cell |
| Confidence | `objectness × max class probability`. Default threshold 0.25 (configurable at startup via `OPTIVARYN_CONFIDENCE_THRESHOLD`), inclusive (≥), applied once before NMS | Unit test (`test_detection.py`) |
| Rescale and clip | Divide by `r`, clip to `[0, w] × [0, h]` of the canonical image, then round to one decimal place. Drop boxes whose final coordinates give them zero or negative width or height | Unit tests including edge boxes |
| NMS | IoU 0.45, with `cv2.dnn.NMSBoxes` called separately for each class. Its score threshold is 0 because confidence was filtered inclusively beforehand | Unit tests with overlapping boxes and negative coordinates |
| Timing | `inference_ms` is wall-clock time for preprocessing, ONNX Runtime and postprocessing of one image | Recorded per inference run |
| End-to-end | The test fixture generates a 960 × 640 stop-sign image and a version with EXIF rotation | Both versions yield a stop-sign box with IoU ≥ 0.85 against the fixture bounds. A separate synthetic desk scene was visually inspected: 11 boxes over objects, with two incorrect labels |

The default model ID is shown as `YOLOX-S · ONNX · 640×640 · conf 0.25 · NMS 0.45 · sha256:<first 12 characters>`. The effective cutoff is recorded in the run configuration.

### 3.2 Dependencies and compatibility

**Local environments exercised:** WSL Ubuntu 24.04 (Python 3.12.3, Node.js 24.21.0, Git 2.43.0) and native Windows (Python 3.12.10, Node.js 24.16.0, Git 2.54.0). See the release notes for verification status.

**Frontend: Angular 22.**
- Requires Node `^22.22.3 || ^24.15.0 || ^26.0.0` and TypeScript `>=6.0.0 <6.1.0`, per angular.dev/reference/versions.
- TypeScript 6.0.x is installed per project and is independent of the global TypeScript 7.0.2.

| Layer | Package | Purpose | Licence |
|---|---|---|---|
| Backend | fastapi | REST API | MIT |
| Backend | uvicorn | ASGI server | BSD-3 |
| Backend | pillow | Header and dimension check, decompression-bomb guard, **canonical decoding with EXIF orientation**, preview encoding | MIT-CMU |
| Backend | opencv-python-headless | Transformations, letterbox resize, NMS, PNG encoding | Apache-2.0 |
| Backend | numpy | Arrays | BSD-3 |
| Backend | onnxruntime | Inference | MIT |
| Backend (dev) | pytest, httpx | Tests. httpx is required by FastAPI's TestClient | MIT, BSD-3 |
| Frontend | Angular 22 (core, router, common/http, service-worker) | SPA and PWA | MIT |
| Frontend assets | IBM Plex Sans and Mono (self-hosted woff2) | Typography. OFL permits bundling with software; the OFL text is included | SIL OFL 1.1 |
| Frontend assets | About 8 inline SVG icons from Lucide (no package) | Icons. ISC licence text in `NOTICE` | ISC |

**`python-multipart` has been removed**.

**Not used:** a UI component library, an ORM, a state-management library or CORS middleware.

**Dependency versions:**

| Side | Packages |
|---|---|
| Backend (`requirements.txt` / `requirements-dev.txt`, full `pip freeze`) | fastapi 0.165.2, starlette 1.10.0, uvicorn 0.55.0, pillow 13.0.0, opencv-python-headless 5.1.0.95, numpy 2.5.5, onnxruntime 1.32.0, pydantic 2.14.4. Dev: pytest 9.2.0, httpx 0.29.0 |
| Frontend (`package-lock.json`) | Angular 22.3.x, TypeScript 6.0.3, Vitest 5.1.2 |

**Compatibility checks:**
- `pip check` reports no broken requirements.
- The APIs the design relies on are present: `cv2.dnn.NMSBoxes`, `cv2.GaussianBlur`, `cv2.imencode`, `ImageOps.exif_transpose`.
- The ONNX Runtime CPU provider loads the model.

### 3.3 Architectural decisions

| Decision | Rationale |
|---|---|
| Modular monolith with an Angular client, FastAPI and SQLite | One service to run and a database that needs no separate server |
| Same-origin production serving and development proxy | Browser API calls use relative URLs. FastAPI serves the Angular build after the API routes and falls back to the shell for application deep links |
| Raw-body uploads and per-route ASGI limits | The upload limit applies to file bytes without multipart encoding or parser overhead |
| One canonical display orientation | EXIF transpose, transparency flattening and conversion to RGB give previews, transformations and detections the same coordinate system |
| Parameterised SQLite with explicit transactions | Shared originals and integrity references survive deletion of an experiment that no longer needs them |
| Startup retention | Eligible expired drafts and unreferenced uploads are cleaned up without a background service |

### 3.4 Component responsibilities and data flow

```
Browser (Angular PWA) ──same origin──► FastAPI
   main.py            → app factory, lifespan (schema init + startup cleanup), router registration
   web.py             → RequestGuard middleware, UploadGate, dependencies
   errors.py          → ApiError and handlers for the {"error": {code, message}} format (3.7.2)
   frontend.py        → serves the built Angular app from the same origin, with deep-link fallback
   routers/           → thin HTTP layer
   ├─ media.py        → validation pipeline, canonical decode, storage, previews, deletion, retention
   ├─ detection.py    → model load + checksum check at startup, preprocess, ONNX inference, decode, clip, NMS
   ├─ transforms.py   → brightness / contrast / blur (pure)
   ├─ comparison.py   → deterministic IoU matching (pure, 3.9)
   ├─ experiments.py  → detection-run reuse, experiment creation (re-checks shared rows under the write lock), save, history
   ├─ integrity.py    → streaming SHA-256, constant-time compare
   └─ db.py           → sqlite3 connections (WAL, foreign_keys=ON, busy_timeout), schema init, transactions
Storage: backend/data/optivaryn.db · backend/data/media/<uuid>.<ext> · <uuid>.preview.jpg · backend/models/object_detection_yolox_2022nov.onnx
```

- **Heavy work is serialised.** One process-wide lock (`UploadGate`) covers decoding, transformation and inference, which bounds peak CPU use.
- **Bounded admission:** every upload, detection and experiment request must be admitted before it buffers a body or queues for the lock. At most 4 such requests are admitted at once, whether buffering, queued or running (so at most 4 × 10 MB of buffered uploads). Further requests receive `503 SERVER_BUSY` immediately.
- **Queue timeout:** a request that waits more than 60 s for the lock receives `503 SERVER_BUSY`.
- **Consistent reads:** reading an experiment or a history page uses one deferred read transaction (`db.read_snapshot`). In WAL mode it sees a single snapshot, so a deletion committed in between can never return a partly assembled record.
- **Integrity verification** never buffers the file. It is hashed chunk by chunk as it arrives.

### 3.5 Folder structure

```
optivaryn/
├── .gitignore                    # private development files and local configuration, .venv/,
│                                 #   node_modules/, dist/, .angular/, backend/models/, backend/data/,
│                                 #   .env, __pycache__/, .pytest_cache/
├── DESIGN_SPECIFICATION.md       # this document
├── NOTICE                        # third-party attributions
├── README.md
├── backend/
│   ├── requirements.txt · requirements-dev.txt
│   ├── app/
│   │   ├── main.py · config.py · db.py · schema.sql · schemas.py
│   │   ├── errors.py · web.py    # error format; request guard, upload gate, dependencies
│   │   ├── frontend.py           # production build served from the API origin
│   │   ├── media.py · detection.py · transforms.py · comparison.py · integrity.py
│   │   ├── experiments.py        # detection runs and experiment orchestration/persistence
│   │   └── routers/ health.py · media.py · experiments.py · integrity.py
│   ├── scripts/download_model.py # run as `python -m scripts.download_model`; SHA-256 check, I/O signature
│   ├── models/                   # gitignored (object_detection_yolox_2022nov.onnx)
│   ├── data/                     # gitignored (database + media)
│   └── tests/
│       ├── conftest.py           # temp data dir; synthetic images generated in code
│       ├── test_media.py         # validation, limits, orientation, previews
│       ├── test_request_guard.py # body limits, Host/Origin checks, upload gate, error format
│       ├── test_frontend.py      # production serving: deep links, caching, API 404, path containment
│       ├── test_transforms.py · test_comparison.py · test_integrity.py
│       ├── test_detection.py     # pre/postprocessing without the model
│       ├── test_experiments_api.py
│       ├── test_retention.py     # deletion safety and startup cleanup (AC10)
│       └── test_detection_real.py   # real YOLOX-S inference (AC02/AC08)
└── frontend/                     # Angular CLI workspace; generated config preserved
    ├── proxy.conf.json · ngsw-config.json   # dev proxy to 127.0.0.1:8000; service worker caches the app shell only
    ├── public/                   # favicon, manifest.webmanifest, icons/, fonts/ (IBM Plex woff2 + OFL licence)
    └── src/
        ├── styles.css            # design tokens, @font-face, shared controls
        └── app/
            ├── app.routes.ts · app.ts · app.config.ts
            ├── core/      api.service.ts · models.ts · icons.ts
            │              lab-state.ts  # Lab workflow state, shared with Integrity
            ├── lab/       lab.ts · upload-panel.ts · transform-controls.ts
            │              compare-viewer.ts · detection-overlay.ts · results-panel.ts
            ├── integrity/ integrity.ts
            └── history/   history-list.ts · history-detail.ts
```

### 3.6 Database

#### 3.6.1 Schema (five tables)

```sql
CREATE TABLE media (
  id TEXT PRIMARY KEY,                                   -- UUID4
  kind TEXT NOT NULL CHECK (kind IN ('original','derived')),
  parent_id TEXT REFERENCES media(id) ON DELETE RESTRICT,
  display_name TEXT NOT NULL,                            -- sanitised; never used in paths
  stored_name TEXT NOT NULL UNIQUE,                      -- <uuid>.jpg|png  (exact original bytes / derived PNG)
  preview_name TEXT NOT NULL UNIQUE,                     -- <uuid>.preview.jpg (oriented, metadata-free)
  format TEXT NOT NULL CHECK (format IN ('jpeg','png')),
  width INTEGER NOT NULL, height INTEGER NOT NULL,       -- canonical (orientation-corrected) size
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,                                  -- of exact stored bytes
  created_at TEXT NOT NULL                               -- ISO-8601 UTC
);

CREATE TABLE detection_runs (
  id TEXT PRIMARY KEY,
  media_id TEXT NOT NULL REFERENCES media(id) ON DELETE RESTRICT,
  model_name TEXT NOT NULL, model_sha256 TEXT NOT NULL,
  config_json TEXT NOT NULL,         -- canonical JSON: input size, conf, nms, runtime version
  detections_json TEXT NOT NULL,     -- [{class_id,label,score,box:[x1,y1,x2,y2]}] clipped, canonical pixels
  detection_count INTEGER NOT NULL,
  inference_ms REAL NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE experiments (
  id TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('draft','saved')),
  original_media_id TEXT NOT NULL REFERENCES media(id) ON DELETE RESTRICT,
  derived_media_id  TEXT NOT NULL UNIQUE REFERENCES media(id) ON DELETE RESTRICT,
  transform_type TEXT NOT NULL CHECK (transform_type IN ('brightness','contrast','blur')),
  transform_params TEXT NOT NULL,
  baseline_run_id   TEXT NOT NULL REFERENCES detection_runs(id) ON DELETE RESTRICT,
  experiment_run_id TEXT NOT NULL UNIQUE REFERENCES detection_runs(id) ON DELETE RESTRICT,
  comparison_json TEXT NOT NULL,
  notes TEXT CHECK (notes IS NULL OR length(notes) <= 2000),
  created_at TEXT NOT NULL, saved_at TEXT
);

CREATE TABLE integrity_references (
  id TEXT PRIMARY KEY,
  label TEXT NOT NULL CHECK (length(label) BETWEEN 1 AND 120),
  sha256 TEXT NOT NULL CHECK (length(sha256) = 64),     -- preserved even if source media is deleted
  source_media_id TEXT REFERENCES media(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE integrity_checks (
  id TEXT PRIMARY KEY,
  reference_id TEXT NOT NULL REFERENCES integrity_references(id) ON DELETE RESTRICT,
  candidate_name TEXT NOT NULL,
  candidate_sha256 TEXT NOT NULL,
  candidate_size INTEGER NOT NULL,
  result TEXT NOT NULL CHECK (result IN ('match','mismatch')),
  created_at TEXT NOT NULL
);
```

**Relationships:**
- An original media row has 0 or more derived rows.
- A media row has 0 or more detection runs.
- An original image and its baseline run can be **shared** by several experiments.
- Each experiment exclusively owns its derived image and its experiment run, which the `UNIQUE` constraints enforce.
- An integrity reference has 0 or 1 source media and 0 or more checks.

**Connection settings:**
- `PRAGMA foreign_keys = ON`, `journal_mode = WAL` and `busy_timeout = 5000`.
- Writes use `BEGIN IMMEDIATE`.

**Indexes:**
- `experiments(status, created_at)`.
- `experiments(original_media_id)`.
- `experiments(baseline_run_id)`.
- `detection_runs(media_id)`.
- `integrity_references(source_media_id)`.
- `integrity_checks(reference_id)`.

**Baseline reuse key:** `media_id + model_sha256 + config_json` (canonical JSON, keys sorted) must match exactly.

#### 3.6.2 Deletion procedure (one `BEGIN IMMEDIATE` transaction)

**Deleting an experiment E**, where O is its original, D its derived image, R_e its experiment run and R_b its baseline run:

1. Delete the row E.
2. Delete R_e and every detection run on D, then delete D. These belong to E alone, which `UNIQUE` guarantees.
3. If **no other experiment** (draft or saved) references R_b, delete R_b.
4. If **no other experiment** references O:
   1. Delete O's remaining detection runs.
   2. Delete O. `integrity_references.source_media_id` becomes `NULL` automatically, so the **reference hash and its check history are kept**.
5. COMMIT. Then delete the collected files (`missing_ok`). A failure to delete a file is logged, and the file is collected later by the orphan sweep.

**Failure rules:**
- If any database error occurs, roll back and keep all files. The database is the source of truth.
- Integrity references and checks are never deleted by the MVP.

**Experiment creation is all or nothing:**
1. Decoding, transformation, both inferences and the comparison run first.
2. Acquire the SQLite write lock (`BEGIN IMMEDIATE`), then write the derived PNG and preview as `.tmp-<uuid>` files.
3. Insert rows → rename the temporary files to their final names → `COMMIT`.
4. On any exception: roll back and remove the temporary or renamed files.

Uploads follow the same pattern.

#### 3.6.3 Startup retention

Startup cleanup runs in three independent phases. Each database deletion has its own write transaction.

1. **Drafts:** delete draft experiments with `created_at` older than 24 h, using the procedure in 3.6.2. Recheck status and age inside the deletion transaction so a draft saved after candidate selection is preserved.
2. **Unsaved uploads:** remove original media older than 24 h that no experiment references, together with their detection runs. Reference hashes are kept through `SET NULL`.
3. **Orphan sweep:** delete files in `data/media` that no media row references, and stale `.tmp-*` files, if they are older than 1 h. The reference scan and removal run under the same SQLite write lock used by file writers; the age margin preserves recent leftovers.

**Safety rules:**
- Missing files are tolerated.
- If a phase cannot read its candidates, it skips deletion and logs the failure. Later phases continue using their own eligibility checks.
- Saved experiments and everything they reference are never eligible.

#### 3.6.4 Required tests (AC10, `test_retention.py`)

1. Create two experiments on the same original and save both.
2. Delete one.
3. The other is fully retrievable, and its original, preview and baseline run still exist.
4. Delete the second. The original and baseline are then removed.
5. Back-date drafts and uploads, then run the startup cleanup. Saved experiments are intact and eligible items are gone.
6. Register a reference from an upload and let the cleanup remove that upload. The reference hash and its checks are still returned, with `source_media_id = null`.
7. Simulate a file-deletion failure. The database is still consistent, and the orphan sweep later removes the file.

### 3.7 API (prefix `/api`)

#### 3.7.1 Endpoints

| Method and path | Request | Response |
|---|---|---|
| `GET /health` | – | `200 {status, model:{name, sha256, loaded}, demo_available}` |
| `POST /media?filename=<name>` | **Raw body** (the image bytes) | `201 Media {id, display_name, format, width, height, size_bytes, sha256, created_at}` |
| `GET /media/{id}` | – | `200 Media` |
| `GET /media/{id}/preview` | – | `200 image/jpeg`: oriented, metadata-free preview (long edge 2048 px or less), `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`. **Original bytes are not served by any display endpoint** |
| `POST /media/{id}/detections` | – | `200 DetectionRun {id, media_id, model, config, detections[], count, inference_ms, created_at}`. Returns the existing run if one matches the 3.6.1 reuse key |
| `POST /experiments` | `{media_id, transform:{type, value}}` | `201 Experiment` (draft). `media_id` must be an original. Reuses a baseline run only if the 3.6.1 key matches |
| `PATCH /experiments/{id}` | `{status:"saved", notes?}` | `200 Experiment` (idempotent if already saved) |
| `GET /experiments` | `?limit=20&offset=0` | `200 {items: ExperimentSummary[], total}` (saved only) |
| `GET /experiments/{id}` | – | `200 Experiment` |
| `DELETE /experiments/{id}` | – | `204` (procedure 3.6.2) |
| `POST /integrity/references` | `{label, media_id}` **or** `{label, sha256}` (exactly one) | `201 Reference` |
| `GET /integrity/references` | – | `200 Reference[]` |
| `GET /integrity/references/{id}` | – | `200 Reference` with `checks[]` |
| `POST /integrity/references/{id}/verify?filename=<name>` | Raw body (any file type, up to 10 MB) | `200 Check {result, reference_sha256, candidate_sha256, candidate_size}` |

#### 3.7.2 Validation and errors

**Error body:** always `{"error": {"code": "...", "message": "..."}}`. FastAPI's default bodies are replaced by handlers:
- `RequestValidationError` → 422 `VALIDATION_ERROR`. The message names the fields only.
- Starlette `HTTPException` → mapped codes, for example 404 `NOT_FOUND` and 405 `METHOD_NOT_ALLOWED`.
- Any unhandled exception → 500 `INTERNAL_ERROR`, logged with its trace on the server only.

| Status | Codes |
|---|---|
| 400 | `INVALID_HOST` (Host header malformed or not in the allowlist), `INVALID_ORIGIN` (malformed Origin header), `BAD_REQUEST` (malformed `Content-Length`) |
| 403 | `CROSS_ORIGIN_REJECTED` (state-changing request from another origin or `Sec-Fetch-Site: cross-site`) |
| 404 | `NOT_FOUND` (record, route, or a media file missing on disk) |
| 405 | `METHOD_NOT_ALLOWED` |
| 413 | `PAYLOAD_TOO_LARGE`: over 10 MB for uploads and verification, over 64 KB for JSON bodies. Applies with or without `Content-Length` |
| 415 | `UNSUPPORTED_FORMAT`: not JPEG/PNG. The message mentions HEIC/WebP export |
| 409 | `CONFLICT`: the baseline detection run was deleted while an experiment was being computed (retrying computes a new baseline) |
| 422 | `VALIDATION_ERROR`, `FORMAT_MISMATCH` (extension ≠ content), `CORRUPTED_IMAGE`, `DIMENSIONS_OUT_OF_RANGE` |
| 503 | `MODEL_UNAVAILABLE`, `SERVER_BUSY` |
| 500 | `INTERNAL_ERROR` |

**Validation rules:**

| Rule | Detail |
|---|---|
| Identifiers | Path IDs are typed as UUID, so a malformed ID returns 422 |
| Pagination | `limit` integer from 1 to 100 (default 20). `offset` integer from 0 to 9,223,372,036,854,775,807 (SQLite signed 64-bit maximum; default 0) |
| Transform | Discriminated union on `type`. `value` is finite (`allow_inf_nan=False`) and within the FR05 range for its type |
| `sha256` | Matches `^[0-9a-fA-F]{64}$` and is stored in lowercase |
| Reference source | Exactly one of `media_id` and `sha256` is given (model validator). `media_id` must exist |
| Lengths | `label` 1–120 characters after trimming. `notes` up to 2000 characters |
| File name | The `filename` query is up to 255 characters, sanitised for display, and only its extension is used, for the consistency check |

### 3.8 Security boundaries

| Boundary | Control |
|---|---|
| Network | Local Uvicorn binds to `127.0.0.1`. Azure binds within the managed hosting environment. There is no built-in authentication, so the backend must **never be exposed directly to untrusted callers**. Hosted demos require an external authentication and access boundary |
| Host and origin | Host header must parse and name an allowed host (`localhost`, `127.0.0.1`). State-changing requests that carry an Origin must match the API's own origin or an explicitly allowed one, compared by scheme, host and port (default: the Angular development server `http://localhost:4200` and `http://127.0.0.1:4200`). `null`, other ports and other schemes are rejected (403); malformed values get 400. No CORS headers, no wildcards |
| Mobile access | A phone's `localhost` is the phone itself, so it cannot reach the PC that way. Under WSL2, LAN access additionally needs Windows-side forwarding and a firewall rule. Use an authenticated HTTPS environment for remote access |
| Request size | ASGI middleware runs before routing and parsing:<br>• rejects `Content-Length` over the limit with 413 without reading the body;<br>• when there is no or an untrustworthy `Content-Length`, counts bytes as they arrive and stops at the first body event exceeding the limit;<br>• limits: 10 MB for upload and verify, 64 KB for everything else.<br>No multipart parsing, no spooled temporary files |
| Content validation | Order:<br>1. magic bytes;<br>2. extension consistency;<br>3. Pillow `open` (lazy, header only) for format and size;<br>4. pixel limit, with `Image.MAX_IMAGE_PIXELS = 36_000_000` and `DecompressionBombWarning` treated as an error;<br>5. full decode;<br>6. EXIF transpose.<br>OpenCV only ever receives the validated, decoded array |
| Files | Saved as `<uuid4>` names in `data/media`. Client names are never used in paths. Resolved paths are checked to stay inside the data folder. Temporary files are deleted on any failure. On POSIX, the data folder (images and database) is set to owner-only access (`0700`) at every startup. On Windows, startup restricts the dedicated storage tree to the current account via protected ACLs (both native Windows ACL regression tests passed); local callers are not authenticated on either platform |
| Processing | Semaphore for heavy work (3.4). Fixed parameter ranges |
| Data | Parameterised SQL only. JSON columns written only by the server. Length-limited text, escaped by Angular's normal binding |
| Errors | Generic messages to the client. Traces, paths and library messages are logged on the server only |
| Privacy | Originals are kept byte-exact and **may contain EXIF/GPS**, and the UI says so. EXIF is not extracted to the database. Previews and derived PNGs are metadata-free. Originals are not served by display endpoints. Candidate files from verification are never stored. Startup retention |
| PWA cache | The service worker caches only the app shell. `/api/**` is excluded (no `dataGroups`), and API responses use `Cache-Control: no-store`. A service worker needs a secure context: `localhost` works, plain-HTTP LAN does not, and the app works without it |
| Response headers | App pages and files: Content Security Policy `default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`, plus `nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`. Only same-origin scripts run: the production build has critical-CSS inlining switched off, so `index.html` contains no inline script. Inline styles are allowed because Angular inserts component styles at runtime. API responses: `default-src 'none'; frame-ancestors 'none'`, `nosniff`, `no-store` |
| API documentation | The OpenAPI schema is served at `/api/openapi.json`. The Swagger UI and ReDoc pages are switched off, because they load third-party scripts from a CDN onto the app's origin |
| Demonstration | The production build can include a same-origin MP4. The health endpoint advertises its presence, and the browser uses native range-capable playback. The MP4 is outside the service-worker asset groups |
| Secrets and Git | None needed. `.env`, private development files and local tool configuration are gitignored. Staged files are reviewed before every commit |

### 3.9 Detection matching algorithm

1. **Input:** detections from the baseline and the experiment, already clipped. Boxes with zero area or invalid coordinates (`x2 ≤ x1` or `y2 ≤ y1`) are removed before matching and counted as "invalid" in the result.
2. **Ordering:** baseline detections are sorted by `(score desc, class asc, x1, y1, x2, y2 asc, original index asc)`.
3. **Matching:**
   1. Each baseline detection takes the **unmatched** experiment detection of the **same class** with the highest IoU, provided the IoU is at least 0.5.
   2. Ties are broken by higher experiment score, then lower experiment index.
   3. A matched detection is never reused, so matching is one-to-one.
4. **IoU:** `inter / union`. If the union is 0, the IoU is 0.
5. **Output:**
   - matched pairs, with the IoU and the change in score;
   - baseline-only detections;
   - experiment-only detections;
   - per-class counts.
   Empty inputs give empty lists and zero counts.
6. **Wording:**
   - A match means spatial correspondence between two predictions. It does **not** confirm object identity or measured accuracy.
   - An unmatched baseline detection is reported as "Not detected after transformation".
   - Nothing is described as model failure.

---

## 4. Interface design

### 4.1 Visual identity: Aurora Vision

**Aurora Vision**
- **Bright throughout.** Ice-white and lavender surfaces, with electric-blue, ultraviolet, cyan and restrained pink accents. No dark panels.
- **Gradients carry hierarchy.** A blue-to-violet gradient marks primary actions and completed steps. An aurora border (blue, indigo, violet, pink) marks the step that holds the next action, and the comparison viewer.
- **Component patterns.** Cards, progress indicators, upload controls and comparison views use a shared set of surfaces, borders and focus styles. Visual references are credited in the project notice where applicable.

| Category | How Optivaryn uses it |
|---|---|
| Card | Inset cards: a lavender shell holds the title and footnote; content sits on a raised white card inside |
| Banner | The Lab progress banner: current task, a short instruction, and four aurora progress segments |
| File Upload, Attachment | A drop area with a "Select image" button; the chosen file becomes an attachment row (thumbnail, name, size, Replace); integrity references are attachment rows |
| Empty State | An icon tile over a fanned stack, a title, guidance and a real action |
| Button | Gradient primary; white outline secondary; soft-tinted "soft" and danger buttons |
| Badge, Alert, Notification, Dialog | Status badges in results and checks; tinted alerts with icon tiles; a live task notification; a dialog with an icon tile |
| Slider, Tabs, Accordion, Pagination | Ranges with an aurora-filled track; tab pills in a recessed track (navigation and choices); bordered accordion rows; pill pagination |

- **The floating header** is a rounded, translucent bar on desktop. On phones it becomes a top bar plus a bottom tab bar.
- **The comparison viewer** is a white card with an aurora border. The image sits in a lavender specimen well with a measurement grid and four corner marks.
- **Installable identity:** the app icon, favicon and Apple touch icon are the header's brand mark (a viewfinder with a central lens), stroked with the same aurora gradient (`#3B82F6` → `#8B5CF6` → `#D946EF`) on an ice-white `#F4F7FF` tile. The maskable icon keeps the mark inside the 80 % safe zone. The manifest `theme_color` and `background_color` and the `theme-color` meta tag are `#F4F7FF`, so the installed app's title bar and splash screen match the page.

**Palette (given by the creator):**

| Colour | Value | Where it is used |
|---|---|---|
| Ice white | `#F4F7FF` | Page background |
| Soft lavender | `#E8E7FC` (shells `#F1F2FE`, wells `#EEF0FD`) | Card shells, recessed tracks, specimen well |
| Deep sapphire | `#172554` | Primary text; the small tiles behind legend swatches |
| Electric blue, royal indigo, ultraviolet, aurora pink | `#3B82F6` `#6366F1` `#8B5CF6` `#D946EF` | Aurora gradient: hairlines, the current-step border, the brand mark, empty-state rings, the slider track |
| Neon cyan | `#06E6F5` | Matched boxes drawn on the photo, with a thin dark halo so the lines stay visible on light image areas |
| Aurora pink | `#D946EF` | "Newly detected" boxes drawn on the photo |
| Mint | `#2DD4BF` | "Model loaded" status dot |

**Text-safe values derived from the palette.** On white, the palette colours measure 1.5–4.5:1, below the AA minimum of 4.5:1 for text:
- Text accent and focus: `#4F46E5` (5.2:1).
- Primary-button gradient: `#2563EB` → `#4F46E5` → `#7C3AED`, with white text (≥ 5.2:1).
- Secondary and muted text: `#3B4675` and `#5A6391` (≥ 4.76:1).
- Control borders: `#737BAD` (≥ 3.34:1, WCAG 1.4.11).
- Success, warning and error: `#0D6B63`, `#9A4A06` and `#B91C1C` (≥ 5.1:1).
- Status badges: matched `#155E75`, lost `#9A4A06` and new `#86198F`, each on its own 12 % tint (≥ 5.7:1).
- Overlay labels use `#0A0F2C` on cyan, amber and pink (≥ 5.4:1).
- Legend swatches show each line on a deep-sapphire tile, so the neon lines meet 3:1 on a light page.
- Overlay labels are kept inside the image's bounds.

All values were checked against every surface they appear on.

- **Fonts:** IBM Plex Sans for interface text. IBM Plex Mono for numbers, hashes and parameters.

### 4.2 Navigation

There are three destinations: **Lab · Integrity · History**.

| Device | Navigation |
|---|---|
| Desktop and tablet | Top bar |
| Phone | Fixed bottom tab bar using `env(safe-area-inset-bottom)` |

### 4.3 Layouts

**Desktop (1024 px and wider):**
```
┌──────────────┬────────────────────────────────┬───────────────┐
│ 1 Image      │                                │ Results       │
│ 2 Transform  │       COMPARE VIEWER           │ counts, match │
│   type/value │  slider | side-by-side         │ per-class     │
│   [Run ▶]    │  overlay toggles               │ time · model  │
│              │                                │ [Save]        │
└──────────────┴────────────────────────────────┴───────────────┘
```

- **Tablet (600–1023 px, Android tablet and iPad):** the viewer spans the full width on top, with Controls and Results as two columns below.
- **Phone (under 600 px):** applies to Android and iPhone.
  - A single column of steps: Image, then Detect, Transform, Compare and Save.
  - A sticky main action button. Page content gets bottom padding equal to the button + tab bar + safe-area inset, so **nothing is hidden underneath**.
  - Result sections that can be collapsed.
  - The upload picker offers the camera through `accept="image/jpeg,image/png"`.
  - **HEIC is not assumed to be converted.** The client checks the file's type and extension and shows the FR01 message straight away. The server check remains authoritative.
- **Upload notice:** "Your original file is stored unchanged for integrity checking and may contain embedded metadata (for example location)."

### 4.4 Comparison interactions

**Slider:**
- A **native `<input type="range">`** (0–100, `aria-label="Comparison position"`) sits over the layered images and sets the `clip-path` of the top image.
- The native control provides keyboard, screen-reader and touch behaviour.
- It is styled with a 44 px thumb.
- `touch-action: pan-y` on the viewer, so a horizontal drag moves the slider and a vertical drag scrolls the page.

**Alignment:**
- The image and the SVG overlay share one container with `aspect-ratio: width / height` from the canonical size.
- The SVG `viewBox` is `0 0 width height`, and the preview has the same orientation and aspect ratio, so boxes stay aligned for portrait, landscape and EXIF-rotated photos.

**Detection boxes:**
- Matched: solid (cyan on the photo).
- Not detected after transformation: dashed (amber on the photo).
- Newly detected: dotted (pink on the photo).
- Line style carries the meaning, so status never depends on colour alone.
- Line style plus a text label means status never depends on colour alone.

**Interaction and wording:**
- Selecting a result row highlights its box, and the reverse also works.
- Summary example: "After blur σ 4.0: 2 of 4 baseline detections matched. *person* (0.91) and *bicycle* (0.62): not detected after transformation."
- Fixed footnote: "Confidence is the model's score, not measured accuracy. Matches show where predictions overlap; they do not confirm object identity."

**Processing state:**
- A skeleton placeholder with "Running YOLOX-S on CPU…" and a real elapsed timer.
- Announced through `aria-live="polite"`.

### 4.5 Integrity page

- **Register:** pick an uploaded image or paste a hash (exactly one), and add a label.
- **Verify:** choose a reference, then pick or drop a file.
- **Match:** green check, **MATCH**, "The file is byte-identical to the reference."
- **Mismatch:** amber, **MISMATCH**, "The file bytes differ from the reference. This does not by itself show deliberate tampering."
- Hashes are shown in monospace with `overflow-wrap: anywhere`, so 64 characters wrap inside the card at 360 px instead of overflowing.
- A history of checks appears under each reference. It is kept even if the source image is removed.

### 4.6 History

- **List:** paged cards with a thumbnail (preview), the transformation and its value, the change in detection count, and the date.
- **Detail:** the same viewer and results in read-only form, plus notes, related integrity checks, and delete with confirmation. The confirmation explains that shared images used by other experiments are kept.

### 4.7 Accessibility

- `:focus-visible` rings.
- Full keyboard operation.
- Focus is never left on the page body after an action: when a completed action removes or disables the focused control, focus moves to the next action (Run detection after upload, Open in history after save, the verify input after registering or verifying). Focus the user has already moved elsewhere is left alone, and nothing happens after the user has left the page.
- Overlapping requests cannot mix up what is shown: on Integrity and History detail only the latest selection's response is applied, and a verification result is shown only for the reference it was made against.
- Escape closes the delete dialog, except while a delete is in progress.
- Touch targets of 44 px or more.
- `prefers-reduced-motion` respected.
- Descriptive `alt` text.
- An icon and text accompany every colour-coded status.
- `lang="en"`.
- Labelled form controls.
- Errors announced through `role="alert"`.

---

## 5. Known limitations

- **Detection scope:** limited to the 80 COCO classes. No accuracy is measured, because there is no ground truth.
- **Single user or restricted hosted demonstration.** No built-in authentication or per-user isolation, so not suitable for unrestricted public exposure. Hosting-layer controls are required; see the [Azure deployment guide](docs/azure-deployment.md).
- **Formats:** JPEG and PNG only. No HEIC, WebP or video.
- **Metadata:** stored originals may contain EXIF/GPS. They are stored on the backend host and never served for display.
- **Retention:** runs only at startup. Expired drafts persist until the next restart.
- **Timing and reproducibility:**
  - Inference time depends on the machine.
  - Results are expected to be identical on the same machine and runtime version, but are not guaranteed across different CPUs or runtime versions.
- **Weights licensing:** the weights have no explicit licence of their own, and COCO dataset provenance is uncertain (section 3.1.1).
- **Devices:** Android and iPhone support is unverified pending physical-device testing.

## 6. Performance and scalability

A 6000 × 6000 test image processed with Gaussian blur (σ 10) took 1.74 s for the experiment and reached 866 MB peak resident memory on the development machine. The process with the model loaded used approximately 354 MB before that experiment. These are local observations. Hosted capacity must account for the runtime, request buffering and platform overhead.

Heavy image operations share one admission gate per process. Run one worker and one instance for the current design so each request shares that gate and uses the same SQLite database and media directory. SQLite uses WAL, short explicit transactions and a busy timeout. Persistent installations require storage with supported SQLite locking and shared-memory semantics. Any future multi-user or multi-instance design needs a separate review of authentication, data isolation, persistence and resource limits.

## Hosted deployment status

On 10 December 2026, Optivaryn v0.1.0 was successfully deployed to Azure App Service (Linux, Python 3.12, Basic B1, South Africa North). An authorised Microsoft Entra sign-in reached the live interface, which reported the YOLOX-S model loaded. The hosted demonstration is access-restricted and available by arrangement. Cloud acceptance testing is in progress: an image upload attempt was unsuccessful; the cause is not yet established. Full hosted workflow, negative access, playback and resource testing remain outstanding.

The deployment package, startup configuration and verification procedure are defined in the [Azure deployment guide](docs/azure-deployment.md). The [Verify Optivaryn workflow](https://github.com/Jeneane-jvv/optivaryn/actions/runs/48418115342) passed on the deployed source commit. Local performance observations above are not Azure performance measurements.
