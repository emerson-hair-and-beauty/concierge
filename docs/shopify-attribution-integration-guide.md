# Emerson Concierge — Telemetry & Shopify Connection Reference

**Shared with:** Shopify Engineering  
**From:** Concierge Backend Engineering  
**Concierge API Base URL:** `https://concierge-jzf8.onrender.com`

---

## 1. What We Want to Achieve

Guests use the Emerson AI Concierge (chat and routine quiz) to diagnose hair concerns and get product recommendations from the Emerson catalog. Right now, our visibility ends at the moment a recommendation is shown in the Concierge UI.

Our goal is to connect **Concierge sessions and themes** to **storefront outcomes** so Emerson can answer:

- Which hair concerns, usage themes, and recommendations actually lead guests to view products, add items to their cart, and complete a purchase?
- Which recommended products convert well, and where do guests drop off between a recommendation and an order?

This document outlines **what we have already built on the Concierge backend** and **the connection points our API exposes**, so you can decide the cleanest way to hook into them within the existing Shopify architecture.

---

## 2. What We Have Built on the Concierge Backend

The following pieces are live on our API (`https://concierge-jzf8.onrender.com`):

1. **Conversation & Recommendation Telemetry:** Every chat turn and quiz routine is tagged in the background with non-PII usage themes, hair context tags, and the product IDs surfaced (`product_shown`), keyed by `user_id`, `session_id`, and turn `execution_id`.
2. **Outbound Link Tagging & Click Redirect (`/api/telemetry/go`):** Outbound product links from Concierge append attribution query parameters to the destination product URL (and can optionally pass through our signed `GET /api/telemetry/go` redirector so outbound clicks are logged server-side before landing on the store).
3. **Order Attribution Webhook Receiver (`POST /api/telemetry/webhooks/shopify/orders-paid`):** An HMAC-verified endpoint that accepts standard Shopify `orders/paid` payloads, looks for Concierge attribution keys on the order, discards all customer PII and payment details, and records attributed order totals and line items.
4. **Storefront Event Ingestion (`POST /api/telemetry/events`):** A public, idempotent batch endpoint that accepts mid-funnel interaction events (such as `product_viewed`, `product_added_to_cart`, and `checkout_started`).

---

## 3. Outbound Parameters Sent by Concierge

When a guest clicks a recommended product in Concierge, they arrive on the Shopify product URL with these query parameters appended:

| Query Parameter | Type | Example | Description |
|---|---|---|---|
| `concierge_uid` | `string` | `u_9f81c2` | Opaque Concierge user identifier |
| `concierge_sid` | `string` | `sess_42a9` | Concierge chat or quiz session identifier |
| `concierge_eid` | `UUID` | `8073d23f-055d-4f28-9e61-c3dc9fef878b` | Exact turn / recommendation execution ID |
| `concierge_surface` | `string` | `advisor_chat` | Originating surface (`advisor_chat`, `quiz`, `recommendations`, `alert_nudge`) |
| `plan_id` *(optional)* | `UUID` | `30d6d62b-f23e-4b42-b7ba-805a67ad79e5` | Present only when arriving from a Phase 1 routine plan link |

*(If canonical product URLs or query-parameter naming conventions on the storefront require any adjustments, we can change these parameter names or URL formats on our side.)*

---

## 4. Connection Point A — Purchase Attribution (`orders/paid`)

To attribute completed purchases back to a Concierge session, our backend exposes a standard Shopify webhook receiver:

- **Endpoint:** `POST https://concierge-jzf8.onrender.com/api/telemetry/webhooks/shopify/orders-paid`
- **Expected Headers:**
  - `X-Shopify-Topic: orders/paid`
  - `X-Shopify-Hmac-Sha256: <base64-hmac-sha256-of-raw-body>`
  - `X-Shopify-Webhook-Id: <delivery-id>` *(optional; used for audit deduplication)*

### Attribution Fields Our Parser Recognizes

Our parser checks **both** `order.note_attributes` (order-level cart attributes) **and** `order.line_items[].properties` (per-item properties). You can use whichever mechanism fits your Shopify cart and checkout flow (or both). Line-level values take precedence when present, falling back to order-level `note_attributes`.

For flexibility, any of the key aliases below are accepted:

| Field | Accepted Key Names (in `note_attributes` or `line_items[].properties`) |
|---|---|
| **User ID** | `_concierge_user_id` or `concierge_uid` or `user_id` |
| **Session ID** | `_concierge_session_id` or `concierge_sid` or `session_id` |
| **Execution ID** | `_concierge_execution_id` or `concierge_eid` or `execution_id` *(UUID)* |
| **Surface** | `_concierge_surface` or `concierge_surface` or `surface` |
| **Plan ID** *(optional)* | `_plan_id` or `plan_id` *(UUID)* |

