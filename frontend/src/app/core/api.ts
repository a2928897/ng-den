import { HttpErrorResponse } from '@angular/common/http';
import { environment } from '../../environments/environment';

export function apiUrl(path: string): string {
  const base = environment.apiBaseUrl.replace(/\/$/, '');
  const suffix = path.startsWith('/') ? path : `/${path}`;
  return `${base}${suffix}`;
}

export function readApiError(error: unknown, fallback = '發生錯誤，請稍後再試'): string {
  if (error instanceof HttpErrorResponse) {
    if (error.status === 0) {
      return '無法連線到伺服器';
    }
    const detail = error.error;
    if (typeof detail === 'string' && detail.trim()) {
      return detail;
    }
    if (detail && typeof detail === 'object' && 'detail' in detail) {
      const message = (detail as { detail: unknown }).detail;
      if (typeof message === 'string' && message.trim()) {
        return message;
      }
    }
    if (error.status === 401) {
      return '請重新登入';
    }
    if (error.status === 403) {
      return '沒有權限執行這個操作';
    }
    if (error.status === 404) {
      return '找不到這筆內容';
    }
  }
  return fallback;
}

const CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';

export function newPrefixedId(prefix: string): string {
  return `${prefix}_${newUlid()}`;
}

export function newUlid(): string {
  let time = Date.now();
  const timeChars = new Array<string>(10);
  for (let i = 9; i >= 0; i -= 1) {
    timeChars[i] = CROCKFORD[time % 32] ?? '0';
    time = Math.floor(time / 32);
  }
  const random = new Uint8Array(16);
  crypto.getRandomValues(random);
  let bits = 0;
  let value = 0;
  let index = 0;
  const randomChars: string[] = [];
  while (randomChars.length < 16) {
    if (bits < 5) {
      value = (value << 8) | (random[index] ?? 0);
      index += 1;
      bits += 8;
    }
    bits -= 5;
    randomChars.push(CROCKFORD[(value >>> bits) & 31] ?? '0');
  }
  return `${timeChars.join('')}${randomChars.join('')}`;
}
