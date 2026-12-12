import { LitElement, PropertyValues, TemplateResult, html, nothing } from 'lit';

import { getHomes } from '../api';
import { HomeAssistant, HomeInfo, isHome } from '../types';
import { Cell, nextValue } from './parts/value-grid';
import {
    DEG, MISSING, entityState, errorText, isNotLoaded, stateNumber, temperatureText, timeText,
    toNumber, trimNumber
} from './format';
import { cardStyles } from './styles';

export interface CardConfig {
    entry_id: string;
    zone_id?: string;
}

const RETRY_MS = 5000;

/**
 * What every card needs: the entry's `get` answer, admin gating, service calls
 * with a pending state and an inline error, and a quiet message when the home
 * is not usable. Subclasses render the loaded home in `renderCard`.
 */
export abstract class ComfortCard extends LitElement {
    static styles = cardStyles;

    static properties = {
        hass: { attribute: false },
        _config: { state: true },
        _entry: { state: true },
        _status: { state: true },
        _pending: { state: true },
        _error: { state: true },
        _menu: { state: true }
    };

    hass?: HomeAssistant;
    protected _config?: CardConfig;
    protected _entry?: HomeInfo;
    protected _status: 'loading' | 'ready' | 'failed' | 'invalid' = 'loading';
    protected _pending: ReadonlySet<string> = new Set();
    protected _error = '';
    protected _menu = false;
    private _loading = false;
    private _retry?: ReturnType<typeof setTimeout>;

    setConfig(config: CardConfig): void {
        if (!config || typeof config.entry_id !== 'string' || config.entry_id === '') {
            throw new Error('entry_id is required');
        }
        this._config = { ...config };
        this._entry = undefined;
        this._status = 'loading';
    }

    getCardSize(): number {
        return 4;
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        clearTimeout(this._retry);
        this._retry = undefined;
    }

    protected get admin(): boolean {
        return this.hass?.user?.is_admin === true;
    }

    protected willUpdate(changed: PropertyValues): void {
        if (this.hass && this._config && this._status === 'loading' && !this._loading) {
            void this._load();
        } else if (changed.has('hass') && this._status === 'failed' && !this._retry) {
            this._retry = setTimeout(() => {
                this._retry = undefined;
                this._status = 'loading';
            }, RETRY_MS);
        }
    }

    private async _load(): Promise<void> {
        const hass = this.hass;
        const config = this._config;
        if (!hass || !config) {
            return;
        }
        this._loading = true;
        try {
            const { entries } = await getHomes(hass, config.entry_id);
            if (config !== this._config) {
                return;
            }
            const entry = entries.find((e) => e.entry_id === config.entry_id);
            if (entry !== undefined && isHome(entry)) {
                this._entry = entry;
                this._status = 'ready';
            } else {
                this._status = 'invalid';
            }
        } catch {
            this._status = 'failed';
        } finally {
            this._loading = false;
        }
    }

    /** Call a service; show it pending and report a failure inline. */
    protected async call(
        key: string,
        domain: string,
        service: string,
        data: Record<string, unknown>
    ): Promise<void> {
        const hass = this.hass;
        if (!this.admin || !hass?.callService || this._pending.has(key)) {
            return;
        }
        this._pending = new Set(this._pending).add(key);
        this._error = '';
        try {
            await hass.callService(domain, service, data);
        } catch (err) {
            this._error = isNotLoaded(err)
                ? 'The home is reloading, try again in a moment'
                : errorText(err);
        } finally {
            const rest = new Set(this._pending);
            rest.delete(key);
            this._pending = rest;
        }
    }

    protected toggle(key: string, entityId: string | undefined, on: boolean): void {
        if (entityId) {
            void this.call(key, 'switch', on ? 'turn_off' : 'turn_on', { entity_id: entityId });
        }
    }

    protected press(entityId: string): void {
        this._menu = false;
        void this.call(entityId, 'button', 'press', { entity_id: entityId });
    }

    /** A cell for a number entity, with steppers for administrators. */
    protected numberCell(label: string, entityId: string | undefined, format: (n: number) => string, extra: Partial<Cell> = {}): Cell {
        const hass = this.hass as HomeAssistant;
        const state = entityState(hass, entityId);
        const current = stateNumber(hass, entityId);
        const cell: Cell = {
            label,
            value: current === undefined ? MISSING : format(current),
            overridden: state?.attributes.overridden === true,
            ...extra
        };
        if (this.admin && entityId && state !== undefined && current !== undefined) {
            cell.stepper = {
                pending: this._pending.has(entityId),
                onStep: (direction) => {
                    const step = toNumber(state.attributes.step) ?? 1;
                    const min = toNumber(state.attributes.min) ?? -Infinity;
                    const max = toNumber(state.attributes.max) ?? Infinity;
                    const value = nextValue(current, step, min, max, direction);
                    if (value !== null) {
                        void this.call(entityId, 'number', 'set_value', {
                            entity_id: entityId,
                            value
                        });
                    }
                }
            };
        }
        return cell;
    }

    /** Max, Awake min, Asleep min, Humidity (steppers) and the Sleep and Away cells. */
    protected comfortCells(entities: Record<string, string>, onOpen: () => void): Cell[] {
        const hass = this.hass as HomeAssistant;
        const e = entities;
        const temp = (n: number) => temperatureText(n);
        const range = (a: number | undefined, b: number | undefined) =>
            `${a === undefined ? MISSING : trimNumber(a, 0)}-${b === undefined ? MISSING : trimNumber(b, 0)}${DEG}`;
        return [
            this.numberCell('Max', e.max_temp, temp),
            this.numberCell('Awake min', e.min_temp_awake, temp),
            this.numberCell('Asleep min', e.min_temp_asleep, temp),
            this.numberCell('Humidity', e.humidity_goal, (n) => `${trimNumber(n, 0)}%`),
            {
                label: 'Sleep',
                value: `${timeText(hass, e.sleep_start)}-${timeText(hass, e.sleep_end)}`,
                onOpen: this.admin ? onOpen : undefined
            },
            {
                label: 'Away',
                value: range(stateNumber(hass, e.unocc_min_temp), stateNumber(hass, e.unocc_max_temp)),
                onOpen: this.admin ? onOpen : undefined
            }
        ];
    }

    protected emit<T>(name: string, detail: T): void {
        this.dispatchEvent(new CustomEvent<T>(name, { detail, bubbles: true, composed: true }));
    }

    protected abstract renderCard(entry: HomeInfo): TemplateResult | typeof nothing;

    protected message(text: string): TemplateResult {
        return html`<div class="card"><div class="message">${text}</div></div>`;
    }

    protected render() {
        if (!this.hass || this._status === 'loading') {
            return html`<div class="card"><div class="message">Loading</div></div>`;
        }
        if (this._status === 'failed') {
            return this.message('Comfort Optimizer is not reachable right now');
        }
        if (this._status === 'invalid' || !this._entry) {
            return this.message('This home could not be loaded; check its settings');
        }
        return this.renderCard(this._entry);
    }
}
