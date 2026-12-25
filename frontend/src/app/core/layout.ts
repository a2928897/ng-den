import { Service, computed, signal } from '@angular/core';

@Service()
export class Layout {
  private readonly widthState = signal(readWidth());

  readonly width = this.widthState.asReadonly();
  readonly compact = computed(() => this.widthState() < 600);
  readonly medium = computed(() => this.widthState() >= 600 && this.widthState() < 840);
  readonly expanded = computed(() => this.widthState() >= 840);
  readonly useRail = computed(() => this.widthState() >= 600);
  readonly twoPane = computed(() => this.widthState() >= 840);

  constructor() {
    if (typeof window === 'undefined') {
      return;
    }
    const update = () => this.widthState.set(readWidth());
    window.addEventListener('resize', update);
    window.visualViewport?.addEventListener('resize', update);
  }
}

function readWidth(): number {
  if (typeof window === 'undefined') {
    return 390;
  }
  return window.innerWidth;
}
