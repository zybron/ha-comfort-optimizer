import { afterEach, describe, expect, it } from 'vitest';

import './sheet';
import { Sheet } from './sheet';
import { render } from './test-utils';

afterEach(() => {
    document.body.innerHTML = '';
});

async function openSheet() {
    const el = await render<Sheet>('comfort-optimizer-sheet', { heading: 'Edit Whole house' });
    let closed = 0;
    el.addEventListener('sheet-close', () => closed++);
    return { el, closed: () => closed };
}

describe('sheet', () => {
    it('is a labelled modal dialog with its heading', async () => {
        const { el } = await openSheet();
        const panel = el.shadowRoot!.querySelector('[role=dialog]')!;
        expect(panel.getAttribute('aria-modal')).toBe('true');
        expect(panel.getAttribute('aria-label')).toBe('Edit Whole house');
        expect(el.shadowRoot!.textContent).toContain('Edit Whole house');
    });

    it('Escape, the backdrop and the close button close it', async () => {
        const { el, closed } = await openSheet();
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        expect(closed()).toBe(1);
        (el.shadowRoot!.querySelector('.backdrop') as HTMLElement).click();
        expect(closed()).toBe(2);
        (el.shadowRoot!.querySelector('button[aria-label=Close]') as HTMLElement).click();
        expect(closed()).toBe(3);
        // A click inside the panel does not.
        (el.shadowRoot!.querySelector('[role=dialog]') as HTMLElement).click();
        expect(closed()).toBe(3);
    });

    it('stops listening once removed', async () => {
        const { el, closed } = await openSheet();
        el.remove();
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        expect(closed()).toBe(0);
    });

    it('ignores close requests while busy, and disables the close button', async () => {
        const { el, closed } = await openSheet();
        el.busy = true;
        await el.updateComplete;
        const close = el.shadowRoot!.querySelector('button[aria-label=Close]') as HTMLButtonElement;
        expect(close.disabled).toBe(true);
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        (el.shadowRoot!.querySelector('.backdrop') as HTMLElement).click();
        close.click();
        expect(closed()).toBe(0);
    });

    it('leaves an Escape that a picker or dropdown handles alone', async () => {
        const { el, closed } = await openSheet();
        const handled = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });
        handled.preventDefault();
        document.dispatchEvent(handled);
        expect(closed()).toBe(0);
        const picker = document.createElement('ha-entity-picker');
        el.append(picker);
        picker.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, composed: true }));
        expect(closed()).toBe(0);
        const open = document.createElement('div');
        open.setAttribute('aria-expanded', 'true');
        el.append(open);
        open.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, composed: true }));
        expect(closed()).toBe(0);
        // A plain Escape from inside still closes.
        const input = document.createElement('input');
        el.append(input);
        input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, composed: true }));
        expect(closed()).toBe(1);
    });

    it('keeps Tab within the panel', async () => {
        const { el } = await openSheet();
        const first = document.createElement('button');
        const last = document.createElement('button');
        const disabled = document.createElement('button');
        disabled.disabled = true;
        for (const b of [first, last, disabled]) {
            b.slot = 'footer';
            el.append(b);
        }
        await el.updateComplete;
        const root = el.shadowRoot!;
        // Past the end: back to the first control (the close button).
        (root.querySelector('.trap.end') as HTMLElement).focus();
        expect(root.activeElement).toBe(root.querySelector('button[aria-label=Close]'));
        // Before the start: to the last enabled footer button.
        (root.querySelector('.trap.start') as HTMLElement).focus();
        expect(document.activeElement).toBe(last);
    });

    it('gives focus back to the opener when it closes', async () => {
        const opener = document.createElement('button');
        document.body.append(opener);
        opener.focus();
        const { el } = await openSheet();
        expect(document.activeElement).toBe(el);
        el.remove();
        expect(document.activeElement).toBe(opener);
    });
});
