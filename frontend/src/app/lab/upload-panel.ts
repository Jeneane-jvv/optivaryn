import { DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, ElementRef, Injector, effect, inject, signal, viewChild } from '@angular/core';
import { ApiService } from '../core/api.service';
import { restoreFocusIfLost } from '../core/focus';
import { Icon } from '../core/icons';
import { LabState } from '../core/lab-state';

@Component({
  selector: 'app-upload-panel',
  imports: [DecimalPipe, Icon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (lab.media(); as media) {
      <div class="attachment">
        <img [src]="api.previewUrl(media.id)" alt="" />
        <span class="attachment-text">
          <span class="name">{{ media.display_name }}</span>
          <span class="mono meta">{{ media.width }} × {{ media.height }} px, {{ media.size_bytes / 1024 | number: '1.0-0' }} KB</span>
        </span>
        <label class="btn btn-soft btn-sm" [attr.aria-disabled]="lab.busy()">
          Replace
          <input class="visually-hidden" type="file" accept="image/jpeg,image/png" [disabled]="lab.busy()" (change)="onFile($event)" />
        </label>
      </div>
      <p class="sha"><span class="muted">SHA-256</span> <span class="hash">{{ media.sha256 }}</span></p>
      <button #detect type="button" class="btn btn-block" [class.btn-primary]="!lab.baseline()" [disabled]="lab.busy()" (click)="lab.detect()">
        <app-icon name="detect" />
        {{ lab.baseline() ? 'Detection complete' : 'Run detection' }}
      </button>
    } @else {
      <label
        class="drop"
        [class.dragging]="dragging()"
        (dragover)="onDragOver($event)"
        (dragleave)="dragging.set(false)"
        (drop)="onDrop($event)"
      >
        <span class="tile-icon"><app-icon name="upload" /></span>
        <span class="drop-title">Drop your image here</span>
        <span class="note">JPEG or PNG, up to 10 MB and 6000 × 6000 px</span>
        <span class="btn btn-sm select"><app-icon name="file" /> Select image</span>
        <input class="visually-hidden" type="file" accept="image/jpeg,image/png" [disabled]="lab.busy()" (change)="onFile($event)" />
      </label>
    }
    <p class="note">
      Your original file is stored unchanged for integrity checking and may contain embedded metadata (for example
      location).
    </p>
  `,
  styles: `
    :host { display: grid; gap: 12px; }
    label:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; }
    .drop {
      display: grid; justify-items: center; gap: 6px; padding: 26px 16px;
      border: 1.5px dashed rgb(99 102 241 / 0.4); border-radius: var(--radius-card);
      background: radial-gradient(240px 130px at 50% 20%, rgb(139 92 246 / 0.12), transparent 70%), var(--well);
      text-align: center; cursor: pointer; transition: border-color 0.15s, box-shadow 0.15s;
    }
    .drop:hover, .drop.dragging { border-color: var(--accent); border-style: solid; box-shadow: var(--ring); }
    .drop .tile-icon { width: 44px; height: 44px; border-radius: 12px; margin-bottom: 4px; }
    .drop-title { font-weight: 600; }
    .select { margin-top: 8px; pointer-events: none; }
    .attachment {
      display: grid; grid-template-columns: 48px minmax(0, 1fr) auto; align-items: center; gap: 12px;
      padding: 8px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); box-shadow: var(--shadow-sm);
    }
    .attachment img { width: 48px; height: 48px; object-fit: cover; border-radius: 8px; background: var(--well); }
    .attachment-text { display: grid; min-width: 0; }
    .name { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .meta { font-size: 0.75rem; color: var(--muted); }
    .sha { display: grid; gap: 2px; font-size: 0.75rem; }
  `,
})
export class UploadPanel {
  protected readonly lab = inject(LabState);
  protected readonly api = inject(ApiService);
  protected readonly dragging = signal(false);
  private readonly detectButton = viewChild<ElementRef<HTMLButtonElement>>('detect');

  constructor() {
    // Choosing a file removes the focused file input; give focus to the next action instead of the page body.
    const injector = inject(Injector);
    effect(() => {
      if (this.lab.media()) restoreFocusIfLost(injector, () => this.detectButton()?.nativeElement);
    });
  }

  protected onFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = ''; // allow choosing the same file again
    if (file) void this.lab.chooseFile(file);
  }

  protected onDragOver(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(true);
  }

  protected onDrop(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(false);
    const file = event.dataTransfer?.files[0];
    if (file && !this.lab.busy()) void this.lab.chooseFile(file);
  }
}
