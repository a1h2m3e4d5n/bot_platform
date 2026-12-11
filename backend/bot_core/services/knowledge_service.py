import math
import re
from typing import List

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader
from django.conf import settings
from django.db import connection, transaction

from bot_core.models import Tenant, KnowledgeSource, KnowledgeChunk, AIUsage
from bot_core.security import decrypt_secret, validate_public_http_url
from bot_core.services.gemini_service import GeminiClientWrapper


def chunk_text(text: str, chunk_size: int = 900, overlap: int = 140) -> List[str]:
    text = " ".join((text or "").split())
    if not text:
        return []
    if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("إعدادات تقسيم النص غير صحيحة.")
    chunks = []
    start = 0
    while start < len(text):
        piece = text[start:start + chunk_size].strip()
        if piece:
            chunks.append(piece)
        start += chunk_size - overlap
    return chunks


def extract_text_from_pdf(file_path: str) -> str:
    reader = PdfReader(file_path)
    pages_text = []
    for page in reader.pages:
        page_text = page.extract_text()
        if page_text:
            pages_text.append(page_text)
    return "\n".join(pages_text)


def extract_text_from_url(url: str) -> str:
    clean_url = validate_public_http_url(url)
    headers = {
        "User-Agent": "BotPlatformKnowledgeFetcher/2.0",
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
    }
    try:
        with httpx.Client(
            timeout=httpx.Timeout(20.0),
            follow_redirects=False,
            headers=headers,
        ) as client:
            with client.stream("GET", clean_url) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if not any(kind in content_type for kind in ("text/html", "application/xhtml+xml", "text/plain")):
                    raise ValueError("نوع المحتوى في الرابط غير مدعوم؛ استخدم صفحة ويب أو نصاً عادياً.")
                declared_length = int(response.headers.get("content-length", "0") or 0)
                if declared_length > settings.MAX_KNOWLEDGE_URL_BYTES:
                    raise ValueError("حجم محتوى الرابط يتجاوز الحد المسموح.")
                chunks = []
                total = 0
                for part in response.iter_bytes():
                    total += len(part)
                    if total > settings.MAX_KNOWLEDGE_URL_BYTES:
                        raise ValueError("حجم محتوى الرابط يتجاوز الحد المسموح.")
                    chunks.append(part)
                body = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
                soup = BeautifulSoup(body, "html.parser")
                for element in soup(["script", "style", "nav", "footer", "iframe", "form", "noscript"]):
                    element.decompose()
                return soup.get_text(separator=" ", strip=True)
    except httpx.ConnectError as exc:
        raise ValueError("تعذر الاتصال بالموقع؛ تحقق من الرابط وإمكانية الوصول إليه.") from exc
    except httpx.TimeoutException as exc:
        raise ValueError("انتهت مهلة الاتصال بالموقع.") from exc


