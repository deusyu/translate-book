// One page of live typography at a time. The underlying images and the
// complete parallel text are also readable with scripting disabled.
(() => {
    const text = {
        en: ['Previous','Next','Pages','Original','In image','Tap to read','Zoom','Reset','Save original',
             'Previous line','Next line','Text and translation','Tap a bubble or a line',
             'In image','No text','Unclear text','No position','Open original','Enlarge line'],
        zh: ['上一页','下一页','选页','原图','图内译文','点读','放大','还原','保存原图',
             '上一条','下一条','原文对照','点选气泡或对白','图内','无文字','未能读清','未定位','打开原图','放大这句'],
        hant: ['上一頁','下一頁','選頁','原圖','圖內譯文','點讀','放大','還原','儲存原圖',
               '上一條','下一條','原文對照','點選氣泡或對白','圖內','無文字','未能讀清','未定位','打開原圖','放大這句'],
        ja: ['前のページ','次のページ','ページ選択','原画','画像内の訳','タップで読む','拡大','元のサイズ','原画を保存',
             '前へ','次へ','原文と訳文','セリフを選んで表示','画像内','文字なし','読めなかった箇所','位置不明','原画を開く','セリフを拡大']
    };
    const lang = document.documentElement.lang.toLowerCase();
    const ui = Object.fromEntries(
        'back forward pages original overlay tap zoom reset save prev next pairs hint placed empty unclear missing open enlarge'
            .split(' ').map((key,i) => [key, (text[/^zh-(hant|tw|hk|mo)/.test(lang) ? 'hant' : lang.split('-')[0]] || text.en)[i]])
    );
    const find = selector => document.querySelector(selector);
    const pages = [...document.querySelectorAll('article')];
    const select = find('#index');
    const modes = [...document.querySelectorAll('.modes button')];
    let page, rows, points, view, ink, image, observer;
    let index = -1, current = -1, mode = location.hash==='#overlay' ? 'overlay' : 'tap';
    // Keep the hit in image coordinates across reflows, including taps on
    // the rim of a balloon whose lettering is entirely off screen.
    let tap = null;
    const footer = find('footer');
    const focus = find('.focus-line');
    const here = selector => page.querySelector(selector);
    function position(node, box, width, height) {
        const [l,t,r,b] = box;
        Object.assign(node.style, {left:l/width*100+'%', top:t/height*100+'%',
            width:(r-l)/width*100+'%', height:(b-t)/height*100+'%'});
    }
    // Standalone two-digit numbers occupy one upright cell in vertical CJK.
    // Preserve the plain text for selection and accessibility.
    const segmenter = /^zh/.test(lang) && typeof Intl.Segmenter==='function'
        ? new Intl.Segmenter('zh',{granularity:'word'}) : null;
    function lettering(node, value, vertical) {
        node.dir = 'auto';
        if (!vertical) {
            node.textContent = value;
            return;
        }
        // Keep Latin codes, amounts and decimals together (B29, 12,000, 3.14).
        const runs = segmenter ? Array.from(segmenter.segment(value),part=>part.segment)
                               : value.split(/([\p{Script=Latin}\d]+(?:[.,]\d+)*)/u);
        for (const run of runs) {
            const digits = /^\d{2}$/.test(run);
            if (digits || (segmenter && /^[\u3400-\u9fff]{2,4}$/.test(run))) {
                const span = document.createElement('span');
                span.className = digits ? 'digits' : 'word';
                span.textContent = run;
                node.append(span);
            } else if (run) node.append(run);
        }
    }
    // Measure in source pixels with the installed font. The browser handles
    // CJK punctuation, balanced multiline breaks and right-to-left columns.
    function fit(plan, translation) {
        const [l,t,r,b] = plan.rect;
        const region = document.createElement('span'), words = document.createElement('b');
        region.className = 'label' + (plan.vertical?' vertical':'') + (plan.light?'':' inverse');
        region.style.backgroundColor = plan.bg;
        position(region, plan.rect, image.naturalWidth, image.naturalHeight);
        lettering(words,translation,plan.vertical);
        words.style[plan.vertical?'height':'width'] = (plan.vertical?b-t:r-l) + 'px';
        region.append(words);
        ink.append(region);
        // Keep adjoining utterances on the same type scale. Wrap first,
        // reducing the original em only if the measured columns do not fit.
        const full = plan.em;
        const minimum = Math.max(6,Math.ceil(full*.63));
        function fits(size) {
            words.style.fontSize = size+'px';
            return Math.max(words.offsetWidth, words.scrollWidth)<=r-l &&
                   Math.max(words.offsetHeight, words.scrollHeight)<=b-t;
        }
        let best = 0;
        if (fits(full)) best = full;
        else {
            let low=minimum, high=full-1;
            while (low<=high) {
                const size = Math.floor((low+high)/2);
                if (fits(size)) {
                    best=size;
                    low=size+1;
                } else high=size-1;
            }
        }
        if (!best) {
            region.remove();
            return false;
        }
        words.style.fontSize = best+'px';
        if (plan.vertical) {
            // Spend spare paper on space between columns before increasing
            // character spacing. Never add a column just to space out glyphs.
            // Respect Chinese word boundaries when that costs no extra column.
            for (const name of ['spaced','phrases','tracked']) {
                const before = words.offsetWidth;
                words.classList.add(name);
                if (!fits(best) || (name!=='spaced' && words.offsetWidth>before))
                    words.classList.remove(name);
            }
        }
        let mask;
        if (plan.patches.length) {
            // A single clip path prevents hairline seams between adjacent
            // bands when the artwork is displayed at a fractional scale.
            mask = document.createElement('i');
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
        return {region, mask, size:best};
    }
    function layout() {
        if (!image.complete || !image.naturalWidth) return;
        ink.hidden = false;
        ink.replaceChildren();
        ink.style.width = image.naturalWidth+'px';
        ink.style.height = image.naturalHeight+'px';
        rows.forEach((row,i) => {
            const point = points[i];
            point.print = point.plan && fit(point.plan, row.querySelector('.translated').textContent);
            row.classList.toggle('placed', !!point.print);
        });
        rescale(false);
        update();
    }
    function rescale(repaint=true) {
        if (!image.naturalWidth) return;
        ink.style.transform = 'scale(' + image.getBoundingClientRect().width / image.naturalWidth + ')';
        if (repaint) paint();
    }
    // Draw selection in screen space so the hairline stays fine at any zoom.
    function trace(point) {
        const sheet = here('.sheet');
        const width = +image.getAttribute('width'), height = +image.getAttribute('height');
        if (point.outline) {
            const ns='http://www.w3.org/2000/svg';
            const svg = document.createElementNS(ns,'svg');
            const path = document.createElementNS(ns,'polygon');
            svg.setAttribute('class','trace');
            svg.setAttribute('aria-hidden','true');
            svg.setAttribute('viewBox',[0,0,width,height].join(' '));
            path.setAttribute('points',point.outline.map(p=>p.join(',')).join(' '));
            svg.append(path);
            sheet.append(svg);
        } else {
            const box = document.createElement('span');
            box.className='trace rect';
            box.setAttribute('aria-hidden','true');
            position(box,point.plan.rect,width,height);
            sheet.append(box);
        }
    }
    // The cover and the type are a pair. A cover left behind by an
    // unselected line would erase the original lettering from the page.
    function paint() {
        const active = mode==='tap' ? current : -1;
        const scale = image.getBoundingClientRect().width / +image.getAttribute('width');
        const minimum = parseFloat(getComputedStyle(here('.status')).fontSize);
        ink.hidden = mode==='original' || (mode==='tap' && active<0);
        for (const [i,point] of points.entries()) {
            if (!point.print) continue;
            const {region,mask} = point.print;
            const show = mode==='overlay' || active===i;
            region.hidden = !show;
            if (mask) mask.hidden = !show;
        }
        here('.tap-note')?.remove();
        here('.trace')?.remove();
        const point = points[active];
        const big = view.classList.contains('big');
        if (!point?.boxes.length) {
            showZoom(big, false);
            return;
        }
        const area = view.getBoundingClientRect();
        const clip = {
            left:Math.max(area.left,0), right:Math.min(area.left+view.clientWidth,innerWidth),
            top:Math.max(area.top,0), bottom:Math.min(area.top+view.clientHeight,innerHeight,footer.getBoundingClientRect().top)
        };
        // A reader may tap the visible half of a balloon at a screen edge.
        // Keep the complete translation in view without moving the page.
        if (tap && point.print) {
            const box = point.print.region.getBoundingClientRect();
            // A fractional pixel of scaled paper at the edge is rounding,
            // not a clipped translation.
            if (box.top<clip.top-1 || box.bottom>clip.bottom+1 || box.left<clip.left-1 || box.right>clip.right+1) {
                point.print.region.hidden = true;
                if (point.print.mask) point.print.mask.hidden = true;
            } else {
                // Once the lettering fits, it belongs to the page. Reflow
                // while scrolling past it must not simulate a new edge tap.
                tap = null;
            }
        }
        if (!point.print || point.print.region.hidden) {
            showZoom(big, false);
            showNote(point,rows[active].querySelector('.translated').textContent,clip);
            return;
        }
        trace(point);
        showZoom(big, point.print.size*scale < minimum);
    }
    function showZoom(big, small) {
        // Temporarily hiding a focused button during a repaint loses keyboard
        // focus even if the button reappears in the same frame.
        focus.hidden = !big && !small;
        if (!focus.hidden) {
            focus.title = big ? ui.reset : ui.enlarge;
            focus.setAttribute('aria-label',focus.title);
            focus.querySelector('span').textContent = focus.title;
            focus.querySelector('use').setAttribute('href', big ? '#shrink' : '#magnify');
        }
    }
    // A noisy scan or a clipped balloon may not support safe typesetting.
    // Place a temporary, readable translation over the actual source area.
    // It belongs to the sheet so it follows the image during pan and zoom.
    function showNote(point,translation,clip) {
        const sheet = here('.sheet'), bounds = image.getBoundingClientRect();
        const sx=bounds.width/+image.getAttribute('width'), sy=bounds.height/+image.getAttribute('height');
        const left=Math.min(...point.boxes.map(b=>b[0]))*sx;
        const top=Math.min(...point.boxes.map(b=>b[1]))*sy;
        const right=Math.max(...point.boxes.map(b=>b[2]))*sx;
        const bottom=Math.max(...point.boxes.map(b=>b[3]))*sy;
        const note=document.createElement('span');
        note.className='tap-note';
        note.setAttribute('aria-hidden','true');
        sheet.append(note);
        // Use the visible part of the sheet while the tap or its lettering
        // is in view. Explicit navigation can scroll to the note instead.
        const leftEdge=clip.left-bounds.left, rightEdge=clip.right-bounds.left;
        const topEdge=clip.top-bounds.top, bottomEdge=clip.bottom-bounds.top;
        const constrain=tap && leftEdge<rightEdge && topEdge<bottomEdge &&
            ((tap.x*sx>=leftEdge && tap.x*sx<=rightEdge && tap.y*sy>=topEdge && tap.y*sy<=bottomEdge) ||
             (right>leftEdge && left<rightEdge && bottom>topEdge && top<bottomEdge));
        const height=constrain ? bottomEdge-topEdge : Math.min(view.clientHeight,innerHeight-footer.offsetHeight);
        const width=constrain ? rightEdge-leftEdge : view.clientWidth;
        const vertical=point.vertical && translation.length<=40 && height>parseFloat(getComputedStyle(note).fontSize)*6;
        if (vertical) note.classList.add('upright');
        lettering(note,translation,vertical);
        const em=parseFloat(getComputedStyle(note).fontSize);
        // Keep the temporary area compact. A short aside should not grow
        // across the next balloon just because the page is narrow.
        const columns=Math.min(18,Math.max(12,Math.ceil(Math.sqrt(translation.length*4))));
        const lines=Math.min(9,Math.max(3,Math.ceil(Math.sqrt(translation.length*2.4))));
        note.style.maxWidth=Math.min(width,Math.max(columns*em,right-left+em))+'px';
        note.style.maxHeight=height+'px';
        note.style.minWidth=Math.min(width,right-left+em*.5)+'px';
        note.style.minHeight=Math.min(height,bottom-top+em*.5)+'px';
        if (vertical) note.style.height=Math.min(height,Math.max(em*(lines+1.35),bottom-top+em))+'px';
        // Spend the remaining width before asking the reader to scroll a
        // long line in a shallow strip of paper. Keep the same type size.
        if (constrain && !vertical && note.scrollHeight>note.clientHeight+1) {
            note.classList.add('tight');
            note.style.maxWidth=width+'px';
        }
        // Measure the final inline flow. In vertical text, making each word a
        // grid item would change the column count and shift the note sideways.
        const {width:w,height:h}=note.getBoundingClientRect();
        const clamp=(value,low,high)=>Math.max(low,Math.min(value,high));
        const x=clamp((left+right-w)/2, 0, bounds.width-w);
        const y=clamp((top+bottom-h)/2, 0, bounds.height-h);
        // A note that fits at its natural position belongs to the sheet.
        // Keep the tap only for an edge placement that still needs it.
        // Allow for integer client sizes on a fractionally scaled image.
        if (constrain && !point.print && x>=leftEdge-1 && x+w<=rightEdge+1 &&
            y>=topEdge-1 && y+h<=bottomEdge+1 && note.scrollHeight<=note.clientHeight+1 &&
            note.scrollWidth<=note.clientWidth+1) tap=null;
        note.style.left=(constrain ? clamp(x,leftEdge,rightEdge-w) : x)+'px';
        note.style.top=(constrain ? clamp(y,topEdge,bottomEdge-h) : y)+'px';
        // A note can cover a second balloon. A tap on the visible text must
        // dismiss it without selecting the lettering underneath.
        note.onclick=()=>setMode('tap');
    }
    function update() {
        const tapping = mode==='tap' && rows.length>0;
        // A silent page temporarily shows the original, keeping the chosen
        // reading mode for the next page with dialogue.
        const shown = !rows.length && mode==='tap' ? 'original' : mode;
        for (const button of modes) {
            button.setAttribute('aria-pressed', String(button.id===shown));
            button.disabled = !rows.length && button.id==='tap';
        }
        here('.step').hidden = !tapping || rows.length<=2;
        paint();
        const placed = here('ol').querySelectorAll('.placed').length;
        here('.status').textContent = !rows.length ? ui.empty : mode==='overlay' && placed<rows.length
            ? ui.placed+' '+placed+' / '+rows.length : '';
        // Keep a single focusable copy of each pair, including the current line.
        for (const [i,row] of rows.entries()) {
            const active = tapping && current===i;
            row.classList.toggle('active', active);
            row.classList.toggle('line', active);
            if (active) row.querySelector('button').setAttribute('aria-current','true');
            else row.querySelector('button').removeAttribute('aria-current');
        }
        here('.prev').disabled = current<=0;
        here('.next').disabled = current===rows.length-1;
        here('.number').textContent = current<0 ? ui.hint : (current+1)+' / '+rows.length;
        if (!tapping || current<0) {
            here('.announcement').textContent='';
            return;
        }
        here('.announcement').textContent = here('.number').textContent+' '+here('.active .translated').textContent;
        if (!points[current].boxes.length) here('.status').textContent = ui.missing;
    }
    // Only explicit navigation follows the translated text.
    function showSelection() {
        const target = here('.tap-note') || points[current].print?.region;
        if (!target) {
            // An unlocated line has only its transcript. Keep it above the
            // sticky controls when stepping through lines with the keyboard.
            const row = rows[current].getBoundingClientRect();
            const bottom = footer.getBoundingClientRect().top;
            if (row.top<0 || row.bottom>bottom)
                window.scrollBy(0, row.top-Math.max(0,(bottom-row.height)/2));
            return;
        }
        const area = view.getBoundingClientRect();
        const box = target.getBoundingClientRect();
        function delta(start,end) {
            if (box[start]<area[start] || box[end]-box[start]>area[end]-area[start])
                return Math.floor(box[start]-area[start]);
            return Math.max(0,Math.ceil(box[end]-area[end]));
        }
        view.scrollBy(delta('left','right'),delta('top','bottom'));
        const bounds = target.getBoundingClientRect();
        const visible = innerHeight-footer.offsetHeight;
        if (bounds.top<0 || bounds.bottom>visible) {
            // A sticky drawing may have stopped moving long before the
            // transcript did. Seek relative to its position in normal flow.
            const stuck=here('.art').getBoundingClientRect().top-here('.spread').getBoundingClientRect().top;
            window.scrollBy(0, (bounds.top+bounds.bottom-visible)/2-stuck);
        }
    }
    function read(n,hit=null) {
        if (n<0 || n>=rows.length) return;
        const focused = document.activeElement;
        const follow = focused?.classList.contains('pair') && focused.matches(':focus-visible');
        current = hit && current===n && mode==='tap' ? -1 : n;
        tap = current<0 ? null : hit;
        mode = 'tap';
        update();
        // A tap must leave the artwork exactly under the reader's finger.
        // Only explicit line navigation may bring another balloon into view.
        if (hit) return;
        if (follow || (focused?.disabled && focused.closest('.step')))
            rows[n].querySelector('button').focus({preventScroll:true});
        showSelection();
    }
    function inside(polygon,x,y) {
        let hit=false;
        for (let i=0,j=polygon.length-1; i<polygon.length; j=i++) {
            const [a,b]=polygon[i], [c,d]=polygon[j];
            if ((b>y)!==(d>y) && x<a+(c-a)*(y-b)/(d-b)) hit=!hit;
        }
        return hit;
    }
    function locate(event) {
        const bounds = image.getBoundingClientRect();
        let nearest, distance = Infinity;
        const sx=bounds.width/image.naturalWidth, sy=bounds.height/image.naturalHeight;
        const x=event.clientX-bounds.left, y=event.clientY-bounds.top;
        points.forEach((point,i) => {
            // Tapping the white margin inside a known balloon also selects it.
            if (point.outline && inside(point.outline, x/sx, y/sy)) {
                nearest=i;
                distance=0;
                return;
            }
            const targets = point.print && !ink.hidden && !point.print.region.hidden
                ? [point.plan.rect, ...point.boxes] : point.boxes;
            for (const [l,t,r,b] of targets) {
                const d = Math.hypot(Math.max(0,l*sx-x,x-r*sx),Math.max(0,t*sy-y,y-b*sy));
                if (d<distance) { distance=d; nearest=i; }
            }
        });
        const hit=distance<=parseFloat(getComputedStyle(find('#tap')).minHeight)/2;
        if (event.type==='pointermove') image.classList.toggle('hot', hit);
        else if (hit) read(nearest,{x:x/sx,y:y/sy});
        else if (mode==='tap' && current>=0) setMode('tap');
    }
    function zoom(active) {
        tap = null;
        view.classList.toggle('big',active);
        const control = find('.zoom');
        control.title = active ? ui.reset : ui.zoom;
        control.setAttribute('aria-label',control.title);
        control.querySelector('use').setAttribute('href',active ? '#shrink' : '#magnify');
        control.setAttribute('aria-pressed',String(active));
        view.tabIndex = active ? 0 : -1;
        const label = mode==='tap' && current>=0 && points[current].print;
        const em = parseFloat(getComputedStyle(document.body).fontSize);
        const desired = label ? em*image.naturalWidth/label.size : Math.min(view.clientWidth*3,image.naturalWidth);
        view.style.setProperty('--zoom', Math.max(view.clientWidth*2, Math.min(view.clientWidth*4, desired))+'px');
        view.scrollTo(0,0);
        rescale();
        if (mode==='tap' && current>=0) {
            if (active && label) {
                const [l,t,r,b] = points[current].plan.rect;
                const scale = image.getBoundingClientRect().width/image.naturalWidth;
                const top = view.getBoundingClientRect().top;
                const start = Math.max(0,-top);
                const end = Math.min(view.clientHeight,footer.getBoundingClientRect().top-top);
                const center = end>start ? (start+end)/2 : view.clientHeight/2;
                view.scrollTo((l+r)*scale/2-view.clientWidth/2,(t+b)*scale/2-center);
            }
            showSelection();
        }
    }
    function turn(n) {
        if (n<0 || n>=pages.length) return;
        if (page) {
            page.hidden = true;
            image.onload = null;
            observer.disconnect();
            ink.replaceChildren();
            here('.tap-note')?.remove();
            here('.trace')?.remove();
        }
        index=n;
        select.selectedIndex=n;
        find('#count').textContent=(n+1)+' / '+pages.length;
        find('#back').disabled=n===0;
        find('#forward').disabled=n===pages.length-1;
        page=pages[n];
        page.hidden=false;
        view=here('.viewport');
        ink=here('.ink');
        image=here('img');
        const art=here('.art');
        current=-1;
        rows=[...page.querySelectorAll('ol li')];
        points=rows.map(row=>JSON.parse(row.dataset.location));
        const save=find('.save');
        save.href=image.src;
        if (image.src.startsWith('data:') || location.protocol!=='file:') {
            save.download=page.dataset.name;
        } else {
            save.target='_blank';
            save.rel='noopener';
            save.title=ui.open;
            save.setAttribute('aria-label',ui.open);
        }
        rows.forEach((row,i) => {
            if (row.querySelector('button')) return;
            const button=document.createElement('button');
            button.className='pair';
            button.append(...row.children);
            row.append(button);
            button.onclick=()=>read(i);
        });
        here('.prev').onclick=()=>read(current-1);
        here('.next').onclick=()=>read(current+1);
        image.onclick=locate;
        image.onpointermove=locate;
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
    for (const button of document.querySelectorAll('[data-label]')) {
        button.title=ui[button.dataset.label];
        button.setAttribute('aria-label',button.title);
    }
    find('nav').hidden=pages.length<2;
    select.setAttribute('aria-label',ui.pages);
    pages.forEach((item,i) => {
        select.add(new Option((i+1)+' / '+pages.length+'　'+item.querySelector('h2').textContent));
        item.hidden=true;
    });
    find('#back').onclick=()=>turn(index-1);
    find('#forward').onclick=()=>turn(index+1);
    find('.zoom').onclick=focus.onclick=()=>zoom(!view.classList.contains('big'));
    select.onchange=()=>turn(select.selectedIndex);
    function setMode(next) {
        tap=null;
        current=-1;
        mode=next;
        update();
    }
    for (const button of modes) button.onclick=()=>setMode(button.id);
    document.addEventListener('keydown',event=>{
        if (event.altKey || event.ctrlKey || event.metaKey || event.target===select) return;
        if (event.key==='Escape') {
            if (view.classList.contains('big')) zoom(false);
            else if (mode==='tap' && current>=0) setMode('tap');
            else setMode('original');
        }
        const step=event.key==='ArrowLeft'?-1:event.key==='ArrowRight'?1:0;
        if (!step || (event.target===view && view.classList.contains('big'))) return;
        event.preventDefault();
        const next = current+step;
        if (mode==='tap' && next>=0 && next<rows.length) read(next);
        else turn(index+step);
    });
    find('header').hidden=false;
    footer.hidden=false;
    const resize = new ResizeObserver(()=>{
        document.documentElement.style.setProperty('--dock',footer.offsetHeight+'px');
    });
    resize.observe(footer);
    let width = innerWidth;
    window.addEventListener('resize',()=>{
        // Mobile toolbars can resize the window while the reader is panning.
        const reflow = width!==innerWidth;
        width = innerWidth;
        if (reflow && view.classList.contains('big') && mode==='tap' && current>=0) zoom(true);
        else rescale();
    });
    document.body.classList.add('enhanced');
    turn(0);
    document.fonts.ready.then(layout);
})();
