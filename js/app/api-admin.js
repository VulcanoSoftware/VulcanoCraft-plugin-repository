class ApiAdmin {
    async _fetch(url, options = {}) {
        try {
            const response = await fetch(url, options);
            if (!response.ok) {
                const errorData = await response.json().catch(() => ({ error: `Server responded with status: ${response.status}` }));
                throw new Error(errorData.error || `Server responded with status: ${response.status}`);
            }
            return response.json();
        } catch (error) {
            console.error(`Fetch error for ${url}:`, error);
            throw error;
        }
    }

    checkSession() {
        return this._fetch('/admin/check-session');
    }

    login(username, password) {
        return this._fetch('/admin/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password }),
        });
    }

    logout() {
        return this._fetch('/admin/logout', { method: 'POST' });
    }

    getSettings() {
        return this._fetch('/admin/settings');
    }

    updateSettings(settings) {
        return this._fetch('/admin/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(settings),
        });
    }

    getUsers(params = {}) {
        const query = new URLSearchParams(params).toString();
        return this._fetch(query ? `/admin/users?${query}` : '/admin/users');
    }

    // id: the account id from getUsers(), so the change only applies to
    // the account that was shown (not a new one with the same name).
    updateUserRole(username, role, id) {
        return this._fetch(`/admin/users/${username}/role`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ role, id }),
        });
    }

    deleteUser(username, id) {
        const query = new URLSearchParams({ id: id || '' }).toString();
        return this._fetch(`/admin/users/${username}?${query}`, { method: 'DELETE' });
    }

    getCategories() {
        return this._fetch('/admin/categories');
    }

    addCategory(name) {
        return this._fetch('/admin/categories', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name }),
        });
    }

    updateCategory(oldName, categoryData) {
        return this._fetch(`/admin/categories/${oldName}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(categoryData),
        });
    }

    deleteCategory(name) {
        return this._fetch(`/admin/categories/${name}`, { method: 'DELETE' });
    }

    getPlugins(params = {}) {
        const query = new URLSearchParams(params).toString();
        return this._fetch(query ? `/admin/plugins?${query}` : '/admin/plugins');
    }

    // The owner is part of the plugin: others can have the same URL.
    updatePlugin(url, owner, pluginData) {
        return this._fetch(`/admin/plugins/${encodeURIComponent(url)}/details?owner=${encodeURIComponent(owner)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(pluginData),
        });
    }

    deletePlugin(url, owner) {
        return this._fetch(`/admin/plugins/${encodeURIComponent(url)}?owner=${encodeURIComponent(owner)}`, { method: 'DELETE' });
    }

    checkUpdate() {
        return this._fetch('/admin/update/check');
    }

    applyUpdate(syncToHost = false) {
        return this._fetch('/admin/update/apply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ sync_to_host: syncToHost }),
        });
    }

    rollbackUpdate(commit = '', syncToHost = false) {
        return this._fetch('/admin/update/rollback', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ commit, sync_to_host: syncToHost }),
        });
    }

    getBetaPrs() {
        return this._fetch('/admin/beta/prs');
    }

    getBetaPrCommits(pr) {
        return this._fetch(`/admin/beta/prs/${pr}/commits`);
    }

    applyBetaUpdate(pr, commit, syncToHost = false) {
        return this._fetch('/admin/update/apply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ pr, commit, sync_to_host: syncToHost }),
        });
    }

    downloadBackup() {
        window.location.href = '/admin/backup/download';
    }

    async uploadBackup(file, restoreVersion = false) {
        const form = new FormData();
        form.append('backup_file', file);
        form.append('restore_version', restoreVersion ? 'true' : 'false');
        try {
            const response = await fetch('/admin/backup/upload', {
                method: 'POST',
                body: form,
            });
            if (!response.ok) {
                const errorData = await response.json().catch(() => ({ error: `Server responded with status: ${response.status}` }));
                throw new Error(errorData.error || `Server responded with status: ${response.status}`);
            }
            return response.json();
        } catch (error) {
            console.error('Fetch error for /admin/backup/upload:', error);
            throw error;
        }
    }
}

export default new ApiAdmin();
