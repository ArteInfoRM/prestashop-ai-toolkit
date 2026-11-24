# Webservice permissions

Use this guide when the user asks which permissions to enable. Do not explain
permissions before every operation or add unsolicited permission checklists.
When guidance is requested, name the target site, PrestaShop version, intended
operation, required resources and methods, and any shop scope. Use version-matched
documentation. Internal permission verification and access-error diagnosis still
apply during ordinary API work.

In the back office, open Advanced Parameters > Webservice, enable the Webservice,
and create or edit an active key. Select only the resource rows and method columns
required for that task. In multistore, associate the key with the intended shops.
The local credential alias does not set server permissions.

## Full catalog management profile

For an explicitly requested full catalog access profile, use
[config/catalog-permissions.json](../config/catalog-permissions.json) as the
portable permission blueprint. It contains resource names and methods only,
never credentials. This file does not modify server rights by itself.

Select the profile only for an explicitly authorized site and shop scope.

| Catalog resources | Purpose | Methods |
| --- | --- | --- |
| products | Create, edit, activate/deactivate, delete; translations, prices and associations | GET, HEAD, POST, PUT, DELETE |
| categories | Category tree, content and product categorization | GET, HEAD, POST, PUT, DELETE |
| manufacturers, suppliers, product_suppliers | Brands, suppliers and product-supplier records | GET, HEAD, POST, PUT, DELETE |
| combinations, product_options, product_option_values | Combinations, attribute groups and attribute values | GET, HEAD, POST, PUT, DELETE |
| product_features, product_feature_values | Features and feature values | GET, HEAD, POST, PUT, DELETE |
| specific_prices, specific_price_rules | Product discounts and catalog price rules | GET, HEAD, POST, PUT, DELETE |
| tags, product_customization_fields | Tags and customization fields | GET, HEAD, POST, PUT, DELETE |
| images, attachments | Images and attached files | GET, HEAD, POST, PUT, DELETE |
| stock_availables | Existing available quantity rows | GET, HEAD, PUT |

For supported generic resources, PATCH is additionally enabled on PS 8 and 9.
PS 1.7.8 does not accept PATCH. Images and attachments use their own handlers;
PATCH is not enabled for them. Check each installation's forbidden_method list
and do not enable POST or DELETE for stock_availables: these methods are forbidden
by the API. Stock rows are generated through product/combination creation.

Activation/deactivation changes the `active` field of products with PUT (or a
supported PATCH). No additional activation permission exists. Deleting a product
uses products DELETE; permission to delete is not an instruction to delete one.

Reference resources receive GET + HEAD only: languages, currencies, taxes,
tax_rules, tax_rule_groups, shops, shop_groups, shop_urls, groups, countries,
states, zones, carriers, image_types, stocks, stock_movements,
stock_movement_reasons, warehouses and warehouse_product_locations when available.
These allow ID resolution, tax/currency lookup and stock context checks.
warehouse_product_locations is absent on the tested PS 9.0.3 instance and was
skipped there. This profile does not grant customer, order, cart, employee,
address or global configuration access.

Keys and their original shop associations remain unchanged. Some catalog
entities are global or shared across shops; a key shop association and id_shop
parameter do not guarantee that every resource modification is shop-isolated.
Inspect the target resource and associations before writing shared catalog data.

For supported writes and the narrow rights each operation needs, consult the
[product workflows](workflows/products.md), [images](workflows/images.md)
and [stock](workflows/stock.md). DELETE rights are unnecessary for these operations.

## PS 8.2 example: product and category metadata

For reading and modifying existing records through GET followed by PUT:

| Resource row | GET | PUT | Purpose |
| --- | --- | --- | --- |
| products | Required | Required for edits | Read and update existing product metadata |
| categories | Required | Required for edits | Read and update existing category metadata |
| languages | Optional | Disabled | Resolve language IDs and ISO codes if not already known |
| shops | Optional in multistore | Disabled | Resolve internal shop IDs if needed |
| shop_groups | Optional in multistore | Disabled | Inspect group scope if needed |

For an audit, export or change preview, enable GET only on the relevant resource
rows. If the task concerns products alone, categories permissions are unnecessary.
POST (creation), DELETE (deletion) and HEAD are unnecessary for this workflow.
Do not enable every row or every permission column.

PS8 also documents PATCH for partial updates. If a future implementation uses
PATCH and the target installation advertises it, request PATCH instead of PUT
on the resources being edited. Do not request both merely as a fallback. GET
is still needed for reading the current state and verifying the result.

`meta_title`, `meta_description` and `meta_keywords` belong to the products and
categories resources, so no separate metadata permission is required. These
values are multilingual: resolve the correct language IDs and preserve the
languages outside the requested change. `link_rewrite` is the friendly URL field;
changing it requires an explicit URL-change task, not just a metadata request.

Legacy permissions apply to a resource and HTTP method, not individual fields.
A products PUT key can modify other writable product fields too. Calling a local
profile `seo-write` does not enforce a server-side SEO-only restriction.

For PUT writes, fetch the full record XML and preserve unrelated writable
fields and associations; omit non-writable fields according to the target schema.
A narrow GET projection is useful for inspection but cannot simply be sent as
a complete PUT document. Validate the intended fields against the live synopsis
and verify the changed values afterward.

## Verify without writing

The API root lists resources and method flags such as `get`, `put` and `patch`.
Inspect those flags using the selected key, then use a narrow GET of the resource
to confirm read access. A successful connection check alone does not confirm
all resource rights. Advertised write rights are not an executed write test.
Do not request broader rights on a 403 before identifying the missing method,
resource or shop association.

The bundled client can discover resources, inspect schemas and read metadata.
Examples of product XML writes include `set-reference`, `set-meta` and `set-price`, using
products GET + PUT for references, selected-language metadata and base prices. Category metadata uses catalog-update. See the [catalog entity workflow](workflows/catalog-entities.md) for entity and association permissions.

## Product image upload

When permission guidance is requested for product images, enable `images` POST
for adding images and `images` GET for verification. `products` GET is also needed
by the upload workflow to snapshot and verify product associations. PUT, PATCH,
DELETE and HEAD on images are not needed for adding a new image.
`upload-image` uses `/api/images/products/{product_id}` with multipart form field
`image`. It does not use products PUT for image uploads.

## Stock quantity additions

When permission guidance is requested, enable `stock_availables` GET + PUT for
reading and updating existing quantity rows. `products` GET is used by `add-stock`
to verify the product and combination. POST, DELETE, PATCH and HEAD are unnecessary
for this PUT workflow. Enabling rights does not add shared-stock support to the client.

## Official references

- [Configure Webservice keys and rights](https://devdocs.prestashop-project.org/8/webservice/tutorials/creating-access/)
- [Methods, discovery, full PUT and partial PATCH](https://devdocs.prestashop-project.org/8/webservice/getting-started/)
- [Product fields](https://devdocs.prestashop-project.org/8/webservice/resources/products/)
- [Category fields](https://devdocs.prestashop-project.org/8/webservice/resources/categories/)
