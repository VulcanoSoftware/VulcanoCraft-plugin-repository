import i18n from './i18n.js';

// Look and feel per account: the button and panel, and keeping both this
// browser and the account up to date. The values are checked by the server
// (PREFERENCE_CHOICES in webserver.py); css/appearance.css does the styling.
const { CACHE_KEY, FONTS, apply, readCache } = window.AppearanceCore;

const DEFAULTS = {
    theme: 'vulcano', accent: 'theme', font: 'default', font_size: 100,
    density: 'comfortable', corners: 'round', animations: true,
    admin_plugins_sort: 'name_asc', admin_plugins_per_page: 20
};
// The panel only resets what it shows.
const PANEL_KEYS = ['theme', 'accent', 'font', 'font_size', 'density', 'corners', 'animations'];

// name: own name, same in every language. Others are translated.
const THEMES = [
    { id: 'vulcano', name: 'Vulcano' }, { id: 'light' }, { id: 'ocean' }, { id: 'forest' },
    { id: 'midnight' }, { id: 'nether', name: 'Nether' }, { id: 'end', name: 'The End' }, { id: 'contrast' }
];
const ACCENTS = ['theme', 'blue', 'purple', 'pink', 'red', 'orange', 'green', 'teal'];
const FONT_MIN = 80;
const FONT_MAX = 140;
const FONT_STEP = 5;
const SAVE_DELAY = 500;

const PALETTE_ICON = '<svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><path d="M12 3a9 9 0 0 0 0 18c.83 0 1.5-.67 1.5-1.5 0-.39-.15-.74-.39-1.01a1.49 1.49 0 0 1 1.11-2.49H16a5 5 0 0 0 5-5c0-4.42-4.03-8-9-8Zm-5.5 9a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Zm3-4a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Zm5 0a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Zm3 4a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3Z"/></svg>';

class Appearance {
    constructor() {
        const cache = readCache();
        // The account's id, not its name: a name can be registered again.
        this.user = cache ? cache.user || null : null;
        this.prefs = { ...DEFAULTS, ...(cache ? cache.prefs : {}) };
        // Choices the server has not confirmed yet. Kept in the cache as well,
        // so the next page saves whatever this one could not.
        this.pending = this.user ? { ...cache.unsaved } : {};
        // The account has no preferences yet and saving the first ones failed.
        this.adoptLater = false;
        // Something was chosen during that failed attempt: try once more.
        this.adoptAgain = false;
        this.saveTimer = null;
        this.saving = null;
        this.syncId = 0;

        this._buildPanel();
        this._syncControls();
        this.ready = this.sync();
        // Logging in or out without a page load (admin page).
        document.addEventListener('auth-changed', () => { this.ready = this.sync(); });
        // Leaving within the save delay: do not wait for the next page.
        window.addEventListener('pagehide', () => this._flush());
        i18n.init().then(() => i18n.applyTranslations());
    }

    get(key) {
        return this.prefs[key];
    }

    /** Fetch the account's preferences; they win over what this browser remembers. */
    async sync() {
        const id = ++this.syncId;
        this.syncing = true;
        try {
            await this._loadFromAccount(id);
        } finally {
            if (id === this.syncId) {
                this.syncing = false;
                if (this.user && (!this.adoptLater || this.adoptAgain) && Object.keys(this.pending).length) this._scheduleSave();
            }
        }
    }

    async _loadFromAccount(id) {
        let status;
        try {
            await this.saving;
            const response = await fetch('/auth-status');
            if (!response.ok) return;
            status = await response.json();
        } catch (error) {
            console.error('Failed to load preferences:', error);
            return;
        }
        if (id !== this.syncId) return;

        this.adoptLater = this.adoptAgain = false;
        const previousUser = this.user;
        this.user = status.logged_in ? status.account_id : null;
        // Unsaved choices belong to whoever made them, visitor or account.
        if (previousUser !== this.user) this.pending = {};
        if (status.logged_in && status.preferences) {
            // Choices that were not saved yet are newer.
            this.prefs = { ...DEFAULTS, ...status.preferences, ...this.pending };
        } else if (status.logged_in && (previousUser === null || previousUser === this.user)) {
            // Nothing saved yet: take along what was chosen in this browser.
            const chosen = Object.fromEntries(Object.entries(this.prefs)
                .filter(([key, value]) => key in DEFAULTS && value !== DEFAULTS[key]));
            const before = JSON.stringify(this.pending);
            const result = Object.keys(chosen).length ? await this._send(chosen, true) : 'saved';
            if (id !== this.syncId) return;
            // Another device saved something first; that wins.
            if (result === 'conflict') return this._loadFromAccount(id);
            if (result === 'saved') this._confirm(chosen);
            else {
                this.adoptLater = true;
                this.adoptAgain = JSON.stringify(this.pending) !== before;
            }
        } else if (previousUser !== this.user) {
            // Someone else's look must not stay behind on a shared browser.
            this.prefs = { ...DEFAULTS, ...this.pending };
        }
        if (!this.user) this.pending = {};
        this._applyAndCache();
        this._syncControls();
        this._showStatus(this.adoptLater ? 'save_failed' : undefined);
    }

