import { describe, expect, it } from 'vitest';

import { EVENT_ADD_ZONE } from '../types';
import { AddZoneCard } from './add-zone-card';
import { baseStates, home, mount, stubHass } from './test-utils';

const TAG = 'comfort-optimizer-add-zone-card';

describe('add zone card', () => {
    it('fires the add-zone event', async () => {
        const { hass } = stubHass([home()]);
        const el = await mount<AddZoneCard>(AddZoneCard, TAG, { entry_id: 'e1' }, hass);
        const details: unknown[] = [];
        el.addEventListener(EVENT_ADD_ZONE, (e) => details.push((e as CustomEvent).detail));
        const tile = el.shadowRoot!.querySelector('button') as HTMLButtonElement;
        expect(tile.textContent).toContain('Add zone');
        tile.click();
        expect(details).toEqual([{ entry_id: 'e1' }]);
    });

    it('is not shown to non-admins', async () => {
        const { hass } = stubHass([home()], baseStates(), false);
        const el = await mount<AddZoneCard>(AddZoneCard, TAG, { entry_id: 'e1' }, hass);
        expect(el.shadowRoot!.querySelector('button')).toBeNull();
    });
});
