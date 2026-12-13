import { describe, expect, it } from 'vitest';

import { EVENT_REFRESH, GetResponse } from '../types';
import { HomeCard } from './home-card';
import { home, mount, settle, stubHass } from './test-utils';

const TAG = 'comfort-optimizer-home-card';
const title = (el: Element) => el.shadowRoot!.querySelector('.ttl')!.textContent!.trim();
const refresh = (detail?: unknown) =>
    window.dispatchEvent(new CustomEvent(EVENT_REFRESH, { detail }));

describe('card data loading', () => {
    it('a refresh event refetches once and re-renders with the new data', async () => {
        const { hass, callWS } = stubHass([home()]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        expect(callWS).toHaveBeenCalledTimes(1);
        expect(title(el)).toBe('Home');
        callWS.mockResolvedValue({ entries: [home({ title: 'Renamed' })] } as GetResponse);
        refresh({});
        await settle(el);
        expect(callWS).toHaveBeenCalledTimes(2);
        expect(title(el)).toBe('Renamed');
    });

    it('a refresh for another entry is ignored; one for this entry or all is not', async () => {
        const { hass, callWS } = stubHass([home()]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        refresh({ entry_id: 'other' });
        await settle(el);
        expect(callWS).toHaveBeenCalledTimes(1);
        refresh({ entry_id: 'e1' });
        await settle(el);
        expect(callWS).toHaveBeenCalledTimes(2);
    });

    it('a removed card no longer listens', async () => {
        const { hass, callWS } = stubHass([home()]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        el.remove();
        refresh();
        await settle(el);
        expect(callWS).toHaveBeenCalledTimes(1);
    });

    it('setConfig during a load starts a fresh load and shows the new config', async () => {
        const { hass, callWS } = stubHass([home()]);
        const pending: Array<(value: unknown) => void> = [];
        callWS.mockImplementation(() => new Promise((resolve) => pending.push(resolve)));
        if (!customElements.get(TAG)) {
            customElements.define(TAG, HomeCard);
        }
        const el = document.createElement(TAG) as HomeCard;
        el.setConfig({ entry_id: 'e1' });
        el.hass = hass;
        document.body.append(el);
        await settle(el);
        el.setConfig({ entry_id: 'e2' });
        await settle(el);
        expect(callWS).toHaveBeenCalledTimes(2);
        // The first (stale) answer arrives last and must not win.
        pending[1]({ entries: [home({ entry_id: 'e2', title: 'Second' })] });
        await settle(el);
        pending[0]({ entries: [home({ entry_id: 'e1', title: 'First' })] });
        await settle(el);
        expect(title(el)).toBe('Second');
    });

    it('a failed refresh keeps the last values with a notice, cleared by the next load', async () => {
        const { hass, callWS } = stubHass([home()]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        const notice = () => el.shadowRoot!.querySelector('.stale');
        expect(notice()).toBeNull();
        callWS.mockRejectedValueOnce(new Error('connection lost'));
        refresh({});
        await settle(el);
        expect(title(el)).toBe('Home');
        expect(notice()!.textContent).toBe('Could not refresh; showing the last values');
        callWS.mockResolvedValue({ entries: [home({ title: 'Renamed' })] } as GetResponse);
        refresh({});
        await settle(el);
        expect(title(el)).toBe('Renamed');
        expect(notice()).toBeNull();
    });

    it('a refresh before the first load completes ends with the newest data', async () => {
        const { hass, callWS } = stubHass([home()]);
        const pending: Array<(value: unknown) => void> = [];
        callWS.mockImplementation(() => new Promise((resolve) => pending.push(resolve)));
        if (!customElements.get(TAG)) {
            customElements.define(TAG, HomeCard);
        }
        const el = document.createElement(TAG) as HomeCard;
        el.setConfig({ entry_id: 'e1' });
        el.hass = hass;
        document.body.append(el);
        await settle(el);
        expect(callWS).toHaveBeenCalledTimes(1);
        refresh({ entry_id: 'e1' });
        await settle(el);
        expect(callWS).toHaveBeenCalledTimes(2);
        // The refresh's answer comes first; the first load's (older) one must not win.
        pending[1]({ entries: [home({ title: 'Newer' })] });
        await settle(el);
        pending[0]({ entries: [home({ title: 'Older' })] });
        await settle(el);
        expect(title(el)).toBe('Newer');
        expect(callWS).toHaveBeenCalledTimes(2);
    });
});
