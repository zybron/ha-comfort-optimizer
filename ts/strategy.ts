import { getHomes } from './api';
import { ComfortOptimizerStrategyConfig, HomeAssistant, isHome } from './types';

export const NOT_SET_UP_MESSAGE =
    '# Comfort Optimizer is not set up\n\nAdd the Comfort Optimizer integration under ' +
    'Settings, Devices & services, then reload this dashboard.';

interface Section {
    type: 'grid';
    cards: object[];
}

function section(card: object): Section {
    return { type: 'grid', cards: [card] };
}

/**
 * The dashboard of the integration: per home, a home section, one section per
 * zone and (for administrators) an add-zone section. Each card has its own
 * section so that they separate on a phone.
 */
export class ComfortOptimizerDashboardStrategy extends HTMLElement {
    static async generate(_config: ComfortOptimizerStrategyConfig, hass: HomeAssistant) {
        const { entries } = await getHomes(hass);
        const admin = hass.user?.is_admin === true;
        const sections: Section[] = [];
        // An entry that failed to load has no home or zones: skip it.
        for (const entry of entries.filter(isHome)) {
            sections.push(
                section({ type: 'custom:comfort-optimizer-home-card', entry_id: entry.entry_id })
            );
            for (const zone of entry.zones) {
                sections.push(
                    section({
                        type: 'custom:comfort-optimizer-zone-card',
                        entry_id: entry.entry_id,
                        zone_id: zone.zone_id
                    })
                );
            }
            if (admin) {
                sections.push(
                    section({
                        type: 'custom:comfort-optimizer-add-zone-card',
                        entry_id: entry.entry_id
                    })
                );
            }
        }
        if (sections.length === 0) {
            sections.push(section({ type: 'markdown', content: NOT_SET_UP_MESSAGE }));
        }
        return {
            title: 'Comfort Optimizer',
            views: [
                {
                    type: 'sections',
                    title: 'Comfort Optimizer',
                    path: 'comfort-optimizer',
                    max_columns: 2,
                    sections
                }
            ]
        };
    }
}
