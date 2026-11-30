# PrestaShop AI Toolkit

![Built for PrestaShop](https://img.shields.io/badge/Built%20for-PrestaShop-DF0067?logo=prestashop&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Reusable instructions for AI assistants operating through the PrestaShop
Webservice, maintained by Tecnoacquisti.com®.

This is a standalone repository, not an installable PrestaShop module. Clone it
on another computer, configure local site credentials and open it in your AI
assistant. No dependency on the original development workspace is required.

## Supported operations

- Markdown instructions and workflows shared by AI assistants.
- [Bulk operations policy](docs/workflows/bulk-operations.md) for all resources, including read-only and scheduled jobs.
- Multiple sites and multiple credential profiles per site.
- Python 3.10+ client using only the standard library.
- Legacy Webservice on PrestaShop 1.7, 8 and 9; actual resource support is
  discovered on the target installation.
- Resource discovery, schemas and paginated GET requests.
- [Physical drafts, categories, suppliers, features, attributes and combinations](docs/workflows/catalog-entities.md), including product associations.
- Inactive virtual product creation, product deactivation and translated product copy updates. See the [catalog examples and JSON formats](docs/workflows/products.md#product-descriptions-virtual-drafts-and-deactivation).
- Targeted product-reference and selected-language metadata updates with local snapshots and verification.
- Brand creation/association and dated percentage specific prices.
- Positive stock additions to a verified shop-specific product/combination row.
- Product base price updates excluding tax in the default shop currency.
- Product PNG image uploads with private snapshots and verification.
- Local keys and working data excluded from Git; a secret check is included.

The client uses the legacy Webservice on all supported versions, including
PrestaShop 9. Stock additions require a shop-specific stock row.

## Quick start

Run from the repository root (Windows: use `py -3` instead of `python3`):

```sh
python3 tools/ps_api.py init
```

Keep installation-specific settings for every integration in `local/`, which is
excluded from Git and release archives. Shared examples use fictional targets.
See the [project configuration rule](AGENTS.md#private-installation-configuration).

Edit `local/shops.json` privately: replace the example URLs and keys with your
own. Never paste the contents into a chat. Configure the Webservice and key
permissions in each shop's back office first.

```sh
python3 tools/ps_api.py sites
python3 tools/ps_api.py check --site shop-demo --credential read
python3 tools/ps_api.py get products --site shop-demo --credential read --display '[id,reference]' --limit 20
```

No site or credential is selected implicitly. The `check` command queries
`/api/` without printing its response. GET prints the requested data; use a
minimal field selection and keep sensitive results out of conversations.

Example task: "On shop-demo, list products without a reference. Follow AGENTS.md
and the products workflow; use only the read credential."

The optional [full catalog permission profile](docs/permissions.md#full-catalog-management-profile)
covers catalog creation, editing and deletion, with read access to supporting
reference data. Its [portable blueprint](config/catalog-permissions.json) contains
no secrets. Server permissions and implemented client operations are separate;
the client supports inactive physical and virtual drafts and deactivation. General product creation, deletion and activation are outside its current scope.

## Preview a catalog change

To edit just the long description, save the following as `local/copy.json`.

```json
{"long":"<p>This cotton T-shirt has a ribbed crew neck.</p>"}
```

Replace the example site, product and language IDs with values from your shop.
Check the profile and preview the change.

```sh
python3 tools/ps_api.py doctor --site shop-demo --credential catalog-write --resource products
python3 tools/ps_api.py set-product-copy --site shop-demo --credential catalog-write --id 123 --language-id 1 --file local/copy.json --preview
```

`doctor` tests a read and lists the methods the shop advertises for that
profile. Every write command accepts `--preview`. In preview mode the client
uses only GET requests and may save private working files locally. Review the
selected shop, language and field values. To apply an authorized edit, repeat
the command without `--preview`.

For category and feature associations, the API can show only part of a
product's links in multistore. Review the visible links in the preview and
confirm the full set across shops before applying. See the
[catalog association workflow](docs/workflows/catalog-entities.md#add-relationships-to-an-existing-product).

### Recover after a lost response

If a write times out, copy the change directory name printed before the request
and substitute it for `CHANGE_DIRECTORY` below. Use the same site and shop.

```sh
python3 tools/ps_api.py verify-change --site shop-demo --credential catalog-write --change CHANGE_DIRECTORY
```

This command reads the current state. For a stock addition, it compares the
quantity on the recorded product, combination and shop. An uncertain result
requires review before retrying. For example, a creation can succeed even if
the connection closes before the server returns the new ID.

## Product editing examples

For an authorized reference change, choose a credential with products GET and
PUT access and configure an explicit positive `shop_id` on the selected site:

```sh
python3 tools/ps_api.py set-reference --site shop-demo --credential catalog-write --id 123 --reference DEMO-123
```

This command applies the change immediately. It validates the reference, checks
for collisions and prepares XML from the full record, omitting read-only fields,
unrelated virtual setters and associations. It saves before/request/after files
under ignored local/changes/ and verifies the returned values after writing.
It checks for concurrent changes before writing, but the legacy API does not
provide atomic conditional updates or universal rollback. No automatic retry
occurs after an uncertain result.

For an authorized metadata change in one verified language:

```sh
python3 tools/ps_api.py set-meta --site shop-demo --credential catalog-write --id 123 --language-id 1 --title 'Product name | Main feature' --description 'A factual description of the product and its main features.'
```

`set-meta` changes only meta_title and meta_description for that language using
the same snapshots and verification. It preserves other languages, keywords,
friendly URLs and product descriptions. See the products workflow for details.

For an authorized base price change, first confirm the default shop currency:

```sh
python3 tools/ps_api.py set-price --site shop-demo --credential catalog-write --id 123 --price-excl-tax 100
```

The value excludes tax. Tax rules and other pricing fields remain unchanged.

To append a product PNG image after the user authorizes the upload:

```sh
python3 tools/ps_api.py upload-image --site shop-demo --credential catalog-write --id 123 --file local/assets/product-demo.png
```

See the [image workflow](docs/workflows/images.md) for limits and verification.

To add units to current shop-specific stock:

```sh
python3 tools/ps_api.py add-stock --site shop-demo --credential catalog-write --id 123 --amount 10
```

Use `--combination-id` for a combination product. See the [stock workflow](docs/workflows/stock.md).

Codex uses AGENTS.md. CLAUDE.md directs Claude Code to the same rules. For other
assistants, explicitly ask them to read AGENTS.md before starting; automatic
instruction discovery depends on the tool. The assistant needs local command
execution and network access to reach the configured shop.

## Documentation

- [Merchant requests, Webservice resources and CLI operations](docs/merchant-requests.md)

- [Storefront HTML for Warehouse, Classic and Hummingbird](docs/workflows/storefront-html.md)

- [Setup on another computer](docs/setup.md)
- [Sites, credentials and local configuration](docs/connections.md)
- [Required API permissions, including PS8.2 metadata](docs/permissions.md)
- [Legacy Webservice](docs/webservice.md)
- [Multistore scope](docs/multistore.md)
- [Architecture and roadmap](docs/architecture.md)
- Workflows: [products](docs/workflows/products.md),
  [categories](docs/workflows/categories.md), [stock](docs/workflows/stock.md),
  [orders](docs/workflows/orders.md)

## Tested workflows

| PrestaShop | Checks performed on local installations |
| --- | --- |
| 1.7.8.11 and 9.0.3 | Webservice reads. |
| 8.2.5 | Reads, reference and metadata edits, base price updates and PNG uploads. The physical catalog workflow below was also verified through the API and the back-office product query. |
| 9.2.1 multistore | The same physical catalog workflow in a second shop. API reads and the back-office product grid confirmed the draft appeared only in the intended shop. |

On 8.2.5 and 9.2.1 we created an inactive physical T-shirt, assigned a cotton
feature value, created a size M combination, linked a supplier and updated
the combination stock. We also verified that editing only the long description
preserved an empty low-stock threshold. After simulating a lost response to a
stock update, we confirmed the resulting quantity without repeating the addition.

## Development checks

```sh
python3 -m unittest discover -s tests -v
python3 tools/check_secrets.py
python3 tools/check_secrets.py --staged
```

The scanner checks Git-visible files by default and staged file contents with
`--staged`. It does not read ignored local credentials or upload anything.
It detects common secret assignments and forbidden local paths, not every
possible secret. Review the staged diff before every commit.
An optional bundled [pre-commit guard](docs/setup.md#optional-local-commit-guard)
can run the staged check automatically in each clone.

## Project status and license

The toolkit is licensed under the [MIT License](LICENSE).
This repository does not change PrestaShop's licenses or bundle its source code.

Support: [helpdesk@tecnoacquisti.com](mailto:helpdesk@tecnoacquisti.com).

### ☕ Support My Work

If you like what I do (or just feel like buying me a coffee ☕):

[![Donate](https://img.shields.io/badge/PayPal-Donate-blue?logo=paypal)](https://www.paypal.com/paypalme/arteinformatica)
