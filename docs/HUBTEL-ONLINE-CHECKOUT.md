# Hubtel Online Checkout — Padiki Art Gallery

Specification: user-provided Hubtel Online Checkout API updated 12 October 2026 and also used for Variety Groceries. This is the CURRENT hosted Online Checkout, not a retired WordPress payment API. Reuse the API documentation only, **not** merchant credentials from another project.

## Live processing flow

1. Gallery confirms a reserved original artwork pickup order.
2. Customer starts payment from an authorised order page. A unique Padiki payment attempt reference (max 32 characters) is created.
3. Server sends a merchant-authenticated POST to https://payproxyapi.hubtel.com/items/initiate with JSON totalAmount, description, callbackUrl, returnUrl, cancellationUrl, merchantAccountNumber, clientReference, and optional payee contact fields.
4. A successful 0000 response must include matching clientReference and an HTTPS pay.hubtel.com checkoutUrl. The visitor is redirected to that hosted URL. API redirects are disabled to protect merchant Basic credentials.
5. Browser return and callback are **untrusted**. A callback at /payments/hubtel/callback/ only triggers an independent payment status check.
6. Mandatory GET https://api-txnstatus.hubtel.com/transactions/{collection_account}/status?clientReference={attempt_reference} with merchant Basic authorization. Response must have 0000 and exact clientReference, Paid status, exact amount and GHS currency when provided (Hubtel may return null currencyCode). Never mark paid from the callback body alone.
7. On authenticated Paid status, row locks settle the order once and consume the stock reservation once. Unpaid, Refunded, status mismatches and provider errors never reduce inventory.
8. The scheduled reconcile_payments command checks initiated payment attempts older than **five minutes**. Production padiki-wagtail-reconcile.timer must be active.

## Padiki merchant setup

Keep these settings in the protected production environment only (not GitHub):

- PADIKI_HUBTEL_API_ID — own merchant API identifier
- PADIKI_HUBTEL_API_KEY — own matching secret
- PADIKI_HUBTEL_COLLECTION_ACCOUNT — own Collection Account Number
- PADIKI_HUBTEL_LIVE_ENABLED=0 — off until authorised
- PADIKI_HUBTEL_REFUND_ENABLED=0 — separate refund approval

**Mandatory operational dependency:** Hubtel requires the VPS public outbound IP address to be whitelisted for the transaction status endpoint. Contact the Hubtel Retail Systems Engineer; the documentation allows up to four IP addresses per service. Without the whitelist, status check may return 403 or timeout and the gallery must not declare payment success. Their documented callback source IP (108.129.40.25) is optional defense in depth, not proof of payment; independent Basic-auth status verification remains mandatory.

Callback URL: https://padikiartgallery.com/payments/hubtel/callback/
Browser return: https://padikiartgallery.com/payments/hubtel/return/{attempt_reference}/
Cancellation: same return URL, where status check determines the true result.

## Launch acceptance

Use a real **Padiki-owned Hubtel merchant account**; never copy the Variety Groceries merchant account, keys or phone. Verify outbound IP whitelisting, checkout initiation, correct hosted URL, callback receipt, paid/unpaid status lookup, canceled checkout, forged callback, replay, wrong reference/currency/amount, delayed transaction, stock reservation and idempotent settlement.

Only an explicitly authorized, controlled real-money test can certify checkout. Keep live payment and refund toggles off until this sign-off; unit tests and a green GitHub CI are insufficient. Existing Paystack, Flutterwave, Wagtail CMS and watermark policies are not changed by this integration hardening.
