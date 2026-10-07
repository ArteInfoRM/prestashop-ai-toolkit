# PrestaShop AI Toolkit

![Built for PrestaShop](https://img.shields.io/badge/Built%20for-PrestaShop-DF0067?logo=prestashop&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Reusable instructions for AI assistants operating through the PrestaShop
Webservice, maintained by Tecnoacquisti.com®.

This is a standalone repository, not an installable PrestaShop module. Clone it
on another computer, configure local site credentials and open it in your AI
assistant. No dependency on the original development workspace is required.

## Initial scope

- Markdown instructions and workflows shared by AI assistants.
- Multiple sites and multiple credential profiles per site.
- Python 3.10+ client using only the standard library.
- Legacy Webservice on PrestaShop 1.7, 8 and 9; actual resource support is
  discovered on the target installation.
- Read-only client: resource discovery, schemas and paginated GET requests.
- Local keys and working data excluded from Git; a secret check is included.

Writes, image uploads and the new PS9 Admin API are not implemented yet.
PrestaShop 9 connections continue to use the legacy Webservice. No live-shop
compatibility test has been performed for this initial scaffold.

## Quick start

Run from the repository root (Windows: use `py -3` instead of `python3`):

```sh
python3 tools/ps_api.py init
```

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

Codex uses AGENTS.md. CLAUDE.md directs Claude Code to the same rules. For other
assistants, explicitly ask them to read AGENTS.md before starting; automatic
instruction discovery depends on the tool. The assistant needs local command
execution and network access to reach the configured shop.

## Documentation

- [Setup on another computer](docs/setup.md)
- [Sites, credentials and local configuration](docs/connections.md)
- [Legacy Webservice](docs/webservice.md)
- [Multistore scope](docs/multistore.md)
- [Architecture and roadmap](docs/architecture.md)
- Workflows: [products](docs/workflows/products.md),
  [categories](docs/workflows/categories.md), [stock](docs/workflows/stock.md),
  [orders](docs/workflows/orders.md)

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

Initial development scaffold, licensed under the [MIT License](LICENSE).
This repository does not change PrestaShop's licenses or bundle its source code.

Support: [helpdesk@tecnoacquisti.com](mailto:helpdesk@tecnoacquisti.com).

### ☕ Support My Work

If you like what I do (or just feel like buying me a coffee ☕):

[![Donate](https://img.shields.io/badge/PayPal-Donate-blue?logo=paypal)](https://www.paypal.com/paypalme/arteinformatica)
