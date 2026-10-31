# Layout system

How the storefront CSS (`static/css/main.css`) is put together: the box model, spacing,
layout primitives and how long content is kept from breaking the page. Plain CSS, no
framework and no build step (decision D22).

## 1. The box model

Every element is a box made of four layers:

```
+------------------------------- margin -------------------------------+
|  +---------------------------- border ---------------------------+   |
|  |  +------------------------- padding -----------------------+  |   |
|  |  |                                                         |  |   |
|  |  |                       content                           |  |   |
|  |  |                                                         |  |   |
|  |  +---------------------------------------------------------+  |   |
|  +---------------------------------------------------------------+   |
+----------------------------------------------------------------------+
```

- **content**: the text or image.
- **padding**: space inside the border. It takes the element's background colour.
- **border**: the visible edge.
- **margin**: space outside the border. Always transparent.

### `box-sizing: border-box` everywhere

By default (`content-box`), `width` sets only the content, and padding and border are added on
top. An input with `width: 100%; padding: 0.5rem; border: 1px` would then be 100% + 1rem + 2px
wide and stick out of its container.

The stylesheet starts with:

```css
*, *::before, *::after { box-sizing: border-box; }
```

Now `width` includes padding and border, so `width: 100%` means exactly the container's width.
Every size in the stylesheet relies on this.

## 2. Spacing scale

All margins, paddings and gaps use one of six tokens (CSS custom properties in `:root`):

| Token | Size | Typical use |
|---|---|---|
| `--space-1` | 0.25rem (4px) | label to input, inside dense rows |
| `--space-2` | 0.5rem (8px) | input padding, small gaps |
| `--space-3` | 1rem (16px) | card padding, page side padding, grid gaps |
| `--space-4` | 1.5rem (24px) | between sections of a page |
| `--space-5` | 2rem (32px) | top of the page content |
| `--space-6` | 3rem (48px) | bottom of the page content |

Sizes are in `rem` (relative to the browser's font size), so the whole layout scales when a
visitor increases their default text size.

## 3. Who owns the space

**Components have no outer margin. The parent layout puts the space between its children with
`gap`.**

Why:

- A component (card, form, message) can be placed anywhere without carrying spacing meant for
  another page.
- Vertical margins between siblings *collapse*: a 16px bottom margin above a 24px top margin
  gives 24px, not 40px. That is correct CSS but hard to predict. `gap` never collapses.
- `gap` only goes *between* items, so there is no stray space after the last one.

Padding stays with the component: a card owns the space between its border and its content.

The few exceptions are commented in the CSS, for example `margin-top: auto` on the price in a
product card, which pushes it to the bottom so prices line up across cards of different heights,
and the bottom margin under the "More filters" summary (a `<details>` summary is not a flex item
of its panel, so `gap` cannot space it).

## 4. Layout primitives

| Class | What it does |
|---|---|
| `.container` | Centred column, at most 72rem wide, with `--space-3` padding on both sides so text never touches the screen edge on phones. |
| `.stack` | Vertical flex column; children separated by `gap` (`--space-4`, or `--space-2` with `.stack--tight`). |
| `.cluster` | Horizontal row that wraps (buttons, links, the header navigation). |
| `.catalog` | Product list page: filters above the results, and a 16rem sidebar beside them from 60rem wide. |
| `.product-grid` | `repeat(auto-fill, minmax(min(100%, 14rem), 1fr))`: as many columns as fit, each at least 14rem. No breakpoints needed; `min(100%, ...)` stops a single column overflowing on very narrow screens. |
| `.product-detail` | Gallery and product text side by side from 48rem wide, stacked below that. |

Grid columns use `minmax(0, 1fr)` instead of plain `1fr` where content may be wide. `1fr` alone
has a minimum of the content's own width, so one long word could stretch the column.

Layouts are mobile first: the base rules are for phones, and `min-width` media queries add the
wider arrangements.

On the product list, category, price and sort sit in a native `<details>` panel ("More filters")
so products are visible on a phone without scrolling past the filters. The panel starts open when
one of its filters is in use or has an error, and `static/js/filters.js` opens it on screens at
least 60rem wide, where the sidebar has room. Without JavaScript it stays collapsible.

## 5. Overflow: long content

| Problem | Rule |
|---|---|
| Long unbroken words (SKUs, URLs in descriptions, long compound words) | `overflow-wrap: break-word` on `body`; `anywhere` on headings, product names, details and descriptions, which also lets grid and flex items shrink below the word's width. |
| Long product names in cards | Cut to two lines with `line-clamp: 2` and "…". The complete name is still the link text, so screen readers and search read all of it. |
| Long email address in the header | One line, `text-overflow: ellipsis`, full address in the `title` attribute. |
| Prices | `white-space: nowrap`: an amount and its currency never split across lines. |
| Descriptions | `max-width: 65ch` for readable line length, `hyphens: auto` (uses the page's `lang`). |
| Breadcrumbs | Flex row with `flex-wrap: wrap`: extra levels go onto a new line. |
| Product images | A fixed 4:3 box (`aspect-ratio`) with `object-fit: cover`; tall or wide photos are cropped, never stretched. `width`/`height` attributes let the browser reserve the space before the image loads. |

Wide data tables with sticky headers (checklist item 8, admin order tables) come with the orders
step, when there is a table to apply them to.

## 6. Accessibility basics

- Text colours meet WCAG AA contrast (4.5:1) on the page and card backgrounds.
- Keyboard users get a visible focus ring (`:focus-visible`) and a "Skip to content" link as the
  first focusable element.
- Product cards are fully clickable through the name link's `::after` overlay, so there is still
  one link per card for screen readers, not several.
- Messages have a written label ("Done:", "Error:") as well as a colour.
- `prefers-reduced-motion` turns off transitions.
- System fonts only: no font downloads and no requests to third parties.
