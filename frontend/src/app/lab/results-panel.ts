import { DecimalPipe, KeyValuePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, input, model } from '@angular/core';
import { DetectionRun, Experiment, ResultRow, STATUS_TEXT, summarise } from '../core/models';

/** Detection results and the comparison, in observational wording (spec 3.9, 4.4, NFR05). */
@Component({
  selector: 'app-results-panel',
  imports: [DecimalPipe, KeyValuePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './results-panel.html',
  styleUrl: './results-panel.css',
})
export class ResultsPanel {
  readonly baseline = input<DetectionRun | null>(null);
  readonly experiment = input<Experiment | null>(null);
  readonly rows = input<ResultRow[]>([]);
  readonly selected = model<string | null>(null);

  protected readonly statusText = STATUS_TEXT;
  protected readonly summary = computed(() => {
    const exp = this.experiment();
    return exp ? summarise(exp) : '';
  });
  protected readonly runs = computed(() => {
    const exp = this.experiment();
    const baseline = this.baseline();
    if (exp) {
      return [
        { name: 'Before', run: exp.baseline },
        { name: 'After', run: exp.experiment },
      ];
    }
    return baseline ? [{ name: 'Original', run: baseline }] : [];
  });

  protected toggle(key: string): void {
    this.selected.set(this.selected() === key ? null : key);
  }
}
