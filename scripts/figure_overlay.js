// Experimental. The underlying image and complete source/translation table stay intact.
(() => {
    const plans = JSON.parse(document.getElementById('tb-figure-layout').textContent);
    const originals = JSON.parse(document.getElementById('tb-originals').textContent);
    const language = document.documentElement.lang;
    const strings = {
        zh: ['图内译文', '局部译文', '原图', '放大', '还原大小', '保存原图',
             '图内可试读 {n}/{m} 条。其余文字无法可靠定位或放入原位，完整对照见图下。',
             '无法可靠定位或放入译文，已保留原图。请查看图下对照。',
             '图内排版不可用。已保留原图和图下对照。',
             '重复出现的文字有几处仍保留原文，请对照原图查看。'],
        'zh-Hant': ['圖內譯文', '局部譯文', '原圖', '放大', '還原大小', '儲存原圖',
             '圖內可試讀 {n}/{m} 條。其餘文字無法可靠定位或放入原位，完整對照見圖下。',
             '無法可靠放置譯文，已保留原圖。請查看圖下對照。',
             '圖內排版不可用。已保留原圖與圖下對照。',
             '重複出現的文字有幾處仍保留原文，請對照原圖查看。'],
        ja: ['図内の訳文', '一部の訳文', '原図', '拡大', '元のサイズ', '原図を保存',
             '図内に配置できる訳は {n}/{m} 件です。すべての訳は下の表をご覧ください。',
             '訳文を安全に配置できないため、原図と下の対訳表を表示しています。',
             '図内に訳文を配置できません。下の対訳表をご覧ください。',
             '同じ文字が繰り返される箇所の一部に原文が残っています。原図と見比べてください。'],
        en: ['Translated', 'Partial translation', 'Original', 'Zoom in', 'Reset zoom', 'Save original',
             'Only {n} of {m} labels could be placed reliably. See the full table below.',
             'Labels could not be placed reliably. See the original and the table below.',
             'In-image layout unavailable. See the original and the table below.',
             'Some occurrences of repeated labels remain untranslated. Check against the original.']
    };
    const ui = strings[/^zh-(TW|HK|Hant)/i.test(language) ? 'zh-Hant' : language.split('-')[0]] || strings.en;
    function node(tag, cls, text) {
        const element = document.createElement(tag);
        element.className = cls;
        if (text) element.textContent = text;
        return element;
    }

    // Measure with the installed font. Try one natural break before reducing the
    // font size, and reject a label altogether if it still cannot fit.
    function fit(box, text, width) {
        const [index, x, y, w, h, font, background, ink] = box;
        const region = node('span', '');
        region.dataset.index = index;
        const value = node('b', '', text);
        region.append(value);
        Object.assign(region.style, {
            left: x/width*100+'%', top: y/width*100+'cqw', width: w/width*100+'%',
            height: h/width*100+'cqw', color: ink, backgroundColor: background
        });
        return {region, place() {
            const lines = [text];
            // Keep a parenthetical together and prefer word boundaries to
            // splitting East Asian character pairs. Do not split surrogate pairs.
            const breaks = [];
            for (let i=1; i<text.length; i++) {
                const rank = /[（(]/.test(text[i]) ? 0 : /\s/.test(text[i]) ? 1 :
                    /[\u3040-\u30ff\u3400-\u9fff]{2}/.test(text.slice(i-1,i+1)) ? 2 : -1;
                if (rank>=0) breaks.push([rank,Math.abs(i-text.length/2),i]);
            }
            for (const [,,i] of breaks.sort((a,b) => a[0]-b[0] || a[1]-b[1]).slice(0,3)) {
                lines.push(text.slice(0,i).trim()+'\n'+text.slice(i).trim());
            }
            for (const ratio of [1, 0.9, 0.8]) {
                region.style.fontSize = (font * ratio / width * 100)+'cqw';
                for (const line of lines) {
                    value.textContent = line;
                    const a = region.getBoundingClientRect(), b = value.getBoundingClientRect();
                    if (a.width > 0 && b.width <= a.width + 0.25 && b.height <= a.height + 0.25) return true;
                }
            }
            region.remove();
            return false;
        }};
    }

    function setup(table, plan) {
        // A group of images can share a paragraph and a separate caption.
        // Stay within this block (and language column), checking the exact URL.
        let figure = table.previousElementSibling;
        while (figure && figure.matches('.figure-text')) figure = figure.previousElementSibling;
        if (figure && figure.matches('p,figcaption') && !figure.querySelector('img')) {
            figure = figure.previousElementSibling;
        }
        if (!figure) return;
        const images = figure.matches('img') ? [figure] : figure.querySelectorAll('img');
        const src = new URL(table.dataset.image, document.baseURI).href;
        const image = [...images].find(img => img.src === src && !img.closest('a, .tb-stage'));
        if (!image || !image.complete || !image.naturalWidth) return;
        const notice = node('div', 'tb-warning');
        const bar = node('div', 'tb-controls'), modes = node('div','tb-figure-modes'), actions = node('div','');
        const view = node('span','tb-view'), stage = node('span','tb-stage'), layer = node('span','tb-words');
        const off = node('button','tb-original',ui[2]), on = node('button','tb-translated',ui[0]);
        const zoom = node('button','tb-magnify',ui[3]), save = node('a','tb-save',ui[5]);
        const width = image.naturalWidth;
        const rows = Array.from(table.querySelectorAll('tbody tr'), row => [...row.cells].map(td => td.textContent.trim()));
        const changed = new Set(rows.map(([a,b],i) => a!==b && b ? i+1 : 0).filter(Boolean));
        if (!changed.size) return;
        notice.hidden = true;
        figure.before(notice, bar);
        image.before(view);
        view.append(stage);
        stage.append(image,layer);
        // Chapter navigation indexed the original blocks before image load.
        // Only new siblings at the book root need to follow the figure.
        if (bar.parentElement.matches('main')) {
            const siblings = figure === image ? [notice, bar, view] : [notice, bar];
            function syncChapter() {
                const away = figure.classList.contains('tb-away');
                for (const el of siblings) el.classList.toggle('tb-away', away);
            }
            syncChapter();
            new MutationObserver(syncChapter).observe(figure, {attributeFilter: ['class']});
        }
        stage.style.setProperty('--tb-width',width*1.65+'px');
        layer.setAttribute('aria-hidden','true');
        actions.append(zoom,save);
        const original = originals[plan.download];
        save.href = original || image.src;
        if (original || location.protocol !== 'file:') {
            save.download = decodeURIComponent(table.dataset.image.split('/').pop());
        } else {
            save.target = '_blank';
            save.rel = 'noopener';
            save.textContent = {zh:'打开原图', ja:'原図を開く'}[language.split('-')[0]] || 'Open original';
        }
        zoom.type = on.type = off.type = 'button';
        bar.append(modes,actions);
        function magnify(active) {
            if (active) {
                stage.style.setProperty('--tb-zoom', Math.max(width, stage.clientWidth * 2)+'px');
                view.tabIndex = 0;
            } else {
                view.removeAttribute('tabindex');
                view.scrollTo(0,0);
            }
            view.classList.toggle('tb-zoom', active);
            zoom.textContent = active ? ui[4] : ui[3];
            zoom.setAttribute('aria-pressed', String(active));
        }
        zoom.setAttribute('aria-pressed','false');
        zoom.onclick = () => magnify(!view.classList.contains('tb-zoom'));
        function escape(event) {
            if (event.key === 'Escape' && view.classList.contains('tb-zoom')) {
                magnify(false);
                zoom.focus();
            }
        }
        view.addEventListener('keydown',escape);
        bar.addEventListener('keydown',escape);

        function select(active) {
            layer.hidden = !active;
            off.setAttribute('aria-pressed', String(!active));
            on.setAttribute('aria-pressed', String(active));
        }
        on.onclick = () => select(true);
        off.onclick = () => select(false);
        let requested = null;
        function layout() {
            if (window.matchMedia('print').matches || !stage.clientWidth) return;
            if (layer.childElementCount) requested = !layer.hidden;
            layer.hidden = false;
            layer.replaceChildren();
            const placed = new Map();
            if (CSS.supports('font-size','1cqw') && plan.size && width === plan.size[0] &&
                image.naturalHeight === plan.size[1]) {
                for (const box of plan.regions) {
                    const [i,x,y,w,h] = box;
                    if (!changed.has(i) || x<0 || y<0 || w<=0 || h<=0 || x+w>width || y+h>image.naturalHeight) continue;
                    const item = fit(box,rows[i-1][1],width);
                    layer.append(item.region);
                    if (item.place()) placed.set(i, (placed.get(i) || 0) + 1);
                }
            }
            const missingRepeat = [...placed].some(([i, count]) => count < (plan.repeats[i] || 1));
            const partial = placed.size !== changed.size || missingRepeat;
            notice.hidden = !partial;
            notice.textContent = !placed.size ? ui[plan.reason === 'unavailable' ? 8 : 7]
                : placed.size === changed.size ? ui[9]
                : ui[6].replace('{n}',placed.size).replace('{m}',changed.size);
            modes.hidden = !placed.size;
            if (placed.size && !on.isConnected) {
                modes.append(on,off);
                modes.setAttribute('role','group');
                modes.setAttribute('aria-label',image.alt || ui[0]);
            }
            on.textContent = partial ? ui[1] : ui[0];
            select(placed.size > 0 && (requested === null ? !partial : requested));
        }
        layout();
        if (typeof ResizeObserver !== 'undefined') {
            const observer = new ResizeObserver(layout);
            observer.observe(stage);
        }
    }
    function start() {
        document.querySelectorAll('main .figure-text[data-image]').forEach(table => {
            const plan = plans[table.dataset.image];
            if (plan && Array.isArray(plan.regions)) setup(table,plan);
        });
    }
    if (document.readyState === 'complete') start();
    else window.addEventListener('load',start,{once:true});
})();
