# Simulated bank customer model

Each simulated bank owns an independent customer namespace.

- `customer_reference` is the bank-issued customer identifier and is unique together with `bank_id`.
- `email` and `phone_number` are contact attributes and are intentionally **not** primary keys.
- `account_number` identifies a financial account, not a person.
- `customer_id` is the internal database PK used to link one customer to one or more accounts.
- A real person can appear in multiple simulated banks, but receives a different customer reference in each bank.

The SQL demo data intentionally overlaps Alice Tan between Banks A/B and Sarah Ng between Banks A/C to demonstrate this independence.
