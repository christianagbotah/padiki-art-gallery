# Padiki Art Gallery — Payment & SMS API integration

The gateway software is deployed only after isolated and full regression tests. **All real outbound financial operations remain disabled until Padiki-specific merchant credentials have been entered in the secure VPS environment and approved for a controlled test.** No other Lightworld client's merchant keys may be reused.

## Provider configuration

Edit only the private `/home/lightworld/webapps/padiki-wagtail/var/production.env` with restricted owner access. Never store values in the CMS, Git repository, screenshots or this document.

| Provider | Required environment key names | Enabling switch |
|---|---|---|
| Hubtel Online Checkout | `PADIKI_HUBTEL_API_ID`, `PADIKI_HUBTEL_API_KEY`, `PADIKI_HUBTEL_COLLECTION_ACCOUNT` | `PADIKI_HUBTEL_LIVE_ENABLED=1` |
| Paystack Checkout | `PADIKI_PAYSTACK_SECRET_KEY` and preferably `PADIKI_PAYSTACK_WEBHOOK_SECRET` | `PADIKI_PAYSTACK_LIVE_ENABLED=1` |
| Flutterwave Checkout | `PADIKI_FLUTTERWAVE_SECRET_KEY`, `PADIKI_FLUTTERWAVE_WEBHOOK_HASH` | `PADIKI_FLUTTERWAVE_LIVE_ENABLED=1` |
| Hubtel transactional SMS | `PADIKI_HUBTEL_SMS_CLIENT_ID`, `PADIKI_HUBTEL_SMS_CLIENT_SECRET`, `PADIKI_HUBTEL_SMS_SENDER` | `PADIKI_HUBTEL_SMS_ENABLED=1` |

Leave **all switches at 0** until sandbox tests and merchant validation are complete. Switches enable outbound operations; they do not convert test keys into live keys. SMS credentials are distinct from Hubtel payment credentials. Hubtel merchant IP allowlisting and business-sender approval are external requirements.

## Required webhook URLs

- Hubtel Online Checkout: `https://padikiartgallery.com/payments/hubtel/callback/`
- Paystack: `https://padikiartgallery.com/payments/paystack/webhook/`
- Flutterwave: `https://padikiartgallery.com/payments/flutterwave/webhook/`
- Existing Hubtel refund callback: `https://padikiartgallery.com/payments/hubtel/refund-callback/` (separately disabled unless approved).

Hosted checkout is shown only after the gallery confirms artwork availability, and only for explicitly enabled gateways. Paystack receives **pesewas** (multiply ₵ amount by 100), Flutterwave receives decimal **cedi** amount, and all providers use ISO `GHS`. The public UI displays **₵**.

Paystack latest `Paystack-Signature` requires a dashboard `whsec_` signing secret, raw payload HMAC-SHA512 over `timestamp + '.' + body`, and a 300-second timestamp window. Its legacy `X-Paystack-Signature` is verified separately using the API secret key. Flutterwave `verif-hash` must match the dedicated webhook hash. These checks always precede an independent server-to-server payment status lookup.

The shared settlement routine requires successful provider status, exact GHS amount and matching attempt reference; it checks customer email when provided, locks payment/order/artwork inventory transactionally, and prevents double stock reduction. Untrusted browser returns or webhooks **never count as paid** by themselves. The existing payment reconciliation timer checks initiated attempts even if the browser or webhook fails.

## SMS specifics

After independent verified payment, and only if enabled, Hubtel SMS receives a single **transactional** POST request over HTTPS to `https://sms.hubtel.com/v1/messages/send`, with HTTP Basic credentials sent in headers. Its business API returns `status: 0` on acceptance and a top-level `messageId`. Its body uses approved sender ID (`From`), verified-format Ghana MSISDN (`To`) and a factual payment confirmation (`Content`). Text uses ASCII `GHC` in SMS due encoding reliability; website uses **₵**. Delivery log status 'sent' means API *accepted*, not necessarily handset delivery. No marketing SMS, no SMS on unconfirmed orders, and no secrets embedded in URLs.

Automated refunds remain Hubtel-specific and eligibility-gated. Paystack/Flutterwave refunds require their respective provider's merchant workflow and manual gallery reconciliation until separate refund implementations have been approved. International transport quotations remain separate from artwork payment.

## Activation checklist

1. Confirm merchant/business identities, settlement accounts, production gateway access, Hubtel sender ID and webhook settings.
2. Supply the correct **Padiki-specific** secret values through the secure VPS environment, not in chat or Wagtail HTML.
3. Test each provider with sandbox/test credentials; confirm unique reference, status, exact amount, stock state, customer receipt, signature rejection, and reconciliation.
4. Check SMS sender/number format, API acceptance and logs with an authorised test destination; review any provider charges.
5. Enable live mode only after explicit business approval; carry out a controlled low-value real-money payment with reversal/refund process discussed beforehand.
6. Verify payment, financial reports, notifications, certificate eligibility and fulfilment with a human operator.

See provider reference documentation:
- https://paystack.com/docs/v2/api/transaction
- https://paystack.com/docs/v2/developer-tools/integration/webhooks
- https://developer.flutterwave.com/docs/collections-inflow/flutterwave-standard
- https://developer.flutterwave.com/docs/transaction-verification
- https://developer.flutterwave.com/docs/webhooks
- https://code.hubtel.com/docs/guides/online-checkout
- https://code.hubtel.com/docs/guides/sms
