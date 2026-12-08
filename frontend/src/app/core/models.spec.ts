import { DetectionRun, Experiment, baselineRows, comparisonRows, describeTransform, summarise } from './models';

function run(id: string, detections: [string, number][]): DetectionRun {
  return {
    id,
    media_id: `${id}-media`,
    model: { name: 'YOLOX-S', sha256: 'c5c2d13e' },
    config: {},
    detections: detections.map(([label, score], i) => ({ class_id: i, label, score, box: [i, i, i + 10, i + 10] })),
    count: detections.length,
    inference_ms: 30,
    created_at: '2026-12-06T10:00:00.000+00:00',
  };
}

function experiment(): Experiment {
  const baseline = run('b', [['person', 0.91], ['bicycle', 0.62], ['car', 0.8]]);
  const after = run('e', [['car', 0.7], ['dog', 0.4]]);
  return {
    id: 'x',
    status: 'draft',
    transform: { type: 'blur', value: 4 },
    original: {} as Experiment['original'],
    derived: {} as Experiment['derived'],
    baseline,
    experiment: after,
    comparison: {
      iou_threshold: 0.5,
      matched: [
        { label: 'car', baseline_index: 2, experiment_index: 0, iou: 0.9, baseline_score: 0.8, experiment_score: 0.7, score_change: -0.1 },
      ],
      baseline_only: [0, 1],
      experiment_only: [1],
      invalid: { baseline: 0, experiment: 0 },
      class_counts: {},
    },
    notes: null,
    created_at: '',
    saved_at: null,
  };
}

describe('comparison rows', () => {
  it('lists matched, then not detected after, then newly detected, with indices into each run', () => {
    const rows = comparisonRows(experiment());
    expect(rows.map((r) => [r.key, r.status, r.label])).toEqual([
      ['m0', 'matched', 'car'],
      ['b0', 'lost', 'person'],
      ['b1', 'lost', 'bicycle'],
      ['e1', 'new', 'dog'],
    ]);
    expect(rows[0]).toMatchObject({ baselineIndex: 2, experimentIndex: 0, change: -0.1 });
    expect(rows[1]).toMatchObject({ baselineIndex: 0, experimentIndex: null, baselineScore: 0.91 });
    expect(rows[3]).toMatchObject({ baselineIndex: null, experimentIndex: 1, experimentScore: 0.4 });
  });

  it('gives one row per baseline detection before any experiment', () => {
    const rows = baselineRows(run('b', [['cup', 0.94], ['mouse', 0.91]]));
    expect(rows.map((r) => [r.key, r.status, r.baselineIndex])).toEqual([
      ['d0', 'detected', 0],
      ['d1', 'detected', 1],
    ]);
  });
});

describe('summary wording', () => {
  it('is observational and names the detections not found after the transformation', () => {
    expect(summarise(experiment())).toBe(
      'After blur σ 4.0: 1 of 3 baseline detections matched. person (0.91), bicycle (0.62): ' +
        'not detected after transformation. 1 newly detected after transformation.',
    );
  });

  it('never describes a change as failure or accuracy', () => {
    expect(summarise(experiment())).not.toMatch(/fail|accura|wrong|error/i);
  });

  it('describes each transformation with its parameter', () => {
    expect(describeTransform({ type: 'brightness', value: 40 })).toBe('brightness +40');
    expect(describeTransform({ type: 'brightness', value: -40 })).toBe('brightness -40');
    expect(describeTransform({ type: 'contrast', value: 0.5 })).toBe('contrast ×0.5');
  });
});
