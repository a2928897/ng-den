import { TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { AUTO_SCROLL_LEVELS, AutoScrollSpeed } from './auto-scroll-speed';

const KEY = 'ng-den.autoScrollSpeed';

function reopen(): AutoScrollSpeed {
  TestBed.resetTestingModule();
  return TestBed.inject(AutoScrollSpeed);
}

describe('AutoScrollSpeed', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it('starts at the standard level', () => {
    const speed = reopen();
    expect(speed.level().id).toBe('normal');
    expect(speed.pixelsPerSecond()).toBe(20);
  });

  it('lists levels from slowest to fastest', () => {
    const speeds = AUTO_SCROLL_LEVELS.map((level) => level.pixelsPerSecond);
    expect(speeds).toEqual([...speeds].sort((a, b) => a - b));
    expect(new Set(speeds).size).toBe(speeds.length);
  });

  it('remembers the chosen level on this device', () => {
    reopen().choose('fast');
    expect(localStorage.getItem(KEY)).toBe('fast');
    expect(reopen().level().id).toBe('fast');
  });

  it('falls back to the standard level for an unknown saved value', () => {
    localStorage.setItem(KEY, 'warp');
    const speed = reopen();
    expect(speed.level().id).toBe('normal');
    speed.choose('warp');
    expect(speed.level().id).toBe('normal');
  });

  it('still applies the choice when storage is blocked', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    const speed = reopen();
    expect(speed.level().id).toBe('normal');
    speed.choose('slow');
    expect(speed.level().id).toBe('slow');
  });
});
