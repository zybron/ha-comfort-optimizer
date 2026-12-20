import { EntityState, HomeAssistant } from '../types';

/** The degree sign, escaped so that the source stays ASCII. */
export const DEG = '\u00b0';
export const MISSING = '--';

const UNUSABLE = new Set(['unavailable', 'unknown', '']);

/** The state of an entity, or undefined when it is missing or unusable. */
export function entityState(hass: HomeAssistant, entityId?: string): EntityState | undefined {
    if (!entityId) {
        return undefined;
    }
    const state = hass.states?.[entityId];
    return state === undefined || UNUSABLE.has(state.state) ? undefined : state;
}

export function stateText(hass: HomeAssistant, entityId?: string): string | undefined {
    return entityState(hass, entityId)?.state;
}

/** A finite number from a state or attribute value; undefined otherwise. */
export function toNumber(value: unknown): number | undefined {
    if (value === null || value === undefined || value === '' || typeof value === 'boolean') {
        return undefined;
    }
    const n = Number(value);
    return Number.isFinite(n) ? n : undefined;
}

export function stateNumber(hass: HomeAssistant, entityId?: string): number | undefined {
    return toNumber(entityState(hass, entityId)?.state);
}

export function isOn(hass: HomeAssistant, entityId?: string): boolean {
    return entityState(hass, entityId)?.state === 'on';
}

/** 1 decimal at most, no trailing zero ("71.5", "68"). */
export function trimNumber(value: number, decimals = 1): string {
    const factor = 10 ** decimals;
    return String(Math.round(value * factor) / factor);
}

export function temperatureText(value: number | undefined, decimals = 1): string {
    return value === undefined ? MISSING : `${trimNumber(value, decimals)}${DEG}`;
}

/** A temperature in `from` degrees ("C" or "F" or the HA unit text) as `to`. */
export function convertTemperature(value: number, from: unknown, to: string): number {
    const letter = (unit: unknown) => String(unit).replace(DEG, '').trim().toUpperCase();
    const f = letter(from ?? to);
    const t = letter(to);
    if (f === t || (f !== 'C' && f !== 'F')) {
        return value;
    }
    return f === 'C' ? (value * 9) / 5 + 32 : ((value - 32) * 5) / 9;
}

/** The mean of the numeric states, in the home unit; undefined with none. */
export function meanTemperature(
    hass: HomeAssistant,
    entityIds: unknown,
    unit: string
): number | undefined {
    const values: number[] = [];
    for (const id of Array.isArray(entityIds) ? entityIds : []) {
        const state = entityState(hass, String(id));
        const n = toNumber(state?.state);
        if (state !== undefined && n !== undefined) {
            values.push(convertTemperature(n, state.attributes.unit_of_measurement, unit));
        }
    }
    return values.length === 0 ? undefined : values.reduce((a, b) => a + b, 0) / values.length;
}

export function meanNumber(hass: HomeAssistant, entityIds: unknown): number | undefined {
    const values: number[] = [];
    for (const id of Array.isArray(entityIds) ? entityIds : []) {
        const n = stateNumber(hass, String(id));
        if (n !== undefined) {
            values.push(n);
        }
    }
    return values.length === 0 ? undefined : values.reduce((a, b) => a + b, 0) / values.length;
}

/** The outside temperature of a weather entity, in the home unit. */
export function outsideTemperature(
    hass: HomeAssistant,
    weatherId: unknown,
    unit: string
): number | undefined {
    if (typeof weatherId !== 'string') {
        return undefined;
    }
    const state = entityState(hass, weatherId);
    const n = toNumber(state?.attributes.temperature);
    return state === undefined || n === undefined
        ? undefined
        : convertTemperature(n, state.attributes.temperature_unit, unit);
}

/** An amount of money with the sensor's own unit ("$0.84", "0.84 EUR"). */
export function moneyText(hass: HomeAssistant, entityId?: string): string {
    const state = entityState(hass, entityId);
    const n = toNumber(state?.state);
    if (state === undefined || n === undefined) {
        return MISSING;
    }
    const unit = String(state.attributes.unit_of_measurement ?? '');
    const amount = n.toFixed(2);
    if (unit === '') {
        return amount;
    }
    return /^[A-Za-z]/.test(unit) ? `${amount} ${unit}` : `${unit}${amount}`;
}

/** "22:00:00" as "22:00". */
export function timeText(hass: HomeAssistant, entityId?: string): string {
    const text = stateText(hass, entityId);
    return text === undefined ? MISSING : text.slice(0, 5);
}

/** A readable message of a failed call. */
export function errorText(err: unknown): string {
    const message =
        typeof err === 'object' && err !== null && 'message' in err
            ? String((err as { message: unknown }).message)
            : typeof err === 'string'
              ? err
              : '';
    return message === '' ? 'The change failed' : message;
}

export function isNotLoaded(err: unknown): boolean {
    return (
        typeof err === 'object' &&
        err !== null &&
        'code' in err &&
        (err as { code: unknown }).code === 'not_loaded'
    );
}
