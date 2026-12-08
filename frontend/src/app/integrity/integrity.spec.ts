import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { ReferenceDetail, VerificationResult } from '../core/models';
import { Integrity } from './integrity';

const REFS = '/api/integrity/references';
const settle = () => new Promise((resolve) => setTimeout(resolve));
/** The verify request carries the file name as a query parameter, so match on the path. */
const verifyOf = (id: string) => (request: { url: string }) => request.url === `${REFS}/${id}/verify`;

const reference = (id: string): ReferenceDetail => ({
  id,
  label: `Reference ${id}`,
  sha256: id.padEnd(64, '0'),
  source_media_id: null,
  created_at: '2026-12-06T10:00:00Z',
  checks: [],
});

const verification = (result: 'match' | 'mismatch'): VerificationResult => ({
  check_id: 'c1',
  result,
  reference_sha256: 'a'.repeat(64),
  candidate_sha256: 'b'.repeat(64),
  candidate_size: 3,
});

describe('Integrity: overlapping requests', () => {
  let http: HttpTestingController;
  let page: Integrity;

  beforeEach(async () => {
    TestBed.configureTestingModule({ imports: [Integrity], providers: [provideHttpClient(), provideHttpClientTesting()] });
    http = TestBed.inject(HttpTestingController);
    page = TestBed.createComponent(Integrity).componentInstance;
    http.expectOne(REFS).flush([]);
    await settle();
  });

  afterEach(() => http.verify());

  /** Selects a reference and lets its detail arrive. */
  async function selectLoaded(id: string): Promise<void> {
    const done = page['select'](id);
    http.expectOne(`${REFS}/${id}`).flush(reference(id));
    await done;
  }

  it('clears the native upload selection so the same file can be chosen again', () => {
    const file = new File(['image'], 'original.png', { type: 'image/png' });
    const input = { files: [file], value: 'original.png' };
    page['onSourceFile']({ target: input } as unknown as Event);
    expect(input.value).toBe('');
    expect(page['file']()).toBe(file);
    page['file'].set(null);
    input.value = 'original.png';
    page['onSourceFile']({ target: input } as unknown as Event);
    expect(input.value).toBe('');
    expect(page['file']()).toBe(file);
  });

  it('keeps the latest selection when an older one answers last', async () => {
    const first = page['select']('a');
    const second = page['select']('b');
    const [requestA, requestB] = [http.expectOne(`${REFS}/a`), http.expectOne(`${REFS}/b`)];
    requestB.flush(reference('b'));
    await second;
    requestA.flush(reference('a'));
    await first;
    expect(page['selected']()?.id).toBe('b');
    expect(page['loadingReference']()).toBe(false);
  });

  it('discards a verification result when another reference is selected meanwhile', async () => {
    await selectLoaded('a');
    const verifying = page['verify'](new File(['abc'], 'copy.png'));
    const verifyRequest = http.expectOne(verifyOf('a'));
    const selecting = page['select']('b');
    verifyRequest.flush(verification('mismatch'));
    await settle();
    http.expectNone(`${REFS}/a`);
    http.expectOne(`${REFS}/b`).flush(reference('b'));
    await Promise.all([verifying, selecting]);
    expect(page['selected']()?.id).toBe('b');
    expect(page['result']()).toBeNull();
    expect(page['busy']()).toBeNull();
  });

  it('shows the verification result for the reference it was made against', async () => {
    await selectLoaded('a');
    const verifying = page['verify'](new File(['abc'], 'copy.png'));
    http.expectOne(verifyOf('a')).flush(verification('match'));
    await settle();
    http.expectOne(`${REFS}/a`).flush(reference('a'));
    await verifying;
    expect(page['selected']()?.id).toBe('a');
    expect(page['result']()?.result).toBe('match');
  });

  it.each(['match', 'mismatch'] as const)('keeps a %s verdict when refreshing history fails', async (verdict) => {
    await selectLoaded('a');
    const verifying = page['verify'](new File(['abc'], 'copy.png'));
    const result = verification(verdict);
    http.expectOne(verifyOf('a')).flush(result);
    await settle();
    expect(page['result']()).toEqual(result);
    http.expectOne(`${REFS}/a`).flush(null, { status: 500, statusText: 'Server error' });
    await verifying;
    expect(page['result']()).toEqual(result);
    expect(page['selected']()).toEqual(reference('a'));
    expect(page['error']()).toBe('Could not refresh verification history.');
    expect(page['busy']()).toBeNull();
  });

  it('ignores a history-refresh failure after a new reference is selected', async () => {
    await selectLoaded('a');
    const verifying = page['verify'](new File(['abc'], 'copy.png'));
    http.expectOne(verifyOf('a')).flush(verification('match'));
    await settle();
    const history = http.expectOne(`${REFS}/a`);
    await selectLoaded('b');
    history.flush(null, { status: 500, statusText: 'Server error' });
    await verifying;
    expect(page['selected']()?.id).toBe('b');
    expect(page['result']()).toBeNull();
    expect(page['error']()).toBeNull();
  });

  it('does not verify while a newly chosen reference is still loading', async () => {
    await selectLoaded('a');
    const selecting = page['select']('b');
    await page['verify'](new File(['abc'], 'copy.png'));
    http.expectNone(verifyOf('a'));
    http.expectOne(`${REFS}/b`).flush(reference('b'));
    await selecting;
  });

  it('does not start a second verification while one is running', async () => {
    await selectLoaded('a');
    const first = page['verify'](new File(['abc'], 'one.png'));
    await page['verify'](new File(['def'], 'two.png'));
    http.expectOne(verifyOf('a')).flush(verification('match')); // exactly one request
    await settle();
    http.expectOne(`${REFS}/a`).flush(reference('a'));
    await first;
  });

  it('clears the previous verdict when the next candidate exceeds the size limit', async () => {
    await selectLoaded('a');
    const first = page['verify'](new File(['abc'], 'copy.png'));
    http.expectOne(verifyOf('a')).flush(verification('match'));
    await settle();
    http.expectOne(`${REFS}/a`).flush(reference('a'));
    await first;
    expect(page['result']()?.result).toBe('match');

    await page['verify'](new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'large.png'));
    http.expectNone(verifyOf('a'));
    expect(page['result']()).toBeNull();
    expect(page['error']()).toBe('The file exceeds the 10 MB limit.');
  });

  it('stays busy registering until the inner refresh and selection have finished', async () => {
    page['label'].set('Camera 2 export');
    page['source'].set('hash');
    page['hash'].set('c'.repeat(64));
    const registering = page['register']();
    expect(page['busy']()).toBe('register');

    http.expectOne((r) => r.method === 'POST' && r.url === REFS).flush({ ...reference('new'), checks: undefined });
    await settle();
    expect(page['busy']()).toBe('register'); // the inner refresh is running

    http.expectOne((r) => r.method === 'GET' && r.url === REFS).flush([reference('new')]);
    await settle();
    expect(page['busy']()).toBe('register'); // the inner selection is running

    http.expectOne(`${REFS}/new`).flush(reference('new'));
    await registering;
    expect(page['busy']()).toBeNull();
    expect(page['selected']()?.id).toBe('new');
    expect(page['label']()).toBe('');
    expect(page['hash']()).toBe('');
  });

  it('registers the submitted upload and label together while preserving newer form edits', async () => {
    const submitted = new File(['old'], 'original.png', { type: 'image/png' });
    const next = new File(['new'], 'next.png', { type: 'image/png' });
    const nextHash = 'd'.repeat(64);
    page['source'].set('upload');
    page['label'].set('  Original image  ');
    page['file'].set(submitted);
    const registering = page['register']();
    const upload = http.expectOne((r) => r.url === '/api/media' && r.params.get('filename') === submitted.name);
    expect(upload.request.body).toBe(submitted);
    page['label'].set('Next reference');
    page['file'].set(next);
    page['source'].set('hash');
    page['hash'].set(nextHash);
    upload.flush({ id: 'original-media' });
    await settle();
    const registration = http.expectOne((r) => r.method === 'POST' && r.url === REFS);
    expect(registration.request.body).toEqual({ label: 'Original image', media_id: 'original-media' });
    page['label'].set('Updated next reference');
    registration.flush(reference('original'));
    await settle();
    http.expectOne(REFS).flush([reference('original')]);
    await settle();
    http.expectOne(`${REFS}/original`).flush(reference('original'));
    await registering;
    expect(page['label']()).toBe('Updated next reference');
    expect(page['source']()).toBe('hash');
    expect(page['hash']()).toBe(nextHash);
    expect(page['file']()).toBe(next);
  });

  it('keeps list failure visible and does not mark a failed list as loaded', async () => {
    const refreshing = page['refresh']();
    http.expectOne(REFS).flush(null, { status: 500, statusText: 'Server error' });
    await refreshing;
    expect(page['loaded']()).toBe(false);
    expect(page['listError']()).not.toBeNull();
    await selectLoaded('a');
    expect(page['listError']()).not.toBeNull();
    const retry = page['refresh']();
    http.expectOne(REFS).flush([]);
    await retry;
    expect(page['loaded']()).toBe(true);
    expect(page['listError']()).toBeNull();
  });

  it('preserves a newer selection during registration', async () => {
    page['label'].set('New reference');
    page['source'].set('hash');
    page['hash'].set('c'.repeat(64));
    const registering = page['register']();
    http.expectOne((r) => r.method === 'POST' && r.url === REFS).flush(reference('new'));
    await settle();
    const list = http.expectOne(REFS);
    await selectLoaded('a');
    list.flush([reference('new'), reference('a')]);
    await registering;
    http.expectNone(`${REFS}/new`);
    expect(page['selected']()?.id).toBe('a');
  });

  it('keeps a registration list-refresh error after selecting the new reference', async () => {
    page['label'].set('New reference');
    page['source'].set('hash');
    page['hash'].set('c'.repeat(64));
    const registering = page['register']();
    http.expectOne((r) => r.method === 'POST' && r.url === REFS).flush(reference('new'));
    await settle();
    http.expectOne(REFS).flush(null, { status: 500, statusText: 'Server error' });
    await settle();
    http.expectOne(`${REFS}/new`).flush(reference('new'));
    await registering;
    expect(page['selected']()?.id).toBe('new');
    expect(page['loaded']()).toBe(false);
    expect(page['listError']()).not.toBeNull();
  });

});
