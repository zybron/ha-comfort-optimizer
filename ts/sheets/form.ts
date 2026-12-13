import { LitElement, TemplateResult, html, nothing } from 'lit';

import { renderSwitch } from '../cards/parts/switch';
import { HomeAssistant, HomeInfo } from '../types';
import { ComfortField } from './comfort';
import './entity-input';
import { errorKey, errorMessage, isNotLoaded } from './errors';
import { EVENT_SHEET_CLOSE } from './sheet';
import { controlStyles, formStyles, switchStyles } from './styles';

export const EVENT_SHEET_SAVED = 'sheet-saved';
export const RELOADING = 'The home is reloading, try again in a moment.';

export interface EntityOptions {
    domains: string[];
    deviceClasses?: string[];
    multiple?: boolean;
    desc?: string;
}

/** A blank value (as the backend's `is_set`): null, undefined, "" or []. */
export function blank(value: unknown): boolean {
    return value === null || value === undefined || value === '' || (Array.isArray(value) && value.length === 0);
}

function normal(value: unknown): unknown {
    if (value === null || value === undefined || value === '') {
        return null;
    }
    // Stored times have seconds; time inputs do not.
    return typeof value === 'string' && /^\d\d:\d\d:\d\d$/.test(value) ? value.slice(0, 5) : value;
}

/** Whether a form value and a stored value are the same setting. */
export function same(a: unknown, b: unknown): boolean {
    if (Array.isArray(a) || Array.isArray(b)) {
        return JSON.stringify(a ?? []) === JSON.stringify(b ?? []);
    }
    return normal(a) === normal(b);
}

/**
 * What the home and zone sheets share: the form values, the field
 * renderers, and a save that shows a pending state, refuses a second submit,
 * and reports a server error under its field or in a banner.
 */
export abstract class SheetForm extends LitElement {
    static styles = [controlStyles, switchStyles, formStyles];

    static properties = {
        hass: { attribute: false },
        entry: { attribute: false },
        picker: { type: Boolean },
        section: {},
        _values: { state: true },
        _errors: { state: true },
        _banner: { state: true },
        _notice: { state: true },
        _pending: { state: true }
    };

    hass?: HomeAssistant;
    entry?: HomeInfo;
    picker = false;
    /** The part to scroll to when the sheet opens. */
    section?: 'comfort';
    protected _values: Record<string, unknown> = {};
    protected _errors: Record<string, string> = {};
    protected _banner = '';
    protected _notice = '';
    protected _pending = false;
    /** Set synchronously, so that a second click before the re-render is refused. */
    private _busy = false;

    /** "F" or "C", as the dialogs show the unit. */
    protected get unitLabel(): string {
        return String(this.entry?.unit ?? '').includes('C') ? 'C' : 'F';
    }

    protected firstUpdated(): void {
        if (this.section === 'comfort') {
            this.renderRoot.querySelector('#comfort')?.scrollIntoView?.({ block: 'start' });
        }
    }

    protected set(key: string, value: unknown): void {
        this._values = { ...this._values, [key]: value };
    }

    protected close(): void {
        this.dispatchEvent(new CustomEvent(EVENT_SHEET_CLOSE, { bubbles: true, composed: true }));
    }

    /**
     * Run a command. On success fire `sheet-saved`; on failure show the error
     * under the field `fieldFor` names, or in the banner, and keep the input.
     */
    protected async submit(
        scope: 'home' | 'zone',
        command: () => Promise<unknown>,
        fieldFor: (key: string) => string | undefined,
        placeholders: Record<string, string> = {}
    ): Promise<boolean> {
        const hass = this.hass;
        if (this._busy || !hass || !this.entry) {
            return false;
        }
        this._busy = true;
        this._pending = true;
        this._errors = {};
        this._banner = '';
        this._notice = '';
        try {
            await command();
        } catch (err) {
            if (isNotLoaded(err)) {
                this._notice = RELOADING;
            } else {
                const message = await errorMessage(hass, err, scope, placeholders);
                const field = fieldFor(errorKey(err));
                if (field) {
                    this._errors = { [field]: message };
                } else {
                    this._banner = message;
                }
            }
            return false;
        } finally {
            this._busy = false;
            this._pending = false;
        }
        this.dispatchEvent(
            new CustomEvent(EVENT_SHEET_SAVED, {
                detail: { entry_id: this.entry.entry_id },
                bubbles: true,
                composed: true
            })
        );
        return true;
    }

    protected banners() {
        return html`
            ${this._notice ? html`<div class="banner info" role="status">${this._notice}</div>` : nothing}
            ${this._banner ? html`<div class="banner" role="alert">${this._banner}</div>` : nothing}
        `;
    }

