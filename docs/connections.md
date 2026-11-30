# Connections and credentials

The [private installation configuration rule](../AGENTS.md#private-installation-configuration)
applies to every integration, including non-secret connection settings.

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

Choose a GET-only key for inspection. A credential alias does not grant rights.
For authorized writes use explicit shop scope and the permissions for the
operation in the [catalog workflows](workflows/products.md).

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

## Release publishing targets

Configure each authorized HTTPS origin and internal shop ID in the ignored
file `local/publishing.json`. The publishing CLI looks up the origin of its
endpoint argument and the value of `--shop` before making network requests.
Configure alternate origins explicitly. The following values are examples:

```json
{
  "https://shop.example.com": {
    "2": {
      "secret_env": "DEMO_RELEASE_SIGNING_KEY",
      "catalog": {"site": "shop-demo", "credential": "read", "feature_id": 42}
    }
  }
}
```

Set the configured environment variable privately. The catalog site and
credential must exist in `local/shops.json` and match the selected shop ID.
For a publisher that does not use catalog compatibility checks, explicitly
set `catalog` to null. Keep operational aliases, feature IDs, signing variable
names and connection details in private configuration.
