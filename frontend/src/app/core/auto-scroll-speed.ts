import { Service, computed, signal } from '@angular/core';

const STORAGE_KEY = 'ng-den.autoScrollSpeed';

export interface AutoScrollLevel {
  id: string;
  label: string;
  /** CSS pixels per second. One line of article text is about 25 pixels. */
  pixelsPerSecond: number;
}

export const AUTO_SCROLL_LEVELS: readonly AutoScrollLevel[] = [
  { id: 'slowest', label: '很慢', pixelsPerSecond: 8 },
  { id: 'slow', label: '慢', pixelsPerSecond: 12 },
  { id: 'normal', label: '標準', pixelsPerSecond: 20 },
  { id: 'fast', label: '快', pixelsPerSecond: 32 },
  { id: 'fastest', label: '很快', pixelsPerSecond: 50 },
];

const DEFAULT_LEVEL = AUTO_SCROLL_LEVELS[2];

/** The auto-scroll speed chosen on this device. It stays after signing out. */
@Service()
export class AutoScrollSpeed {
  private readonly levelState = signal(readSavedLevel());

  readonly levels = AUTO_SCROLL_LEVELS;
  readonly level = this.levelState.asReadonly();
  readonly pixelsPerSecond = computed(() => this.levelState().pixelsPerSecond);

  choose(id: string): void {
    const level = findLevel(id);
    if (!level) {
      return;
    }
    this.levelState.set(level);
    try {
      localStorage.setItem(STORAGE_KEY, level.id);
    } catch {
      // Storage can be blocked. The choice still applies until the app closes.
    }
  }
}

function findLevel(id: string | null): AutoScrollLevel | undefined {
  return AUTO_SCROLL_LEVELS.find((level) => level.id === id);
}

function readSavedLevel(): AutoScrollLevel {
  try {
    return findLevel(localStorage.getItem(STORAGE_KEY)) ?? DEFAULT_LEVEL;
  } catch {
    return DEFAULT_LEVEL;
  }
}
