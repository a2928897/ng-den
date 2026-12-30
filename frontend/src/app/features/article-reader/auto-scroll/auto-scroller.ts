/** Longest time one frame may cover, so a stalled page does not jump ahead. */
const MAX_FRAME_MS = 250;
/** Distance in CSS pixels the page may drift before it counts as moved by someone else. */
const DRIFT_LIMIT = 3;
/** Finger travel in CSS pixels that turns a touch into a manual scroll. */
const TOUCH_LIMIT = 8;
/** Remaining distance in CSS pixels that counts as the end. */
const END_LIMIT = 1;

const SCROLL_KEYS = new Set(['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' ']);
const TEXT_ENTRY = 'input, textarea, select, [contenteditable="true"]';

export interface AutoScrollerOptions {
  /** The element that scrolls. */
  scroller: HTMLElement;
  /** Content inside the scroller that can move by less than one pixel. */
  content?: HTMLElement | null;
  /** The control that starts and stops scrolling. Touches on it are not manual scrolling. */
  control?: HTMLElement | null;
  pixelsPerSecond: () => number;
  onChange: (running: boolean) => void;
}

/** Moves a scroller down at a steady speed until something stops it. */
export class AutoScroller {
  private running = false;
  private frame = 0;
  private lastTime: number | null = null;
  /** Exact position. Browsers may round `scrollTop`, so slow speeds need this to add up. */
  private position = 0;
  /** `scrollTop` as the browser reported it after the last move. */
  private applied = 0;
  private size = '';
  private touchStart: { x: number; y: number } | null = null;
  private listeners: AbortController | null = null;
  private savedAnchor = '';

  constructor(private readonly options: AutoScrollerOptions) {}

  start(): void {
    if (this.running || isAtEnd(this.options.scroller)) {
      return;
    }
    const { scroller } = this.options;
    const focused = document.activeElement;
    if (
      focused instanceof HTMLElement &&
      scroller.contains(focused) &&
      focused.matches(TEXT_ENTRY)
    ) {
      focused.blur();
    }
    this.running = true;
    this.lastTime = null;
    this.touchStart = null;
    this.sync();
    // Scroll anchoring would move the page on its own when content above changes size.
    this.savedAnchor = scroller.style.getPropertyValue('overflow-anchor');
    scroller.style.setProperty('overflow-anchor', 'none');
    this.listen();
    this.frame = requestAnimationFrame(this.step);
    this.options.onChange(true);
  }

  stop(): void {
    if (!this.running) {
      return;
    }
    this.running = false;
    cancelAnimationFrame(this.frame);
    this.listeners?.abort();
    this.listeners = null;
    const { scroller } = this.options;
    if (this.savedAnchor) {
      scroller.style.setProperty('overflow-anchor', this.savedAnchor);
    } else {
      scroller.style.removeProperty('overflow-anchor');
    }
    this.shift(0);
    this.options.onChange(false);
  }

  private readonly step = (time: number): void => {
    if (!this.running) {
      return;
    }
    const { scroller } = this.options;
    if (!this.follow()) {
      return;
    }
    const elapsed =
      this.lastTime === null ? 0 : Math.min(Math.max(time - this.lastTime, 0), MAX_FRAME_MS);
    this.lastTime = time;

    const end = maxScroll(scroller);
    this.position = Math.min(
      this.position + (this.options.pixelsPerSecond() * elapsed) / 1000,
      end,
    );
    // Whole pixels go to `scrollTop`, so the remainder always moves the content up.
    const whole = Math.floor(this.position);
    if (whole > this.applied) {
      scroller.scrollTop = whole;
      this.applied = scroller.scrollTop;
    }

    if (end - this.position < END_LIMIT) {
      scroller.scrollTop = end;
      this.stop();
      return;
    }
    this.shift(this.position - this.applied);
    this.frame = requestAnimationFrame(this.step);
  };

  /** Returns false, after stopping, when something else moved the page. */
  private follow(): boolean {
    const { scroller } = this.options;
    if (sizeOf(scroller) !== this.size) {
      // Images loading, comments arriving, or a resized window can move the page.
      this.sync();
      return true;
    }
    if (Math.abs(scroller.scrollTop - this.applied) > DRIFT_LIMIT) {
      this.stop();
      return false;
    }
    return true;
  }

  private sync(): void {
    const { scroller } = this.options;
    this.position = this.applied = scroller.scrollTop;
    this.size = sizeOf(scroller);
  }

  /** Covers the part of a pixel that `scrollTop` could not show. */
  private shift(pixels: number): void {
    const content = this.options.content;
    if (!content) {
      return;
    }
    if (!this.running) {
      content.style.transform = '';
      return;
    }
    const offset = Math.min(Math.max(pixels, 0), 1);
    content.style.transform = `translate3d(0, ${(-offset).toFixed(3)}px, 0)`;
  }

  private listen(): void {
    this.listeners = new AbortController();
    const options = { signal: this.listeners.signal, passive: true, capture: true };
    const { scroller } = this.options;
    const stop = () => this.stop();

    window.addEventListener(
      'wheel',
      (event) => {
        if (!event.ctrlKey && Math.abs(event.deltaY) > Math.abs(event.deltaX)) {
          stop();
        }
      },
      options,
    );
    scroller.addEventListener(
      'touchstart',
      (event) => {
        const touch = event.touches[0];
        this.touchStart =
          touch && !this.onControl(event) ? { x: touch.clientX, y: touch.clientY } : null;
      },
      options,
    );
    scroller.addEventListener(
      'touchmove',
      (event) => {
        const touch = event.touches[0];
        const start = this.touchStart;
        if (!touch || !start) {
          return;
        }
        const dx = Math.abs(touch.clientX - start.x);
        const dy = Math.abs(touch.clientY - start.y);
        if (Math.hypot(dx, dy) <= TOUCH_LIMIT) {
          return;
        }
        // A sideways swipe, such as across a wide table, leaves the page where it is.
        if (dy >= dx) {
          stop();
        } else {
          this.touchStart = null;
        }
      },
      options,
    );
    window.addEventListener(
      'keydown',
      (event) => {
        if (!SCROLL_KEYS.has(event.key) || event.ctrlKey || event.metaKey || event.altKey) {
          return;
        }
        // Space presses a focused button and does not scroll.
        if (event.key === ' ' && targetOf(event)?.closest('button, summary')) {
          return;
        }
        stop();
      },
      options,
    );
    // Keep the comment box still while the reader writes.
    scroller.addEventListener(
      'focusin',
      (event) => {
        if (targetOf(event)?.closest(TEXT_ENTRY)) {
          stop();
        }
      },
      options,
    );
    // Catches the scrollbar, find in page, and assistive technology.
    const scrollSource = scroller === document.scrollingElement ? window : scroller;
    scrollSource.addEventListener('scroll', () => this.follow(), options);
    document.addEventListener(
      'visibilitychange',
      () => {
        if (document.hidden) {
          stop();
        }
      },
      options,
    );
    window.addEventListener('pagehide', stop, options);
  }

  private onControl(event: Event): boolean {
    const target = targetOf(event);
    return !!target && !!this.options.control?.contains(target);
  }
}

/** The nearest ancestor that scrolls vertically, or the page itself. */
export function findScroller(element: HTMLElement): HTMLElement {
  for (
    let node = element.parentElement;
    node && node !== document.body;
    node = node.parentElement
  ) {
    const overflow = getComputedStyle(node).overflowY;
    if (overflow === 'auto' || overflow === 'scroll') {
      return node;
    }
  }
  return (document.scrollingElement as HTMLElement | null) ?? document.documentElement;
}

export function canScroll(scroller: HTMLElement): boolean {
  return maxScroll(scroller) > END_LIMIT;
}

export function isAtEnd(scroller: HTMLElement): boolean {
  return maxScroll(scroller) - scroller.scrollTop <= END_LIMIT;
}

function maxScroll(scroller: HTMLElement): number {
  return Math.max(scroller.scrollHeight - scroller.clientHeight, 0);
}

function sizeOf(scroller: HTMLElement): string {
  return `${scroller.scrollHeight}:${scroller.clientHeight}:${scroller.clientWidth}`;
}

function targetOf(event: Event): Element | null {
  return event.target instanceof Element ? event.target : null;
}
