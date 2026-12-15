import { css } from 'lit';

/** Controls shared by the sheets and the entity input (HA theme variables only). */
export const controlStyles = css`
    * { box-sizing: border-box; }
    button {
        font: inherit; color: inherit; background: none; border: none; padding: 0; cursor: pointer;
    }
    button:disabled { cursor: default; opacity: 0.5; }
    button:focus-visible, a:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    input, select {
        font: inherit; font-size: 14px; color: var(--primary-text-color); width: 100%;
        background: var(--card-background-color, #fff); padding: 6px 8px; margin-top: 4px;
        border: 1px solid var(--divider-color); border-radius: 6px;
    }
    input:focus, select:focus { outline: none; border-color: var(--primary-color); }
    input[type='checkbox'] { width: auto; margin: 0 8px 0 0; accent-color: var(--primary-color); }
    .muted { color: var(--secondary-text-color); font-size: 12px; }
    .note { color: var(--secondary-text-color); font-size: 11px; margin-top: 4px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; }
    .chip {
        display: inline-flex; align-items: center; gap: 6px; font-size: 13px; padding: 3px 4px 3px 10px;
        border-radius: 14px; background: var(--card-background-color, #fff);
        border: 1px solid var(--divider-color);
    }
    .chip button { width: 20px; height: 20px; border-radius: 50%; line-height: 1; color: var(--secondary-text-color); }
    .chip button:hover { background: var(--divider-color); }
`;

/** The bundle's own switch (cards/parts/switch.ts), as the cards style it. */
export const switchStyles = css`
    .switch {
        width: 36px; height: 20px; border-radius: 10px; position: relative; flex: none;
        background: var(--disabled-color, var(--divider-color));
    }
    .switch.on { background: var(--primary-color); }
    .switch .knob {
        position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%;
        background: var(--card-background-color, #fff); transition: transform 0.15s;
    }
    .switch.on .knob { transform: translateX(16px); }
`;

/** The edit and add sheets' content. */
export const formStyles = css`
    :host { display: contents; }
    .sect {
        font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em;
        color: var(--secondary-text-color); margin-top: 16px;
    }
    .field { background: var(--secondary-background-color); border-radius: 8px; padding: 8px 10px; margin-top: 8px; }
    .field > label, .field > .k { display: block; font-size: 11px; color: var(--secondary-text-color); }
    .field.inline { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .field .desc { color: var(--secondary-text-color); font-size: 11px; margin-top: 4px; }
    .ferr { color: var(--error-color); font-size: 12px; margin-top: 4px; }
    .field.invalid { box-shadow: inset 0 0 0 1px var(--error-color); }
    .checks label { display: flex; align-items: center; font-size: 14px; padding: 4px 0; color: var(--primary-text-color); }
    .banner {
        border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; font-size: 13px;
        color: var(--error-color); background: color-mix(in srgb, var(--error-color) 12%, transparent);
    }
    .banner.info {
        color: var(--primary-text-color); background: color-mix(in srgb, var(--warning-color) 18%, transparent);
    }
    .ovr {
        display: flex; justify-content: space-between; align-items: center; gap: 10px;
        padding: 8px 0; border-top: 1px solid var(--divider-color); font-size: 13px;
    }
    .ovr:first-of-type { border-top: none; }
    .ovr { flex-wrap: wrap; }
    .ovr .ferr { flex-basis: 100%; margin-top: 0; }
    .ovr .val { display: flex; align-items: center; gap: 8px; justify-content: flex-end; }
    .ovr input { width: 96px; margin-top: 0; }
    .inh { color: var(--secondary-text-color); font-size: 12px; }
    .link { color: var(--primary-color); font-size: 12px; }
    .link.warn { color: var(--warning-color); }
    details { margin-top: 12px; }
    summary { cursor: pointer; font-size: 13px; color: var(--secondary-text-color); }
    .steps { display: flex; gap: 6px; margin-bottom: 10px; }
    .steps i { flex: 1; height: 3px; border-radius: 2px; background: var(--divider-color); }
    .steps i.on { background: var(--primary-color); }
    .btns { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .btns .end { display: flex; gap: 8px; margin-left: auto; }
    .btn { padding: 8px 16px; border-radius: 18px; font-size: 13px; }
    .primary { background: var(--primary-color); color: var(--text-primary-color, #fff); }
    .ghost { color: var(--primary-color); }
    .danger { color: var(--error-color); }
    .danger.solid { background: var(--error-color); color: var(--text-primary-color, #fff); }
    .confirm {
        border-radius: 8px; padding: 10px; margin-bottom: 10px; font-size: 13px;
        background: color-mix(in srgb, var(--error-color) 10%, transparent);
    }
    .rates { margin-top: 8px; }
    .rates a { color: var(--primary-color); }
`;
