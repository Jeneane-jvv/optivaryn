import { HttpClient, HttpErrorResponse, HttpHeaders, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, firstValueFrom } from 'rxjs';
import {
  DetectionRun,
  Experiment,
  ExperimentPage,
  Health,
  Media,
  Reference,
  ReferenceDetail,
  TransformApplied,
  VerificationResult,
} from './models';

/** An API failure with the server's own message (spec 3.7.2), safe to show to the user. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

const UPLOAD_TYPES = new Set(['image/jpeg', 'image/png']);

/** All calls go to the same origin: the dev-server proxy, or FastAPI serving the build. */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly http = inject(HttpClient);

  health(): Promise<Health> {
    return this.call(this.http.get<Health>('/api/health'));
  }

  previewUrl(mediaId: string): string {
    return `/api/media/${mediaId}/preview`;
  }

  /** Uploads the file's exact bytes as the request body. */
  uploadImage(file: File): Promise<Media> {
    const type = UPLOAD_TYPES.has(file.type) ? file.type : 'application/octet-stream';
    return this.call(
      this.http.post<Media>('/api/media', file, {
        headers: new HttpHeaders({ 'Content-Type': type }),
        params: new HttpParams().set('filename', file.name),
      }),
    );
  }

  detect(mediaId: string): Promise<DetectionRun> {
    return this.call(this.http.post<DetectionRun>(`/api/media/${mediaId}/detections`, null));
  }

  runExperiment(mediaId: string, transform: TransformApplied): Promise<Experiment> {
    return this.call(this.http.post<Experiment>('/api/experiments', { media_id: mediaId, transform }));
  }

  saveExperiment(id: string, notes: string): Promise<Experiment> {
    return this.call(this.http.patch<Experiment>(`/api/experiments/${id}`, { status: 'saved', notes }));
  }

  getExperiment(id: string): Promise<Experiment> {
    return this.call(this.http.get<Experiment>(`/api/experiments/${id}`));
  }

  listExperiments(limit: number, offset: number): Promise<ExperimentPage> {
    const params = new HttpParams().set('limit', limit).set('offset', offset);
    return this.call(this.http.get<ExperimentPage>('/api/experiments', { params }));
  }

  deleteExperiment(id: string): Promise<void> {
    return this.call(this.http.delete<void>(`/api/experiments/${id}`));
  }

  listReferences(): Promise<Reference[]> {
    return this.call(this.http.get<Reference[]>('/api/integrity/references'));
  }

  getReference(id: string): Promise<ReferenceDetail> {
    return this.call(this.http.get<ReferenceDetail>(`/api/integrity/references/${id}`));
  }

  registerReference(label: string, source: { media_id: string } | { sha256: string }): Promise<Reference> {
    return this.call(this.http.post<Reference>('/api/integrity/references', { label, ...source }));
  }

  /** Any file type; the server hashes it while streaming and never stores it. */
  verify(referenceId: string, file: File): Promise<VerificationResult> {
    return this.call(
      this.http.post<VerificationResult>(`/api/integrity/references/${referenceId}/verify`, file, {
        headers: new HttpHeaders({ 'Content-Type': 'application/octet-stream' }),
        params: new HttpParams().set('filename', file.name),
      }),
    );
  }

  private async call<T>(request: Observable<T>): Promise<T> {
    try {
      return await firstValueFrom(request);
    } catch (error) {
      throw toApiError(error);
    }
  }
}

function toApiError(error: unknown): ApiError {
  if (error instanceof HttpErrorResponse) {
    const body = error.error?.error;
    if (body && typeof body.message === 'string') {
      return new ApiError(error.status, String(body.code), body.message);
    }
    if (error.status === 0) {
      return new ApiError(0, 'NETWORK', 'Could not reach the Optivaryn server. Check that the backend is running.');
    }
  }
  return new ApiError(0, 'UNKNOWN', 'The request failed unexpectedly. Try again.');
}

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong. Try again.';
}
