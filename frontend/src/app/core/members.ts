import { HttpClient } from '@angular/common/http';
import { Service, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl } from './api';
import { Auth } from './auth';
import { PublicMember } from './models';

@Service()
export class Members {
  private readonly http = inject(HttpClient);
  private readonly membersState = signal<PublicMember[]>([]);

  readonly members = this.membersState.asReadonly();

  constructor() {
    inject(Auth).onSessionEnd(() => this.membersState.set([]));
  }

  async load(): Promise<void> {
    const response = await firstValueFrom(
      this.http.get<{ members: PublicMember[] }>(apiUrl('/api/v1/members')),
    );
    this.membersState.set(response.members ?? []);
  }

  byId(userId: string): PublicMember | undefined {
    return this.membersState().find((member) => member.userId === userId);
  }
}
