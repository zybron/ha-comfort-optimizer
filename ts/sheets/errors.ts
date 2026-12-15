import { DOMAIN } from '../api';
import { HomeAssistant } from '../types';

/**
 * Server errors in the dialogs' own words. The websocket commands answer
 * with the dialogs' error keys as `translation_key` (websocket.py), so the
 * text comes from the integration's translations: the home dialog's
 * (`options.error`), the zone dialog's (`config_subentries.zone.error`), then
 * the exceptions (`not_loaded` and other command errors).
 */

const CATEGORIES = ['options', 'config_subentries', 'exceptions'];
const PREFIX = `component.${DOMAIN}`;

const cache = new Map<string, Promise<Record<string, string>>>();

function loadTranslations(hass: HomeAssistant): Promise<Record<string, string>> {
    const language = hass.language || 'en';
    let loaded = cache.get(language);
    if (!loaded) {
        loaded = Promise.all(
            CATEGORIES.map((category) =>
                hass.callWS<{ resources: Record<string, string> }>({
                    type: 'frontend/get_translations',
                    language,
                    category,
                    integration: [DOMAIN]
                })
            )
        ).then(
            (answers) => Object.assign({}, ...answers.map((a) => a?.resources ?? {})),
            () => {
                // Try again next time; this time the key is shown instead.
                cache.delete(language);
                return {};
            }
        );
        cache.set(language, loaded);
    }
    return loaded;
}

/** The error key of a failed command (its translation key). */
export function errorKey(err: unknown): string {
    if (typeof err !== 'object' || err === null) {
        return '';
    }
    const e = err as { translation_key?: unknown; code?: unknown; message?: unknown };
    if (typeof e.translation_key === 'string') {
        return e.translation_key;
    }
    return typeof e.code === 'string' && e.code === 'not_loaded' ? e.code : '';
}

/**
 * The field a value error belongs to: the backend names it in the
 * `field` placeholder of `invalid_value` (a value its dialog would refuse).
 */
export function errorField(err: unknown): string | undefined {
    if (errorKey(err) !== 'invalid_value') {
        return undefined;
    }
    const field = placeholders(err).field;
    return typeof field === 'string' && field !== '' ? field : undefined;
}

export function isNotLoaded(err: unknown): boolean {
    return errorKey(err) === 'not_loaded';
}

function placeholders(err: unknown): Record<string, string> {
    const p = (err as { translation_placeholders?: unknown } | null)?.translation_placeholders;
    return typeof p === 'object' && p !== null ? (p as Record<string, string>) : {};
}

function fill(text: string, values: Record<string, string>): string {
    return text.replace(/\{(\w+)\}/g, (all, name: string) => values[name] ?? all);
}

/**
 * The message of a failed command, in the wording of the dialog of `scope`;
 * `extra` fills placeholders the dialog fills itself (such as min_gap_max).
 */
export async function errorMessage(
    hass: HomeAssistant,
    err: unknown,
    scope: 'home' | 'zone',
    extra: Record<string, string> = {}
): Promise<string> {
    const key = errorKey(err);
    const message = (err as { message?: unknown } | null)?.message;
    if (key === '') {
        return typeof message === 'string' && message !== '' ? message : 'The change could not be saved';
    }
    const texts = await loadTranslations(hass);
    const dialog = scope === 'zone' ? 'config_subentries.zone.error' : 'options.error';
    const text =
        texts[`${PREFIX}.${dialog}.${key}`] ??
        texts[`${PREFIX}.exceptions.${key}.message`] ??
        texts[`${PREFIX}.options.error.${key}`];
    return text === undefined
        ? `The change could not be saved (${key})`
        : fill(text, { ...extra, ...placeholders(err) });
}
