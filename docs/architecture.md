# Architecture and roadmap

The Markdown rules are the common source of operational instructions. AGENTS.md
is the Codex entry point; CLAUDE.md is a small pointer for Claude Code. Other
assistants can load the same documents explicitly. No global assistant setup
or special account integration is required by the repository itself.

The current command flow is:

```text
AI task -> explicit site/profile -> validated local configuration
        -> LegacyWebserviceClient -> HTTPS /api/ -> minimal requested response
```

The Python client supports GET and schema-aware product reference/metadata/base price PUT operations
multipart product image POST uploads and shop-specific stock additions via PUT. It is
outside PrestaShop. It does not bootstrap PHP, query shop
databases, install modules or modify core files. It uses the standard library
and keeps credentials inside the process instead of placing them in CLI arguments.

`api_type` is the extension boundary. Only `webservice` is implemented.
`admin_api` is reserved for a separate future adapter with its own credentials,
OAuth2 token lifecycle, scopes, endpoint discovery and multistore rules. A PS9
site can continue to use `webservice`; no automatic switch or authentication
fallback should occur. Do not apply legacy key validation to future OAuth2 secrets.

## Next steps

1. Test reads against owner-provided PS 1.7, 8 and 9 development installations.
2. Add concrete change plans and schema-aware XML write operations for selected
   resources, with tests, local snapshots and post-write verification.
3. Add upload workflows and optional integration into assistant tool protocols
   only when a real task requires them.
4. Add PS9 Admin API support after evaluating the target installation's actual
   endpoints and capabilities. Keep legacy support available.

Reads were checked on local PS 1.7.8.11, 8.2.5 and 9.0.3 installations and a
reference, metadata, base price updates and image uploads on PS 8.2.5. Full cross-version write validation remains pending.
The owner selected the MIT license; its full text is in ../LICENSE.
GitHub publication, tags and releases require the owner's direction.
