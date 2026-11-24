# Categories workflow

If the user asks about permissions, consult the [permission guide](../permissions.md):
categories GET for reads and previews; categories GET + PUT for full-record
updates, or GET + verified PATCH for a partial-update implementation. Languages
GET is optional for discovering language mappings. Do not repeat this guidance
for ordinary operations. For creation use categories GET and POST.

Select the site and shop scope, inspect the `categories` synopsis, then request
the IDs, parent IDs and language-specific names needed for the task. Paginate
explicitly. A name alone is not a unique category identifier.

Before proposing a move, inspect the current hierarchy and destination parent.
Do not introduce cycles or move root/home categories without a concrete,
authorized operation. Preserve multilingual names and shop associations.
Product/category associations are separate from the category hierarchy.

Use the [catalog entity workflow](catalog-entities.md) to create a child category, edit its content or add a product membership.

For a metadata audit on PS8.2:

```sh
python3 tools/ps_api.py get categories --site shop-demo --credential read --display '[id,name,meta_title,meta_description,meta_keywords]' --limit 20
```

Preserve multilingual values outside the requested changes. Metadata edits do
not authorize changing friendly URLs, category parents or product associations.
