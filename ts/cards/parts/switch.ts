import { html } from 'lit';

/** A styled button with role=switch (no HA element involved). */
export function renderSwitch(options: {
    label: string;
    on: boolean;
    disabled: boolean;
    onToggle(): void;
}) {
    return html`
        <button
            type="button"
            role="switch"
            class="switch ${options.on ? 'on' : ''}"
            aria-label=${options.label}
            aria-checked=${options.on ? 'true' : 'false'}
            ?disabled=${options.disabled}
            @click=${options.onToggle}
        ><span class="knob"></span></button>
    `;
}
