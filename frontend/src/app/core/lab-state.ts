import { Injectable, computed, inject, signal } from '@angular/core';
import { ApiService, messageOf } from './api.service';
import { DetectionRun, Experiment, Media, TRANSFORMS, TransformApplied } from './models';

const MAX_BYTES = 10 * 1024 * 1024;

/** Quick client-side check with the server's wording; the server's validation stays authoritative (spec 4.3). */
export function precheckImage(file: File): string | null {
  const name = file.name.toLowerCase();
  if (/\.(heic|heif)$/.test(name) || /image\/hei[cf]/.test(file.type)) {
    return 'HEIC/HEIF images are not supported. Export the photo as JPEG and upload it again.';
  }
  if (!/\.(jpe?g|png)$/.test(name) && !['image/jpeg', 'image/png'].includes(file.type)) {
    return 'Only JPEG and PNG images are supported. Export the image as JPEG or PNG and upload it again.';
  }
  if (file.size > MAX_BYTES) {
    return 'The image exceeds the 10 MB limit.';
  }
  return null;
}

/** The single next step of the workflow, offered as the sticky action on phones. */
export type NextAction = 'choose' | 'detect' | 'experiment' | 'save';

export type LabTask = 'upload' | 'detect' | 'experiment' | 'save';

const TASK_TEXT: Record<LabTask, string> = {
  upload: 'Validating and storing the image…',
  detect: 'Running YOLOX-S on CPU…',
  experiment: 'Transforming a copy and running YOLOX-S on both images…',
  save: 'Saving the experiment…',
};

/**
 * The Lab workflow (spec 2.4). Kept in a root service so work in progress
 * survives navigation, and so Integrity can register the current image.
 */
@Injectable({ providedIn: 'root' })
export class LabState {
  private readonly api = inject(ApiService);

  readonly media = signal<Media | null>(null);
  readonly baseline = signal<DetectionRun | null>(null);
  readonly experiment = signal<Experiment | null>(null);
  readonly error = signal<string | null>(null);
  readonly task = signal<LabTask | null>(null);
  readonly elapsedMs = signal(0);
  readonly transform = signal<TransformApplied>({ type: TRANSFORMS[0].type, value: TRANSFORMS[0].initial });
  readonly notes = signal('');

  readonly busy = computed(() => this.task() !== null);
  readonly nextAction = computed<NextAction>(() => {
    const experiment = this.experiment();
    if (!this.media()) return 'choose';
    if (!this.baseline()) return 'detect';
    if (experiment && experiment.status === 'draft') return 'save';
    return 'experiment';
  });
  readonly taskText = computed(() => {
    const task = this.task();
    return task ? TASK_TEXT[task] : '';
  });

  /** Pre-checks the chosen file, then uploads it. */
  async chooseFile(file: File): Promise<void> {
    const problem = precheckImage(file);
    if (problem) {
      this.error.set(problem);
      return;
    }
    await this.run('upload', async () => {
      const media = await this.api.uploadImage(file);
      this.media.set(media);
      this.baseline.set(null);
      this.experiment.set(null);
    });
  }

  async detect(): Promise<void> {
    const media = this.media();
    if (!media) return;
    await this.run('detect', async () => this.baseline.set(await this.api.detect(media.id)));
  }

  async runExperiment(): Promise<void> {
    const media = this.media();
    if (!media) return;
    await this.run('experiment', async () => {
      const experiment = await this.api.runExperiment(media.id, this.transform());
      this.notes.set('');
      this.experiment.set(experiment);
      this.baseline.set(experiment.baseline);
    });
  }

  async save(): Promise<void> {
    const experiment = this.experiment();
    if (!experiment) return;
    await this.run('save', async () =>
      this.experiment.set(await this.api.saveExperiment(experiment.id, this.notes())),
    );
  }

  /** One task at a time; the elapsed timer is real wall-clock time for the request. */
  private async run(task: LabTask, work: () => Promise<void>): Promise<void> {
    if (this.busy()) return;
    this.error.set(null);
    this.task.set(task);
    const started = performance.now();
    this.elapsedMs.set(0);
    const timer = setInterval(() => this.elapsedMs.set(performance.now() - started), 100);
    try {
      await work();
    } catch (error) {
      this.error.set(messageOf(error));
    } finally {
      clearInterval(timer);
      this.task.set(null);
    }
  }
}
