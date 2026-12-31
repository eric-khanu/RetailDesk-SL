
# RetailDesk SL — Multi-tenant Inventory & Sales SaaS

A Django 5 starter implementation for Sierra Leone retail stores. It includes tenant-bound users, store-scoped inventory and sales, hierarchical categories, SKU allocation, stock movement ledger, subscription/payment workflow, role gates, reporting overview, and Tailwind templates.

## Important implementation note
This archive is a deployable **foundation**, not a certified production-complete system. The full specification includes features that need further implementation and testing before handling live money or stock: complete sale-entry UI, refund/void workflows, receipt PDF/QR, imports/exports, all console verification screens, notification delivery, robust audit coverage, and automated tests. Review the security checklist below before launch.

## Setup
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py makemigrations accounts stores inventory sales subscriptions core
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Create the first platform administrator with `createsuperuser`, then set that account's `role` to `superadmin` (Django admin or shell). Create Store and its owner through Django admin initially. Add a Plan and an initial Subscription manually.

## Tenant isolation
- `StoreContextMiddleware` derives `request.store` exclusively from the authenticated user's `store` relation.
- A session `bound_store_id` detects a changed tenant binding and forces reauthentication.
- Tenant models carry `store`; querysets use `for_store(request.store)`.
- Forms restrict category and supplier choices to the current store.
- Product validation rejects cross-store category/supplier references.
- Super Admin is explicitly unscoped and should use the `/console/` area.

Always use `request.store` for tenant queries. Never accept a store ID from a submitted form, URL, or API payload. Add tenant filters to every new endpoint and object lookup.

## SKU and stock correctness
`inventory.services.generate_sku` locks the per-store `StoreSequence` row with `select_for_update()` inside `transaction.atomic()`. The database unique constraint on `(store, sku)` is the final collision guard. SKU is non-editable in the model form. Category code comes from the top-level ancestor.

`sales.services.complete_sale` locks each product row and converts pack quantities into base units before checking stock. The sale, items, stock decrement, and movement ledger entries occur in one transaction. Extend this service for multiple lines of the same product by aggregating quantities before locking; the current implementation is intended as a starter and duplicate product lines should be consolidated by the caller.

## Subscription gate
The middleware permits login/logout and subscription portal access. Store use requires an active, unexpired subscription and, by default, at least one verified payment proof (`REQUIRE_FIRST_PAYMENT_BEFORE_USE=True`). This means a visible trial is gated until first payment verification unless the environment flag is set to false. Super Admin is exempt.

## Vercel deployment
1. Provision PostgreSQL (Neon, Supabase, or Railway) and set `DATABASE_URL`.
2. Set `SECRET_KEY`, `ALLOWED_HOSTS`, `DEBUG=False`, `SECURE_SSL_REDIRECT=True`.
3. Configure Cloudinary and set `CLOUDINARY_URL`; without it local media storage is only suitable for development.
4. Deploy with the included `vercel.json`. Run migrations as a controlled release step (`python manage.py migrate`) against production DB; do not rely on ephemeral runtime migration.
5. Configure Vercel Cron for `/internal/cron/expire-subscriptions/`. Add a protected cron endpoint before enabling the schedule; the sample schedule is a configuration placeholder.
6. Collect static files during build/release: `python manage.py collectstatic --noinput`.
7. Create Super Admin via `createsuperuser`; assign `role=superadmin` and manage plans/stores through admin until the full console workflows are implemented.

## Security checklist before production
- [ ] Replace the development secret and use HTTPS-only production settings.
- [ ] Set a least-privilege PostgreSQL user and restrict DB network access.
- [ ] Configure Cloudinary/S3 private delivery for payment proofs; add permission-checked downloads.
- [ ] Add rate limiting (django-axes is installed; configure its backend and lockout policy).
- [ ] Add explicit role checks to every new view/API.
- [ ] Add object-level tenant tests for every model and endpoint.
- [ ] Add CSRF, upload MIME/size, and authorization tests.
- [ ] Protect cron endpoints with a secret and implement alert/report jobs.
- [ ] Add migrations to version control and test on PostgreSQL (SQLite does not validate row-lock behavior).
- [ ] Add comprehensive tests for concurrency, piece sales, refunds, and payment verification.
