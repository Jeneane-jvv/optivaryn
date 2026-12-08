import { Routes } from '@angular/router';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'lab' },
  { path: 'lab', title: 'Lab · Optivaryn', loadComponent: () => import('./lab/lab').then((m) => m.Lab) },
  {
    path: 'integrity',
    title: 'Integrity · Optivaryn',
    loadComponent: () => import('./integrity/integrity').then((m) => m.Integrity),
  },
  {
    path: 'history',
    title: 'History · Optivaryn',
    loadComponent: () => import('./history/history-list').then((m) => m.HistoryList),
  },
  {
    path: 'history/:id',
    title: 'Experiment · Optivaryn',
    loadComponent: () => import('./history/history-detail').then((m) => m.HistoryDetail),
  },
  { path: '**', redirectTo: 'lab' },
];
