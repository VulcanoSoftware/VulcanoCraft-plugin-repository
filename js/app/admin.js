import ApiAdmin from './api-admin.js';
import { showAlertModal, showConfirmModal } from './modals.js';
import i18n from './i18n.js';

function escapeHtml(value) {
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, '&#39;');
}

class AdminPage {
    constructor() {
        this.adminLoadingState = document.getElementById('adminLoadingState');
        this.loginForm = document.getElementById('loginForm');
        this.accessDenied = document.getElementById('accessDenied');
        this.adminPanel = document.getElementById('adminPanel');
        this.adminLoginForm = document.getElementById('adminLoginForm');
        this.logoutBtn = this.adminPanel ? this.adminPanel.querySelector('button') : null;
        this.adminLogoutBtn = document.getElementById('adminLogoutBtn');
        this.registrationToggle = document.getElementById('registrationToggle');
        this.betaTesterToggle = document.getElementById('betaTesterToggle');
        this.retentionDaysInput = document.getElementById('retentionDaysInput');
        this.saveRetentionDaysBtn = document.getElementById('saveRetentionDaysBtn');
        this.usersGrid = document.getElementById('usersGrid');
        this.categoriesGrid = document.getElementById('categoriesGrid');
        this.pluginsGrid = document.getElementById('pluginsGrid');
        this.newCategoryName = document.getElementById('newCategoryName');
        this.addCategoryBtn = document.querySelector('#categoryManagement button');
        this.checkUpdateBtn = document.getElementById('checkUpdateBtn');
        this.applyUpdateBtn = document.getElementById('applyUpdateBtn');
        this.rollbackUpdateBtn = document.getElementById('rollbackUpdateBtn');
        this.syncToHostToggle = document.getElementById('syncToHostToggle');
        this.updateStatusBadge = document.getElementById('updateStatusBadge');
        this.updateDetails = document.getElementById('updateDetails');
        this.updateAlert = document.getElementById('updateAlert');
        this.softwareUpdateSection = document.getElementById('softwareUpdateSection');

        this.betaUpdatesSection = document.getElementById('betaUpdatesSection');
        this.betaPrSelect = document.getElementById('betaPrSelect');
        this.betaCommitSelect = document.getElementById('betaCommitSelect');
        this.betaCommitDetails = document.getElementById('betaCommitDetails');
        this.betaSelectedSha = document.getElementById('betaSelectedSha');
        this.betaSelectedAuthor = document.getElementById('betaSelectedAuthor');
        this.betaSelectedDate = document.getElementById('betaSelectedDate');
        this.betaSelectedMsg = document.getElementById('betaSelectedMsg');
        this.installBetaUpdateBtn = document.getElementById('installBetaUpdateBtn');
        this.betaAlert = document.getElementById('betaAlert');

        this.backupSection = document.getElementById('backupSection');
        this.downloadBackupBtn = document.getElementById('downloadBackupBtn');
        this.backupUploadInput = document.getElementById('backupUploadInput');
        this.loadBackupBtn = document.getElementById('loadBackupBtn');
        this.backupAlert = document.getElementById('backupAlert');
        this.backupVersionModalEl = document.getElementById('backupVersionModal');
        this.backupVersionModalBody = document.getElementById('backupVersionModalBody');

        this.rollbackSection = document.getElementById('rollbackSection');
        this.rollbackCommitSelect = document.getElementById('rollbackCommitSelect');
        this.selectedCommitDetails = document.getElementById('selectedCommitDetails');
        this.rollbackSelectedSha = document.getElementById('rollbackSelectedSha');
        this.rollbackSelectedAuthor = document.getElementById('rollbackSelectedAuthor');
        this.rollbackSelectedDate = document.getElementById('rollbackSelectedDate');
        this.rollbackSelectedMsg = document.getElementById('rollbackSelectedMsg');
        this.rollbackSyncToHostToggle = document.getElementById('rollbackSyncToHostToggle');
        this.rollbackAlert = document.getElementById('rollbackAlert');

        this.usersPerPageSelect = document.getElementById('usersPerPageSelect');
        this.pluginsPerPageSelect = document.getElementById('pluginsPerPageSelect');
        this.usersPaginationControls = document.getElementById('usersPaginationControls');
        this.pluginsPaginationControls = document.getElementById('pluginsPaginationControls');

        this.usersCurrentPage = 1;
        this.usersPerPage = 12;
        this.pluginsCurrentPage = 1;
        this.pluginsPerPage = 20;

        this.commitHistory = [];
        this.currentRole = null;
        this.pluginsCache = [];
        this.categoriesCache = [];
        this.betaCommits = [];
    }

    async init() {
        await i18n.init();
        this._setupEventListeners();
        try {
            const data = await ApiAdmin.checkSession();
            if (data.logged_in && data.language) {
                await i18n.setLanguage(data.language, false);
            } else {
                const savedLang = localStorage.getItem('user_language') || 'nl';
                await i18n.setLanguage(savedLang, false);
            }

            if (this.adminLoadingState) this.adminLoadingState.style.display = 'none';

            if (data.logged_in && data.authorized) {
                this.currentRole = data.role;
                this._showAdminPanel();
            } else if (data.logged_in && !data.authorized) {
                this._showAccessDenied(data.username);
            } else {
                this._showLoginForm();
            }
        } catch (error) {
            if (this.adminLoadingState) this.adminLoadingState.style.display = 'none';
            const savedLang = localStorage.getItem('user_language') || 'nl';
            await i18n.setLanguage(savedLang, false);
            this._showLoginForm();
        }
    }

    _setupEventListeners() {
        this._setupAuthEventListeners();
        this._setupSettingsEventListeners();
        this._setupBetaEventListeners();
        this._setupBackupEventListeners();
        this._setupUpdateEventListeners();
        this._setupPaginationEventListeners();
        this._setupDynamicEventListeners();
    }

    _setupAuthEventListeners() {
        if (this.adminLoginForm) {
            this.adminLoginForm.addEventListener('submit', (e) => this._handleLogin(e));
        }
        if (this.logoutBtn) {
            this.logoutBtn.addEventListener('click', () => this._handleLogout());
        }
        if (this.adminLogoutBtn) {
            this.adminLogoutBtn.addEventListener('click', () => this._handleLogout());
        }
        const dashboardLogoutBtn = document.getElementById('adminDashboardLogoutBtn');
        if (dashboardLogoutBtn) {
            dashboardLogoutBtn.addEventListener('click', () => this._handleLogout());
        }
    }

