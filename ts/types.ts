/** Shapes of the `comfort_optimizer/*` websocket commands (see websocket.py). */

export type EntityMap = Record<string, string>;

export interface ComfortValues {
    [key: string]: number | string | boolean | null;
}

export interface ZoneInfo {
    zone_id: string;
    title: string;
    /** The stored zone config; without the private keys for non-admins. */
    data: Record<string, unknown>;
    /** The comfort settings in force (home values with the zone's overrides). */
    effective: ComfortValues;
    device_id: string | null;
    entities: EntityMap;
}

export interface HomeInfo {
    entry_id: string;
    title: string;
    unit: string;
    /** The stored home options; without the private keys for non-admins. */
    home: Record<string, unknown>;
    home_device_id: string | null;
    home_entities: EntityMap;
    zones: ZoneInfo[];
    /** A new zone's settings (validation.zone_defaults, without overrides). */
    zone_defaults: Record<string, unknown>;
    /** Every key of a stored zone but its overrides (validation.ZONE_KEYS). */
    zone_keys: string[];
    /** The least min gap a zone refuses, in the home's unit (below it is allowed). */
    min_gap_limit: number;
}

/** A home whose settings failed to load: it has no home or zones. */
export interface FailedEntry {
    entry_id: string;
    title: string;
    error: string;
}

export type EntryInfo = HomeInfo | FailedEntry;

export interface GetResponse {
    entries: EntryInfo[];
}

export function isHome(entry: EntryInfo): entry is HomeInfo {
    return !('error' in entry) && Array.isArray((entry as HomeInfo).zones);
}

export interface ComfortOptimizerStrategyConfig {
    type?: string;
}

export interface EntityState {
    state: string;
    attributes: Record<string, unknown>;
}

export interface HomeAssistant {
    language?: string;
    user?: { is_admin?: boolean };
    /** Services by domain (the sheets offer the notify services). */
    services?: Record<string, Record<string, unknown> | undefined>;
    states?: Record<string, EntityState | undefined>;
    callWS<T>(msg: Record<string, unknown>): Promise<T>;
    callService?(
        domain: string,
        service: string,
        data?: Record<string, unknown>
    ): Promise<unknown>;
}

/**
 * Events the cards fire (bubbling, composed) for the edit sheets of Task 11:
 * the pencil (and the Sleep / Away cells, with `section` "comfort") of a home
 * card (`zone_id` null) or a zone card, and the add-zone tile.
 */
export const EVENT_EDIT = 'comfort-optimizer-edit';
export const EVENT_ADD_ZONE = 'comfort-optimizer-add-zone';

/**
 * Dispatched on `window` (after a save) to make the cards fetch their data
 * again; without an `entry_id` every card refetches.
 */
export const EVENT_REFRESH = 'comfort-optimizer-refresh';

export interface RefreshEventDetail {
    entry_id?: string;
}

export interface EditEventDetail {
    entry_id: string;
    zone_id: string | null;
    /** The part of the sheet to scroll to. */
    section?: 'comfort';
}

export interface AddZoneEventDetail {
    entry_id: string;
}
