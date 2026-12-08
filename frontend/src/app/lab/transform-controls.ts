import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { Icon } from '../core/icons';
import { LabState } from '../core/lab-state';
import { TRANSFORMS, TransformSpec } from '../core/models';

/** Choose one transformation and its value within the FR05 range (the server enforces it again). */
@Component({
  selector: 'app-transform-controls',
  imports: [Icon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="segmented" role="radiogroup" aria-label="Transformation">
      @for (t of transforms; track t.type) {
        <label>
          <input type="radio" name="transform" [checked]="t.type === lab.transform().type" (change)="choose(t)" />
          {{ t.label }}
        </label>
      }
    </div>

    <div class="field">
      <span id="value-label">{{ spec().label }} ({{ spec().unit }})</span>
      <div class="value-row">
        <input
          type="range"
          class="range"
          [style.--fill]="fill()"
          aria-labelledby="value-label"
          [min]="spec().min"
          [max]="spec().max"
          [step]="spec().step"
          [value]="lab.transform().value"
          (input)="onValue($event)"
        />
        <input
          type="number"
          aria-labelledby="value-label"
          [min]="spec().min"
          [max]="spec().max"
          [step]="spec().step"
          [value]="lab.transform().value"
          (change)="onValue($event)"
        />
      </div>
      <span class="note">Range <span class="mono">{{ spec().min }}</span> to <span class="mono">{{ spec().max }}</span></span>
    </div>

    <button
      type="button"
      class="btn btn-block"
      [class.btn-primary]="lab.nextAction() === 'experiment'"
      [disabled]="!lab.media() || lab.busy()"
      (click)="lab.runExperiment()"
    >
      <app-icon name="transform" /> Run experiment
    </button>
  `,
  styles: `
    :host { display: grid; gap: 14px; }
    .value-row { display: grid; grid-template-columns: 1fr 96px; gap: 12px; align-items: center; }
    .value-row input[type='number'] { font-size: 1.0625rem; font-weight: 500; text-align: center; color: var(--accent); }
  `,
})
export class TransformControls {
  protected readonly lab = inject(LabState);
  protected readonly transforms = TRANSFORMS;
  protected readonly spec = computed(() => TRANSFORMS.find((t) => t.type === this.lab.transform().type)!);
  /** How far along its range the value is, for the slider's filled track. */
  protected readonly fill = computed(() => {
    const { min, max } = this.spec();
    return `${((this.lab.transform().value - min) / (max - min)) * 100}%`;
  });

  protected choose(spec: TransformSpec): void {
    this.lab.transform.set({ type: spec.type, value: spec.initial });
  }

  protected onValue(event: Event): void {
    const input = event.target as HTMLInputElement;
    const { min, max, initial } = this.spec();
    const parsed = Number(input.value);
    const value = Number.isFinite(parsed) ? Math.min(max, Math.max(min, parsed)) : initial;
    this.lab.transform.update((t) => ({ ...t, value }));
    input.value = String(value);
  }
}
