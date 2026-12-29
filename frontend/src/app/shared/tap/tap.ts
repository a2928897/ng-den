import { Directive, output } from '@angular/core';

/** Movement in CSS pixels that turns a press into a drag. */
const MOVE_LIMIT = 10;

/**
 * Emits for a tap, a click, or keyboard activation. Drags and gestures with
 * more than one finger are ignored, including when the browser reports a click
 * at the end of them.
 */
@Directive({
  selector: '[appTap]',
  host: {
    '(pointerdown)': 'onPointerDown($event)',
    '(click)': 'onClick($event)',
  },
})
export class Tap {
  readonly appTap = output<void>();

  private start: { x: number; y: number } | null = null;
  private multiTouch = false;

  protected onPointerDown(event: PointerEvent): void {
    if (event.isPrimary) {
      this.start = { x: event.clientX, y: event.clientY };
      this.multiTouch = false;
    } else {
      this.multiTouch = true;
    }
  }

  protected onClick(event: MouseEvent): void {
    const { start, multiTouch } = this;
    this.start = null;
    this.multiTouch = false;
    // Keyboards and screen readers report a click without a position.
    const fromPointer = event.detail > 0;
    const moved =
      start !== null && Math.hypot(event.clientX - start.x, event.clientY - start.y) > MOVE_LIMIT;
    if (!fromPointer || (!multiTouch && !moved)) {
      this.appTap.emit();
    }
  }
}
