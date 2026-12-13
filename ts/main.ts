import { CARDS } from './cards/index';
import { installSheetHost } from './sheets/host';
import { ComfortOptimizerDashboardStrategy } from './strategy';

declare global {
    interface Window {
        customCards?: Array<{ type: string; name: string; description?: string }>;
        customStrategies?: Array<{
            description?: string;
            documentationURL?: string;
            name: string;
            strategyType: string;
            type: string;
        }>;
    }
}

const STRATEGY_TAG = 'll-strategy-dashboard-comfort-optimizer';
const STRATEGY_TYPE = 'comfort-optimizer';

if (!customElements.get(STRATEGY_TAG)) {
    customElements.define(STRATEGY_TAG, ComfortOptimizerDashboardStrategy);
}

// The bundle may load twice (a resource and a cached copy): register once.
window.customCards = window.customCards || [];
for (const { tag, name, element } of CARDS) {
    if (!customElements.get(tag)) {
        customElements.define(tag, element);
    }
    if (!window.customCards.some((card) => card.type === tag)) {
        window.customCards.push({ type: tag, name });
    }
}

window.customStrategies = window.customStrategies || [];
if (!window.customStrategies.some((strategy) => strategy.type === STRATEGY_TYPE)) {
    window.customStrategies.push({
        description: 'Controls and zones of your Comfort Optimizer homes.',
        documentationURL: 'https://github.com/zybron/ha-comfort-optimizer',
        name: 'Comfort Optimizer',
        strategyType: 'dashboard',
        type: STRATEGY_TYPE
    });
}

// The edit and add-zone sheets open from one host element on the page.
if (document.body) {
    installSheetHost();
} else {
    document.addEventListener('DOMContentLoaded', () => installSheetHost(), { once: true });
}
