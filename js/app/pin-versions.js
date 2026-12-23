// Grouping, searching, filtering and sorting of the versions in the pin version modal.
// No DOM in here, so it can be tested without a browser.

const PRE_RELEASE_RE = /(?:^|[^a-z])(?:alpha|beta|snapshot|pre|pre-?release|preview|rc|dev|nightly|canary|experimental|unstable|eap)(?![a-z])/i;

export const DEFAULT_PIN_FILTERS = Object.freeze({ search: '', gameVersion: '', release: '', sort: 'version_desc' });

function parseVersionParts(version) {
    return String(version).trim().replace(/^v(?=\d)/i, '').split(/[-+._\s]+/)
        .flatMap(part => /^(\d*)(.*)$/.exec(part).slice(1)) // 10b is the number 10 followed by b
        .filter(Boolean)
        .map(part => (/^\d+$/.test(part) ? Number(part) : part));
}

/** Positive when v1 is newer. A number beats a word, so 1.0 is newer than 1.0-beta. */
export function compareVersions(v1, v2) {
    const p1 = parseVersionParts(v1);
    const p2 = parseVersionParts(v2);
    const len = Math.max(p1.length, p2.length);
    for (let i = 0; i < len; i++) {
        const a = p1[i] ?? 0;
        const b = p2[i] ?? 0;
        if (typeof a === 'number' && typeof b === 'number') {
            if (a !== b) return a - b;
        } else if (typeof a !== typeof b) {
            return typeof a === 'number' ? 1 : -1;
        } else {
            const cmp = a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' });
            if (cmp !== 0) return cmp;
        }
    }
    return 0;
}

export function isPreRelease(version) {
    return PRE_RELEASE_RE.test(String(version));
}

/** ["2.4.1 (1.21)", "2.4.1 (1.20)"] becomes one group with the game versions, newest first. */
export function groupVersions(versions) {
    const map = new Map();
    (versions || []).forEach(item => {
        const str = String(item).trim();
        if (!str) return;
        const match = /^(.+?)\s*\((.+?)\)$/.exec(str);
        const pluginVersion = match ? match[1].trim() : str;
        const gameVersion = match ? match[2].trim() : '';
        if (!map.has(pluginVersion)) {
            map.set(pluginVersion, { pluginVersion, gameVersions: [], preRelease: isPreRelease(pluginVersion) });
        }
        const group = map.get(pluginVersion);
        if (gameVersion && !group.gameVersions.includes(gameVersion)) group.gameVersions.push(gameVersion);
    });
    const groups = [...map.values()];
    groups.forEach(group => group.gameVersions.sort((a, b) => compareVersions(b, a)));
    return groups.sort((a, b) => compareVersions(b.pluginVersion, a.pluginVersion));
}

export function listGameVersions(groups) {
    return [...new Set(groups.flatMap(group => group.gameVersions))].sort((a, b) => compareVersions(b, a));
}

function compareNewestGameVersion(a, b) {
    const [gameA] = a.gameVersions;
    const [gameB] = b.gameVersions;
    // Versions without a known game version always go last.
    if (!gameA || !gameB) return Number(!gameA) - Number(!gameB);
    return compareVersions(gameB, gameA);
}

// Groups arrive newest first and sort() is stable, so that is also the order within ties.
const SORTERS = {
    version_desc: () => 0,
    version_asc: (a, b) => compareVersions(a.pluginVersion, b.pluginVersion),
    game_desc: compareNewestGameVersion,
    game_count_desc: (a, b) => b.gameVersions.length - a.gameVersions.length
};

/** Every word has to occur in the plugin version or in one of its game versions. */
export function filterAndSortGroups(groups, filters) {
    const { search, gameVersion, release, sort } = { ...DEFAULT_PIN_FILTERS, ...filters };
    const words = search.toLowerCase().split(/[\s(),]+/).filter(Boolean);
    return groups.filter(group => {
        if (gameVersion && !group.gameVersions.includes(gameVersion)) return false;
        if (release && group.preRelease !== (release === 'pre')) return false;
        const haystack = [group.pluginVersion, ...group.gameVersions].map(v => v.toLowerCase());
        return words.every(word => haystack.some(v => v.includes(word)));
    }).sort(SORTERS[sort] || SORTERS.version_desc);
}
