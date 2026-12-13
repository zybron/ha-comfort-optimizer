import { afterEach, describe, expect, it } from 'vitest';

import './entity-input';
import { EntityInput } from './entity-input';
import { flush, render, sheetHass } from './test-utils';

const TAG = 'comfort-optimizer-entity-input';

afterEach(() => {
    document.body.innerHTML = '';
});

async function input(props: Record<string, unknown>) {
    const { hass } = sheetHass();
    const el = await render<EntityInput>(TAG, { hass, label: 'Thermostat', ...props });
    const changes: unknown[] = [];
    el.addEventListener('entity-change', (e) => changes.push((e as CustomEvent).detail.value));
    return { el, changes };
}

describe('entity input', () => {
    it('picker fallback renders plain input when picker missing', async () => {
        // Even when asked for, the picker is not used while its tag is unregistered.
        const { el, changes } = await input({ value: 'climate.main', domains: ['climate'], picker: true });
        const root = el.shadowRoot!;
        expect(root.querySelector('ha-entity-picker')).toBeNull();
        const plain = root.querySelector('input') as HTMLInputElement;
        expect(plain.value).toBe('climate.main');
        const options = [...root.querySelectorAll('datalist option')].map((o) => o.getAttribute('value'));
        expect(options).toEqual(['climate.main', 'climate.up']);
        expect(root.querySelector(`#${plain.getAttribute('list')}`)).toBeTruthy();
        expect(root.querySelector('.note')!.textContent).toContain('type an entity id');
        plain.value = 'climate.up';
        plain.dispatchEvent(new Event('change'));
        expect(changes).toEqual(['climate.up']);
    });

    it('filters the suggestions by device class', async () => {
        const { el } = await input({ value: [], multiple: true, domains: ['sensor'], deviceClasses: ['humidity'] });
        const options = [...el.shadowRoot!.querySelectorAll('datalist option')].map((o) => o.getAttribute('value'));
        expect(options).toEqual(['sensor.h1']);
    });

    it('a list adds typed entities and removes them by their chip', async () => {
        const { el, changes } = await input({ value: ['sensor.t1'], multiple: true, domains: ['sensor'] });
        const root = el.shadowRoot!;
        expect(root.textContent).toContain('Hall temperature');
        const plain = root.querySelector('input') as HTMLInputElement;
        plain.value = 'sensor.h1';
        plain.dispatchEvent(new Event('change'));
        expect(changes).toEqual([['sensor.t1', 'sensor.h1']]);
        expect(plain.value).toBe('');
        (root.querySelector('button[aria-label="Remove Hall temperature"]') as HTMLButtonElement).click();
        expect(changes[1]).toEqual([]);
    });

    it('uses ha-entity-picker when it is registered', async () => {
        customElements.define('ha-entity-picker', class extends HTMLElement {});
        const { el, changes } = await input({ value: 'climate.main', domains: ['climate'], picker: true });
        const picker = el.shadowRoot!.querySelector('ha-entity-picker') as HTMLElement & Record<string, unknown>;
        expect(picker).toBeTruthy();
        expect(picker.value).toBe('climate.main');
        expect(picker.includeDomains).toEqual(['climate']);
        expect(el.shadowRoot!.querySelector('.note')).toBeNull();
        picker.dispatchEvent(new CustomEvent('value-changed', { detail: { value: 'climate.up' } }));
        await flush(el);
        expect(changes).toEqual(['climate.up']);
    });
});
