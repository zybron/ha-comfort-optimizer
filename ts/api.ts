import { GetResponse, HomeAssistant } from './types';

export const DOMAIN = 'comfort_optimizer';

/** The homes, their zones and entity ids. Any user may call it. */
export function getHomes(hass: HomeAssistant, entryId?: string): Promise<GetResponse> {
    return hass.callWS<GetResponse>({
        type: `${DOMAIN}/get`,
        ...(entryId === undefined ? {} : { entry_id: entryId })
    });
}

/**
 * Change the home's values. Comfort values are applied live; anything else is
 * stored and reloads the home, which answers `not_loaded` while it reloads.
 */
export function updateHome(
    hass: HomeAssistant,
    entryId: string,
    values: Record<string, unknown>
): Promise<unknown> {
    return hass.callWS({ type: `${DOMAIN}/update_home`, entry_id: entryId, values });
}

export function addZone(
    hass: HomeAssistant,
    entryId: string,
    data: Record<string, unknown>
): Promise<unknown> {
    return hass.callWS({ type: `${DOMAIN}/add_zone`, entry_id: entryId, data });
}

export function updateZone(
    hass: HomeAssistant,
    entryId: string,
    zoneId: string,
    data: Record<string, unknown>
): Promise<unknown> {
    return hass.callWS({
        type: `${DOMAIN}/update_zone`,
        entry_id: entryId,
        zone_id: zoneId,
        data
    });
}

export function removeZone(
    hass: HomeAssistant,
    entryId: string,
    zoneId: string
): Promise<unknown> {
    return hass.callWS({ type: `${DOMAIN}/remove_zone`, entry_id: entryId, zone_id: zoneId });
}
