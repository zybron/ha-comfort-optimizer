import { PropertyValues, html, nothing } from 'lit';

import { DOMAIN, updateHome } from '../api';
import { COMFORT_FIELDS, ComfortField, inputValue } from './comfort';
import { define } from './define';
import { SheetForm, blank, same } from './form';
import './sheet';

/** The home's keys (validation.HOME_KEYS); rate periods stay in the dialog. */
const HOME_KEYS = [
    'weather', 'price_sensor', 'outdoor_temp', 'outdoor_humidity', 'aqi_sensor',
    'notify_script', 'flat_price', 'default_price', 'people', 'notify_services',
    'hands_off', 'home_window_sensors', 'price_mode', 'notify_mode'
];
const LISTS = ['people', 'notify_services', 'hands_off', 'home_window_sensors'];

/** Notify services that need an entity, so the dialog does not offer them. */
const NOTIFY_EXCLUDED = new Set(['send_message']);

/**
 * Edit the home: its entities, price source, notifications and the comfort
 * defaults (quiet hours included: they are home only).
 */
export class HomeSheet extends SheetForm {
    private _ready = false;

    protected willUpdate(changed: PropertyValues): void {
        super.willUpdate(changed);
        if (!this._ready && this.entry) {
            this._ready = true;
            const home = this.entry.home;
            const values: Record<string, unknown> = {};
            for (const key of HOME_KEYS) {
                values[key] = LISTS.includes(key) ? [...((home[key] as string[]) ?? [])] : home[key] ?? null;
            }
            values.price_mode = values.price_mode ?? 'sensor';
            values.notify_mode = values.notify_mode ?? 'script';
            for (const field of COMFORT_FIELDS) {
                values[field.key] = inputValue(field, home[field.key]);
            }
            this._values = values;
        }
    }

    /** The field each home dialog error key belongs to (validation.validate_home). */
    private _fieldFor = (key: string): string | undefined => {
        switch (key) {
            case 'entity_not_found': {
                // The weather is checked first; otherwise it is the price sensor.
                const weather = this._values.weather;
                return typeof weather === 'string' && this.hass?.states?.[weather]
                    ? 'price_sensor'
                    : 'weather';
            }
            case 'entity_unavailable':
            case 'price_sensor_required':
            case 'price_sensor_no_forecast':
                return 'price_sensor';
            case 'default_price_required':
                return 'default_price';
            case 'flat_price_required':
                return 'flat_price';
            case 'notify_script_required':
                return 'notify_script';
            case 'notify_services_required':
                return 'notify_services';
            default:
                return undefined;
        }
    };

    private async _save(): Promise<void> {
        const hass = this.hass!;
        const entry = this.entry!;
        const values: Record<string, unknown> = {};
        for (const key of HOME_KEYS) {
            if (!same(this._values[key], entry.home[key])) {
                const value = this._values[key];
                values[key] = typeof value === 'string' ? value.trim() : value ?? null;
            }
        }
        for (const { key } of COMFORT_FIELDS) {
            // A comfort default cannot be blank; a cleared input changes nothing.
            if (!blank(this._values[key]) && !same(this._values[key], entry.home[key])) {
                values[key] = this._values[key];
            }
        }
        if (Object.keys(values).length === 0) {
            this.close();
            return;
        }
        await this.submit('home', () => updateHome(hass, entry.entry_id, values), this._fieldFor);
    }

    private _configPath(): string {
        return `/config/integrations/integration/${DOMAIN}#config_entry=${this.entry!.entry_id}`;
    }

    /** Navigate inside the HA app (as HA's own `navigate` does), then close. */
    private _openConfig(event: Event): void {
        event.preventDefault();
        history.pushState(null, '', this._configPath());
        window.dispatchEvent(new CustomEvent('location-changed', { detail: { replace: false } }));
        this.close();
    }

