import { CARDS } from './cards';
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

if (!customElements.get(STRATEGY_TAG)) {
    customElements.define(STRATEGY_TAG, ComfortOptimizerDashboardStrategy);
}

window.customCards = window.customCards || [];
for (const { tag, name, element } of CARDS) {
    if (!customElements.get(tag)) {
        customElements.define(tag, element);
    }
    window.customCards.push({ type: tag, name });
}

window.customStrategies = window.customStrategies || [];
window.customStrategies.push({
    description: 'Controls and zones of your Comfort Optimizer homes.',
    documentationURL: 'https://github.com/zybron/ha-comfort-optimizer',
    name: 'Comfort Optimizer',
    strategyType: 'dashboard',
    type: 'comfort-optimizer'
});
