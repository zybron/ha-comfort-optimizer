import { css } from 'lit';

/** Theme variables only, so that light and dark themes both work. */
export const cardStyles = css`
    :host { display: block; }
    * { box-sizing: border-box; }
    .card {
        background: var(--ha-card-background, var(--card-background-color, #fff));
        border-radius: var(--ha-card-border-radius, 12px);
        box-shadow: var(--ha-card-box-shadow, none);
        border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color));
        color: var(--primary-text-color);
        padding: 14px;
        position: relative;
    }
    button {
        font: inherit; color: inherit; background: none; border: none; padding: 0; cursor: pointer;
    }
    button:disabled { cursor: default; opacity: 0.5; }
    button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    .hrow { display: flex; align-items: center; gap: 10px; }
    .ttl { font-size: 16px; font-weight: 500; flex: 1; }
    .ib {
        width: 30px; height: 30px; border-radius: 50%; display: flex; align-items: center;
        justify-content: center; color: var(--secondary-text-color);
    }
    .ib:hover:not(:disabled) { background: var(--secondary-background-color); }
    .chip {
        font-size: 11px; padding: 3px 9px; border-radius: 10px; font-weight: 500;
        color: var(--warning-color);
        background: color-mix(in srgb, var(--warning-color) 18%, transparent);
    }
    .muted { color: var(--secondary-text-color); font-size: 12px; }
    .empty { margin-top: 8px; }
    .big { font-size: 40px; font-weight: 300; line-height: 1; }
    .bar {
        position: relative; height: 10px; border-radius: 5px; margin: 16px 0 6px;
        background: var(--divider-color);
    }
    .band {
        position: absolute; top: 0; bottom: 0; border-radius: 5px; opacity: 0.85;
        background: linear-gradient(90deg, var(--info-color, #3d7bd9), var(--success-color, #36a372) 50%, var(--warning-color, #e08a3c));
    }
    .mark {
        position: absolute; top: -5px; width: 4px; height: 20px; border-radius: 2px;
        background: var(--primary-text-color); transform: translateX(-2px);
    }
    .scale { display: flex; justify-content: space-between; font-size: 11px; color: var(--secondary-text-color); }
    .reason { margin-top: 10px; font-size: 13px; }
    .sect {
        font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em;
        color: var(--secondary-text-color); margin-top: 14px;
    }
    .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 8px; }
    .cell {
        background: var(--secondary-background-color); border-radius: 10px; padding: 8px 10px;
        text-align: left; display: block; width: 100%;
    }
    .cell .k { font-size: 11px; color: var(--secondary-text-color); display: flex; align-items: center; gap: 4px; }
    .cell .v { font-size: 15px; margin-top: 2px; display: flex; justify-content: space-between; align-items: center; }
    .overridden { width: 6px; height: 6px; border-radius: 50%; background: var(--primary-color); display: inline-block; }
    .stepper { display: inline-flex; gap: 4px; }
    .stepper button {
        width: 24px; height: 24px; border-radius: 50%; line-height: 1; font-size: 16px;
        color: var(--primary-color);
    }
    .stepper button:hover:not(:disabled) { background: var(--divider-color); }
    .stepper.pending { opacity: 0.6; }
    .spark { height: 60px; margin-top: 8px; display: block; }
    .spark .shade { fill: var(--warning-color); fill-opacity: 0.15; }
    .spark .tband { fill: var(--success-color); fill-opacity: 0.2; stroke: none; }
    .spark .line { fill: none; stroke: var(--primary-text-color); stroke-width: 2; }
    .spark .now { fill: var(--primary-text-color); }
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
    .stat { display: flex; gap: 8px; margin-top: 12px; }
    .stat > div { flex: 1; background: var(--secondary-background-color); border-radius: 10px; padding: 8px 10px; min-width: 0; }
    .stat .n { font-size: 18px; }
    .good { color: var(--success-color); }
    .nrow {
        display: flex; justify-content: space-between; align-items: center; padding: 8px 0;
        border-top: 1px solid var(--divider-color); font-size: 13px;
    }
    .nrow:first-of-type { border-top: none; }
    .error { margin-top: 8px; font-size: 12px; color: var(--error-color); }
    .stale { margin-top: 8px; }
    .message { padding: 8px 0; color: var(--secondary-text-color); font-size: 14px; }
    .menu {
        position: absolute; right: 14px; top: 46px; z-index: 2; min-width: 180px; padding: 4px 0;
        background: var(--card-background-color, #fff); border-radius: 8px;
        border: 1px solid var(--divider-color); box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
    }
    .menu button { display: block; width: 100%; text-align: left; padding: 10px 14px; font-size: 14px; }
    .menu button:hover { background: var(--secondary-background-color); }
    .add {
        width: 100%; border: 1px dashed var(--divider-color); border-radius: 12px; padding: 16px;
        text-align: center; color: var(--primary-color); font-size: 14px;
    }
`;
