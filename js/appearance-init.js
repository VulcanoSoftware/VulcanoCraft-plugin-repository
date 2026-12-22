// Loaded in <head>, before the page is drawn: applies the last known look from
// this browser so the page never flashes the default theme first. The account
// stays the source of truth; js/app/appearance.js syncs with it afterwards.
(function () {
    const CACHE_KEY = 'appearance';
    // Keep the versions pinned: the font files behind them never change.
    const FONTS = {
        'inter': { family: 'Inter', pkg: 'inter@5.3.2' },
        'poppins': { family: 'Poppins', pkg: 'poppins@5.3.1' },
        'nunito': { family: 'Nunito', pkg: 'nunito@5.3.1' },
        'roboto-slab': { family: 'Roboto Slab', pkg: 'roboto-slab@5.3.1' },
        'atkinson': { family: 'Atkinson Hyperlegible', pkg: 'atkinson-hyperlegible@5.3.1' },
        'opendyslexic': { family: 'OpenDyslexic', pkg: 'opendyslexic@5.3.1' },
        'jetbrains-mono': { family: 'JetBrains Mono', pkg: 'jetbrains-mono@5.3.1' },
        'pixelify': { family: 'Pixelify Sans', pkg: 'pixelify-sans@5.3.1' }
    };
    const DARK_THEMES = ['midnight', 'nether', 'end', 'contrast'];

    function loadFont(id) {
        const font = FONTS[id];
        if (!font || document.querySelector(`link[data-font="${id}"]`)) return;
        for (const weight of [400, 700]) {
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.href = `https://cdn.jsdelivr.net/npm/@fontsource/${font.pkg}/${weight}.css`;
            link.dataset.font = id;
            document.head.appendChild(link);
        }
    }

    function apply(prefs) {
        const root = document.documentElement;
        const set = (name, value, isDefault) => {
            if (value === undefined || value === isDefault) root.removeAttribute(name);
            else root.setAttribute(name, value);
        };
        set('data-theme', prefs.theme, 'vulcano');
        set('data-accent', prefs.accent, 'theme');
        set('data-density', prefs.density, 'comfortable');
        set('data-corners', prefs.corners, 'round');
        set('data-animations', prefs.animations === false ? 'off' : undefined);
        set('data-bs-theme', DARK_THEMES.includes(prefs.theme) ? 'dark' : undefined);

        const font = FONTS[prefs.font];
        if (font) {
            loadFont(prefs.font);
            root.setAttribute('data-font', prefs.font);
            root.style.setProperty('--ap-font', `"${font.family}"`);
        } else {
            root.removeAttribute('data-font');
            root.style.removeProperty('--ap-font');
        }
        const size = Number(prefs.font_size) || 100;
        root.style.fontSize = size === 100 ? '' : `${size}%`;
    }

    function readCache() {
        try {
            const cache = JSON.parse(localStorage.getItem(CACHE_KEY));
            return cache && typeof cache.prefs === 'object' && cache.prefs ? cache : null;
        } catch (e) {
            return null;
        }
    }

    window.AppearanceCore = { CACHE_KEY, FONTS, DARK_THEMES, apply, readCache };
    const cache = readCache();
    if (cache) apply(cache.prefs);
})();
