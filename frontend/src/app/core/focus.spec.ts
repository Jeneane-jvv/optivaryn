import { ApplicationRef, Component, EnvironmentInjector, Injector, inject } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { focusIsLost, restoreFocusIfLost } from './focus';

@Component({ selector: 'app-host', template: '' })
class Host {
  readonly injector = inject(Injector);
}

/** Focus restoration after an action removes the focused control. */
describe('restoreFocusIfLost', () => {
  let target: HTMLButtonElement;
  let other: HTMLInputElement;

  beforeEach(() => {
    target = document.body.appendChild(document.createElement('button'));
    other = document.body.appendChild(document.createElement('input'));
  });

  afterEach(() => {
    target.remove();
    other.remove();
  });

  const render = () => TestBed.inject(ApplicationRef).tick();

  it('moves focus to the next action when focus was lost to the page body', () => {
    (document.activeElement as HTMLElement | null)?.blur();
    expect(focusIsLost()).toBe(true);
    restoreFocusIfLost(TestBed.inject(EnvironmentInjector), () => target);
    render();
    expect(document.activeElement).toBe(target);
  });

  it('leaves focus where the user moved it', () => {
    restoreFocusIfLost(TestBed.inject(EnvironmentInjector), () => target);
    other.focus(); // the user tabs or clicks elsewhere before the next render
    render();
    expect(document.activeElement).toBe(other);
  });

  it('does nothing after the component has been destroyed (the user navigated away)', () => {
    const host = TestBed.createComponent(Host);
    const injector = host.componentInstance.injector;
    host.destroy(); // e.g. the Lab page is left while a save is still in flight
    (document.activeElement as HTMLElement | null)?.blur();
    expect(() => restoreFocusIfLost(injector, () => target)).not.toThrow();
    render();
    expect(document.activeElement).not.toBe(target);
  });
});
