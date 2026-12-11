from typing import List

from google import genai
from google.genai import types


def normalize_model_name(model_name: str) -> str:
    name = (model_name or "").strip()
    if name.startswith("models/"):
        name = name.split("/", 1)[1]
    return name or "gemini-2.5-flash"


class GeminiClientWrapper:
    """Small wrapper around Gemini with explicit failures (never fake embeddings)."""

    FALLBACK_CHAT_MODELS = ["gemini-2.5-flash"]
    EMBEDDING_MODELS = ["gemini-embedding-001", "text-embedding-004"]

    def __init__(self, api_key: str, model_name: str = "gemini-2.5-flash"):
        if not api_key:
            raise ValueError("Gemini API key is required.")
        self.client = genai.Client(api_key=api_key)
        self.model_name = normalize_model_name(model_name)
        self.last_response = None
        self.last_embedding_response = None
        self.last_embedding_model = None

    def embed_text(self, text: str) -> List[float]:
        text = (text or "").strip()
        if not text:
            raise ValueError("لا يمكن إنشاء تضمين لنص فارغ.")
        errors = []
        for emb_model in self.EMBEDDING_MODELS:
            try:
                result = self.client.models.embed_content(
                    model=emb_model,
                    contents=text,
                    config=types.EmbedContentConfig(output_dimensionality=768),
                )
                if result.embeddings and result.embeddings[0].values:
                    values = list(result.embeddings[0].values)
                    if len(values) != 768:
                        raise ValueError("Embedding dimension mismatch.")
                    self.last_embedding_response = result
                    self.last_embedding_model = emb_model
                    return values
                errors.append(f"{emb_model}: empty embedding")
            except Exception as exc:
                errors.append(f"{emb_model}: {exc}")
                err_str = str(exc).upper()
                if "404" not in err_str and "NOT_FOUND" not in err_str:
                    # Try the next supported model; never return a synthetic vector.
                    continue
        raise RuntimeError(
            "تعذر إنشاء التضمين من Gemini. لم يتم استخدام تضمين اصطناعي حتى لا تختلط "
            "مساحات المتجهات. تحقق من المفتاح وتوفر نموذج Embeddings. "
            + " | ".join(errors[-2:])
        )

    def generate_chat_response(
        self,
        system_instruction: str,
        user_message: str,
        history: List[dict],
        tools: list = None,
    ):
        contents = []
        for msg in history[-12:]:
            role = msg.get("role")
            content = str(msg.get("content") or "").strip()
            if role not in ("user", "assistant") or not content:
                continue
            contents.append(
                types.Content(
                    role="user" if role == "user" else "model",
                    parts=[types.Part.from_text(text=content[:6000])],
                )
            )
        contents.append(
            types.Content(role="user", parts=[types.Part.from_text(text=(user_message or "")[:6000])])
        )

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.2,
            tools=tools if tools else None,
        )

        candidates = []
        for model in [self.model_name] + self.FALLBACK_CHAT_MODELS:
            if model and model not in candidates:
                candidates.append(model)

        last_error = None
        for model in candidates:
            try:
                response = self.client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
                self.model_name = model
                self.last_response = response
                return response
            except Exception as exc:
                last_error = exc
                err_str = str(exc).upper()
                if "404" in err_str or "NOT_FOUND" in err_str:
                    continue
                raise
        raise last_error or RuntimeError("تعذر الاتصال بنموذج Gemini.")
