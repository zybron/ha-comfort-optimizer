import { html, nothing } from 'lit';

import { EVENT_EDIT, EditEventDetail, HomeInfo } from '../types';
import { ComfortCard } from './base-card';
import { MISSING, isOn, moneyText, stateText, timeText } from './format';
import { pencilIcon } from './parts/icons';
import { renderSwitch } from './parts/switch';
import { renderValueGrid } from './parts/value-grid';

const PRICE_MODES: Record<string, string> = {
    sensor: 'price sensor',
    schedule: 'price schedule',
    flat: 'flat rate'
};

/** The home card: status, totals, notifications and the home comfort defaults. */
export class HomeCard extends ComfortCard {
    private _edit(section?: 'comfort'): void {
        this.emit<EditEventDetail>(EVENT_EDIT, {
            entry_id: this._config!.entry_id,
            zone_id: null,
            ...(section ? { section } : {})
        });
    }

    private _delivery(entry: HomeInfo): string {
        // The delivery target is only sent to administrators.
        const { notify_mode: mode, notify_script: script, notify_services: services } = entry.home;
        if (mode === 'services' && Array.isArray(services) && services.length > 0) {
            return ` - via ${services.length} notify service${services.length === 1 ? '' : 's'}`;
        }
        return typeof script === 'string' && script !== '' ? ` - via ${script}` : '';
    }

    private _switchRow(label: string, key: string, entityId: string | undefined) {
        if (!entityId) {
            return nothing;
        }
        const on = isOn(this.hass!, entityId);
        return html`<div class="nrow"><span>${label}</span>${renderSwitch({
            label,
            on,
            disabled: !this.admin || this._pending.has(key),
            onToggle: () => this.toggle(key, entityId, on)
        })}</div>`;
    }

    protected renderCard(entry: HomeInfo) {
        const hass = this.hass!;
        const e = entry.home_entities;
        const enabled = stateText(hass, e.enabled);
        const zones = entry.zones.length;
        const status = [
            enabled === undefined ? MISSING : enabled === 'on' ? 'Running' : 'Paused',
            PRICE_MODES[String(entry.home.price_mode)] ?? 'price',
            `${zones} zone${zones === 1 ? '' : 's'}`
        ].join(' - ');
        const windows = stateText(hass, e.windows_open);
        const tile = (label: string, value: string, good = false) =>
            html`<div><div class="muted">${label}</div><div class="n ${good ? 'good' : ''}">${value}</div></div>`;
        const quiet = (label: string, id?: string) =>
            html`<div class="cell"><div class="k">${label}</div><div class="v">${timeText(hass, id)}</div></div>`;

        return html`
            <div class="card">
                <div class="hrow">
                    <div class="ttl">${entry.title}</div>
                    ${e.enabled
                        ? renderSwitch({
                              label: 'Enabled',
                              on: enabled === 'on',
                              disabled: !this.admin || this._pending.has('enabled'),
                              onToggle: () => this.toggle('enabled', e.enabled, enabled === 'on')
                          })
                        : nothing}
                    ${this.admin
                        ? html`<button type="button" class="ib" aria-label="Edit home"
                                @click=${() => this._edit()}>${pencilIcon}</button>`
                        : nothing}
                </div>
                <div class="muted" style="margin-top:4px;">${status}</div>
                <div class="stat">
                    ${tile('Cost today', moneyText(hass, e.cost_today))}
                    ${tile('Est. saved', moneyText(hass, e.saved_today), true)}
                    ${tile('Windows', windows === undefined ? MISSING : windows === 'on' ? 'Open' : 'Closed')}
                </div>
                <div class="sect">Notifications${this._delivery(entry)}</div>
                <div style="margin-top:6px;">
                    ${this._switchRow('Window suggestions', 'window_suggestions', e.window_suggestions)}
                </div>
                <div class="grid2">${quiet('Quiet from', e.quiet_start)}${quiet('Quiet until', e.quiet_end)}</div>
                <div class="sect">Home comfort defaults</div>
                ${renderValueGrid(this.comfortCells(e, () => this._edit('comfort')))}
                ${this._error ? html`<div class="error" role="alert">${this._error}</div>` : nothing}
            </div>
        `;
    }
}
