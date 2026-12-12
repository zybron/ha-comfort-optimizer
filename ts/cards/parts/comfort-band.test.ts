import { render } from 'lit';
import { describe, expect, it } from 'vitest';

import { bandMarkerPosition, renderComfortBand } from './comfort-band';

describe('comfort band', () => {
    it('comfort band marker position clamps outside range', () => {
        expect(bandMarkerPosition(75, 68, 82)).toBeCloseTo(50);
        expect(bandMarkerPosition(60, 68, 82)).toBe(0);
        expect(bandMarkerPosition(99, 68, 82)).toBe(100);
        expect(bandMarkerPosition(null, 68, 82)).toBeNull();
        expect(bandMarkerPosition(75, 70, 70)).toBeNull();
    });

    it('renders the marker and band at their positions, clamped at the extremes', () => {
        const left = (indoor: number) => {
            const host = document.createElement('div');
            render(renderComfortBand({ indoor, low: 71, high: 79, scaleMin: 68, scaleMax: 82 }), host);
            return [
                host.querySelector<HTMLElement>('.mark')!.style.left,
                host.querySelector<HTMLElement>('.band')!.style.left
            ];
        };
        expect(left(75)[0]).toBe('50%');
        expect(left(75)[1]).toBeTruthy();
        expect(left(50)[0]).toBe('0%');
        expect(left(99)[0]).toBe('100%');
    });
});
