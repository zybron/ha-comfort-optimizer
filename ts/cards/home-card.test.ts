import { describe, expect, it } from 'vitest';

import { EVENT_EDIT } from '../types';
import { HomeCard } from './home-card';
import { baseStates, home, mount, settle, stubHass } from './test-utils';

const TAG = 'comfort-optimizer-home-card';
const text = (el: Element) => el.shadowRoot!.textContent!.replace(/\s+/g, ' ');
const switchOf = (el: Element, label: string) =>
    [...el.shadowRoot!.querySelectorAll('button[role=switch]')].find(
        (b) => b.getAttribute('aria-label') === label
    ) as HTMLButtonElement;

describe('home card', () => {
    it('home card toggles window_suggestions switch', async () => {
        const { hass, callService } = stubHass([home()]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        const toggle = switchOf(el, 'Window suggestions');
        expect(toggle.getAttribute('aria-checked')).toBe('false');
        toggle.click();
        expect(callService).toHaveBeenCalledWith('switch', 'turn_on', {
            entity_id: 'switch.home_window_suggestions'
        });
        await settle(el);

        const states = baseStates();
        states['switch.home_window_suggestions'] = { state: 'on', attributes: {} };
        el.hass = { ...hass, states };
        await settle(el);
        expect(switchOf(el, 'Window suggestions').getAttribute('aria-checked')).toBe('true');
        switchOf(el, 'Window suggestions').click();
        expect(callService).toHaveBeenLastCalledWith('switch', 'turn_off', {
            entity_id: 'switch.home_window_suggestions'
        });
    });

    it('shows status, tiles, quiet hours and defaults', async () => {
        const { hass, callService } = stubHass([home()]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        const t = text(el);
        expect(t).toContain('Running');
        expect(t).toContain('price sensor');
        expect(t).toContain('1 zone');
        expect(t).toContain('$0.84');
        expect(t).toContain('$0.12');
        expect(t).toContain('Closed');
        expect(t).toContain('script.notify_people');
        expect(t).toContain('22:00');
        expect(t).toContain('07:00');
        expect(t).toContain('79.5');
        (el.shadowRoot!.querySelector('[aria-label="Increase Awake min"]') as HTMLElement).click();
        expect(callService).toHaveBeenCalledWith('number', 'set_value', {
            entity_id: 'number.home_min_temp_awake',
            value: 70.5
        });
        switchOf(el, 'Enabled').click();
        expect(callService).toHaveBeenCalledWith('switch', 'turn_off', {
            entity_id: 'switch.home_enabled'
        });
    });

    it('pencil fires the edit event for the home', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        const details: unknown[] = [];
        el.addEventListener(EVENT_EDIT, (e) => details.push((e as CustomEvent).detail));
        (el.shadowRoot!.querySelector('[aria-label="Edit home"]') as HTMLElement).click();
        expect(details).toEqual([{ entry_id: 'e1', zone_id: null }]);
    });

    it('non-admin cannot edit or toggle', async () => {
        const { hass, callService } = stubHass([home()], baseStates(), false);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        expect(el.shadowRoot!.querySelector('[aria-label="Edit home"]')).toBeNull();
        expect(el.shadowRoot!.querySelectorAll('.stepper')).toHaveLength(0);
        const toggle = switchOf(el, 'Window suggestions');
        expect(toggle.disabled).toBe(true);
        toggle.click();
        expect(callService).not.toHaveBeenCalled();
    });

    it('an error-only entry shows a quiet message', async () => {
        const { hass } = stubHass([{ entry_id: 'e1', title: 'Home', error: 'comfort_invalid' }]);
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        expect(text(el)).toContain('could not be loaded');
    });

    it('missing states render -- and never undefined or NaN', async () => {
        const { hass } = stubHass([home()], {});
        const el = await mount<HomeCard>(HomeCard, TAG, { entry_id: 'e1' }, hass);
        const t = text(el);
        expect(t).toContain('--');
        expect(t).not.toMatch(/undefined|NaN/);
    });
});
