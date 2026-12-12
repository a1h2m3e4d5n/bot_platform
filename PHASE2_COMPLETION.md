# Phase 2 – Engine and background processing

This update adds:

- Celery + Redis worker infrastructure in production Compose.
- Knowledge source processing runs as retryable background tasks instead of daemon threads.
- Database-backed webhook idempotency for Telegram update IDs and WhatsApp message IDs.
- A tenant-scoped action lifecycle endpoint for sales orders, bookings, and escalations (`pending`, `confirmed`, `rejected`, `completed`, `cancelled`).
- Migration `0005_webhook_events_and_action_lifecycle.py`.

## Deployment requirements

- Ensure the Redis service and `celery_worker` service are deployed with the backend image.
- `CELERY_BROKER_URL` defaults to `redis://redis:6379/0`; `CELERY_RESULT_BACKEND` defaults to `redis://redis:6379/1`.
- Knowledge ingestion now requires a running Celery worker. If the worker is unavailable, task submission fails visibly rather than silently creating an unprocessed thread.
- Existing BotActionRecord rows are preserved.

## Action lifecycle API

`PATCH /api/v1/tenants/<tenant_id>/actions/<action_id>` with JSON `{ "status": "confirmed", "resolution_note": "..." }`.
Only users with tenant management permission can update an action, and terminal statuses cannot be reopened.

## Important limitations

- Order/booking actions are persisted and can be reviewed/confirmed/cancelled by an authorized manager. This is not a payment gateway, stock reservation, calendar availability engine, or automatic customer notification system. Those require business-specific integrations and rules.
- Webhook deduplication uses provider message/update IDs. A claimed event is not re-run, even if the outbound reply later fails, because re-running a model action could create a duplicate order or booking. Events with no provider ID cannot be deduplicated by this layer.
- Run the Django test suite, migration checks, frontend build, and staging webhook tests before production deployment.
