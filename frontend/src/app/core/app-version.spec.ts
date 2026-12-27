import { currentAppUpdatedAt, currentAppVersion, formatAppUpdatedAt } from './app-version';

describe('app version stamp', () => {
  it('exposes the baked frontend version', () => {
    expect(currentAppVersion().length).toBeGreaterThan(0);
  });

  it('formats the update time in Taipei', () => {
    expect(formatAppUpdatedAt('2026-12-27T11:02:00.000Z')).toContain('2026');
    expect(currentAppUpdatedAt().length).toBeGreaterThan(0);
  });
});
