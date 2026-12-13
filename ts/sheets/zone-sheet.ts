import { PropertyValues, html, nothing } from 'lit';

import { addZone, removeZone, updateZone } from '../api';
import { ZoneInfo } from '../types';
import { ComfortField, ZONE_COMFORT_FIELDS, comfortText, inputValue } from './comfort';
import { define } from './define';
import { SheetForm, blank, same } from './form';
import './sheet';

/** Entity selector filters of the zone dialog (config_flow.py). */
const TEMPERATURE = { domains: ['sensor'], deviceClasses: ['temperature'] };
const HUMIDITY = { domains: ['sensor'], deviceClasses: ['humidity'] };
const POWER = { domains: ['sensor'], deviceClasses: ['power', 'energy'] };
const WINDOW = { domains: ['binary_sensor'], deviceClasses: ['door', 'window', 'opening'] };
const OCCUPANCY = { domains: ['binary_sensor'], deviceClasses: ['occupancy', 'presence', 'motion'] };

const LISTS = ['temp_sensors', 'humidity_sensors', 'window_sensors', 'occupancy_sensors'];
/** Every key of a stored zone but its overrides (validation.ZONE_KEYS). */
const ZONE_KEYS = [
    'name', 'climate', 'temp_combine', 'bedroom', 'min_gap', 'power_sensor', 'rated_kw',
    'dehumidifier', 'dehum_power_sensor', 'dehum_rated_w', 'fan_control', ...LISTS,
    'write_min_change', 'write_min_interval_min', 'manual_pause_h', 'unocc_delay_min',
    'recovery_min', 'stale_min'
];

/** The field each zone dialog error key belongs to (validation.validate_zone). */
const ERROR_FIELDS: Record<string, string> = {
    name_required: 'name',
    name_taken: 'name',
    entity_not_found: 'climate',
    entity_unavailable: 'climate',
    climate_no_heat_cool: 'climate',
    rated_kw_required: 'rated_kw',
    dehum_rated_w_required: 'dehum_rated_w',
    min_gap_invalid: 'min_gap'
};

/** A temperature difference given in F, in the home's unit (core.comfort.temp_delta). */
function delta(unit: string, f: number): number {
    return unit === 'C' ? Math.round(((f * 5) / 9) * 10) / 10 : f;
}

/** A new zone's settings (validation.zone_defaults). */
function zoneDefaults(unit: string): Record<string, unknown> {
    return {
        temp_combine: 'mean',
        bedroom: false,
        min_gap: delta(unit, 2),
        write_min_change: delta(unit, 1),
        write_min_interval_min: 30,
        manual_pause_h: 3,
        unocc_delay_min: 30,
        recovery_min: 20,
        stale_min: 60
    };
}

function storedTimes(overrides: Record<string, unknown>): Record<string, unknown> {
    const result: Record<string, unknown> = {};
    for (const field of ZONE_COMFORT_FIELDS) {
        if (!blank(overrides[field.key])) {
            result[field.key] = inputValue(field, overrides[field.key]);
        }
    }
    return result;
}

/**
 * Edit a zone (`zoneId`), or add one (`zoneId` null) in two steps: devices,
 * then comfort. Comfort values come from the home unless overridden.
 */
export class ZoneSheet extends SheetForm {
    static properties = {
        ...SheetForm.properties,
        zoneId: { attribute: false },
        _overrides: { state: true },
        _step: { state: true },
        _confirm: { state: true }
    };

    zoneId: string | null = null;
    private _overrides: Record<string, unknown> = {};
    private _step: 1 | 2 = 1;
    private _confirm = false;
    private _ready = false;

    private get _zone(): ZoneInfo | undefined {
        return this.entry?.zones.find((z) => z.zone_id === this.zoneId);
    }

    private get _adding(): boolean {
        return this.zoneId === null;
    }

    private _stored(): Record<string, unknown> {
        return this._zone?.data ?? {};
    }

    protected willUpdate(changed: PropertyValues): void {
        super.willUpdate(changed);
        if (!this._ready && this.entry) {
            this._ready = true;
            const stored = this._stored();
            const values: Record<string, unknown> = { ...zoneDefaults(this.unitLabel) };
            for (const key of ZONE_KEYS) {
                if (stored[key] !== undefined) {
                    values[key] = stored[key];
                }
            }
            for (const key of LISTS) {
                values[key] = Array.isArray(values[key]) ? [...(values[key] as string[])] : [];
            }
            this._values = values;
            this._overrides = storedTimes((stored.overrides as Record<string, unknown>) ?? {});
        }
    }

