import hashlib
import math
from typing import List
from google import genai
from google.genai import types


def normalize_model_name(model_name: str) -> str:
    name = (model_name or "").strip()
    if name.startswith("models/"):
        name = name.split("/", 1)[1]
    name = name.replace(".-", "-")
    return name or "gemini-2.5-flash"


def _local_fallback_embedding(text: str, dim: int = 768) -> List[float]:
    vec = [0.0] * dim
    words = [w.strip() for w in (text or "").split() if w.strip()]
    if not words:
        return vec
    for w in words:
        digest = hashlib.sha256(w.encode("utf-8")).digest()
        for i in range(0, len(digest) - 1, 2):
            idx = ((digest[i] << 8) + digest[i + 1]) % dim
            sign = 1.0 if (digest[i] % 2 == 0) else -1.0
            vec[idx] += sign
    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0:
        vec = [x / norm for x in vec]
    return vec


class GeminiClientWrapper:
    FALLBACK_CHAT_MODELS = [
        "gemini-2.5-flash",

    ]
    EMBEDDING_MODELS = [
        "gemini-embedding-001",
        "text-embedding-004",
    ]

    def __init__(self, api_key: str, model_name: str = "gemini-2.5-flash"):
        self.client = genai.Client(api_key=api_key)
        self.model_name = normalize_model_name(model_name)

    def embed_text(self, text: str) -> List[float]:
        for emb_model in self.EMBEDDING_MODELS:
            try:
                result = self.client.models.embed_content(
                    model=emb_model,
                    contents=text,
                    config=types.EmbedContentConfig(output_dimensionality=768),
                )
                if result.embeddings and result.embeddings[0].values:
                    return list(result.embeddings[0].values)
            except Exception as exc:
                err_str = str(exc)
                if "404" in err_str or "NOT_FOUND" in err_str:
                    continue
                break
        return _local_fallback_embedding(text)

    def generate_chat_response(
        self,
        system_instruction: str,
        user_message: str,
        history: List[dict],
        tools: list = None
    ):
        contents = []
        for msg in history[-10:]:
            role = "user" if msg["role"] == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["content"])]))
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_message)]))

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.3,
            tools=tools if tools else None,
        )

        candidates = []
        for m in [self.model_name] + self.FALLBACK_CHAT_MODELS:
            if m and m not in candidates:
                candidates.append(m)

        last_err = None
        for m in candidates:
            try:
                res = self.client.models.generate_content(
                    model=m,
                    contents=contents,
                    config=config,
                )
                self.model_name = m
                return res
            except Exception as exc:
                last_err = exc
                err_str = str(exc)
                if "404" in err_str or "NOT_FOUND" in err_str:
                    continue
                raise

        raise last_err
