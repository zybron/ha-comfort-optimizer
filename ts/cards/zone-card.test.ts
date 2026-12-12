import { describe, expect, it } from 'vitest';

import { EVENT_EDIT } from '../types';
import { ZoneCard } from './zone-card';
import { baseStates, home, mount, settle, stubHass } from './test-utils';

const config = { entry_id: 'e1', zone_id: 'z1' };
const TAG = 'comfort-optimizer-zone-card';

const text = (el: Element) => el.shadowRoot!.textContent!.replace(/\s+/g, ' ');
const buttons = (el: Element, label: string) =>
    [...el.shadowRoot!.querySelectorAll('button')].filter(
        (b) => b.getAttribute('aria-label') === label
    );

describe('zone card', () => {
    it('zone card shows effective values and overridden marker', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        const t = text(el);
        expect(t).toContain('Whole house');
        expect(t).toContain('75.7');
        expect(t).toContain('54% RH');
        expect(t).toContain('outside 55');
        expect(t).toContain('Coasting through high price until 10:00');
        expect(t).toContain('Shadow');
        expect(t).toContain('78');
        expect(t).toContain('$0.50');
        expect(t).toContain('$0.07');
        expect(t).toContain('42');
        // Only Max (78) is overridden for this zone.
        const marks = el.shadowRoot!.querySelectorAll('.overridden');
        expect(marks).toHaveLength(1);
        expect(marks[0].closest('.cell')!.textContent).toContain('Max');
    });

    it('stepper calls number.set_value with step', async () => {
        const { hass, callService } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'Increase Max')[0].click();
        expect(callService).toHaveBeenCalledWith('number', 'set_value', {
            entity_id: 'number.main_max_temp',
            value: 78.5
        });
        buttons(el, 'Decrease Humidity')[0].click();
        expect(callService).toHaveBeenCalledWith('number', 'set_value', {
            entity_id: 'number.main_humidity_goal',
            value: 54
        });
    });

    it('a failing service call shows an inline error and clears pending', async () => {
        const { hass, callService } = stubHass([home()]);
        callService.mockRejectedValueOnce(new Error('Out of range'));
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'Increase Max')[0].click();
        await el.updateComplete;
        expect(buttons(el, 'Increase Max')[0].disabled).toBe(true);
        await settle(el);
        expect(text(el)).toContain('Out of range');
        expect(buttons(el, 'Increase Max')[0].disabled).toBe(false);
    });

    it('non-admin hides pencil and steppers', async () => {
        const { hass } = stubHass([home()], baseStates(), false);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        expect(buttons(el, 'Edit zone')).toHaveLength(0);
        expect(buttons(el, 'More actions')).toHaveLength(0);
        expect(el.shadowRoot!.querySelectorAll('.stepper')).toHaveLength(0);
        // The values are still shown.
        expect(text(el)).toContain('78');
    });

    it('pencil, Sleep and Away fire the edit event', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        const details: unknown[] = [];
        el.addEventListener(EVENT_EDIT, (e) => details.push((e as CustomEvent).detail));
        buttons(el, 'Edit zone')[0].click();
        [...el.shadowRoot!.querySelectorAll('button.cell')]
            .filter((b) => /Sleep|Away/.test(b.textContent!))
            .forEach((b) => (b as HTMLButtonElement).click());
        expect(details).toEqual([
            { entry_id: 'e1', zone_id: 'z1' },
            { entry_id: 'e1', zone_id: 'z1', section: 'comfort' },
            { entry_id: 'e1', zone_id: 'z1', section: 'comfort' }
        ]);
    });

    it('overflow menu presses the reset and relearn buttons', async () => {
        const { hass, callService } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'More actions')[0].click();
        await el.updateComplete;
        const items = [...el.shadowRoot!.querySelectorAll('[role=menuitem]')] as HTMLElement[];
        expect(items.map((i) => i.textContent!.trim())).toEqual([
            'Reset to home values',
            'Re-learn baseline'
        ]);
        items[0].click();
        expect(callService).toHaveBeenCalledWith('button', 'press', {
            entity_id: 'button.main_reset_overrides'
        });
    });

    it('overflow items without an entity are omitted', async () => {
        const h = home();
        delete h.zones[0].entities.relearn_baseline;
        const { hass } = stubHass([h]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'More actions')[0].click();
        await el.updateComplete;
        expect(el.shadowRoot!.querySelectorAll('[role=menuitem]')).toHaveLength(1);
    });

    it('missing states render -- and never undefined or NaN', async () => {
        const { hass } = stubHass([home()], {});
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        const t = text(el);
        expect(t).toContain('--');
        expect(t).not.toMatch(/undefined|NaN/);
        expect(t).not.toContain('Shadow');
    });

    it('an error-only entry shows a quiet message', async () => {
        const { hass } = stubHass([{ entry_id: 'e1', title: 'Home', error: 'comfort_invalid' }]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        expect(text(el)).toContain('could not be loaded');
    });

    it('a zone that does not exist shows a quiet message', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, { entry_id: 'e1', zone_id: 'gone' }, hass);
        expect(text(el)).toContain('not found');
    });

    it('a not_loaded answer while the home reloads shows a quiet message', async () => {
        const { hass, callService } = stubHass([home()]);
        callService.mockRejectedValueOnce({ code: 'not_loaded', message: 'not_loaded' });
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'Increase Max')[0].click();
        await settle(el);
        expect(text(el)).toContain('reloading');
    });
});
