import { Component, computed, input } from '@angular/core';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import DOMPurify from 'dompurify';
import { marked } from 'marked';
import { inject } from '@angular/core';

@Component({
  selector: 'app-markdown-view',
  template: `<div class="markdown" [innerHTML]="html()"></div>`,
  styleUrl: './markdown-view.scss',
})
export class MarkdownView {
  private readonly sanitizer = inject(DomSanitizer);
  readonly markdown = input('');

  protected readonly html = computed<SafeHtml>(() => {
    const raw = marked.parse(this.markdown(), { async: false }) as string;
    const clean = DOMPurify.sanitize(raw, { USE_PROFILES: { html: true } });
    return this.sanitizer.bypassSecurityTrustHtml(clean);
  });
}
