/**
 * Getting Home Assistant's own `ha-entity-picker` into the sheets (the way
 * Lock Code Manager does it).
 *
 * HA loads its form elements lazily, and an element HA has not registered is
 * not an error: the tag just renders as nothing. The entity picker is the one
 * HA element the bundle uses, because searching every entity cannot be
 * replaced by hand; everything else is the bundle's own. Callers must render
 * a plain input when this returns false.
 */

/** The part of HA's `loadCardHelpers()` result used here. */
export interface CardHelpers {
    createCardElement: (config: { entities: string[]; type: string }) => HTMLElement & {
        constructor: { getConfigElement?: () => Promise<unknown> };
    };
    createRowElement: (config: { entity: string }) => HTMLElement;
}

declare global {
    interface Window {
        loadCardHelpers?: () => Promise<CardHelpers>;
    }
}

export const ENTITY_PICKER = 'ha-entity-picker';

/**
 * Make `ha-entity-picker` register by asking for the entities card's config
 * element, which uses the picker. Returns whether the picker is registered.
 * Idempotent; a failure only leaves the picker unregistered.
 */
export async function ensureEntityPickerLoaded(): Promise<boolean> {
    if (customElements.get(ENTITY_PICKER)) {
        return true;
    }
    const loadHelpers = window.loadCardHelpers;
    if (!loadHelpers) {
        return false;
    }
    try {
        const helpers = await loadHelpers();
        const card = helpers.createCardElement({ entities: [], type: 'entities' });
        await card.constructor.getConfigElement?.();
    } catch (err) {
        console.warn('comfort_optimizer: could not load ha-entity-picker', err);
    }
    return Boolean(customElements.get(ENTITY_PICKER));
}
