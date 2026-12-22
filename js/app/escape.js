// Everything that comes from users, plugin sites or files goes through these
// before it is put in HTML (innerHTML, showAlertModal, showConfirmModal).

export function escapeHtml(value) {
    return String(value ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;')
        // The browser would turn it into a newline, and the name no longer matches.
        .replace(/\r/g, '&#13;');
}

/** Only web links; plugin data must not be able to put a javascript: link on a page. */
export function safeUrl(value) {
    return /^https?:\/\//i.test(String(value || '')) ? String(value) : '';
}
