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
});
