import { LitElement, css, html } from 'lit';

import { define } from './define';

export const EVENT_SHEET_CLOSE = 'sheet-close';

/**
 * The bundle's own bottom sheet: full height on a narrow screen, a centred
 * dialog from 600 px wide. `heading` labels it (and is its title unless a
 * `heading` slot is given). Escape, the backdrop and the close button fire
 * `sheet-close` (not while `busy`); whoever opened it removes it. Tab stays
 * inside, and focus returns to the opener when it is removed. Content goes in the default
 * slot, the buttons in the `footer` slot.
 */
/** Elements that handle Escape themselves (an open dropdown or picker). */
const OWN_ESCAPE = new Set(['ha-entity-picker', 'ha-combo-box', 'vaadin-combo-box-light', 'mwc-menu', 'ha-md-menu']);

function ownsEscape(node: EventTarget): boolean {
    if (!(node instanceof Element)) {
        return false;
    }
    return OWN_ESCAPE.has(node.localName) || node.getAttribute('aria-expanded') === 'true';
}

/** The focused element, looking into shadow roots. */
function deepActive(): HTMLElement | null {
    let active = document.activeElement as HTMLElement | null;
    while (active?.shadowRoot?.activeElement) {
        active = active.shadowRoot.activeElement as HTMLElement;
    }
    return active;
}

export class Sheet extends LitElement {
    static properties = { heading: {}, busy: { type: Boolean } };

    heading = '';
    /** A save is running: nothing closes the sheet until it is done. */
    busy = false;
    /** The element focused before the sheet opened; focused again on close. */
    private _opener: HTMLElement | null = null;

    static styles = css`
        :host {
            position: fixed; inset: 0; z-index: 100; display: flex; align-items: flex-end;
            justify-content: center; font-family: var(--ha-font-family-body, Roboto, sans-serif);
            color: var(--primary-text-color);
        }
        * { box-sizing: border-box; }
        .trap { position: absolute; width: 1px; height: 1px; overflow: hidden; }
        .backdrop { position: absolute; inset: 0; background: rgba(0, 0, 0, 0.5); }
        .panel {
            position: relative; display: flex; flex-direction: column; width: 100%; height: 100%;
            background: var(--card-background-color, #fff); outline: none;
        }
        .grab {
            width: 40px; height: 4px; border-radius: 2px; margin: 10px auto 0; flex: none;
            background: var(--divider-color);
        }
        header { display: flex; align-items: center; gap: 10px; padding: 10px 16px 0; flex: none; }
        h2 { font-size: 16px; font-weight: 500; margin: 0; flex: 1; }
        .close {
            width: 32px; height: 32px; border-radius: 50%; border: none; background: none;
            color: var(--secondary-text-color); cursor: pointer; font-size: 18px; line-height: 1;
        }
        .close:hover:not(:disabled) { background: var(--secondary-background-color); }
        .close:disabled { cursor: default; opacity: 0.4; }
        .close:focus-visible { outline: 2px solid var(--primary-color); }
        .body { flex: 1; overflow-y: auto; padding: 8px 16px 16px; }
        footer { flex: none; padding: 12px 16px calc(12px + env(safe-area-inset-bottom, 0px)); border-top: 1px solid var(--divider-color); }
        @media (min-width: 600px) {
            :host { align-items: center; }
            .panel {
                width: 560px; height: auto; max-height: 90vh; border-radius: 16px;
                box-shadow: 0 8px 32px rgba(0, 0, 0, 0.35);
            }
            .grab { display: none; }
            header { padding-top: 16px; }
        }
    `;

    connectedCallback(): void {
        super.connectedCallback();
        document.addEventListener('keydown', this._onKeydown);
        const active = deepActive();
        this._opener = active && active !== document.body ? active : null;
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        document.removeEventListener('keydown', this._onKeydown);
        if (this._opener?.isConnected) {
            this._opener.focus();
        }
        this._opener = null;
    }

    protected firstUpdated(): void {
        this.shadowRoot?.querySelector<HTMLElement>('.panel')?.focus();
    }

    private _onKeydown = (event: KeyboardEvent): void => {
        if (event.key === 'Escape' && !event.defaultPrevented && !event.composedPath().some(ownsEscape)) {
            this._close();
        }
    };

    /** The enabled buttons of the footer, in order (for the focus trap). */
    private _footerButtons(): HTMLElement[] {
        const slot = this.shadowRoot?.querySelector<HTMLSlotElement>('slot[name=footer]');
        return (slot?.assignedElements({ flatten: true }) ?? []).flatMap((el) =>
            [el, ...el.querySelectorAll('button')].filter(
                (b): b is HTMLButtonElement => b instanceof HTMLButtonElement && !b.disabled
            )
        );
    }

    /** Tab past the end goes back to the close button; Shift+Tab before it, to the last button. */
    private _wrap(toStart: boolean): void {
        const close = this.shadowRoot?.querySelector<HTMLElement>('.close');
        const last = this._footerButtons().at(-1);
        (toStart ? close : last ?? close)?.focus();
    }

    private _close(): void {
        if (this.busy) {
            return;
        }
        this.dispatchEvent(new CustomEvent(EVENT_SHEET_CLOSE, { bubbles: true, composed: true }));
    }

    protected render() {
        return html`
            <div class="backdrop" @click=${() => this._close()}></div>
            <div class="trap start" tabindex="0" @focus=${() => this._wrap(false)}></div>
            <div class="panel" role="dialog" aria-modal="true" aria-label=${this.heading} tabindex="-1">
                <div class="grab"></div>
                <header>
                    <h2><slot name="heading">${this.heading}</slot></h2>
                    <button type="button" class="close" aria-label="Close" ?disabled=${this.busy} @click=${() => this._close()}>&#x2715;</button>
                </header>
                <div class="body"><slot></slot></div>
                <footer><slot name="footer"></slot></footer>
            </div>
            <div class="trap end" tabindex="0" @focus=${() => this._wrap(true)}></div>
        `;
    }
}

define('comfort-optimizer-sheet', Sheet);
