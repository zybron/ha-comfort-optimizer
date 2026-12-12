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

export interface HomeAssistant {
    user?: { is_admin?: boolean };
    callWS<T>(msg: Record<string, unknown>): Promise<T>;
}
