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

    const alerts = (el: Element) =>
        [...el.shadowRoot!.querySelectorAll('button[role=switch]')].find(
            (b) => b.getAttribute('aria-label') === 'Comfort alerts'
        ) as HTMLButtonElement | undefined;

    it('comfort alerts switch toggles the zone switch', async () => {
        const { hass, callService } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        expect(alerts(el)!.getAttribute('aria-checked')).toBe('false');
        alerts(el)!.click();
        expect(callService).toHaveBeenCalledWith('switch', 'turn_on', {
            entity_id: 'switch.main_comfort_alerts'
        });
        await settle(el);
        const states = baseStates();
        states['switch.main_comfort_alerts'] = { state: 'on', attributes: {} };
        el.hass = { ...hass, states };
        await settle(el);
        expect(alerts(el)!.getAttribute('aria-checked')).toBe('true');
        alerts(el)!.click();
        expect(callService).toHaveBeenLastCalledWith('switch', 'turn_off', {
            entity_id: 'switch.main_comfort_alerts'
        });
    });

    it('comfort alerts switch is disabled for non-admins and omitted without its entity', async () => {
        const { hass, callService } = stubHass([home()], baseStates(), false);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        expect(alerts(el)!.disabled).toBe(true);
        alerts(el)!.click();
        expect(callService).not.toHaveBeenCalled();

        const h = home();
        delete h.zones[0].entities.comfort_alerts;
        const el2 = await mount<ZoneCard>(ZoneCard, TAG, config, stubHass([h]).hass);
        expect(alerts(el2)).toBeUndefined();
        expect(text(el2)).not.toMatch(/undefined|NaN/);
    });

    it('the overflow menu closes on Escape and returns focus to its trigger', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'More actions')[0].click();
        await settle(el);
        expect(el.shadowRoot!.querySelector('[role=menu]')).not.toBeNull();
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        await settle(el);
        expect(el.shadowRoot!.querySelector('[role=menu]')).toBeNull();
        expect(el.shadowRoot!.activeElement).toBe(buttons(el, 'More actions')[0]);
    });

    it('the overflow menu closes on a click outside the card but not inside', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'More actions')[0].click();
        await settle(el);
        el.shadowRoot!.querySelector<HTMLElement>('.big')!.click();
        await settle(el);
        expect(el.shadowRoot!.querySelector('[role=menu]')).not.toBeNull();
        document.body.click();
        await settle(el);
        expect(el.shadowRoot!.querySelector('[role=menu]')).toBeNull();
    });

    it('arrow keys move between the menu items', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, hass);
        buttons(el, 'More actions')[0].click();
        await settle(el);
        const items = [...el.shadowRoot!.querySelectorAll<HTMLElement>('[role=menuitem]')];
        expect(el.shadowRoot!.activeElement).toBe(items[0]);
        items[0].dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
        expect(el.shadowRoot!.activeElement).toBe(items[1]);
        items[1].dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }));
        expect(el.shadowRoot!.activeElement).toBe(items[0]);
    });

    it('the timeline title follows the plan length', async () => {
        const rows = Array.from({ length: 48 }, (_, i) => ({
            t: new Date(Date.UTC(2026, 11, 12, 0, i * 15)).toISOString(),
            low: 70, high: 78, t_pred: 74, price: 1
        }));
        const states = baseStates();
        states['sensor.main_status'] = { state: 'active', attributes: { plan: rows } };
        const el = await mount<ZoneCard>(ZoneCard, TAG, config, stubHass([home()], states).hass);
        expect(text(el)).toContain('Next 12 hours');
        const dot = el.shadowRoot!.querySelector('circle.now')!;
        expect(Number(dot.getAttribute('cx'))).toBeGreaterThanOrEqual(3);
    });
});
