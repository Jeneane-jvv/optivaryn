import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ApiService, messageOf } from '../core/api.service';
import { Icon } from '../core/icons';
import { ExperimentPage, describeTransform } from '../core/models';

const PAGE_SIZE = 12;

/** Saved experiments, newest first (FR11, spec 4.6). */
@Component({
  selector: 'app-history-list',
  host: { '[attr.aria-busy]': 'loading()' },
  imports: [DatePipe, Icon, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="head">
      <h1>History</h1>
      @if (page(); as p) {
        <p class="muted">{{ p.total }} saved {{ p.total === 1 ? 'experiment' : 'experiments' }}</p>
      }
    </div>

    @if (error(); as message) {
      <div class="alert" role="alert"><app-icon name="alert" /><p>{{ message }}</p></div>
    }

    @if (page(); as p) {
      @if (p.items.length) {
        <ul class="grid">
          @for (item of p.items; track item.id) {
            <li>
              <a class="card" [routerLink]="['/history', item.id]">
                <img [src]="preview(item.original_media_id)" alt="" loading="lazy" />
                <span class="body">
                  <span class="title">{{ describe(item.transform) }}</span>
                  <span class="name muted">{{ item.original_display_name }}</span>
                  <span class="badges">
                    <span class="badge">{{ item.baseline_count }} → {{ item.experiment_count }} detections</span>
                    <span class="badge matched">{{ item.matched_count }} matched</span>
                  </span>
                  <span class="note">Saved {{ item.saved_at | date: 'medium' }}</span>
                </span>
              </a>
            </li>
          }
        </ul>
        @if (p.total > pageSize) {
          <nav class="pager" aria-label="Pages">
            <button type="button" class="btn btn-sm" [disabled]="offset() === 0" (click)="go(offset() - pageSize)">
              <app-icon name="prev" /> Newer
            </button>
            <span class="mono page-count">{{ offset() + 1 }}–{{ lastShown() }} of {{ p.total }}</span>
            <button type="button" class="btn btn-sm" [disabled]="lastShown() >= p.total" (click)="go(offset() + pageSize)">
              Older <app-icon name="next" />
            </button>
          </nav>
        }
      } @else {
        <div class="empty empty-state">
          <div class="stack" aria-hidden="true"><i></i><i></i><span class="tile-icon"><app-icon name="history" /></span></div>
          <p class="empty-title">No saved experiments yet</p>
          <p>Run an experiment in the lab and save it to keep it here.</p>
          <div class="empty-actions"><a class="btn btn-primary" routerLink="/lab"><app-icon name="lab" /> Open the lab</a></div>
        </div>
      }
    }
  `,
  styles: `
    :host { display: grid; gap: 20px; }
    .head { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
    .grid { list-style: none; margin: 0; padding: 0; display: grid; gap: 16px;
      grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); }
    .card { display: grid; grid-template-rows: auto 1fr; gap: 6px; height: 100%; padding: 6px;
      border: 1px solid var(--border); border-radius: var(--radius-panel); background: var(--shell); box-shadow: var(--card-shadow);
      color: inherit; text-decoration: none; transition: box-shadow 0.15s, transform 0.15s; }
    .card:hover { color: inherit; border-color: transparent; transform: translateY(-2px); box-shadow: var(--lift);
      background: linear-gradient(var(--shell), var(--shell)) padding-box, var(--aurora) border-box; }
    .card img { width: 100%; aspect-ratio: 16 / 10; object-fit: cover; border-radius: var(--radius-card); background: var(--well);
      box-shadow: var(--shadow-sm); }
    .body { display: grid; gap: 6px; padding: 6px 8px 8px; }
    .title { font-weight: 600; font-size: 1rem; }
    .name { font-size: 0.8125rem; overflow-wrap: anywhere; }
    .badges { display: flex; flex-wrap: wrap; gap: 6px; }
    .pager { display: flex; align-items: center; justify-content: center; gap: 8px; }
    .page-count { padding: 6px 12px; border-radius: 999px; background: var(--well); font-size: 0.8125rem; color: var(--text-2); }
    .empty { border: 1px solid var(--border); border-radius: var(--radius-panel); background: var(--aurora-soft), var(--surface);
      box-shadow: var(--card-shadow); padding-block: 48px; }
  `,
})
export class HistoryList {
  private readonly api = inject(ApiService);
  private request = 0;

  protected readonly pageSize = PAGE_SIZE;
  protected readonly page = signal<ExperimentPage | null>(null);
  protected readonly offset = signal(0);
  protected readonly error = signal<string | null>(null);
  protected readonly loading = signal(false);
  protected readonly lastShown = computed(() => this.offset() + (this.page()?.items.length ?? 0));
  protected readonly describe = describeTransform;

  constructor() {
    void this.go(0);
  }

  protected preview(mediaId: string): string {
    return this.api.previewUrl(mediaId);
  }

  protected async go(offset: number): Promise<void> {
    const request = ++this.request;
    this.loading.set(true);
    this.error.set(null);
    try {
      let target = offset;
      let page = await this.api.listExperiments(PAGE_SIZE, target);
      // A concurrent deletion can remove the final page. Recover to the last
      // existing page; each retry strictly decreases the offset.
      while (request === this.request && !page.items.length && target > 0 && target >= page.total) {
        if (page.total === 0) {
          target = 0;
          break;
        }
        target = Math.floor((page.total - 1) / PAGE_SIZE) * PAGE_SIZE;
        page = await this.api.listExperiments(PAGE_SIZE, target);
      }
      if (request === this.request) {
        this.page.set(page);
        this.offset.set(target);
      }
    } catch (error) {
      if (request === this.request) this.error.set(messageOf(error));
    } finally {
      if (request === this.request) this.loading.set(false);
    }
  }
}
