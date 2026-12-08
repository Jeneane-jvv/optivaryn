import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  computed,
  inject,
  input,
  model,
  signal,
} from '@angular/core';
import { Detection, ResultRow, RowStatus } from '../core/models';

interface DrawnBox {
  key: string;
  status: RowStatus;
  x: number;
  y: number;
  w: number;
  h: number;
  text: string;
  labelY: number;
  tagX: number;
  tagWidth: number;
}

/**
 * Boxes drawn in canonical-image pixels: the viewBox is the image size, so the
 * overlay stays aligned at any display size (spec 4.4). Line style encodes the
 * status so it never depends on colour alone.
 */
@Component({
  selector: 'app-detection-overlay',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <svg
      [attr.viewBox]="'0 0 ' + width() + ' ' + height()"
      preserveAspectRatio="none"
      aria-hidden="true"
      [style.--u]="unit()"
    >
      @for (b of boxes(); track b.key) {
        <g [class]="'box ' + b.status" [class.selected]="b.key === selected()" (click)="selected.set(b.key)">
          <rect class="frame" [attr.x]="b.x" [attr.y]="b.y" [attr.width]="b.w" [attr.height]="b.h" />
          <rect class="tag" [attr.x]="b.tagX" [attr.y]="b.labelY" [attr.width]="b.tagWidth" [attr.height]="16 * unit()" />
          <text [attr.x]="b.tagX + 4 * unit()" [attr.y]="b.labelY + 12 * unit()" [attr.font-size]="12 * unit()">
            {{ b.text }}
          </text>
        </g>
      }
    </svg>
  `,
  styles: `
    :host { position: absolute; inset: 0; }
    /* Neon on the photo, with a thin dark halo so lines stay visible on light areas. */
    :host { --ov-matched: #06e6f5; --ov-lost: #f59e0b; --ov-new: #d946ef; }
    svg { width: 100%; height: 100%; overflow: visible; filter: drop-shadow(0 0 1px rgb(10 15 44 / 0.9)); }
    .box { cursor: pointer; }
    .frame { fill: transparent; stroke-width: calc(2px * var(--u)); }
    .tag { stroke: none; }
    text { font-family: var(--mono); fill: #0a0f2c; pointer-events: none; }
    .detected .frame, .matched .frame { stroke: var(--ov-matched); }
    .detected .tag, .matched .tag { fill: var(--ov-matched); }
    .lost .frame { stroke: var(--ov-lost); stroke-dasharray: calc(9px * var(--u)) calc(5px * var(--u)); }
    .lost .tag { fill: var(--ov-lost); }
    .new .frame { stroke: var(--ov-new); stroke-dasharray: calc(2px * var(--u)) calc(4px * var(--u)); }
    .new .tag { fill: var(--ov-new); }
    .selected .frame { stroke-width: calc(4px * var(--u)); fill: rgb(244 247 255 / 0.18); }
  `,
})
export class DetectionOverlay {
  readonly width = input.required<number>();
  readonly height = input.required<number>();
  readonly detections = input.required<Detection[]>();
  /** Rows whose index for this image is given by `side`. */
  readonly rows = input.required<ResultRow[]>();
  readonly side = input.required<'baseline' | 'experiment'>();
  readonly selected = model<string | null>(null);

  /** Image pixels per screen pixel, so strokes and labels keep a constant on-screen size. */
  protected readonly unit = signal(1);

  protected readonly boxes = computed<DrawnBox[]>(() => {
    const unit = this.unit();
    const detections = this.detections();
    const drawn: DrawnBox[] = [];
    for (const row of this.rows()) {
      const index = this.side() === 'baseline' ? row.baselineIndex : row.experimentIndex;
      if (index === null) continue;
      const d = detections[index];
      const [x1, y1, x2, y2] = d.box;
      const tagHeight = 16 * unit;
      const text = `${d.label} ${d.score.toFixed(2)}`;
      const tagWidth = text.length * 7.2 * unit + 8 * unit;
      drawn.push({
        key: row.key,
        status: row.status,
        x: x1,
        y: y1,
        w: x2 - x1,
        h: y2 - y1,
        text,
        labelY: y1 >= tagHeight ? y1 - tagHeight : y1,
        // Keep the label inside the image, even for boxes at its right edge.
        tagX: Math.max(0, Math.min(x1, this.width() - tagWidth)),
        tagWidth,
      });
    }
    // Largest first, so smaller boxes inside larger ones stay clickable.
    return drawn.sort((a, b) => b.w * b.h - a.w * a.h);
  });

  constructor() {
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const observer = new ResizeObserver(([entry]) => {
      const shown = entry.contentRect.width;
      if (shown > 0) this.unit.set(this.width() / shown);
    });
    observer.observe(host);
    inject(DestroyRef).onDestroy(() => observer.disconnect());
  }
}
