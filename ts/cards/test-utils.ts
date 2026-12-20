import { vi } from 'vitest';

import { EntityState, EntryInfo, HomeAssistant, HomeInfo } from '../types';

export const HOME_ENTITIES: Record<string, string> = {
    enabled: 'switch.home_enabled',
    window_suggestions: 'switch.home_window_suggestions',
    windows_open: 'switch.home_windows_open',
    cost_today: 'sensor.home_cost_today',
    saved_today: 'sensor.home_saved_today',
    max_temp: 'number.home_max_temp',
    min_temp_awake: 'number.home_min_temp_awake',
    min_temp_asleep: 'number.home_min_temp_asleep',
    humidity_goal: 'number.home_humidity_goal',
    unocc_max_temp: 'number.home_unocc_max',
    unocc_min_temp: 'number.home_unocc_min',
    sleep_start: 'time.home_sleep_start',
    sleep_end: 'time.home_sleep_end',
    quiet_start: 'time.home_quiet_start',
    quiet_end: 'time.home_quiet_end'
};

export const ZONE_ENTITIES: Record<string, string> = {
    status: 'sensor.main_status',
    reason: 'sensor.main_reason',
    target_low: 'sensor.main_target_low',
    target_high: 'sensor.main_target_high',
    cost_today: 'sensor.main_cost_today',
    saved_today: 'sensor.main_saved_today',
    minutes_outside_today: 'sensor.main_minutes_outside',
    shadow_mode: 'switch.main_shadow',
    comfort_alerts: 'switch.main_comfort_alerts',
    reset_overrides: 'button.main_reset_overrides',
    relearn_baseline: 'button.main_relearn',
    max_temp: 'number.main_max_temp',
    min_temp_awake: 'number.main_min_temp_awake',
    min_temp_asleep: 'number.main_min_temp_asleep',
    humidity_goal: 'number.main_humidity_goal',
    unocc_max_temp: 'number.main_unocc_max',
    unocc_min_temp: 'number.main_unocc_min',
    sleep_start: 'time.main_sleep_start',
    sleep_end: 'time.main_sleep_end'
};

export function home(overrides: Partial<HomeInfo> = {}): HomeInfo {
    return {
        entry_id: 'e1',
        title: 'Home',
        unit: '\u00b0F',
        home: { weather: 'weather.outside', price_mode: 'sensor', notify_script: 'script.notify_people' },
        home_device_id: 'd0',
        home_entities: { ...HOME_ENTITIES },
        zone_defaults: {},
        zone_keys: [],
        min_gap_limit: 10,
        zones: [
            {
                zone_id: 'z1',
                title: 'Whole house',
                data: { temp_sensors: ['sensor.t1', 'sensor.t2'], humidity_sensors: ['sensor.h1'] },
                effective: {},
                device_id: null,
                entities: { ...ZONE_ENTITIES }
            }
        ],
        ...overrides
    };
}

export function num(state: string, attributes: Record<string, unknown> = {}): EntityState {
    return { state, attributes: { step: 0.5, min: 40, max: 95, ...attributes } };
}

export function baseStates(): Record<string, EntityState> {
    return {
        'switch.home_enabled': { state: 'on', attributes: {} },
        'switch.home_window_suggestions': { state: 'off', attributes: {} },
        'switch.home_windows_open': { state: 'off', attributes: {} },
        'sensor.home_cost_today': { state: '0.84', attributes: { unit_of_measurement: '$' } },
        'sensor.home_saved_today': { state: '0.12', attributes: { unit_of_measurement: '$' } },
        'number.home_max_temp': num('79.5'),
        'number.home_min_temp_awake': num('70'),
        'number.home_min_temp_asleep': num('67'),
        'number.home_humidity_goal': num('55', { step: 1, min: 20, max: 80 }),
        'time.home_quiet_start': { state: '22:00:00', attributes: {} },
        'time.home_quiet_end': { state: '07:00:00', attributes: {} },
        'time.home_sleep_start': { state: '23:00:00', attributes: {} },
        'time.home_sleep_end': { state: '06:00:00', attributes: {} },
        'number.home_unocc_min': num('64'),
        'number.home_unocc_max': num('82'),
        'sensor.main_status': { state: 'active', attributes: { plan: [] } },
        'sensor.main_reason': { state: 'Coasting through high price until 10:00', attributes: {} },
        'sensor.main_target_low': { state: '71.5', attributes: {} },
        'sensor.main_target_high': { state: '78', attributes: {} },
        'sensor.main_cost_today': { state: '0.5', attributes: { unit_of_measurement: '$' } },
        'sensor.main_saved_today': { state: '0.07', attributes: { unit_of_measurement: '$' } },
        'sensor.main_minutes_outside': { state: '42', attributes: {} },
        'switch.main_shadow': { state: 'on', attributes: {} },
        'switch.main_comfort_alerts': { state: 'off', attributes: {} },
        'number.main_max_temp': num('78', { overridden: true }),
        'number.main_min_temp_awake': num('70', { overridden: false }),
        'number.main_min_temp_asleep': num('67', { overridden: false }),
        'number.main_humidity_goal': num('55', { step: 1, min: 20, max: 80, overridden: false }),
        'number.main_unocc_min': num('64'),
        'number.main_unocc_max': num('82'),
        'time.main_sleep_start': { state: '23:00:00', attributes: {} },
        'time.main_sleep_end': { state: '06:00:00', attributes: {} },
        'sensor.t1': { state: '75.4', attributes: { unit_of_measurement: '\u00b0F' } },
        'sensor.t2': { state: '76.0', attributes: { unit_of_measurement: '\u00b0F' } },
        'sensor.h1': { state: '54', attributes: {} },
        'weather.outside': { state: 'sunny', attributes: { temperature: 55, temperature_unit: '\u00b0F' } }
    };
}

export function stubHass(
    entries: EntryInfo[],
    states: Record<string, EntityState | undefined> = baseStates(),
    isAdmin = true
) {
    const callService = vi.fn().mockResolvedValue(undefined);
    const callWS = vi.fn().mockResolvedValue({ entries });
    const hass = { user: { is_admin: isAdmin }, states, callWS, callService } as unknown as HomeAssistant;
    return { hass, callService, callWS };
}

/** Let a card load its data and render. */
export async function settle(el: HTMLElement & { updateComplete: Promise<boolean> }): Promise<void> {
    for (let i = 0; i < 4; i++) {
        await new Promise((resolve) => setTimeout(resolve, 0));
        await el.updateComplete;
    }
}

export async function mount<T extends HTMLElement & { updateComplete: Promise<boolean> }>(
    ctor: CustomElementConstructor,
    tag: string,
    config: Record<string, unknown>,
    hass: HomeAssistant
): Promise<T> {
    if (!customElements.get(tag)) {
        customElements.define(tag, ctor);
    }
    const el = document.createElement(tag) as unknown as T & {
        setConfig(config: unknown): void;
        hass: HomeAssistant;
    };
    el.setConfig(config);
    el.hass = hass;
    document.body.append(el);
    await settle(el);
    return el;
}
