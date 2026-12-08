import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, input, model, signal } from '@angular/core';
import { ApiService } from '../core/api.service';
import { DetectionRun, Experiment, Media, ResultRow, describeTransform } from '../core/models';
import { Icon } from '../core/icons';
import { DetectionOverlay } from './detection-overlay';

type ViewMode = 'slider' | 'side';

/**
 * The specimen plate: the image at its true aspect ratio, framed by its pixel
 * dimensions. With an experiment it compares before and after, either with a
 * native range slider (keyboard, touch and screen-reader support built in) or
 * side by side.
 */
@Component({
  selector: 'app-compare-viewer',
  imports: [DetectionOverlay, Icon, NgTemplateOutlet],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './compare-viewer.html',
  styleUrl: './compare-viewer.css',
})
export class CompareViewer {
  readonly original = input.required<Media>();
  readonly baseline = input<DetectionRun | null>(null);
  readonly experiment = input<Experiment | null>(null);
  readonly rows = input<ResultRow[]>([]);
  readonly selected = model<string | null>(null);

  private readonly api = inject(ApiService);

  protected readonly mode = signal<ViewMode>('slider');
  protected readonly position = signal(50);
  protected readonly showBoxes = signal(true);

  protected readonly ratio = computed(() => `${this.original().width} / ${this.original().height}`);
  protected readonly afterLabel = computed(() => {
    const exp = this.experiment();
    return exp ? `After ${describeTransform(exp.transform)}` : '';
  });
  protected readonly clip = computed(() => `inset(0 ${100 - this.position()}% 0 0)`);

  protected preview(mediaId: string): string {
    return this.api.previewUrl(mediaId);
  }

  protected setMode(mode: ViewMode): void {
    this.mode.set(mode);
  }

  protected onSlide(event: Event): void {
    this.position.set(Number((event.target as HTMLInputElement).value));
  }

  protected onToggleBoxes(event: Event): void {
    this.showBoxes.set((event.target as HTMLInputElement).checked);
  }
}
