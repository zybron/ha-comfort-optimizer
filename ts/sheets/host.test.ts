import { afterEach, describe, expect, it } from 'vitest';

import { EVENT_ADD_ZONE, EVENT_EDIT, EVENT_REFRESH } from '../types';
import { installSheetHost, noteHass } from './host';
import { button, flush, sheetHass } from './test-utils';

afterEach(() => {
    document.body.innerHTML = '';
});

function setup(admin = true) {
    const stub = sheetHass({ admin });
    const host = installSheetHost();
    noteHass(stub.hass);
    const refreshes: unknown[] = [];
    const onRefresh = (e: Event) => refreshes.push((e as CustomEvent).detail);
    window.addEventListener(EVENT_REFRESH, onRefresh);
    const fire = (name: string, detail: unknown) =>
        // As a card fires it: bubbling and composed, reaching window.
        document.body.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, composed: true }));
    const sheet = () => host.shadowRoot!.querySelector(
        'comfort-optimizer-zone-sheet, comfort-optimizer-home-sheet'
    ) as (HTMLElement & { updateComplete: Promise<boolean> }) | null;
    const done = () => window.removeEventListener(EVENT_REFRESH, onRefresh);
    return { ...stub, host, refreshes, fire, sheet, done };
}

describe('sheet host', () => {
    it('is installed once', () => {
        const first = installSheetHost();
        const second = installSheetHost();
        expect(second).toBe(first);
        expect(document.querySelectorAll('comfort-optimizer-sheet-host')).toHaveLength(1);
    });

    it('opens the zone sheet for a zone edit and refreshes after save', async () => {
        const { host, fire, sheet, refreshes, calls, done } = setup();
        fire(EVENT_EDIT, { entry_id: 'e1', zone_id: 'z1' });
        await flush(host);
        const zone = sheet()!;
        expect(zone.tagName.toLowerCase()).toBe('comfort-optimizer-zone-sheet');
        expect((zone as unknown as { zoneId: string }).zoneId).toBe('z1');
        expect(calls('comfort_optimizer/get')[0]).toEqual({ type: 'comfort_optimizer/get', entry_id: 'e1' });
        await flush(zone);
        const name = zone.shadowRoot!.querySelector('[data-field="name"] input') as HTMLInputElement;
        name.value = 'Upstairs';
        name.dispatchEvent(new Event('input'));
        button(zone, 'Save').click();
        await flush(zone);
        await flush(host);
        expect(calls('comfort_optimizer/update_zone')).toHaveLength(1);
        expect(refreshes).toEqual([{ entry_id: 'e1' }]);
        expect(sheet()).toBeNull();
        done();
    });

    it('opens the home sheet for a home edit', async () => {
        const { host, fire, sheet, done } = setup();
        fire(EVENT_EDIT, { entry_id: 'e1', zone_id: null, section: 'comfort' });
        await flush(host);
        expect(sheet()!.tagName.toLowerCase()).toBe('comfort-optimizer-home-sheet');
        expect((sheet() as unknown as { section: string }).section).toBe('comfort');
        done();
    });

    it('opens the add sheet for add zone', async () => {
        const { host, fire, sheet, done } = setup();
        fire(EVENT_ADD_ZONE, { entry_id: 'e1' });
        await flush(host);
        const add = sheet()!;
        expect(add.tagName.toLowerCase()).toBe('comfort-optimizer-zone-sheet');
        expect((add as unknown as { zoneId: unknown }).zoneId).toBeNull();
        await flush(add);
        expect(add.shadowRoot!.textContent).toContain('New zone: devices');
        done();
    });

    it('closing the sheet removes it without a refresh', async () => {
        const { host, fire, sheet, refreshes, done } = setup();
        fire(EVENT_EDIT, { entry_id: 'e1', zone_id: 'z1' });
        await flush(host);
        await flush(sheet()!);
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        await flush(host);
        expect(sheet()).toBeNull();
        expect(refreshes).toEqual([]);
        done();
    });

    it('never opens for a non-admin', async () => {
        const { host, fire, sheet, calls, done } = setup(false);
        fire(EVENT_EDIT, { entry_id: 'e1', zone_id: 'z1' });
        fire(EVENT_ADD_ZONE, { entry_id: 'e1' });
        await flush(host);
        expect(sheet()).toBeNull();
        expect(host.shadowRoot!.querySelector('comfort-optimizer-sheet')).toBeNull();
        expect(calls('comfort_optimizer/get')).toHaveLength(0);
        done();
    });

    it('shows a message when the home cannot be loaded', async () => {
        const { host, fire, callWS, done } = setup();
        callWS.mockImplementationOnce(() => Promise.reject(new Error('gone')));
        fire(EVENT_EDIT, { entry_id: 'e1', zone_id: 'z1' });
        await flush(host);
        expect(host.shadowRoot!.querySelector('comfort-optimizer-sheet')!.textContent).toContain(
            'could not be loaded'
        );
        done();
    });

    it('a zone that no longer exists is reported, not edited', async () => {
        const { host, fire, sheet, done } = setup();
        fire(EVENT_EDIT, { entry_id: 'e1', zone_id: 'gone' });
        await flush(host);
        expect(sheet()).toBeNull();
        expect(host.shadowRoot!.textContent).toContain('This zone was not found');
        done();
    });

    it('Escape during a pending save keeps the sheet; the refresh follows the save', async () => {
        const { host, fire, sheet, refreshes, answers, done } = setup();
        let finish: (value: unknown) => void = () => undefined;
        answers['comfort_optimizer/update_zone'] = () => new Promise((resolve) => (finish = resolve));
        fire(EVENT_EDIT, { entry_id: 'e1', zone_id: 'z1' });
        await flush(host);
        const zone = sheet()!;
        await flush(zone);
        const name = zone.shadowRoot!.querySelector('[data-field="name"] input') as HTMLInputElement;
        name.value = 'Upstairs';
        name.dispatchEvent(new Event('input'));
        button(zone, 'Save').click();
        await flush(zone);
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        await flush(host);
        expect(sheet()).toBe(zone);
        finish(null);
        await flush(zone);
        await flush(host);
        expect(refreshes).toEqual([{ entry_id: 'e1' }]);
        expect(sheet()).toBeNull();
        done();
    });
});
