import { beforeEach, describe, expect, it, vi } from 'vitest';

describe('main', () => {
    beforeEach(() => {
        vi.resetModules();
        window.customCards = undefined;
        window.customStrategies = undefined;
    });

    it('a second load does not duplicate picker entries', async () => {
        await import('./main');
        vi.resetModules();
        await import('./main');

        expect(window.customStrategies).toHaveLength(1);
        expect(window.customStrategies?.[0].type).toBe('comfort-optimizer');
        expect(window.customCards?.map((card) => card.type).sort()).toEqual([
            'comfort-optimizer-add-zone-card',
            'comfort-optimizer-home-card',
            'comfort-optimizer-zone-card'
        ]);
    });
});
