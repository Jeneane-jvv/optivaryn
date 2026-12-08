import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { DetectionRun, Experiment, Media, ReferenceDetail } from '../core/models';
import { HistoryDetail } from './history-detail';

const settle = () => new Promise((resolve) => setTimeout(resolve));

// The comparison viewer observes its size; the test DOM (jsdom) has no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
} as unknown as typeof ResizeObserver;

const media = (id: string, kind: Media['kind']): Media => ({
  id,
  kind,
  display_name: `${id}.png`,
  format: 'png',
  width: 64,
  height: 48,
  size_bytes: 100,
  sha256: id.padEnd(64, '0'),
  created_at: '2026-12-06T10:00:00Z',
});

const run = (id: string, mediaId: string): DetectionRun => ({
  id,
  media_id: mediaId,
  model: { name: 'YOLOX-S', sha256: 'c5c2' },
  config: {},
  detections: [],
  count: 0,
  inference_ms: 30,
  created_at: '2026-12-06T10:00:00Z',
});

const experiment = (id: string): Experiment => ({
  id,
  status: 'saved',
  transform: { type: 'blur', value: 3 },
  original: media(`${id}-original`, 'original'),
  derived: media(`${id}-derived`, 'derived'),
  baseline: run(`${id}-b`, `${id}-original`),
  experiment: run(`${id}-e`, `${id}-derived`),
  comparison: { iou_threshold: 0.5, matched: [], baseline_only: [], experiment_only: [], invalid: { baseline: 0, experiment: 0 }, class_counts: {} },
  notes: null,
  created_at: '2026-12-06T10:00:00Z',
  saved_at: '2026-12-06T10:01:00Z',
});

const referenceFrom = (exp: Experiment): ReferenceDetail => ({
  id: `ref-${exp.id}`,
  label: `Reference for ${exp.id}`,
  sha256: exp.original.sha256,
  source_media_id: exp.original.id,
  created_at: '2026-12-06T10:02:00Z',
  checks: [],
});

describe('HistoryDetail: switching experiments', () => {
  let http: HttpTestingController;
  let fixture: ComponentFixture<HistoryDetail>;
  const state = () => ({
    experiment: fixture.componentInstance['experiment']()?.id ?? null,
    references: fixture.componentInstance['references']().map((r) => r.id),
    error: fixture.componentInstance['error'](),
  });

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [HistoryDetail],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    fixture = TestBed.createComponent(HistoryDetail);
  });

  afterEach(() => http.verify());

  async function open(id: string): Promise<void> {
    fixture.componentRef.setInput('id', id);
    fixture.detectChanges();
    await settle();
  }

  /** Answers the reference requests for a loaded experiment, with one related reference. */
  async function answerReferences(exp: Experiment): Promise<void> {
    http.expectOne('/api/integrity/references').flush([referenceFrom(exp)]);
    await settle();
    http.expectOne(`/api/integrity/references/ref-${exp.id}`).flush(referenceFrom(exp));
    await settle();
  }

  it('shows the newer experiment when the older request answers last', async () => {
    await open('e1');
    const older = http.expectOne('/api/experiments/e1');
    await open('e2');
    http.expectOne('/api/experiments/e2').flush(experiment('e2'));
    await settle();
    await answerReferences(experiment('e2'));

    older.flush(experiment('e1')); // late answer for the experiment no longer shown
    await settle();
    http.expectNone('/api/integrity/references'); // and it does not go on to load its references

    expect(state()).toEqual({ experiment: 'e2', references: ['ref-e2'], error: null });
  });

  it('clears the previous references as soon as another experiment is opened', async () => {
    await open('e1');
    http.expectOne('/api/experiments/e1').flush(experiment('e1'));
    await settle();
    await answerReferences(experiment('e1'));
    expect(state().references).toEqual(['ref-e1']);

    await open('e2');
    expect(state()).toEqual({ experiment: null, references: [], error: null });
    http.expectOne('/api/experiments/e2').flush(experiment('e2'));
    await settle();
    await answerReferences(experiment('e2'));
    expect(state().references).toEqual(['ref-e2']);
  });

  it('does not let references from an older experiment replace the newer ones', async () => {
    await open('e1');
    http.expectOne('/api/experiments/e1').flush(experiment('e1'));
    await settle();
    const olderList = http.expectOne('/api/integrity/references');

    await open('e2');
    http.expectOne('/api/experiments/e2').flush(experiment('e2'));
    await settle();
    await answerReferences(experiment('e2'));

    olderList.flush([referenceFrom(experiment('e1'))]);
    await settle();
    http.expectOne('/api/integrity/references/ref-e1').flush(referenceFrom(experiment('e1')));
    await settle();

    expect(state()).toEqual({ experiment: 'e2', references: ['ref-e2'], error: null });
  });

  it('does not show an error from a request that is no longer current', async () => {
    await open('e1');
    const older = http.expectOne('/api/experiments/e1');
    await open('e2');
    http.expectOne('/api/experiments/e2').flush(experiment('e2'));
    await settle();
    await answerReferences(experiment('e2'));

    older.flush({ error: { code: 'NOT_FOUND', message: 'Resource not found.' } }, { status: 404, statusText: 'Not Found' });
    await settle();
    expect(state()).toEqual({ experiment: 'e2', references: ['ref-e2'], error: null });
  });

  it.each([true, false])('ignores deletion completion after changing route (success=%s)', async (success) => {
    const navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    const page = fixture.componentInstance;
    await open('e1');
    http.expectOne('/api/experiments/e1').flush(experiment('e1'));
    await settle();
    await answerReferences(experiment('e1'));
    const removingOlder = page['remove']();
    const older = http.expectOne({ method: 'DELETE', url: '/api/experiments/e1' });
    expect(page['deleting']()).toBe(true);

    await open('e2');
    http.expectOne('/api/experiments/e2').flush(experiment('e2'));
    await settle();
    await answerReferences(experiment('e2'));
    expect(page['deleting']()).toBe(false);
    const removingLatest = page['remove']();
    const latest = http.expectOne({ method: 'DELETE', url: '/api/experiments/e2' });
    const failure = { status: 500, statusText: 'Server error' };
    if (success) older.flush(null, { status: 204, statusText: 'No Content' });
    else older.flush({ error: { code: 'INTERNAL_ERROR', message: 'Older delete failed.' } }, failure);
    await removingOlder;
    expect(navigate).not.toHaveBeenCalled();
    expect(state()).toEqual({ experiment: 'e2', references: ['ref-e2'], error: null });
    expect(page['deleting']()).toBe(true);

    latest.flush(null, { status: 204, statusText: 'No Content' });
    await removingLatest;
    expect(navigate).toHaveBeenCalledExactlyOnceWith('/history');
    expect(page['deleting']()).toBe(false);
  });

  it('distinguishes loading, failure, and confirmed absence of references', async () => {
    await open('e1');
    http.expectOne('/api/experiments/e1').flush(experiment('e1'));
    await settle();
    const page = fixture.componentInstance;
    expect(page['referencesLoaded']()).toBe(false);
    http.expectOne('/api/integrity/references').flush(null, { status: 500, statusText: 'Server error' });
    await settle();
    expect(page['referencesLoaded']()).toBe(false);
    expect(page['referencesError']()).not.toBeNull();
    await open('e2');
    http.expectOne('/api/experiments/e2').flush(experiment('e2'));
    await settle();
    http.expectOne('/api/integrity/references').flush([]);
    await settle();
    expect(page['referencesLoaded']()).toBe(true);
    expect(page['referencesError']()).toBeNull();
  });

});