    private _fieldFor = (key: string): string | undefined => ERROR_FIELDS[key];

    private _placeholders(): Record<string, string> {
        return { min_gap_max: `${delta(this.unitLabel, 10)} ${this.unitLabel}` };
    }

    /** The changed overrides: a value sets one, null clears a stored one. */
    private _comfortChanges(): Record<string, unknown> {
        const stored = storedTimes((this._stored().overrides as Record<string, unknown>) ?? {});
        const changes: Record<string, unknown> = {};
        for (const { key } of ZONE_COMFORT_FIELDS) {
            const local = this._overrides[key];
            if (!same(local, stored[key])) {
                changes[key] = blank(local) ? null : local;
            }
        }
        return changes;
    }

    private async _save(): Promise<void> {
        const hass = this.hass!;
        const entryId = this.entry!.entry_id;
        if (this._adding) {
            // Only what is set: the backend fills in the rest from zone_defaults.
            const data: Record<string, unknown> = {};
            for (const key of ZONE_KEYS) {
                const value = this._values[key];
                if (LISTS.includes(key) || key === 'name' || !blank(value)) {
                    data[key] = typeof value === 'string' ? value.trim() : value ?? [];
                }
            }
            for (const [key, value] of Object.entries(this._overrides)) {
                if (!blank(value)) {
                    data[key] = value;
                }
            }
            const ok = await this.submit('zone', () => addZone(hass, entryId, data), this._fieldFor, this._placeholders());
            if (!ok && Object.keys(this._errors).length > 0) {
                // Every field error of a new zone is a device field.
                this._step = 1;
            }
            return;
        }
        const stored = this._stored();
        const data: Record<string, unknown> = {};
        for (const key of ZONE_KEYS) {
            if (!same(this._values[key], stored[key])) {
                const value = this._values[key];
                data[key] = typeof value === 'string' ? value.trim() : value ?? null;
            }
        }
        Object.assign(data, this._comfortChanges());
        if (Object.keys(data).length === 0) {
            this.close();
            return;
        }
        await this.submit('zone', () => updateZone(hass, entryId, this.zoneId!, data), this._fieldFor, this._placeholders());
    }

    private async _remove(): Promise<void> {
        const hass = this.hass!;
        await this.submit('zone', () => removeZone(hass, this.entry!.entry_id, this.zoneId!), () => undefined);
    }

    private _homeValue(field: ComfortField): unknown {
        const home = this.entry?.home[field.key];
        return blank(home) ? this._zone?.effective[field.key] : home;
    }

    private _setOverride(key: string, value: unknown): void {
        const next = { ...this._overrides };
        if (value === undefined) {
            delete next[key];
        } else {
            next[key] = value;
        }
        this._overrides = next;
    }

    private _comfortRow(field: ComfortField) {
        const overridden = field.key in this._overrides;
        const home = this._homeValue(field);
        const unit = this.comfortUnit(field);
        return html`<div class="ovr" data-comfort=${field.key}>
            <span>${field.label}${unit ? html` <span class="inh">(${unit})</span>` : nothing}</span>
            ${overridden
                ? html`<span class="val">
                      ${this.comfortInput(field, this._overrides[field.key], (v) => this._setOverride(field.key, v))}
                      <button type="button" class="link warn" @click=${() => this._setOverride(field.key, undefined)}>reset</button>
                  </span>`
                : html`<span class="val">
                      <span class="inh">${comfortText(field, home)} from home</span>
                      <button type="button" class="link" @click=${() => this._setOverride(field.key, inputValue(field, home))}>override</button>
                  </span>`}
        </div>`;
    }

