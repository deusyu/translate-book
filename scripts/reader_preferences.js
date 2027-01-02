// Change only the reading surface. The drawer, dialog and phone bar keep
// their own scale so their controls remain reachable at every text size.
(() => {
    if (!window.HTMLDialogElement || !HTMLDialogElement.prototype.showModal) return;
    const root = document.documentElement;
    const key = 'tb-preferences-v1';
    const sizes = [90, 100, 112, 125, 140, 160, 180, 200];
    const leading = [1.5, 1.6, 1.8, 2, 2.2, 2.4];
    const defaults = {size: 100, line: $tb-leading-reading$, paper: 'white', demand: false};
    const settings = {...defaults};
    try {
        const saved = JSON.parse(localStorage.getItem(key));
        if (sizes.includes(saved?.size)) settings.size = saved.size;
        if (leading.includes(saved?.line)) settings.line = saved.line;
        if (['white', 'warm', 'night'].includes(saved?.paper)) settings.paper = saved.paper;
        settings.demand = saved?.demand === true;
    } catch (_) { /* Files and private tabs can deny storage. */ }

    function element(tag, parent, text) {
        const el = document.createElement(tag);
        if (text) el.textContent = text;
        parent.append(el);
        return el;
    }
    function button(parent, id, text, title, action) {
        const el = element('button', parent, text);
        el.type = 'button';
        el.id = id;
        if (title) {
            el.setAttribute('aria-label', title);
            el.title = title;
        }
        el.addEventListener('click', action);
        return el;
    }
    const title = readerLabel('Reading settings', '阅读设置', '閱讀設定', '読書設定',
                              'Lecture', 'Leseoptionen', 'Lectura', '읽기 설정');
    const launcher = button(document.body, 'tbSettings', 'Aa', title, open);
    document.querySelector('.toc-bar').after(launcher);
    launcher.className = 'tb-settings';
    launcher.setAttribute('aria-haspopup', 'dialog');
    launcher.setAttribute('aria-controls', 'tbPreferences');
    document.body.classList.add('tb-equipped');
    const panel = element('dialog', document.body);
    panel.id = 'tbPreferences';
    panel.className = 'tb-preferences';
    panel.setAttribute('aria-label', title);
    const header = element('header', panel);
    element('strong', header, title);
    button(header, 'tbReset', readerLabel('Reset', '恢复默认', '還原預設', 'リセット',
        'Réinitialiser', 'Zurücksetzen', 'Restablecer', '초기화'), null, () => {
        Object.assign(settings, defaults);
        update();
    });
    const done = button(header, 'tbDone', '×', readerLabel('Close', '关闭', '關閉', '閉じる',
        'Fermer', 'Schließen', 'Cerrar', '닫기'), () => panel.close());
    done.autofocus = true;
    const refresh = [];
    function adjust(field, label, values, suffix) {
        const row = element('div', panel);
        row.className = 'tb-adjust';
        element('span', row, label);
        const controls = element('div', row);
        const name = field[0].toUpperCase() + field.slice(1);
        const step = by => {
            settings[field] = values[values.indexOf(settings[field]) + by];
            update();
        };
        const less = button(controls, 'tbLess' + name, '−', label + ' −', () => step(-1));
        const output = element('output', controls);
        output.setAttribute('aria-label', label);
        const more = button(controls, 'tbMore' + name, '+', label + ' +', () => step(1));
        refresh.push(() => {
            output.value = settings[field] + suffix;
            less.disabled = settings[field] === values[0];
            more.disabled = settings[field] === values[values.length - 1];
        });
    }
    function options(field, label, choices) {
        const group = element('div', panel);
        group.className = 'tb-options';
        group.setAttribute('role', 'group');
        group.setAttribute('aria-label', label);
        for (const [value, id, text] of choices) {
            const control = button(group, id, text, null, () => {
                settings[field] = value;
                update();
            });
            refresh.push(() => control.setAttribute('aria-pressed', String(settings[field] === value)));
        }
    }
    adjust('size', readerLabel('Text size', '字号', '字級', '文字サイズ',
        'Taille', 'Schriftgröße', 'Tamaño', '글자 크기'), sizes, '%');
    adjust('line', readerLabel('Line spacing', '行距', '行距', '行間',
        'Interligne', 'Zeilenabstand', 'Interlineado', '줄 간격'), leading, '');
    options('paper', readerLabel('Paper', '纸张', '紙張', '用紙', 'Papier', 'Papier', 'Papel', '종이'), [
        ['white', 'tbWhite', readerLabel('White', '白纸', '白紙', '白', 'Blanc', 'Weiß', 'Blanco', '흰색')],
        ['warm', 'tbWarm', readerLabel('Warm', '暖纸', '暖紙', '生成り', 'Crème', 'Creme', 'Crema', '미색')],
        ['night', 'tbNight', readerLabel('Night', '夜间', '夜間', '夜間', 'Nuit', 'Nacht', 'Noche', '야간')]
    ]);
    if (pairReader.available) {
        options('demand', readerLabel('Original', '原文', '原文', '原文', 'Original', 'Original', 'Original', '원문'), [
            [false, 'tbParallel', readerLabel('Parallel', '双语对照', '雙語對照', '対訳',
                'Bilingue', 'Parallel', 'En paralelo', '나란히')],
            [true, 'tbOnDemand', readerLabel('On demand', '按需对照', '按需對照', 'タップで表示',
                'À la demande', 'Bei Bedarf', 'A petición', '필요할 때')]
        ]);
        element('small', panel, readerLabel('In on-demand mode, tap a translation to see the original.',
            '按需对照时，轻点译文查看原文。', '按需對照時，輕點譯文查看原文。', '訳文をタップして原文を表示できます。',
            'Touchez la traduction pour voir l’original à la demande.', 'Bei Bedarf auf die Übersetzung tippen, um das Original zu sehen.',
            'A petición, toca la traducción para ver el original.', '번역문을 누르면 원문이 표시됩니다.'));
    }

    // Hit-test before showModal makes the background inert. Keep the same
    // fraction of a partly read paragraph, even across a large type change.
    let anchor;
    function open() {
        stopJump();
        const box = content.getBoundingClientRect();
        const el = document.elementFromPoint(box.left + box.width / 2, innerHeight / 4);
        const block = el?.closest('main > *');
        anchor = null;
        if (scrollY > 0 && block) {
            const {top, height} = block.getBoundingClientRect();
            anchor = {block, top: Math.max(0, top), fraction: Math.max(0, -top / height)};
        }
        panel.showModal();
    }
    function update() {
        root.dataset.paper = settings.paper;
        content.style.setProperty('--tb-scale', settings.size / 100);
        content.style.setProperty('--tb-leading', settings.line);
        pairReader.setOnDemand(settings.demand);
        for (const render of refresh) render();
        if (!panel.open) return;
        if (anchor) {
            const {top, height} = anchor.block.getBoundingClientRect();
            window.scrollBy(0, top + height * anchor.fraction - anchor.top);
        }
        try { localStorage.setItem(key, JSON.stringify(settings)); }
        catch (_) { /* Settings remain available for this visit. */ }
    }
    panel.addEventListener('click', event => {
        if (event.target !== panel) return;
        const box = panel.getBoundingClientRect();
        if (event.clientX < box.left || event.clientX > box.right ||
            event.clientY < box.top || event.clientY > box.bottom) panel.close();
    });
    panel.addEventListener('close', () => {
        if (!panel.open) launcher.focus({preventScroll: true});
    });
    update();

    // Only a deliberate reading gesture may hide chrome. Fragment jumps,
    // layout changes, keyboard navigation and restored pages must not hide it.
    const phone = matchMedia('(max-width: $tb-stack$)');
    const body = document.body;
    let lastY = scrollY, travel = 0, gestureUntil = 0;
    function showBar() {
        body.classList.remove('tb-immersed');
        travel = gestureUntil = 0;
    }
    function gesture(e) {
        if (!phone.matches || e.ctrlKey || e.touches?.length > 1 || !content.contains(e.target)) return;
        if (performance.now() > gestureUntil) {
            lastY = scrollY;
            travel = 0;
        }
        // End the gesture promptly so later reflows cannot hide the controls.
        gestureUntil = performance.now() + parseFloat('$tb-panel-in$');
    }
    window.addEventListener('touchmove', gesture, {passive: true});
    for (const event of ['touchend', 'touchcancel']) {
        window.addEventListener(event, () => { gestureUntil = 0; }, {passive: true});
    }
    window.addEventListener('wheel', gesture, {passive: true});
    window.addEventListener('scroll', () => {
        if (!phone.matches) return;
        const y = scrollY;
        const delta = y - lastY;
        lastY = y;
        if (y <= 0 || y + innerHeight >= root.scrollHeight - 1) return showBar();
        if (performance.now() > gestureUntil || body.classList.contains('toc-open')) return;
        if (delta * travel < 0) travel = 0;
        travel += delta;
        if (travel >= parseFloat('$tb-touch$')) body.classList.add('tb-immersed');
        if (travel <= -parseFloat('$tb-control-inset$')) showBar();
    }, {passive: true});
    for (const event of ['keydown', 'focusin', 'hashchange', 'pageshow', 'popstate']) {
        window.addEventListener(event, showBar);
    }
    phone.addEventListener('change', showBar);
    document.addEventListener('click', showBar);
})();
