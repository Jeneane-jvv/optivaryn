// Shapes returned by the Optivaryn API (backend/app/schemas.py).

export interface Media {
  id: string;
  kind: 'original' | 'derived';
  display_name: string;
  format: 'jpeg' | 'png';
  width: number;
  height: number;
  size_bytes: number;
  sha256: string;
  created_at: string;
}

export interface ModelInfo {
  name: string;
  sha256: string;
}

export interface Health {
  status: 'ok';
  model: ModelInfo & { loaded: boolean };
  demo_available: boolean;
}

export type Box = [number, number, number, number];

export interface Detection {
  class_id: number;
  label: string;
  /** Model confidence, not measured accuracy. */
  score: number;
  box: Box;
}

export interface DetectionRun {
  id: string;
  media_id: string;
  model: ModelInfo;
  config: Record<string, unknown>;
  detections: Detection[];
  count: number;
  inference_ms: number;
  created_at: string;
}

export type TransformType = 'brightness' | 'contrast' | 'blur';

export interface TransformApplied {
  type: TransformType;
  value: number;
}

export interface MatchedPair {
  label: string;
  baseline_index: number;
  experiment_index: number;
  iou: number;
  baseline_score: number;
  experiment_score: number;
  score_change: number;
}

export interface Comparison {
  iou_threshold: number;
  matched: MatchedPair[];
  baseline_only: number[];
  experiment_only: number[];
  invalid: { baseline: number; experiment: number };
  class_counts: Record<string, { baseline: number; experiment: number }>;
}

export interface Experiment {
  id: string;
  status: 'draft' | 'saved';
  transform: TransformApplied;
  original: Media;
  derived: Media;
  baseline: DetectionRun;
  experiment: DetectionRun;
  comparison: Comparison;
  notes: string | null;
  created_at: string;
  saved_at: string | null;
}

export interface ExperimentSummary {
  id: string;
  transform: TransformApplied;
  original_media_id: string;
  derived_media_id: string;
  original_display_name: string;
  baseline_count: number;
  experiment_count: number;
  matched_count: number;
  notes: string | null;
  created_at: string;
  saved_at: string;
}

export interface ExperimentPage {
  items: ExperimentSummary[];
  total: number;
}

export interface Reference {
  id: string;
  label: string;
  sha256: string;
  source_media_id: string | null;
  created_at: string;
}

export interface IntegrityCheck {
  id: string;
  reference_id: string;
  candidate_name: string;
  candidate_sha256: string;
  candidate_size: number;
  result: 'match' | 'mismatch';
  created_at: string;
}

export interface ReferenceDetail extends Reference {
  checks: IntegrityCheck[];
}

export interface VerificationResult {
  check_id: string;
  result: 'match' | 'mismatch';
  reference_sha256: string;
  candidate_sha256: string;
  candidate_size: number;
}

// --- Transformation ranges (FR05, enforced again by the server) -------------

export interface TransformSpec {
  type: TransformType;
  label: string;
  min: number;
  max: number;
  step: number;
  initial: number;
  unit: string;
}

export const TRANSFORMS: readonly TransformSpec[] = [
  { type: 'brightness', label: 'Brightness', min: -100, max: 100, step: 1, initial: -40, unit: 'offset' },
  { type: 'contrast', label: 'Contrast', min: 0.2, max: 3, step: 0.05, initial: 0.5, unit: '×' },
  { type: 'blur', label: 'Blur', min: 0.5, max: 10, step: 0.1, initial: 3, unit: 'Gaussian σ' },
];

export function describeTransform(t: TransformApplied): string {
  switch (t.type) {
    case 'brightness':
      return `brightness ${t.value > 0 ? '+' : ''}${t.value}`;
    case 'contrast':
      return `contrast ×${t.value}`;
    case 'blur':
      return `blur σ ${t.value.toFixed(1)}`;
  }
}

// --- Comparison rows: one list drives both the results table and the overlay ---

export type RowStatus = 'detected' | 'matched' | 'lost' | 'new';

export interface ResultRow {
  key: string;
  status: RowStatus;
  label: string;
  baselineIndex: number | null;
  experimentIndex: number | null;
  baselineScore: number | null;
  experimentScore: number | null;
  change: number | null;
  iou: number | null;
}

export const STATUS_TEXT: Record<RowStatus, string> = {
  detected: 'Detected',
  matched: 'Matched',
  lost: 'Not detected after transformation',
  new: 'Newly detected after transformation',
};

/** Rows for a baseline run on its own (before any experiment). */
export function baselineRows(run: DetectionRun): ResultRow[] {
  return run.detections.map((d, i) => ({
    key: `d${i}`,
    status: 'detected',
    label: d.label,
    baselineIndex: i,
    experimentIndex: null,
    baselineScore: d.score,
    experimentScore: null,
    change: null,
    iou: null,
  }));
}

/** Rows for a completed experiment, in the server's comparison order. */
export function comparisonRows(exp: Experiment): ResultRow[] {
  const { comparison: c, baseline, experiment } = exp;
  return [
    ...c.matched.map((m, i): ResultRow => ({
      key: `m${i}`,
      status: 'matched',
      label: m.label,
      baselineIndex: m.baseline_index,
      experimentIndex: m.experiment_index,
      baselineScore: m.baseline_score,
      experimentScore: m.experiment_score,
      change: m.score_change,
      iou: m.iou,
    })),
    ...c.baseline_only.map((index): ResultRow => ({
      key: `b${index}`,
      status: 'lost',
      label: baseline.detections[index].label,
      baselineIndex: index,
      experimentIndex: null,
      baselineScore: baseline.detections[index].score,
      experimentScore: null,
      change: null,
      iou: null,
    })),
    ...c.experiment_only.map((index): ResultRow => ({
      key: `e${index}`,
      status: 'new',
      label: experiment.detections[index].label,
      baselineIndex: null,
      experimentIndex: index,
      baselineScore: null,
      experimentScore: experiment.detections[index].score,
      change: null,
      iou: null,
    })),
  ];
}

/** Observational one-line summary (spec 4.4). Never claims failure or accuracy. */
export function summarise(exp: Experiment): string {
  const c = exp.comparison;
  const baselineCount = exp.baseline.count;
  const head = `After ${describeTransform(exp.transform)}: ${c.matched.length} of ${baselineCount} baseline ${
    baselineCount === 1 ? 'detection' : 'detections'
  } matched.`;
  const lost = c.baseline_only.map((i) => {
    const d = exp.baseline.detections[i];
    return `${d.label} (${d.score.toFixed(2)})`;
  });
  const added = c.experiment_only.length;
  const parts = [head];
  if (lost.length) parts.push(`${lost.join(', ')}: not detected after transformation.`);
  if (added) parts.push(`${added} newly detected after transformation.`);
  return parts.join(' ');
}
