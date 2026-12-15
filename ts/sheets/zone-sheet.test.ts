import { afterEach, describe, expect, it } from 'vitest';

import './zone-sheet';
import { ZoneSheet } from './zone-sheet';
import {
    button, field, flush, hasButton, render, setEntity, sheetHass, text, typeInto, wsError
} from './test-utils';

const TAG = 'comfort-optimizer-zone-sheet';

async function openZone(zoneId: string | null = 'z1', admin = true) {
    const stub = sheetHass({ admin });
    const el = await render<ZoneSheet>(TAG, {
        hass: stub.hass,
        entry: stub.entry,
        zoneId,
        picker: false
    });
    const saved: unknown[] = [];
    el.addEventListener('sheet-saved', (e) => saved.push((e as CustomEvent).detail));
    return { ...stub, el, saved };
}

const row = (el: Element, key: string) =>
    el.shadowRoot!.querySelector(`[data-comfort="${key}"]`) as HTMLElement;
const link = (el: Element, key: string, label: string) =>
    [...row(el, key).querySelectorAll('button')].find(
        (b) => b.textContent!.trim() === label
    ) as HTMLButtonElement;

afterEach(() => {
    document.body.innerHTML = '';
});

describe('zone sheet', () => {
    it('zone sheet saves comfort-only change via update_zone', async () => {
        const { el, calls, saved } = await openZone();
        link(el, 'max_temp', 'override').click();
        await flush(el);
        const input = row(el, 'max_temp').querySelector('input') as HTMLInputElement;
        input.value = '77';
        input.dispatchEvent(new Event('input'));
        button(el, 'Save').click();
        await flush(el);
        // Only the changed override: no structural key, so no reload.
        expect(calls('comfort_optimizer/update_zone')).toEqual([
            {
                type: 'comfort_optimizer/update_zone',
                entry_id: 'e1',
                zone_id: 'z1',
                data: { max_temp: 77 }
            }
        ]);
        expect(saved).toEqual([{ entry_id: 'e1' }]);
    });

    it('a structural change sends only the changed keys', async () => {
        const { el, calls } = await openZone();
        typeInto(el, 'name', 'Downstairs');
        await setEntity(el, 'climate', 'climate.up');
        await flush(el);
        button(el, 'Save').click();
        await flush(el);
        expect(calls('comfort_optimizer/update_zone')[0].data).toEqual({
            name: 'Downstairs',
            climate: 'climate.up'
        });
    });

    it('covers every zone key of the dialog, and no quiet hours', async () => {
        const { el } = await openZone();
        for (const key of [
            'name', 'climate', 'temp_sensors', 'temp_combine', 'humidity_sensors',
            'power_sensor', 'dehumidifier', 'fan_control', 'window_sensors',
            'occupancy_sensors', 'bedroom', 'min_gap', 'write_min_change',
            'write_min_interval_min', 'manual_pause_h', 'unocc_delay_min',
            'recovery_min', 'stale_min'
        ]) {
            expect(field(el, key)).toBeTruthy();
        }
        // rated_kw shows while there is no power sensor (as in the dialog).
        expect(field(el, 'rated_kw')).toBeTruthy();
        expect(row(el, 'max_temp')).toBeTruthy();
        expect(row(el, 'dehum_max_overcool')).toBeTruthy();
        expect(row(el, 'quiet_start')).toBeNull();
        expect(row(el, 'quiet_end')).toBeNull();
    });

    it('override link sets value, reset link clears it', async () => {
        const { el, calls } = await openZone();
        // Max comes from the home: shown with "from home" and an override link.
        expect(row(el, 'max_temp').textContent).toContain('from home');
        link(el, 'max_temp', 'override').click();
        await flush(el);
        const input = row(el, 'max_temp').querySelector('input') as HTMLInputElement;
        expect(input.value).toBe('79.5');
        expect(link(el, 'max_temp', 'reset')).toBeTruthy();
        // Awake min is overridden (71): reset brings back the home value.
        expect((row(el, 'min_temp_awake').querySelector('input') as HTMLInputElement).value).toBe('71');
        link(el, 'min_temp_awake', 'reset').click();
        await flush(el);
        expect(row(el, 'min_temp_awake').textContent).toContain('70');
        expect(row(el, 'min_temp_awake').textContent).toContain('from home');
        button(el, 'Save').click();
        await flush(el);
        // The new override is set; the cleared one is sent as null.
        expect(calls('comfort_optimizer/update_zone')[0].data).toEqual({
            max_temp: 79.5,
            min_temp_awake: null
        });
    });

    it('server error shown under field', async () => {
        const { el, answers, saved } = await openZone();
        answers['comfort_optimizer/update_zone'] = () => Promise.reject(wsError('name_taken'));
        typeInto(el, 'name', 'Upstairs');
        button(el, 'Save').click();
        await flush(el);
        expect(field(el, 'name').querySelector('.ferr')!.textContent).toBe(
            'Another zone already has this name.'
        );
        // The input is kept and the sheet stays open.
        expect((field(el, 'name').querySelector('input') as HTMLInputElement).value).toBe('Upstairs');
        expect(saved).toEqual([]);
        expect(el.shadowRoot!.querySelector('.banner')).toBeNull();
    });

    it('a placeholder in an error text is filled in', async () => {
        const { el, answers } = await openZone();
        answers['comfort_optimizer/update_zone'] = () => Promise.reject(wsError('min_gap_invalid'));
        typeInto(el, 'min_gap', '12');
        button(el, 'Save').click();
        await flush(el);
        expect(field(el, 'min_gap').querySelector('.ferr')!.textContent).toBe(
            'Must be 0 or more and less than 10 F.'
        );
    });

    it('a refused value is shown under the field the server names', async () => {
        const { el, answers } = await openZone();
        answers['comfort_optimizer/update_zone'] = () =>
            Promise.reject(wsError('invalid_value', { field: 'stale_min' }));
        typeInto(el, 'name', 'Upstairs');
        button(el, 'Save').click();
        await flush(el);
        expect(field(el, 'stale_min').querySelector('.ferr')!.textContent).toBe(
            'This value is not allowed here. Check its type and range.'
        );
        // The error is in the collapsed Advanced section, which opens to show it.
        expect(el.shadowRoot!.querySelector('details')!.open).toBe(true);
        expect(el.shadowRoot!.querySelector('.banner')).toBeNull();
    });

    it('an error that names no field is shown in a banner', async () => {
        const { el, answers } = await openZone();
        answers['comfort_optimizer/update_zone'] = () => Promise.reject(wsError('comfort_invalid'));
        link(el, 'max_temp', 'override').click();
        await flush(el);
        button(el, 'Save').click();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.banner')!.textContent).toContain(
            "With these overrides the zone's comfort settings do not fit together."
        );
        expect(el.shadowRoot!.querySelectorAll('.ferr')).toHaveLength(0);
    });

    it('not_loaded while the home reloads keeps the sheet open with a message', async () => {
        const { el, answers, saved } = await openZone();
        answers['comfort_optimizer/update_zone'] = () => Promise.reject(wsError('not_loaded'));
        typeInto(el, 'name', 'Upstairs');
        button(el, 'Save').click();
        await flush(el);
        expect(text(el)).toContain('reloading, try again in a moment');
        expect(saved).toEqual([]);
        expect((field(el, 'name').querySelector('input') as HTMLInputElement).value).toBe('Upstairs');
    });

    it('save shows a pending state and cannot be submitted twice', async () => {
        const { el, answers, calls } = await openZone();
        let finish: (value: unknown) => void = () => undefined;
        answers['comfort_optimizer/update_zone'] = () => new Promise((resolve) => (finish = resolve));
        typeInto(el, 'name', 'Upstairs');
        const save = button(el, 'Save');
        save.click();
        save.click();
        await flush(el);
        expect(calls('comfort_optimizer/update_zone')).toHaveLength(1);
        const pending = el.shadowRoot!.querySelector('button.primary') as HTMLButtonElement;
        expect(pending.disabled).toBe(true);
        expect(pending.textContent!.trim()).toBe('Saving');
        finish(null);
        await flush(el);
        expect(calls('comfort_optimizer/update_zone')).toHaveLength(1);
    });

    it('remove asks for confirmation', async () => {
        const { el, calls, saved } = await openZone();
        button(el, 'Remove zone').click();
        await flush(el);
        expect(calls('comfort_optimizer/remove_zone')).toHaveLength(0);
        const confirm = el.shadowRoot!.querySelector('.confirm') as HTMLElement;
        expect(confirm.textContent).toContain('Remove Whole house?');
        // Keep goes back without removing.
        button(el, 'Keep').click();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.confirm')).toBeNull();
        button(el, 'Remove zone').click();
        await flush(el);
        button(el, 'Remove').click();
        await flush(el);
        expect(calls('comfort_optimizer/remove_zone')).toEqual([
            { type: 'comfort_optimizer/remove_zone', entry_id: 'e1', zone_id: 'z1' }
        ]);
        expect(saved).toEqual([{ entry_id: 'e1' }]);
    });

    // The devices start from the get reply's zone_defaults (recovery_min 25 there).
    it('add zone two steps then add_zone', async () => {
        const { el, calls, saved } = await openZone(null);
        expect(text(el)).toContain('New zone: devices');
        expect(hasButton(el, 'Remove zone')).toBe(false);
        typeInto(el, 'name', 'Upstairs');
        await setEntity(el, 'climate', 'climate.up');
        await flush(el);
        button(el, 'Next').click();
        await flush(el);
        expect(text(el)).toContain('New zone: comfort');
        // Comfort starts from the home's values.
        expect(row(el, 'max_temp').textContent).toContain('79.5');
        expect(row(el, 'max_temp').textContent).toContain('from home');
        link(el, 'humidity_goal', 'override').click();
        await flush(el);
        const input = row(el, 'humidity_goal').querySelector('input') as HTMLInputElement;
        input.value = '50';
        input.dispatchEvent(new Event('input'));
        expect(calls('comfort_optimizer/add_zone')).toHaveLength(0);
        button(el, 'Add zone').click();
        await flush(el);
        expect(calls('comfort_optimizer/add_zone')).toEqual([
            {
                type: 'comfort_optimizer/add_zone',
                entry_id: 'e1',
                data: {
                    name: 'Upstairs',
                    climate: 'climate.up',
                    temp_sensors: [],
                    temp_combine: 'mean',
                    humidity_sensors: [],
                    window_sensors: [],
                    occupancy_sensors: [],
                    bedroom: false,
                    min_gap: 2,
                    write_min_change: 1,
                    write_min_interval_min: 30,
                    manual_pause_h: 3,
                    unocc_delay_min: 30,
                    recovery_min: 25,
                    stale_min: 60,
                    humidity_goal: 50
                }
            }
        ]);
        expect(saved).toEqual([{ entry_id: 'e1' }]);
    });

    it('an add error on a device field goes back to the devices step', async () => {
        const { el, answers } = await openZone(null);
        answers['comfort_optimizer/add_zone'] = () => Promise.reject(wsError('climate_no_heat_cool'));
        typeInto(el, 'name', 'Upstairs');
        await setEntity(el, 'climate', 'sensor.t1');
        button(el, 'Next').click();
        await flush(el);
        button(el, 'Add zone').click();
        await flush(el);
        expect(text(el)).toContain('New zone: devices');
        expect(field(el, 'climate').querySelector('.ferr')!.textContent).toBe(
            'This climate entity can neither heat nor cool.'
        );
    });

    it('a refused comfort override is shown in its own row', async () => {
        const { el, answers, saved } = await openZone();
        answers['comfort_optimizer/update_zone'] = () =>
            Promise.reject(wsError('invalid_value', { field: 'max_temp' }));
        link(el, 'max_temp', 'override').click();
        await flush(el);
        typeInto(el, 'name', 'Upstairs');
        button(el, 'Save').click();
        await flush(el);
        expect(row(el, 'max_temp').querySelector('.ferr')!.textContent).toBe(
            'This value is not allowed here. Check its type and range.'
        );
        expect(el.shadowRoot!.querySelector('.banner')).toBeNull();
        expect(saved).toEqual([]);
    });

    it('a refused value of a field no row shows falls back to the banner', async () => {
        const { el, answers } = await openZone();
        answers['comfort_optimizer/update_zone'] = () =>
            Promise.reject(wsError('invalid_value', { field: 'not_a_field' }));
        typeInto(el, 'name', 'Upstairs');
        button(el, 'Save').click();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.banner')!.textContent).toContain(
            'This value is not allowed here. Check its type and range.'
        );
        expect(el.shadowRoot!.querySelectorAll('.ferr')).toHaveLength(0);
    });

    it('an add error on a comfort override stays on the comfort step, visible', async () => {
        const { el, answers } = await openZone(null);
        answers['comfort_optimizer/add_zone'] = () =>
            Promise.reject(wsError('invalid_value', { field: 'max_temp' }));
        typeInto(el, 'name', 'Upstairs');
        await setEntity(el, 'climate', 'climate.up');
        button(el, 'Next').click();
        await flush(el);
        link(el, 'max_temp', 'override').click();
        await flush(el);
        button(el, 'Add zone').click();
        await flush(el);
        expect(text(el)).toContain('New zone: comfort');
        expect(row(el, 'max_temp').querySelector('.ferr')!.textContent).toBe(
            'This value is not allowed here. Check its type and range.'
        );
    });

    it('an add error on a field of the other step moves to that step', async () => {
        const { el, answers } = await openZone(null);
        answers['comfort_optimizer/add_zone'] = () =>
            Promise.reject(wsError('invalid_value', { field: 'stale_min' }));
        typeInto(el, 'name', 'Upstairs');
        button(el, 'Next').click();
        await flush(el);
        button(el, 'Add zone').click();
        await flush(el);
        expect(text(el)).toContain('New zone: devices');
        expect(field(el, 'stale_min').querySelector('.ferr')).toBeTruthy();
    });

    const closes = (el: Element) => {
        let count = 0;
        el.addEventListener('sheet-close', () => count++);
        return () => count;
    };
    const escape = () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));

    it('a clean form closes at once', async () => {
        const { el } = await openZone();
        const closed = closes(el);
        escape();
        await flush(el);
        expect(closed()).toBe(1);
        expect(el.shadowRoot!.querySelector('.discard')).toBeNull();
    });

    it('unsaved changes ask before they are discarded', async () => {
        const { el } = await openZone();
        const closed = closes(el);
        typeInto(el, 'name', 'Upstairs');
        await flush(el);
        escape();
        await flush(el);
        expect(closed()).toBe(0);
        expect(el.shadowRoot!.querySelector('.discard')!.textContent).toContain('Discard changes?');
        button(el, 'Keep editing').click();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.discard')).toBeNull();
        expect((field(el, 'name').querySelector('input') as HTMLInputElement).value).toBe('Upstairs');
        // The backdrop asks too; Discard then closes.
        const sheet = el.shadowRoot!.querySelector('comfort-optimizer-sheet')!;
        (sheet.shadowRoot!.querySelector('.backdrop') as HTMLElement).click();
        await flush(el);
        button(el, 'Discard').click();
        await flush(el);
        expect(closed()).toBe(1);
    });

    it('a changed override and Cancel of a new zone also ask', async () => {
        const { el } = await openZone();
        const closed = closes(el);
        link(el, 'max_temp', 'override').click();
        await flush(el);
        escape();
        await flush(el);
        expect(closed()).toBe(0);
        expect(el.shadowRoot!.querySelector('.discard')).toBeTruthy();

        const add = await openZone(null);
        const addClosed = closes(add.el);
        typeInto(add.el, 'name', 'Attic');
        await flush(add.el);
        button(add.el, 'Cancel').click();
        await flush(add.el);
        expect(addClosed()).toBe(0);
        expect(add.el.shadowRoot!.querySelector('.discard')).toBeTruthy();
    });

    it('nothing closes the sheet while a save is pending', async () => {
        const { el, answers } = await openZone();
        const closed = closes(el);
        let finish: (value: unknown) => void = () => undefined;
        answers['comfort_optimizer/update_zone'] = () => new Promise((resolve) => (finish = resolve));
        typeInto(el, 'name', 'Upstairs');
        button(el, 'Save').click();
        await flush(el);
        const sheet = el.shadowRoot!.querySelector('comfort-optimizer-sheet')!;
        const close = sheet.shadowRoot!.querySelector('button[aria-label=Close]') as HTMLButtonElement;
        expect(close.disabled).toBe(true);
        escape();
        (sheet.shadowRoot!.querySelector('.backdrop') as HTMLElement).click();
        await flush(el);
        expect(closed()).toBe(0);
        expect(el.shadowRoot!.querySelector('.discard')).toBeNull();
        finish(null);
        await flush(el);
        expect(close.disabled).toBe(false);
    });

    it('while asking to discard, Escape and the backdrop mean Keep editing', async () => {
        const { el } = await openZone();
        const closed = closes(el);
        typeInto(el, 'name', 'Upstairs');
        await flush(el);
        escape();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.discard')).toBeTruthy();
        escape();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.discard')).toBeNull();
        escape();
        await flush(el);
        const sheet = el.shadowRoot!.querySelector('comfort-optimizer-sheet')!;
        (sheet.shadowRoot!.querySelector('.backdrop') as HTMLElement).click();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.discard')).toBeNull();
        expect(closed()).toBe(0);
        expect((field(el, 'name').querySelector('input') as HTMLInputElement).value).toBe('Upstairs');
    });

    it('an edit that is undone leaves the form clean', async () => {
        const stub = sheetHass();
        // A stored zone without rated_kw: typing and clearing it changes nothing.
        delete (stub.entry.zones[0].data as Record<string, unknown>).rated_kw;
        const el = await render<ZoneSheet>(TAG, { hass: stub.hass, entry: stub.entry, zoneId: 'z1', picker: false });
        const closed = closes(el);
        typeInto(el, 'name', 'Upstairs');
        typeInto(el, 'name', 'Whole house');
        typeInto(el, 'rated_kw', '3');
        typeInto(el, 'rated_kw', '');
        link(el, 'max_temp', 'override').click();
        await flush(el);
        link(el, 'max_temp', 'reset').click();
        await flush(el);
        escape();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.discard')).toBeNull();
        expect(closed()).toBe(1);
    });
});
