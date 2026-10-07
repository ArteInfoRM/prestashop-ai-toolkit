# Products workflow

1. Select site, credential and internal shop scope; check the connection.
2. Inspect the `products` synopsis and the languages resource when multilingual
   fields are needed. Verify the requested fields against the target schema.
3. List only relevant fields, with explicit pagination and stable sort. For
   reference audits request `[id,reference]`, then identify missing values locally.
4. Fetch a single product only when its full fields are needed. Preserve language
   IDs and associations; a product ID is not a combination ID.
5. Present the relevant findings. Store full exports under local/, not in Git.

For proposed modifications, record target IDs, languages, shop scope and the
intended before/after values locally. The initial client cannot execute writes.
Do not replace prices, associations, translations or unrelated fields merely
because a complete product document was fetched. Images and combination stock
require separate resources and workflows.

Example read:

```sh
python3 tools/ps_api.py get products --site shop-demo --credential read --display '[id,reference]' --limit 20
```
