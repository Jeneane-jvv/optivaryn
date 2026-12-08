import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, DestroyRef, ElementRef, computed, effect, inject, input, signal, untracked, viewChild } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { ApiService, messageOf } from '../core/api.service';
import { Icon } from '../core/icons';
import { Experiment, ReferenceDetail, comparisonRows, describeTransform } from '../core/models';
import { CompareViewer } from '../lab/compare-viewer';
import { ResultsPanel } from '../lab/results-panel';

/** One saved experiment, read-only, with related integrity checks and deletion (spec 4.6). */
@Component({
  selector: 'app-history-detail',
  imports: [CompareViewer, DatePipe, Icon, ResultsPanel, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './history-detail.html',
  styleUrl: './history-detail.css',
})
export class HistoryDetail {
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  /** Route parameter, bound by withComponentInputBinding. */
  readonly id = input.required<string>();

  protected readonly experiment = signal<Experiment | null>(null);
  protected readonly references = signal<ReferenceDetail[]>([]);
  protected readonly referencesLoaded = signal(false);
  protected readonly referencesError = signal<string | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly deleting = signal(false);
  protected readonly selected = signal<string | null>(null);
  protected readonly rows = computed(() => {
    const exp = this.experiment();
    return exp ? comparisonRows(exp) : [];
  });
  protected readonly describe = describeTransform;

  private readonly dialog = viewChild<ElementRef<HTMLDialogElement>>('confirm');
  /** Incremented per load: only the latest load may update the page. */
  private request = 0;

  constructor() {
    effect(() => {
      const id = this.id();
      untracked(() => void this.load(id));
    });
  }

  protected openConfirm(): void {
    this.dialog()?.nativeElement.showModal();
  }

  /** Escape closes the dialog, except while a delete is in progress. */
  protected onCancel(event: Event): void {
    // A method returning nothing: a template expression that evaluates to false would make Angular prevent the default.
    if (this.deleting()) event.preventDefault();
  }

  protected closeConfirm(): void {
    const dialog = this.dialog()?.nativeElement;
    if (dialog?.open) dialog.close();
  }

  protected async remove(): Promise<void> {
    const exp = this.experiment();
    if (!exp || exp.id !== this.id() || this.deleting()) return;
    const request = this.request;
    const current = () => !this.destroyRef.destroyed && request === this.request && exp.id === this.id();
    this.deleting.set(true);
    try {
      await this.api.deleteExperiment(exp.id);
      if (!current()) return;
      this.closeConfirm();
      await this.router.navigateByUrl('/history');
    } catch (error) {
      if (current()) {
        this.closeConfirm();
        this.error.set(messageOf(error));
      }
    } finally {
      if (current()) this.deleting.set(false);
    }
  }

  /**
   * Loads the experiment for the current route. Switching experiments clears the previous one and its
   * references at once, and an older request that finishes late cannot overwrite the newer one.
   */
  private async load(id: string): Promise<void> {
    const request = ++this.request;
    const current = () => request === this.request;
    if (this.deleting()) {
      this.closeConfirm();
      this.deleting.set(false);
    }
    this.error.set(null);
    this.experiment.set(null);
    this.references.set([]);
    this.referencesLoaded.set(false);
    this.referencesError.set(null);
    try {
      const exp = await this.api.getExperiment(id);
      if (!current()) return;
      this.experiment.set(exp);
      // Integrity references registered from this experiment's original image, with their checks.
      const related = (await this.api.listReferences()).filter((r) => r.source_media_id === exp.original.id);
      const details = await Promise.all(related.map((r) => this.api.getReference(r.id)));
      if (current()) {
        this.references.set(details);
        this.referencesLoaded.set(true);
      }
    } catch (error) {
      if (current()) {
        if (this.experiment()) this.referencesError.set(messageOf(error));
        else this.error.set(messageOf(error));
      }
    }
  }
}
