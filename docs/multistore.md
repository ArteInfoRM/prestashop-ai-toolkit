# Multistore scope

A site alias selects an independent installation. `shop_id` selects an internal
shop in that installation. These are different identifiers; never copy IDs from
one installation into another without explicit mapping.

Set a positive integer `shop_id` in local configuration for a shop-scoped profile.
The client sends `id_shop` on resource requests. API root discovery is global.
When `shop_id` is null no explicit internal shop scope is sent; this does not
guarantee a single-shop installation. Confirm scope before interpreting results.

For another internal shop, define a second site alias with the same base URL and
the intended shop_id. There is no command-line shop override or group/all-shops
option in the initial client. Verify the key's allowed shops in the back office
and discover the relevant `shops`/`shop_groups` resources when permitted.

Future writes must require explicit internal shop scope for multistore. Stock
can be shared at shop-group level and product associations can span shops;
do not infer safe write scope from the product ID alone.

Reference: [Webservice multishop](https://devdocs.prestashop-project.org/9/webservice/tutorials/advanced-use/manage-multishop/).
