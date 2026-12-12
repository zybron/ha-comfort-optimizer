import { TemplateResult, html, nothing } from 'lit';

/**
 * The value after a step up (+1) or down (-1): the current one plus or minus the
 * entity's step, within its limits. Null when there is no current number.
 */
export function nextValue(
    current: number,
    step: number,
    min: number,
    max: number,
    direction: 1 | -1
): number | null {
    if (!Number.isFinite(current) || !Number.isFinite(step) || step <= 0) {
        return null;
    }
    const lo = Number.isFinite(min) ? min : -Infinity;
    const hi = Number.isFinite(max) ? max : Infinity;
    const moved = Math.round((current + direction * step) * 1e6) / 1e6;
    return Math.min(hi, Math.max(lo, moved));
}

export interface Cell {
    label: string;
    value: string;
    /** The setting differs from the home's (zone cards). */
    overridden?: boolean;
    /** Present when the cell can be stepped (admins, entity with a number). */
    stepper?: { pending: boolean; onStep(direction: 1 | -1): void };
    /** A cell that opens the edit sheet instead. */
    onOpen?: () => void;
}

function renderStepper(label: string, stepper: NonNullable<Cell['stepper']>) {
    const button = (direction: 1 | -1, text: string, verb: string) => html`
        <button
            type="button"
            aria-label="${verb} ${label}"
            ?disabled=${stepper.pending}
            @click=${() => stepper.onStep(direction)}
        >${text}</button>
    `;
    return html`<span class="stepper ${stepper.pending ? 'pending' : ''}" aria-busy=${stepper.pending}>
        ${button(-1, '-', 'Decrease')}${button(1, '+', 'Increase')}
    </span>`;
}

function renderCell(cell: Cell): TemplateResult {
    const body = html`
        <div class="k">
            ${cell.label}${cell.overridden
                ? html`<span class="overridden" title="Overridden for this zone"></span>`
                : nothing}
        </div>
        <div class="v"><span>${cell.value}</span>${cell.stepper ? renderStepper(cell.label, cell.stepper) : nothing}</div>
    `;
    return cell.onOpen
        ? html`<button type="button" class="cell open" @click=${cell.onOpen}>${body}</button>`
        : html`<div class="cell">${body}</div>`;
}

/** Two columns of cells. */
export function renderValueGrid(cells: Cell[]) {
    return html`<div class="grid2">${cells.map(renderCell)}</div>`;
}
