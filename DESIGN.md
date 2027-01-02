# Reader design

This repository generates offline books. A reader may spend an hour following a
translation, compare a difficult passage with its source, then jump to a chapter
on a phone. Keep text, illustrations and navigation usable at each of those
sizes. Python builds standalone HTML from Markdown. Calibre also consumes the
document template for DOCX, EPUB and PDF. No component library, web font, remote
resource or client-side build step is needed.

## One layout system

Use [Fluent 2 Layout](https://fluent2.microsoft.design/layout) as the basis.
Its manuscript grid limits line length, it uses a 4 px spacing unit, and
its reflow model works for parallel text. The measurements below are project
decisions in CSS pixels at the default text size. They preserve the reading
modes established by this project.

| Official guidance reviewed | Decision for these readers |
| --- | --- |
| [Apple HIG · Layout](https://developer.apple.com/design/human-interface-guidelines/layout) | Keep content in reading order. Respect safe areas, larger text and localized control names. Check at narrow and wide window sizes. |
| [Material 3 · Canonical layouts](https://m3.material.io/foundations/layout/canonical-examples/overview) | Treat the contents panel as a secondary task. Overlay it when space runs out. Both languages carry equal information, so give them equal columns. |
| [Fluent 2 · Layout](https://fluent2.microsoft.design/layout) | Use one centered manuscript or two aligned manuscripts. Group by proximity. Align repeated text edges and center icons within their targets. |
| [Carbon · Spacing](https://carbondesignsystem.com/building-blocks/foundations/spacing/overview) | Keep each increment constant. Switch which increment a component uses at a breakpoint. Let the pair own the space between paragraphs. |
| [Atlassian · Spacing](https://atlassian.design/foundations/spacing/) | Name and reuse spacing. Use small steps inside controls, medium steps within a passage and larger steps between sections. |
| [Ant Design · Layout](https://ant.design/docs/spec/layout/) | Define the flexible width and fixed gutter explicitly. A 24-column dashboard would add subdivisions a book does not need. |

## Grid and reading order

| Available width | Text and margins | Table of contents |
| --- | --- | --- |
| Through 480 | 16 px on both sides. Reduce list indentation. Keep body text at least 1 rem. | Use a 60 px bottom bar plus the safe area, with the button on the right. The overlay leaves room for the close control at 320 px. |
| 481–768 | 24 px inner padding on both sides. The 700 px single-page cap still applies. A pair stacks source first with 8 px to its translation. | Same overlay and button. Reserve space below the final paragraph. |
| 769–1099 | Center a single page up to 700 px with 32 px padding. Bilingual pages use 80 px per side and a 48 px gutter. | Button in the left margin. Opening the panel locks background scrolling. |
| 1100 and wider | Keep the same single page. Cap a spread at 1280 px including its margins. | In bilingual mode the panel sits beside the page. The text can scroll and retains its width cap. |

* Set each paired column to `minmax(0, 1fr)`. Top-align corresponding blocks.
  The taller side sets the next row's start. Keep shared figures and preserved
  originals full width. Never discard text to balance columns.
* Use an 800 px maximum for the export preview. Keep print margins under the
  printer's control. Hide navigation in print, keep headings with what follows
  and avoid splitting figures. Check the actual exported formats after changes
  to shared or export styles.
* Keep long links and headings inside the text column. Wide tables and code
  scroll locally on screen. Maintain image proportions and let captions wrap.

The shared styles in [reader.css](scripts/reader.css) are inlined for both
templates. The current breakpoint widths are 480, 768 and 1100. Test both
sides of each change. Widen the gutter before allowing text to run under a
control.

## Tokens and hierarchy

Edit [the token registry](scripts/design_tokens.py) first. Reference a name such
as `$tb-space-4$` in a trusted template. The builder expands these to literal
values **before** adding book data. This keeps media queries and Calibre output
portable and leaves examples inside a book alone. In the browser only, the
eight palette tokens resolve to custom properties with the original colors
as fallbacks. The paper choice overrides them on screen.

| Role | Scale and use |
| --- | --- |
| Space | One step is 0.25 rem. Use 4/8/12 px for small gaps, 16/20/24 px for text and insets, 32/40/48 px for sections and columns. The 80 px rail accommodates the control. |
| Type | Use the language's font stack. Body 16–18 px, secondary text 14–16 px, section headings 20–24 px, title 28–32 px. Use line height 1.8 for reading and 1.4 for headings. Print uses 12 pt body type. |
| Surfaces | Paper, ink, secondary ink, muted surface, hairline and one link accent. Keep source text legible. Use underlines for inline links and a visible focus outline. Reserve the highlight for a navigation target. |
| Shape | Use 4 px for inline elements and 8 px for controls or blocks. Keep illustrations unframed. Use 1 px dividers and a 2 px focus ring. |
| Controls | Center the contents icon in a 48 px square, 44 px on narrow screens. Give links in the panel at least 44 px height. Localize the button, expose its expanded state and return focus on Escape. |

Use fewer dividers where spacing already groups elements. Keep more space before
a chapter than between a heading and its text. Let paragraphs in a pair use
their parent's padding at the edges. Keep the source visually quieter on small
screens. Preserve CJK emphasis and language-specific font fallbacks, unindented
verse and word spacing in Latin scripts. Allow wrapping and zoom. Honor reduced
motion.

Do not introduce literal lengths, radii, font sizes, colors or component
dimensions in reader styles. Zero, intrinsic sizing and proportional layout
(`100%`, `1fr`, viewport height, safe-area calculations) describe geometry.
Add a token for any new fixed measurement and explain the need here. Keep
language fonts in the existing language configuration.

When a book has at least two usable chapter starts, the HTML readers offer
continuous and chapter reading at the top and in the contents panel. The
chapter controls use the existing touch targets, type and paper palette.
Keep the active entry visible in the contents, and use the same previous,
contents and next controls above and below the chapter. On narrow screens
use shorter direction labels and retain each destination in the accessible
name. The `chapter-reflow` threshold reserves 18 rem for a row of three
controls. Measure the available width in rem so larger text can trigger
stacking even on wide screens. Hide other chapters only on screen. Preserve
paired rows, links and the full manuscript for printing or reading without
JavaScript.

The optional HTML figure overlay uses `leading-diagram` for one or two lines
of tightly set labels inside a measured image region. Positions, font size and
background follow the original pixels. Keep ordinary reading controls and the
complete label table outside that coordinate system.

### Comics

The comic reader centers landscape artwork on a folio with a small running
title, zoom and save actions above, and the three reading modes below. The
folio tokens give this surface its own warm paper, ink, secondary ink, rule
and vermilion accent. The 900 px width cap, 36 px inset (space-9), 0.22 em
title tracking and 8 px active dot leave the illustration visually dominant.
A short landscape screen and a portrait comic in a wide window can put art
and dialogue side by side. Reserve three fifths of that spread for the art.
Keep the art in view while the dialogue scrolls. Choose tracking from each
title or line of dialogue, since the filename may use another language.
Omit tracking and the balancing title inset if any letters need to join.

Use an equal source and translation column when the dialogue has at least
700 px. Otherwise stack the two within one selectable row, source first.
Keep page navigation for multi-page books. Tap mode starts with the original art.
A tap replaces just the selected lettering in place. Another tap restores
the original. Keep the artwork stationary and never jump to the transcript.
Explicit line navigation may bring a new balloon into view. If possible trace a
closed balloon from its paper pixels so tapping its margins also works.
Otherwise use the measured text as the tap target. Preserve the original
line art. In tap mode, trace the selected balloon in vermilion. Use a thin
rectangle for a caption without a closed outline. Clear both on deselection.
Arrow keys step through dialogue in tap mode and turn the page at either
end. Reserve the measured height of the mode bar for keyboard focus.

Overlay positions and type sizes use source pixels, measured with
the browser font before scaling. Start at the original estimated em. Reduce
it only if the browser cannot fit the wrapped text in the safe area.
Vertical CJK runs start on the right. Prefer a locally installed Noto Sans
CJK variant for the target language so ideographs and Latin text share
vertical metrics. Fall back to the system font. Only standalone two-digit numbers
occupy one upright cell. Keep amounts, decimals and Latin codes in one
orientation. When space permits, use 1.28 leading (leading-balloon) and 0.04 em
tracking (balloon-tracking) to give vertical strokes more separation.
Do not add a column or shrink type to make room for extra tracking.
Never split a word to make it fit. If letters would cross a border or a glyph
touches the balloon outline, leave the original in full overlay mode. For
tap mode, show a temporary translation centered over the source text when
the lettering cannot fit safely or the tapped text is clipped by the viewport.
Once a complete note fits over its source, keep it anchored to the page.
Scrolling past it during a window resize must not reposition it.
If the page scale makes a placed translation smaller than the secondary
caption (type-small), offer a closer view centered on that line. Keep the
whole panel and its typography at the same scale. Keep the action in the
sticky mode bar. At 48 rem (folio-actions) the bar has room for the three
centered modes and a separate action on the right. Below that width use
compact mode buttons and a labelled magnifier icon. Measure the bar at
the reader's current text size. Changing just the height of the window must
preserve the reading position and pan.
Keep the complete transcript available, including lines without coordinates.
Art taller than the window scrolls to its last row and stays there, so every
part of the page and its controls can be reached beside a long list. Do not
shrink it, which would make the lettering harder to read. With scripting
disabled or when printing, show all original pages and pairs. Size limits for
the screen never apply to paper.

## Motion in the offline readers

Keep the manuscript still on load, while reading and on history traversal.
Only the browser template uses motion. Keep it out of the shared print and
Calibre styles. The times below live in the token registry.

* The contents panel opens in 180 ms with a quick start and closes in 140 ms
  with ease-in. Reverse from the current position on a second click. Move the
  desktop button with the panel and leave the phone button in its corner.
  Fade the scrim with the panel. Switch the button's ink and paper together
  to keep its icon legible. Allow 80 ms for a press and 120 ms for feedback.
* On wide bilingual pages, reflow once. Keep the chapter reader's saved
  paragraph in place. Books without chapter controls use the row a quarter of
  the way down the screen, including the visible fraction of a tall paragraph.
  On Back, correct the saved scroll position only if the column width changed.
* Keep the browser's link destination, history and focus. An explicit jump
  within one viewport takes up to 200 ms. Go straight to farther destinations.
  Keep chapter turns and contents jumps with a reading mode switch instant
  so a mode change always sees the selected chapter. Leave 16 px above the target. Mark both headings of a
  bilingual chapter together, or just the selected footnote or reference.
  The pale yellow builds for 120 ms, holds for 600 ms and fades over 480 ms.
  Reader input and Back interrupt the jump.
* With reduced motion, switch states immediately and show a temporary,
  still mark. Never animate the focus ring or depend on a transition ending
  to unlock the page or take a closing panel out of keyboard navigation.

## Immersive reading

Keep the paragraph still while changing its surroundings. All three modules
below are inlined in the HTML reader. They need no fonts, servers or libraries.

* Put Aa beside the contents button on the phone and below it in the desktop
  margin. A downward reading gesture of one touch target hides the phone bar.
  Reversing by one control inset, tapping, using the keyboard or reaching either
  end brings it back. Use the same 140/180 ms travel as the contents panel.
  Move the controls together, without changing the book's height.
* Let Aa open a 22 rem settings dialog. Use 120 ms for its short entrance.
  Apply size and leading to the manuscript, retaining the paragraph near the
  upper quarter of the screen. Keep controls independently sized. White, warm
  and night paper share the same contrast requirements. Keep transparent
  artwork on white at night. Store only the settings in local browser storage.
  If storage is unavailable the controls still work for this visit.
* Default to the existing bilingual layout. On wide screens, lightly shade both
  sides of a hovered or focused pair together. In on-demand mode use a single
  manuscript. Put the disclosure in the translated paragraph's indent. Reveal
  the source underneath with a hairline at the start and turn the chevron in
  120 ms. Never hide unpaired sections, fallback chunks, poetry, illustrations,
  headings, tables or notes. Allow text selection and links in both languages.
* Open an unlinked illustration in a full-screen dialog. Keep the aspect ratio
  and the diagram's visible labels. Allow 120 ms to fade in. Follow two fingers
  directly during zoom and pan. Keep the zoom controls outside the artwork,
  and restore focus and reading position on exit.
* Skip transitions with reduced motion. Keep all text and original image
  placement on paper and when scripting is disabled.

## Every frontend change

1. Read this file and the [reader design skill](.agents/skills/translate-book-design/SKILL.md)
   before editing. Include new pages and generated UI in its render checks.
2. Run the token and layout tests. Build fresh pages in a new directory under
   `tests/.artifacts/`. Existing output can be cached.
3. Run the skill's browser check. Open the resulting phone, tablet, desktop,
   open-contents and print screenshots. Check row starts, whitespace, type
   hierarchy, wrapping, interaction states and the last readable line. Exercise
   the changed state with representative content.
4. Fix each defect in the source, rerun the checks and inspect fresh images.
   Report the evidence and any untested states. A missing browser or screenshot
   leaves visual verification incomplete.

The [Reader layout workflow](.github/workflows/reader.yml) runs the same
checks for pull requests touching reader code. Its screenshot artifact contains
only the generated sample PNGs and expires after seven days. Review the images
even when the geometry checks pass.
