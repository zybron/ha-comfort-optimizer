import { html, nothing } from 'lit';

import { trimNumber } from '../format';

function percent(value: number, min: number, max: number): number {
    return Math.min(100, Math.max(0, ((value - min) / (max - min)) * 100));
}

/** Where the marker sits on the bar (0 to 100), clamped; null without a usable scale. */
export function bandMarkerPosition(
    value: number | null | undefined,
    min: number | null | undefined,
    max: number | null | undefined
): number | null {
    if (
        value === null || value === undefined || !Number.isFinite(value) ||
        min === null || min === undefined || !Number.isFinite(min) ||
        max === null || max === undefined || !Number.isFinite(max) ||
        max <= min
    ) {
        return null;
    }
    return percent(value, min, max);
}

export interface BandInput {
    indoor?: number;
    low?: number;
    high?: number;
    scaleMin?: number;
    scaleMax?: number;
}

/** The comfort bar with the band, the indoor marker and the scale labels. */
export function renderComfortBand({ indoor, low, high, scaleMin, scaleMax }: BandInput) {
    const marker = bandMarkerPosition(indoor, scaleMin, scaleMax);
    const left = bandMarkerPosition(low, scaleMin, scaleMax);
    const right = bandMarkerPosition(high, scaleMin, scaleMax);
    const label = (n: number | undefined) => (n === undefined ? '--' : trimNumber(n));
    return html`
        <div class="bar">
            ${left !== null && right !== null
                ? html`<div class="band" style="left:${left}%; right:${100 - right}%"></div>`
                : nothing}
            ${marker !== null
                ? html`<div class="mark" style="left:${marker}%"></div>`
                : nothing}
        </div>
        <div class="scale">
            <span>${label(scaleMin)}</span><span>${label(low)}</span>
            <span>${label(high)}</span><span>${label(scaleMax)}</span>
        </div>
    `;
}
