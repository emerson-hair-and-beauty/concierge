# Concierge Telemetry & Shopify Integration Brief

**For:** Emerson Stakeholders & Shopify / Store Team  
**From:** Concierge Engineering  
**Status:** Backend implemented & verified; ready for staged rollout  
**Step-by-step technical implementation guide:** [shopify-attribution-integration-guide.md](shopify-attribution-integration-guide.md)

---

## 1. Purpose

Until now, the AI Concierge only recorded narrow clinical hair signals (such as *buildup* or *breakage*) inside a chat turn. Once a guest saw a product recommendation or clicked out to the Emerson store, visibility stopped.

We have built a **Telemetry & Ecosystem Tracking Module** to answer two core business questions:
1. **What are people actually using the app to do?** (Recurring themes, lifestyle contexts like hard water or kids' curls, product comparisons, and unmet catalog gaps.)
2. **Which conversations and recommendations lead to product views, clicks, and Shopify purchases?**

Because Shopify access and theme changes often involve approvals and governance ("red tape"), the system was deliberately engineered for a **staged rollout**: **80% of the value works immediately with zero changes to Shopify**, and full order attribution requires only **one standard webhook and a 15-line cart-attribute script**—with no custom Shopify app approval, no checkout changes, and no customer PII storage.

---

## 2. What Engineering Has Already Built (Complete)

All backend infrastructure is implemented, unit-tested, and verified against PostgreSQL:

| Capability | Status | How it works |
|---|---|---|
| **Conversation Theme & Gap Tagger** | Done | Runs asynchronously after every chat reply (**0 ms** added wait time). Classifies each turn's *job-to-be-done* (routine building, troubleshooting, product comparison, how-to-use, ingredient check, etc.), *context tags* (hard water, humidity, workouts, kids' curls, bleach/color, budget, etc.), *emergent recurring themes*, and *unmet catalog/knowledge gaps*. |
| **Historical Backfill & Reporting CLI** | Done | Tags past chat transcripts and outputs Markdown reports ranking top customer themes, tag combinations, and unmet product requests. |
| **Product Impression & Click Tracking** | Done | Logs `product_shown` server-side whenever chat or quiz surfaces a product. Provides `GET /api/telemetry/go`, an HMAC-signed redirect endpoint that logs `product_clicked` and forwards the guest to the Shopify product page in one hop. |
| **In-App & Web Event Ingestion** | Done | `POST /api/telemetry/events` accepts batched `product_viewed`, `product_clicked`, `product_added_to_cart`, `checkout_started`, and `routine_saved` events (including mobile-safe `navigator.sendBeacon` payloads). |
| **Shopify `orders/paid` Webhook Receiver** | Done | `POST /api/telemetry/webhooks/shopify/orders-paid` verifies Shopify's `X-Shopify-Hmac-Sha256` signature, reads Concierge attribution tags from the order, deduplicates retries, and links purchases back to the originating conversation theme. |
| **Team Usage Email Alerts & Klaviyo Sync** | Done | Emails the team via Resend/SMTP on new chat sessions (with first-turn theme summary), quiz completions, product clicks, and attributed orders. Optionally syncs consented events to Klaviyo. |
| **Analytics Views & Summary API** | Done | Five read-only Supabase views (`telemetry_job_summary`, `telemetry_theme_rollup`, `telemetry_unmet_gaps`, `telemetry_product_funnel`, `telemetry_theme_to_purchase`) plus token-protected JSON summary endpoints (`/api/telemetry/summary`). |

---

## 3. End-to-End Architecture

```
Guest uses Concierge (Chat or Quiz)
   │
   ├──► Background Tagger records themes, jobs-to-be-done & catalog gaps (0 ms latency)
   ├──► Server logs `product_shown` & emails team on new session
   │
   ▼
Guest clicks a recommended product card
   │
   ▼
GET /api/telemetry/go  ──►  Logs `product_clicked` (and alerts team)
   │
   │  302 Redirect with URL params:
   │  /products/<handle>?concierge_uid=...&concierge_sid=...&concierge_eid=...
   ▼
Emerson Shopify Product Page
   │
   ├──► Minimal storefront script copies `concierge_*` params to Shopify Cart Attributes
   │
   ▼
Guest checks out on Shopify as normal (checkout untouched)
   │
   ▼
Shopify fires `orders/paid` webhook  ──►  POST /api/telemetry/webhooks/shopify/orders-paid
                                          Verifies HMAC, drops customer PII, and joins
                                          Purchase ◄── Product ◄── Session ◄── Theme
```

---

## 4. Privacy, Security & Compliance Boundaries (For Legal / Store Sign-Off)

To keep approvals straightforward, the integration enforces strict boundaries:

1. **Zero checkout or payment interference:** We never touch Shopify Checkout, payment gateways, pricing, discounts, or Liquid UI templates.
2. **Zero customer PII stored from Shopify orders:** When Shopify sends an `orders/paid` webhook, our receiver discards the customer's name, email, phone number, billing/shipping address, and payment details—persisting **only** `order_id`, `total_price`, `currency`, line-item SKU/product IDs/quantities, and our opaque internal IDs (`concierge_uid`, `concierge_sid`, `concierge_eid`).
3. **No third-party cookies or ad trackers:** Attribution uses first-party URL parameters handed directly to Shopify's native `/cart/update.js` cart attributes.
4. **No Shopify "Protected Customer Data" app review required:** A standard store-admin webhook (*Settings → Notifications → Webhooks*) requires no public/custom app distribution review.
5. **Cryptographic validation & fail-safe design:**
   - Outbound `/api/telemetry/go` links are HMAC-signed and domain-allowlisted (cannot be abused as open redirects).
   - Inbound `orders/paid` webhooks are verified with `X-Shopify-Hmac-Sha256` before parsing.
   - If the Concierge API were ever unreachable, product browsing, cart updates, and Shopify checkout continue normally with zero customer-facing errors.

