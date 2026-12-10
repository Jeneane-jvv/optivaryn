# Optivaryn v0.1.0

**Visual Intelligence & Reliability Laboratory**

Created by **Jeneane Jansen van Vuuren**.

Initial portfolio version for controlled image experimentation, computer vision comparison and digital file integrity verification. Cloud-hosted demonstration deployed; final hosted acceptance and formal release tagging are pending.

## Included functionality

- Local YOLOX-S object detection on JPEG and PNG images, with configurable confidence filtering and recorded model settings.
- Brightness, contrast and Gaussian blur transformations on copies; original file bytes are preserved.
- Interactive before-and-after and side-by-side comparison, with prediction matching, counts and confidence changes.
- Saved experiment history, notes and shared-reference-safe deletion.
- SHA-256 reference registration, file match/mismatch verification and verification history.
- Responsive PWA interface, keyboard-accessible controls and narrated product demonstration.
- Bounded uploads, request-origin checks, SQLite-backed storage, platform-specific filesystem protections and automated regression suites.

## Verification evidence

Verified deployment source: commit `e97ca27`. See the [Verify Optivaryn workflow](https://github.com/Jeneane-jvv/optivaryn/actions/runs/48418115342) and [CodeQL workflow](https://github.com/Jeneane-jvv/optivaryn/actions/runs/48418115442).

| Check | Observed result |
| --- | --- |
| Backend regression (Linux CI) | Passed |
| Frontend regression and production build (Windows and Linux CI) | Passed |
| Deployment package validation (Windows and Linux CI) | Passed |
| Linux packaged startup smoke test | Passed: model loaded, frontend served and video range response verified |
| CodeQL workflow | Successful |
| Local desktop acceptance | Image upload, inference, transformation, comparison, save, History retrieval, Integrity MATCH and MISMATCH demonstrated |
| Azure deployment and startup (10 December 2026) | Successful |
| Authorised Azure sign-in and live interface | Demonstrated; model reported loaded |
| Cloud image upload | Unsuccessful test attempt; cause not yet established |
| Full cloud acceptance | Pending |

These results describe tested software behaviour, not measured recognition accuracy. They do not establish the absence of vulnerabilities.

## Deployment engineering

The cross-platform ZIP packager, Git LF enforcement for shell scripts, archive validation and extracted Linux startup smoke test correct the observed deployment failures involving Windows-style ZIP paths and CRLF shell scripts. The Azure startup command uses the Oryx application path. See the [Azure deployment guide](docs/azure-deployment.md).

## Release boundary

Trusted local single-user operation or a restricted hosted demonstration only. The detector may miss or misclassify objects; no formal accuracy benchmark exists. API authentication and per-user isolation are not implemented. Hosted deployment requires external authentication and access restrictions. Temporary Azure storage is not durable. Physical-device mobile testing and full hosted acceptance remain outstanding. Third-party attribution and model provenance are documented in [NOTICE](NOTICE) and the [technical specification](DESIGN_SPECIFICATION.md).

See the [README](README.md) for the demonstration, setup and operating instructions.
