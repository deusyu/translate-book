// One page of live typography at a time. The underlying images and the
// complete parallel text are also readable with scripting disabled.
(() => {
    const text = {
        en: ['Previous','Next','Pages','Original','In image','Tap to read','Zoom','Reset','Save original',
             'Previous line','Next line','Text and translation','Select text here or on the page',
             'In image','No text','Unclear text','No position','Open original'],
        zh: ['上一页','下一页','选页','原图','图内译文','点读','放大','还原','保存原图',
             '上一条','下一条','原文对照','点图中文字或下方条目','图内','无文字','未能读清','未定位','打开原图'],
        hant: ['上一頁','下一頁','選頁','原圖','圖內譯文','點讀','放大','還原','儲存原圖',
               '上一條','下一條','原文對照','點圖中文字或下方條目','圖內','無文字','未能讀清','未定位','打開原圖'],
        ja: ['前のページ','次のページ','ページ選択','原画','画像内の訳','タップで読む','拡大','元のサイズ','原画を保存',
             '前へ','次へ','原文と訳文','絵の文字か下の項目を選択','画像内','文字なし','読めなかった箇所','位置不明','原画を開く']
    };
    const lang = document.documentElement.lang.toLowerCase();
    const ui = Object.fromEntries(
        'back forward pages original overlay tap zoom reset save prev next pairs hint placed empty unclear missing open'
            .split(' ').map((key,i) => [key, (text[/^zh-(hant|tw|hk|mo)/.test(lang) ? 'hant' : lang.split('-')[0]] || text.en)[i]])
    );
    const find = selector => document.querySelector(selector);
    const pages = [...document.querySelectorAll('article')];
    const select = find('#index');
    const modes = [...document.querySelectorAll('.modes button')];
    const stacked = matchMedia('(max-width:$tb-stack$)');
    let page, rows, points, view, ink, image, observer;
    let index = -1, current = 0, mode = 'overlay';
    const here = selector => page.querySelector(selector);
    function position(node, box, width, height) {
        const [l,t,r,b] = box;
        Object.assign(node.style, {left:l/width*100+'%', top:t/height*100+'%',
            width:(r-l)/width*100+'%', height:(b-t)/height*100+'%'});
    }
    // Measure in source pixels with the installed font. The browser handles
    // CJK punctuation, balanced multiline breaks and right-to-left columns.
    function fit(plan, translation) {
        const [l,t,r,b] = plan.rect;
        const region = document.createElement('span'), words = document.createElement('b');
        region.className = 'label' + (plan.vertical?' vertical':'') + (plan.light?'':' inverse');
        region.style.backgroundColor = plan.bg;
        position(region, plan.rect, image.naturalWidth, image.naturalHeight);
        words.textContent = translation;
        words.dir = 'auto';
        words.style[plan.vertical?'height':'width'] = (plan.vertical?b-t:r-l) + 'px';
        region.append(words);
        ink.append(region);
        const full = Math.round(plan.em*1.06);
        let best = 0, bestLines = Infinity;
        for (let size=full; size>=Math.max(6,plan.em*.63); size--) {
            words.style.fontSize = size+'px';
            if (Math.max(words.offsetWidth, words.scrollWidth)<=r-l &&
                Math.max(words.offsetHeight, words.scrollHeight)<=b-t) {
                // Prefer an unbroken utterance to a second line for a
                // difference of only a few percent in the font size.
                const lines = Math.round((plan.vertical?words.offsetWidth:words.offsetHeight)/size);
                if (lines<bestLines) {
                    best = size;
                    bestLines = lines;
                }
                if (lines===1 || size<=full*.90) break;
            }
        }
        if (!best) {
            region.remove();
            return false;
        }
        words.style.fontSize = best+'px';
        if (plan.patches.length) {
            // A single clip path prevents hairline seams between adjacent
            // bands when the artwork is displayed at a fractional scale.
            const mask = document.createElement('i');
            const path = plan.patches.map(([a,y,z,end]) =>
                'M'+a+' '+y+'H'+z+'V'+end+'H'+a+'Z').join(' ');
            mask.style.backgroundColor = plan.bg;
            mask.style.clipPath = 'path("'+path+'")';
            if (!mask.style.clipPath) {
                region.remove();
                return false;
            }
            ink.insertBefore(mask,region);
        }
        return true;
    }
    function layout() {
        if (!image.complete || !image.naturalWidth) return;
        ink.hidden = false;
        ink.replaceChildren();
        ink.style.width = image.naturalWidth+'px';
        ink.style.height = image.naturalHeight+'px';
        rows.forEach((row,i) => {
            const plan = points[i].plan;
            const placed = plan && fit(plan, row.querySelector('.translated').textContent);
            row.classList.toggle('placed', !!placed);
        });
        rescale();
        update();
    }
    function rescale() {
        if (image.naturalWidth) ink.style.transform = 'scale(' + image.getBoundingClientRect().width / image.naturalWidth + ')';
    }
    function update() {
        const tapping = mode==='tap' && rows.length>0;
        for (const button of modes) {
            button.setAttribute('aria-pressed', String(button.id===mode));
            button.disabled = !rows.length && button.id==='tap';
        }
        ink.hidden = mode!=='overlay';
        here('.line').hidden = !tapping;
        view.classList.toggle('reading', !!tapping);
        const markers = here('.markers');
        markers.replaceChildren();
        const placed = here('ol').querySelectorAll('.placed').length;
        here('.status').textContent = !rows.length ? ui.empty : mode==='overlay'
            ? ui.placed+' '+placed+' / '+rows.length : ui[mode];
        for (const row of rows) row.querySelector('button').removeAttribute('aria-current');
        if (!tapping) return;
        const button = rows[current].querySelector('button');
        button.setAttribute('aria-current', 'true');
        here('.prev').disabled = current===0;
        here('.next').disabled = current===rows.length-1;
        here('.number').textContent = (current+1)+' / '+rows.length;
        here('.active').replaceChildren(...[...button.children].map(e=>e.cloneNode(true)));
        const boxes = points[current].boxes;
        if (!boxes.length) here('.status').textContent = ui.missing;
        for (const box of boxes) {
            const mark = document.createElement('span');
            mark.className = 'mark';
            position(mark, box, +image.getAttribute('width'), +image.getAttribute('height'));
            markers.append(mark);
        }
    }
    function read(n) {
        if (n<0 || n>=rows.length) return;
        current = n;
        mode = 'tap';
        update();
        const card = here('.line');
        const mark = here('.mark');
        if (mark) {
            view.scrollTo(mark.offsetLeft-view.clientWidth/2+mark.offsetWidth/2,
                          mark.offsetTop-view.clientHeight/2+mark.offsetHeight/2);
        }
        if (stacked.matches) {
            if (view.getBoundingClientRect().top<0) view.scrollIntoView({block:'start'});
            if (card.getBoundingClientRect().bottom>innerHeight) card.scrollIntoView({block:'end'});
        } else {
            // On a short landscape screen, the header can push the lower
            // balloons out of view even when the whole translation fits.
            const box = card.getBoundingClientRect();
            if (box.top<0 || Math.max(box.bottom, view.getBoundingClientRect().bottom)>innerHeight)
                here('.spread').scrollIntoView({block:'start'});
        }
    }
    function locate(event) {
        const bounds = image.getBoundingClientRect();
        let nearest, distance = Infinity;
        const sx=bounds.width/image.naturalWidth, sy=bounds.height/image.naturalHeight;
        const x=event.clientX-bounds.left, y=event.clientY-bounds.top;
        points.forEach((point,i) => {
            const targets = mode==='overlay' && rows[i].classList.contains('placed')
                ? [point.plan.rect, ...point.boxes] : point.boxes;
            for (const [l,t,r,b] of targets) {
                const d = Math.hypot(Math.max(0,l*sx-x,x-r*sx),Math.max(0,t*sy-y,y-b*sy));
                if (d<distance) { distance=d; nearest=i; }
            }
        });
        if (distance<=parseFloat(getComputedStyle(find('#tap')).minHeight)/2) read(nearest);
    }
    function zoom(active) {
        view.classList.toggle('big',active);
        const control = here('.zoom');
        control.textContent = active ? ui.reset : ui.zoom;
        control.setAttribute('aria-pressed',String(active));
        view.tabIndex = active ? 0 : -1;
        view.style.setProperty('--zoom', Math.max(view.clientWidth*2, image.naturalWidth)+'px');
        view.scrollTo(0,0);
        rescale();
        if (mode==='tap') read(current);
    }
    function turn(n) {
        if (n<0 || n>=pages.length) return;
        if (page) {
            page.hidden = true;
            image.onload = null;
            observer.disconnect();
            ink.replaceChildren();
        }
        index=n;
        select.selectedIndex=n;
        find('#back').disabled=n===0;
        find('#forward').disabled=n===pages.length-1;
        page=pages[n];
        page.hidden=false;
        view=here('.viewport');
        ink=here('.ink');
        image=here('img');
        const art=here('.art');
        view.style.setProperty('--ratio', image.getAttribute('width') / image.getAttribute('height'));
        current=0;
        rows=[...page.querySelectorAll('ol li')];
        points=rows.map(row=>JSON.parse(row.dataset.location));
        const save=here('.save');
        save.href=image.src;
        if (image.src.startsWith('data:') || location.protocol!=='file:') {
            save.download=save.dataset.name;
        } else {
            save.target='_blank';
            save.rel='noopener';
            save.textContent=ui.open;
        }
        rows.forEach((row,i) => {
            if (row.querySelector('button')) return;
            const button=document.createElement('button');
            button.className='pair';
            row.querySelector('.source').dataset.mark=ui.placed;
            button.append(...row.children);
            row.append(button);
            button.onclick=()=>{find('#tap').focus({preventScroll:true});read(i)};
        });
        here('.prev').onclick=()=>read(current-1);
        here('.next').onclick=()=>read(current+1);
        here('.zoom').onclick=()=>zoom(!view.classList.contains('big'));
        image.onclick=locate;
        image.onload=layout;
        observer=new ResizeObserver(()=>{
            rescale();
            art.style.setProperty('--art', art.offsetHeight+'px');
        });
        observer.observe(image);
        observer.observe(art);
        window.scrollTo(0,0);
        zoom(false);
        update();
        layout();
    }
    for (const label of document.querySelectorAll('[data-ui]')) label.textContent=ui[label.dataset.ui];
    select.setAttribute('aria-label',ui.pages);
    pages.forEach((item,i) => {
        select.add(new Option((i+1)+' / '+pages.length+'　'+item.querySelector('h2').textContent));
        item.hidden=true;
    });
    find('#back').onclick=()=>turn(index-1);
    find('#forward').onclick=()=>turn(index+1);
    select.onchange=()=>turn(select.selectedIndex);
    for (const button of modes) button.onclick=()=>{
        mode=button.id;
        if (mode==='tap') read(current);
        else update();
    };
    document.addEventListener('keydown',event=>{
        if (event.altKey || event.ctrlKey || event.metaKey || event.target===select) return;
        if (event.key==='Escape') {
            if (view.classList.contains('big')) zoom(false);
            else { mode='original'; update(); }
        }
        const step=event.key==='ArrowLeft'?-1:event.key==='ArrowRight'?1:0;
        if (!step || (event.target===view && view.classList.contains('big'))) return;
        event.preventDefault();
        if (mode==='tap' && rows.length) read(current+step);
        else turn(index+step);
    });
    find('header').hidden=false;
    find('.modes').hidden=false;
    document.body.classList.add('enhanced');
    turn(0);
    document.fonts.ready.then(layout);
})();
