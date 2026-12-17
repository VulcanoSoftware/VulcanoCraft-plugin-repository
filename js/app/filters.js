import UI from './ui.js';
import i18n from './i18n.js';

class Filters {
    constructor(onFilterChange) {
        this.onFilterChange = onFilterChange;

        this.searchInput = document.getElementById('searchInput');
        this.versionFilter = document.getElementById('versionFilter');
        this.sortSelect = document.getElementById('sortSelect');
        this.platformFilters = document.querySelectorAll('.platform-filter');
        this.loaderFiltersContainer = document.getElementById('loaderFilters');
        this.categorySidebar = document.getElementById('categorySidebar');
        this.resetButton = document.getElementById('resetFilters');
        this.includeExcludeSwitch = document.getElementById('includeExcludeSwitch');
        this.categoryIncludeExcludeSwitch = document.getElementById('categoryIncludeExcludeSwitch');

        this._addEventListeners();
        this._setupPlatformLoadersCheckboxes();
    }

    _addEventListeners() {
        this.searchInput.addEventListener('input', this._debounce(() => this.applyFilters(), 300));
        this.versionFilter.addEventListener('change', () => this.applyFilters());
        if (this.sortSelect) this.sortSelect.addEventListener('change', () => this.applyFilters());
        this.platformFilters.forEach(filter => filter.addEventListener('change', () => this.applyFilters()));
        this.loaderFiltersContainer.addEventListener('change', (e) => {
            if (e.target.classList.contains('loader-filter')) this.applyFilters();
        });
        this.categorySidebar.addEventListener('click', (e) => {
            const item = e.target.closest('.category-item');
            if (item) {
                const activeItem = this.categorySidebar.querySelector('.active');
                if (activeItem) activeItem.classList.remove('active');
                item.classList.add('active');
                this.applyFilters();
            }
        });
        this.resetButton.addEventListener('click', () => this.reset());
        const updateSwitchLabel = (sw) => {
            if (sw) {
                const label = document.querySelector(`label[for=${sw.id}]`);
                if (label) {
                    label.textContent = sw.checked ? i18n.t('filters.include') : i18n.t('filters.exclude');
                }
            }
        };

        if (this.includeExcludeSwitch) {
            this.includeExcludeSwitch.addEventListener('change', () => {
                updateSwitchLabel(this.includeExcludeSwitch);
                this.applyFilters();
            });
        }
        if (this.categoryIncludeExcludeSwitch) {
            this.categoryIncludeExcludeSwitch.addEventListener('change', () => {
                updateSwitchLabel(this.categoryIncludeExcludeSwitch);
                this.applyFilters();
            });
        }
    }

    _setupPlatformLoadersCheckboxes() {
        const checkAll = (selector, checked) => {
            document.querySelectorAll(selector).forEach(checkbox => checkbox.checked = checked);
            this.applyFilters();
        };

        const checkPlatforms = document.getElementById('checkAllPlatforms');
        const uncheckPlatforms = document.getElementById('uncheckAllPlatforms');
        const checkLoaders = document.getElementById('checkAllLoaders');
        const uncheckLoaders = document.getElementById('uncheckAllLoaders');

        if (checkPlatforms) checkPlatforms.addEventListener('click', () => checkAll('.platform-filter', true));
        if (uncheckPlatforms) uncheckPlatforms.addEventListener('click', () => checkAll('.platform-filter', false));
        if (checkLoaders) checkLoaders.addEventListener('click', () => checkAll('.loader-filter', true));
        if (uncheckLoaders) uncheckLoaders.addEventListener('click', () => checkAll('.loader-filter', false));
    }

    getFilterParams() {
        const activeCategoryEl = this.categorySidebar.querySelector('.active');
        const selectedCategory = activeCategoryEl ? activeCategoryEl.dataset.category : '';
        const loaderCheckboxes = document.querySelectorAll('.loader-filter');

        return {
            search: this.searchInput.value.trim(),
            version: this.versionFilter.value,
            sort: this.sortSelect ? this.sortSelect.value : 'name_asc',
            platforms: this._getSelectedValues('.platform-filter'),
            loaders: loaderCheckboxes.length > 0 ? this._getSelectedValues('.loader-filter') : undefined,
            category: selectedCategory,
            include: this.includeExcludeSwitch ? this.includeExcludeSwitch.checked : true,
            categoryInclude: this.categoryIncludeExcludeSwitch ? this.categoryIncludeExcludeSwitch.checked : true
        };
    }

    applyFilters(resetPage = true) {
        const filterParams = this.getFilterParams();
        this.onFilterChange(filterParams, resetPage);
    }

    reset() {
        this.searchInput.value = '';
        this.versionFilter.value = '';
        if (this.sortSelect) this.sortSelect.value = 'name_asc';
        this.platformFilters.forEach(cb => cb.checked = true);
        document.querySelectorAll('.loader-filter').forEach(cb => cb.checked = true);
        const activeItem = this.categorySidebar.querySelector('.active');
        if (activeItem) activeItem.classList.remove('active');
        const defaultCatItem = this.categorySidebar.querySelector('[data-category=""]');
        if (defaultCatItem) defaultCatItem.classList.add('active');
        if (this.includeExcludeSwitch) this.includeExcludeSwitch.checked = true;
        if (this.categoryIncludeExcludeSwitch) this.categoryIncludeExcludeSwitch.checked = true;

        [this.includeExcludeSwitch, this.categoryIncludeExcludeSwitch].forEach(sw => {
            if (sw) {
                const switchLabel = document.querySelector(`label[for=${sw.id}]`);
                if (switchLabel) {
                    switchLabel.textContent = i18n.t('filters.include');
                }
            }
        });

        this.applyFilters();

        this.resetButton.style.transform = 'scale(0.95)';
        setTimeout(() => this.resetButton.style.transform = 'scale(1)', 150);
    }

    _getSelectedValues(selector) {
        return Array.from(document.querySelectorAll(`${selector}:checked`)).map(cb => cb.value);
    }

    _getPlatformFromUrl(url) {
        if (!url) return 'unknown';
        try {
            const host = new URL(url, 'https://vulcanocraft.invalid').hostname.toLowerCase();
            const matches = (domain) => host === domain || host.endsWith('.' + domain);
            if (matches('hangar.papermc.io')) return 'hangar';
            if (matches('spigotmc.org')) return 'spigot';
            if (matches('modrinth.com')) return 'modrinth';
            if (matches('dev.bukkit.org')) return 'bukkitdev';
            if (matches('github.com')) return 'github';
            if (matches('curseforge.com')) return 'curseforge';
            if (matches('planetminecraft.com')) return 'planetminecraft';
            return 'unknown';
        } catch (e) {
            return 'unknown';
        }
    }

    _debounce(func, wait) {
        let timeout;
        return (...args) => {
            clearTimeout(timeout);
            timeout = setTimeout(() => func.apply(this, args), wait);
        };
    }
}

export default Filters;
