import { describe, expect, it, vi } from 'vitest';

import { ComfortOptimizerDashboardStrategy, NOT_SET_UP_MESSAGE } from './strategy';
import { EntryInfo, HomeAssistant } from './types';

const HOME: EntryInfo = {
    entry_id: 'e1',
    title: 'Home',
    unit: 'F',
    home: {},
    home_device_id: 'd0',
    home_entities: {},
    zone_defaults: {},
    zone_keys: [],
    min_gap_limit: 10,
    zones: [
        { zone_id: 'z1', title: 'Main', data: {}, effective: {}, device_id: null, entities: {} },
        { zone_id: 'z2', title: 'Upstairs', data: {}, effective: {}, device_id: null, entities: {} }
    ]
};

function fakeHass(entries: EntryInfo[], isAdmin = true) {
    const callWS = vi.fn().mockResolvedValue({ entries });
    return { hass: { user: { is_admin: isAdmin }, callWS } as unknown as HomeAssistant, callWS };
}

const cardsOf = (dashboard: any) =>
    dashboard.views[0].sections.flatMap((section: any) => section.cards);

describe('comfort optimizer strategy', () => {
    it('strategy builds home, zones, add tile', async () => {
        const { hass, callWS } = fakeHass([HOME]);
        const dashboard: any = await ComfortOptimizerDashboardStrategy.generate({}, hass);

        expect(callWS).toHaveBeenCalledWith({ type: 'comfort_optimizer/get' });
        expect(dashboard.views).toHaveLength(1);
        const view = dashboard.views[0];
        expect(view.type).toBe('sections');
        expect(view.max_columns).toBe(2);
        // Each card sits in its own section, in order: home, zones, add.
        expect(view.sections.map((s: any) => s.cards.length)).toEqual([1, 1, 1, 1]);
        expect(cardsOf(dashboard)).toEqual([
            { type: 'custom:comfort-optimizer-home-card', entry_id: 'e1' },
            { type: 'custom:comfort-optimizer-zone-card', entry_id: 'e1', zone_id: 'z1' },
            { type: 'custom:comfort-optimizer-zone-card', entry_id: 'e1', zone_id: 'z2' },
            { type: 'custom:comfort-optimizer-add-zone-card', entry_id: 'e1' }
        ]);
    });

    it('non-admin gets no add tile', async () => {
        const { hass } = fakeHass([HOME], false);
        const dashboard = await ComfortOptimizerDashboardStrategy.generate({}, hass);
        const types = cardsOf(dashboard).map((card: any) => card.type);
        expect(types).not.toContain('custom:comfort-optimizer-add-zone-card');
        expect(types).toEqual([
            'custom:comfort-optimizer-home-card',
            'custom:comfort-optimizer-zone-card',
            'custom:comfort-optimizer-zone-card'
        ]);
    });

    it('not set up gives markdown card', async () => {
        const { hass } = fakeHass([]);
        const dashboard: any = await ComfortOptimizerDashboardStrategy.generate({}, hass);
        expect(dashboard.views).toHaveLength(1);
        expect(cardsOf(dashboard)).toEqual([
            { type: 'markdown', content: NOT_SET_UP_MESSAGE }
        ]);
        expect(NOT_SET_UP_MESSAGE).toContain('Comfort Optimizer is not set up');
    });

    it('skips an entry that failed to load', async () => {
        const failed: EntryInfo = { entry_id: 'bad', title: 'Broken', error: 'comfort_invalid' };
        const { hass } = fakeHass([failed, HOME]);
        const dashboard = await ComfortOptimizerDashboardStrategy.generate({}, hass);
        expect(cardsOf(dashboard).map((card: any) => card.entry_id)).not.toContain('bad');
        expect(cardsOf(dashboard)).toHaveLength(4);
    });

    it('only failed entries gives the markdown card', async () => {
        const failed: EntryInfo = { entry_id: 'bad', title: 'Broken', error: 'comfort_invalid' };
        const { hass } = fakeHass([failed]);
        const dashboard = await ComfortOptimizerDashboardStrategy.generate({}, hass);
        expect(cardsOf(dashboard)[0].type).toBe('markdown');
    });
});
