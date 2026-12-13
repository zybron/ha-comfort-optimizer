import { DEG, trimNumber } from '../cards/format';

export type ComfortKind = 'temp' | 'delta' | 'humidity' | 'time';

export interface ComfortField {
    key: string;
    label: string;
    kind: ComfortKind;
    /** Quiet hours govern the home-wide window notices only: no zone override. */
    homeOnly?: boolean;
}

/** Every comfort setting (const.COMFORT_FIELDS), in the dialog's order. */
export const COMFORT_FIELDS: ComfortField[] = [
    { key: 'max_temp', label: 'Max', kind: 'temp' },
    { key: 'min_temp_awake', label: 'Awake min', kind: 'temp' },
    { key: 'min_temp_asleep', label: 'Asleep min', kind: 'temp' },
    { key: 'sleep_start', label: 'Sleep start', kind: 'time' },
    { key: 'sleep_end', label: 'Sleep end', kind: 'time' },
    { key: 'humidity_goal', label: 'Humidity goal', kind: 'humidity' },
    { key: 'unocc_max_temp', label: 'Away max', kind: 'temp' },
    { key: 'unocc_min_temp', label: 'Away min', kind: 'temp' },
    { key: 'unocc_humidity_goal', label: 'Away humidity goal', kind: 'humidity' },
    { key: 'precondition_limit', label: 'Pre-conditioning limit', kind: 'temp' },
    { key: 'dehum_cool_floor', label: 'Lowest temperature when cooling to dehumidify', kind: 'temp' },
    { key: 'dehum_max_overcool', label: 'Most overcooling to dehumidify', kind: 'delta' },
    { key: 'quiet_start', label: 'Quiet hours start', kind: 'time', homeOnly: true },
    { key: 'quiet_end', label: 'Quiet hours end', kind: 'time', homeOnly: true }
];

export const ZONE_COMFORT_FIELDS = COMFORT_FIELDS.filter((f) => !f.homeOnly);

/** "23:00:00" as "23:00" (the value of a time input). */
export function hhmm(value: unknown): string {
    return typeof value === 'string' ? value.slice(0, 5) : '';
}

/** A stored comfort value as an input value (a number, or "HH:MM"). */
export function inputValue(field: ComfortField, value: unknown): number | string | null {
    if (value === null || value === undefined || value === '') {
        return null;
    }
    return field.kind === 'time' ? hhmm(value) : Number(value);
}

export function comfortText(field: ComfortField, value: unknown): string {
    const v = inputValue(field, value);
    if (v === null || (typeof v === 'number' && !Number.isFinite(v))) {
        return '--';
    }
    if (field.kind === 'time') {
        return String(v);
    }
    return `${trimNumber(Number(v), 1)}${field.kind === 'humidity' ? '%' : DEG}`;
}
