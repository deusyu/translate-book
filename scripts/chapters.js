// The outline chooses one heading level. The browser knows the exact block
// boundaries after parsing, including paired rows and any fallback rendering.
(() => {
    const links = sidebar.querySelectorAll('li[data-tb-chapter] > a');
    if (links.length < 2) return;
    // Hiding element ranges cannot isolate unwrapped body text.
    if (Array.from(content.childNodes).some(n => n.nodeType === 3 && n.textContent.trim())) return;
    const blocks = Array.from(content.children);
    const index = new Map(blocks.map((block, i) => [block, i]));
    function blockOf(element) {
        while (element && element.parentElement !== content) element = element.parentElement;
        return index.get(element);
    }
    function headingOf(block) {
        const h = block.matches('.pair') ? block.querySelector(
            ':scope > .tgt > :first-child, :scope.preserved > .src > :first-child') : block;
        return h && h.matches('h1,h2,h3') ? h : null;
    }
    const chapters = [];
    const clean = node => node.textContent.trim().replace(/\s+/g, ' ');
    const title = document.title.replace(/\s+/g, ' ').trim();
    for (const link of links) {
        const block = document.getElementById(link.getAttribute('href').slice(1));
        // Never cut inside a list, a quotation, or a row that lost its pairing.
        if (!index.has(block) || !headingOf(block)) continue;
        if (block.matches('.pair.whole') && block.querySelectorAll('.tgt h1,.tgt h2,.tgt h3').length > 1) return;
        const start = index.get(block);
        if (chapters.length && chapters[chapters.length - 1].start >= start) return;
        let label = clean(link);
        if (!label || label === title) continue;
        // Some editions print the chapter number and title on separate lines.
        if (/^(?:[IVX]+|\d+|第.{1,8}[章回])$/.test(label)) {
            const next = blocks[start + 1];
            const caption = next && (next.matches('p') ? next : next.querySelector(':scope > .tgt > p:only-child'));
            if (caption && clean(caption).length <= 48 && !/[.。！？!?]$/.test(clean(caption))) {
                label += ' · ' + clean(caption);
            }
        }
        chapters.push({start, link, label});
    }
    if (chapters.length < 2) return;

    const language = document.documentElement.lang;
    const labels = {
        zh: ['连续阅读', '按章阅读', '上一章', '下一章'],
        'zh-Hant': ['連續閱讀', '按章閱讀', '上一章', '下一章'],
        en: ['Continuous', 'Chapters', 'Previous', 'Next'],
        fr: ['En continu', 'Par chapitre', 'Précédent', 'Suivant'],
        de: ['Fortlaufend', 'Kapitel', 'Zurück', 'Weiter'],
        es: ['Continuo', 'Por capítulos', 'Anterior', 'Siguiente'],
        ja: ['連続表示', '章ごと', '前の章', '次の章'],
        ko: ['이어 읽기', '장별 읽기', '이전 장', '다음 장']
    };
    const [continuous, chapter, prev, next] = labels[
        /^zh-(TW|HK|MO|Hant)/i.test(language) ? 'zh-Hant' : language.split('-')[0].toLowerCase()
    ] || labels.en;

    // Keep title and credits with the first section. A named preface can
    // stand on its own, even above the selected chapter level.
    const header = blocks[0].matches('header.book-title,header#title-block-header') ? blocks[0] : null;
    const first = header ? 1 : 0;
    const bookHeading = headingOf(blocks[first]);
    if (header && bookHeading && clean(bookHeading) === title) {
        header.classList.add('tb-duplicate');
        const entry = sidebar.querySelector('a');
        if (entry && header.contains(document.getElementById(entry.getAttribute('href').slice(1)))) {
            entry.parentElement.hidden = true;
        }
    }
    for (const {link, label} of chapters) link.textContent = label;
    // A part heading and its introduction belong to the first chapter of
    // that part, never to the end of the previous one.
    const level = headingOf(blocks[chapters[0].start]).tagName;
    if (level !== 'H1') {
        for (let n = chapters.length - 1; n > 0; n--) {
            for (let i = chapters[n - 1].start + 1; i < chapters[n].start; i++) {
                const heading = headingOf(blocks[i]);
                if (heading && heading.tagName < level) {
                    chapters[n].start = i;
                    break;
                }
            }
        }
    }
    if (chapters[0].start > first) {
        const link = Array.from(sidebar.querySelectorAll('a')).find(a => {
            const i = blockOf(document.getElementById(a.getAttribute('href').slice(1)));
            return i >= first && i < chapters[0].start && clean(a) !== title &&
                /^(preface|foreword|introduction|序|前言|序言|导言|導言|はじめに)$/i.test(clean(a));
        });
        if (link) chapters.unshift({start: first, link, label: clean(link)});
    }
    chapters[0].start = first;
    const owner = [];
    let cursor = 0;
    for (let i = 0; i < blocks.length; i++) {
        if (cursor + 1 < chapters.length && i >= chapters[cursor + 1].start) cursor++;
        owner.push(cursor);
    }

    function element(tag, cls, text) {
        const node = document.createElement(tag);
        node.className = cls;
        if (text) node.textContent = text;
        return node;
    }
    function button(cls, label, action) {
        const node = element('button', cls, label);
        node.type = 'button';
        node.addEventListener('click', action);
        return node;
    }
    const menus = [];
    function modeMenu() {
        const menu = element('div', 'tb-modes');
        menu.append(button('tb-all', continuous, () => switchMode(false)),
                    button('tb-one', chapter, () => switchMode(true)));
        menus.push(menu);
        return menu;
    }
    const toolbar = element('div', 'tb-reader');
    toolbar.append(element('span', 'tb-running-title', title), modeMenu());
    const toc = sidebar.querySelector('h3');
    toc.after(modeMenu());

    function navigation() {
        const nav = element('nav', 'tb-turn');
        nav.setAttribute('aria-label', chapter);
        const center = button('tb-contents', toc.textContent, toggleToc);
        center.append(element('span', 'tb-count'));
        nav.append(element('a', 'tb-prev'), center, element('a', 'tb-next'));
        return nav;
    }
    const top = navigation(), bottom = navigation();
    content.prepend(toolbar, top);
    content.append(bottom);
    function direction(link, target, name) {
        link.hidden = !target;
        if (!target) return;
        link.href = target.link.getAttribute('href');
        link.title = target.label;
        link.setAttribute('aria-label', name + ' · ' + target.label);
        link.replaceChildren(element('span', 'tb-long', target.label), element('span', 'tb-short', name));
    }

    let active = 0, paged = false;
    function show(page, single) {
        paged = single;
        active = page;
        content.classList.toggle('tb-paged', single);
        for (const menu of menus) {
            menu.firstChild.setAttribute('aria-pressed', String(!single));
            menu.lastChild.setAttribute('aria-pressed', String(single));
        }
        for (let i = first; i < blocks.length; i++) {
            blocks[i].classList.toggle('tb-away', single && owner[i] !== page);
        }
        for (const {link} of chapters) link.removeAttribute('aria-current');
        if (single) chapters[page].link.setAttribute('aria-current', 'location');
        for (const nav of [top, bottom]) {
            direction(nav.firstChild, chapters[page - 1], prev);
            direction(nav.lastChild, chapters[page + 1], next);
            nav.querySelector('.tb-count').textContent = (page + 1) + ' / ' + chapters.length;
        }
    }

    // Store a paragraph and its offset, since an absolute scroll position
    // changes when the chapters above it disappear or text reflows.
    function position() {
        let lo = paged ? chapters[active].start : first;
        let hi = paged && chapters[active + 1] ? chapters[active + 1].start : blocks.length;
        if (!scrollY) return {i: lo, offset: null};
        // Scroll positions are rounded to pixels. A chapter may begin a
        // fraction below the viewport edge, after its predecessor has ended.
        hi--;
        while (lo < hi) {
            const mid = Math.floor((lo + hi) / 2);
            if (blocks[mid].getBoundingClientRect().bottom <= 1) lo = mid + 1;
            else hi = mid;
        }
        return {i: lo, offset: blocks[lo].getBoundingClientRect().top};
    }
    function restore(pos) {
        const y = pos.offset === null ? 0 : scrollY + blocks[pos.i].getBoundingClientRect().top - pos.offset;
        window.scrollTo({top: y, behavior: 'instant'});
    }
    const key = 'tb-reading:' + location.pathname + ':' + title;
    function save() {
        try { localStorage.setItem(key, JSON.stringify({...position(), paged, hash: location.hash})); }
        catch (_) { /* Local files and private windows may deny storage. */ }
    }
    function switchMode(single) {
        const pos = position();
        if (paged && active && !single && pos.offset === null) pos.offset = 0;
        const fromPanel = sidebar.classList.contains('active');
        if (fromPanel) closeToc();
        show(owner[pos.i], single);
        restore(pos);
        if (fromPanel) toggle.focus({preventScroll: true});
        save();
    }

    // Resolve the actual target, including a subheading, a footnote or a
    // backlink in either language. Native fragments retain back/forward.
    function follow() {
        let target;
        try { target = document.getElementById(decodeURIComponent(location.hash.slice(1))); }
        catch (_) { return; }
        const i = blockOf(target);
        if (!paged || (location.hash && i === undefined)) return;
        const page = owner[i] || 0;
        const turning = document.activeElement.closest('.tb-turn');
        if (page !== active) show(page, true);
        if (!target || (header && header.contains(target)) ||
                blocks[i].id === chapters[page].link.getAttribute('href').slice(1)) {
            window.scrollTo({top: 0, behavior: 'instant'});
            if (turning) top.querySelector('.tb-contents').focus({preventScroll: true});
        } else {
            target.scrollIntoView({behavior: 'instant'});
        }
    }
    let saved;
    try { saved = JSON.parse(localStorage.getItem(key)); } catch (_) {}
    if (!saved || !Number.isInteger(saved.i) || !blocks[saved.i] ||
            !(saved.offset === null || Number.isFinite(saved.offset))) saved = null;
    show(saved ? owner[saved.i] : 0, !!saved && saved.paged === true);
    const reloading = performance.getEntriesByType('navigation')[0]?.type === 'reload';
    if (saved && (!location.hash || (reloading && saved.hash === location.hash))) {
        try { history.scrollRestoration = 'manual'; } catch (_) {}
        window.addEventListener('load', () => restore(saved), {once: true});
    } else if (location.hash) follow();
    window.addEventListener('hashchange', follow);
    // Selecting the current fragment a second time produces no hashchange.
    document.addEventListener('click', e => {
        const link = e.target.closest('a[href^="#"]');
        if (paged && link && link.hash === location.hash && !e.defaultPrevented &&
                !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) {
            e.preventDefault();
            follow();
        }
    });
    window.addEventListener('pagehide', save);
    document.addEventListener('visibilitychange', () => { if (document.hidden) save(); });
})();
