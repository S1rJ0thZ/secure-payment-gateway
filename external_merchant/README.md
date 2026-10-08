# External Merchant Test Store

This separate Flask app demonstrates the merchant side of the hosted
VeloraGate payment flow. It does not render, receive, validate, log, or store
card numbers or CVCs.

## Setup

From the FYP folder:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\external_merchant\requirements.txt
Copy-Item .\external_merchant\.env.example .\external_merchant\.env
.\.venv\Scripts\python.exe .\external_merchant\app.py
```

Set these values in `external_merchant/.env`:

```env
VELORAGATE_ENABLED=true
PAYMENT_GATEWAY_URL=https://veloragate.test:5000/api/v1/payment-intents
VELORAGATE_CLIENT_ID=the-client-id-issued-to-this-merchant
VELORAGATE_CLIENT_SECRET=the-secret-shown-once-to-this-merchant
```

## Flow

1. The browser submits the cart to this merchant server without card data.
2. The merchant creates a payment intent through `POST /api/v1/payment-intents`.
   It sends `X-Client-ID`, `X-Client-Secret`, and a stable `Idempotency-Key` for
   retries of the same unfinished cart.
3. VeloraGate returns a UUID transaction reference and a `checkout_url`; the
   merchant redirects the browser there with HTTP 303.
4. The gateway-hosted checkout collects card data and communicates with the
   simulated issuer. The merchant return page retrieves only the final status
   using `GET /api/v1/transactions/{transaction_ref}` and the merchant credentials.

For the demonstration, run the simulated bank and use its issued test card on
the gateway page. Never use a real card.