    private _devices() {
        const unit = this.unitLabel;
        const v = this._values;
        return html`
            <div class="sect">Devices</div>
            ${this.textField('name', 'Name', 'e.g. Upstairs')}
            ${this.entityField('climate', 'Thermostat', { domains: ['climate'], desc: 'A climate entity that can heat, cool, or both.' })}
            ${this.entityField('temp_sensors', 'Temperature sensors', { ...TEMPERATURE, multiple: true, desc: "Optional. Without any, the thermostat's own reading is used." })}
            ${this.selectField('temp_combine', 'Combine temperatures by', [['mean', 'Average'], ['min', 'Lowest'], ['max', 'Highest']])}
            ${this.entityField('humidity_sensors', 'Humidity sensors', { ...HUMIDITY, multiple: true, desc: "Optional. Without any, the thermostat's humidity is used, if it has one." })}
            ${this.entityField('power_sensor', 'HVAC power or energy sensor', { ...POWER, desc: 'Optional. Without one, energy is estimated from run time and the rated power.' })}
            ${blank(v.power_sensor) ? this.numberField('rated_kw', 'HVAC rated power', { unit: 'kW', min: 0.01 }) : nothing}
            ${this.entityField('dehumidifier', 'Dehumidifier', { domains: ['humidifier'], deviceClasses: ['dehumidifier'], desc: 'Optional.' })}
            ${blank(v.dehumidifier) ? nothing : this.entityField('dehum_power_sensor', 'Dehumidifier power or energy sensor', POWER)}
            ${!blank(v.dehumidifier) && blank(v.dehum_power_sensor)
                ? this.numberField('dehum_rated_w', 'Dehumidifier rated power', { unit: 'W', min: 1 })
                : nothing}
            ${this.entityField('fan_control', 'Fan speed control', { domains: ['select', 'fan'], desc: 'Optional. Used only to run the fan low while cooling to dehumidify.' })}
            ${this.entityField('window_sensors', 'Zone window and door sensors', { ...WINDOW, multiple: true })}
            ${this.entityField('occupancy_sensors', 'Occupancy sensors', { ...OCCUPANCY, multiple: true })}
            ${this.toggleField('bedroom', 'Bedroom', 'Occupied through the sleep hours, whatever its sensors say.')}
            ${this.numberField('min_gap', 'Minimum low-high gap', { unit, step: 0.1, desc: `Must be less than ${delta(unit, 10)} ${unit}.` })}
            <details>
                <summary>Advanced</summary>
                ${this.numberField('write_min_change', 'Smallest setpoint change to write', { unit, min: 0, step: 0.1 })}
                ${this.numberField('write_min_interval_min', 'Minutes between writes', { min: 0, step: 1 })}
                ${this.numberField('manual_pause_h', 'Hours to pause after a manual change', { min: 0, step: 0.5 })}
                ${this.numberField('unocc_delay_min', 'Minutes before a zone counts as unoccupied', { min: 0, step: 1 })}
                ${this.numberField('recovery_min', 'Recovery target in minutes', { min: 1, step: 1 })}
                ${this.numberField('stale_min', 'Minutes before a reading is stale', { min: 1, step: 1 })}
            </details>
        `;
    }

    private _comfort() {
        return html`
            <div class="sect" id="comfort">Comfort</div>
            <div class="muted">Values without an override come from the home.</div>
            <div style="margin-top:6px;">${ZONE_COMFORT_FIELDS.map((f) => this._comfortRow(f))}</div>
        `;
    }

    private _footer() {
        if (this._adding) {
            return this._step === 1
                ? html`<div class="btns" slot="footer">
                      ${this.button('Cancel', 'ghost', () => this.close())}
                      <span class="end">${this.button('Next', 'primary', () => (this._step = 2))}</span>
                  </div>`
                : html`<div class="btns" slot="footer">
                      ${this.button('Back', 'ghost', () => (this._step = 1))}
                      <span class="end">${this.button('Add zone', 'primary', () => void this._save(), 'Adding')}</span>
                  </div>`;
        }
        if (this._confirm) {
            return html`<div slot="footer">
                <div class="confirm" role="alert">Remove ${this._zone?.title}? Its entities are removed from Home Assistant.</div>
                <div class="btns">
                    <span class="end">
                        ${this.button('Keep', 'ghost', () => (this._confirm = false))}
                        ${this.button('Remove', 'danger solid', () => void this._remove(), 'Removing')}
                    </span>
                </div>
            </div>`;
        }
        return html`<div class="btns" slot="footer">
            ${this.button('Remove zone', 'danger', () => (this._confirm = true))}
            <span class="end">${this.button('Save', 'primary', () => void this._save(), 'Saving')}</span>
        </div>`;
    }

    protected render() {
        if (!this.entry) {
            return nothing;
        }
        const heading = this._adding
            ? `New zone: ${this._step === 1 ? 'devices' : 'comfort'}`
            : `Edit ${this._zone?.title ?? ''}`;
        return html`<comfort-optimizer-sheet .heading=${heading}>
            <span slot="heading">${heading}</span>
            ${this._adding
                ? html`<div class="steps"><i class="on"></i><i class=${this._step === 2 ? 'on' : ''}></i></div>`
                : nothing}
            ${this.banners()}
            ${this._adding && this._step === 2 ? nothing : this._devices()}
            ${this._adding && this._step === 1
                ? html`<div class="muted" style="margin-top:10px;">Step 2: comfort values, starting from the home's.</div>`
                : this._comfort()}
            ${this._footer()}
        </comfort-optimizer-sheet>`;
    }
}

define('comfort-optimizer-zone-sheet', ZoneSheet);
