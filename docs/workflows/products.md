# Products workflow

If the user asks about permissions, consult the [permission guide](../permissions.md):
products GET for reads and previews; products GET + PUT for supported product
updates, or GET + verified PATCH for a partial-update implementation. Languages
GET is needed only when language mapping must be discovered. Do not repeat this
guidance for ordinary operations. The client supports targeted reference and selected-language
meta title/description and base price updates described below.

1. Select site, credential and internal shop scope; check the connection.
2. Inspect the `products` synopsis and the languages resource when multilingual
   fields are needed. Verify the requested fields against the target schema.
3. List only relevant fields, with explicit pagination and stable sort. For
   reference audits request `[id,reference]`, then identify missing values locally.
4. Fetch a single product only when its full fields are needed. Preserve language
   IDs and associations; a product ID is not a combination ID.
5. Present the relevant findings. Store full exports under local/, not in Git.

For proposed modifications, record target IDs, languages, shop scope and the
intended before/after values locally. Use the targeted commands below for supported writes.
Do not replace prices, associations, translations or unrelated fields merely
because a complete product document was fetched. Images and combination stock
require separate resources and workflows.

Example read:

```sh
python3 tools/ps_api.py get products --site shop-demo --credential read --display '[id,reference]' --limit 20
```

For a metadata audit on PS8.2:

```sh
python3 tools/ps_api.py get products --site shop-demo --credential read --display '[id,reference,meta_title,meta_description,meta_keywords]' --limit 20
```

Inspect each language value. Do not change link_rewrite as part of a metadata
task unless the user explicitly includes friendly URLs in the requested scope.

## Authorized reference change

Use `set-reference` for an existing product, with an explicit configured shop_id.
References accept 1-64 ASCII letters, digits, hyphens or underscores, subject to
the target schema limit. The command rejects references belonging to other
products and saves local snapshots before applying the write.

```sh
python3 tools/ps_api.py set-reference --site shop-demo --credential catalog-write --id 123 --reference DEMO-123
```

The command reads the full product, builds schema-aware PUT XML and preserves
translations and base field values. It omits read-only fields, virtual cover,
combination/type/position setters and associations, so unrelated setters are
not invoked. A second read detects changes during preparation; this is not an
atomic concurrency guarantee. The post-write GET must confirm the requested
reference and preserve all other returned values except date_upd. If the write
or verification fails, inspect the current product before considering a retry.

## Authorized metadata change

Use `set-meta` to replace meta_title and meta_description in one verified
language on an existing product. Confirm the language ID mapping on the target
shop; IDs are installation-specific. Use manufacturer sources for technical
claims and do not invent prices, offers or availability.

```sh
python3 tools/ps_api.py set-meta --site shop-demo --credential catalog-write --id 123 --language-id 1 --title 'Product name | Main feature' --description 'A factual description of the product and its main features.'
```

This command applies immediately using the same snapshot, concurrency check,
schema-aware PUT and full-record verification as reference updates. Title and
description must be nonempty plain text within both local and live schema limits.
It requires exactly one existing language entry for each field. Other languages,
meta_keywords, link_rewrite, descriptions and reference remain unchanged.
Missing or unsupported fields cancel the update; do not add guessed XML fields.
Aim for clear titles and concise descriptions rather than filling the API limits.

For image additions, follow the [image upload workflow](images.md).

## Authorized base price change

Use `set-price` to set the base product price excluding tax in the shop's default
currency. Resolve the actual currency on the selected shop before writing; do
not infer it from locale or product name. The command does not convert currencies.

```sh
python3 tools/ps_api.py set-price --site shop-demo --credential catalog-write --id 123 --price-excl-tax 100
```

The command accepts non-negative decimal text with a dot and at most six decimal
places. It formats the value to six decimals using Decimal, validates isPrice
against the live synopsis, and uses the shared snapshot, concurrency check, PUT
and full-record verification path. It preserves tax rules, ecotax, wholesale
price, unit price, discounts, combination price impacts and other returned values.
Shop scope is mandatory. Tax-inclusive prices depend on the existing tax settings,
customer address and pricing rules; verify those before reporting a total.
Base price updates were checked on PS 8.2.5; other version writes remain unverified.

