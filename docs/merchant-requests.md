# From a merchant request to a Webservice operation

Use this map when the merchant describes a business outcome. The command names
below follow `python3 tools/ps_api.py`. Supply the site, credential and command
arguments from the linked workflows. Resolve IDs from the selected shop; the
same display name can identify several records.

## Connect and discover

For “connect Codex to my shop”, follow [setup](setup.md) and
[connections](connections.md). The client uses the legacy Webservice at
`/api/` on supported PrestaShop versions, including 9. A Webservice key has
permissions per resource and HTTP method. The PS9 Admin API uses OAuth2 and
separate scopes; the toolkit currently implements the Webservice adapter.

Use `check` for connectivity, then inspect available methods with `get` and
the selected credential. For field names, required values and associations,
consult the installation's own synopsis, for example:

```sh
python3 tools/ps_api.py get combinations --site shop-demo --credential read --schema synopsis
```

## Choose the operation

| Merchant intent | Webservice resource(s) | Toolkit operation and decision |
| --- | --- | --- |
| “Create a product.” | `products` | Choose `create-physical-draft` for a shipped item or `create-virtual-draft` for a virtual item. Both start inactive. |
| “Add Cotton to this shirt.” | `product_features`, `product_feature_values`, `products` | If Cotton describes composition, look up the feature and its value. Use `catalog-create product_features` or `catalog-create product_feature_values` only if a new definition is wanted. Use `catalog-associate feature` to add the value to the product. |
| “Let buyers choose size M.” | `product_options`, `product_option_values`, `combinations` | Resolve the Size group and its M value, creating either if needed. Use `catalog-create combinations` with the product ID and the full set of option values for the variant. |
| “Rename this category” or “put this product in Bags.” | `categories`, `products` | Use `catalog-update categories` with the category ID to edit its label. Use `catalog-associate category` with the product ID to add membership. Create a missing category under the intended parent with `catalog-create categories`. |
| “Set the brand” or “add a supplier.” | `manufacturers`, `suppliers`, `product_suppliers` | `set-brand` changes the product's manufacturer. Use `catalog-create suppliers` for a new vendor, `catalog-associate supplier` to link it to a product or combination, and `catalog-update product_suppliers` to edit that link's purchase price or reference. |
| “Add five size M units to shop 2.” | `products`, `stock_availables` | Resolve the product and its M combination in the target shop. Use `add-stock` with the product ID, combination ID and positive increment. Confirm the current quantity if “five units” could mean a desired total. |
| “Change the price” or “give this item 10% off.” | `products`, `combinations`, `specific_prices` | Use `set-price` for the base price excluding tax, `catalog-update combinations` for a variant's price impact, or `create-discount` for a dated product percentage discount. Coupon creation (`cart_rules`) is a separate operation outside the current CLI. |
| “Rewrite the description.” | `products` | Resolve the language and whether the merchant means visible copy or the search snippet. `set-meta` updates both SEO fields; `set-product-copy` accepts any subset of short description, long description, SEO title and snippet for one language. Preserve existing values outside the requested change. |

For ambiguous requests, ask the question that changes the write. For example:
“Should Cotton appear in the specifications, or should the customer select it
when adding the item to the cart?” Look up an existing definition before
creating one. Renaming a shared definition can change what other products show.

For stock, resolve whether the quantity belongs to the shop or shop group.
For category and feature assignment, confirm that the API view includes the
product's full existing memberships before submitting a list. A shop ID alone
does not establish complete visibility. See the [multistore guide](multistore.md),
[catalog JSON examples](workflows/catalog-entities.md),
[product workflow](workflows/products.md) and [stock workflow](workflows/stock.md).

## Upstream references

These links point to the PrestaShop 9.2.1 source documentation. They explain
business relationships and API architecture. For other releases, consult the
matching tag; available commands come from this client, and HTTP capabilities
come from the connected installation.

- Webservice key permissions and the separate OAuth2 API: [Webservice domain](https://github.com/PrestaShop/PrestaShop/blob/9.2.1/.ai/Domain/Webservice/CONTEXT.md) and [Admin API component](https://github.com/PrestaShop/PrestaShop/blob/9.2.1/.ai/Component/AdminAPI/CONTEXT.md).
- Catalog definitions and product ownership: [features](https://github.com/PrestaShop/PrestaShop/blob/9.2.1/.ai/Domain/Feature/CONTEXT.md), [attribute groups](https://github.com/PrestaShop/PrestaShop/blob/9.2.1/.ai/Domain/AttributeGroup/CONTEXT.md) and [combinations](https://github.com/PrestaShop/PrestaShop/blob/9.2.1/.ai/Domain/Combination/CONTEXT.md).
- Shop scope and common identity mistakes: [multistore](https://github.com/PrestaShop/PrestaShop/blob/9.2.1/.ai/MULTISTORE.md) and [cross-domain naming and identity](https://github.com/PrestaShop/PrestaShop/blob/9.2.1/.ai/GOTCHAS.md).
