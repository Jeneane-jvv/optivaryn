-- Optivaryn schema (DESIGN_SPECIFICATION.md 3.6.1). Timestamps are ISO-8601 UTC.
-- Foreign keys use RESTRICT so shared data is only removed by the explicit
-- deletion procedure in media.py. Reference hashes survive media deletion.

CREATE TABLE IF NOT EXISTS media (
  id            TEXT PRIMARY KEY,
  kind          TEXT NOT NULL CHECK (kind IN ('original', 'derived')),
  parent_id     TEXT REFERENCES media(id) ON DELETE RESTRICT,
  display_name  TEXT NOT NULL,
  stored_name   TEXT NOT NULL UNIQUE,
  preview_name  TEXT NOT NULL UNIQUE,
  format        TEXT NOT NULL CHECK (format IN ('jpeg', 'png')),
  width         INTEGER NOT NULL,
  height        INTEGER NOT NULL,
  size_bytes    INTEGER NOT NULL,
  sha256        TEXT NOT NULL,
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS detection_runs (
  id               TEXT PRIMARY KEY,
  media_id         TEXT NOT NULL REFERENCES media(id) ON DELETE RESTRICT,
  model_name       TEXT NOT NULL,
  model_sha256     TEXT NOT NULL,
  config_json      TEXT NOT NULL,
  detections_json  TEXT NOT NULL,
  detection_count  INTEGER NOT NULL,
  inference_ms     REAL NOT NULL,
  created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
  id                 TEXT PRIMARY KEY,
  status             TEXT NOT NULL CHECK (status IN ('draft', 'saved')),
  original_media_id  TEXT NOT NULL REFERENCES media(id) ON DELETE RESTRICT,
  derived_media_id   TEXT NOT NULL UNIQUE REFERENCES media(id) ON DELETE RESTRICT,
  transform_type     TEXT NOT NULL CHECK (transform_type IN ('brightness', 'contrast', 'blur')),
  transform_params   TEXT NOT NULL,
  baseline_run_id    TEXT NOT NULL REFERENCES detection_runs(id) ON DELETE RESTRICT,
  experiment_run_id  TEXT NOT NULL UNIQUE REFERENCES detection_runs(id) ON DELETE RESTRICT,
  comparison_json    TEXT NOT NULL,
  notes              TEXT CHECK (notes IS NULL OR length(notes) <= 2000),
  created_at         TEXT NOT NULL,
  saved_at           TEXT
);

CREATE TABLE IF NOT EXISTS integrity_references (
  id               TEXT PRIMARY KEY,
  label            TEXT NOT NULL CHECK (length(label) BETWEEN 1 AND 120),
  sha256           TEXT NOT NULL CHECK (length(sha256) = 64),
  source_media_id  TEXT REFERENCES media(id) ON DELETE SET NULL,
  created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS integrity_checks (
  id                TEXT PRIMARY KEY,
  reference_id      TEXT NOT NULL REFERENCES integrity_references(id) ON DELETE RESTRICT,
  candidate_name    TEXT NOT NULL,
  candidate_sha256  TEXT NOT NULL,
  candidate_size    INTEGER NOT NULL,
  result            TEXT NOT NULL CHECK (result IN ('match', 'mismatch')),
  created_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_experiments_status_created ON experiments(status, created_at);
CREATE INDEX IF NOT EXISTS idx_experiments_original ON experiments(original_media_id);
CREATE INDEX IF NOT EXISTS idx_experiments_baseline ON experiments(baseline_run_id);
CREATE INDEX IF NOT EXISTS idx_detection_runs_media ON detection_runs(media_id);
CREATE INDEX IF NOT EXISTS idx_media_parent ON media(parent_id);
CREATE INDEX IF NOT EXISTS idx_references_source ON integrity_references(source_media_id);
CREATE INDEX IF NOT EXISTS idx_checks_reference ON integrity_checks(reference_id);
