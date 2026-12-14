from celery import shared_task
from django.db import close_old_connections


@shared_task(bind=True, acks_late=True, max_retries=4)
def process_knowledge_source_task(self, source_id, raw_text=None):
    """Process a source in the worker and retry only recognizable transient failures."""
    close_old_connections()
    try:
        from bot_core.models import KnowledgeSource
        from bot_core.services.knowledge_service import process_knowledge_source

        process_knowledge_source(source_id, raw_text)
        source = KnowledgeSource.objects.filter(id=source_id).first()
        if source and source.status == "failed":
            message = (source.error_message or "").lower()
            transient_markers = ("timeout", "temporarily", "connection", "429", "502", "503", "504", "rate limit")
            if any(marker in message for marker in transient_markers):
                raise self.retry(exc=RuntimeError(source.error_message[:500]), countdown=min(30 * (2 ** self.request.retries), 300))
            return {"status": "failed", "error": source.error_message}
        return {"status": source.status if source else "missing"}
    finally:
        close_old_connections()


@shared_task(bind=True, acks_late=True, max_retries=0)
def process_incoming_webhook_event(self, event_id):
    """Process Telegram/WhatsApp messages in a worker, not inside the webhook request."""
    close_old_connections()
    event = None
    try:
        from django.utils import timezone
        from bot_core.models import WebhookEvent, Tenant
        from bot_core.security import decrypt_secret
        from bot_core.services.bot_engine import handle_incoming_message
        import httpx

        event = WebhookEvent.objects.filter(id=event_id).first()
        if not event:
            return {"status": "missing"}
        task_id = str(self.request.id or "")
        # Celery may redeliver the same task after a worker is lost. Permit that
        # same task ID to resume, while blocking a second independent task.
        from django.db.models import Q
        claimed = WebhookEvent.objects.filter(id=event_id).filter(
            Q(status=WebhookEvent.STATUS_RECEIVED)
            | Q(status=WebhookEvent.STATUS_PROCESSING, processing_task_id=task_id)
        ).update(
            status=WebhookEvent.STATUS_PROCESSING,
            processing_task_id=task_id,
            error_message="",
        )
        if not claimed:
            return {"status": "already_claimed"}
        event.refresh_from_db()
        tenant = Tenant.objects.select_related("organization").filter(
            id=event.tenant_id, is_active=True
        ).first()
        if not tenant:
            raise RuntimeError("Tenant is missing or inactive")
        data = event.message_data or {}
        text = str(data.get("user_message") or "").strip()
        external_id = str(data.get("external_user_id") or "")
        if not text or not external_id:
            raise ValueError("Webhook message data is incomplete")
        result = handle_incoming_message(
            tenant_id=tenant.id, channel=event.channel, external_user_id=external_id,
            user_message=text, user_name=data.get("user_name") or "",
        )
        reply = str(result.get("reply") or "عذراً، لم أتمكن من إعداد رد حالياً.")
        if event.channel == "telegram":
            token = decrypt_secret(tenant.telegram_bot_token_enc)
            with httpx.Client(timeout=15.0) as client:
                response = client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": str(data.get("chat_id") or external_id), "text": reply},
                )
                response.raise_for_status()
        elif event.channel == "whatsapp":
            token = decrypt_secret(tenant.whatsapp_access_token_enc)
            with httpx.Client(timeout=15.0) as client:
                response = client.post(
                    f"https://graph.facebook.com/v20.0/{tenant.whatsapp_phone_number_id}/messages",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"messaging_product": "whatsapp", "to": external_id,
                          "type": "text", "text": {"body": reply}},
                )
                response.raise_for_status()
        else:
            raise ValueError("Unsupported webhook channel")
        event.status = WebhookEvent.STATUS_PROCESSED
        event.processed_at = timezone.now()
        event.error_message = ""
        event.save(update_fields=["status", "processed_at", "error_message"])
        return {"status": "processed"}
    except Exception as exc:
        if event:
            from bot_core.models import WebhookEvent
            WebhookEvent.objects.filter(id=event_id).update(
                status=WebhookEvent.STATUS_FAILED,
                error_message=f"تعذرت معالجة الرسالة: {type(exc).__name__}"[:500],
            )
        raise
    finally:
        close_old_connections()
