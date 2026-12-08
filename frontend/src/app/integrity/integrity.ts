import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, ElementRef, Injector, computed, inject, signal, viewChild } from '@angular/core';
import { ApiError, ApiService, messageOf } from '../core/api.service';
import { restoreFocusIfLost } from '../core/focus';
import { Icon } from '../core/icons';
import { LabState, precheckImage } from '../core/lab-state';
import { Reference, ReferenceDetail, VerificationResult } from '../core/models';

type Source = 'lab' | 'upload' | 'hash';

const SHA256 = /^[0-9a-fA-F]{64}$/;

/** Trusted SHA-256 references and byte-level verification (FR08, FR09, spec 4.5). */
@Component({
  selector: 'app-integrity',
  imports: [DatePipe, DecimalPipe, Icon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './integrity.html',
  styleUrl: './integrity.css',
})
export class Integrity {
  private readonly api = inject(ApiService);
  protected readonly lab = inject(LabState);

  protected readonly references = signal<Reference[]>([]);
  protected readonly loaded = signal(false);
  protected readonly listError = signal<string | null>(null);
  protected readonly selected = signal<ReferenceDetail | null>(null);
  protected readonly result = signal<VerificationResult | null>(null);
  protected readonly error = signal<string | null>(null);
  /** The user operation in progress. Only register() and verify() set and clear it. */
  protected readonly busy = signal<'register' | 'verify' | null>(null);
  /** A newly chosen reference is still loading. */
  protected readonly loadingReference = signal(false);
  protected readonly dragging = signal(false);
  private readonly injector = inject(Injector);
  private readonly verifyInput = viewChild<ElementRef<HTMLInputElement>>('verifyInput');
  /** Incremented by every selection and verification: only the latest one may update the selected reference and result. */
  private request = 0;
  private listRequest = 0;

  protected readonly source = signal<Source>(this.lab.media() ? 'lab' : 'upload');
  protected readonly label = signal('');
  protected readonly hash = signal('');
  protected readonly file = signal<File | null>(null);

  protected readonly canRegister = computed(() => {
    if (!this.label().trim() || this.busy()) return false;
    switch (this.source()) {
      case 'lab':
        return this.lab.media() !== null;
      case 'upload':
        return this.file() !== null;
      case 'hash':
        return SHA256.test(this.hash().trim());
    }
  });

  constructor() {
    void this.refresh();
  }

  protected setSource(source: Source): void {
    this.source.set(source);
  }

  protected text(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  protected onSourceFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = ''; // selecting the same file again must fire change
    if (file) this.file.set(file);
  }

  protected async register(): Promise<void> {
    if (!this.canRegister()) return;
    const selectionAtStart = this.request;
    const label = this.label();
    const kind = this.source();
    const hash = this.hash();
    const file = this.file();
    const labMediaId = this.lab.media()?.id;
    this.busy.set('register');
    this.error.set(null);
    try {
      let source: { media_id: string } | { sha256: string };
      if (kind === 'hash') {
        source = { sha256: hash.trim() };
      } else if (kind === 'lab') {
        source = { media_id: labMediaId! };
      } else {
        const problem = precheckImage(file!);
        if (problem) throw new ApiError(0, 'VALIDATION_ERROR', problem);
        source = { media_id: (await this.api.uploadImage(file!)).id };
      }
      const reference = await this.api.registerReference(label.trim(), source);
      if (
        this.label() === label && this.source() === kind && this.hash() === hash && this.file() === file
        && (kind !== 'lab' || this.lab.media()?.id === labMediaId)
      ) {
        this.label.set('');
        this.hash.set('');
        this.file.set(null);
      }
      // These run inside the registration: they do not touch `busy`, so it stays 'register' until the end.
      await this.refresh();
      if (this.request === selectionAtStart) await this.select(reference.id);
    } catch (error) {
      this.error.set(messageOf(error));
    } finally {
      this.busy.set(null);
    }
    restoreFocusIfLost(this.injector, () => this.verifyInput()?.nativeElement);
  }

  protected async select(id: string): Promise<void> {
    const request = ++this.request;
    this.result.set(null);
    this.error.set(null);
    this.loadingReference.set(true);
    try {
      const detail = await this.api.getReference(id);
      if (request === this.request) this.selected.set(detail);
    } catch (error) {
      if (request === this.request) this.error.set(messageOf(error));
    } finally {
      if (request === this.request) this.loadingReference.set(false);
    }
  }

  protected onVerifyFile(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (file) void this.verify(file);
  }

  protected onDragOver(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(true);
  }

  protected onDrop(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(false);
    const file = event.dataTransfer?.files[0];
    if (file) void this.verify(file);
  }

  /**
   * Verifies against the reference currently shown. Ignored while another operation runs or a newly
   * chosen reference is still loading, so the result always belongs to the reference on screen. If the
   * user selects another reference meanwhile, this result is discarded (the check stays in that
   * reference's history on the server).
   */
  private async verify(file: File): Promise<void> {
    const reference = this.selected();
    if (!reference || this.busy() !== null || this.loadingReference()) return;
    this.result.set(null);
    if (file.size > 10 * 1024 * 1024) {
      this.error.set('The file exceeds the 10 MB limit.');
      return;
    }
    const request = ++this.request;
    this.busy.set('verify');
    this.error.set(null);
    try {
      const result = await this.api.verify(reference.id, file);
      if (request === this.request) {
        this.result.set(result);
        try {
          const detail = await this.api.getReference(reference.id);
          if (request === this.request) this.selected.set(detail);
        } catch {
          if (request === this.request) this.error.set('Could not refresh verification history.');
        }
      }
    } catch (error) {
      if (request === this.request) this.error.set(messageOf(error));
    } finally {
      this.busy.set(null);
    }
    restoreFocusIfLost(this.injector, () => this.verifyInput()?.nativeElement);
  }

  /** Reloads the reference list; only the latest request's answer is kept. */
  protected async refresh(): Promise<void> {
    const request = ++this.listRequest;
    this.loaded.set(false);
    this.listError.set(null);
    try {
      const references = await this.api.listReferences();
      if (request === this.listRequest) {
        this.references.set(references);
        this.loaded.set(true);
      }
    } catch (error) {
      if (request === this.listRequest) this.listError.set(messageOf(error));
    }
  }
}
