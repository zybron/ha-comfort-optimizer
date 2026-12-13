import { describe, expect, it } from 'vitest';

import { sameForm } from './form';

describe('sameForm', () => {
    it('ignores key order', () => {
        expect(sameForm({ a: 1, b: { c: [1, 2], d: 'x' } }, { b: { d: 'x', c: [1, 2] }, a: 1 })).toBe(true);
    });

    it('treats a blank value like a missing key', () => {
        expect(sameForm({ a: 1 }, { a: 1, b: null, c: '', d: [] })).toBe(true);
        expect(sameForm({ a: 1, o: {} }, { a: 1, o: { x: undefined } })).toBe(true);
    });

    it('sees a real change', () => {
        expect(sameForm({ a: 1 }, { a: 2 })).toBe(false);
        expect(sameForm({ a: 1 }, { a: 1, b: 0 })).toBe(false);
        expect(sameForm({ l: [1, 2] }, { l: [2, 1] })).toBe(false);
        expect(sameForm({ t: '23:00:00' }, { t: '23:00' })).toBe(true);
    });
});