    _setupSettingsEventListeners() {
        if (this.registrationToggle) {
            this.registrationToggle.addEventListener('change', (e) => this._handleRegistrationToggle(e));
        }
        if (this.saveRetentionDaysBtn) {
            this.saveRetentionDaysBtn.addEventListener('click', () => this._handleSaveRetentionDays());
        }
        if (this.addCategoryBtn) {
            this.addCategoryBtn.addEventListener('click', () => this._handleAddCategory());
        }
        if (this.newCategoryName) {
            this.newCategoryName.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    this._handleAddCategory();
                }
            });
        }
    }

    _setupBetaEventListeners() {
        if (this.betaTesterToggle) {
            this.betaTesterToggle.addEventListener('change', (e) => this._handleBetaTesterToggle(e));
        }
        if (this.betaPrSelect) {
            this.betaPrSelect.addEventListener('change', () => this._handleBetaPrChange());
        }
        if (this.betaCommitSelect) {
            this.betaCommitSelect.addEventListener('change', () => this._handleBetaCommitChange());
        }
        if (this.installBetaUpdateBtn) {
            this.installBetaUpdateBtn.addEventListener('click', () => this._handleInstallBetaUpdate());
        }
    }

    _setupBackupEventListeners() {
        if (this.downloadBackupBtn) {
            this.downloadBackupBtn.addEventListener('click', () => this._handleDownloadBackup());
        }
        if (this.backupUploadInput) {
            this.backupUploadInput.addEventListener('change', () => {
                if (this.loadBackupBtn) this.loadBackupBtn.disabled = !this.backupUploadInput.files.length;
            });
        }
        if (this.loadBackupBtn) {
            this.loadBackupBtn.addEventListener('click', () => this._handleLoadBackup());
        }
    }

    _setupUpdateEventListeners() {
        if (this.checkUpdateBtn) {
            this.checkUpdateBtn.addEventListener('click', () => this._handleCheckUpdate());
        }
        if (this.applyUpdateBtn) {
            this.applyUpdateBtn.addEventListener('click', () => this._handleApplyUpdate());
        }
        if (this.rollbackUpdateBtn) {
            this.rollbackUpdateBtn.addEventListener('click', () => this._handleRollbackUpdate());
        }
        if (this.rollbackCommitSelect) {
            this.rollbackCommitSelect.addEventListener('change', () => this._handleRollbackSelectChange());
        }
    }

    _setupPaginationEventListeners() {
        if (this.usersPerPageSelect) {
            this.usersPerPageSelect.addEventListener('change', (e) => {
                const parsed = parseInt(e.target.value, 10);
                this.usersPerPage = isNaN(parsed) ? 12 : parsed;
                this.usersCurrentPage = 1;
                this._loadUsers();
            });
        }
        if (this.pluginsPerPageSelect) {
            this.pluginsPerPageSelect.addEventListener('change', (e) => {
                const parsed = parseInt(e.target.value, 10);
                this.pluginsPerPage = isNaN(parsed) ? 20 : parsed;
                this.pluginsCurrentPage = 1;
                this._loadPlugins();
            });
        }
    }

    _setupDynamicEventListeners() {
        document.body.addEventListener('change', (e) => {
            if (e.target.matches('.user-role-select')) {
                this._handleRoleChange(e.target);
            } else if (e.target.matches('.category-field')) {
                this._handleCategoryUpdate(e.target);
            } else if (e.target.matches('.plugin-field')) {
                this._handlePluginUpdate(e.target);
            }
        });

        document.body.addEventListener('click', (e) => {
            if (e.target.closest('.delete-user-btn')) {
                this._handleDeleteUser(e.target.closest('.delete-user-btn'));
            } else if (e.target.closest('.delete-category-btn')) {
                this._handleDeleteCategory(e.target.closest('.delete-category-btn'));
            } else if (e.target.closest('.delete-plugin-btn')) {
                this._handleDeletePlugin(e.target.closest('.delete-plugin-btn'));
            }
        });

        document.body.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && (e.target.matches('.category-field') || e.target.matches('.plugin-field'))) {
                e.preventDefault();
                e.target.blur();
            }
        });
    }

    async _handleLogin(e) {
        e.preventDefault();
        const usernameInput = document.getElementById('adminUsername');
        const passwordInput = document.getElementById('adminPassword');
        const username = usernameInput ? usernameInput.value : '';
        const password = passwordInput ? passwordInput.value : '';
        const errorDiv = document.getElementById('loginError');

        if (errorDiv) errorDiv.style.display = 'none';

        try {
            const data = await ApiAdmin.login(username, password);
            if (data.success) {
                this.currentRole = data.role;
                this._showAdminPanel();
            } else {
                if (errorDiv) {
                    errorDiv.textContent = data.error || i18n.t('admin.invalid_credentials');
                    errorDiv.style.display = 'block';
                }
            }
        } catch (error) {
            if (errorDiv) {
                errorDiv.textContent = error.message || i18n.t('admin.login_failed');
                errorDiv.style.display = 'block';
            }
        }
    }

    async _handleLogout() {
        await ApiAdmin.logout();
        if (this.adminPanel) this.adminPanel.style.display = 'none';
        if (this.accessDenied) this.accessDenied.style.display = 'none';
        this._showLoginForm();
        const u = document.getElementById('adminUsername');
        const p = document.getElementById('adminPassword');
        if (u) u.value = '';
        if (p) p.value = '';
    }

    _showLoginForm() {
        if (this.adminLoadingState) this.adminLoadingState.style.display = 'none';
        if (this.adminPanel) this.adminPanel.style.display = 'none';
        if (this.accessDenied) this.accessDenied.style.display = 'none';
        if (this.loginForm) this.loginForm.style.display = 'block';
    }

    _showAccessDenied(username) {
        if (this.adminLoadingState) this.adminLoadingState.style.display = 'none';
        if (this.adminPanel) this.adminPanel.style.display = 'none';
        if (this.loginForm) this.loginForm.style.display = 'none';
        if (this.accessDenied) {
            const msgEl = document.getElementById('accessDeniedMsg');
            if (msgEl) {
                msgEl.innerHTML = i18n.t('admin.no_rights_msg', { username: username || i18n.t('admin.role_user') });
            }
            this.accessDenied.style.display = 'block';
        }
    }

    async _handleRegistrationToggle(e) {
        const enabled = e.target.checked;
        try {
            await ApiAdmin.updateSettings({ registration_enabled: enabled });
        } catch (error) {
            await showAlertModal(i18n.t('admin.save_settings_error'), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
            e.target.checked = !enabled;
        }
    }

    async _handleBetaTesterToggle(e) {
        const enabled = e.target.checked;
        try {
            await ApiAdmin.updateSettings({ beta_tester_enabled: enabled });
            this._updateBetaSectionVisibility(enabled);
        } catch (error) {
            await showAlertModal(i18n.t('admin.save_settings_error'), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
            e.target.checked = !enabled;
        }
    }

    _updateBetaSectionVisibility(enabled) {
        if (!this.betaUpdatesSection) return;
        const visible = enabled && this.currentRole === 'admin';
        this.betaUpdatesSection.style.display = visible ? 'block' : 'none';
        if (visible && this.betaPrSelect && !this.betaPrSelect.dataset.loaded) {
            this._loadBetaPrs();
        }
    }

    async _loadBetaPrs() {
        if (!this.betaPrSelect) return;
        this.betaPrSelect.dataset.loaded = 'true';
        this.betaPrSelect.disabled = true;
        this.betaPrSelect.innerHTML = `<option value="">${i18n.t('admin.beta_loading_prs')}</option>`;

        try {
            const data = await ApiAdmin.getBetaPrs();
            const prs = data.prs || [];
            this.betaPrSelect.innerHTML = '';

            if (prs.length === 0) {
                const opt = document.createElement('option');
                opt.value = '';
                opt.textContent = i18n.t('admin.beta_no_prs');
                this.betaPrSelect.appendChild(opt);
                this.betaPrSelect.disabled = true;
                this._resetBetaCommits();
                return;
            }

            const langLocale = i18n.lang === 'en' ? 'en-US' : 'nl-NL';
            prs.forEach(pr => {
                const opt = document.createElement('option');
                opt.value = pr.number;
                const dateStr = pr.updated_at ? new Date(pr.updated_at).toLocaleDateString(langLocale) : '';
                opt.textContent = `#${pr.number} - ${pr.title} (${pr.user || i18n.t('common.unknown')}${dateStr ? `, ${dateStr}` : ''})`;
                this.betaPrSelect.appendChild(opt);
            });
            this.betaPrSelect.disabled = false;
            this._handleBetaPrChange();
        } catch (error) {
            this.betaPrSelect.innerHTML = '';
            const opt = document.createElement('option');
            opt.value = '';
            opt.textContent = `${i18n.t('admin.beta_failed')}: ${error.message}`;
            this.betaPrSelect.appendChild(opt);
            this.betaPrSelect.disabled = true;
            this._resetBetaCommits();
        }
    }

    _resetBetaCommits() {
        if (!this.betaCommitSelect) return;
        this.betaCommits = [];
        this.betaCommitSelect.innerHTML = `<option value="">${i18n.t('admin.beta_loading_commits')}</option>`;
        this.betaCommitSelect.disabled = true;
        if (this.betaCommitDetails) this.betaCommitDetails.style.display = 'none';
        if (this.installBetaUpdateBtn) this.installBetaUpdateBtn.disabled = true;
    }

    async _handleBetaPrChange() {
        if (!this.betaPrSelect || !this.betaPrSelect.value) {
            this._resetBetaCommits();
            return;
        }
        this.betaCommitSelect.disabled = true;
        this.betaCommitSelect.innerHTML = `<option value="">${i18n.t('admin.beta_loading_commits')}</option>`;
        if (this.betaCommitDetails) this.betaCommitDetails.style.display = 'none';
        if (this.installBetaUpdateBtn) this.installBetaUpdateBtn.disabled = true;

        try {
            const data = await ApiAdmin.getBetaPrCommits(this.betaPrSelect.value);
            this.betaCommits = data.commits || [];
            this.betaCommitSelect.innerHTML = '';

            if (this.betaCommits.length === 0) {
                const opt = document.createElement('option');
                opt.value = '';
                opt.textContent = i18n.t('admin.beta_no_commits');
                this.betaCommitSelect.appendChild(opt);
                return;
            }

            const langLocale = i18n.lang === 'en' ? 'en-US' : 'nl-NL';
            this.betaCommits.forEach((c, index) => {
                const opt = document.createElement('option');
                opt.value = c.sha;
                let label = `[${c.sha.slice(0, 7)}] ${c.message}`;
                if (index === 0) {
                    label += ` - (${i18n.t('admin.beta_latest')})`;
                }
                if (c.date) {
                    label += ` (${new Date(c.date).toLocaleString(langLocale)})`;
                }
                opt.textContent = label;
                this.betaCommitSelect.appendChild(opt);
            });
            this.betaCommitSelect.selectedIndex = 0;
            this.betaCommitSelect.disabled = false;
            this._handleBetaCommitChange();
        } catch (error) {
            this.betaCommitSelect.innerHTML = '';
            const opt = document.createElement('option');
            opt.value = '';
            opt.textContent = `${i18n.t('admin.beta_failed')}: ${error.message}`;
            this.betaCommitSelect.appendChild(opt);
        }
    }

    _handleBetaCommitChange() {
        if (!this.betaCommitSelect) return;
        const selectedSha = this.betaCommitSelect.value;
        const item = this.betaCommits.find(c => c.sha === selectedSha);
        const langLocale = i18n.lang === 'en' ? 'en-US' : 'nl-NL';

        if (item) {
            if (this.betaCommitDetails) this.betaCommitDetails.style.display = 'block';
            if (this.betaSelectedSha) this.betaSelectedSha.textContent = item.sha;
            if (this.betaSelectedAuthor) this.betaSelectedAuthor.textContent = item.author || '-';
            if (this.betaSelectedDate) this.betaSelectedDate.textContent = item.date ? new Date(item.date).toLocaleString(langLocale) : '-';
            if (this.betaSelectedMsg) this.betaSelectedMsg.textContent = item.message || '-';
            if (this.installBetaUpdateBtn) this.installBetaUpdateBtn.disabled = false;
        } else {
            if (this.betaCommitDetails) this.betaCommitDetails.style.display = 'none';
            if (this.installBetaUpdateBtn) this.installBetaUpdateBtn.disabled = true;
        }
    }

    async _handleInstallBetaUpdate() {
        const pr = this.betaPrSelect ? this.betaPrSelect.value : '';
        const commit = this.betaCommitSelect ? this.betaCommitSelect.value : '';
        if (!pr || !commit) {
            await showAlertModal(i18n.t('admin.beta_no_selection'), i18n.t('warning.title'), 'fas fa-exclamation-circle text-warning');
            return;
        }

        const confirmed = await showConfirmModal({
            title: i18n.t('admin.beta_install_title'),
            message: i18n.t('admin.beta_install_confirm', { pr, commit: commit.slice(0, 7) }),
            confirmText: i18n.t('admin.beta_install'),
            confirmClass: 'btn-success',
            iconClass: 'fas fa-download text-success'
        });

        if (!confirmed) return;

        this.installBetaUpdateBtn.disabled = true;
        this.installBetaUpdateBtn.innerHTML = `<i class="fas fa-spinner fa-spin me-1"></i>${i18n.t('admin.updating')}`;
        this.betaAlert.style.display = 'none';

        try {
            const data = await ApiAdmin.applyBetaUpdate(pr, commit);
            this.betaAlert.className = 'alert alert-success mt-3 mb-0';
            this.betaAlert.textContent = `${data.message || i18n.t('admin.update_success')} ${i18n.t('admin.reloading_in_5s')}`;
            this.betaAlert.style.display = 'block';

            setTimeout(() => {
                window.location.reload();
            }, 5000);
        } catch (error) {
            this.betaAlert.className = 'alert alert-danger mt-3 mb-0';
            this.betaAlert.textContent = `${i18n.t('admin.update_failed')}: ${error.message}`;
            this.betaAlert.style.display = 'block';
            this.installBetaUpdateBtn.disabled = false;
            this.installBetaUpdateBtn.innerHTML = `<i class="fas fa-download me-1"></i>${i18n.t('admin.beta_install')}`;
        }
    }

    _handleDownloadBackup() {
        if (!ApiAdmin.downloadBackup) return;
        ApiAdmin.downloadBackup();
    }

    _showBackupVersionModal(fileName, commitInfo) {
        return new Promise((resolve) => {
            if (!this.backupVersionModalEl) {
                resolve('keep');
                return;
            }
            const versionLine = commitInfo && commitInfo.short
                ? `<div class="alert alert-secondary mt-3 mb-0"><strong>${i18n.t('admin.backup_version_from')}</strong>: <code>${commitInfo.short}</code> - ${commitInfo.message || ''}</div>`
                : '';
            if (this.backupVersionModalBody) {
                this.backupVersionModalBody.innerHTML = `
                    <p class="mb-2">${i18n.t('admin.backup_restore_question', { file: fileName })}</p>
                    ${versionLine}`;
            }

            const modal = bootstrap.Modal.getOrCreateInstance(this.backupVersionModalEl);
            const keepBtn = document.getElementById('backupKeepVersionBtn');
            const restoreBtn = document.getElementById('backupRestoreVersionBtn');

            let choice = 'keep';
            const handleKeep = () => { choice = 'keep'; modal.hide(); };
            const handleRestore = () => { choice = 'restore'; modal.hide(); };
            const onHide = () => {
                if (keepBtn) keepBtn.removeEventListener('click', handleKeep);
                if (restoreBtn) restoreBtn.removeEventListener('click', handleRestore);
                this.backupVersionModalEl.removeEventListener('hidden.bs.modal', onHide);
                resolve(choice);
            };

            if (keepBtn) keepBtn.addEventListener('click', handleKeep);
            if (restoreBtn) restoreBtn.addEventListener('click', handleRestore);
            this.backupVersionModalEl.addEventListener('hidden.bs.modal', onHide);
            modal.show();
        });
    }

    async _readBackupVersion(file) {
        try {
            const text = await file.text();
            const payload = JSON.parse(text);
            if (payload && payload.type === 'vulcanocraft_backup') {
                return payload.software_version || {};
            }
        } catch (err) {
            return { invalid: true };
        }
        return { invalid: true };
    }

    async _handleLoadBackup() {
        if (!this.backupUploadInput || !this.backupUploadInput.files.length) {
            await showAlertModal(i18n.t('admin.backup_no_file'), i18n.t('warning.title'), 'fas fa-exclamation-circle text-warning');
            return;
        }
        const file = this.backupUploadInput.files[0];

        const backupVersion = await this._readBackupVersion(file);
        if (backupVersion.invalid) {
            await showAlertModal(i18n.t('admin.backup_invalid_file'), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
            return;
        }

        const choice = await this._showBackupVersionModal(file.name, backupVersion);
        const restoreVersion = choice === 'restore';

        this.loadBackupBtn.disabled = true;
        this.loadBackupBtn.innerHTML = `<i class="fas fa-spinner fa-spin me-1"></i>${i18n.t('admin.backup_restoring')}`;
        this.backupAlert.style.display = 'none';

        try {
            const data = await ApiAdmin.uploadBackup(file, restoreVersion);
            const collections = Object.keys(data.restored_collections || {}).length;
            let message = i18n.t('admin.backup_success', { collections });
            if (data.version_restored) {
                message += ` ${i18n.t('admin.backup_version_restored', { commit: data.restored_commit || '' })}`;
            }
            this.backupAlert.className = 'alert alert-success mt-3 mb-0';
            this.backupAlert.textContent = `${message} ${i18n.t('admin.reloading_in_5s')}`;
            this.backupAlert.style.display = 'block';

            setTimeout(() => {
                window.location.reload();
            }, 5000);
        } catch (error) {
            this.backupAlert.className = 'alert alert-danger mt-3 mb-0';
            this.backupAlert.textContent = `${i18n.t('admin.backup_failed')}: ${error.message}`;
            this.backupAlert.style.display = 'block';
            this.loadBackupBtn.disabled = false;
            this.loadBackupBtn.innerHTML = `<i class="fas fa-upload me-1"></i>${i18n.t('admin.backup_upload')}`;
        }
    }

    async _handleAddCategory() {
        const name = this.newCategoryName.value.trim();
        if (!name) return;

        try {
            await ApiAdmin.addCategory(name);
            this.newCategoryName.value = '';
            this._loadCategories();
            this._loadPlugins(); // Refresh plugin category dropdowns
        } catch (error) {
            await showAlertModal(i18n.t('admin.add_cat_error', { error: error.message }), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
        }
    }

    async _handleRoleChange(selectElement) {
        const username = selectElement.dataset.username;
        const newRole = selectElement.value;
        try {
            await ApiAdmin.updateUserRole(username, newRole, selectElement.dataset.userId);
            this._loadUsers();
        } catch (error) {
            await showAlertModal(i18n.t('error.change_role'), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
        }
    }

    async _handleDeleteUser(button) {
        const username = button.dataset.username;
        const confirmed = await showConfirmModal({
            title: i18n.t('admin.delete_user_title'),
            message: i18n.t('admin.delete_user_confirm', { username }),
            confirmText: i18n.t('common.delete'),
            confirmClass: 'btn-danger',
            iconClass: 'fas fa-user-times text-danger'
        });

        if (confirmed) {
            try {
                await ApiAdmin.deleteUser(username, button.dataset.userId);
                this._loadUsers();
            } catch (error) {
                await showAlertModal(i18n.t('error.delete_user'), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
            }
        }
    }

    async _handleCategoryUpdate(inputElement) {
        const oldName = inputElement.dataset.name;
        const card = inputElement.closest('.card-body');
        const newName = card.querySelector(`.cat-name`).value.trim();
        if (!newName) {
            await showAlertModal(i18n.t('warning.cat_name_empty'), i18n.t('warning.title'), "fas fa-exclamation-circle text-warning");
            this._loadCategories();
            return;
        }

        const categoryData = {
            new_name: newName,
            image_url: card.querySelector(`.cat-image`).value.trim(),
            show_image: card.querySelector(`.cat-show`).checked,
            software: card.querySelector(`.cat-software`).value.trim(),
            version: card.querySelector(`.cat-version`).value.trim(),
        };

        try {
            await ApiAdmin.updateCategory(oldName, categoryData);
            if (oldName !== newName) {
                this._loadCategories();
                this._loadPlugins();
            }
        } catch (error) {
            await showAlertModal(i18n.t('admin.update_cat_error', { error: error.message }), i18n.t('common.error'), "fas fa-exclamation-triangle text-danger");
            this._loadCategories();
        }
    }

    async _handleDeleteCategory(button) {
        const name = button.dataset.name;
        const categoryPlugins = (this.pluginsCache || []).filter(p => p.category === name || (Array.isArray(p.categories) && p.categories.includes(name)));
        const pluginCount = categoryPlugins.length;

        let message = '';
        if (pluginCount > 0) {
            message = `<div class="alert alert-warning mb-3"><i class="fas fa-exclamation-triangle me-2"></i>${i18n.t('admin.delete_cat_warn', { count: pluginCount })}</div>${i18n.t('admin.delete_cat_confirm', { name })}`;
        } else {
            message = i18n.t('admin.delete_cat_confirm', { name });
        }

        const confirmed = await showConfirmModal({
            title: i18n.t('admin.delete_category_title'),
            message: message,
            confirmText: pluginCount > 0 ? i18n.t('admin.delete_inc_plugins') : i18n.t('common.delete'),
            confirmClass: 'btn-danger',
            iconClass: 'fas fa-trash-alt text-danger'
        });

        if (confirmed) {
            try {
                const res = await ApiAdmin.deleteCategory(name);
                this._loadCategories();
                this._loadPlugins();
                if (res && res.deleted_plugins_count !== undefined) {
                    const extra = res.deleted_plugins_count > 0 ? i18n.t('admin.cat_deleted_extra_plugins', { count: res.deleted_plugins_count }) : '';
                    await showAlertModal(i18n.t('admin.cat_deleted_success', { name, extra }), i18n.t('common.success'), 'fas fa-check-circle text-success');
                }
            } catch (error) {
                await showAlertModal(i18n.t('error.delete_cat') + `: ${error.message}`, i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
            }
        }
    }

    async _handlePluginUpdate(inputElement) {
        const url = inputElement.dataset.url;
        const card = inputElement.closest('.card-body');
        const pluginData = {
            title: card.querySelector('.plugin-title').value,
            author: card.querySelector('.plugin-author').value,
            category: card.querySelector('.plugin-category').value,
        };
        try {
            await ApiAdmin.updatePlugin(url, pluginData);
        } catch (error) {
            await showAlertModal(i18n.t('admin.update_plugin_error', { error: error.message }), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
            this._loadPlugins();
        }
    }

    async _handleDeletePlugin(button) {
        const url = button.dataset.url;
        const title = button.dataset.title;
        const confirmed = await showConfirmModal({
            title: i18n.t('admin.delete_plugin_title'),
            message: i18n.t('admin.delete_plugin_confirm', { title }),
            confirmText: i18n.t('common.delete'),
            confirmClass: 'btn-danger',
            iconClass: 'fas fa-trash-alt text-danger'
        });

        if (confirmed) {
            try {
                await ApiAdmin.deletePlugin(url);
                this._loadPlugins();
            } catch (error) {
                await showAlertModal(i18n.t('error.delete_plugin'), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
            }
        }
    }

    async _handleCheckUpdate() {
        if (!this.checkUpdateBtn) return;
        this.checkUpdateBtn.disabled = true;
        this.checkUpdateBtn.innerHTML = `<i class="fas fa-spinner fa-spin me-1"></i>${i18n.t('admin.checking')}`;
        this.updateAlert.style.display = 'none';

        const langLocale = i18n.lang === 'en' ? 'en-US' : 'nl-NL';

        try {
            const data = await ApiAdmin.checkUpdate();
            this.updateDetails.style.display = 'block';
            document.getElementById('currentCommit').textContent = data.current_commit || '-';
            document.getElementById('latestCommit').textContent = data.latest_commit || '-';
            document.getElementById('commitMessage').textContent = data.commit_message || '-';
            document.getElementById('commitDate').textContent = data.commit_date ? new Date(data.commit_date).toLocaleString(langLocale) : '-';

            if (data.github_error) {
                this.updateStatusBadge.className = 'badge bg-danger';
                this.updateStatusBadge.textContent = i18n.t('admin.check_failed');
                this.updateAlert.className = 'alert alert-warning mt-3 mb-0';
                this.updateAlert.textContent = `${i18n.t('admin.check_failed')}: ${data.github_error}`;
                this.updateAlert.style.display = 'block';
                this.applyUpdateBtn.style.display = 'none';
            } else if (data.update_available) {
                this.updateStatusBadge.className = 'badge bg-warning text-dark';
                this.updateStatusBadge.textContent = i18n.t('admin.update_available');
                if (this.currentRole === 'admin') {
                    this.applyUpdateBtn.style.display = 'inline-block';
                } else {
                    this.applyUpdateBtn.style.display = 'none';
                }
            } else {
                this.updateStatusBadge.className = 'badge bg-success';
                this.updateStatusBadge.textContent = i18n.t('admin.up_to_date');
                this.applyUpdateBtn.style.display = 'none';
            }

            this._populateRollbackHistory(data);
        } catch (error) {
            this.updateStatusBadge.className = 'badge bg-danger';
            this.updateStatusBadge.textContent = i18n.t('admin.check_failed');
            this.updateAlert.className = 'alert alert-danger mt-3 mb-0';
            this.updateAlert.textContent = `${i18n.t('admin.check_failed')}: ${error.message}`;
            this.updateAlert.style.display = 'block';
        } finally {
            this.checkUpdateBtn.disabled = false;
            this.checkUpdateBtn.innerHTML = `<i class="fas fa-search me-1"></i>${i18n.t('admin.check_updates')}`;
        }
    }

    _populateRollbackHistory(data) {
        if (!this.rollbackCommitSelect) return;
        this.commitHistory = data.history || [];
        this.rollbackCommitSelect.innerHTML = '';

        if (this.commitHistory.length === 0) {
            const opt = document.createElement('option');
            opt.value = '';
            opt.textContent = i18n.t('admin.loading_commit_history');
            this.rollbackCommitSelect.appendChild(opt);
            if (this.rollbackUpdateBtn) this.rollbackUpdateBtn.disabled = true;
            return;
        }

        const defaultTargetSha = data.full_previous_commit || '';
        let defaultSelectedIndex = -1;

        const langLocale = i18n.lang === 'en' ? 'en-US' : 'nl-NL';
        this.commitHistory.forEach((item, index) => {
            const opt = document.createElement('option');
            opt.value = item.sha;
            let label = `[${item.short_sha}] ${item.message} (${item.author}, ${new Date(item.date).toLocaleDateString(langLocale)})`;
            if (item.is_current) {
                label += ` - (${i18n.t('admin.current_version')})`;
            } else if (item.sha === defaultTargetSha) {
                label += ` - (${i18n.t('admin.previous_release')})`;
            }
            opt.textContent = label;
            this.rollbackCommitSelect.appendChild(opt);

            if (item.sha === defaultTargetSha && defaultSelectedIndex === -1) {
                defaultSelectedIndex = index;
            }
        });

        if (defaultSelectedIndex === -1 && this.commitHistory.length > 1) {
            if (this.commitHistory[0].is_current) {
                defaultSelectedIndex = 1;
            } else {
                defaultSelectedIndex = 0;
            }
        } else if (defaultSelectedIndex === -1) {
            defaultSelectedIndex = 0;
        }

        this.rollbackCommitSelect.selectedIndex = defaultSelectedIndex;
        this._handleRollbackSelectChange();
    }

    _handleRollbackSelectChange() {
        if (!this.rollbackCommitSelect) return;
        const selectedSha = this.rollbackCommitSelect.value;
        const item = this.commitHistory.find(c => c.sha === selectedSha);
        const langLocale = i18n.lang === 'en' ? 'en-US' : 'nl-NL';

        if (item) {
            this.selectedCommitDetails.style.display = 'block';
            this.rollbackSelectedSha.textContent = item.sha;
            this.rollbackSelectedAuthor.textContent = item.author || '-';
            this.rollbackSelectedDate.textContent = item.date ? new Date(item.date).toLocaleString(langLocale) : '-';
            this.rollbackSelectedMsg.textContent = item.message || '-';

            if (this.rollbackUpdateBtn) {
                this.rollbackUpdateBtn.disabled = (this.currentRole !== 'admin');
            }
        } else {
            this.selectedCommitDetails.style.display = 'none';
            if (this.rollbackUpdateBtn) {
                this.rollbackUpdateBtn.disabled = true;
            }
        }
    }

    async _handleApplyUpdate() {
        const confirmed = await showConfirmModal({
            title: i18n.t('admin.apply_update_title'),
            message: i18n.t('admin.apply_update_confirm'),
            confirmText: i18n.t('admin.apply_update'),
            confirmClass: 'btn-success',
            iconClass: 'fas fa-download text-success'
        });

        if (!confirmed) {
            return;
        }

        const syncToHost = this.syncToHostToggle ? this.syncToHostToggle.checked : false;

        this.applyUpdateBtn.disabled = true;
        this.checkUpdateBtn.disabled = true;
        if (this.rollbackUpdateBtn) this.rollbackUpdateBtn.disabled = true;
        this.applyUpdateBtn.innerHTML = `<i class="fas fa-spinner fa-spin me-1"></i>${i18n.t('admin.updating')}`;

        try {
            const data = await ApiAdmin.applyUpdate(syncToHost);
            this.updateAlert.className = 'alert alert-success mt-3 mb-0';
            this.updateAlert.textContent = `${data.message || i18n.t('admin.update_success')} ${i18n.t('admin.reloading_in_5s')}`;
            this.updateAlert.style.display = 'block';
            this.applyUpdateBtn.style.display = 'none';

            setTimeout(() => {
                window.location.reload();
            }, 5000);
        } catch (error) {
            this.updateAlert.className = 'alert alert-danger mt-3 mb-0';
            this.updateAlert.textContent = `${i18n.t('admin.update_failed')}: ${error.message}`;
            this.updateAlert.style.display = 'block';
            this.applyUpdateBtn.disabled = false;
            this.checkUpdateBtn.disabled = false;
            if (this.rollbackUpdateBtn) this.rollbackUpdateBtn.disabled = false;
            this.applyUpdateBtn.innerHTML = `<i class="fas fa-download me-1"></i>${i18n.t('admin.apply_update')}`;
        }
    }

    async _handleRollbackUpdate() {
        const selectedCommit = this.rollbackCommitSelect ? this.rollbackCommitSelect.value : '';
        if (!selectedCommit) {
            await showAlertModal(i18n.t('warning.select_commit'), i18n.t('warning.title'), 'fas fa-exclamation-circle text-warning');
            return;
        }

        const confirmed = await showConfirmModal({
            title: i18n.t('admin.rollback_title'),
            message: i18n.t('admin.rollback_confirm', { commit: selectedCommit.slice(0, 7) }),
            confirmText: i18n.t('admin.rollback_btn'),
            confirmClass: 'btn-warning',
            iconClass: 'fas fa-undo text-warning'
        });

        if (!confirmed) {
            return;
        }

        const syncToHost = this.rollbackSyncToHostToggle ? this.rollbackSyncToHostToggle.checked : false;

        if (this.rollbackUpdateBtn) this.rollbackUpdateBtn.disabled = true;
        if (this.checkUpdateBtn) this.checkUpdateBtn.disabled = true;
        if (this.applyUpdateBtn) this.applyUpdateBtn.disabled = true;
        if (this.rollbackUpdateBtn) this.rollbackUpdateBtn.innerHTML = `<i class="fas fa-spinner fa-spin me-1"></i>${i18n.t('admin.rolling_back')}`;
        this.rollbackAlert.style.display = 'none';

        try {
            const data = await ApiAdmin.rollbackUpdate(selectedCommit, syncToHost);
            this.rollbackAlert.className = 'alert alert-success mt-3 mb-0';
            this.rollbackAlert.textContent = `${data.message || i18n.t('admin.rollback_success')} ${i18n.t('admin.reloading_in_5s')}`;
            this.rollbackAlert.style.display = 'block';

            setTimeout(() => {
                window.location.reload();
            }, 5000);
        } catch (error) {
            this.rollbackAlert.className = 'alert alert-danger mt-3 mb-0';
            this.rollbackAlert.textContent = `${i18n.t('admin.rollback_failed')}: ${error.message}`;
            this.rollbackAlert.style.display = 'block';
            if (this.rollbackUpdateBtn) this.rollbackUpdateBtn.disabled = false;
            if (this.checkUpdateBtn) this.checkUpdateBtn.disabled = false;
            if (this.applyUpdateBtn) this.applyUpdateBtn.disabled = false;
            if (this.rollbackUpdateBtn) this.rollbackUpdateBtn.innerHTML = `<i class="fas fa-undo me-1"></i>${i18n.t('admin.rollback_btn')}`;
        }
    }

    _showAdminPanel() {
        this.loginForm.style.display = 'none';
        this.adminPanel.style.display = 'block';
        document.getElementById('adminRole').textContent = this.currentRole.toUpperCase();

        if (this.softwareUpdateSection) {
            this.softwareUpdateSection.style.display = (this.currentRole === 'admin') ? 'block' : 'none';
        }
        if (this.rollbackSection) {
            this.rollbackSection.style.display = (this.currentRole === 'admin') ? 'block' : 'none';
        }
        if (this.backupSection) {
            this.backupSection.style.display = (this.currentRole === 'admin') ? 'block' : 'none';
        }

        this._loadAllData();
        if (this.currentRole === 'admin') {
            this._handleCheckUpdate();
        }
    }

    _loadAllData() {
        this._loadSettings();
        this._loadUsers();
        this._loadCategories();
        this._loadPlugins();
    }

    async _loadSettings() {
        const data = await ApiAdmin.getSettings();
        this.registrationToggle.checked = data.registration_enabled;
        if (this.retentionDaysInput && data.retention_days !== undefined) {
            this.retentionDaysInput.value = data.retention_days;
        }
        if (this.betaTesterToggle) {
            this.betaTesterToggle.checked = Boolean(data.beta_tester_enabled);
            this._updateBetaSectionVisibility(Boolean(data.beta_tester_enabled));
        }
    }

    async _handleSaveRetentionDays() {
        const days = parseInt(this.retentionDaysInput.value, 10);
        if (isNaN(days) || days < 0) {
            await showAlertModal('Ongeldig aantal dagen', i18n.t('common.error'), 'fas fa-exclamation-circle text-warning');
            return;
        }
        try {
            const currentSettings = await ApiAdmin.getSettings();
            await ApiAdmin.updateSettings({ ...currentSettings, retention_days: days });
            await showAlertModal('Bewaartermijn succesvol opgeslagen!', i18n.t('common.success'), 'fas fa-check-circle text-success');
        } catch (error) {
            await showAlertModal(i18n.t('admin.save_settings_error'), i18n.t('common.error'), 'fas fa-exclamation-triangle text-danger');
        }
    }

    async _loadUsers(page) {
        if (page !== undefined) this.usersCurrentPage = page;
        const res = await ApiAdmin.getUsers({ page: this.usersCurrentPage, per_page: this.usersPerPage });
        const users = Array.isArray(res) ? res : (res.users || []);
        const total = Array.isArray(res) ? users.length : (res.total || 0);
        const totalPages = Array.isArray(res) ? 1 : (res.total_pages || 1);

        const userBadge = document.getElementById('userCountBadge');
        if (userBadge) {
            userBadge.innerHTML = `<i class="fas fa-users me-1"></i>${i18n.t('admin.total_label')}: ${total} ${total === 1 ? i18n.t('admin.user_singular') : i18n.t('admin.user_plural')}`;
        }
        if (users.length === 0) {
            this.usersGrid.innerHTML = `
                <div class="col-12 text-center my-3">
                    <div class="alert alert-info d-flex align-items-center justify-content-center" role="alert">
                        <img src="images/add-icon.png" class="warning-icon me-2" alt="" style="width: 24px; height: 24px;">
                        ${i18n.t('common.no_users')}
                    </div>
                </div>`;
        } else {
            this.usersGrid.innerHTML = users.map(user => this._renderUser(user)).join('');
        }
        this._renderPaginationControls(this.usersPaginationControls, this.usersCurrentPage, totalPages, (p) => this._loadUsers(p));
    }

    async _loadCategories() {
        const categories = await ApiAdmin.getCategories();
        this.categoriesCache = categories || [];
        const catBadge = document.getElementById('categoryCountBadge');
        if (catBadge) {
            catBadge.innerHTML = `<i class="fas fa-tags me-1"></i>${i18n.t('admin.total_label')}: ${categories.length} ${categories.length === 1 ? i18n.t('admin.category_singular') : i18n.t('admin.category_plural')}`;
        }
        if (categories.length === 0) {
            this.categoriesGrid.innerHTML = `
                <div class="col-12 text-center my-3">
                    <div class="alert alert-info d-flex align-items-center justify-content-center" role="alert">
                        <img src="images/add-icon.png" class="warning-icon me-2" alt="" style="width: 24px; height: 24px;">
                        ${i18n.t('common.no_categories')}
                    </div>
                </div>`;
        } else {
            this.categoriesGrid.innerHTML = categories.map(cat => this._renderCategory(cat)).join('');
        }
    }

    async _loadPlugins(page) {
        if (page !== undefined) this.pluginsCurrentPage = page;
        const [resPlugins, categories] = await Promise.all([
            ApiAdmin.getPlugins({ page: this.pluginsCurrentPage, per_page: this.pluginsPerPage }),
            ApiAdmin.getCategories()
        ]);
        const plugins = Array.isArray(resPlugins) ? resPlugins : (resPlugins.plugins || []);
        const total = Array.isArray(resPlugins) ? plugins.length : (resPlugins.total || 0);
        const totalPages = Array.isArray(resPlugins) ? 1 : (resPlugins.total_pages || 1);

        this.pluginsCache = plugins || [];
        this.categoriesCache = categories || [];
        const pluginBadge = document.getElementById('pluginCountBadge');
        if (pluginBadge) {
            pluginBadge.innerHTML = `<i class="fas fa-puzzle-piece me-1"></i>${i18n.t('admin.total_label')}: ${total} ${total === 1 ? i18n.t('common.plugin') : i18n.t('common.plugins')}`;
        }

        if (categories.length === 0) {
            this.categoriesGrid.innerHTML = `
                <div class="col-12 text-center my-3">
                    <div class="alert alert-info d-flex align-items-center justify-content-center" role="alert">
                        <img src="images/add-icon.png" class="warning-icon me-2" alt="" style="width: 24px; height: 24px;">
                        ${i18n.t('common.no_categories')}
                    </div>
                </div>`;
        } else {
            this.categoriesGrid.innerHTML = categories.map(cat => this._renderCategory(cat)).join('');
        }

        if (plugins.length === 0) {
            this.pluginsGrid.innerHTML = `
                <div class="col-12 text-center my-3">
                    <div class="alert alert-info d-flex align-items-center justify-content-center" role="alert">
                        <img src="images/add-icon.png" class="warning-icon me-2" alt="" style="width: 24px; height: 24px;">
                        ${i18n.t('common.no_plugins')}
                    </div>
                </div>`;
        } else {
            this.pluginsGrid.innerHTML = plugins.map(plugin => this._renderPlugin(plugin, categories)).join('');
        }
        this._renderPaginationControls(this.pluginsPaginationControls, this.pluginsCurrentPage, totalPages, (p) => this._loadPlugins(p));
    }

    _renderPaginationControls(container, currentPage, totalPages, onPageClick) {
        if (!container) return;
        if (totalPages <= 1) {
            container.innerHTML = `<li class="page-item active"><span class="page-link">1</span></li>`;
            return;
        }

        let html = '';
        const prevDisabled = currentPage <= 1 ? 'disabled' : '';
        html += `<li class="page-item ${prevDisabled}"><button class="page-link" data-page="${currentPage - 1}" aria-label="${i18n.t('pagination.previous')}">&laquo;</button></li>`;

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

        const nextDisabled = currentPage >= totalPages ? 'disabled' : '';
        html += `<li class="page-item ${nextDisabled}"><button class="page-link" data-page="${currentPage + 1}" aria-label="${i18n.t('pagination.next')}">&raquo;</button></li>`;

        container.innerHTML = html;

        container.querySelectorAll('button.page-link').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                const page = parseInt(btn.dataset.page, 10);
                if (page && page !== currentPage && page >= 1 && page <= totalPages) {
                    onPageClick(page);
                }
            });
        });
    }

    _renderUser(user) {
        const canEdit = this.currentRole === 'admin' && user.username !== 'admin';
        const roleOptions = ['user', 'co-admin', 'admin']
            .map(r => `<option value="${r}" ${user.role === r ? 'selected' : ''}>${r === 'user' ? i18n.t('admin.role_user') : (r === 'co-admin' ? i18n.t('admin.role_co-admin') : i18n.t('admin.role_admin'))}</option>`)
            .join('');

        const pluginWord = user.plugin_count === 1 ? i18n.t('common.plugin') : i18n.t('common.plugins');

        const webhookUrl = user.discord_webhook_url || '';
        const webhookEnabled = Boolean(user.discord_notifications_enabled);
        let webhookBadge = `<span class="badge bg-secondary mb-2" title="${i18n.t('admin.discord_not_configured') || 'Geen Discord Webhook'}"><i class="fab fa-discord me-1"></i>${i18n.t('admin.no_webhook') || 'Geen Webhook'}</span>`;
        if (webhookUrl) {
            if (webhookEnabled) {
                webhookBadge = `<span class="badge bg-success mb-2" title="${webhookUrl}"><i class="fab fa-discord me-1"></i>Discord Actief</span>`;
            } else {
                webhookBadge = `<span class="badge bg-warning text-dark mb-2" title="${webhookUrl}"><i class="fab fa-discord me-1"></i>Discord Uitgeschakeld</span>`;
            }
        }

        return `
            <div class="col-md-4 col-lg-3 mb-3">
                <div class="card h-100">
                    <div class="card-body text-center">
                        <i class="fas fa-user-circle" style="font-size: 3rem; color: #6c757d;"></i>
                        <h6 class="card-title mt-1 mb-1">${user.username}</h6>
                        <div class="d-flex justify-content-center flex-wrap gap-1 mb-2">
                            <span class="badge ${this._getRoleBadgeClass(user.role)}">${user.role}</span>
                            <span class="badge bg-primary"><i class="fas fa-puzzle-piece me-1"></i>${user.plugin_count} ${pluginWord}</span>
                        </div>
                        <div>${webhookBadge}</div>
                        ${webhookUrl ? `<div class="small text-muted text-truncate mb-2" style="font-size: 0.75rem;" title="${webhookUrl}">${webhookUrl}</div>` : ''}
                        ${canEdit ? `
                            <select class="form-select form-select-sm mb-2 user-role-select" data-username="${user.username}" data-user-id="${escapeHtml(user.id)}">${roleOptions}</select>
                            <button class="btn btn-danger btn-sm delete-user-btn" data-username="${user.username}" data-user-id="${escapeHtml(user.id)}"><i class="fas fa-trash me-1"></i>${i18n.t('common.delete')}</button>
                        ` : ''}
                    </div>
                </div>
            </div>`;
    }

    _renderCategory(category) {
        const safeCatName = escapeHtml(category.name);
        const catPluginsCount = (this.pluginsCache || []).filter(p => p.category === category.name || (Array.isArray(p.categories) && p.categories.includes(category.name))).length;
        const pluginWord = catPluginsCount === 1 ? i18n.t('common.plugin') : i18n.t('common.plugins');
        return `
            <div class="col-lg-6 mb-4">
                <div class="card h-100">
                    <div class="card-body" data-name="${safeCatName}">
                        <div class="d-flex justify-content-between align-items-center mb-3">
                            <div class="d-flex align-items-center gap-2">
                                <h5 class="card-title mb-0">${category.name}</h5>
                                <span class="badge bg-info text-dark" title="${i18n.t('admin.category_plugins_count')}"><i class="fas fa-puzzle-piece me-1"></i>${catPluginsCount} ${pluginWord}</span>
                            </div>
                            <button class="btn btn-danger btn-sm delete-category-btn" data-name="${safeCatName}"><i class="fas fa-trash"></i></button>
                        </div>
                        <input type="text" class="form-control form-control-sm mb-2 category-field cat-name" value="${category.name}" data-name="${safeCatName}">
                        <input type="text" class="form-control form-control-sm mb-2 category-field cat-image" value="${category.image_url || ''}" data-name="${safeCatName}" placeholder="${i18n.t('admin.image_url')}">
                        <div class="form-check form-switch mb-2">
                            <input class="form-check-input category-field cat-show" type="checkbox" ${category.show_image ? 'checked' : ''} data-name="${safeCatName}">
                            <label class="form-check-label">${i18n.t('admin.show_image')}</label>
                        </div>
                        <div class="row g-2">
                            <div class="col"><input type="text" class="form-control form-control-sm category-field cat-software" value="${category.software || ''}" data-name="${safeCatName}" placeholder="${i18n.t('admin.software')}"></div>
                            <div class="col"><input type="text" class="form-control form-control-sm category-field cat-version" value="${category.version || ''}" data-name="${safeCatName}" placeholder="${i18n.t('admin.version')}"></div>
                        </div>
                    </div>
                </div>
            </div>`;
    }

    _renderPlugin(plugin, categories) {
        const categoryOptions = categories.map(cat => `<option value="${cat.name}" ${plugin.category === cat.name ? 'selected' : ''}>${cat.name}</option>`).join('');
        return `
            <div class="col-md-6 mb-3">
                <div class="card">
                    <div class="card-body">
                        <div class="d-flex align-items-center mb-2">
                            <img src="${plugin.icon || '/images/plugin-placeholder.png'}" style="width: 40px; height: 40px; margin-right: 10px;" alt="icon" loading="lazy">
                            <div style="flex-grow: 1;">
                                <input type="text" class="form-control form-control-sm mb-1 plugin-field plugin-title" value="${plugin.title}" data-url="${plugin.url}">
                                <input type="text" class="form-control form-control-sm mb-1 plugin-field plugin-author" value="${plugin.author || i18n.t('common.unknown')}" data-url="${plugin.url}">
                                <select class="form-select form-select-sm plugin-field plugin-category" data-url="${plugin.url}">
                                    <option value="">${i18n.t('admin.no_category')}</option>${categoryOptions}
                                </select>
                            </div>
                        </div>
                        <button class="btn btn-danger btn-sm delete-plugin-btn" data-url="${plugin.url}" data-title="${plugin.title}"><i class="fas fa-trash me-1"></i>${i18n.t('common.delete')}</button>
                    </div>
                </div>
            </div>`;
    }

    _getRoleBadgeClass(role) {
        if (role === 'admin') return 'bg-danger';
        if (role === 'co-admin') return 'bg-warning text-dark';
        return 'bg-secondary';
    }
}

document.addEventListener('DOMContentLoaded', () => {
    const adminPage = new AdminPage();
    adminPage.init();
});
