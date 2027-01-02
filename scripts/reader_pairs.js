// A disclosure belongs to one translated paragraph. Never turn its links or
// selectable text into a button, or fold a whole fallback chunk by mistake.
const pairReader = (() => {
    const paragraphs = new Map();
    for (const row of content.querySelectorAll(':scope > .pair:not(.whole, .figure, .preserved, .notes)')) {
        const [source, translation] = row.children;
        if (!source?.matches('.src') || !translation?.matches('.tgt')) continue;
        if (![source, translation].every(side => side.firstElementChild?.matches('p:only-child') &&
                side.textContent.trim() && !side.querySelector('img, svg, video, audio, br'))) continue;
        paragraphs.set(row, null);
    }

    const label = readerLabel('Original', '原文', '原文', '原文', 'Original', 'Original', 'Original', '원문');
    function prepare() {
        const button = document.createElement('button');
        button.className = 'tb-show-original';
        button.type = 'button';
        button.setAttribute('aria-label', label);
        button.setAttribute('aria-expanded', 'false');
        return button;
    }

    function expand(button, open) {
        button.setAttribute('aria-expanded', String(open));
        button.parentElement.classList.toggle('tb-revealed', open);
    }

    // Reveal before the browser measures a footnote return link. A direct
    // fragment or a history traversal can arrive without a click.
    function reveal(hash) {
        if (!hash || !content.classList.contains('tb-demand')) return;
        let id;
        try { id = decodeURIComponent(hash.slice(1)); } catch (_) { return; }
        const target = document.getElementById(id);
        const source = target?.closest('.src');
        const button = paragraphs.get(source?.parentElement);
        if (!button || button.getAttribute('aria-expanded') === 'true') return;
        expand(button, true);
        return target;
    }
    window.addEventListener('hashchange', () => reveal(location.hash)?.scrollIntoView());
    content.addEventListener('click', e => {
        if (!content.classList.contains('tb-demand') || e.defaultPrevented ||
            e.button || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
        const link = e.target.closest('a');
        if (link) {
            if (link.matches('[href^="#"]') && !link.target && !link.hasAttribute('download')) reveal(link.hash);
            return;
        }
        const row = e.target.closest('.pair');
        const button = paragraphs.get(row);
        if (!button) return;
        if (e.target !== button && (!e.target.closest('.tgt') || !window.getSelection().isCollapsed ||
            e.target.closest('button, input, select, textarea, label, [contenteditable], [role="button"]'))) return;
        stopJump();
        expand(button, button.getAttribute('aria-expanded') !== 'true');
    });

    return {
        available: paragraphs.size > 0,
        setOnDemand(enabled) {
            if (!paragraphs.size || content.classList.contains('tb-demand') === enabled) return;
            for (const [row, button] of paragraphs) {
                if (enabled) {
                    const control = prepare();
                    paragraphs.set(row, control);
                    row.prepend(control);
                } else {
                    button.remove();
                    row.classList.remove('tb-revealed');
                    paragraphs.set(row, null);
                }
            }
            content.classList.toggle('tb-demand', enabled);
            reveal(location.hash);
        }
    };
})();
