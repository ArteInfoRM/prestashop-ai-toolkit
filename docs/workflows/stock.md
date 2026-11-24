# Stock workflow

Inspect `stock_availables` and its synopsis on the selected site. Resolve the
stock row using product ID, product attribute/combination ID and shop scope.
The stock row ID is not the product ID. Combination zero identifies a simple
product; combination products require an explicit existing combination.

`add-stock` adds a positive integer to the current quantity, preserving stock
policy and all other returned row fields. It supports only shop-specific rows
with id_shop matching the configured shop, id_shop_group=0 and depends_on_stock=0.
Check shop-group stock sharing first; shared or externally managed stock requires
a separate workflow and is not supported. Do not infer quantity from products XML.

```sh
python3 tools/ps_api.py add-stock --site shop-demo --credential catalog-write --id 123 --amount 10
python3 tools/ps_api.py add-stock --site shop-demo --credential catalog-write --id 123 --combination-id 8 --amount 10
```

The command validates product/combination IDs and signed 32-bit quantity bounds,
verifies GET/PUT method flags and the live quantity schema, and requires exactly
one matching stock row. It snapshots the before/request/plan under private ignored
local/changes/, rereads the stock row to detect concurrent changes, sends one PUT,
and verifies the new quantity and every other returned stock value after writing.
This read-modify-write sequence is not an atomic increment; concurrent orders or
other writers can still race after the reread. Never retry an uncertain addition
without inspecting current stock, since doing so can add the same units twice.
No order, reservation, stock movement or warehouse workflow is implemented.

When permission guidance is requested, this command needs stock_availables GET +
PUT and products GET. Do not repeat a permissions checklist for ordinary operations.
The addition was checked on PS 8.2.5; stock writes on other versions remain unverified.
