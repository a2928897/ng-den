import { appVersion } from '../../environments/app-version';

export function formatAppUpdatedAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat('zh-TW', {
    timeZone: 'Asia/Taipei',
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(date);
}

export function currentAppVersion(): string {
  return appVersion.version;
}

export function currentAppUpdatedAt(): string {
  return formatAppUpdatedAt(appVersion.updatedAt);
}
