import { html } from 'lit';

import { AddZoneEventDetail, EVENT_ADD_ZONE, HomeInfo } from '../types';
import { ComfortCard } from './base-card';

/** The dashed "Add zone" tile (administrators only). */
export class AddZoneCard extends ComfortCard {
    getCardSize(): number {
        return 1;
    }

    protected renderCard(_entry: HomeInfo) {
        if (!this.admin) {
            return html``;
        }
        return html`<button type="button" class="add" @click=${() =>
            this.emit<AddZoneEventDetail>(EVENT_ADD_ZONE, { entry_id: this._config!.entry_id })}
        >+ Add zone</button>`;
    }
}
