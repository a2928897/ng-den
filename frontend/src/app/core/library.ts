import { HttpClient } from '@angular/common/http';
import { Service, inject } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { apiUrl } from './api';
import { ArticleDetail, ImageDetail } from './models';

@Service()
export class Library {
  private readonly http = inject(HttpClient);

  article(contentId: string): Promise<ArticleDetail> {
    return firstValueFrom(this.http.get<ArticleDetail>(apiUrl(`/api/v1/articles/${contentId}`)));
  }

  image(contentId: string): Promise<ImageDetail> {
    return firstValueFrom(this.http.get<ImageDetail>(apiUrl(`/api/v1/images/${contentId}`)));
  }
}