---

## 5. Staged Rollout Plan (Avoiding Bottlenecks)

We do **not** need to wait on Shopify theme access to start gathering usage themes and click telemetry.

### Stage 1 — Immediate Launch (Zero Shopify Changes Required)
**Owner:** Concierge Engineering only  
**What goes live immediately:**
- Apply `scripts/sql/create_telemetry.sql` in Supabase.
- Set `TELEMETRY_PUBLIC_URL` and `TELEMETRY_REDIRECT_CARD_URLS=1` on Render (plus `RESEND_API_KEY` and `TEAM_ALERT_EMAIL_TO`).
- **Result:** We immediately capture **all conversation themes, jobs-to-be-done, unmet catalog gaps, team email alerts, `product_shown` counts, and outbound `product_clicked` counts**—without touching a single setting or line of code in Shopify.

---

### Stage 2 — Purchase Attribution (Minimal Shopify Touch)
**Owner:** Shopify / Store Admin + Theme Developer (~30 minutes total)  
**What it unlocks:** Connects recommended products and conversation themes to **actual paid orders and revenue**.

Requires only **two small steps** in Shopify:

#### Step 2A: Add a 15-line Cart-Attribute Snippet to the Shopify Theme
When a guest lands on the store from Concierge, the URL contains `concierge_uid`, `concierge_sid`, `concierge_eid`, and `concierge_surface`. Add this lightweight script to `theme.liquid` (before `</body>`) so Shopify carries those IDs into `order.note_attributes`:

```html
<script>
(function () {
  try {
    var params = new URLSearchParams(window.location.search);
    var uid = params.get('concierge_uid');
    var sid = params.get('concierge_sid');
    var eid = params.get('concierge_eid');
    var surface = params.get('concierge_surface');
    if (!uid && !sid && !eid) return;

    var attrs = {};
    if (uid) attrs._concierge_user_id = uid;
    if (sid) attrs._concierge_session_id = sid;
    if (eid) attrs._concierge_execution_id = eid;
    if (surface) attrs._concierge_surface = surface;

    fetch('/cart/update.js', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ attributes: attrs }),
      keepalive: true
    }).catch(function () {});
  } catch (e) {}
})();
</script>
```
*(Note: Attributes prefixed with `_` are hidden from the customer's cart UI in standard Shopify themes while still arriving cleanly in `order.note_attributes` on the paid order webhook. If required by regional consent rules, wrap the call in a `window.Shopify?.customerPrivacy?.analyticsProcessingAllowed()` check.)*

#### Step 2B: Register One `Order payment` Webhook in Shopify Admin
No app installation needed:
1. Open **Shopify Admin → Settings → Notifications → Webhooks**.
2. Click **Create webhook**:
   - **Event:** `Order payment` (`orders/paid`)
   - **Format:** `JSON`
   - **URL:** `https://<concierge-api-domain>/api/telemetry/webhooks/shopify/orders-paid`
   - **Webhook API version:** Latest stable
3. Copy the **Webhook signing secret** displayed at the bottom of the page and share it securely with Engineering to set as `SHOPIFY_WEBHOOK_SECRET` on Render.

---

### Stage 3 — Optional Mid-Funnel Events (Product Views & Add-to-Cart)
**Owner:** App Frontend / Optional Shopify Custom Pixel  
**What it unlocks:** Measures drop-off between *landing on a product page* → *adding to cart* → *paying*.

- **In the Concierge web/mobile UI:** POST `product_viewed` or `routine_saved` batches to `POST https://<concierge-api-domain>/api/telemetry/events`.
- **On Shopify (optional, zero theme code):** In **Shopify Admin → Settings → Customer events → Add custom pixel**, subscribe to `product_added_to_cart` and `checkout_started` and forward minimal product ID + cart attribute payloads to `POST /api/telemetry/events`.

---

## 6. Summary of Responsibilities

| Item | Owner | Effort | Needed for |
|---|---|---|---|
| Telemetry DB tables, views, theme tagger, `/go`, `/events`, webhook handler, team emails | **Engineering** | **Done** | All stages |
| Deploy backend & enable `TELEMETRY_REDIRECT_CARD_URLS=1` | **Engineering** | 10 mins | **Stage 1** (Themes + Clicks + Team Alerts) |
| Paste 15-line cart-attribute script into `theme.liquid` | **Shopify Team** | 15 mins | **Stage 2** (Order Attribution) |
| Create `Order payment` webhook in Shopify Admin & share signing secret | **Shopify Admin** | 5 mins | **Stage 2** (Order Attribution) |
| Optional Custom Web Pixel for `product_added_to_cart` | **Shopify Team** | 20 mins | **Stage 3** (Cart Drop-Off Funnel) |
