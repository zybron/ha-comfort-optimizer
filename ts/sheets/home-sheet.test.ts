import { afterEach, describe, expect, it } from 'vitest';

import './home-sheet';
import { HomeSheet } from './home-sheet';
import { button, field, flush, render, sheetHass, sheetHome, text, typeInto, wsError } from './test-utils';

const TAG = 'comfort-optimizer-home-sheet';

async function openHome(entry = sheetHome()) {
    const stub = sheetHass({ entry });
    const el = await render<HomeSheet>(TAG, { hass: stub.hass, entry, picker: false });
    const saved: unknown[] = [];
    el.addEventListener('sheet-saved', (e) => saved.push((e as CustomEvent).detail));
    return { ...stub, el, saved };
}

const select = (el: Element, key: string) => field(el, key).querySelector('select') as HTMLSelectElement;
function choose(el: Element, key: string, value: string): void {
    const s = select(el, key);
    s.value = value;
    s.dispatchEvent(new Event('change'));
}

afterEach(() => {
    document.body.innerHTML = '';
});

describe('home sheet', () => {
    it('covers the home keys of the dialog and the comfort defaults with quiet hours', async () => {
        const { el } = await openHome();
        for (const key of [
            'weather', 'price_mode', 'price_sensor', 'outdoor_temp', 'outdoor_humidity',
            'aqi_sensor', 'people', 'notify_mode', 'notify_script', 'hands_off',
            'home_window_sensors', 'max_temp', 'sleep_start', 'unocc_humidity_goal',
            'precondition_limit', 'dehum_cool_floor', 'dehum_max_overcool', 'quiet_start',
            'quiet_end'
        ]) {
            expect(field(el, key)).toBeTruthy();
        }
        expect((field(el, 'quiet_start').querySelector('input') as HTMLInputElement).value).toBe('22:00');
    });

    it('a comfort-only change sends only that value', async () => {
        const { el, calls, saved } = await openHome();
        typeInto(el, 'max_temp', '80');
        button(el, 'Save').click();
        await flush(el);
        expect(calls('comfort_optimizer/update_home')).toEqual([
            { type: 'comfort_optimizer/update_home', entry_id: 'e1', values: { max_temp: 80 } }
        ]);
        expect(saved).toEqual([{ entry_id: 'e1' }]);
    });

    it('price source and notify mode switch their fields', async () => {
        const { el, calls } = await openHome();
        choose(el, 'price_mode', 'flat');
        await flush(el);
        expect(el.shadowRoot!.querySelector('[data-field="price_sensor"]')).toBeNull();
        typeInto(el, 'flat_price', '0.15');
        choose(el, 'notify_mode', 'services');
        await flush(el);
        expect(el.shadowRoot!.querySelector('[data-field="notify_script"]')).toBeNull();
        const box = field(el, 'notify_services').querySelector(
            'input[value="notify.mobile_app_ann"]'
        ) as HTMLInputElement;
        // send_message needs an entity, so it is not offered (as in the dialog).
        expect(field(el, 'notify_services').textContent).not.toContain('send_message');
        box.click();
        await flush(el);
        button(el, 'Save').click();
        await flush(el);
        expect(calls('comfort_optimizer/update_home')[0].values).toEqual({
            price_mode: 'flat',
            flat_price: 0.15,
            notify_mode: 'services',
            notify_services: ['notify.mobile_app_ann']
        });
    });

    it('schedule mode points to the Configure dialog for rate periods', async () => {
        const entry = sheetHome();
        entry.home.price_mode = 'schedule';
        entry.home.default_price = 0.1;
        entry.home.rate_periods = [{ name: 'Peak' }];
        const { el } = await openHome(entry);
        expect(field(el, 'default_price')).toBeTruthy();
        const note = el.shadowRoot!.querySelector('.rates') as HTMLElement;
        expect(note.textContent).toContain("edit in the integration's Configure dialog");
        expect(note.querySelector('a')!.getAttribute('href')).toBe(
            '/config/integrations/integration/comfort_optimizer#config_entry=e1'
        );
    });

    it('a price sensor error is shown under the price sensor', async () => {
        const { el, answers } = await openHome();
        answers['comfort_optimizer/update_home'] = () => Promise.reject(wsError('price_sensor_required'));
        typeInto(el, 'max_temp', '80');
        button(el, 'Save').click();
        await flush(el);
        expect(field(el, 'price_sensor').querySelector('.ferr')!.textContent).toBe('Choose a price sensor.');
    });

    it('a zone conflict is shown in a banner with its zone', async () => {
        const { el, answers } = await openHome();
        answers['comfort_optimizer/update_home'] = () =>
            Promise.reject(wsError('zone_overrides_invalid', { zone: 'Whole house' }));
        typeInto(el, 'max_temp', '60');
        button(el, 'Save').click();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.banner')!.textContent).toContain(
            'These settings conflict with the comfort overrides of zone Whole house.'
        );
        expect(text(el)).not.toContain('Saving');
    });

    it('unsaved home changes ask before they are discarded', async () => {
        const { el } = await openHome();
        let closed = 0;
        el.addEventListener('sheet-close', () => closed++);
        typeInto(el, 'max_temp', '81');
        await flush(el);
        button(el, 'Cancel').click();
        await flush(el);
        expect(closed).toBe(0);
        expect(el.shadowRoot!.querySelector('.discard')!.textContent).toContain('Discard changes?');
        button(el, 'Keep editing').click();
        await flush(el);
        expect(el.shadowRoot!.querySelector('.discard')).toBeNull();
        expect((field(el, 'max_temp').querySelector('input') as HTMLInputElement).value).toBe('81');
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
        await flush(el);
        button(el, 'Discard').click();
        await flush(el);
        expect(closed).toBe(1);
    });
});
