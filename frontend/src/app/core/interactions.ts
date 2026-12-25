import { HttpClient, HttpHeaders } from '@angular/common/http';
import { Service, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl, newPrefixedId, readApiError } from './api';
import { ContentKind, InteractionFile, InteractionSummary } from './models';

@Service()
export class Interactions {
  private readonly http = inject(HttpClient);

  getFile(targetType: ContentKind, targetId: string): Promise<InteractionFile> {
    return firstValueFrom(
      this.http.get<InteractionFile>(apiUrl(`/api/v1/interactions/${targetType}/${targetId}`)),
    );
  }

  getSummary(year: number): Promise<InteractionSummary> {
    return firstValueFrom(
      this.http.get<InteractionSummary>(apiUrl(`/api/v1/interactions/summary?year=${year}`)),
    );
  }

  like(targetType: ContentKind, targetId: string): Promise<InteractionFile> {
    return firstValueFrom(
      this.http.put<InteractionFile>(
        apiUrl(`/api/v1/interactions/${targetType}/${targetId}/like`),
        {},
        { headers: this.opHeaders() },
      ),
    );
  }

  unlike(targetType: ContentKind, targetId: string): Promise<InteractionFile> {
    return firstValueFrom(
      this.http.delete<InteractionFile>(
        apiUrl(`/api/v1/interactions/${targetType}/${targetId}/like`),
        { headers: this.opHeaders() },
      ),
    );
  }

  addComment(
    targetType: ContentKind,
    targetId: string,
    body: string,
    parentId: string | null,
  ): Promise<InteractionFile> {
    return firstValueFrom(
      this.http.post<InteractionFile>(
        apiUrl(`/api/v1/interactions/${targetType}/${targetId}/comments`),
        { id: newPrefixedId('cmt'), body, parentId },
        { headers: this.opHeaders() },
      ),
    );
  }

  errorMessage(error: unknown): string {
    return readApiError(error, '互動資料載入失敗');
  }

  private opHeaders(): HttpHeaders {
    return new HttpHeaders({ 'Idempotency-Key': newPrefixedId('op') });
  }
}
