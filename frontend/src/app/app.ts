import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { ApiService } from './core/api.service';
import { Icon, IconName } from './core/icons';

type ModelStatus = 'checking' | 'ready' | 'unavailable' | 'offline';

const MODEL_STATUS_TEXT: Record<ModelStatus, string> = {
  checking: 'Checking model…',
  ready: 'YOLOX-S loaded',
  unavailable: 'Model not loaded',
  offline: 'Server unreachable',
};

@Component({
  selector: 'app-root',
  imports: [Icon, RouterLink, RouterLinkActive, RouterOutlet],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  protected readonly destinations: { path: string; label: string; icon: IconName }[] = [
    { path: '/lab', label: 'Lab', icon: 'lab' },
    { path: '/integrity', label: 'Integrity', icon: 'integrity' },
    { path: '/history', label: 'History', icon: 'history' },
  ];
  protected readonly modelStatus = signal<ModelStatus>('checking');
  protected readonly modelStatusText = MODEL_STATUS_TEXT;
  protected readonly demoAvailable = signal(false);

  constructor() {
    inject(ApiService)
      .health()
      .then((health) => {
        this.modelStatus.set(health.model.loaded ? 'ready' : 'unavailable');
        this.demoAvailable.set(health.demo_available);
      })
      .catch(() => this.modelStatus.set('offline'));
  }
}
