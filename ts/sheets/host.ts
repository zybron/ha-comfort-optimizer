import { LitElement, html, nothing } from 'lit';

import { getHomes } from '../api';
import { ensureEntityPickerLoaded } from '../ha-components';
import {
    AddZoneEventDetail, EVENT_ADD_ZONE, EVENT_EDIT, EVENT_REFRESH, EditEventDetail,
    HomeAssistant, HomeInfo, RefreshEventDetail, isHome
} from '../types';
import { define } from './define';
import './home-sheet';
import './sheet';
import './zone-sheet';

const HOST_TAG = 'comfort-optimizer-sheet-host';

interface Request {
    entry_id: string;
    /** A zone to edit; null for the home; undefined to add a zone. */
    zone_id?: string | null;
    section?: 'comfort';
}

/**
 * The one element that opens the sheets: it listens on `window` for the
 * cards' edit and add-zone events, loads the home fresh, and renders the
 * matching sheet. After a save it closes the sheet and fires the refresh
 * event, so the cards fetch their data again. Administrators only.
 */
export class SheetHost extends LitElement {
    static properties = {
        hass: { attribute: false },
        _request: { state: true },
        _entry: { state: true },
        _picker: { state: true },
        _message: { state: true }
    };

    /** The latest hass of the cards (see `noteHass`). */
    hass?: HomeAssistant;
    private _request?: Request;
    private _entry?: HomeInfo;
    private _picker = false;
    private _message = '';
    private _seq = 0;

    connectedCallback(): void {
        super.connectedCallback();
        window.addEventListener(EVENT_EDIT, this._onEdit);
        window.addEventListener(EVENT_ADD_ZONE, this._onAdd);
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        window.removeEventListener(EVENT_EDIT, this._onEdit);
        window.removeEventListener(EVENT_ADD_ZONE, this._onAdd);
    }

    private _onEdit = (event: Event): void => {
        const detail = (event as CustomEvent<EditEventDetail>).detail;
        void this._open(event, { entry_id: detail.entry_id, zone_id: detail.zone_id, section: detail.section });
    };

    private _onAdd = (event: Event): void => {
        void this._open(event, { entry_id: (event as CustomEvent<AddZoneEventDetail>).detail.entry_id });
    };

    private async _open(event: Event, request: Request): Promise<void> {
        // The card that fired the event has the newest hass.
        const source = event.composedPath()[0] as { hass?: HomeAssistant } | undefined;
        const hass = source?.hass ?? this.hass;
        if (!hass || hass.user?.is_admin !== true || typeof request.entry_id !== 'string') {
            return;
        }
        this.hass = hass;
        const seq = ++this._seq;
        this._request = request;
        this._entry = undefined;
        this._message = '';
        try {
            const [{ entries }, picker] = await Promise.all([
                getHomes(hass, request.entry_id),
                ensureEntityPickerLoaded()
            ]);
            if (seq !== this._seq) {
                return;
            }
            const entry = entries.find((e) => e.entry_id === request.entry_id);
            if (entry === undefined || !isHome(entry)) {
                this._message = 'This home could not be loaded; check its settings';
            } else if (typeof request.zone_id === 'string' && !entry.zones.some((z) => z.zone_id === request.zone_id)) {
                this._message = 'This zone was not found';
            } else {
                this._picker = picker;
                this._entry = entry;
            }
        } catch {
            if (seq === this._seq) {
                this._message = 'This home could not be loaded right now; try again in a moment';
            }
        }
    }

    private _close(): void {
        this._seq++;
        this._request = undefined;
        this._entry = undefined;
        this._message = '';
    }

    private _saved(event: Event): void {
        const entryId = (event as CustomEvent<{ entry_id: string }>).detail.entry_id;
        this._close();
        window.dispatchEvent(new CustomEvent<RefreshEventDetail>(EVENT_REFRESH, { detail: { entry_id: entryId } }));
    }

    protected render() {
        const request = this._request;
        if (!request || this.hass?.user?.is_admin !== true) {
            return nothing;
        }
        const entry = this._entry;
        let content;
        if (!entry) {
            content = html`<comfort-optimizer-sheet .heading=${'Comfort Optimizer'}>
                <div style="color: var(--secondary-text-color); padding: 8px 0;">${this._message || 'Loading'}</div>
            </comfort-optimizer-sheet>`;
        } else if (request.zone_id === null) {
            content = html`<comfort-optimizer-home-sheet .hass=${this.hass} .entry=${entry}
                .picker=${this._picker} .section=${request.section}></comfort-optimizer-home-sheet>`;
        } else {
            content = html`<comfort-optimizer-zone-sheet .hass=${this.hass} .entry=${entry}
                .zoneId=${request.zone_id ?? null} .picker=${this._picker}
                .section=${request.section}></comfort-optimizer-zone-sheet>`;
        }
        // The sheets fire sheet-close and sheet-saved (form.ts, sheet.ts).
        return html`<div @sheet-close=${() => this._close()} @sheet-saved=${(e: Event) => this._saved(e)}>${content}</div>`;
    }
}

define(HOST_TAG, SheetHost);

let current: SheetHost | undefined;

/** Add the one sheet host to the page (again: the existing one). */
export function installSheetHost(): SheetHost {
    const existing = document.querySelector(HOST_TAG) as SheetHost | null;
    if (existing) {
        current = existing;
    } else {
        current = document.createElement(HOST_TAG) as SheetHost;
        document.body.append(current);
    }
    return current;
}

/** The cards report their hass, so that an open sheet stays current. */
export function noteHass(hass: HomeAssistant): void {
    if (current && current.isConnected && current.hass !== hass) {
        current.hass = hass;
    }
}