    protected wrap(
        key: string,
        label: string,
        control: TemplateResult,
        options: { desc?: string; inline?: boolean } = {}
    ) {
        const error = this._errors[key];
        return html`<div class="field ${options.inline ? 'inline' : ''} ${error ? 'invalid' : ''}" data-field=${key}>
            <label for="f-${key}">${label}</label>
            ${control}
            ${options.desc ? html`<div class="desc">${options.desc}</div>` : nothing}
            ${error ? html`<div class="ferr" role="alert">${error}</div>` : nothing}
        </div>`;
    }

    protected textField(key: string, label: string, placeholder = '') {
        return this.wrap(key, label, html`<input id="f-${key}" type="text" placeholder=${placeholder}
            .value=${String(this._values[key] ?? '')}
            @input=${(e: Event) => this.set(key, (e.target as HTMLInputElement).value)} />`);
    }

    protected numberField(
        key: string,
        label: string,
        options: { unit?: string; min?: number; step?: number; desc?: string } = {}
    ) {
        const value = this._values[key];
        return this.wrap(
            key,
            options.unit ? `${label} (${options.unit})` : label,
            html`<input id="f-${key}" type="number" inputmode="decimal"
                step=${options.step ?? 'any'} min=${options.min ?? nothing}
                .value=${value === null || value === undefined ? '' : String(value)}
                @input=${(e: Event) => {
                    const raw = (e.target as HTMLInputElement).value;
                    this.set(key, raw === '' || !Number.isFinite(Number(raw)) ? null : Number(raw));
                }} />`,
            { desc: options.desc }
        );
    }

    protected timeField(key: string, label: string) {
        return this.wrap(key, label, html`<input id="f-${key}" type="time"
            .value=${String(this._values[key] ?? '')}
            @input=${(e: Event) => this.set(key, (e.target as HTMLInputElement).value || null)} />`);
    }

    protected selectField(key: string, label: string, options: Array<[string, string]>, desc?: string) {
        const current = String(this._values[key] ?? '');
        return this.wrap(
            key,
            label,
            html`<select id="f-${key}" @change=${(e: Event) => this.set(key, (e.target as HTMLSelectElement).value)}>
                ${options.map(([value, text]) => html`<option value=${value} ?selected=${value === current}>${text}</option>`)}
            </select>`,
            { desc }
        );
    }

    protected toggleField(key: string, label: string, desc?: string) {
        const on = this._values[key] === true;
        return this.wrap(
            key,
            label,
            renderSwitch({ label, on, disabled: false, onToggle: () => this.set(key, !on) }),
            { desc, inline: true }
        );
    }

    protected entityField(key: string, label: string, options: EntityOptions) {
        return this.wrap(
            key,
            label,
            html`<comfort-optimizer-entity-input
                id="f-${key}"
                .hass=${this.hass}
                .value=${this._values[key] ?? (options.multiple ? [] : '')}
                ?multiple=${options.multiple === true}
                .domains=${options.domains}
                .deviceClasses=${options.deviceClasses}
                ?picker=${this.picker}
                .label=${label}
                @entity-change=${(e: CustomEvent<{ value: unknown }>) => this.set(key, e.detail.value)}
            ></comfort-optimizer-entity-input>`,
            { desc: options.desc }
        );
    }

    /** A comfort value input, for a comfort field. */
    protected comfortInput(field: ComfortField, value: unknown, onValue: (value: unknown) => void) {
        if (field.kind === 'time') {
            return html`<input type="time" aria-label=${field.label} .value=${String(value ?? '')}
                @input=${(e: Event) => onValue((e.target as HTMLInputElement).value || null)} />`;
        }
        return html`<input type="number" inputmode="decimal" aria-label=${field.label}
            step=${field.kind === 'humidity' ? 1 : 0.1}
            .value=${value === null || value === undefined ? '' : String(value)}
            @input=${(e: Event) => {
                const raw = (e.target as HTMLInputElement).value;
                onValue(raw === '' || !Number.isFinite(Number(raw)) ? null : Number(raw));
            }} />`;
    }

    protected comfortUnit(field: ComfortField): string | undefined {
        if (field.kind === 'humidity') {
            return '%';
        }
        return field.kind === 'time' ? undefined : this.unitLabel;
    }

    protected button(label: string, className: string, onClick: () => void, pendingLabel?: string) {
        return html`<button type="button" class="btn ${className}" ?disabled=${this._pending}
            aria-busy=${this._pending && pendingLabel ? 'true' : 'false'}
            @click=${onClick}>${this._pending && pendingLabel ? pendingLabel : label}</button>`;
    }
}
