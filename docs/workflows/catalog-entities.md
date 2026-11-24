# Physical products, catalog records and associations

Select the shop and credential explicitly. Resolve IDs and languages on the target
installation using GET. Inspect the live synopsis for the resource. Each write
uses a UTF-8 JSON object, supplied with `--file`. Keep real data under ignored
`local/`. IDs and quantities are JSON integers, flags are booleans, monetary
values are decimal strings, and translated fields map language IDs to text.

## Create a physical product

Use the same [draft JSON format](products.md#product-descriptions-virtual-drafts-and-deactivation)
as for virtual products. The first category becomes the default. The new physical
product starts inactive at zero price with ordering disabled. Price, stock,
supplier relationships and variants are separate operations.

```sh
python3 tools/ps_api.py create-physical-draft --site shop-demo --credential catalog-write --file local/draft.json
```

## Create and edit catalog records

```sh
python3 tools/ps_api.py catalog-create categories --site shop-demo --credential catalog-write --file local/category.json
python3 tools/ps_api.py catalog-update categories --id 12 --site shop-demo --credential catalog-write --file local/category-edit.json
```

Replace `categories` with the required resource. Create returns its verified ID.
For updates, give only the fields to change. A translation update can target a
single existing language. Create calls must satisfy the required live fields.
Descriptions in these catalog commands accept plain text.

| Resource | Example creation JSON (illustrative IDs) | Typical edit |
| --- | --- | --- |
| categories | `{"id_parent":2,"active":true,"name":{"1":"Bags"},"link_rewrite":{"1":"bags"}}` | Name, slug, description, meta title/description or visibility |
| suppliers | `{"name":"Example supplier","active":true}` | Name, visibility, translated description or metadata |
| product_features | `{"name":{"1":"Material"}}` | Translated feature name |
| product_feature_values | `{"id_feature":5,"value":{"1":"Cotton"}}` | Translated value |
| product_options | `{"group_type":"select","name":{"1":"Size"},"public_name":{"1":"Size"}}` | Internal or public translated name |
| product_option_values | `{"id_attribute_group":4,"name":{"1":"Medium"}}` | Translated name or hex color |
| combinations | `{"id_product":123,"minimal_quantity":1,"reference":"BAG-M","price":"2.50","option_values":[8,14]}` | Reference, minimum quantity, price impact or the complete list of option values |
| product_suppliers | `{"id_product":123,"id_product_attribute":0,"id_supplier":7,"id_currency":1,"product_supplier_price_te":"8.50"}` | Supplier reference, purchase price excluding tax or currency |

A feature describes the item. An option group and its values define selectable
variants. For each combination choose one value per group. Creating or editing
a combination takes the complete desired list when `option_values` is supplied.
Omit it when editing price or reference alone. Creating the option group and
values first lets you use the returned IDs. The combination price is an impact
on the product's base price. New supplier links use a product ID and optionally
its combination ID; the supplier relation is separate from the default supplier.

## Add relationships to an existing product

```sh
python3 tools/ps_api.py catalog-associate category --id 123 --site shop-demo --credential catalog-write --file local/association.json --preview
```

| Relation argument | Contents of association.json | Result |
| --- | --- | --- |
| category | `{"category_id":12}` | Add the category, retaining the default and existing memberships |
| feature | `{"value_id":10}` | Add a predefined value, checking its parent feature |
| supplier | `{"id_supplier":7,"id_product_attribute":0}` | Create the product/supplier link; edit an existing link by its product_suppliers ID |

Preview reports the visible links and the proposed addition. For category and feature writes,
add `"complete_view_confirmed":true` only when the operator has established that the API
shows **all existing links** and authorizes the product-wide association change.
PrestaShop replaces the submitted category or feature list, and a shop-scoped
GET can hide links from other shops. With features disabled an empty response
can hide previously assigned values. If visibility is uncertain, leave the
association untouched. Category moves, root category changes and deletions
are outside these commands. Renaming a shared supplier, feature or attribute
can affect multiple shops and all products using it.

For creation, grant GET and POST on the target resource. For edits grant GET and
PUT. Grant GET on referenced entities as needed, including products, categories,
feature/attribute parents, option values, currencies and combinations. Category
and feature links update products via PUT; supplier links use product_suppliers
POST. Catalog changes record the request and read-back locally. After a timeout
or verification error, inspect the current record and evidence before retrying.
The legacy API does not guarantee atomic multi-record creation or concurrent
association updates.