## Brand association and percentage discounts

Use `set-brand` when the user authorizes creating/reusing a brand and associating
it with the product. Names currently accept 1-64 supported ASCII characters.
The command reuses one exact case-insensitive name match; ambiguous matches fail.
If absent, it creates a name-only active manufacturer, verifies it, and updates
only the product's id_manufacturer using the normal snapshots and verification.
Brand creation is not atomic with association; inspect partial results if it fails.

```sh
python3 tools/ps_api.py set-brand --site shop-demo --credential catalog-write --id 123 --name ASUS
python3 tools/ps_api.py create-discount --site shop-demo --credential catalog-write --id 123 --percent 20 --from '2026-10-07 00:00:00' --to '2026-10-30 23:59:59'
```

`create-discount` creates a specific_prices record for the configured shop, from
quantity one, for all currencies/countries/customer groups/customers/combinations.
Confirm these defaults match the requested task. Use explicit shop-local timestamps;
resolve the shop timezone and calendar year before writing. Inclusive deadlines
end at 23:59:59. price=-1 preserves the base price; reduction=0.2 means 20 percent.
Percentages use exact Decimal arithmetic and must be greater than zero and at most
100. This command does not activate products or change the tax rule or base price.

The command reuses an identical existing discount and rejects overlapping product
specific prices on the same/all shops. It checks up to 100 existing product prices
and refuses larger lists. Lookup and POST are not atomic. All creations validate
fields and required values against the live schema, save private plans/requests
and response/verification XML, send one POST, then verify the returned entity ID
and requested fields. Never blindly retry an uncertain creation. Brand association
verifies all other product values, except the server update timestamp and the
manufacturer_name value derived from the verified associated manufacturer.

## Product descriptions, virtual drafts and deactivation

Select the shop and resolve IDs on that shop. The following examples use
fictional values. These commands apply changes immediately and verify them.
Use a private UTF-8 JSON file under `local/` for the two structured inputs.

| Command | Webservice rights | Effect |
| --- | --- | --- |
| `set-product-copy` | products GET + PUT | Update selected description or SEO fields in one language |
| `create-virtual-draft` | products GET + POST | Insert an inactive, zero-priced virtual product with ordering disabled |
| `deactivate-product` | products GET + PUT | Set the selected product's active flag to zero |

For `local/copy.json`, include only the fields requested. For example,
`{"long":"<p>Assembly instructions.</p>"}` changes only the long description
in the selected language. Omitted fields retain their current values.
Descriptions accept well-formed fragments using p, h2, h3, ul, li, strong and
em without attributes (800 characters short, 16,000 long, subject to schema).
For styled CMS content see the [storefront HTML guide](storefront-html.md).

```json
{"short":"<p>Printable guide.</p>","long":"<h2>Contents</h2><p>Assembly instructions.</p>","title":"Assembly guide","snippet":"Printable assembly instructions."}
```

For `local/draft.json`, provide plain text for each selected language. Use the
same language IDs in every field. The first category is the default.
Resolve the brand and tax group before submission. A draft does not include
a downloadable file. If a creation request times out, look up its reference
and inspect local evidence before deciding whether to retry.

```json
{
  "reference": "GUIDE-001",
  "categories": [2],
  "brand_id": 0,
  "tax_group": 0,
  "texts": {
    "name": {"1": "Assembly guide"},
    "link_rewrite": {"1": "assembly-guide"},
    "description_short": {"1": "Printable guide."},
    "description": {"1": "Assembly instructions."}
  }
}
```

```sh
python3 tools/ps_api.py set-product-copy --site shop-demo --credential catalog-write --id 123 --language-id 1 --file local/copy.json
python3 tools/ps_api.py create-virtual-draft --site shop-demo --credential catalog-write --file local/draft.json
python3 tools/ps_api.py deactivate-product --site shop-demo --credential catalog-write --id 123
```
