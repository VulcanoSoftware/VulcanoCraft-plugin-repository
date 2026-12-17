import API from './api.js';
import i18n from './i18n.js';

class ChangesPage {
    constructor() {
        this.startDateInput = document.getElementById('startDate');
        this.endDateInput = document.getElementById('endDate');
        this.fetchBtn = document.getElementById('fetchChangesBtn');
        this.resetBtn = document.getElementById('resetDateFilterBtn');
        this.changesContainer = document.getElementById('changesContainer');
        this.summaryBar = document.getElementById('changesSummaryBar');
        this.countBadge = document.getElementById('changesCountBadge');
        this.rangeText = document.getElementById('changesDateRangeText');
        this.actionCounts = document.getElementById('changesActionCounts');
        this.detailModalEl = document.getElementById('changeDetailModal');
        this.currentChanges = [];
        this.detailModal = null;
    }

    async init() {
        await i18n.init();
        await i18n.applyTranslations();

        // Default to last 30 days
        this.setQuickDateRange(30);

        this.setupEventListeners();
        await this.loadChanges();
    }

    setupEventListeners() {
        if (this.fetchBtn) {
            this.fetchBtn.addEventListener('click', () => this.loadChanges());
        }

        if (this.resetBtn) {
            this.resetBtn.addEventListener('click', () => {
                this.startDateInput.value = '';
                this.endDateInput.value = '';
                this.loadChanges();
            });
        }

        document.querySelectorAll('.quick-date-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const days = e.target.dataset.days;
                if (days === 'ALL') {
                    this.startDateInput.value = '';
                    this.endDateInput.value = '';
                } else {
                    this.setQuickDateRange(parseInt(days, 10));
                }
                document.querySelectorAll('.quick-date-btn').forEach(b => b.classList.toggle('active', b === btn));
                this.loadChanges();
            });
        });

        this.changesContainer.addEventListener('click', (e) => {
            if (e.target.closest('a') || e.target.closest('button')) return;
            const card = e.target.closest('.change-card[data-change-idx]');
            if (card) this.openChangeDetail(parseInt(card.dataset.changeIdx, 10));
        });
    }

    setQuickDateRange(days) {
        const today = new Date();
        const endDateStr = today.toISOString().split('T')[0];

        let startDateStr = '';
        if (days === 0) {
            startDateStr = endDateStr;
        } else {
            const startDate = new Date();
            startDate.setDate(today.getDate() - days);
            startDateStr = startDate.toISOString().split('T')[0];
        }

        if (this.startDateInput) this.startDateInput.value = startDateStr;
        if (this.endDateInput) this.endDateInput.value = endDateStr;
    }

    async loadChanges() {
        const startDate = this.startDateInput ? this.startDateInput.value : '';
        const endDate = this.endDateInput ? this.endDateInput.value : '';

        this.changesContainer.innerHTML = `
            <div class="text-center text-light py-5">
                <div class="spinner-border text-info mb-3" role="status"></div>
                <p data-i18n="common.loading">${i18n.t('common.loading')}</p>
            </div>`;

        try {
            const data = await API.getChanges(startDate, endDate);
            const changes = (data && data.changes) || [];
            this.renderChanges(changes, startDate, endDate);
        } catch (err) {
            console.error('Failed to load changes:', err);
            this.changesContainer.innerHTML = `
                <div class="alert alert-danger text-center">
                    <i class="fas fa-exclamation-triangle me-2"></i> ${i18n.t('error.load_changes') || 'Fout bij het laden van wijzigingen.'}
                </div>`;
        }
    }

    renderChanges(changes, startDate, endDate) {
        this.currentChanges = changes;
        const actionCounts = {};
        changes.forEach(c => {
            const action = c.action || 'update';
            actionCounts[action] = (actionCounts[action] || 0) + 1;
        });
        this._updateSummaryBar(changes.length, startDate, endDate, actionCounts);

        if (changes.length === 0) {
            this.changesContainer.innerHTML = `
                <div class="card dark-glass-card border-0 text-center p-5">
                    <i class="fas fa-search text-info fa-3x mb-3 opacity-75"></i>
                    <h5 class="text-light fw-bold" data-i18n="changes.no_changes">${i18n.t('changes.no_changes')}</h5>
                    <p class="text-light opacity-75 mb-0" data-i18n="changes.no_changes_desc">${i18n.t('changes.no_changes_desc')}</p>
                </div>`;
            i18n.applyTranslations();
            return;
        }

        const grouped = this._groupChangesByDate(changes);
        let html = '';
        for (const [dateStr, items] of grouped.entries()) {
            html += `
                <div class="mb-4">
                    <div class="d-flex align-items-center mb-3">
                        <span class="change-date-header badge fs-6 fw-bold me-2"><i class="far fa-calendar-alt me-1"></i> ${dateStr}</span>
                        <hr class="flex-grow-1 my-0 opacity-50 border-secondary">
                    </div>
                    <div class="row g-3">
                        ${items.map((item, idx) => this._createChangeCard(item, idx)).join('')}
                    </div>
                </div>`;
        }

        this.changesContainer.innerHTML = html;
        i18n.applyTranslations();
    }

    _updateSummaryBar(count, startDate, endDate, actionCounts = {}) {
        if (this.summaryBar) this.summaryBar.style.setProperty('display', 'flex', 'important');
        this._updateCountBadge(count);
        this._updateActionCounts(actionCounts);
        this._updateRangeText(startDate, endDate);
    }

    _updateCountBadge(count) {
        if (!this.countBadge) return;
        const key = count === 1 ? 'changes.singular_found' : 'changes.plural_found';
        const fallback = count === 1 ? 'wijziging gevonden' : 'wijzigingen gevonden';
        this.countBadge.textContent = `${count} ${i18n.t(key) || fallback}`;
    }

    _updateActionCounts(actionCounts) {
        if (!this.actionCounts) return;
        const labels = {
            version_update: i18n.t('changes.action_new_version'),
            added: i18n.t('changes.action_added'),
            deleted: i18n.t('changes.action_deleted'),
            update: i18n.t('changes.action_update')
        };
        const style = {
            version_update: 'bg-success',
            added: 'bg-primary',
            deleted: 'bg-danger',
            update: 'bg-info text-dark'
        };
        this.actionCounts.innerHTML = Object.entries(actionCounts)
            .sort((a, b) => b[1] - a[1])
            .map(([action, num]) => `<span class="badge ${style[action] || 'bg-info text-dark'}">${num}&times; ${labels[action] || action}</span>`)
            .join('');
    }

    _updateRangeText(startDate, endDate) {
        if (!this.rangeText) return;
        const variants = [
            [startDate && endDate, 'changes.period_range', { start: startDate, end: endDate }, `Periode: ${startDate} t/m ${endDate}`],
            [Boolean(startDate), 'changes.from_date', { start: startDate }, `Vanaf: ${startDate}`],
            [Boolean(endDate), 'changes.to_date', { end: endDate }, `Tot: ${endDate}`]
        ];
        const match = variants.find(([cond]) => cond);
        this.rangeText.textContent = match
            ? (i18n.t(match[1], match[2]) || match[3])
            : (i18n.t('changes.all_changes_range') || 'Alle bekende wijzigingen');
    }

    _groupChangesByDate(changes) {
        const grouped = new Map();
        changes.forEach(c => {
            const dateStr = c.date || (c.timestamp ? c.timestamp.split('T')[0] : i18n.t('common.unknown'));
            if (!grouped.has(dateStr)) {
                grouped.set(dateStr, []);
            }
            grouped.get(dateStr).push(c);
        });
        return grouped;
    }

    _getChangeActionBadge(action) {
        if (action === 'version_update') {
            return `<span class="badge bg-success"><i class="fas fa-arrow-up me-1"></i>${i18n.t('changes.action_new_version') || 'Nieuwe Versie'}</span>`;
        }
        if (action === 'added') {
            return `<span class="badge bg-primary"><i class="fas fa-plus me-1"></i>${i18n.t('changes.action_added') || 'Toegevoegd'}</span>`;
        }
        if (action === 'deleted') {
            return `<span class="badge bg-danger"><i class="fas fa-trash me-1"></i>${i18n.t('changes.action_deleted') || 'Verwijderd'}</span>`;
        }
        return `<span class="badge bg-info text-dark"><i class="fas fa-sync-alt me-1"></i>${i18n.t('changes.action_update') || 'Update'}</span>`;
    }

    _splitVersions(value) {
        return String(value === undefined || value === null ? '' : value).split(/\s+/).filter(Boolean);
    }

    _diffVersions(oldVer, newVer) {
        const oldList = this._splitVersions(oldVer);
        const newList = this._splitVersions(newVer);
        const oldSet = new Set(oldList);
        const newSet = new Set(newList);
        return {
            added: newList.filter(v => !oldSet.has(v)),
            removed: oldList.filter(v => !newSet.has(v)),
            oldList,
            newList
        };
    }

    _escapeText(value) {
        return String(value === undefined || value === null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    _renderPills(versions, cls) {
        return `<div class="change-pills">${versions.map(v => `<span class="change-pill ${cls}">${this._escapeText(v)}</span>`).join('')}</div>`;
    }

    _renderDiffRow(icon, colorCls, count, label, pills) {
        return `<div class="change-diff-row"><span class="change-diff-label ${colorCls}"><i class="fas ${icon} me-1"></i>${count} ${label}</span>${pills}</div>`;
    }

    _renderVersionDiff(oldVer, newVer) {
        const { added, removed, oldList, newList } = this._diffVersions(oldVer, newVer);
        if (!oldList.length && !newList.length) return '';

        const beforeLabel = i18n.t('changes.versions_before') || 'Voor';
        const afterLabel = i18n.t('changes.versions_after') || 'Na';
        const tooltip = this._escapeAttr(`${beforeLabel}: ${oldList.join(', ') || '-'} | ${afterLabel}: ${newList.join(', ') || '-'}`);

        const rows = [];
        if (added.length) {
            rows.push(this._renderDiffRow('fa-plus-circle', 'text-success', added.length, i18n.t('changes.versions_added') || 'nieuw', this._renderPills(added, 'change-pill-added')));
        }
        if (removed.length) {
            rows.push(this._renderDiffRow('fa-minus-circle', 'text-danger', removed.length, i18n.t('changes.versions_removed') || 'verwijderd', this._renderPills(removed, 'change-pill-removed')));
        }
        if (!rows.length) {
            rows.push(`<div class="change-diff-row"><span class="change-diff-label opacity-75">${i18n.t('changes.versions_unchanged') || 'Ondersteunde versies ongewijzigd'}</span></div>`);
        }
        return `<div class="change-diff" title="${tooltip}">${rows.join('')}</div>`;
    }

    _escapeAttr(value) {
        return String(value === undefined || value === null ? '' : value)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    _getDomain(url) {
        try {
            return new URL(url).hostname.replace(/^www\./, '');
        } catch (err) {
            return '';
        }
    }

    _renderCardIcon(iconUrl, titleText) {
        const firstLetter = (titleText || 'P')[0].toUpperCase();
        if (!iconUrl) return `<div class="change-plugin-icon change-plugin-icon-letter">${this._escapeText(firstLetter)}</div>`;
        return `<img src="${this._escapeAttr(iconUrl)}" alt="" class="change-plugin-icon" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';"><div class="change-plugin-icon change-plugin-icon-letter" style="display:none;">${this._escapeText(firstLetter)}</div>`;
    }

    _renderMetaBadge(icon, text) {
        if (!text) return '';
        return `<span class="change-meta-badge"><i class="fas ${icon} me-1"></i>${this._escapeText(text)}</span>`;
    }

    _renderCardMeta(item) {
        const domain = this._getDomain(item.url || '');
        const category = (item.plugin_categories && item.plugin_categories.length) ? item.plugin_categories.join(', ') : '';
        let html = this._renderMetaBadge('fa-user', item.plugin_author);
        html += this._renderMetaBadge('fa-tags', category);
        html += this._renderMetaBadge('fa-thumbtack', item.plugin_pinned_version ? `${i18n.t('common.pinned') || 'Gepind'}: ${item.plugin_pinned_version}` : '');
        if (domain) {
            html += `<a class="change-meta-badge change-meta-link" href="${this._escapeAttr(item.url)}" target="_blank" rel="noopener"><i class="fas fa-globe me-1"></i>${this._escapeText(domain)}</a>`;
        }
        return html;
    }

    _createChangeCard(item, idx = 0) {
        const timeStr = item.timestamp ? new Date(item.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '';
        const title = item.plugin_title || 'Plugin';
        const action = item.action || 'update';
        const owner = item.owner ? `<small class="change-plugin-owner ms-2"><i class="fas fa-server me-1"></i>${this._escapeText(item.owner)}</small>` : '';
        const actionBadge = this._getChangeActionBadge(action);
        const delay = Math.min(idx * 70, 560);

        const bodyHtml = action === 'version_update'
            ? `<div class="change-versions-title"><i class="fas fa-level-up-alt text-success me-1"></i>${i18n.t('changes.versions_updated_label')}</div>${this._renderVersionDiff(item.old_version, item.new_version)}`
            : `<div class="small change-details" title="${this._escapeAttr(item.details)}">${this._escapeText(item.details)}</div>`;

        return `
            <div class="col-md-6 col-lg-4">
                <div class="card h-100 shadow-sm dark-glass-card change-card change-card-click change-card-${this._escapeAttr(action)}" data-change-idx="${idx}" style="animation-delay:${delay}ms" title="${this._escapeAttr(i18n.t('changes.click_for_details') || 'Klik voor details')}">
                    <div class="card-header bg-transparent d-flex justify-content-between align-items-center border-bottom border-secondary">
                        <div class="d-flex align-items-center min-w-0 me-2">
                            ${this._renderCardIcon(item.plugin_icon, title)}
                            <div class="min-w-0">
                                <h6 class="card-title change-plugin-title mb-0 text-truncate fw-bold">${this._escapeText(title)}</h6>
                                ${owner}
                            </div>
                        </div>
                        ${actionBadge}
                    </div>
                    <div class="card-body">
                        ${bodyHtml}
                        <div class="change-meta d-flex align-items-center flex-wrap gap-1 mt-2">${this._renderCardMeta(item)}</div>
                    </div>
                    <div class="card-footer bg-transparent d-flex justify-content-between align-items-center border-top border-secondary small">
                        <span class="change-plugin-owner"><i class="far fa-clock me-1 text-info"></i>${timeStr}</span>
                        ${item.url ? `<a href="${item.url}" target="_blank" rel="noopener" class="text-info fw-bold text-decoration-none"><i class="fas fa-external-link-alt me-1"></i>${i18n.t('common.view') || 'Bekijk'}</a>` : ''}
                    </div>
                </div>
            </div>`;
    }

    openChangeDetail(idx) {
        const item = this.currentChanges[idx];
        if (!item || !this.detailModalEl) return;

        const title = item.plugin_title || 'Plugin';
        document.getElementById('changeDetailTitle').textContent = title;
        document.getElementById('changeDetailIcon').innerHTML = this._renderCardIcon(item.plugin_icon, title);
        document.getElementById('changeDetailMeta').innerHTML = this._renderCardMeta(item);
        document.getElementById('changeDetailDescription').textContent = item.plugin_description || '';
        document.getElementById('changeDetailDescription').style.display = item.plugin_description ? '' : 'none';
        document.getElementById('changeDetailTime').innerHTML = `<i class="far fa-clock me-1 text-info"></i>${this._escapeText(item.date || '')} ${this._escapeText(item.timestamp ? new Date(item.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '')}`;
        const link = document.getElementById('changeDetailLink');
        if (item.url) {
            link.href = item.url;
            link.style.display = '';
        } else {
            link.style.display = 'none';
        }
        document.getElementById('changeDetailPanels').innerHTML = this._renderDetailPanels(item);

        if (typeof bootstrap !== 'undefined') {
            this.detailModal = bootstrap.Modal.getOrCreateInstance(this.detailModalEl);
            this.detailModal.show();
        }
    }

    _renderDetailPanel(side, titleKey, titleFallback, icon, bodyHtml) {
        return `
            <div class="col-md-6">
                <div class="change-panel change-panel-${side}">
                    <div class="change-panel-title"><i class="fas ${icon} me-1"></i>${i18n.t(titleKey) || titleFallback}</div>
                    <div class="change-panel-body">${bodyHtml}</div>
                </div>
            </div>`;
    }

    _renderVersionLines(versions, addedSet, removedSet, fallbackHtml = '') {
        if (!versions.length) return fallbackHtml;
        return versions.map(v => {
            if (addedSet && addedSet.has(v)) return `<div class="diff-line diff-line-added"><span class="diff-sign">+</span>${this._escapeText(v)}</div>`;
            if (removedSet && removedSet.has(v)) return `<div class="diff-line diff-line-removed"><span class="diff-sign">&minus;</span>${this._escapeText(v)}</div>`;
            return `<div class="diff-line diff-line-context">${this._escapeText(v)}</div>`;
        }).join('');
    }

    _renderBeforeAfterPanels(oldHtml, newHtml) {
        return this._renderDetailPanel('old', 'changes.versions_before', 'Voor', 'fa-clock', oldHtml)
             + this._renderDetailPanel('new', 'changes.versions_after', 'Na', 'fa-rocket', newHtml);
    }

    _renderDetailPanels(item) {
        const action = item.action || 'update';
        const oldEmpty = `<div class="diff-line diff-line-empty">${this._escapeText(i18n.t('changes.no_previous_state') || 'Geen eerdere staat bekend')}</div>`;
        const newEmpty = `<div class="diff-line diff-line-empty">${this._escapeText(i18n.t('changes.no_new_state') || 'Niet meer aanwezig')}</div>`;

        if (action === 'version_update') {
            const { added, removed } = this._diffVersions(item.old_version, item.new_version);
            const oldHtml = this._renderVersionLines(this._splitVersions(item.old_version), null, new Set(removed), oldEmpty);
            const newHtml = this._renderVersionLines(this._splitVersions(item.new_version), new Set(added), null, newEmpty);
            return this._renderBeforeAfterPanels(oldHtml, newHtml);
        }

        if (action === 'added') {
            const newHtml = `<div class="diff-line diff-line-added"><span class="diff-sign">+</span>${this._escapeText(item.details || i18n.t('changes.plugin_added') || 'Plugin toegevoegd')}</div>`;
            return this._renderBeforeAfterPanels(oldEmpty, newHtml);
        }

        if (action === 'deleted') {
            const oldHtml = `<div class="diff-line diff-line-removed"><span class="diff-sign">&minus;</span>${this._escapeText(item.details || i18n.t('changes.plugin_deleted') || 'Plugin verwijderd')}</div>`;
            return this._renderBeforeAfterPanels(oldHtml, newEmpty);
        }

        return this._renderBeforeAfterPanels(oldEmpty, newEmpty);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    const page = new ChangesPage();
    page.init();
});