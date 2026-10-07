# Connections and credentials

`config/shops.example.json` is tracked and contains placeholders only.
`local/shops.json` is private, ignored and read by the client. All temporary
responses, exports and future change plans also belong under local/.

Configuration schema version is `1`. Each site has an explicit alias and:

| Field | Meaning |
| --- | --- |
| base_url | HTTPS shop installation root, including a subdirectory if present; do not append /api/ |
| api_type | webservice; admin_api is reserved and currently unsupported |
| prestashop_version | Informational version, such as 1.7.8, 8.2 or 9.1; not automatically detected |
| environment | development, staging or production |
| shop_id | Positive internal shop ID for multistore, or null for no explicit scope |
| credentials | Map of profile aliases to objects containing api_key |

Use lowercase aliases containing letters, digits and hyphens. Legacy keys must
contain exactly 32 ASCII letters/digits. Example placeholders are accepted for
listing configuration but cannot be used to make requests. Unknown configuration
fields, duplicate JSON keys and unsupported API types fail validation.

A profile alias is not an authorization rule. `read` should use a GET-only key
configured in PrestaShop; `catalog-write` anticipates future workflows and does
not enable writes in the current client. All current requests are GET.

The client always requires `--site` and `--credential` for remote calls. Keys
are read internally and sent using Basic authentication with an empty password.
Never put a key in a URL, CLI argument, tracked file or AI message. Encoded
Authorization headers are secrets too. TLS certificate verification stays enabled;
redirects are rejected rather than forwarding credentials to another endpoint.
System proxy environment variables are not used by the client.

Only URLs you control should be configured. HTTPS is mandatory in this first
version, including development connections. No arbitrary URL/path override exists.
Unknown-site diagnostics never print submitted aliases or configuration contents.

Git exclusion is not encryption or protection from an assistant with filesystem
access. Follow AGENTS.md to keep the file out of conversation context. If a key
is disclosed, revoke it at the shop and replace it locally; deleting a tracked
file does not remove it from Git history.

Reference: [Authentication](https://devdocs.prestashop-project.org/9/webservice/tutorials/testing-access/).