    private _price() {
        const mode = this._values.price_mode;
        const periods = this.entry!.home.rate_periods;
        const count = Array.isArray(periods) ? periods.length : 0;
        return html`
            <div class="sect">Price source</div>
            ${this.selectField('price_mode', 'Price source', [
                ['sensor', 'Price sensor with a forecast'],
                ['schedule', 'Rate schedule'],
                ['flat', 'Flat price']
            ])}
            ${mode === 'sensor'
                ? this.entityField('price_sensor', 'Price sensor', {
                      domains: ['sensor'],
                      desc: 'A sensor whose state is the price now and whose attributes hold a price forecast.'
                  })
                : nothing}
            ${mode === 'schedule'
                ? html`${this.numberField('default_price', 'Default price', { min: 0, desc: 'The price per kWh outside every rate period.' })}
                      <div class="muted rates">
                          Rate periods (${count} set): edit in the integration's Configure dialog.
                          <a href=${this._configPath()} @click=${(e: Event) => this._openConfig(e)}>Open the integration</a>
                      </div>`
                : nothing}
            ${mode === 'flat' ? this.numberField('flat_price', 'Flat price', { min: 0, desc: 'The price per kWh at all times.' }) : nothing}
        `;
    }

    private _services() {
        const chosen = (this._values.notify_services as string[]) ?? [];
        const known = Object.keys(this.hass?.services?.notify ?? {})
            .filter((name) => !NOTIFY_EXCLUDED.has(name))
            .map((name) => `notify.${name}`);
        const options = [...new Set([...known, ...chosen])].sort();
        const toggle = (service: string, on: boolean) =>
            this.set('notify_services', on ? [...chosen, service] : chosen.filter((s) => s !== service));
        return this.wrap(
            'notify_services',
            'Notify services',
            html`<div class="checks">${options.length === 0
                ? html`<div class="muted">No notify services found.</div>`
                : options.map((service) => html`<label><input type="checkbox" value=${service}
                      .checked=${chosen.includes(service)}
                      @change=${(e: Event) => toggle(service, (e.target as HTMLInputElement).checked)} />${service}</label>`)}</div>`
        );
    }

    private _comfortField(field: ComfortField) {
        if (field.kind === 'time') {
            return this.timeField(field.key, field.label);
        }
        return this.numberField(field.key, field.label, {
            unit: this.comfortUnit(field),
            step: field.kind === 'humidity' ? 1 : 0.1,
            min: field.kind === 'delta' ? 0 : undefined
        });
    }

    protected render() {
        if (!this.entry) {
            return nothing;
        }
        const heading = `Edit ${this.entry.title}`;
        const mode = this._values.notify_mode;
        return html`<comfort-optimizer-sheet .heading=${heading}>
            <span slot="heading">${heading}</span>
            ${this.banners()}
            <div class="sect">Entities</div>
            ${this.entityField('weather', 'Weather', { domains: ['weather'], desc: 'A weather entity with an hourly forecast.' })}
            ${this.entityField('outdoor_temp', 'Outdoor temperature sensor', { domains: ['sensor'], deviceClasses: ['temperature'], desc: 'Optional.' })}
            ${this.entityField('outdoor_humidity', 'Outdoor humidity sensor', { domains: ['sensor'], deviceClasses: ['humidity'], desc: 'Optional.' })}
            ${this.entityField('aqi_sensor', 'Air quality sensor', { domains: ['sensor'], desc: 'Optional. Windows are only suggested while the air is good.' })}
            ${this.entityField('hands_off', 'Hands-off switches', { domains: ['input_boolean', 'switch', 'binary_sensor'], multiple: true, desc: 'Optional. While any is on, nothing is written to any thermostat.' })}
            ${this.entityField('home_window_sensors', 'Home window and door sensors', { domains: ['binary_sensor'], deviceClasses: ['door', 'window', 'opening'], multiple: true, desc: 'Optional. If any is open, the whole home counts as open.' })}
            ${this._price()}
            <div class="sect">Notifications</div>
            ${this.entityField('people', 'People to notify', { domains: ['person'], multiple: true, desc: 'Optional. Window notices go to the people who are home.' })}
            ${this.selectField('notify_mode', 'Notify method', [['script', 'Script'], ['services', 'Notify services']], 'Needed only if people are set.')}
            ${mode === 'services'
                ? this._services()
                : this.entityField('notify_script', 'Notify script', { domains: ['script'], desc: 'A script that takes the fields people, presence_filter, title, message and actions.' })}
            <div class="sect" id="comfort">Comfort defaults</div>
            <div class="muted">Zones use these unless they override them.</div>
            ${COMFORT_FIELDS.map((field) => this._comfortField(field))}
            <div class="btns" slot="footer">
                ${this.button('Cancel', 'ghost', () => this.close())}
                <span class="end">${this.button('Save', 'primary', () => void this._save(), 'Saving')}</span>
            </div>
        </comfort-optimizer-sheet>`;
    }
}

define('comfort-optimizer-home-sheet', HomeSheet);
