# Legacy Webservice

Use this adapter for PrestaShop 1.7, 8 and 9. API selection is explicit and does
not change based on the version label. Discover resources and permissions on
the actual shop before assuming that an operation is available.

The endpoint is the shop installation root followed by `/api/`. Authentication
uses the Webservice key as the Basic username and an empty password, over HTTPS.
The client supports GET, targeted product reference/metadata PUT operations and
product image POST uploads and scoped stock additions via PUT. It does not retry
requests automatically. See the products workflow before applying a product change.

```sh
python3 tools/ps_api.py check --site shop-demo --credential read
python3 tools/ps_api.py get --site shop-demo --credential read
python3 tools/ps_api.py get products --site shop-demo --credential read --schema synopsis
python3 tools/ps_api.py get products --site shop-demo --credential read --display '[id,reference]' --limit 20 --offset 0
python3 tools/ps_api.py get products --site shop-demo --credential read --filter 'id=[12|18]' --display '[id,reference]' --sort '[id_ASC]' --format JSON
python3 tools/ps_api.py get products --site shop-demo --credential read --id 12
```

Responses default to XML. JSON is an output option for ordinary resource
requests, not a promise of JSON write support. Root discovery and schemas use
XML. List requests default to 20 records, with at most 100 per request and a
stable `id_ASC` sort. Advance `--offset` explicitly until the result is empty;
lists are not snapshots, so record IDs can change during concurrent activity.

`--display '[id,reference]'` limits returned fields. `--filter 'field=value'`
can be repeated for distinct fields, using the documented Webservice syntax.
There is no raw query-string input. Filters are structurally validated locally;
the server determines which fields and filter semantics the resource supports.
Do not use a string containing a secret as a filter.

When a read fails, the client reports only the HTTP code or a generic network
error. It never prints remote error bodies, URLs or headers. For 401/403 check
key activation, resource GET permissions and forwarding of Authorization by
the web server. For 404 verify the installation root and resource. Do not disable
TLS verification or request broader permissions merely to avoid diagnosing an error.

Writes must use schema-aware XML construction, explicit authorization,
minimal changes, local before/after evidence and a post-write GET. A local plan
is only a preview: the legacy API does not provide a universal dry-run or atomic
multi-record transaction. Do not emulate unimplemented writes in ad hoc scripts.

`set-reference`, `set-meta` and `set-price` update product XML. `upload-image` appends a PNG
through multipart POST; see [images](workflows/images.md). Their XML preserves base
product fields and translations while omitting read-only values and unrelated
virtual setters/associations. Resubmitting a virtual position or association can
trigger unrelated side effects even when its original value is unchanged.

References: [PS 1.7 Webservice](https://devdocs.prestashop-project.org/1.7/webservice/),
[PS 8 Webservice](https://devdocs.prestashop-project.org/8/webservice/),
[PS 9 cheat sheet](https://devdocs.prestashop-project.org/9/webservice/cheat-sheet/).
