import { LitElement, html, nothing } from 'lit';

import { ENTITY_PICKER } from '../ha-components';
import { EntityState, HomeAssistant } from '../types';
import { define } from './define';
import { controlStyles } from './styles';

export const EVENT_ENTITY_CHANGE = 'entity-change';

let lists = 0;

/**
 * One entity (or a list of them, as chips) for a sheet field. It uses
 * `ha-entity-picker` only while `picker` is set and the tag is registered;
 * otherwise a plain input with the matching entity ids as suggestions and a
 * note. Fires `entity-change` with `{value}` (a string, or a list).
 */
export class EntityInput extends LitElement {
    static styles = controlStyles;

    static properties = {
        hass: { attribute: false },
        value: { attribute: false },
        multiple: { type: Boolean },
        domains: { attribute: false },
        deviceClasses: { attribute: false },
        picker: { type: Boolean },
        label: {}
    };

    hass?: HomeAssistant;
    value: string | string[] = '';
    multiple = false;
    domains: string[] = [];
    deviceClasses?: string[];
    picker = false;
    label = '';
    private readonly _listId = `co-entities-${++lists}`;

    private _matches = (id: string, state: EntityState | undefined): boolean => {
        if (!this.domains.includes(id.split('.')[0])) {
            return false;
        }
        const deviceClass = state?.attributes.device_class;
        return !this.deviceClasses || this.deviceClasses.includes(String(deviceClass));
    };

    private _list(): string[] {
        return Array.isArray(this.value) ? this.value : [];
    }

    private _name(id: string): string {
        const name = this.hass?.states?.[id]?.attributes.friendly_name;
        return typeof name === 'string' && name !== '' ? name : id;
    }

    private _emit(value: string | string[]): void {
        this.dispatchEvent(new CustomEvent(EVENT_ENTITY_CHANGE, { detail: { value } }));
    }

    private _picked(id: string): void {
        const picked = id.trim();
        if (!this.multiple) {
            this._emit(picked);
        } else if (picked !== '' && !this._list().includes(picked)) {
            this._emit([...this._list(), picked]);
        }
    }

    private _renderPicker() {
        // A list adds through an empty picker; the chosen entities are the chips.
        return html`<ha-entity-picker
            .hass=${this.hass}
            .value=${this.multiple ? '' : String(this.value ?? '')}
            .includeDomains=${this.domains}
            .entityFilter=${(entity: { entity_id: string } & EntityState) =>
                this._matches(entity.entity_id, entity)}
            .label=${this.label}
            allow-custom-entity
            @value-changed=${(event: CustomEvent<{ value?: string }>) => {
                event.stopPropagation();
                this._picked(event.detail?.value ?? '');
                if (this.multiple) {
                    (event.target as HTMLElement & { value: string }).value = '';
                }
            }}
        ></ha-entity-picker>`;
    }

    private _renderPlain() {
        const states = this.hass?.states ?? {};
        const options = Object.keys(states)
            .filter((id) => this._matches(id, states[id]))
            .sort();
        return html`
            <input
                type="text"
                list=${this._listId}
                aria-label=${this.label}
                autocomplete="off"
                spellcheck="false"
                placeholder="domain.entity_id"
                .value=${this.multiple ? '' : String(this.value ?? '')}
                @change=${(event: Event) => {
                    const input = event.target as HTMLInputElement;
                    this._picked(input.value);
                    if (this.multiple) {
                        input.value = '';
                    }
                }}
            />
            <datalist id=${this._listId}>
                ${options.map((id) => html`<option value=${id}>${this._name(id)}</option>`)}
            </datalist>
            <div class="note">The entity search is not available here; type an entity id (suggestions appear as you type).</div>
        `;
    }

    protected render() {
        const usePicker = this.picker && customElements.get(ENTITY_PICKER) !== undefined;
        const list = this._list();
        return html`
            ${this.multiple && list.length > 0
                ? html`<div class="chips">${list.map(
                      (id) => html`<span class="chip" title=${id}>${this._name(id)}<button
                          type="button"
                          aria-label="Remove ${this._name(id)}"
                          @click=${() => this._emit(list.filter((other) => other !== id))}
                      >&#x2715;</button></span>`
                  )}</div>`
                : nothing}
            ${usePicker ? this._renderPicker() : this._renderPlain()}
        `;
    }
}

define('comfort-optimizer-entity-input', EntityInput);
