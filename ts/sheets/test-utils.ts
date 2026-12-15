import { vi } from 'vitest';

import { EntityState, HomeAssistant, HomeInfo } from '../types';

/** A home as `comfort_optimizer/get` returns it to an administrator. */
export function sheetHome(): HomeInfo {
    return {
        entry_id: 'e1',
        title: 'Home',
        unit: '\u00b0F',
        home: {
            weather: 'weather.outside',
            price_mode: 'sensor',
            price_sensor: 'sensor.price',
            default_price: null,
            flat_price: null,
            outdoor_temp: null,
            outdoor_humidity: null,
            aqi_sensor: null,
            people: ['person.ann'],
            notify_mode: 'script',
            notify_script: 'script.notify_people',
            notify_services: [],
            hands_off: [],
            home_window_sensors: [],
            rate_periods: [],
            max_temp: 79.5,
            min_temp_awake: 70,
            min_temp_asleep: 67,
            sleep_start: '23:00:00',
            sleep_end: '06:00:00',
            humidity_goal: 55,
            unocc_max_temp: 82,
            unocc_min_temp: 64,
            unocc_humidity_goal: 60,
            precondition_limit: 74,
            dehum_cool_floor: 74,
            dehum_max_overcool: 2,
            quiet_start: '22:00:00',
            quiet_end: '07:00:00'
        },
        home_device_id: 'd0',
        home_entities: {},
        // As the backend's zone_defaults, but recovery_min differs to show it is used.
        zone_defaults: {
            temp_combine: 'mean',
            bedroom: false,
            min_gap: 2,
            write_min_change: 1,
            write_min_interval_min: 30,
            manual_pause_h: 3,
            unocc_delay_min: 30,
            recovery_min: 25,
            stale_min: 60
        },
        zone_keys: [
            'name', 'climate', 'temp_combine', 'bedroom', 'min_gap', 'power_sensor', 'rated_kw',
            'dehumidifier', 'dehum_power_sensor', 'dehum_rated_w', 'fan_control', 'temp_sensors',
            'humidity_sensors', 'window_sensors', 'occupancy_sensors', 'write_min_change',
            'write_min_interval_min', 'manual_pause_h', 'unocc_delay_min', 'recovery_min', 'stale_min'
        ],
        min_gap_limit: 10,
        zones: [
            {
                zone_id: 'z1',
                title: 'Whole house',
                data: {
                    name: 'Whole house',
                    climate: 'climate.main',
                    temp_sensors: ['sensor.t1'],
                    temp_combine: 'mean',
                    humidity_sensors: [],
                    power_sensor: null,
                    rated_kw: 3.5,
                    dehumidifier: null,
                    dehum_power_sensor: null,
                    dehum_rated_w: null,
                    fan_control: null,
                    window_sensors: [],
                    occupancy_sensors: [],
                    bedroom: false,
                    min_gap: 2,
                    write_min_change: 1,
                    write_min_interval_min: 30,
                    manual_pause_h: 3,
                    unocc_delay_min: 30,
                    recovery_min: 20,
                    stale_min: 60,
                    overrides: { min_temp_awake: 71 }
                },
                effective: { max_temp: 79.5, min_temp_awake: 71, min_temp_asleep: 67 },
                device_id: 'd1',
                entities: {}
            }
        ]
    };
}

export function sheetStates(): Record<string, EntityState> {
    return {
        'climate.main': { state: 'heat_cool', attributes: { friendly_name: 'Main thermostat' } },
        'climate.up': { state: 'cool', attributes: { friendly_name: 'Upstairs thermostat' } },
        'sensor.t1': {
            state: '75',
            attributes: { friendly_name: 'Hall temperature', device_class: 'temperature' }
        },
        'sensor.h1': { state: '50', attributes: { friendly_name: 'Hall humidity', device_class: 'humidity' } },
        'sensor.price': { state: '0.12', attributes: { friendly_name: 'Price' } },
        'weather.outside': { state: 'sunny', attributes: { friendly_name: 'Outside' } },
        'person.ann': { state: 'home', attributes: { friendly_name: 'Ann' } },
        'script.notify_people': { state: 'off', attributes: { friendly_name: 'Notify people' } }
    };
}