    set(changes) {
        Object.assign(this.prefs, changes);
        Object.assign(this.pending, changes);
        this._applyAndCache();
        this._syncControls();
        this._scheduleSave();
    }

    _applyAndCache() {
        const hadAnimations = document.documentElement.dataset.animations !== 'off';
        apply(this.prefs);
        if (hadAnimations !== this.prefs.animations) {
            document.dispatchEvent(new CustomEvent('animations-changed'));
        }
        this._cache();
    }

    _cache() {
        try {
            localStorage.setItem(CACHE_KEY, JSON.stringify({
                user: this.user, prefs: this.prefs, unsaved: this.pending
            }));
        } catch (error) {
            // Storage blocked: the account still remembers it.
        }
    }

    _scheduleSave() {
        clearTimeout(this.saveTimer);
        this.saveTimer = setTimeout(() => this._flush(), SAVE_DELAY);
    }

    /** Send everything that is not saved yet, one request at a time. */
    _flush() {
        clearTimeout(this.saveTimer);
        // Both continue with what is pending when they are done.
        if (this.syncing || this.saving) return;
        if (!this.user || !Object.keys(this.pending).length) return;
        if (this.adoptLater) {
            this.ready = this.sync();
            return;
        }
        const user = this.user;
        const changes = { ...this.pending };
        this._showStatus('saving');

        this.saving = this._send(changes).then(result => {
            this.saving = null;
            if (user !== this.user) return;
            if (result === 'conflict') {
                // Someone else is logged in by now: this choice is not theirs.
                this.pending = {};
                if (!this.syncing) this.ready = this.sync();
                return;
            }
            // Chosen while this request was running.
            const hasNewer = Object.entries(this.pending).some(([key, value]) => changes[key] !== value);
            if (result === 'saved') {
                this._confirm(changes);
                this._cache();
                this._showStatus();
            } else {
                // Without a newer choice this waits for the next change or page.
                this._showStatus('save_failed');
            }
            if (hasNewer) this._scheduleSave();
        });
    }

    /** These values are on the account now, unless chosen differently since. */
    _confirm(saved) {
        for (const [key, value] of Object.entries(saved)) {
            if (this.pending[key] === value) delete this.pending[key];
        }
    }

