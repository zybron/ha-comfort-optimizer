import { LitElement, html } from 'lit';

/** A card that only shows its title; Tasks 10 and 11 replace these. */
function placeholder(title: string): typeof LitElement {
    return class extends LitElement {
        setConfig(_config: unknown): void {}

        getCardSize(): number {
            return 1;
        }

        render() {
            return html`<ha-card header=${title}></ha-card>`;
        }
    };
}

export const CARDS = [
    { tag: 'comfort-optimizer-home-card', name: 'Comfort Optimizer home', element: placeholder('Home') },
    { tag: 'comfort-optimizer-zone-card', name: 'Comfort Optimizer zone', element: placeholder('Zone') },
    {
        tag: 'comfort-optimizer-add-zone-card',
        name: 'Comfort Optimizer add zone',
        element: placeholder('Add zone')
    }
];
