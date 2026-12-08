import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { HistoryList } from './history-list';

describe('History pagination', () => {
  let page: HistoryList;
  let http: HttpTestingController;

  const pending = (offset: number) => http.expectOne(`/api/experiments?limit=12&offset=${offset}`);
  const response = (total: number) => ({ items: [], total });
  const fail = { status: 500, statusText: 'Server error' };

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [HistoryList],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    page = TestBed.createComponent(HistoryList).componentInstance;
    pending(0).flush(response(36));
  });

  afterEach(() => http.verify());

  it('recovers to the preceding page when a concurrent deletion removes the last page', async () => {
    const loading = page['go'](24);
    pending(24).flush(response(24));
    await new Promise((resolve) => setTimeout(resolve));
    const recovered = { total: 24, items: [{ id: 'remaining' }] };
    pending(12).flush(recovered);
    await loading;
    expect(page['page']()).toEqual(recovered);
    expect(page['offset']()).toBe(12);
    expect(page['loading']()).toBe(false);
  });

  it('resets the offset when every experiment has been deleted', async () => {
    const loading = page['go'](24);
    pending(24).flush(response(0));
    await loading;
    expect(page['offset']()).toBe(0);
    expect(page['page']()).toEqual(response(0));
  });

  it('keeps the latest page and offset when an older response arrives last', async () => {
    const older = page['go'](12);
    const latest = page['go'](24);
    pending(24).flush(response(37));
    await latest;
    pending(12).flush(response(36));
    await older;
    expect(page['page']()).toEqual(response(37));
    expect(page['offset']()).toBe(24);
    expect(page['loading']()).toBe(false);
    expect(page['error']()).toBeNull();
  });

  it('ignores a stale failure while the latest request is still loading', async () => {
    const older = page['go'](12);
    const latest = page['go'](24);
    pending(12).flush(null, fail);
    await older;
    expect(page['loading']()).toBe(true);
    expect(page['error']()).toBeNull();
    pending(24).flush(response(36));
    await latest;
    expect(page['loading']()).toBe(false);
    expect(page['offset']()).toBe(24);
  });

  it('keeps the current page and latest error when an older request succeeds', async () => {
    const initial = page['go'](0);
    pending(0).flush(response(36));
    await initial;
    const older = page['go'](12);
    const latest = page['go'](24);
    pending(24).flush({ error: { code: 'INTERNAL_ERROR', message: 'Latest page failed.' } }, fail);
    await latest;
    pending(12).flush(response(37));
    await older;
    expect(page['page']()).toEqual(response(36));
    expect(page['offset']()).toBe(0);
    expect(page['error']()).toBe('Latest page failed.');
    expect(page['loading']()).toBe(false);
  });
});
