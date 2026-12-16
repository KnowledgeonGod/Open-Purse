# Novac integration notes

The app uses Novac's hosted checkout and server-side verification in test mode locally and in the Render deployment.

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

The provider code supports Novac's test and live credentials, but production settings deliberately require `NOVAC_ENV=test` and the Novac test public key so the deployed site cannot charge real money. Novac documents the same API base URL for both modes and separate credentials for each. Set `PAYMENT_PROVIDER=novac`, `NOVAC_ENV=test`, the test public key in `NOVAC_PUBLIC_KEY`, and the HTTPS `SITE_BASE_URL` in Render. The test mode uses simulated transactions.

Live payments are blocked by the production settings. Novac payouts remain simulated. Webhook IP forwarding should also be checked against the Render service before relying on webhooks; browser callback verification remains server-side.
