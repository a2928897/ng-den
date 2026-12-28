import { LocalStore } from './local-store';
import { CatalogItem, LoginResponse, MemberProfile } from './models';

export const TEST_MEMBER: MemberProfile = {
  userId: 'usr_test',
  username: 'tester',
  displayName: '測試成員',
  avatarColor: '#5f6b7a',
  role: 'member',
  status: 'active',
  mustChangePassword: false,
};

export const TEST_SESSION: LoginResponse = {
  accessToken: 'access-1',
  refreshToken: 'refresh-1',
  tokenType: 'Bearer',
  expiresIn: 900,
  mustChangePassword: false,
  member: TEST_MEMBER,
};

export function testItem(id: string, type: 'article' | 'image', updatedAt: string): CatalogItem {
  return { id, type, title: id, createdAt: updatedAt, updatedAt, tags: [], source: 'test' };
}

/** Signs a member in on this device, as a previous visit would have. */
export function saveTestSession(): void {
  localStorage.setItem('ng-den.refreshToken', TEST_SESSION.refreshToken);
  localStorage.setItem('ng-den.member', JSON.stringify(TEST_MEMBER));
}

/** In-memory stand-in, because the test DOM has no IndexedDB or Cache Storage. */
export class MemoryStore implements Pick<LocalStore, keyof LocalStore> {
  readonly json = new Map<string, unknown>();
  readonly media = new Map<string, Blob>();
  readonly cleared: string[] = [];
  retained: ReadonlyMap<string, string> | null = null;

  async read<T>(userId: string, key: string): Promise<T | undefined> {
    return this.json.get(`${userId}|${key}`) as T | undefined;
  }

  async write(userId: string, key: string, value: unknown): Promise<void> {
    this.json.set(`${userId}|${key}`, structuredClone(value));
  }

  async readMedia(userId: string, key: string): Promise<Blob | undefined> {
    return this.media.get(`${userId}|${key}`);
  }

  async writeMedia(userId: string, key: string, blob: Blob): Promise<void> {
    this.media.set(`${userId}|${key}`, blob);
  }

  async retain(_userId: string, versions: ReadonlyMap<string, string>): Promise<void> {
    this.retained = versions;
  }

  async clear(userId: string): Promise<void> {
    this.cleared.push(userId);
    for (const store of [this.json, this.media]) {
      for (const key of store.keys()) {
        if (key.startsWith(`${userId}|`)) {
          store.delete(key);
        }
      }
    }
  }
}
