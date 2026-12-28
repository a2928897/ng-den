import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { FormField, form, maxLength, required, submit } from '@angular/forms/signals';
import { MatButtonModule } from '@angular/material/button';
import { Auth } from '../../core/auth';
import { Interactions } from '../../core/interactions';
import { Members } from '../../core/members';
import { ContentKind, InteractionComment, InteractionFile } from '../../core/models';
import { PageStatus } from '../page-status/page-status';

@Component({
  selector: 'app-interaction-panel',
  imports: [FormField, MatButtonModule, PageStatus],
  templateUrl: './interaction-panel.html',
  styleUrl: './interaction-panel.scss',
})
export class InteractionPanel {
  private readonly api = inject(Interactions);
  private readonly members = inject(Members);
  protected readonly auth = inject(Auth);

  readonly targetType = input.required<ContentKind>();
  readonly targetId = input.required<string>();

  protected readonly loading = signal(true);
  protected readonly error = signal<string | null>(null);
  protected readonly file = signal<InteractionFile | null>(null);
  protected readonly busy = signal(false);
  protected readonly replyTo = signal<string | null>(null);
  protected readonly commentModel = signal({ body: '' });
  protected readonly commentForm = form(this.commentModel, (path) => {
    required(path.body, { message: '請輸入留言' });
    maxLength(path.body, 1000, { message: '留言最多 1000 字' });
  });

  protected readonly likedByMe = computed(() => {
    const userId = this.auth.member()?.userId;
    return !!userId && (this.file()?.likes ?? []).some((like) => like.userId === userId);
  });
  protected readonly likeCount = computed(() => this.file()?.likes.length ?? 0);
  protected readonly roots = computed(() =>
    (this.file()?.comments ?? []).filter((comment) => !comment.parentId),
  );
  protected readonly visibleCommentCount = computed(
    () => (this.file()?.comments ?? []).filter((comment) => !comment.deletedAt).length,
  );

  constructor() {
    effect(() => {
      this.targetType();
      this.targetId();
      untracked(() => void this.reload());
    });
  }

  protected repliesOf(commentId: string): InteractionComment[] {
    return (this.file()?.comments ?? []).filter((comment) => comment.parentId === commentId);
  }

  protected authorName(authorId: string): string {
    return this.members.byId(authorId)?.displayName || '成員';
  }

  protected authorColor(authorId: string): string {
    return this.members.byId(authorId)?.avatarColor || '#5f6b7a';
  }

  protected formatWhen(value: string): string {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
      return value;
    }
    return new Intl.DateTimeFormat('zh-TW', {
      timeZone: 'Asia/Taipei',
      month: 'numeric',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).format(date);
  }

  protected async reload(): Promise<void> {
    this.loading.set(true);
    this.error.set(null);
    try {
      if (this.members.members().length === 0) {
        await this.members.load();
      }
      this.file.set(await this.api.getFile(this.targetType(), this.targetId()));
    } catch (error) {
      this.error.set(this.api.errorMessage(error));
    } finally {
      this.loading.set(false);
    }
  }

  protected async toggleLike(): Promise<void> {
    if (!this.auth.canWrite() || this.busy()) {
      return;
    }
    this.busy.set(true);
    try {
      const next = this.likedByMe()
        ? await this.api.unlike(this.targetType(), this.targetId())
        : await this.api.like(this.targetType(), this.targetId());
      this.file.set(next);
    } catch (error) {
      this.error.set(this.api.errorMessage(error));
    } finally {
      this.busy.set(false);
    }
  }

  protected startReply(commentId: string): void {
    this.replyTo.set(commentId);
  }

  protected cancelReply(): void {
    this.replyTo.set(null);
  }

  protected async onSubmit(event: Event): Promise<void> {
    event.preventDefault();
    await submit(this.commentForm, async () => {
      this.busy.set(true);
      try {
        const next = await this.api.addComment(
          this.targetType(),
          this.targetId(),
          this.commentModel().body,
          this.replyTo(),
        );
        this.file.set(next);
        this.commentModel.set({ body: '' });
        this.commentForm().reset();
        this.replyTo.set(null);
      } catch (error) {
        this.error.set(this.api.errorMessage(error));
      } finally {
        this.busy.set(false);
      }
    });
  }
}
