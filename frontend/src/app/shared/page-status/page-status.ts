import { Component, input, output } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatProgressBarModule } from '@angular/material/progress-bar';

@Component({
  selector: 'app-page-status',
  imports: [MatButtonModule, MatProgressBarModule],
  templateUrl: './page-status.html',
  styleUrl: './page-status.scss',
})
export class PageStatus {
  readonly loading = input(false);
  readonly error = input<string | null>(null);
  readonly empty = input(false);
  readonly emptyTitle = input('目前沒有內容');
  readonly emptyDetail = input('歸檔完成後，文章與圖片會出現在這裡。');
  readonly retry = output<void>();
}
