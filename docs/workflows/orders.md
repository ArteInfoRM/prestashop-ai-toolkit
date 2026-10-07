# Orders workflow

Require a specific purpose, site and narrow selection. Inspect the `orders`
schema and request only fields needed for that purpose, such as IDs and references.
Paginate explicitly. Avoid full customer, address and order exports unless
necessary and authorized. Keep personal data out of tracked reports and normal logs.

Distinguish order ID, reference, cart ID and customer ID. Currency, tax and totals
must be interpreted using the target shop's fields and rounding conventions.
Do not assume the Webservice can execute every back-office business operation.

This first version supports reads only. Order-state changes, emails, refunds,
invoices and payments can cause side effects and need separate verified workflows.
Do not emulate them by directly overwriting an order field.
