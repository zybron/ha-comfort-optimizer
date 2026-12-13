import { LitElement, css, html } from 'lit';

import { define } from './define';

export const EVENT_SHEET_CLOSE = 'sheet-close';

/**
 * The bundle's own bottom sheet: full height on a narrow screen, a centred
 * dialog from 600 px wide. `heading` labels it (and is its title unless a
 * `heading` slot is given). Escape, the backdrop and the close button fire
 * `sheet-close`; whoever opened it removes it. Content goes in the default
 * slot, the buttons in the `footer` slot.
 */
export class Sheet extends LitElement {
    static properties = { heading: {} };

    heading = '';

    static styles = css`
        :host {
            position: fixed; inset: 0; z-index: 100; display: flex; align-items: flex-end;
            justify-content: center; font-family: var(--ha-font-family-body, Roboto, sans-serif);
            color: var(--primary-text-color);
        }
        * { box-sizing: border-box; }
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
        .close:hover { background: var(--secondary-background-color); }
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
    }

    disconnectedCallback(): void {
        super.disconnectedCallback();
        document.removeEventListener('keydown', this._onKeydown);
    }

    protected firstUpdated(): void {
        this.shadowRoot?.querySelector<HTMLElement>('.panel')?.focus();
    }

    private _onKeydown = (event: KeyboardEvent): void => {
        if (event.key === 'Escape') {
            this._close();
        }
    };

    private _close(): void {
        this.dispatchEvent(new CustomEvent(EVENT_SHEET_CLOSE, { bubbles: true, composed: true }));
    }

    protected render() {
        return html`
            <div class="backdrop" @click=${() => this._close()}></div>
            <div class="panel" role="dialog" aria-modal="true" aria-label=${this.heading} tabindex="-1">
                <div class="grab"></div>
                <header>
                    <h2><slot name="heading">${this.heading}</slot></h2>
                    <button type="button" class="close" aria-label="Close" @click=${() => this._close()}>&#x2715;</button>
                </header>
                <div class="body"><slot></slot></div>
                <footer><slot name="footer"></slot></footer>
            </div>
        `;
    }
}

define('comfort-optimizer-sheet', Sheet);
