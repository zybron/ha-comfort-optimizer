import { html, svg } from 'lit';

export interface PlanRow {
    t: string;
    low: number | null;
    high: number | null;
    t_pred: number | null;
    price: number | null;
}

const W = 330;
const H = 60;
const PAD = 4;
/** Horizontal inset so that the dot and the line ends are not clipped. */
const PAD_X = 6;

function finite(value: unknown): value is number {
    return typeof value === 'number' && Number.isFinite(value);
}

/** The plan rows of a status sensor's `plan` attribute (anything else gives none). */
export function planRows(attribute: unknown): PlanRow[] {
    return Array.isArray(attribute)
        ? attribute.filter((row): row is PlanRow => typeof row === 'object' && row !== null)
        : [];
}

export function medianPrice(rows: PlanRow[]): number | null {
    const prices = rows.map((row) => row.price).filter(finite).sort((a, b) => a - b);
    if (prices.length === 0) {
        return null;
    }
    const mid = Math.floor(prices.length / 2);
    return prices.length % 2 === 1 ? prices[mid] : (prices[mid - 1] + prices[mid]) / 2;
}

/** Index ranges [start, end) of consecutive steps priced above the median. */
export function expensiveRuns(rows: PlanRow[]): Array<{ start: number; end: number }> {
    const median = medianPrice(rows);
    const runs: Array<{ start: number; end: number }> = [];
    if (median === null) {
        return runs;
    }
    rows.forEach((row, index) => {
        if (finite(row.price) && row.price > median) {
            const last = runs[runs.length - 1];
            if (last && last.end === index) {
                last.end = index + 1;
            } else {
                runs.push({ start: index, end: index + 1 });
            }
        }
    });
    return runs;
}

/** The hours the plan covers (steps are of equal length). */
function horizonHours(rows: PlanRow[]): number {
    const first = Date.parse(rows[0].t);
    const second = rows.length > 1 ? Date.parse(rows[1].t) : NaN;
    const stepHours = Number.isFinite(first) && Number.isFinite(second) ? (second - first) / 3.6e6 : 0.25;
    return stepHours > 0 ? stepHours * rows.length : 0;
}

/** "Next 36 hours" from the plan's real length (36 hours when there is none). */
export function timelineTitle(rows: PlanRow[]): string {
    const hours = rows.length === 0 ? 36 : Math.round(horizonHours(rows));
    return `Next ${hours > 0 ? hours : 36} hours`;
}

/** The "Next 36 hours" chart: band, predicted line, expensive steps, now. */
export function renderTimeline(rows: PlanRow[]) {
    if (rows.length === 0) {
        return html`<div class="muted empty">No plan yet</div>`;
    }
    const n = rows.length;
    const xOf = (index: number) => (n === 1 ? PAD_X : PAD_X + (index / (n - 1)) * (W - 2 * PAD_X));
    const stepWidth = n === 1 ? W : (W - 2 * PAD_X) / (n - 1);

    const values = rows.flatMap((r) => [r.low, r.high, r.t_pred]).filter(finite);
    const lo = values.length ? Math.min(...values) : 0;
    const hi = values.length ? Math.max(...values) : 1;
    const span = hi - lo || 1;
    const yOf = (value: number) => H - PAD - ((value - lo) / span) * (H - 2 * PAD);
    const fmt = (v: number) => Math.round(v * 10) / 10;

    const shades = expensiveRuns(rows).map(
        ({ start, end }) => svg`<rect class="shade" x=${fmt(Math.max(0, xOf(start) - stepWidth / 2))}
            y="0" width=${fmt(Math.min(W, xOf(end - 1) + stepWidth / 2) - Math.max(0, xOf(start) - stepWidth / 2))}
            height=${H}></rect>`
    );

    // Band polygons over each stretch of rows that have both limits.
    const bands: unknown[] = [];
    let run: number[] = [];
    const closeRun = () => {
        if (run.length > 0) {
            const top = run.map((i) => `${fmt(xOf(i))} ${fmt(yOf(rows[i].high as number))}`);
            const bottom = [...run].reverse().map((i) => `${fmt(xOf(i))} ${fmt(yOf(rows[i].low as number))}`);
            bands.push(svg`<path class="tband" d=${`M${top.join(' L')} L${bottom.join(' L')} Z`}></path>`);
        }
        run = [];
    };
    rows.forEach((row, index) => {
        if (finite(row.low) && finite(row.high)) {
            run.push(index);
        } else {
            closeRun();
        }
    });
    closeRun();

    let line = '';
    let pen = false;
    rows.forEach((row, index) => {
        if (finite(row.t_pred)) {
            line += `${pen ? 'L' : 'M'}${fmt(xOf(index))} ${fmt(yOf(row.t_pred))} `;
            pen = true;
        } else {
            pen = false;
        }
    });

    const nowRow = rows[0];
    const hours = horizonHours(rows);
    const tick = (fraction: number) => `${Math.round(hours * fraction)}h`;
    return html`
        <svg class="spark" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Planned indoor temperature">
            ${shades}${bands}
            ${line ? svg`<path class="line" d=${line.trim()}></path>` : ''}
            ${finite(nowRow.t_pred)
                ? svg`<circle class="now" cx=${fmt(xOf(0))} cy=${fmt(yOf(nowRow.t_pred))} r="3"></circle>`
                : ''}
        </svg>
        <div class="scale">
            <span>now</span><span>${tick(1 / 3)}</span><span>${tick(2 / 3)}</span><span>${tick(1)}</span>
        </div>
    `;
}
