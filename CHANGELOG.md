# Changelog

## [0.2.0] - 2026-11-30

- Resolve publishing targets and compatibility settings from private installation configuration and document this convention for all integrations.
- Add shared bulk operation guidelines for reads, writes and scheduled jobs, including traffic budgets, overload response and safe recovery.
- Add a CLI to preview and publish existing GitHub releases through the shop module, with compatibility checks for software editions.

## [0.1.0] - 2026-11-24

- Add GET-only write previews, resource diagnostics and recovery checks for recorded writes.
- Support individual translated copy fields and preserve empty low-stock thresholds on product edits.
- Add physical product drafts and scoped catalog creation, editing and association commands.
- Add verified catalog writes for translated product copy, virtual drafts, deactivation, base prices, brands, discounts, PNG uploads and stock additions.
- Add targeted product-reference updates with schema checks, collision checks,
  local snapshots and before/after verification; check the operation on PS 8.2.5.
- Add permission guidance for assistants to provide only when requested, with
  a PS8.2 product/category metadata example and read-only audit commands.
- License the project under MIT and add README badges and a PayPal support link.
- Add portable AI instructions and initial resource workflows.
- Add local multi-site configuration with multiple credential profiles.
- Add a read-only legacy Webservice client and offline tests.
- Exclude credentials and working data from Git and add a secret check.
- Reserve a separate API adapter for future PS9 Admin API support.
