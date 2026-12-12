import { describe, expect, it } from 'vitest';

import { nextValue } from './value-grid';

describe('stepper value', () => {
    it('steps by the entity step and clamps to its limits', () => {
        expect(nextValue(70, 0.5, 40, 95, 1)).toBe(70.5);
        expect(nextValue(70, 0.5, 40, 95, -1)).toBe(69.5);
        expect(nextValue(95, 0.5, 40, 95, 1)).toBe(95);
        expect(nextValue(40, 0.25, 40, 95, -1)).toBe(40);
        expect(nextValue(70.1, 0.1, 40, 95, 1)).toBe(70.2);
        expect(nextValue(NaN, 1, 0, 10, 1)).toBeNull();
    });
});
