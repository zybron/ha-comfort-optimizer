import { describe, expect, it } from 'vitest';

import { convertTemperature } from './format';

describe('convertTemperature', () => {
    // Home Assistant and the integration both write units with the degree sign.
    it.each([
        ['\u00b0F', '\u00b0F', 74, 74],
        ['F', '\u00b0F', 74, 74],
        [undefined, '\u00b0F', 74, 74],
        ['\u00b0C', '\u00b0C', 23, 23],
        ['\u00b0C', '\u00b0F', 20, 68],
        ['\u00b0F', '\u00b0C', 68, 20]
    ])('from %s to %s', (from, to, value, expected) => {
        expect(convertTemperature(value, from, to)).toBeCloseTo(expected);
    });
});
