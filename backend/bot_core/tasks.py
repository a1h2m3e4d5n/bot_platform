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
