import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, ElementRef, Injector, computed, inject, signal, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';
import { restoreFocusIfLost } from '../core/focus';
import { Icon, IconName } from '../core/icons';
import { LabState } from '../core/lab-state';
import { baselineRows, comparisonRows } from '../core/models';
import { CompareViewer } from './compare-viewer';
import { ResultsPanel } from './results-panel';
import { TransformControls } from './transform-controls';
import { UploadPanel } from './upload-panel';

/** The laboratory workflow: image, detection, transformation, comparison, save (spec 2.4, 4.3). */
@Component({
  selector: 'app-lab',
  imports: [CompareViewer, DatePipe, DecimalPipe, Icon, ResultsPanel, RouterLink, TransformControls, UploadPanel],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './lab.html',
  styleUrl: './lab.css',
})
export class Lab {
  protected readonly lab = inject(LabState);
  protected readonly selected = signal<string | null>(null);
  private readonly injector = inject(Injector);
  private readonly openHistory = viewChild<ElementRef<HTMLAnchorElement>>('openHistory');

  protected readonly rows = computed(() => {
    const experiment = this.lab.experiment();
    if (experiment) return comparisonRows(experiment);
    const baseline = this.lab.baseline();
    return baseline ? baselineRows(baseline) : [];
  });

  /** Progress through the four steps, for the banner. A step is done once its result exists. */
  protected readonly steps = computed(() => {
    const experiment = this.lab.experiment();
    const done = [!!this.lab.baseline(), !!experiment, !!experiment, experiment?.status === 'saved'];
    const current = done.indexOf(false);
    return ['Image', 'Transform', 'Compare', 'Save'].map((label, i) => ({ label, done: done[i], current: i === current }));
  });

  /** What the banner says, from the workflow's next action. */
  protected readonly guide = computed((): { icon: IconName; title: string; text: string } => {
    switch (this.lab.nextAction()) {
      case 'choose':
        return { icon: 'upload', title: 'Choose an image', text: 'Start with a JPEG or PNG. The original file is kept unchanged.' };
      case 'detect':
        return { icon: 'detect', title: 'Run detection', text: 'See which objects the model finds in the original image.' };
      case 'save':
        return { icon: 'save', title: 'Save the comparison', text: 'Review the results, add notes if you like, then save.' };
      case 'experiment':
        return this.lab.experiment()?.status === 'saved'
          ? { icon: 'check', title: 'Experiment saved', text: 'Try another transformation on the same image, or open it in history.' }
          : { icon: 'transform', title: 'Transform a copy', text: 'Choose brightness, contrast or blur, set a value and run the experiment.' };
    }
  });

  protected onNotes(event: Event): void {
    this.lab.notes.set((event.target as HTMLTextAreaElement).value);
  }

  protected onFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (file) void this.lab.chooseFile(file);
  }

  /**
   * Saving removes the Save button. If that leaves focus on the page body, focus moves to the next
   * action; focus the user has moved elsewhere, or a page they have navigated to, is left alone.
   */
  protected async save(): Promise<void> {
    await this.lab.save();
    if (this.lab.experiment()?.status === 'saved') {
      restoreFocusIfLost(this.injector, () => this.openHistory()?.nativeElement);
    }
  }
}
