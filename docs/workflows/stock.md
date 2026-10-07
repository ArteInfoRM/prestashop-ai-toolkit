# Stock workflow

Inspect `stock_availables` and its synopsis on the selected site. Resolve the
stock row using product ID, product attribute/combination ID and shop or shop
group scope. The stock row ID is not the product ID. A combination ID of zero
has a distinct meaning from a real combination.

Check stock sharing and `depends_on_stock` before interpreting quantities.
Read the actual stock rows; do not infer writable quantity from the product
payload. Validate quantities and policy on the target version before proposing
changes, including whether negative quantities are permitted for that task.

The initial client performs reads only. Future writes must target the verified
stock row and scope, preserve unrelated fields and verify the quantity afterward.
