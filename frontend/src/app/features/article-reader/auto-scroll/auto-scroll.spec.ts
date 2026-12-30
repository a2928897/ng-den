import { Component } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';
import { vi } from 'vitest';
import { AutoScrollSpeed } from '../../../core/auto-scroll-speed';
import { AutoScroll } from './auto-scroll';
import { findScroller } from './auto-scroller';

@Component({
  imports: [AutoScroll],
  template: `
    <main style="overflow-y: auto">
      <app-auto-scroll [content]="page" />
      <article #page><textarea></textarea></article>
    </main>
  `,
})
class Host {}

describe('AutoScroll', () => {
  let fixture: ComponentFixture<Host>;
  let scroller: HTMLElement;
  let content: HTMLElement;
  let frames: Map<number, FrameRequestCallback>;
  let nextFrame: number;
  let now: number;
  let height: number;

  beforeEach(() => {
    localStorage.clear();
    frames = new Map();
    nextFrame = 1;
    now = 1000;
    height = 1600;
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      frames.set(nextFrame, callback);
      return nextFrame++;
    });
    vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id));
    TestBed.configureTestingModule({ providers: [provideRouter([{ path: '**', children: [] }])] });
  });

  afterEach(() => {
    fixture?.destroy();
    vi.unstubAllGlobals();
    Reflect.deleteProperty(document, 'hidden');
    localStorage.clear();
  });

  /** jsdom has no layout, so the scroller gets sizes and rounds like a browser. */
  function render(): void {
    fixture = TestBed.createComponent(Host);
    document.body.append(fixture.nativeElement);
    scroller = fixture.nativeElement.querySelector('main');
    content = fixture.nativeElement.querySelector('article');
    let top = 0;
    Object.defineProperties(scroller, {
      clientHeight: { get: () => 600 },
      scrollHeight: { get: () => height },
      scrollTop: {
        get: () => top,
        set: (value: number) => (top = Math.round(Math.min(Math.max(value, 0), height - 600))),
      },
    });
    fixture.detectChanges();
  }

  const button = () => fixture.nativeElement.querySelector('button') as HTMLButtonElement | null;
  const label = () => {
    fixture.detectChanges();
    return button()?.lastElementChild?.textContent;
  };
  const press = () => {
    button()?.click();
    fixture.detectChanges();
  };

  function advance(ms: number, frameMs = 16): void {
    for (let spent = 0; spent < ms; spent += frameMs) {
      now += frameMs;
      const due = [...frames.values()];
      frames.clear();
      due.forEach((callback) => callback(now));
    }
  }

  function touch(target: Element, type: string, y: number, x = 100): void {
    const event = new Event(type, { bubbles: true });
    target.dispatchEvent(Object.assign(event, { touches: [{ clientX: x, clientY: y }] }));
  }

  function start(): void {
    render();
    press();
    advance(16);
    expect(label()).toBe('停止捲動');
  }

  function expectStopped(): void {
    expect(label()).toBe('自動捲動');
    const top = scroller.scrollTop;
    advance(500);
    expect(scroller.scrollTop).toBe(top);
    expect(content.style.transform).toBe('');
  }

  it('finds the surrounding scroller', () => {
    render();
    expect(findScroller(content)).toBe(scroller);
    expect(findScroller(document.body)).toBe(document.scrollingElement ?? document.documentElement);
  });

  it('starts on the first press and stops on the second', () => {
    start();
    advance(1000);
    expect(scroller.scrollTop).toBeGreaterThanOrEqual(19);
    expect(scroller.scrollTop).toBeLessThanOrEqual(21);
    press();
    expectStopped();
  });

  it('moves steadily at the slowest speed even when the browser rounds', () => {
    TestBed.inject(AutoScrollSpeed).choose('slowest');
    start();
    advance(48);
    expect(scroller.scrollTop).toBe(0);
    expect(content.style.transform).toContain('-0.384px');
    advance(1952);
    expect(scroller.scrollTop).toBeGreaterThanOrEqual(15);
    expect(scroller.scrollTop).toBeLessThanOrEqual(16);
  });

  it('keeps the same speed on a fast display', () => {
    TestBed.inject(AutoScrollSpeed).choose('fastest');
    start();
    advance(1000, 8);
    expect(scroller.scrollTop).toBeGreaterThanOrEqual(49);
    expect(scroller.scrollTop).toBeLessThanOrEqual(50);
  });

  it('does not jump after a long pause between frames', () => {
    start();
    advance(5000, 5000);
    expect(scroller.scrollTop).toBeLessThanOrEqual(5);
  });

  it('stops at the end and waits until the reader scrolls back up', () => {
    start();
    advance(60000, 100);
    expect(scroller.scrollTop).toBe(1000);
    expect(label()).toBe('已到底部');
    expect(frames.size).toBe(0);
    expect(content.style.transform).toBe('');
    expect(button()?.getAttribute('aria-disabled')).toBe('true');
    press();
    expect(label()).toBe('已到底部');

    scroller.scrollTop = 400;
    scroller.dispatchEvent(new Event('scroll'));
    press();
    expect(label()).toBe('停止捲動');
  });

  it('hides the button when the page has nothing to scroll', () => {
    height = 600;
    render();
    expect(button()).toBeNull();
    height = 1600;
    window.dispatchEvent(new Event('resize'));
    expect(label()).toBe('自動捲動');
  });

  it('stops on a vertical wheel and ignores a sideways one', () => {
    start();
    content.dispatchEvent(new WheelEvent('wheel', { deltaX: 40, bubbles: true }));
    expect(label()).toBe('停止捲動');
    content.dispatchEvent(new WheelEvent('wheel', { deltaY: 40, bubbles: true }));
    expectStopped();
  });

  it('stops on a swipe and ignores a tap or a sideways swipe', () => {
    start();
    touch(content, 'touchstart', 300);
    touch(content, 'touchmove', 305, 160);
    expect(label()).toBe('停止捲動');
    touch(content, 'touchstart', 300);
    touch(content, 'touchmove', 296);
    expect(label()).toBe('停止捲動');
    touch(content, 'touchmove', 260);
    expectStopped();
  });

  it('lets a touch on the button stop scrolling once', () => {
    start();
    touch(button()!, 'touchstart', 500);
    touch(button()!, 'touchmove', 480);
    expect(label()).toBe('停止捲動');
    press();
    expectStopped();
  });

  it.each(['ArrowDown', 'PageDown', 'End', ' '])('stops on the %j key', (key) => {
    start();
    content.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
    expectStopped();
  });

  it('leaves Space on the button to the button', () => {
    start();
    button()!.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }));
    expect(label()).toBe('停止捲動');
  });

  it('stops when the page is moved another way, such as the scrollbar', () => {
    start();
    advance(400);
    scroller.dispatchEvent(new Event('scroll'));
    expect(label()).toBe('停止捲動');
    scroller.scrollTop = 300;
    scroller.dispatchEvent(new Event('scroll'));
    expectStopped();
  });

  it('keeps going when the content changes size', () => {
    start();
    height = 2000;
    scroller.scrollTop = 200;
    advance(1000);
    expect(label()).toBe('停止捲動');
    expect(scroller.scrollTop).toBeGreaterThan(215);
  });

  it('stops when the reader starts writing a comment', () => {
    start();
    content.querySelector('textarea')!.focus();
    expectStopped();
    press();
    expect(document.activeElement).not.toBe(content.querySelector('textarea'));
    expect(label()).toBe('停止捲動');
  });

  it('stops when the app goes to the background', () => {
    start();
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    document.dispatchEvent(new Event('visibilitychange'));
    expectStopped();
  });

  it('stops when navigation starts', async () => {
    start();
    const navigation = TestBed.inject(Router).navigateByUrl('/elsewhere');
    expectStopped();
    await navigation;
  });

  it('stops when the page is destroyed', () => {
    start();
    advance(400);
    fixture.destroy();
    const top = scroller.scrollTop;
    advance(500);
    expect(scroller.scrollTop).toBe(top);
    expect(content.style.transform).toBe('');
  });
});
