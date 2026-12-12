import { render } from 'lit';
import { describe, expect, it } from 'vitest';

import { PlanRow, expensiveRuns, medianPrice, renderTimeline } from './timeline';

const row = (price: number | null, t_pred: number | null = 75): PlanRow => ({
    t: '2026-12-12T00:00:00-05:00',
    low: 70,
    high: 78,
    t_pred,
    price
});

function draw(rows: PlanRow[]): HTMLElement {
    const host = document.createElement('div');
    render(renderTimeline(rows), host);
    return host;
}

describe('timeline', () => {
    it('timeline shades above-median price steps', () => {
        // Prices 1,1,5,5,1,9: the median is 3, steps 2, 3 and 5 are above it.
        const rows = [1, 1, 5, 5, 1, 9].map((price) => row(price));
        expect(medianPrice(rows)).toBe(3);
        expect(expensiveRuns(rows)).toEqual([
            { start: 2, end: 4 },
            { start: 5, end: 6 }
        ]);
        const host = draw(rows);
        expect(host.querySelectorAll('rect.shade')).toHaveLength(2);
        expect(host.querySelector('path.tband')).not.toBeNull();
        expect(host.querySelector('path.line')).not.toBeNull();
        expect(host.querySelectorAll('circle.now')).toHaveLength(1);
    });

    it('timeline with no rows shows No plan yet', () => {
        const host = draw([]);
        expect(host.textContent).toContain('No plan yet');
        expect(host.querySelector('svg')).toBeNull();
    });

    it('timeline tolerates missing numbers', () => {
        const host = draw([row(null, null), row(null, 74), row(2, null)]);
        expect(host.querySelector('svg')).not.toBeNull();
        expect(host.innerHTML).not.toContain('NaN');
        expect(host.innerHTML).not.toContain('undefined');
    });
});
