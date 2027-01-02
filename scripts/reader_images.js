// Keep the book and its inline illustrations in place behind one native dialog.
(() => {
    if (!window.HTMLDialogElement || !HTMLDialogElement.prototype.showModal) return;
    const images = [...content.querySelectorAll('img')].filter(img =>
        !img.closest('a, button, [role=button], .edition') && !img.useMap);
    if (!images.length) return;
    function element(tag, cls, parent) {
        const el = document.createElement(tag);
        el.className = cls;
        parent.append(el);
        return el;
    }
    const label = readerLabel('View image', '查看插图', '查看插圖', '画像を表示',
                              'Voir l’image', 'Bild ansehen', 'Ver imagen', '이미지 보기');
    const dialog = element('dialog', 'tb-image-viewer', document.body);
    dialog.setAttribute('aria-label', label);
    const canvas = element('div', 'tb-image-canvas', dialog);
    const art = element('div', 'tb-image-art', canvas);
    const picture = new Image();
    const caption = element('div', 'tb-image-caption', dialog);
    const tools = element('div', 'tb-image-tools', dialog);
    function button(cls, text, name, action) {
        const control = element('button', cls, tools);
        control.type = 'button';
        control.textContent = text;
        control.title = name;
        control.setAttribute('aria-label', name);
        control.addEventListener('click', action);
        return control;
    }
    const less = button('tb-image-out', '−', readerLabel('Zoom out', '缩小', '縮小', '縮小',
        'Réduire', 'Verkleinern', 'Reducir', '축소'), () => zoom(scale / 2));
    const reset = readerLabel('Fit image', '适应屏幕', '符合螢幕', '画面に合わせる',
        'Ajuster', 'Einpassen', 'Ajustar', '화면에 맞추기');
    const fit = button('tb-image-fit', '', reset, () => zoom(1));
    const more = button('tb-image-in', '+', readerLabel('Zoom in', '放大', '放大', '拡大',
        'Agrandir', 'Vergrößern', 'Ampliar', '확대'), () => zoom(scale * 2));
    const close = button('tb-image-close', '×', readerLabel('Close', '关闭', '關閉', '閉じる',
        'Fermer', 'Schließen', 'Cerrar', '닫기'), () => dialog.close());
    close.autofocus = true;

    let source, scale, x, y;
    const pointers = new Map();
    const clamp = (value, bound) => Math.max(-bound, Math.min(bound, value));
    function paint() {
        x = clamp(x, Math.max(0, (art.offsetWidth * scale - canvas.clientWidth) / 2));
        y = clamp(y, Math.max(0, (art.offsetHeight * scale - canvas.clientHeight) / 2));
        art.style.transform = 'translate(' + x + 'px,' + y + 'px) scale(' + scale + ')';
    }
    function zoom(value, cx = 0, cy = 0) {
        const next = Math.max(1, Math.min(8, value));
        // Keep the point between the fingers fixed while magnifying.
        x = cx + (x - cx) * next / scale;
        y = cy + (y - cy) * next / scale;
        scale = next;
        canvas.toggleAttribute('data-zoomed', scale > 1);
        less.disabled = scale === 1;
        more.disabled = scale === 8;
        fit.textContent = Math.round(scale * 100) + '%';
        fit.setAttribute('aria-label', reset + ' · ' + fit.textContent);
        paint();
    }
    function layout() {
        if (!dialog.open) return;
        const ratio = source.naturalWidth / source.naturalHeight;
        art.style.width = Math.min(canvas.clientWidth, canvas.clientHeight * ratio) + 'px';
        art.style.aspectRatio = ratio;
        paint();
    }
    if (window.ResizeObserver) new ResizeObserver(layout).observe(canvas);
    else window.addEventListener('resize', layout);

    // Rebuild only the visible positioned labels. Do not duplicate arbitrary
    // article markup, attributes or event handlers in the viewer.
    function show(img) {
        if (!img.naturalWidth || !img.naturalHeight || dialog.open) return;
        stopJump();
        if (sidebar.classList.contains('active')) closeToc();
        source = img;
        art.replaceChildren(picture);
        picture.src = img.currentSrc || img.src;
        caption.textContent = img.closest('figure')?.querySelector('figcaption')?.textContent.trim() || img.alt;
        picture.alt = caption.textContent === img.alt ? '' : img.alt;
        caption.hidden = !caption.textContent;
        caption.scrollTop = 0;
        const layer = img.closest('.tb-stage')?.querySelector('.tb-words:not([hidden])');
        if (layer) {
            const labels = element('span', 'tb-words', art);
            labels.setAttribute('aria-hidden', 'true');
            for (const original of layer.children) {
                const region = element('span', '', labels);
                for (const key of ['left', 'top', 'width', 'height', 'color', 'backgroundColor', 'fontSize']) {
                    region.style[key] = original.style[key];
                }
                element('b', '', region).textContent = original.textContent;
            }
        }
        scale = 1;
        x = y = 0;
        pointers.clear();
        dialog.showModal();
        layout();
        zoom(1);
    }
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        pointers.clear();
        picture.removeAttribute('src');
        art.replaceChildren();
        source.focus({preventScroll: true});
    });
    for (const img of images) {
        img.classList.add('tb-expand-image');
        img.tabIndex = 0;
        img.setAttribute('role', 'button');
        img.setAttribute('aria-haspopup', 'dialog');
        img.setAttribute('aria-label', img.alt ? label + ' · ' + img.alt : label);
    }
    for (const type of ['click', 'keydown']) {
        content.addEventListener(type, e => {
            if (!e.target.matches('img.tb-expand-image') || e.defaultPrevented) return;
            if (type === 'keydown' && !['Enter', ' '].includes(e.key)) return;
            e.preventDefault();
            show(e.target);
        });
    }
    dialog.addEventListener('keydown', e => {
        if (e.ctrlKey || e.metaKey || e.altKey) return;
        const step = Math.min(canvas.clientWidth, canvas.clientHeight) / 5;
        switch (e.key) {
            case '+': case '=': zoom(scale * 2); break;
            case '-': zoom(scale / 2); break;
            case '0': zoom(1); break;
            case 'ArrowRight': x -= step; break;
            case 'ArrowLeft': x += step; break;
            case 'ArrowDown': y -= step; break;
            case 'ArrowUp': y += step; break;
            default: return;
        }
        e.preventDefault();
        paint();
    });
    canvas.addEventListener('pointerdown', e => {
        if (e.button || pointers.size >= 2) return;
        canvas.setPointerCapture(e.pointerId);
        pointers.set(e.pointerId, e);
    });
    canvas.addEventListener('lostpointercapture', e => pointers.delete(e.pointerId));
    canvas.addEventListener('pointermove', e => {
        const old = pointers.get(e.pointerId);
        if (!old) return;
        pointers.set(e.pointerId, e);
        const dx = (e.clientX - old.clientX) / pointers.size;
        const dy = (e.clientY - old.clientY) / pointers.size;
        if (pointers.size === 2) {
            const other = [...pointers.values()].find(p => p !== e);
            const distance = p => Math.hypot(other.clientX - p.clientX, other.clientY - p.clientY);
            const box = canvas.getBoundingClientRect();
            if (distance(old)) zoom(scale * distance(e) / distance(old),
                (old.clientX + other.clientX - box.left - box.right) / 2,
                (old.clientY + other.clientY - box.top - box.bottom) / 2);
        }
        x += dx;
        y += dy;
        paint();
    });
})();
