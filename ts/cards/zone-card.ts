import { html, nothing } from 'lit';

import { EVENT_EDIT, EditEventDetail, HomeInfo, ZoneInfo } from '../types';
import { ComfortCard } from './base-card';
import {
    DEG, MISSING, entityState, isOn, meanNumber, meanTemperature, moneyText, outsideTemperature,
    stateNumber, stateText, temperatureText, trimNumber
} from './format';
import { renderComfortBand } from './parts/comfort-band';
import { overflowIcon, pencilIcon } from './parts/icons';
import { planRows, renderTimeline, timelineTitle } from './parts/timeline';
import { renderValueGrid } from './parts/value-grid';

/** The zone card ("Stacked" style). */
export class ZoneCard extends ComfortCard {
    connectedCallback(): void {
        super.connectedCallback();
        document.addEventListener('click', this._onOutsideClick);
        document.addEventListener('keydown', this._onKeydown);
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        document.removeEventListener('click', this._onOutsideClick);
        document.removeEventListener('keydown', this._onKeydown);
    }

    private _onOutsideClick = (event: Event): void => {
        if (this._menu && !event.composedPath().includes(this)) {
            this._closeMenu(false);
        }
    };

    private _onKeydown = (event: KeyboardEvent): void => {
        if (this._menu && event.key === 'Escape') {
            this._closeMenu(true);
        }
    };

    private _trigger(): HTMLElement | null {
        return this.shadowRoot?.querySelector('[aria-label="More actions"]') ?? null;
    }

    private _closeMenu(refocus: boolean): void {
        this._menu = false;
        if (refocus) {
            void this.updateComplete.then(() => this._trigger()?.focus());
        }
    }

    private _items(): HTMLElement[] {
        return [...(this.shadowRoot?.querySelectorAll<HTMLElement>('[role=menuitem]') ?? [])];
    }

    private _toggleMenu(): void {
        this._menu = !this._menu;
        if (this._menu) {
            void this.updateComplete.then(() => this._items()[0]?.focus());
        }
    }

    private _onMenuKey(event: KeyboardEvent): void {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
            return;
        }
        event.preventDefault();
        const items = this._items();
        const at = items.indexOf(event.target as HTMLElement);
        const next = event.key === 'ArrowDown' ? at + 1 : at - 1;
        items[(next + items.length) % items.length]?.focus();
    }

    private _onMenuFocusOut(event: FocusEvent): void {
        const to = event.relatedTarget as Node | null;
        // A null target is a click on nothing, which the outside click handles.
        if (to !== null && !this.shadowRoot?.querySelector('.menu')?.contains(to) && to !== this._trigger()) {
            this._menu = false;
        }
    }

    private _zone(entry: HomeInfo): ZoneInfo | undefined {
        return entry.zones.find((z) => z.zone_id === this._config?.zone_id);
    }

    private _edit(zoneId: string, section?: 'comfort'): void {
        this.emit<EditEventDetail>(EVENT_EDIT, {
            entry_id: this._config!.entry_id,
            zone_id: zoneId,
            ...(section ? { section } : {})
        });
    }

    protected renderCard(entry: HomeInfo) {
        const hass = this.hass!;
        const zone = this._zone(entry);
        if (!zone) {
            return this.message('This zone was not found');
        }
        const e = zone.entities;
        const unit = entry.unit;
        const indoor = meanTemperature(hass, zone.data.temp_sensors, unit);
        const humidity = meanNumber(hass, zone.data.humidity_sensors);
        const outside = outsideTemperature(hass, entry.home.weather, unit);
        const low = stateNumber(hass, e.target_low);
        const high = stateNumber(hass, e.target_high);
        const scaleMin = stateNumber(hass, e.unocc_min_temp) ?? (low === undefined ? undefined : low - 4);
        const scaleMax = stateNumber(hass, e.unocc_max_temp) ?? (high === undefined ? undefined : high + 4);
        const reason = stateText(hass, e.reason);
        const rows = planRows(entityState(hass, e.status)?.attributes.plan);
        const menu = [
            { id: e.reset_overrides, text: 'Reset to home values' },
            { id: e.relearn_baseline, text: 'Re-learn baseline' }
        ].filter((item) => item.id);
        const tile = (label: string, value: string, good = false) =>
            html`<div><div class="muted">${label}</div><div class="n ${good ? 'good' : ''}">${value}</div></div>`;
        const minutes = stateNumber(hass, e.minutes_outside_today);

        const comfort = this.comfortCells(e, () => this._edit(zone.zone_id, 'comfort'));

        return html`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${zone.title}</div>
                    ${isOn(hass, e.shadow_mode) ? html`<span class="chip">Shadow</span>` : nothing}
                    ${this.admin
                        ? html`<button type="button" class="ib" aria-label="Edit zone"
                                @click=${() => this._edit(zone.zone_id)}>${pencilIcon}</button>`
                        : nothing}
                    ${this.admin && menu.length > 0
                        ? html`<button type="button" class="ib" aria-label="More actions"
                                aria-haspopup="menu" aria-expanded=${this._menu ? 'true' : 'false'}
                                @click=${() => this._toggleMenu()}>${overflowIcon}</button>`
                        : nothing}
                </div>
                ${this._menu && this.admin
                    ? html`<div class="menu" role="menu" @keydown=${(ev: KeyboardEvent) => this._onMenuKey(ev)} @focusout=${(ev: FocusEvent) => this._onMenuFocusOut(ev)}>
                          ${menu.map((item) => html`<button type="button" role="menuitem"
                              ?disabled=${this._pending.has(item.id!)}
                              @click=${() => { this.press(item.id!); this._closeMenu(true); }}>${item.text}</button>`)}
                      </div>`
                    : nothing}
                <div class="hrow" style="margin-top:12px; align-items:flex-end;">
                    <div class="big">${temperatureText(indoor)}</div>
                    <div class="muted" style="margin-bottom:4px;">
                        ${humidity === undefined ? MISSING : `${Math.round(humidity)}%`} RH${outside === undefined
                            ? nothing
                            : ` - outside ${trimNumber(outside, 0)}${DEG}`}
                    </div>
                </div>
                ${renderComfortBand({ indoor, low, high, scaleMin, scaleMax })}
                ${reason ? html`<div class="reason">${reason}</div>` : nothing}
                <div class="sect">${timelineTitle(rows)}</div>
                ${renderTimeline(rows)}
                <div class="sect">Comfort settings</div>
                ${renderValueGrid(comfort)}
                <div style="margin-top:6px;">
                    ${this.switchRow('Comfort alerts', 'comfort_alerts', e.comfort_alerts)}
                </div>
                ${this._error ? html`<div class="error" role="alert">${this._error}</div>` : nothing}
                <div class="stat">
                    ${tile('Cost today', moneyText(hass, e.cost_today))}
                    ${tile('Est. saved', moneyText(hass, e.saved_today), true)}
                    ${tile('Minutes outside', minutes === undefined ? MISSING : trimNumber(minutes, 0))}
                </div>
            </div>
        `;
    }
}