def process_knowledge_source(source_id, raw_text: str = None):
    source = KnowledgeSource.objects.select_related("tenant").filter(id=source_id).first()
    if not source:
        return

    tenant = source.tenant
    if not tenant.gemini_api_key_enc:
        source.status = "failed"
        source.error_message = "يجب إدخال مفتاح Gemini API قبل معالجة مصادر المعرفة."
        source.save(update_fields=["status", "error_message"])
        return

    try:
        api_key = decrypt_secret(tenant.gemini_api_key_enc)
        gemini = GeminiClientWrapper(api_key=api_key, model_name=tenant.gemini_model)

        if source.source_type == "pdf":
            text_content = extract_text_from_pdf(source.source_uri)
        elif source.source_type == "url":
            text_content = extract_text_from_url(source.source_uri)
        else:
            text_content = raw_text or ""

        chunks = chunk_text(text_content)
        if not chunks:
            raise ValueError("لم يتم العثور على نص قابل للاستخراج من المصدر.")
        if len(chunks) > 2000:
            raise ValueError("المصدر كبير جداً؛ قسّم المحتوى إلى مصادر أصغر.")

        # Build all embeddings first. A partial failure must not leave half a source indexed.
        prepared = []
        embedding_usage = []
        for content in chunks:
            embedding = gemini.embed_text(content)
            usage = getattr(getattr(gemini, "last_embedding_response", None), "usage_metadata", None)
            if usage:
                embedding_usage.append((
                    getattr(gemini, "last_embedding_model", "gemini-embedding-001"),
                    int(getattr(usage, "prompt_token_count", 0) or 0),
                    int(getattr(usage, "total_token_count", 0) or getattr(usage, "prompt_token_count", 0) or 0),
                ))
            prepared.append(KnowledgeChunk(
                tenant=tenant,
                source=source,
                content=content,
                embedding=embedding,
            ))

        with transaction.atomic():
            KnowledgeChunk.objects.filter(source=source, tenant=tenant).delete()
            KnowledgeChunk.objects.bulk_create(prepared, batch_size=100)
            source.status = "ready"
            source.chunks_count = len(prepared)
            source.error_message = None
            source.save(update_fields=["status", "chunks_count", "error_message"])
            if embedding_usage:
                usage_rows = [
                    AIUsage(
                        organization=tenant.organization,
                        tenant=tenant,
                        operation=AIUsage.OP_EMBEDDING,
                        model=model,
                        prompt_tokens=max(0, prompt_tokens),
                        completion_tokens=0,
                        total_tokens=max(0, total_tokens),
                    )
                    for model, prompt_tokens, total_tokens in embedding_usage
                ]
                AIUsage.objects.bulk_create(usage_rows, batch_size=100)
    except Exception as exc:
        source.status = "failed"
        source.error_message = str(exc)[:2000]
        source.save(update_fields=["status", "error_message"])


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return -1.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if not norm_a or not norm_b:
        return -1.0
    return dot / (norm_a * norm_b)


def _terms(text: str):
    # Keep Arabic and Latin words; normalize common Arabic letter variants.
    normalized = (text or "").lower()
    normalized = normalized.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"}))
    return {word for word in re.findall(r"[a-z0-9_]+|[\u0600-\u06ff]{2,}", normalized) if len(word) > 1}


def _lexical_search(tenant_id, query_text: str, top_k: int):
    query_terms = _terms(query_text)
    if not query_terms:
        return []
    candidates = KnowledgeChunk.objects.filter(tenant_id=tenant_id).select_related("source")
    scored = []
    for chunk in candidates.iterator():
        content_terms = _terms(chunk.content)
        if not content_terms:
            continue
        overlap = len(query_terms & content_terms)
        if overlap:
            score = overlap / max(1, len(query_terms))
            scored.append((score, chunk))
    scored.sort(key=lambda item: (item[0], item[1].created_at), reverse=True)
    return [chunk for score, chunk in scored[:top_k] if score >= 0.12]


def search_tenant_knowledge(
    tenant_id,
    query_embedding: List[float] = None,
    top_k: int = 4,
    query_text: str = "",
    min_similarity: float = 0.38,
) -> List[KnowledgeChunk]:
    """Tenant-scoped retrieval with a relevance floor and lexical fallback."""
    top_k = max(1, min(int(top_k), 8))
    semantic_results = []

    if query_embedding:
        if connection.vendor == "postgresql":
            vector_literal = "[" + ",".join(str(float(value)) for value in query_embedding) + "]"
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, 1 - (embedding <=> %s::vector) AS similarity
                    FROM bot_core_knowledgechunk
                    WHERE tenant_id = %s AND embedding IS NOT NULL
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s
                    """,
                    [vector_literal, str(tenant_id), vector_literal, top_k],
                )
                rows = cursor.fetchall()
            relevant_ids = [row[0] for row in rows if row[1] is not None and float(row[1]) >= min_similarity]
            by_id = {
                str(chunk.id): chunk
                for chunk in KnowledgeChunk.objects.filter(id__in=relevant_ids, tenant_id=tenant_id).select_related("source")
            }
            semantic_results = [by_id[str(item_id)] for item_id in relevant_ids if str(item_id) in by_id]
        else:
            candidates = KnowledgeChunk.objects.filter(
                tenant_id=tenant_id, embedding__isnull=False
            ).select_related("source")
            scored = []
            for chunk in candidates.iterator():
                score = _cosine_similarity(query_embedding, chunk.embedding or [])
                if score >= min_similarity:
                    scored.append((score, chunk))
            scored.sort(key=lambda item: item[0], reverse=True)
            semantic_results = [chunk for score, chunk in scored[:top_k]]

    if semantic_results:
        return semantic_results
    return _lexical_search(tenant_id, query_text, top_k)
