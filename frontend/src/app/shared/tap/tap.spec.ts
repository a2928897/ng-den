import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Tap } from './tap';

@Component({
  imports: [Tap],
  template: `<div (appTap)="taps = taps + 1"></div>`,
})
class Host {
  taps = 0;
}

describe('Tap', () => {
  let host: Host;
  let target: HTMLElement;

  beforeEach(async () => {
    const fixture = TestBed.createComponent(Host);
    await fixture.whenStable();
    host = fixture.componentInstance;
    target = fixture.nativeElement.querySelector('div');
  });

  function down(x: number, isPrimary = true): void {
    target.dispatchEvent(
      Object.assign(new MouseEvent('pointerdown', { clientX: x, clientY: 50 }), { isPrimary }),
    );
  }

  function click(x: number, detail = 1): void {
    target.dispatchEvent(new MouseEvent('click', { clientX: x, clientY: 50, detail }));
  }

  it('emits for a tap that stays in place', () => {
    down(100);
    click(104);
    expect(host.taps).toBe(1);
  });

  it('ignores a drag that ends with a click', () => {
    down(100);
    click(180);
    expect(host.taps).toBe(0);
  });

  it('ignores a gesture with two fingers, then accepts the next tap', () => {
    down(100);
    down(160, false);
    click(100);
    expect(host.taps).toBe(0);

    down(100);
    click(100);
    expect(host.taps).toBe(1);
  });

  it('emits for keyboard activation', () => {
    click(0, 0);
    expect(host.taps).toBe(1);
  });
});
