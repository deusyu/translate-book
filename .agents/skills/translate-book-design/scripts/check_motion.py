"""Exercise the offline readers with normal motion enabled."""

from playwright.sync_api import TimeoutError as BrowserTimeout


def check_motion(browser, folder, name, width, failures, capture_page):
    """Exercise the animated path separately so screenshots never disable transitions."""
    dual = name == "book_bilingual"
    mobile = width <= 768
    side = dual and width >= 1100
    page = browser.new_page(offline=True, reduced_motion="no-preference", is_mobile=mobile,
                            has_touch=mobile, viewport={"width": width, "height": 844 if mobile else 900})
    page.set_default_timeout(3500)
    label = f"{name} {width}px motion"

    def check(ok, message):
        if not ok:
            failures.append(f"{label}: {message}")

    def settle():
        page.wait_for_function("!document.getAnimations().length")

    def activate(link):
        if mobile:
            link.tap()
        else:
            link.press("Enter")

    page.on("pageerror", lambda exc: check(False, str(exc)))
    page.goto((folder / f"{name}.html").as_uri())
    page.evaluate("document.fonts.ready")
    toggle = page.locator("#tocToggle")
    chapter = page.locator(".simple-toc a").last
    panel = page.locator("#tocSidebar")
    if side:
        row = page.locator("#p4")
        row.evaluate("el => scrollBy(0, el.getBoundingClientRect().top - 100)")
        start = row.bounding_box()["y"]
    try:
        # Inspect an in-flight frame without depending on wall time or a fast CI host.
        mid = page.evaluate("""() => {
            const button = document.querySelector('#tocToggle');
            const sidebar = document.querySelector('#tocSidebar');
            const before = button.getBoundingClientRect().left;
            button.click();
            for (const animation of document.getAnimations()) {
                animation.pause();
                animation.currentTime = animation.effect.getTiming().duration / 2;
            }
            const rect = sidebar.getBoundingClientRect();
            return {before, button: button.getBoundingClientRect().left, edge: rect.right,
                    width: rect.width, shade: +getComputedStyle(document.querySelector('#tocOverlay')).opacity};
        }""")
        check(0 < mid["edge"] < mid["width"], "missing panel entrance")
        if mobile:
            check(mid["button"] == mid["before"], "bottom button moved")
        else:
            check(0 < mid["button"] - mid["edge"] < 24, "button detached from panel")
        if not side:
            check(0 < mid["shade"] < 1, "missing scrim fade")
        capture_page(page, folder / f"{name}-{width}-opening.png", animations="allow")
        # Reverse before the entrance finishes, and reopen during the exit.
        check(page.evaluate("""() => {
            document.getAnimations().forEach(animation => animation.play());
            const panel = document.querySelector('#tocSidebar');
            const button = document.querySelector('#tocToggle');
            button.click();
            const exiting = panel.inert && panel.getAnimations().some(a => a.transitionProperty === 'transform');
            button.click();
            return exiting && !panel.inert;
        }"""), "interrupted close left stale panel state")
        settle()
        if side:
            check(abs(row.bounding_box()["y"] - start) <= 1, "opening displaced the reading row")
        page.keyboard.press("Escape")
        settle()
        check(not panel.is_visible() and toggle.evaluate("el => el === document.activeElement"),
              "Escape did not hide the panel and return focus")
        if side:
            check(abs(row.bounding_box()["y"] - start) <= 1, "closing displaced the reading row")

        # Navigate from another screen. A far jump should already have landed
        # when the mark appears, and the paired headings should light together.
        page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
        activate(toggle)
        settle()
        check(page.locator(".simple-toc a").first.evaluate("el => el === document.activeElement"),
              "opening failed to focus the first chapter")
        activate(chapter)
        page.wait_for_function("document.querySelector('main .tb-arrival')")
        check(page.locator("h2.tb-arrival").count() == (2 if dual else 1), "wrong headings marked")
        check(-1 <= page.locator(":target").bounding_box()["y"] < 40, "wrong destination")
        page.wait_for_function("""() => document.getAnimations().some(a =>
            a.animationName === 'tb-arrive' && a.currentTime >= 180)""")
        capture_page(page, folder / f"{name}-{width}-arrival.png", animations="allow")
        page.wait_for_selector(".tb-arrival", state="detached")
        check(page.evaluate("!!document.querySelector(':target')"), "mark removal cleared the anchor")

        # The browser must win if Back interrupts a short jump. Use the first
        # animation frame so the test does not race a 200 ms timer.
        page.go_back()
        if not side:
            activate(toggle)
            settle()
        origin = page.evaluate("() => { scrollTo(0, 400); return scrollY; }")
        first = chapter.evaluate("""el => new Promise(resolve => {
            el.click();
            requestAnimationFrame(() => {
                resolve(scrollY);
                history.back();
            });
        })""")
        check(first == origin, "nearby link jumped instead of scrolling")
        page.wait_for_function("!location.hash")
        settle()
        check(page.evaluate("scrollY") == origin and not page.locator(".tb-arrival").count(),
              "a short scroll or mark survived Back")
        if side:
            # Save a position with the sidebar open, return with it closed.
            row.evaluate("el => scrollBy(0, el.getBoundingClientRect().top - 100)")
            activate(chapter)
            page.wait_for_selector(".tb-arrival", state="attached")
            page.keyboard.press("Escape")
            settle()
            page.go_back()
            page.wait_for_function("Math.abs(document.querySelector('#p4').getBoundingClientRect().top - 100) <= 1")
            check(not page.locator(".tb-arrival").count(), "Back replayed the chapter mark")
        fragment = chapter.get_attribute("href")
        page.goto("about:blank")
        page.goto((folder / f"{name}.html").as_uri() + fragment)
        page.wait_for_selector("h2.tb-arrival", state="attached")
    except BrowserTimeout as exc:
        check(False, str(exc).splitlines()[0])
    finally:
        page.close()
