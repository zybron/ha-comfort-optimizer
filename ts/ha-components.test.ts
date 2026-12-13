import { afterEach, describe, expect, it, vi } from 'vitest';

import { ensureEntityPickerLoaded } from './ha-components';

afterEach(() => {
    delete window.loadCardHelpers;
});

// In this order: the last test registers the picker for the rest of the file.
describe('ensureEntityPickerLoaded', () => {
    it('is false without the card helpers', async () => {
        expect(await ensureEntityPickerLoaded()).toBe(false);
    });

    it('is false when loading fails', async () => {
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
        window.loadCardHelpers = () => Promise.reject(new Error('no helpers'));
        expect(await ensureEntityPickerLoaded()).toBe(false);
        expect(warn).toHaveBeenCalledTimes(1);
        warn.mockRestore();
    });

    it('loads the picker through the entities card config element', async () => {
        const getConfigElement = vi.fn(async () => {
            customElements.define('ha-entity-picker', class extends HTMLElement {});
        });
        window.loadCardHelpers = async () => ({
            createCardElement: () => {
                const card = document.createElement('div') as unknown as HTMLElement & {
                    constructor: { getConfigElement?: () => Promise<unknown> };
                };
                Object.defineProperty(card, 'constructor', { value: { getConfigElement } });
                return card;
            },
            createRowElement: () => document.createElement('div')
        });
        expect(await ensureEntityPickerLoaded()).toBe(true);
        expect(getConfigElement).toHaveBeenCalledTimes(1);
        // Once registered, nothing is loaded again.
        expect(await ensureEntityPickerLoaded()).toBe(true);
        expect(getConfigElement).toHaveBeenCalledTimes(1);
    });
});
