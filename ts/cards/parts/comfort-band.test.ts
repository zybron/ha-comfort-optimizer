import { describe, expect, it } from 'vitest';

import { bandMarkerPosition } from './comfort-band';

describe('comfort band', () => {
    it('comfort band marker position clamps outside range', () => {
        expect(bandMarkerPosition(75, 68, 82)).toBeCloseTo(50);
        expect(bandMarkerPosition(60, 68, 82)).toBe(0);
        expect(bandMarkerPosition(99, 68, 82)).toBe(100);
        expect(bandMarkerPosition(null, 68, 82)).toBeNull();
        expect(bandMarkerPosition(75, 70, 70)).toBeNull();
    });
});
