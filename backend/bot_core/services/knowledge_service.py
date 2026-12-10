import math
from typing import List
import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader
from django.db import connection
from django.conf import settings
from bot_core.models import Tenant, KnowledgeSource, KnowledgeChunk
from bot_core.security import decrypt_secret, validate_public_http_url
from bot_core.services.gemini_service import GeminiClientWrapper


def chunk_text(text: str, chunk_size: int = 800, overlap: int = 150) -> List[str]:
    text = " ".join(text.split())
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start += (chunk_size - overlap)
    return chunks


def extract_text_from_pdf(file_path: str) -> str:
    reader = PdfReader(file_path)
    pages_text = []
    for page in reader.pages:
        t = page.extract_text()
        if t:
            pages_text.append(t)
    return "\n".join(pages_text)


def extract_text_from_url(url: str) -> str:
    clean_url = validate_public_http_url(url)
    headers = {
        "User-Agent": "BotPlatformKnowledgeFetcher/1.0",
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
    }
    try:
        # Redirects are deliberately disabled: every redirect target would need a fresh
        # public-IP validation to prevent SSRF through redirect chains.
        with httpx.Client(timeout=httpx.Timeout(20.0), follow_redirects=False, headers=headers) as client:
            with client.stream("GET", clean_url) as resp:
                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "").lower()
                if not any(kind in content_type for kind in ("text/html", "application/xhtml+xml", "text/plain")):
                    raise ValueError("نوع المحتوى في الرابط غير مدعوم؛ استخدم صفحة ويب أو نصاً عادياً.")
                declared_length = int(resp.headers.get("content-length", "0") or 0)
                if declared_length > settings.MAX_KNOWLEDGE_URL_BYTES:
                    raise ValueError("حجم محتوى الرابط يتجاوز الحد المسموح.")
                chunks = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > settings.MAX_KNOWLEDGE_URL_BYTES:
                        raise ValueError("حجم محتوى الرابط يتجاوز الحد المسموح.")
                    chunks.append(chunk)
                html = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
                soup = BeautifulSoup(html, "html.parser")
                for element in soup(["script", "style", "nav", "footer", "iframe", "form"]):
                    element.decompose()
                return soup.get_text(separator=" ", strip=True)
    except httpx.ConnectError as exc:
        raise ValueError("تعذر الاتصال بالموقع؛ تحقق من الرابط وإمكانية الوصول إليه.") from exc
    except httpx.TimeoutException as exc:
        raise ValueError("انتهت مهلة الاتصال بالموقع.") from exc


def process_knowledge_source(source_id, raw_text: str = None):
    source = KnowledgeSource.objects.filter(id=source_id).first()
    if not source:
        return

    tenant = Tenant.objects.filter(id=source.tenant_id).first()
    if not tenant or not tenant.gemini_api_key_enc:
        source.status = "failed"
        source.error_message = "يجب إدخال مفتاح Gemini API للعميل أولا قبل معالجة مصادر المعرفة."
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

        for c in chunks:
            emb = gemini.embed_text(c)
            KnowledgeChunk.objects.create(
                tenant=tenant,
                source=source,
                content=c,
                embedding=emb
            )

        source.status = "ready"
        source.chunks_count = len(chunks)
        source.error_message = None
        source.save(update_fields=["status", "chunks_count", "error_message"])

    except Exception as e:
        source.status = "failed"
        source.error_message = str(e)
        source.save(update_fields=["status", "error_message"])


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return -1.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return -1.0
    return dot / (norm_a * norm_b)


def search_tenant_knowledge(tenant_id, query_embedding: List[float], top_k: int = 4) -> List[KnowledgeChunk]:
    if connection.vendor == "postgresql":
        vec_literal = "[" + ",".join(str(float(x)) for x in query_embedding) + "]"
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id FROM bot_core_knowledgechunk
                WHERE tenant_id = %s AND embedding IS NOT NULL
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                [str(tenant_id), vec_literal, top_k]
            )
            ids = [row[0] for row in cursor.fetchall()]
        chunks_map = {str(c.id): c for c in KnowledgeChunk.objects.filter(id__in=ids, tenant_id=tenant_id)}
        return [chunks_map[str(i)] for i in ids if str(i) in chunks_map]

    candidates = list(KnowledgeChunk.objects.filter(tenant_id=tenant_id))
    scored = sorted(
        candidates,
        key=lambda c: _cosine_similarity(query_embedding, c.embedding or []),
        reverse=True
    )
    return scored[:top_k]
