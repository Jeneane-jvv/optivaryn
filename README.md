# Optivaryn

**Visual Intelligence & Reliability Laboratory**

Designed and developed by **Jeneane Jansen van Vuuren**

*Analyse. Experiment. Compare. Verify.* · v0.1.0

Optivaryn is a full-stack application for investigating how image conditions affect computer vision predictions and verifying digital file integrity against trusted references. It brings controlled visual experiments, local AI inference and SHA-256 verification into a single workspace.

## Project status

On 10 December 2026, Optivaryn v0.1.0 was successfully deployed to Azure App Service (Linux, Python 3.12, Basic B1, South Africa North). An authorised Microsoft Entra sign-in reached the live interface, which reported the YOLOX-S model loaded. The hosted demonstration is access-restricted and available by arrangement. Cloud acceptance testing is in progress: an image upload attempt was unsuccessful; the cause is not yet established. Full hosted workflow, negative access, playback and resource testing remain outstanding.

The deployed source is commit `e97ca27`. The [Verify Optivaryn workflow](https://github.com/Jeneane-jvv/optivaryn/actions/runs/48418115342) passed the backend and frontend verification, Windows/Linux packaging and Linux packaged startup smoke test. The [CodeQL workflow](https://github.com/Jeneane-jvv/optivaryn/actions/runs/48418115442) also completed successfully. These checks do not establish full cloud acceptance or model accuracy.

## Project demonstration

[![Watch the Optivaryn narrated demonstration](docs/screenshots/lab-comparison.png)](frontend/public/optivaryn-demo.mp4?raw=true)

**[Watch the narrated demonstration (MP4, 72 seconds)](frontend/public/optivaryn-demo.mp4?raw=true)** — narrated by Jeneane Jansen van Vuuren. Click the preview or link to open the video (browser playback or download). The video is also available through **Watch Demo** in the application footer.

## What Optivaryn solves

| Real-world problem | Optivaryn's approach |
| --- | --- |
| Computer vision predictions can change under different lighting or image quality. | Apply controlled brightness, contrast and blur transformations and compare predictions. |
| AI predictions can be uncertain or inconsistent. | Inspect detection boxes, confidence scores, matched, lost and newly detected predictions. |
| A digital file may change without obvious visual differences. | Compare SHA-256 fingerprints against a trusted reference. |
| Visual experiments are difficult to reproduce without a record of the settings. | Save results, transformation parameters, model settings and notes for later inspection. |

## Features

- **Lab:** upload JPEG or PNG images, run local YOLOX-S detection and compare the original with a transformed copy using a before-and-after slider or side-by-side view.
- **Integrity:** register a trusted image or SHA-256 fingerprint, verify candidate files and review match/mismatch history.
- **History:** save, retrieve and delete experiments while retaining media that other saved records still use.
- **Responsive interface:** Angular progressive web application with keyboard-accessible controls and an offline application shell.
- **Local inference:** CPU-based inference on the backend host (local or cloud); no external AI API or API key is required.

### Integrity verification

![SHA-256 verification with a match and prior mismatch](docs/screenshots/integrity-verification.png)

### Experiment history

![Saved comparison with detection counts and confidence changes](docs/screenshots/history-detail.png)

The demonstration and screenshots use illustrative test images, not customer records.

## Technology and architecture

| Layer | Technology |
| --- | --- |
| Frontend | Angular 22, TypeScript, PWA |
| Backend | Python 3.12, FastAPI, Uvicorn |
| Computer vision | YOLOX-S, ONNX Runtime, OpenCV, Pillow, NumPy |
| Storage | SQLite and local media storage |
| Verification | SHA-256, Pytest, Vitest, GitHub Actions |

```mermaid
flowchart LR
    UI[Angular PWA] -->|Same-origin REST API| API[FastAPI]
    API --> CV[Image processing]
    CV --> AI[YOLOX-S / ONNX Runtime]
    API --> DB[(SQLite)]
    API --> FS[Local media storage]
```

See the [technical specification](DESIGN_SPECIFICATION.md) for the architecture, API contracts, detection comparison algorithm and data model.

## Run locally

Requirements: Python 3.12, a compatible Node.js 24 release (24.15 or newer within the 24.x line), npm and network access for the initial dependency and model downloads. Use a trusted single-user machine and a dedicated local storage directory. The application does not require API credentials.

### Windows — PowerShell

From the repository root, run each command in order (stop if a command fails):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\backend\requirements-dev.txt
Push-Location .\backend; try { ..\.venv\Scripts\python.exe -m scripts.download_model } finally { Pop-Location }
npm.cmd --prefix .\frontend ci
npm.cmd --prefix .\frontend run build
Push-Location .\backend; try { ..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-server-header } finally { Pop-Location }
```

### Linux / WSL

From the repository root:

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m scripts.download_model
cd ../frontend
npm ci
npm run build
cd ../backend
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-server-header
```

Open **http://127.0.0.1:8000/lab** in a browser. Keep the server running while using the application; press Ctrl+C to stop it.

The model downloader verifies the pinned SHA-256 and checks the CPU inference signature. Model weights are downloaded separately rather than bundled in the repository.

### Configuration

| Environment variable | Default / purpose |
| --- | --- |
| `OPTIVARYN_CONFIDENCE_THRESHOLD` | `0.25`; accepts values greater than 0 and up to 1 |
| `OPTIVARYN_DATA_DIR` | `backend/data`; dedicated local storage |
| `OPTIVARYN_MODELS_DIR` | `backend/models` |
| `OPTIVARYN_FRONTEND_DIR` | `frontend/dist/optivaryn/browser` |
| `OPTIVARYN_ALLOWED_HOSTS` | `localhost,127.0.0.1` |
| `OPTIVARYN_ALLOWED_ORIGINS` | `http://localhost:4200,http://127.0.0.1:4200`, in addition to the API's own origin |

Use absolute paths for storage overrides. Set the confidence threshold before starting the backend; for example, in PowerShell use `$env:OPTIVARYN_CONFIDENCE_THRESHOLD = "0.60"`. A higher threshold can suppress incorrect predictions but can also remove correct ones. It does not change the model's learned recognition capabilities. New runs record the effective threshold.

## Testing and verification

Run these commands from the repository root after setup.

**Windows:**

```powershell
Push-Location .\backend; try { ..\.venv\Scripts\python.exe -m pytest -q } finally { Pop-Location }
npm.cmd --prefix .\frontend test -- --watch=false
npm.cmd --prefix .\frontend run build
```

**Linux / WSL:**

```sh
(cd backend && .venv/bin/python -m pytest -q)
(cd frontend && npm test -- --watch=false)
(cd frontend && npm run build)
```

Automated tests cover image validation, inference, transformations, matching, API guards, retention, storage permissions, integrity and frontend state. The model file must be present to exercise real inference. Manual desktop checks have demonstrated the Lab, saved History and Integrity match/mismatch workflows. The release notes record the verification evidence and outstanding checks.

## Scope and limitations

- YOLOX-S covers 80 COCO classes. Incorrect classifications and missed detections are possible; confidence is not measured accuracy. There is no ground-truth accuracy benchmark. The pinned model's exact colour-channel contract has not been independently established.
- Integrity verifies file bytes against a supplied reference; it does not establish authenticity, intent or provenance.
- Image analysis supports JPEG and PNG up to 10 MiB and 36 megapixels. Original uploads retain their bytes and may contain location metadata; use non-sensitive files.
- The application is intended for a trusted single-user environment or a restricted hosted demonstration. It has no built-in API authentication or per-user data isolation. Do not expose its backend directly to untrusted callers.
- The offline PWA loads the application shell; inference, history and verification require the backend. Physical-device mobile compatibility has not been verified.
- The Azure demo uses hosting-layer Microsoft Entra authentication and IP access restrictions. Runtime storage is temporary: history can disappear after restart or instance replacement. Full cloud acceptance and negative access tests are pending. See the [Azure deployment guide](docs/azure-deployment.md).

See [security guidance](SECURITY.md) and [release notes](RELEASE_NOTES.md).

## Licence and attribution

Copyright © 2026 Jeneane Jansen van Vuuren. All rights reserved for original Optivaryn material. No repository-wide open-source licence has been selected. Third-party components retain their respective licences; see [NOTICE](NOTICE). YOLOX-S weights are acquired separately from the pinned OpenCV Zoo distribution; upstream weight-licence provenance remains unverified (see [licensing position](DESIGN_SPECIFICATION.md#311-licensing-position)).
