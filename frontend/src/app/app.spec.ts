import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { App } from './app';

describe('App shell', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  it('offers the three destinations', async () => {
    const fixture = TestBed.createComponent(App);
    TestBed.inject(HttpTestingController).expectOne('/api/health');
    await fixture.whenStable();
    const links = [...(fixture.nativeElement as HTMLElement).querySelectorAll('nav a')].map((a) => a.textContent?.trim());
    expect(links).toEqual(['Lab', 'Integrity', 'History']);
  });

  it('focuses the main element without following the skip-link fragment', () => {
    const fixture = TestBed.createComponent(App);
    TestBed.inject(HttpTestingController).expectOne('/api/health');
    fixture.detectChanges();
    const element = fixture.nativeElement as HTMLElement;
    const main = element.querySelector('main')!;
    const focus = vi.spyOn(main, 'focus');
    const click = new MouseEvent('click', { bubbles: true, cancelable: true });
    element.querySelector('.skip')!.dispatchEvent(click);
    expect(click.defaultPrevented).toBe(true);
    expect(main.tabIndex).toBe(-1);
    expect(focus).toHaveBeenCalledOnce();
  });

  it('reports the model status from the health endpoint', async () => {
    const fixture = TestBed.createComponent(App);
    TestBed.inject(HttpTestingController)
      .expectOne('/api/health')
      .flush({ status: 'ok', model: { name: 'YOLOX-S', sha256: 'c5c2', loaded: false }, demo_available: false });
    await fixture.whenStable();
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).querySelector('[role="status"]')?.textContent).toContain(
      'Model not loaded',
    );
    const footer = (fixture.nativeElement as HTMLElement).querySelector('footer');
    expect(footer?.textContent).toContain('© 2026 Jeneane Jansen van Vuuren. All rights reserved.');
    expect(footer?.querySelector('video')).toBeNull();
  });

  it('offers native demo controls when the clip is served', async () => {
    const fixture = TestBed.createComponent(App);
    TestBed.inject(HttpTestingController)
      .expectOne('/api/health')
      .flush({ status: 'ok', model: { name: 'YOLOX-S', sha256: 'c5c2', loaded: true }, demo_available: true });
    await fixture.whenStable();
    fixture.detectChanges();
    const video = (fixture.nativeElement as HTMLElement).querySelector<HTMLVideoElement>('footer video');
    expect(video?.getAttribute('src')).toBe('/optivaryn-demo.mp4');
    expect(video?.controls).toBe(true);
    expect(video?.autoplay).toBe(false);
    expect(video?.playsInline).toBe(true);
  });
});
