import {
  afterNextRender,
  Component,
  computed,
  DestroyRef,
  ElementRef,
  inject,
  input,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationStart, Router } from '@angular/router';
import { filter } from 'rxjs';
import { AutoScrollSpeed } from '../../../core/auto-scroll-speed';
import { Layout } from '../../../core/layout';
import { AutoScroller, canScroll, findScroller, isAtEnd } from './auto-scroller';

/** Floating button that starts and stops scrolling the surrounding page. */
@Component({
  selector: 'app-auto-scroll',
  templateUrl: './auto-scroll.html',
  styleUrl: './auto-scroll.scss',
})
export class AutoScroll {
  private readonly host: HTMLElement = inject(ElementRef).nativeElement;
  private readonly speed = inject(AutoScrollSpeed);
  protected readonly layout = inject(Layout);

  /** The scrolling content. It must not contain this component. */
  readonly content = input<HTMLElement | null>(null);

  protected readonly running = signal(false);
  protected readonly scrollable = signal(false);
  protected readonly atEnd = signal(false);
  protected readonly unavailable = computed(() => this.atEnd() && !this.running());
  protected readonly label = computed(() =>
    this.running() ? '停止捲動' : this.unavailable() ? '已到底部' : '自動捲動',
  );
  protected readonly icon = computed(() =>
    this.running() ? 'pause' : this.unavailable() ? 'check' : 'play_arrow',
  );

  private scroller: HTMLElement | null = null;
  private engine: AutoScroller | null = null;

  constructor() {
    const cleanup = new AbortController();
    let observer: ResizeObserver | null = null;

    afterNextRender(() => {
      const scroller = findScroller(this.host);
      const content = this.content();
      this.scroller = scroller;
      this.engine = new AutoScroller({
        scroller,
        content,
        control: this.host,
        pixelsPerSecond: () => this.speed.pixelsPerSecond(),
        onChange: (running) => {
          this.running.set(running);
          this.measure();
        },
      });
      const options = { signal: cleanup.signal, passive: true };
      const measure = () => this.measure();
      const scrollSource = scroller === document.scrollingElement ? window : scroller;
      scrollSource.addEventListener('scroll', measure, options);
      window.addEventListener('resize', measure, options);
      if (typeof ResizeObserver !== 'undefined') {
        observer = new ResizeObserver(measure);
        observer.observe(scroller);
        if (content) {
          observer.observe(content);
        }
      }
      measure();
    });

    // Also covers moving from one article to another, which reuses the page.
    inject(Router)
      .events.pipe(
        filter((event) => event instanceof NavigationStart),
        takeUntilDestroyed(),
      )
      .subscribe(() => this.engine?.stop());

    inject(DestroyRef).onDestroy(() => {
      cleanup.abort();
      observer?.disconnect();
      this.engine?.stop();
      this.engine = null;
    });
  }

  protected toggle(): void {
    if (this.running()) {
      this.engine?.stop();
    } else {
      this.engine?.start();
    }
  }

  private measure(): void {
    if (this.scroller && !this.running()) {
      this.scrollable.set(canScroll(this.scroller));
      this.atEnd.set(isAtEnd(this.scroller));
    }
  }
}
