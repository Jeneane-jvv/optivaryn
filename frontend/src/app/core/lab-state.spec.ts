import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { LabState, precheckImage } from './lab-state';

const file = (name: string, type: string, size = 10) => new File([new Uint8Array(size)], name, { type });

describe('precheckImage', () => {
  it('accepts JPEG and PNG', () => {
    expect(precheckImage(file('a.jpg', 'image/jpeg'))).toBeNull();
    expect(precheckImage(file('a.PNG', 'image/png'))).toBeNull();
  });

  it('rejects HEIC with export guidance and other formats', () => {
    expect(precheckImage(file('IMG_1.HEIC', ''))).toContain('Export the photo as JPEG');
    expect(precheckImage(file('a.gif', 'image/gif'))).toContain('Only JPEG and PNG');
  });

  it('rejects files over 10 MB', () => {
    expect(precheckImage(file('a.jpg', 'image/jpeg', 10 * 1024 * 1024 + 1))).toContain('10 MB');
  });
});

describe('LabState', () => {
  let lab: LabState;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    lab = TestBed.inject(LabState);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('uploads the raw file bytes with its image type and name, then asks for detection next', async () => {
    const image = file('desk.png', 'image/png');
    const done = lab.chooseFile(image);
    const request = http.expectOne((r) => r.url === '/api/media');
    expect(request.request.method).toBe('POST');
    expect(request.request.body).toBe(image);
    expect(request.request.headers.get('Content-Type')).toBe('image/png');
    expect(request.request.params.get('filename')).toBe('desk.png');
    request.flush({ id: 'm1', kind: 'original', display_name: 'desk.png', format: 'png', width: 64, height: 48, size_bytes: 10, sha256: 'a'.repeat(64), created_at: '' });
    await done;
    expect(lab.media()?.id).toBe('m1');
    expect(lab.nextAction()).toBe('detect');
  });

  it('shows the server message, not internals, when the request fails', async () => {
    const done = lab.chooseFile(file('a.jpg', 'image/jpeg'));
    http.expectOne('/api/media?filename=a.jpg').flush(
      { error: { code: 'CORRUPTED_IMAGE', message: 'The image could not be decoded. It may be corrupted.' } },
      { status: 422, statusText: 'Unprocessable Entity' },
    );
    await done;
    expect(lab.error()).toBe('The image could not be decoded. It may be corrupted.');
    expect(lab.busy()).toBe(false);
  });

  it('does not contact the server for a file the pre-check rejects', async () => {
    await lab.chooseFile(file('a.heic', 'image/heic'));
    http.expectNone('/api/media');
    expect(lab.error()).toContain('HEIC');
  });
});
