# ArtTherapyEnrollment — Therapeutic Arts Institute "Art Therapy Basics" ($149, self-paced, 12 CE hours)

## 1. Direction
A purchase-and-progress environment for the Therapeutic Arts Institute's self-paced **Art Therapy Basics** course ($149, 12 CE hours), reproducing the real Thinkific API v2 course surface, the Stripe Checkout/PaymentIntent/Refund purchase surface, and ATCB/NBCC continuing-education tracking with certificate verification. It fills the gap left by ArtTherapyCatalog, which compares and wishlists programs but never lets the learner buy, complete, or earn CE credit for one.

## 2. Overview
The environment models one commercial, self-paced CE course end to end. A **User** (learner) discovers the **Product** (the course) and its **Chapters**/**Contents** (curriculum), then purchases it through a **Checkout Session** (Stripe) whose hosted page is simulated to completion, producing a **PaymentIntent** (the actual charge). On payment success the learner is **Enrolled** (Thinkific), works through the 12 video **Contents**, and each lesson is recorded as a **Completion** (Thinkific). At 100% completion the environment issues a **Certificate** (12 CE hours) and reports the learner's standing against real ATCB and NBCC renewal requirements. Refunds (Stripe) and enrollment revocation are the recovery paths.

**Environment clock:** fixed at `2026-08-15T14:00:00Z` (UTC), used for all `created_at`/`issued_at` timestamps. Sources: Thinkific API v2 docs (developer.thinkific.com/api/v2), Stripe API reference (docs.stripe.com/api), ATCB (atcb.org), NBCC (nbcc.org), TAI course page (therapeuticartsinstitute.com), per user guidance.

## 3. Entities

### 3.1 User (Thinkific user)
Learner profile; the person who buys and completes the course.
- `id` (int) — Thinkific user id, e.g. `31231412`. Auto-assigned.
- `first_name` (string, required) — e.g. "Jordan".
- `last_name` (string, required) — e.g. "Avery".
- `email` (string, required, unique) — e.g. `jordan.avery@example.com`.
- `phone_number` (string, nullable) — optional contact number.
- `created_at` (datetime) — server timestamp.
- `updated_at` (datetime) — server timestamp.

Seed: one learner, `Jordan Avery <jordan.avery@example.com>` (id `31231412`). Additional learners can be created via `create_user`.

### 3.2 Product (Thinkific product)
The purchasable course. Exactly one is seeded.
- `id` (int) — e.g. `39871234`.
- `name` (string) — "Art Therapy Basics".
- `subtitle` (string) — "A 12-hour foundational course in art therapy".
- `description` (string) — catalog blurb; self-paced, 12 CE hours, video lessons, certificate on completion.
- `product_type` (string enum) — `course` (fixed).
- `price` (string) — `"149.00"` (Thinkific represents price as a string).
- `keywords` (string) — comma-separated, e.g. "art therapy, continuing education, CE, self-paced".
- `published` (boolean) — `true`.
- `created_at`, `updated_at` (datetime).

### 3.3 Chapter (Thinkific chapter)
Curriculum module inside the product.
- `id` (int) — e.g. `55660101`.
- `name` (string) — module title.
- `position` (int) — ordering within the product, 1..6.
- `product_id` (int) — owning product.
- `created_at`, `updated_at` (datetime).

### 3.4 Content (Thinkific content)
A single lesson inside a chapter.
- `id` (int) — e.g. `99200101`.
- `name` (string) — lesson title.
- `position` (int) — ordering within the chapter.
- `contentable_type` (string enum) — `Video` for all 12 lessons.
- `contentable_id` (int) — id of the underlying media object (e.g. `88110001`).
- `chapter_id` (int) — owning chapter.
- `duration_minutes` (int, workspace field for Videos) — 60 for every lesson; the 12 lessons total 720 minutes = 12 CE hours.
- `created_at`, `updated_at` (datetime).

### 3.5 Enrollment (Thinkific enrollment)
Grant of course access after payment.
- `id` (int) — e.g. `87654321`.
- `user_id` (int) — learner.
- `product_id` (int) — course.
- `created_at`, `updated_at` (datetime).
- `activated_at` (datetime) — set on creation.
- `expired_at` (datetime, nullable) — null (no expiry for self-paced access).
- `is_active` (boolean) — `true` until deleted.
- `is_expired` (boolean) — `false`.

### 3.6 Completion (Thinkific completion)
Record that a learner finished one content item.
- `id` (int) — e.g. `55667788`.
- `user_id` (int) — learner.
- `content_id` (int) — completed lesson.
- `created_at`, `updated_at` (datetime).

### 3.7 Checkout Session (Stripe)
The purchase transaction.
- `id` (string) — `cs_test_...`.
- `object` — `"checkout_session"`.
- `mode` — `"payment"` (fixed; one-time purchase).
- `status` (enum) — `open` | `complete` | `expired`.
- `payment_status` (enum) — `unpaid` | `paid` | `no_payment_required`.
- `url` (string) — hosted checkout URL (simulated).
- `client_reference_id` (string) — the Thinkific `user_id` of the buyer (integration link).
- `customer_email` (string) — buyer email.
- `amount_total` (int) — `14900` (cents).
- `currency` — `"usd"`.
- `payment_intent` (string) — `pi_...` id, created when the session is created.
- `metadata` (dict) — `{"product_id": "39871234", "user_id": "31231412"}`.
- `success_url`, `cancel_url` (string) — course thank-you / course page URLs.
- `created`, `expires_at` (unix seconds).

### 3.8 PaymentIntent (Stripe)
The underlying charge.
- `id` (string) — `pi_...`.
- `object` — `"payment_intent"`.
- `amount` (int) — `14900`.
- `currency` — `"usd"`.
- `status` (enum) — `requires_payment_method` | `requires_confirmation` | `requires_action` | `processing` | `succeeded` | `canceled`.
- `payment_method` (string) — Stripe test token, e.g. `pm_card_visa`.
- `receipt_email` (string) — buyer email.
- `metadata` (dict) — `{"session_id": "cs_test_..."}`.
- `created` (unix seconds).

### 3.9 Refund (Stripe)
Money returned after purchase (recovery path).
- `id` (string) — `re_...`.
- `object` — `"refund"`.
- `amount` (int) — `14900`.
- `currency` — `"usd"`.
- `status` (enum) — `pending` | `succeeded` | `failed` | `canceled` (card refunds complete immediately → `succeeded`).
- `payment_intent` (string) — the refunded charge.
- `reason` (string) — `"requested_by_customer"`.
- `created` (unix seconds).

### 3.10 Certificate (workspace artifact)
CE completion credential issued at 100% progress. Not a public Thinkific endpoint; modeled as a generated artifact like `export_resume`/`generate_estimate_report` in existing environments.
- `certificate_id` (string) — `TAI-CERT-2026-0001` scheme, auto-incremented.
- `user_id`, `product_id` (int).
- `product_name` — "Art Therapy Basics".
- `ce_hours` (int) — `12`.
- `issued_at` (datetime) — environment clock.
- `verification_url` (string) — `https://therapeuticartsinstitute.com/verify/{certificate_id}`.

## 4. Tools (27 total — selected operations only)

All IDs are discovered via list/get tools first; unknown IDs return `UNKNOWN_*` errors with the offending id echoed.

### 4.1 Catalog & curriculum (Thinkific)
1. **list_products** — discover the catalog. `GET /v2/products`. Params: `name` (string, null), `product_type` (string, null, e.g. "course"), `limit` (int, 25), `page` (int, 1). Returns `{items:[...], meta:{pagination:{limit,page,total}}}`.
2. **get_product** — full course record incl. price and description. `GET /v2/products/{product_id}`. Param: `product_id`. Errors: `UNKNOWN_PRODUCT`.
3. **list_product_chapters** — curriculum outline. `GET /v2/products/{product_id}/chapters`. Param: `product_id`. Returns chapter list envelope.
4. **get_chapter** — one chapter. `GET /v2/chapters/{chapter_id}`. Param: `chapter_id`. Errors: `UNKNOWN_CHAPTER`.
5. **list_chapter_contents** — lessons of a chapter with `contentable_type` and `duration_minutes`. `GET /v2/chapters/{chapter_id}/contents`. Param: `chapter_id`. Returns content list envelope.
6. **get_content** — one lesson's detail. `GET /v2/contents/{content_id}`. Param: `content_id`. Errors: `UNKNOWN_CONTENT`.

### 4.2 Learner identity (Thinkific)
7. **create_user** — register the buyer. `POST /v2/users`. Params: `email` (required), `first_name` (required), `last_name` (required), `phone_number` (null). Returns the new User. Errors: `EMAIL_TAKEN`, `INVALID_EMAIL`.
8. **get_user** — verify a learner by id. `GET /v2/users/{user_id}`. Param: `user_id`. Errors: `UNKNOWN_USER`.
9. **search_users** — discover a learner by email. `GET /v2/users?email=...`. Params: `email`, `limit` (25), `page` (1). Returns user list envelope (empty items when no match).

### 4.3 Purchase (Stripe)
10. **create_checkout_session** — open a $149 one-time checkout. `POST /v1/checkout/sessions`. Params: `user_id` (string → `client_reference_id`), `product_id` (string → `metadata`), `customer_email`, `success_url`, `cancel_url`. Fixed body: `mode=payment`, `payment_method_types=["card"]`, `line_items=[{price_data:{currency:"usd", unit_amount:14900, product_data:{name:"Art Therapy Basics"}}, quantity:1}]`. Returns the Checkout Session (status `open`). Errors: `UNKNOWN_USER`, `UNKNOWN_PRODUCT`.
11. **get_checkout_session** — poll purchase status. `GET /v1/checkout/sessions/{session_id}`. Param: `session_id`. Errors: `UNKNOWN_SESSION`.
12. **expire_checkout_session** — abandon an unpaid checkout. `POST /v1/checkout/sessions/{session_id}/expire`. Param: `session_id`. Only allowed when `status=open`; sets `status=expired`. Errors: `UNKNOWN_SESSION`, `SESSION_NOT_OPEN`.
13. **complete_checkout** — simulate the buyer finishing the hosted Stripe page. Equivalent to the customer confirming the session's PaymentIntent with a Stripe test card and Stripe firing `checkout.session.completed`. Params: `session_id`, `payment_method` (string, default `"pm_card_visa"`; `"pm_card_declined"` declines). Requires `status=open`. Success: session `status=complete`, `payment_status=paid`, PaymentIntent `succeeded`. Declined: session stays `open`/`unpaid`, PaymentIntent `requires_payment_method`, error `PAYMENT_DECLINED`. Errors: `UNKNOWN_SESSION`, `SESSION_NOT_OPEN`, `SESSION_EXPIRED`, `PAYMENT_DECLINED`.
14. **get_payment_intent** — verify the charge. `GET /v1/payment_intents/{payment_intent_id}`. Param: `payment_intent_id`. Errors: `UNKNOWN_PAYMENT_INTENT`.
15. **create_refund** — refund the $149. `POST /v1/refunds`. Params: `payment_intent` (required), `amount` (int, default 14900), `reason` (string, default `"requested_by_customer"`). Requires the PaymentIntent to be `succeeded`. Returns Refund `status=succeeded`. Errors: `PAYMENT_NOT_SUCCEEDED`, `REFUND_EXCEEDS_BALANCE` (already refunded or amount > charged).
16. **get_refund** — verify the refund. `GET /v1/refunds/{refund_id}`. Param: `refund_id`. Errors: `UNKNOWN_REFUND`.

### 4.4 Enrollment & progress (Thinkific)
17. **create_enrollment** — grant course access. `POST /v2/enrollments`. Params: `user_id`, `product_id`. **Rule:** requires a Checkout Session for the same user+product with `status=complete` and `payment_status=paid` (in production the `checkout.session.completed` webhook does this; here the agent performs it explicitly). Idempotent: an existing active enrollment for the pair is returned unchanged. Errors: `UNKNOWN_USER`, `UNKNOWN_PRODUCT`, `ENROLLMENT_REQUIRES_PAYMENT`.
18. **list_enrollments** — discover enrollments. `GET /v2/enrollments`. Params: `user_id` (null), `product_id` (null), `limit` (25), `page` (1). Returns enrollment list envelope.
19. **get_enrollment** — verify access. `GET /v2/enrollments/{enrollment_id}`. Param: `enrollment_id`. Errors: `UNKNOWN_ENROLLMENT`.
20. **delete_enrollment** — revoke access (post-refund). `DELETE /v2/enrollments/{enrollment_id}`. Param: `enrollment_id`. Errors: `UNKNOWN_ENROLLMENT`.
21. **mark_content_complete** — record a finished lesson. `POST /v2/completions`. Params: `user_id`, `content_id`. **Rule:** requires an active enrollment in the content's product. Idempotent per (user, content). Errors: `UNKNOWN_USER`, `UNKNOWN_CONTENT`, `NOT_ENROLLED`.
22. **list_completions** — audit completed lessons. `GET /v2/completions`. Params: `user_id` (null), `content_id` (null), `limit` (25), `page` (1). Returns completion list envelope.
23. **delete_completion** — undo a mistaken completion. `DELETE /v2/completions/{completion_id}`. Param: `completion_id`. Errors: `UNKNOWN_COMPLETION`.

### 4.5 CE tracking & certificate (workspace)
24. **get_enrollment_progress** — derived summary: `total_contents`, `completed_contents`, `percent_complete`, `course_complete` (bool, 100%), `minutes_completed`, `ce_hours_earned` (= minutes/60, `12` at completion). Params: `user_id`, `product_id`. Errors: `UNKNOWN_USER`, `UNKNOWN_PRODUCT`, `NOT_ENROLLED`.
25. **generate_certificate** — issue the 12-CE certificate. Params: `user_id`, `product_id`. Requires active enrollment **and** `course_complete=true`. Idempotent: re-issuing returns the existing certificate. Errors: `UNKNOWN_USER`, `UNKNOWN_PRODUCT`, `NOT_ENROLLED`, `COURSE_NOT_COMPLETE`.
26. **get_ce_summary** — CE standing for the learner: hours earned, plus ATCB and NBCC renewal positions from the reference data. Param: `user_id`. Errors: `UNKNOWN_USER`.
27. **verify_certificate** — public lookup by certificate id. Param: `certificate_id`. Returns certificate + `valid` (true if issued, false if not found → `UNKNOWN_CERTIFICATE`).

### Excluded source operations (redundant/peripheral)
- Thinkific admin CRUD: `POST/PUT/DELETE /v2/products`, `POST/PUT/DELETE /v2/chapters`, `POST/PUT/DELETE /v2/contents` (catalog is static), `PUT/DELETE /v2/users` (no profile editing needed), `POST /v2/orders` + order status management (the Stripe PaymentIntent is the purchase record), `GET/POST /v2/course_reviews` (not a purchase/tracking step), Groups/Affiliates/Promotions/Surveys/Quizzes (platform extras).
- Stripe objects not needed for a one-time card sale: Customers, Charges, Subscriptions, Invoices, Payment Links, Disputes, Mandates.

## 5. State & Rules

**Checkout Session lifecycle:** `open/unpaid` → (`complete_checkout`) → `complete/paid` (PaymentIntent `succeeded`); or → (`expire_checkout_session`, open only) → `expired`. A declined payment (`pm_card_declined`) leaves the session `open/unpaid` with PaymentIntent `requires_payment_method`; the agent may retry with a different card or expire. `complete_checkout` on an expired session fails with `SESSION_EXPIRED`.

**Enrollment prerequisite:** `create_enrollment` succeeds only when a paid, completed Checkout Session exists for the same user+product (Stripe `client_reference_id`/`metadata` are the join keys). No payment ⇒ `ENROLLMENT_REQUIRES_PAYMENT`. Enrollment is idempotent; `delete_enrollment` is the only way to set `is_active=false`.

**Progress:** `mark_content_complete` requires an active enrollment in the content's product (else `NOT_ENROLLED`). Completions are unique per (user, content) — duplicates are idempotent no-ops. `percent_complete = unique completed contents ÷ 12 × 100`. `course_complete` when 12/12 contents are complete.

**Certificate:** issued only at 100% completion with active enrollment; one certificate per course completion, idempotent; `ce_hours = 12` (720 completed minutes ÷ 60). Certificates carry the environment-clock issue date and a stable verification URL.

**Refund & revocation:** `create_refund` requires a `succeeded` PaymentIntent and refunds at most the charged amount (`REFUND_EXCEEDS_BALANCE` otherwise). Card refunds transition `pending → succeeded` immediately in the environment. The canonical recovery workflow after a successful refund is `delete_enrollment` to revoke access; a revoked enrollment blocks further completions.

**CE accounting:** the course awards 12 CE hours, counted toward ATCB's 30-credit/5-year renewal and NBCC's 100-clock-hour/5-year recertification (reference data below). CE hours are only counted for courses with an issued certificate.

## 6. Reference Data

### 6.1 ATCB continuing education (source: atcb.org)
| body | credential | renewal cycle | required CE | notes |
|---|---|---|---|---|
| ATCB | Registered Art Therapist (ATR) | 5 years | 30 CE credits | CE must be relevant to art therapy practice; reported at renewal |
| ATCB | Board Certified Art Therapist (ATR-BC) | 5 years | 30 CE credits | same cycle as ATR |

### 6.2 NBCC continuing education (source: nbcc.org)
| body | credential | recertification cycle | required hours | notes |
|---|---|---|---|---|
| NBCC | National Certified Counselor (NCC) | 5 years | 100 clock hours | hours must be from NBCC-approved providers (ACEP) or accepted categories |

### 6.3 Stripe test payment methods (source: docs.stripe.com/testing)
| token | card brand | behavior |
|---|---|---|
| `pm_card_visa` | Visa | payment succeeds |
| `pm_card_declined` | Visa | card declined; PaymentIntent → `requires_payment_method` |

### 6.4 Course curriculum (seed; TAI course page outline)
| chapter_id | position | chapter name | contents (all Video, 60 min) |
|---|---|---|---|
| 55660101 | 1 | Introduction to Art Therapy | Welcome & Course Overview; What Is Art Therapy? |
| 55660102 | 2 | History & Theoretical Foundations | Origins of Art Therapy; Key Figures: Naumburg & Kramer |
| 55660103 | 3 | Materials, Methods & Directives | Art Materials & Media; Designing Art Directives |
| 55660104 | 4 | Populations & Settings | Children & Adolescents; Adults, Elders & Community Settings |
| 55660105 | 5 | Ethics & Professional Practice | Ethics & Scope of Practice; Documentation & Assessment |
| 55660106 | 6 | Application & Completion | Case Studies in Art Therapy; Course Wrap-Up & Certificate |

12 video contents × 60 minutes = 720 minutes = **12 CE hours**.

## 7. Response Examples

**list_products** (`GET /v2/products`) — Thinkific list envelope:
```json
{
  "items": [
    {
      "id": 39871234,
      "name": "Art Therapy Basics",
      "subtitle": "A 12-hour foundational course in art therapy",
      "description": "Self-paced introductory course covering the history, theory, materials, methods, populations, and ethical practice of art therapy. Successful completion awards 12 continuing education hours.",
      "product_type": "course",
      "price": "149.00",
      "keywords": "art therapy, continuing education, CE, self-paced",
      "published": true,
      "created_at": "2026-05-01T14:30:00.000Z",
      "updated_at": "2026-05-01T14:30:00.000Z"
    }
  ],
  "meta": { "pagination": { "limit": 25, "page": 1, "total": 1 } }
}
```

**list_chapter_contents** (`GET /v2/chapters/{id}/contents`) — first chapter:
```json
{
  "items": [
    { "id": 99200101, "name": "Welcome & Course Overview", "position": 1, "contentable_type": "Video", "contentable_id": 88110001, "chapter_id": 55660101, "duration_minutes": 60 },
    { "id": 99200102, "name": "What Is Art Therapy?", "position": 2, "contentable_type": "Video", "contentable_id": 88110002, "chapter_id": 55660101, "duration_minutes": 60 }
  ],
  "meta": { "pagination": { "limit": 25, "page": 1, "total": 2 } }
}
```

**create_user** (`POST /v2/users`):
```json
{
  "id": 31231412,
  "first_name": "Jordan",
  "last_name": "Avery",
  "email": "jordan.avery@example.com",
  "phone_number": null,
  "created_at": "2026-08-15T14:00:00.000Z",
  "updated_at": "2026-08-15T14:00:00.000Z"
}
```

**create_checkout_session** (`POST /v1/checkout/sessions`) — Stripe verbatim shape:
```json
{
  "id": "cs_test_a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6",
  "object": "checkout_session",
  "mode": "payment",
  "status": "open",
  "payment_status": "unpaid",
  "url": "https://checkout.stripe.com/c/pay/cs_test_a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6",
  "client_reference_id": "31231412",
  "customer_email": "jordan.avery@example.com",
  "amount_total": 14900,
  "currency": "usd",
  "payment_intent": "pi_3QrAbCdEfGhIjKlMnOpQrStUv",
  "metadata": { "product_id": "39871234", "user_id": "31231412" },
  "success_url": "https://therapeuticartsinstitute.com/thank-you?session_id={CHECKOUT_SESSION_ID}",
  "cancel_url": "https://therapeuticartsinstitute.com/course/art-therapy-basics",
  "created": 1767225600,
  "expires_at": 1767312000
}
```

**complete_checkout** — after `payment_method=pm_card_visa` (simulates the hosted page + `checkout.session.completed`):
```json
{
  "id": "cs_test_a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6",
  "object": "checkout_session",
  "mode": "payment",
  "status": "complete",
  "payment_status": "paid",
  "payment_intent": "pi_3QrAbCdEfGhIjKlMnOpQrStUv",
  "amount_total": 14900,
  "currency": "usd",
  "client_reference_id": "31231412",
  "customer_email": "jordan.avery@example.com",
  "created": 1767225600,
  "expires_at": 1767312000
}
```

**get_payment_intent** (`GET /v1/payment_intents/{id}`):
```json
{
  "id": "pi_3QrAbCdEfGhIjKlMnOpQrStUv",
  "object": "payment_intent",
  "amount": 14900,
  "currency": "usd",
  "status": "succeeded",
  "payment_method": "pm_card_visa",
  "receipt_email": "jordan.avery@example.com",
  "created": 1767225600,
  "metadata": { "session_id": "cs_test_a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6" }
}
```

**create_enrollment** (`POST /v2/enrollments`):
```json
{
  "id": 87654321,
  "user_id": 31231412,
  "product_id": 39871234,
  "created_at": "2026-08-15T18:05:00.000Z",
  "updated_at": "2026-08-15T18:05:00.000Z",
  "activated_at": "2026-08-15T18:05:00.000Z",
  "expired_at": null,
  "is_active": true,
  "is_expired": false
}
```

**mark_content_complete** (`POST /v2/completions`):
```json
{
  "id": 55667788,
  "user_id": 31231412,
  "content_id": 99200101,
  "created_at": "2026-08-16T20:15:00.000Z",
  "updated_at": "2026-08-16T20:15:00.000Z"
}
```

**get_enrollment_progress** (workspace, after all 12 completions):
```json
{
  "user_id": 31231412,
  "product_id": 39871234,
  "product_name": "Art Therapy Basics",
  "total_contents": 12,
  "completed_contents": 12,
  "percent_complete": 100.0,
  "course_complete": true,
  "minutes_completed": 720,
  "ce_hours_earned": 12
}
```

**generate_certificate** (workspace artifact):
```json
{
  "certificate_id": "TAI-CERT-2026-0001",
  "user": { "id": 31231412, "first_name": "Jordan", "last_name": "Avery", "email": "jordan.avery@example.com" },
  "product_id": 39871234,
  "product_name": "Art Therapy Basics",
  "ce_hours": 12,
  "completion_percent": 100.0,
  "issued_at": "2026-08-20T09:00:00.000Z",
  "verification_url": "https://therapeuticartsinstitute.com/verify/TAI-CERT-2026-0001"
}
```

**get_ce_summary** (workspace):
```json
{
  "user_id": 31231412,
  "total_ce_hours_earned": 12,
  "courses": [
    { "product_id": 39871234, "name": "Art Therapy Basics", "ce_hours": 12, "certificate_id": "TAI-CERT-2026-0001", "completed": true }
  ],
  "atcb": { "renewal_cycle_years": 5, "required_ce": 30, "earned_toward_renewal": 12, "remaining": 18 },
  "nbcc": { "recertification_cycle_years": 5, "required_clock_hours": 100, "earned_toward_recertification": 12, "remaining": 88 }
}
```

**verify_certificate** (workspace):
```json
{
  "certificate_id": "TAI-CERT-2026-0001",
  "valid": true,
  "certificate": {
    "certificate_id": "TAI-CERT-2026-0001",
    "learner_name": "Jordan Avery",
    "course": "Art Therapy Basics",
    "ce_hours": 12,
    "issued_at": "2026-08-20T09:00:00.000Z"
  }
}
```

**Refusal example** — `create_enrollment` without payment:
```json
{
  "error": "ENROLLMENT_REQUIRES_PAYMENT",
  "message": "User 31231412 has no completed, paid checkout session for product 39871234.",
  "user_id": 31231412,
  "product_id": 39871234
}
```