# External Merchant Test Store

This folder is a separate Flask application that simulates a merchant sending a
payment request to VeloraGate. It shares the repository and virtual environment,
but it runs independently from the main Flask app.

## Setup

From the FYP folder in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\external_merchant\requirements.txt
Copy-Item .\external_merchant\.env.example .\external_merchant\.env
```

Edit `external_merchant/.env` and replace the example Client ID, Client Secret,
and Flask session secret.
The `.env` file is ignored by Git, so every group member needs their own copy.

Run the store from the FYP folder:

```powershell
.\.venv\Scripts\python.exe .\external_merchant\app.py
```

Then open <http://127.0.0.1:8000>.

## Payment methods

The card form is always available and only simulates a payment. Use the test
card number shown on the checkout page; never enter a real card. The mock app
validates the fields but does not save or forward the card details.

The VeloraGate payment button is hidden by default. It appears only when both of
these values are configured in `external_merchant/.env`:

```env
VELORAGATE_ENABLED=true
VELORAGATE_CLIENT_ID=the-client-id-issued-to-this-merchant
VELORAGATE_CLIENT_SECRET=the-secret-shown-once-to-this-merchant
```

This represents the merchant registering with VeloraGate and installing its API
credentials. Set `VELORAGATE_ENABLED=false` to return to the card-only checkout.

## Expected gateway request

The store sends a `POST` request to `PAYMENT_GATEWAY_URL` with this JSON body:

```json
{
  "order_reference": "ORDER-1234ABCD",
  "amount": "39.90",
  "currency": "SGD"
}
```

The Client ID and Client Secret are sent in the `X-Client-ID` and
`X-Client-Secret` headers. A successful gateway response must use HTTP 2xx,
return a JSON object, and set `status` to one of `accepted`, `approved`,
`created`, `pending`, or `success`.

The current VeloraGate app still needs to implement the configured
`/api/payments` endpoint before real end-to-end payment requests will work.
