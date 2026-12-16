# Novac test integration notes

The local integration uses Novac's hosted checkout and server-side verification.

- API base URL: `https://api.novacpayment.com`.
- Checkout initialization: `POST /api/v1/initiate`; hosted URL comes from `data.paymentRedirectUrl`.
- Checkout verification: `GET /api/v1/checkout/{transactionRef}/verify`.
- A real local test call accepted a public test key with `Authorization: Bearer <key>` for initialization and verification. No key was written here.
- A test initialization with amount `100` returned amount `100`, currency `NGN`, and a hosted checkout page that loaded with `100` and an NGN marker. The single conversion helper therefore maps 10000 stored kobo to Novac amount 100 (₦100). This was a sandbox initialization/check, not a completed card payment.
- Novac accepted the `http://127.0.0.1:8000/payments/callback/` redirect URL during initialization. A completed browser return has not yet been observed.
- Novac documents webhook IP allowlisting and verification after receipt, but documents no webhook signature header or algorithm. Webhook bodies are treated as untrusted notifications; they never credit a fund without a server-side verification call.
- Webhook allowlisting is optional through `NOVAC_WEBHOOK_ALLOWED_IPS`; empty means no IP filter. The documented Novac IP is `18.233.137.110`. No webhook secret is used.
- Novac documents payout/transfer APIs, but test-mode payout execution is not confirmed. Payouts stay simulated and are labelled as such.
- The sandbox verification call reported `successful` before a test card was entered. This surprising result requires a completed browser test to confirm the sandbox's behavior. Application credit still occurs only after the server-side verification endpoint returns a matching success response.

These notes cover local test mode only. `PAYMENT_PROVIDER` selects either the fake provider or Novac; the fake provider remains available for offline development and tests. Do not use this integration for live payments or deploy it until production behavior and webhook IP forwarding are separately verified.
