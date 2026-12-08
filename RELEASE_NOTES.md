# Optivaryn v0.1.0

**Visual Intelligence & Reliability Laboratory**

Created by **Jeneane Jansen van Vuuren**.

Initial portfolio release for controlled image experimentation, computer vision comparison and digital file integrity verification.

## Included functionality

- Local YOLOX-S object detection on JPEG and PNG images, with configurable confidence filtering and recorded model settings.
- Brightness, contrast and Gaussian blur transformations on copies; original file bytes are preserved.
- Interactive before-and-after and side-by-side comparison, with prediction matching, counts and confidence changes.
- Saved experiment history, notes and shared-reference-safe deletion.
- SHA-256 reference registration, file match/mismatch verification and verification history.
- Responsive PWA interface, keyboard-accessible controls and narrated product demonstration.
- Bounded uploads, request-origin checks, SQLite-backed storage, platform-specific filesystem protections and automated regression suites.

## Verification evidence

| Check | Observed result |
| --- | --- |
| Windows backend regression before final pagination and retention corrections | 212 passed, 0 failed |
| Native Windows storage permission tests | 2 passed (included in the backend total above) |
| Frontend regression after final functional corrections | 45 passed, 0 failed |
| Production frontend build after final functional corrections | Successful |
| Desktop acceptance | Image upload, inference, transformation, comparison, save, History retrieval, Integrity MATCH and MISMATCH demonstrated |

The final backend suite contains 217 test cases; its complete result must be confirmed before tagging. The prior backend run reported one dependency deprecation warning. This evidence concerns the software's tested behaviour, not model accuracy.

## Release boundary

Local, trusted single-user demonstration only. The detector may miss or misclassify objects; no formal accuracy benchmark exists. API authentication and per-user isolation are not implemented. Hosted deployment requires authentication, access restriction and separate verification. Physical-device mobile testing is outstanding. Third-party attribution and model provenance are documented in [NOTICE](NOTICE) and the [technical specification](DESIGN_SPECIFICATION.md).

See the [README](README.md) for the demonstration, setup and operating instructions.
