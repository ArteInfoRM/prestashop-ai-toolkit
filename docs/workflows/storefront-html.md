# Authoring shop content for Warehouse, Classic and Hummingbird

Use this guide for product descriptions, category introductions, CMS pages and
editorial blocks. A shop can use a child theme, different assets per page, or
IQIT Elementor widgets. The same PrestaShop installation can serve shops with
different themes.

## Identify the rendering context

1. Resolve the site, shop ID, storefront domain, language and destination field.
   Distinguish a rich-text field from metadata or a page-builder widget.
2. Confirm the active theme and any parent for that shop from the merchant's
   theme settings or an available theme manifest and the CSS actually loaded on
   the target page. The PrestaShop version alone does not identify the theme.
3. Pick classes from the matching column below. For a child theme, inspect its
   loaded overrides too. If the theme is unknown, draft semantic HTML using the
   product-copy example until the storefront can be checked.

## Let the theme control typography

Use headings for the document hierarchy, paragraphs for body copy and
`strong` or `em` for meaningful emphasis. Let the active theme or child theme
supply the font family, size, weight, line height and colors for those elements.
Use existing theme classes when the layout calls for a button or an introduction.

When pasting content into a rich-text editor, remove copied `<font>` tags
and inline font or color declarations while preserving links and emphasis.
Omit external font imports. In IQIT Elementor leave each widget's typography
and text color at the theme defaults. If the merchant requests a shop-wide
font change, handle it in the theme settings or child stylesheet so it applies
consistently across pages.

## Classes for editor-authored fragments

The selectors below were checked in the distributed `assets/css/theme.css`
bundles for the listed versions. These are examples for editorial content.
Later releases, merchant overrides and the editor's HTML filters can affect
the result.

| Purpose | Warehouse 4.7.3 / 4.8.2 | Classic 3.1.2 | Hummingbird 2.1.2 |
| --- | --- | --- | --- |
| Two columns, stacked on small screens | `row` with `col-12 col-md-6` children | `row` with `col-xs-12 col-md-6` children | `row` with `col-12 col-md-6` children |
| Center text | `text-center` | `text-xs-center` | `text-center` |
| Space below a block | `mb-3` | `mb-3` | `mb-3` |
| Introductory paragraph | `lead` | `lead` | `lead` |
| Responsive image | `img-fluid` | `img-fluid` | `img-fluid` |
| Primary link styled as a button | `btn btn-primary` | `btn btn-primary` | `btn btn-primary` |

For a new class, locate the selector in the loaded stylesheet, including its
ancestor and media-query conditions. A class found only below a product-card
selector may have no effect inside a CMS page. Check the computed style at the
target viewport before adding the class to a shop-specific reference.

## Semantic product description

Use the page's existing product title as the H1. For a short description use a
paragraph; a long description can add headings and a list. Replace the example
with verified product facts in the selected language.

```html
<h2>Package contents</h2>
<ul>
  <li>One wall bracket</li>
  <li>Two mounting screws</li>
</ul>
```

Escape literal ampersands as `&amp;`. Before submitting a fragment, verify the
destination field, its length limit and the markup supported by the API client
in use. Keep styled fragments as editor drafts when the available workflow
only supports plain text or semantic elements without attributes. Metadata
fields take plain text.

## Two-column block for a rich-text editor

For Warehouse and Hummingbird, paste this fragment into a CMS rich-text field
in HTML source mode. For Classic, replace both occurrences of `col-12` with
`col-xs-12`. The headings follow the page's existing H1.

```html
<div class="row">
  <div class="col-12 col-md-6 mb-3">
    <h2>Before installation</h2>
    <p>Check the available space against the dimensions on the product page.</p>
  </div>
  <div class="col-12 col-md-6 mb-3">
    <h2>After installation</h2>
    <p>Keep the assembly instructions for future maintenance.</p>
  </div>
</div>
```

In Warehouse's IQIT Elementor, use its own columns when the merchant is editing
a builder layout. Put the heading and paragraph inside each text widget. For a
live product list or carousel, select the shop's installed widget and configure
the products there. Pasted product-card HTML, countdown attributes or slider
classes cannot supply product data, update prices or initialize a widget.

## Check the delivered fragment

- Match heading order to the surrounding page. Use meaningful link labels and
  descriptive alt text for informative images. Use verified storefront URLs
  for links and assets. Escape text and attribute values for their HTML context.
- Keep scripts, inline event handlers, embedded styles, Smarty and Twig out of
  editor fields. Reuse the theme stylesheet and existing page container.
- Preview the actual shop and language at narrow and wide widths. Check the
  saved markup for stripped classes, confirm that columns stack, and check for
  horizontal scrolling. For product lists, check how many cards are rendered
  in the initial HTML, including slides initially hidden from view.
- When delivering a draft, identify the shop, language, theme/version if known,
  target field and where it was previewed. Distinguish a selector verified in
  a theme bundle from a result observed in the merchant's storefront.