    /** Save for this.user only. Resolves to 'saved', 'conflict' or 'failed'. */
    async _send(preferences, onlyIfEmpty = false) {
        try {
            const response = await fetch('/api/user/preferences', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ account_id: this.user, only_if_empty: onlyIfEmpty, preferences }),
                keepalive: true
            });
            // 401: logged out in another tab.
            if (response.status === 409 || response.status === 401) return 'conflict';
            if (!response.ok) throw new Error(`status ${response.status}`);
            return 'saved';
        } catch (error) {
            console.error('Failed to save preferences:', error);
            return 'failed';
        }
    }

    _showStatus(state = this.user ? 'saved_account' : 'saved_device') {
        const key = `appearance.${state}`;
        this.status.dataset.i18n = key;
        this.status.classList.toggle('ap-status-error', state === 'save_failed');
        i18n.init().then(() => {
            if (this.status.dataset.i18n === key) this.status.textContent = i18n.t(key);
        });
    }

    _buildPanel() {
        const label = key => `<span data-i18n="appearance.${key}"></span>`;
        const radios = (name, options) => options.map(({ value, className = '', body, title = '' }) => `
            <label class="ap-option ${className}" ${title ? `data-i18n-title="${title}"` : ''}>
                <input type="radio" name="ap-${name}" value="${value}">${body}
            </label>`).join('');

        const themes = radios('theme', THEMES.map(({ id, name }) => ({
            value: id,
            className: 'ap-theme',
            body: `<span class="ap-swatch" data-swatch="${id}" aria-hidden="true"><i></i></span>${name ? `<span>${name}</span>` : label(`theme_${id}`)}`
        })));
        const accents = radios('accent', ACCENTS.map(id => ({
            value: id,
            className: 'ap-accent',
            title: `appearance.accent_${id}`,
            body: `<span class="ap-dot" data-dot="${id}" aria-hidden="true"></span><span class="visually-hidden ap-hidden" data-i18n="appearance.accent_${id}"></span>`
        })));
        const fonts = Object.entries(FONTS).map(([id, font]) => `<option value="${id}">${font.family}</option>`).join('');

        const holder = document.createElement('div');
        holder.innerHTML = `
            <button type="button" class="ap-open" aria-controls="appearancePanel" aria-expanded="false">
                ${PALETTE_ICON}${label('open')}
            </button>
            <section class="ap-panel" id="appearancePanel" role="dialog" aria-labelledby="appearanceTitle" hidden>
                <header class="ap-head">
                    <h2 id="appearanceTitle" data-i18n="appearance.title"></h2>
                    <button type="button" class="ap-close" data-i18n-title="common.close">&times;</button>
                </header>
                <div class="ap-body">
                    <fieldset><legend>${label('theme')}</legend><div class="ap-themes">${themes}</div></fieldset>
                    <fieldset><legend>${label('accent')}</legend><div class="ap-accents">${accents}</div></fieldset>
                    <div class="ap-field">
                        <label for="apFont">${label('font')}</label>
                        <select id="apFont"><option value="default" data-i18n="appearance.font_default"></option>${fonts}</select>
                    </div>
                    <div class="ap-field">
                        <label for="apFontSize">${label('font_size')} <output for="apFontSize"></output></label>
                        <div class="ap-size">
                            <span aria-hidden="true">A</span>
                            <input type="range" id="apFontSize" min="${FONT_MIN}" max="${FONT_MAX}" step="${FONT_STEP}">
                            <span class="ap-size-large" aria-hidden="true">A</span>
                        </div>
                    </div>
                    <fieldset><legend>${label('density')}</legend><div class="ap-segment">${radios('density', [
                        { value: 'comfortable', body: label('density_comfortable') },
                        { value: 'compact', body: label('density_compact') }])}</div></fieldset>
                    <fieldset><legend>${label('corners')}</legend><div class="ap-segment">${radios('corners', [
                        { value: 'round', body: label('corners_round') },
                        { value: 'square', body: label('corners_square') }])}</div></fieldset>
                    <label class="ap-check"><input type="checkbox" id="apAnimations"> ${label('animations')}</label>
                </div>
                <footer class="ap-foot">
                    <span class="ap-status" role="status"></span>
                    <button type="button" class="ap-reset" data-i18n="appearance.reset"></button>
                </footer>
            </section>`;
        this.openButton = holder.querySelector('.ap-open');
        this.panel = holder.querySelector('.ap-panel');
        this.status = holder.querySelector('.ap-status');
        document.body.append(...holder.children);

        this.openButton.addEventListener('click', () => this._toggle(this.panel.hidden));
        this.panel.querySelector('.ap-close').addEventListener('click', () => this._toggle(false));
        this.panel.addEventListener('keydown', e => { if (e.key === 'Escape') this._toggle(false); });
        this.panel.querySelector('.ap-reset').addEventListener('click', () =>
            this.set(Object.fromEntries(PANEL_KEYS.map(key => [key, DEFAULTS[key]]))));

        this.panel.addEventListener('change', ({ target }) => {
            if (target.type === 'radio') this.set({ [target.name.slice(3)]: target.value });
            else if (target.id === 'apFont') this.set({ font: target.value });
            else if (target.id === 'apFontSize') this.set({ font_size: Number(target.value) });
            else if (target.id === 'apAnimations') this.set({ animations: target.checked });
        });
        // While dragging only show the number: resizing the page under the
        // slider would move it away from the pointer.
        this.panel.querySelector('#apFontSize').addEventListener('input', ({ target }) => {
            this.panel.querySelector('output').textContent = `${target.value}%`;
        });
    }

    _toggle(open) {
        this.panel.hidden = !open;
        this.openButton.setAttribute('aria-expanded', String(open));
        if (open) this.panel.querySelector('input:checked').focus({ preventScroll: true });
        else this.openButton.focus({ preventScroll: true });
    }

    _syncControls() {
        for (const name of ['theme', 'accent', 'density', 'corners']) {
            const input = this.panel.querySelector(`[name="ap-${name}"][value="${this.prefs[name]}"]`);
            if (input) input.checked = true;
        }
        this.panel.querySelector('#apFont').value = this.prefs.font;
        this.panel.querySelector('#apFontSize').value = this.prefs.font_size;
        this.panel.querySelector('output').textContent = `${this.prefs.font_size}%`;
        this.panel.querySelector('#apAnimations').checked = this.prefs.animations;
    }
}

const appearance = new Appearance();
export default appearance;