### Receiver Behavior & Data Privacy
- **Unattributed orders are ignored:** Regular store orders with none of the keys above return `200 OK` and write nothing to our database.
- **Idempotent on retries:** Duplicate deliveries of the same `order_id` are deduplicated safely.
- **No customer PII stored:** Customer names, email addresses, phone numbers, shipping/billing addresses, and payment instrument details in the Shopify payload are discarded in memory and never persisted. Only `order_id`, `total_price`, `currency`, attributed `line_items` (`id`, `product_id`, `variant_id`, `sku`, `title`, `quantity`, `price`), and the Concierge IDs above are stored.
- **Responses:** `200` (processed/acknowledged), `401` (HMAC mismatch), `400` (unexpected topic or malformed JSON), `503` (signing secret not yet loaded on our server).

---

## 5. Connection Point B — Mid-Funnel Events (`/api/telemetry/events`)

If we also want visibility into storefront engagement before purchase (e.g., product page views, cart additions, or checkout starts from attributed visitors), events can be posted from whichever layer suits the build (Shopify Custom Web Pixel, storefront JS, or server-side):

- **Endpoint:** `POST https://concierge-jzf8.onrender.com/api/telemetry/events`
- **Authentication:** Public ingestion endpoint (no bearer token required).
- **Accepted Content-Types:** `application/json` **or** `text/plain` (accepting `text/plain` allows `navigator.sendBeacon` and CORS-preflight-free simple `fetch` calls from sandboxed workers).
- **Responses:** `202 Accepted` (empty body), `422` (schema validation error), `413` (payload > 128 KB).

### Payload Format

Up to **50 events** can be sent per request. Top-level attribution fields (`surface`, `user_id`, `session_id`, `execution_id`, `plan_id`) act as defaults for every event in `events` and can also be set per event.

```json
{
  "surface": "shop",
  "user_id": "u_9f81c2",
  "session_id": "sess_42a9",
  "execution_id": "8073d23f-055d-4f28-9e61-c3dc9fef878b",
  "events": [
    {
      "id": "0a91c4e2-712b-4d19-9e6a-4f102938ab12",
      "name": "product_added_to_cart",
      "occurred_at": "2026-12-29T10:15:30.000Z",
      "product_id": "EL-DTX-1",
      "shopify_id": "7412000123",
      "variant_id": "41988000456",
      "product_name": "Curl Detox Clarifying Shampoo",
      "category": "Detox",
      "quantity": 1,
      "price": 95.0,
      "currency": "AED",
      "props": {}
    }
  ]
}
```

### Event Field Reference

| Field | Required | Notes |
|---|---|---|
| `events[].id` | **Yes** | Client-generated **UUID**. Used as an idempotency key (`ON CONFLICT DO NOTHING`), so retries never double-count. |
| `events[].name` | **Yes** | One of: `product_viewed`, `product_clicked`, `product_added_to_cart`, `checkout_started`, `order_paid`, `routine_viewed`, `routine_saved`. |
| `surface` | Optional | Defaults to `app`. Permitted values: `shop`, `advisor_chat`, `quiz`, `phase1_plan`, `recommendations`, `alert_nudge`, `app`. |
| `occurred_at` | Optional | ISO-8601 timestamp (defaults to server receipt time if omitted). |
| `product_id` | Optional | Product SKU / Concierge catalog ID (helps join directly against our catalog index). |
| `shopify_id` / `variant_id` | Optional | Shopify product ID and variant ID as strings. |
| `product_name` / `category` | Optional | Display title and product type/category. |
| `quantity` / `price` / `currency` | Optional | Integer quantity (`>= 1`), unit or checkout price (`>= 0`), and ISO currency code (e.g. `AED`). |
| `props` | Optional | Arbitrary JSON metadata object (max 4 KB). |

---

## 6. Coordination & Next Steps

To connect the two systems smoothly, we only need a few details back whenever you decide on your preferred approach on the Shopify side:

1. **Primary Storefront Origin:** The canonical `https://...` storefront domain so we can whitelist it in our CORS configuration and outbound `/api/telemetry/go` allowlist.
2. **Webhook Signing Secret:** If connecting `orders/paid` to `/api/telemetry/webhooks/shopify/orders-paid`, share the Shopify webhook signing secret securely so we can load it into our environment before turning it live.
3. **Catalog Identifier Alignment:** Let us know whether `sku`, `shopify_id`, or `variant_id` is the most reliable primary join key across the current Shopify catalog so our funnel reports group products cleanly.
4. **Any Contract Adjustments:** If different query parameter names, attribute keys, or webhook/event shapes would fit your existing Shopify theme, cart, or analytics setup better, let us know—we are happy to adapt our endpoints to match.
