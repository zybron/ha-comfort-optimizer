/** Register an element once (the bundle may be loaded twice). */
export function define(tag: string, element: CustomElementConstructor): void {
    if (!customElements.get(tag)) {
        customElements.define(tag, element);
    }
}
