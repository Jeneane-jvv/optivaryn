import { DestroyRef, Injector, afterNextRender } from '@angular/core';

/** True when no element has focus: the previously focused control was removed, disabled or blurred. */
export function focusIsLost(doc: Document = document): boolean {
  return doc.activeElement === null || doc.activeElement === doc.body;
}

/**
 * After the next render, move focus to `target`, but only if focus has been lost.
 * Focus the user has placed elsewhere (another control, another page) is never taken
 * away, and nothing happens once the component has been destroyed.
 */
export function restoreFocusIfLost(injector: Injector, target: () => HTMLElement | undefined): void {
  if (injector.get(DestroyRef).destroyed) return;
  afterNextRender(
    () => {
      if (focusIsLost()) target()?.focus();
    },
    { injector },
  );
}
