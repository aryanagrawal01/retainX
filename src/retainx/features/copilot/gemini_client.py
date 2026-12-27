"""Thin Gemini API client for the Copilot (FR-COP). Two narrow jobs only:

1. ``classify_intent`` — when the deterministic keyword matcher in
   ``intents.py`` can't match a naturally-phrased question, ask Gemini to
   pick the closest of the *existing* supported intents (or none).
2. ``phrase_answer`` — turn already-fetched, already-grounded facts into a
   natural-language sentence. Gemini is given the facts as the only source
   of truth and told never to add numbers that aren't present.

No business data ever reaches Gemini except what the caller explicitly
passes in ``facts`` — this module does no fetching itself (FR-COP-01:
answers stay grounded in RetainX's own computations). Every call is
best-effort: any failure (missing key, network error, bad response) raises
``GeminiUnavailableError`` so the caller can fall back to the existing
deterministic behavior rather than breaking the feature.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_TIMEOUT_SECONDS = 12


class GeminiUnavailableError(Exception):
    """Gemini could not be reached or returned an unusable response."""


class GeminiClient:
    def __init__(self, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    def _generate(self, prompt: str) -> str:
        url = f"{_API_BASE}/{self._model}:generateContent?key={self._api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            # maxOutputTokens must cover this model's internal "thinking"
            # tokens as well as the visible answer, or the response gets
            # silently cut off mid-sentence with no error.
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048},
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
                body = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError) as exc:
            raise GeminiUnavailableError(f"Gemini request failed: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise GeminiUnavailableError("Gemini returned a non-JSON response") from exc

        try:
            candidate = body["candidates"][0]
            text: str = candidate["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiUnavailableError(
                f"Gemini response had no usable candidate: {body}"
            ) from exc
        if candidate.get("finishReason") == "MAX_TOKENS":
            raise GeminiUnavailableError("Gemini response was truncated (MAX_TOKENS)")
        return text.strip()

    def classify_intent(self, question: str, options: list[tuple[str, str]]) -> str | None:
        """Ask Gemini to pick the closest matching intent slug for
        ``question`` from ``options`` (a list of ``(slug, description)``
        pairs), or ``None`` if nothing fits. Never invents a new slug —
        the caller only trusts a slug that's actually in ``options``."""
        listing = "\n".join(f"- {slug}: {description}" for slug, description in options)
        prompt = (
            "You are a strict intent classifier for a customer-retention "
            "analytics tool. Given the user's question and this fixed list "
            "of supported intents, reply with ONLY the exact intent slug "
            "that best matches, or the single word NONE if nothing matches. "
            "Do not explain, do not add punctuation.\n\n"
            f"Supported intents:\n{listing}\n\n"
            f"Question: {question}\n\nIntent slug:"
        )
        text = self._generate(prompt).strip().strip('"').strip("'")
        valid_slugs = {slug for slug, _ in options}
        return text if text in valid_slugs else None

    def phrase_answer(self, question: str, facts: str) -> str:
        """Turn ``facts`` (a plain-text rendering of already-fetched,
        already-grounded data) into a natural-language answer to
        ``question``. Instructed to use only the given facts."""
        prompt = (
            "You are RetainX's AI Business Copilot, a customer-retention "
            "analytics assistant. Answer the user's question in 2-4 "
            "sentences using ONLY the facts provided below. Do not invent, "
            "estimate, or round any number that isn't already in the "
            "facts. If the facts don't fully answer the question, say what "
            "they do show and stop there.\n\n"
            f"Facts:\n{facts}\n\n"
            f"Question: {question}\n\nAnswer:"
        )
        return self._generate(prompt)