/** What `frontend/get_translations` answers for each category. */
const TRANSLATIONS: Record<string, Record<string, string>> = {
    options: {
        'component.comfort_optimizer.options.error.price_sensor_required': 'Choose a price sensor.',
        'component.comfort_optimizer.options.error.entity_not_found':
            'This entity was not found. Check that it exists and is loaded.',
        'component.comfort_optimizer.options.error.comfort_invalid':
            'The comfort settings do not fit together.',
        'component.comfort_optimizer.options.error.zone_overrides_invalid':
            'These settings conflict with the comfort overrides of zone {zone}.'
    },
    config_subentries: {
        'component.comfort_optimizer.config_subentries.zone.error.name_taken':
            'Another zone already has this name.',
        'component.comfort_optimizer.config_subentries.zone.error.climate_no_heat_cool':
            'This climate entity can neither heat nor cool.',
        'component.comfort_optimizer.config_subentries.zone.error.min_gap_invalid':
            'Must be 0 or more and less than {min_gap_max}.',
        'component.comfort_optimizer.config_subentries.zone.error.comfort_invalid':
            'With these overrides the zone\'s comfort settings do not fit together.'
    },
    exceptions: {
        'component.comfort_optimizer.exceptions.not_loaded.message':
            'Comfort Optimizer is not running right now.',
        'component.comfort_optimizer.exceptions.invalid_value.message':
            'This value is not allowed here. Check its type and range.'
    }
};

/** A websocket error as the backend sends it (see websocket.py `_send_rejected`). */
export function wsError(key: string, placeholders?: Record<string, string>) {
    return {
        code: 'invalid',
        message: key,
        translation_key: key,
        translation_domain: 'comfort_optimizer',
        translation_placeholders: placeholders
    };
}

/**
 * A stub hass whose `callWS` answers `get` and `frontend/get_translations`;
 * every other command resolves with null unless `answer` says otherwise.
 */
export function sheetHass(options: { admin?: boolean; entry?: HomeInfo } = {}) {
    const entry = options.entry ?? sheetHome();
    const answers: Record<string, () => Promise<unknown>> = {};
    const callWS = vi.fn((msg: Record<string, unknown>) => {
        const type = String(msg.type);
        if (type === 'comfort_optimizer/get') {
            return Promise.resolve({ entries: [entry] });
        }
        if (type === 'frontend/get_translations') {
            return Promise.resolve({ resources: TRANSLATIONS[String(msg.category)] ?? {} });
        }
        return answers[type] ? answers[type]() : Promise.resolve(null);
    });
    const hass = {
        language: 'en',
        user: { is_admin: options.admin ?? true },
        states: sheetStates(),
        services: { notify: { mobile_app_ann: {}, send_message: {} } },
        callWS
    } as unknown as HomeAssistant;
    /** The calls of one command type, as their messages. */
    const calls = (type: string) =>
        callWS.mock.calls.map((c) => c[0]).filter((m) => m.type === type);
    return { hass, callWS, calls, answers, entry };
}

export async function flush(el?: { updateComplete: Promise<boolean> }): Promise<void> {
    for (let i = 0; i < 6; i++) {
        await new Promise((resolve) => setTimeout(resolve, 0));
        if (el) {
            await el.updateComplete;
        }
    }
}

type Rendered = HTMLElement & { updateComplete: Promise<boolean> };

/** The element of a form field (`data-field`) in a sheet. */
export function field(sheet: Element, key: string): HTMLElement {
    const found = sheet.shadowRoot!.querySelector<HTMLElement>(`[data-field="${key}"]`);
    if (!found) {
        throw new Error(`no field ${key}`);
    }
    return found;
}

/** A button of a sheet by its text. */
export function button(sheet: Element, label: string): HTMLButtonElement {
    const found = [...sheet.shadowRoot!.querySelectorAll('button')].find(
        (b) => b.textContent!.trim() === label || b.getAttribute('aria-label') === label
    );
    if (!found) {
        throw new Error(`no button ${label}`);
    }
    return found;
}

export function hasButton(sheet: Element, label: string): boolean {
    return [...sheet.shadowRoot!.querySelectorAll('button')].some(
        (b) => b.textContent!.trim() === label
    );
}

/** Type into the input of a field (plain text or number input). */
export function typeInto(sheet: Element, key: string, value: string): void {
    const input = field(sheet, key).querySelector('input') as HTMLInputElement;
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
}

/** Set an entity field through its plain (fallback) input. */
export async function setEntity(sheet: Element, key: string, value: string): Promise<void> {
    const picker = field(sheet, key).querySelector('comfort-optimizer-entity-input') as Rendered;
    await picker.updateComplete;
    const input = picker.shadowRoot!.querySelector('input') as HTMLInputElement;
    input.value = value;
    input.dispatchEvent(new Event('change', { bubbles: true, composed: true }));
}

export function text(el: Element): string {
    return el.shadowRoot!.textContent!.replace(/\s+/g, ' ');
}

export async function render<T extends Rendered>(
    tag: string,
    props: Record<string, unknown>
): Promise<T> {
    const el = document.createElement(tag) as T;
    Object.assign(el, props);
    document.body.append(el);
    await flush(el);
    return el;
}
