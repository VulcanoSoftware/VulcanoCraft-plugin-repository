import i18n from './i18n.js';
import { escapeHtml, safeUrl } from './escape.js';

class UI {
    constructor() {
        this.pluginsContainer = document.getElementById('pluginsContainer');
        this.categorySidebar = document.getElementById('categorySidebar');
        this.versionFilter = document.getElementById('versionFilter');
        this.loaderFilters = document.getElementById('loaderFilters');
        this.username = document.getElementById('username');
        this.authButtons = document.getElementById('authButtons');
        this.userButtons = document.getElementById('userButtons');
        this.adminBtn = document.getElementById('adminBtn');
        this.paginationContainer = document.getElementById('paginationContainer');
        this.paginationControls = document.getElementById('paginationControls');
        this.perPageSelect = document.getElementById('perPageSelect');
        this.resultsCounter = null;

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', () => {
                this.initHeaderButtonContrastListeners();
                this.updateHeaderButtonIconContrast();
            });
        } else {
            this.initHeaderButtonContrastListeners();
            this.updateHeaderButtonIconContrast();
        }
    }

    initHeaderButtonContrastListeners() {
        const buttons = document.querySelectorAll('#authButtons .btn, #userButtons .btn');
        buttons.forEach(btn => {
            ['mouseenter', 'mouseleave', 'focus', 'blur'].forEach(evt => {
                btn.addEventListener(evt, () => {
                    setTimeout(() => this.updateHeaderButtonIconContrast(), 10);
                });
            });
        });
        window.addEventListener('resize', () => this.updateHeaderButtonIconContrast());
    }

    updateHeaderButtonIconContrast() {
        const buttons = document.querySelectorAll('#authButtons .btn, #userButtons .btn');
        buttons.forEach(btn => {
            btn.classList.add('btn-icon-dark');
            btn.classList.remove('btn-icon-light');
        });
    }

    renderPlugins(plugins, authStatus, currentUser, activeCategory = '') {
        if (plugins.length === 0) {
            this.showEmptyMessage(i18n.t('common.no_plugins'));
            return;
        }

        const pluginsHtml = plugins.map(plugin => this._createPluginCard(plugin, authStatus, currentUser, activeCategory)).join('');
        this.pluginsContainer.innerHTML = pluginsHtml;
    }

    showEmptyMessage(message) {
        this.pluginsContainer.innerHTML = `
            <div class="col-12 text-center">
                <div class="alert alert-info d-flex align-items-center justify-content-center" role="alert">
                    <img src="images/add-icon.png" class="warning-icon me-2" alt="">
                    ${message}
                </div>
            </div>`;
    }

    _parseVersion(v) {
        if (!v) return [];
        const clean = String(v).replace(/^v/i, '').trim();
        return clean.split(/[-+.]/).map(p => {
            const n = parseInt(p, 10);
            return isNaN(n) ? p : n;
        });
    }

    _compareParsedVersions(p1, p2) {
        const len = Math.max(p1.length, p2.length);
        for (let i = 0; i < len; i++) {
            const a = p1[i] !== undefined ? p1[i] : 0;
            const b = p2[i] !== undefined ? p2[i] : 0;
            if (typeof a === 'number' && typeof b === 'number') {
                if (a > b) return 1;
                if (a < b) return -1;
            } else {
                const cmp = String(a).localeCompare(String(b));
                if (cmp > 0) return 1;
                if (cmp < 0) return -1;
            }
        }
        return 0;
    }

    // `plugin.versions` bevat enkel ondersteunde Minecraft-versies (bv. "1.20 1.21"),
    // terwijl een gepinde versie een pluginversie is, optioneel met Minecraft-versie
    // ("1.0.0 (1.21)"). Die twee mogen nooit met elkaar vergeleken worden: "1.21" is
    // numeriek groter dan "1.0.0", wat een valse "update beschikbaar" gaf. Er is dus
    // alleen een update als er een nieuwere Minecraft-versie is dan die van de pin.
    _extractPinnedGameVersion(pinned) {
        const match = String(pinned || '').match(/^.*?\s*\(([^)]+)\)\s*$/);
        return match ? match[1].trim() : null;
    }

    _isUpdateAvailable(latestGameVersion, pinned) {
        const pinnedGame = this._extractPinnedGameVersion(pinned);
        if (!latestGameVersion || !pinnedGame) return false;
        return this._compareParsedVersions(
            this._parseVersion(latestGameVersion),
            this._parseVersion(pinnedGame)
        ) > 0;
    }

    _getLatestVersion(versionsString) {
        if (!versionsString) return null;
        const versions = String(versionsString).split(/\s+/).filter(v => v.trim());
        if (versions.length === 0) return null;

        const sorted = versions.sort((a, b) =>
            this._compareParsedVersions(this._parseVersion(a), this._parseVersion(b))
        );
        return sorted[sorted.length - 1];
    }

    _renderPluginIcon(iconUrl, titleText) {
        const firstLetter = escapeHtml((titleText || 'P')[0].toUpperCase());
        return iconUrl
            ? `<img src="${escapeHtml(iconUrl)}" alt="${escapeHtml(titleText)} icon" class="plugin-icon me-3" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';"><div class="plugin-icon-letter me-3" style="display:none;">${firstLetter}</div>`
            : `<div class="plugin-icon-letter me-3">${firstLetter}</div>`;
    }

    _renderPinAndUpdateBadges(plugin) {
        let pinnedBadgeHtml = '';
        let updateWarningBadgeHtml = '';

        if (plugin.pinned_version) {
            pinnedBadgeHtml = `<span class="pinned-badge" title="${i18n.t('common.pinned')}"><i class="fas fa-thumbtack"></i> ${i18n.t('common.pinned')}: ${escapeHtml(plugin.pinned_version)}</span>`;

            const latestVersion = this._getLatestVersion(plugin.versions || '');
            if (latestVersion && this._isUpdateAvailable(latestVersion, plugin.pinned_version)) {
                updateWarningBadgeHtml = `<span class="update-available-badge update-badge-click" data-url="${escapeHtml(plugin.url)}" data-pinned="${escapeHtml(plugin.pinned_version)}" data-latest="${escapeHtml(latestVersion)}" title="${i18n.t('common.update_available')}"><i class="fas fa-arrow-alt-circle-up me-1"></i>${i18n.t('common.update_available')}</span>`;
            }
        }
        return { pinnedBadgeHtml, updateWarningBadgeHtml };
    }

    _renderPinButton(canPin, pluginUrl, pinnedVersion, categoryContext) {
        if (!canPin) return '';
        const pinBtnLabel = pinnedVersion ? i18n.t('common.change_pinned_version') : i18n.t('common.pin_version');
        const isPinnedClass = pinnedVersion ? 'is-pinned' : '';
        return `<button class="btn-pin ${isPinnedClass} pin-version-btn" data-url="${escapeHtml(pluginUrl)}" data-category="${escapeHtml(categoryContext)}" title="${pinBtnLabel}">
                <i class="fas fa-thumbtack"></i><span>${pinBtnLabel}</span>
               </button>`;
    }

    _renderCategoryBadge(plugin, activeCategory) {
        if (activeCategory || !plugin._categoryContext) return '';
        const icon = escapeHtml((this.categoryIcons && this.categoryIcons.get(plugin._categoryContext)) || 'images/server-icon.png');
        const name = escapeHtml(plugin._categoryContext);
        return `<span class="category-badge" title="${i18n.t('counter.category')}: ${name}">
                    <img src="${icon}" alt="" class="category-badge-icon" onerror="this.style.display='none'">
                    <span class="category-badge-text">${name}</span>
                </span>`;
    }

    _createPluginCard(plugin, authStatus, currentUser, activeCategory = '') {
        const { logged_in, role } = authStatus;
        const formattedVersions = this._formatVersions(plugin.versions || '');
        const formattedLoaders = this._formatLoaders(plugin.loaders);
        const formattedAuthors = this._formatAuthors(plugin.author);
        const domain = escapeHtml(this._getDomainFromUrl(plugin.url || ''));
        const ownerInfo = plugin.owner ? `<small class="text-muted ms-2">${i18n.t('common.by')} ${escapeHtml(plugin.owner)}</small>` : '';
        const canDelete = logged_in && (role === 'admin' || role === 'co-admin' || plugin.owner === currentUser);
        const canPin = logged_in && (role === 'admin' || role === 'co-admin' || plugin.owner === currentUser);
        const titleText = plugin.title || i18n.t('common.no_title');
        const iconHtml = this._renderPluginIcon(plugin.icon, titleText);
        const { pinnedBadgeHtml, updateWarningBadgeHtml } = this._renderPinAndUpdateBadges(plugin);
        const pinBtnHtml = this._renderPinButton(canPin, plugin.url, plugin.pinned_version, plugin._categoryContext);
        const categoryBadgeHtml = this._renderCategoryBadge(plugin, activeCategory);

        return `
            <div class="col-12 mb-4 plugin-card" style="animation: fadeIn 0.6s ease-out both;">
                <div class="card h-100 shadow-sm">
                    <div class="card-header d-flex justify-content-between align-items-center">
                        <div class="d-flex align-items-center">
                            ${iconHtml}
                            <div>
                                <h5 class="card-title mb-0">${escapeHtml(titleText)}${ownerInfo}</h5>
                            </div>
                        </div>
                        <div class="d-flex align-items-center flex-wrap gap-1">
                            <span class="domain-badge">${domain}</span>
                            ${categoryBadgeHtml}
                            ${pinnedBadgeHtml}
                            ${updateWarningBadgeHtml}
                            ${pinBtnHtml}
                            ${canDelete ? `
                                <button class="btn btn-delete ms-2 delete-btn" data-url="${escapeHtml(plugin.url)}" data-title="${escapeHtml(plugin.title)}" data-category-context="${escapeHtml(plugin._categoryContext)}">
                                    <img src="images/delete-icon.png" class="btn-icon" alt="${i18n.t('common.delete')}">
                                </button>` : ''
                            }
                        </div>
                    </div>
                    <div class="card-body">
                        <p class="card-text description">${escapeHtml(plugin.description || i18n.t('common.no_description'))}</p>
                        <div class="row mb-3">
                            <div class="col-12">
                                <div class="plugin-info d-flex align-items-center flex-wrap gap-2">
                                    <strong><img src="images/author-icon.png" class="info-icon" alt="Auteur"> <span data-i18n="common.author">Auteur</span>:</strong>
                                    <div class="authors-container d-inline-flex flex-wrap gap-1 align-items-center">
                                        ${formattedAuthors}
                                    </div>
                                </div>
                            </div>
                        </div>
                        <div class="versions-section">
                            <strong><img src="images/version-icon.png" class="info-icon" alt="Versies"> <span data-i18n="common.supported_versions">Ondersteunde Versies</span>:</strong>
                            <div class="versions-container">${formattedVersions}</div>
                        </div>
                        <div class="loaders-section mt-3">
                            <strong><img src="images/plugin-repo-icon.png" class="info-icon" alt="Loaders"> <span data-i18n="common.supported_loaders">Ondersteunde Loaders</span>:</strong>
                            <div class="loaders-container">${formattedLoaders}</div>
                        </div>
                    </div>
                    <div class="card-footer bg-transparent">
                        <div class="d-flex justify-content-between align-items-center">
                            <a href="${escapeHtml(safeUrl(plugin.url) || '#')}" class="btn btn-primary" target="_blank" rel="noopener noreferrer">
                                <img src="images/external-link-icon.png" class="btn-icon" alt="Externe link">
                                ${i18n.t('common.view_plugin')}
                            </a>
                            <div class="url-container">
                                <small class="text-muted plugin-url" title="${escapeHtml(plugin.url)}">
                                    <img src="images/link-icon.png" class="footer-icon" alt="URL">
                                    ${escapeHtml(this._truncateUrl(plugin.url || ''))}
                                </small>
                            </div>
                        </div>
                    </div>
                </div>
            </div>`;
    }

    _formatAuthors(authorInput) {
        if (!authorInput) {
            return `<span class="author-badge" data-i18n="common.unknown">Onbekend</span>`;
        }

        let authors = [];
        if (Array.isArray(authorInput)) {
            authors = authorInput.map(a => String(a).trim()).filter(Boolean);
        } else if (typeof authorInput === 'string') {
            const str = authorInput.trim();
            if (str.includes(',')) {
                authors = str.split(',').map(a => a.trim()).filter(Boolean);
            } else {
                authors = str.split(/\s+/).map(a => a.trim()).filter(Boolean);
            }
        }

        authors = Array.from(new Set(authors));

        if (authors.length === 0) {
            return `<span class="author-badge" data-i18n="common.unknown">Onbekend</span>`;
        }

        return authors.map(a => `<span class="author-badge">${escapeHtml(a)}</span>`).join('');
    }

    _formatVersions(versionsString) {
        if (!versionsString) return `<span class="badge bg-secondary">${i18n.t('common.no_versions')}</span>`;
        const versions = versionsString.split(' ').filter(v => v);
        if (versions.length === 0) return `<span class="badge bg-secondary">${i18n.t('common.no_versions')}</span>`;
        return versions.map((version, i) => `<span class="version-badge" style="animation-delay: ${i * 100}ms">${escapeHtml(version)}</span>`).join('');
    }

    _formatLoaders(loaders) {
        if (!loaders || loaders.length === 0) return `<span class="badge bg-secondary">${i18n.t('common.no_loaders')}</span>`;
        return loaders.map(loader => `<span class="loader-badge">${escapeHtml(loader)}</span>`).join('');
    }

    _getDomainFromUrl(url) {
        try {
            const parsedUrl = new URL(url);
            return parsedUrl.hostname.replace(/^www\./, '');
        } catch (e) {
            return url;
        }
    }

    _truncateUrl(url, maxLength = 30) {
        if (url.length <= maxLength) return url;
        return `${url.substring(0, maxLength)}...`;
    }

    populateVersionFilter(versionsList) {
        let versions = [];
        if (Array.isArray(versionsList) && typeof versionsList[0] === 'string') {
            versions = versionsList;
        } else if (Array.isArray(versionsList)) {
            versions = Array.from(new Set(versionsList.flatMap(p => (p.versions ? p.versions.split(' ') : [])).filter(v => v)));
        }

        const sortedVersions = Array.from(new Set(versions)).sort((a, b) => {
            const aNum = parseFloat(a);
            const bNum = parseFloat(b);
            if (!isNaN(aNum) && !isNaN(bNum)) return bNum - aNum;
            return b.localeCompare(a);
        });

        const currentValue = this.versionFilter.value;
        this.versionFilter.innerHTML = `<option value="" data-i18n="filters.all_versions">${i18n.t('filters.all_versions')}</option>`;
        sortedVersions.forEach(version => {
            const option = document.createElement('option');
            option.value = version;
            option.textContent = version;
            if (version === currentValue) option.selected = true;
            this.versionFilter.appendChild(option);
        });
    }

    populateLoaderFilter(loadersList) {
        let loaders = [];
        if (Array.isArray(loadersList) && typeof loadersList[0] === 'string') {
            loaders = loadersList;
        } else if (Array.isArray(loadersList)) {
            loaders = Array.from(new Set(loadersList.flatMap(p => p.loaders || []).filter(l => l)));
        }

        const sortedLoaders = Array.from(new Set(loaders)).sort((a, b) => a.localeCompare(b));

        if (sortedLoaders.length === 0) {
            this.loaderFilters.innerHTML = `<small class="text-muted d-block py-1" data-i18n="filters.no_loaders_available">${i18n.t('filters.no_loaders_available')}</small>`;
            return;
        }

        const existingLoaders = Array.from(this.loaderFilters.querySelectorAll('.loader-filter')).map(cb => cb.value);
        const isSame = existingLoaders.length === sortedLoaders.length && existingLoaders.every((v, i) => v === sortedLoaders[i]);

        if (!isSame) {
            this.loaderFilters.innerHTML = '';
            sortedLoaders.forEach(loader => {
                const safeLoader = escapeHtml(loader);
                const div = document.createElement('div');
                div.className = 'form-check form-check-inline';
                div.innerHTML = `
                    <input class="form-check-input loader-filter" id="loader-${safeLoader}" type="checkbox" value="${safeLoader}" checked>
                    <label class="form-check-label" for="loader-${safeLoader}">${safeLoader}</label>
                `;
                this.loaderFilters.appendChild(div);
            });
        }
    }

    buildCategorySidebar(plugins = [], serverCategories = [], serverInfo = {}) {
        const list = this.categorySidebar;
        if (!list) return;

        const activeItem = list.querySelector('.category-item.active');
        const activeCategory = activeItem ? activeItem.dataset.category : '';

        const categoryMap = new Map();

        if (Array.isArray(serverCategories)) {
            serverCategories.forEach(cat => {
                const isObj = typeof cat === 'object' && cat !== null;
                const name = isObj ? cat.name : cat;
                if (name) {
                    categoryMap.set(name, isObj ? cat : { name });
                }
            });
        }

        if (Array.isArray(plugins)) {
            plugins.forEach(p => {
                const cats = p.categories || (p.category ? [p.category] : []) || p.tags || [];
                cats.forEach(cat => {
                    const catName = typeof cat === 'object' && cat !== null ? cat.name : cat;
                    if (catName && !categoryMap.has(catName)) {
                        categoryMap.set(catName, typeof cat === 'object' && cat !== null ? cat : { name: catName });
                    }
                });
            });
        }

        const sortedCategories = Array.from(categoryMap.values()).sort((a, b) =>
            (a.name || '').localeCompare(b.name || '')
        );

        this.categoryIcons = new Map();
        categoryMap.forEach((cat, name) => {
            this.categoryIcons.set(name, (cat.show_image && cat.image_url) ? cat.image_url : 'images/server-icon.png');
        });

        const allText = i18n.t('sidebar.all');
        const pluginsWord = i18n.t('common.plugins');
        const totalPluginsTooltip = i18n.t('sidebar.total_plugins_tooltip');
        list.innerHTML = `<li class="category-item ${activeCategory === '' ? 'active' : ''}" data-category=""><span data-i18n="sidebar.all">${allText}</span> <span class="badge bg-primary rounded-pill ms-auto" title="${totalPluginsTooltip}">0 ${pluginsWord}</span></li>`;

        sortedCategories.forEach(cat => {
            const categoryName = cat.name;
            const li = document.createElement('li');
            li.className = `category-item ${activeCategory === categoryName ? 'active' : ''}`;
            li.dataset.category = categoryName;

            const img = document.createElement('img');
            img.className = 'category-icon';
            img.src = (cat.show_image && cat.image_url) ? cat.image_url : 'images/server-icon.png';
            img.onerror = function () {
                this.onerror = function() { this.style.display = 'none'; };
                this.src = 'images/server-icon.png';
            };
            img.alt = '';
            img.width = 32;
            img.height = 32;
            li.appendChild(img);

            const detailsContainer = document.createElement('div');
            detailsContainer.className = 'category-details d-flex flex-column justify-content-center';

            const text = document.createElement('span');
            text.textContent = categoryName;
            text.className = 'category-text';
            detailsContainer.appendChild(text);

            const info = (serverInfo && serverInfo[categoryName]) || {};
            if (info.software || info.version) {
                const serverInfoEl = document.createElement('div');
                serverInfoEl.className = 'server-info d-flex align-items-center gap-1 flex-wrap mt-1';

                if (info.software) {
                    const softBadge = document.createElement('span');
                    softBadge.className = 'software-badge';
                        const softIcon = document.createElement('i');
                        softIcon.className = 'fas fa-server me-1';
                        softBadge.appendChild(softIcon);
                        softBadge.appendChild(document.createTextNode(info.software));
                    serverInfoEl.appendChild(softBadge);
                }

                if (info.version) {
                    const verBadge = document.createElement('span');
                    verBadge.className = 'version-tag-badge';
                        const verIcon = document.createElement('i');
                        verIcon.className = 'fas fa-tag me-1';
                        verBadge.appendChild(verIcon);
                        const cleanVersion = info.version.replace(/^v/i, '');
                        verBadge.appendChild(document.createTextNode(`v${cleanVersion}`));
                    serverInfoEl.appendChild(verBadge);
                }

                detailsContainer.appendChild(serverInfoEl);
            }

            li.appendChild(detailsContainer);

            const badge = document.createElement('span');
            badge.className = 'badge bg-primary rounded-pill ms-auto';
            badge.textContent = '0 plugins';
            li.appendChild(badge);

            list.appendChild(li);
        });
    }

    updateCategoryCounts(categoryCountsMap, totalAllCount) {
        if (!categoryCountsMap) return;

        let totalAssignments = 0;
        Object.values(categoryCountsMap).forEach(c => totalAssignments += c);

        this.categorySidebar.querySelectorAll('.category-item').forEach(item => {
            const categoryName = item.dataset.category;
            const badge = item.querySelector('.badge');
            if (badge) {
                const num = (categoryName === '')
                    ? (totalAllCount !== undefined ? totalAllCount : totalAssignments)
                    : (categoryCountsMap[categoryName] || 0);
                badge.textContent = `${num} ${num === 1 ? i18n.t('common.plugin') : i18n.t('common.plugins')}`;
                badge.title = categoryName === ''
                    ? i18n.t('sidebar.total_available_tooltip', { num })
                    : i18n.t('sidebar.category_count_tooltip', { category: categoryName, num });
            }
        });
    }

    renderPagination(currentPage, totalPages, onPageClick) {
        if (!this.paginationContainer || !this.paginationControls) return;

        this.paginationContainer.style.display = 'flex';

        if (totalPages <= 1) {
            this.paginationControls.innerHTML = `<li class="page-item active"><span class="page-link">1</span></li>`;
            return;
        }

        let html = '';

        // Previous button
        const prevDisabled = currentPage <= 1 ? 'disabled' : '';
        html += `<li class="page-item ${prevDisabled}">
            <button class="page-link" data-page="${currentPage - 1}" aria-label="${i18n.t('pagination.previous')}">&laquo;</button>
        </li>`;

        // Page numbers
        const maxVisiblePages = 5;
        let startPage = Math.max(1, currentPage - Math.floor(maxVisiblePages / 2));
        let endPage = Math.min(totalPages, startPage + maxVisiblePages - 1);

        if (endPage - startPage + 1 < maxVisiblePages) {
            startPage = Math.max(1, endPage - maxVisiblePages + 1);
        }

        if (startPage > 1) {
            html += `<li class="page-item"><button class="page-link" data-page="1">1</button></li>`;
            if (startPage > 2) {
                html += `<li class="page-item disabled"><span class="page-link">...</span></li>`;
            }
        }

        for (let p = startPage; p <= endPage; p++) {
            const active = p === currentPage ? 'active' : '';
            html += `<li class="page-item ${active}"><button class="page-link" data-page="${p}">${p}</button></li>`;
        }

        if (endPage < totalPages) {
            if (endPage < totalPages - 1) {
                html += `<li class="page-item disabled"><span class="page-link">...</span></li>`;
            }
            html += `<li class="page-item"><button class="page-link" data-page="${totalPages}">${totalPages}</button></li>`;
        }

        // Next button
        const nextDisabled = currentPage >= totalPages ? 'disabled' : '';
        html += `<li class="page-item ${nextDisabled}">
            <button class="page-link" data-page="${currentPage + 1}" aria-label="${i18n.t('pagination.next')}">&raquo;</button>
        </li>`;

        this.paginationControls.innerHTML = html;

        // Attach click listener
        this.paginationControls.querySelectorAll('button.page-link').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                const page = parseInt(btn.dataset.page, 10);
                if (page && page !== currentPage && page >= 1 && page <= totalPages) {
                    onPageClick(page);
                }
            });
        });
    }

    updateAuthUI(authData) {
        if (authData.logged_in) {
            this.authButtons.style.setProperty('display', 'none', 'important');
            this.userButtons.style.setProperty('display', 'flex', 'important');
            this.username.textContent = authData.username;
            this.adminBtn.style.display = (authData.role === 'admin' || authData.role === 'co-admin') ? 'inline-block' : 'none';
        } else {
            this.authButtons.style.setProperty('display', 'flex', 'important');
            this.userButtons.style.setProperty('display', 'none', 'important');
        }
        this.initHeaderButtonContrastListeners();
        this.updateHeaderButtonIconContrast();
    }

    updateResultsCount(pluginsOnCurrentPageCount, totalFilteredCount, totalAllPluginsCount, activeCategory = '', categoryCounts = {}) {
        if (!this.resultsCounter) {
            this.resultsCounter = document.createElement('div');
            this.resultsCounter.id = 'resultsCounter';
            this.resultsCounter.className = 'row justify-content-center mb-4';
            this.pluginsContainer.parentNode.insertBefore(this.resultsCounter, this.pluginsContainer);
        }

        const totalAll = totalAllPluginsCount !== undefined ? totalAllPluginsCount : 0;
        const filtered = totalFilteredCount !== undefined ? totalFilteredCount : 0;
        const onPage = pluginsOnCurrentPageCount !== undefined ? pluginsOnCurrentPageCount : 0;

        const totalLabel = i18n.t('counter.total');
        const filteredLabel = i18n.t('counter.filtered');
        const shownLabel = i18n.t('counter.shown');
        const pluginWord = (n) => n === 1 ? i18n.t('common.plugin') : i18n.t('common.plugins');

        const colsClass = activeCategory ? 'row-cols-1 row-cols-sm-2 row-cols-lg-4' : 'row-cols-1 row-cols-sm-3';

        let html = `
            <div class="col-lg-10">
                <div class="card counter-bar-card p-3 text-light shadow-sm">
                    <div class="row g-3 ${colsClass}">
                    <div class="col">
                        <div class="counter-badge-item counter-total d-flex align-items-center gap-3">
                            <div class="counter-icon-box">
                                <i class="fas fa-database"></i>
                            </div>
                            <div class="text-start min-w-0">
                                <div class="counter-label text-truncate" data-i18n="counter.total">${totalLabel}</div>
                                <div class="counter-value">${totalAll} <span>${pluginWord(totalAll)}</span></div>
                            </div>
                        </div>
                    </div>`;

        if (activeCategory) {
            const catCount = (categoryCounts && categoryCounts[activeCategory] !== undefined) ? categoryCounts[activeCategory] : filtered;
            html += `
                    <div class="col">
                        <div class="counter-badge-item counter-category d-flex align-items-center gap-3">
                            <div class="counter-icon-box">
                                <i class="fas fa-folder"></i>
                            </div>
                            <div class="text-start min-w-0">
                                <div class="counter-label text-truncate" title="${escapeHtml(activeCategory)}">${escapeHtml(activeCategory)}</div>
                                <div class="counter-value">${catCount} <span>${pluginWord(catCount)}</span></div>
                            </div>
                        </div>
                    </div>`;
        }

        html += `
                    <div class="col">
                        <div class="counter-badge-item counter-filtered d-flex align-items-center gap-3">
                            <div class="counter-icon-box">
                                <i class="fas fa-filter"></i>
                            </div>
                            <div class="text-start min-w-0">
                                <div class="counter-label text-truncate" data-i18n="counter.filtered">${filteredLabel}</div>
                                <div class="counter-value">${filtered} <span>${pluginWord(filtered)}</span></div>
                            </div>
                        </div>
                    </div>

                    <div class="col">
                        <div class="counter-badge-item counter-shown d-flex align-items-center gap-3">
                            <div class="counter-icon-box">
                                <i class="fas fa-eye"></i>
                            </div>
                            <div class="text-start min-w-0">
                                <div class="counter-label text-truncate" data-i18n="counter.shown">${shownLabel}</div>
                                <div class="counter-value">${onPage} <span>${pluginWord(onPage)}</span></div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        </div>`;

        this.resultsCounter.innerHTML = html;
    }

    renderCronStatus(cronData) {
        const timeEl = document.getElementById('lastFetchedTime');
        if (!timeEl) return;
        if (cronData && cronData.last_fetched) {
            try {
                const date = new Date(cronData.last_fetched);
                if (isNaN(date.getTime())) {
                    timeEl.textContent = cronData.last_fetched;
                } else {
                    timeEl.textContent = date.toLocaleString(undefined, {
                        year: 'numeric', month: 'short', day: 'numeric',
                        hour: '2-digit', minute: '2-digit', second: '2-digit'
                    });
                }
            } catch (e) {
                timeEl.textContent = cronData.last_fetched;
            }
        } else {
            timeEl.textContent = i18n.t('common.unknown');
        }
    }

    renderNotifications(notifications) {
        const badge = document.getElementById('notificationBadge');
        const list = document.getElementById('notificationList');
        const clearBtn = document.getElementById('clearNotificationsBtn');

        const notifArray = Array.isArray(notifications) ? notifications : [];
        if (badge) {
            if (notifArray.length === 0) {
                badge.style.display = 'none';
                badge.textContent = '0';
            } else {
                badge.style.display = 'inline-block';
                badge.textContent = notifArray.length;
            }
        }

        if (list) {
            if (notifArray.length === 0) {
                list.innerHTML = `<div class="text-center text-muted py-3" data-i18n="notifications.empty">${i18n.t('notifications.empty')}</div>`;
                if (clearBtn) clearBtn.style.display = 'none';
            } else {
                if (clearBtn) clearBtn.style.display = 'inline-block';
                list.innerHTML = notifArray.map(n => {
                    const timeStr = n.timestamp ? new Date(n.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
                    return `
                        <div class="p-2 mb-2 rounded border border-secondary" style="background: rgba(255,255,255,0.05);">
                            <div class="d-flex justify-content-between align-items-center mb-1">
                                <strong class="text-info text-truncate me-1">${escapeHtml(n.plugin_title || 'Plugin Update')}</strong>
                                <small class="text-muted flex-shrink-0" style="font-size: 0.75rem;">${timeStr}</small>
                            </div>
                            <div class="text-light small">${escapeHtml(n.message)}</div>
                        </div>
                    `;
                }).join('');
            }
        }
    }

    showSuccessMessage(message) {
        const successAlert = document.createElement("div");
        successAlert.className = "alert alert-success alert-dismissible fade show";
        successAlert.innerHTML = `
            <img src="images/success-icon.png" class="btn-icon" alt="Succes"> ${escapeHtml(message)}
            <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
        `;
        document.querySelector(".container-fluid").prepend(successAlert);

        setTimeout(() => successAlert.remove(), 5000);
    }
}

export default new UI();
