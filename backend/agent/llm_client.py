"""Pluggable LLM client (Gemini / OpenAI) with zero-cost deterministic fallback & INR cost tracking."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx


class LLMClient:
    """Cost-tracked LLM wrapper with automatic deterministic fallback."""

    def __init__(self) -> None:
        self.provider = os.getenv("LLM_PROVIDER", "hybrid").lower()
        self.gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    @property
    def has_live_llm(self) -> bool:
        if self.provider == "deterministic":
            return False
        return bool(self.gemini_key or self.openai_key)

    async def generate_reply(
        self,
        system_prompt: str,
        user_prompt: str,
        fallback_text: str,
    ) -> tuple[str, float, int, int]:
        """Return (reply_text, cost_inr, prompt_tokens, completion_tokens)."""
        if not self.has_live_llm:
            return fallback_text, 0.0, 0, 0

        try:
            if self.gemini_key:
                return await self._call_gemini(system_prompt, user_prompt, fallback_text)
            if self.openai_key:
                return await self._call_openai(system_prompt, user_prompt, fallback_text)
        except Exception:
            return fallback_text, 0.0, 0, 0

        return fallback_text, 0.0, 0, 0

    async def _call_gemini(
        self, system_prompt: str, user_prompt: str, fallback_text: str
    ) -> tuple[str, float, int, int]:
        model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        headers = {"x-goog-api-key": self.gemini_key}
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 180},
        }
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        ) or fallback_text
        usage = data.get("usageMetadata", {})
        pt = int(usage.get("promptTokenCount", 120))
        ct = int(usage.get("candidatesTokenCount", 45))
        cost_inr = round((pt * 0.000008) + (ct * 0.00003), 4)
        return text, cost_inr, pt, ct

    async def _call_openai(
        self, system_prompt: str, user_prompt: str, fallback_text: str
    ) -> tuple[str, float, int, int]:
        url = "https://api.openai.com/v1/chat/completions"
        payload = {
            "model": "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": 180,
        }
        headers = {"Authorization": f"Bearer {self.openai_key}"}
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        text = data["choices"][0]["message"]["content"].strip() or fallback_text
        usage = data.get("usage", {})
        pt = int(usage.get("prompt_tokens", 120))
        ct = int(usage.get("completion_tokens", 45))
        cost_inr = round((pt * 0.000013) + (ct * 0.00005), 4)
        return text, cost_inr, pt, ct

    async def extract_intent(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[dict[str, Any], float, int, int]:
        """Extract structured NDR intent/slots as JSON when deterministic regexes miss."""
        if not self.has_live_llm:
            return {}, 0.0, 0, 0

        raw_text, cost, pt, ct = await self.generate_reply(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            fallback_text="",
        )
        if not raw_text:
            return {}, cost, pt, ct

        m = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if not m:
            return {}, cost, pt, ct
        try:
            parsed = json.loads(m.group(0))
            return (parsed if isinstance(parsed, dict) else {}), cost, pt, ct
        except ValueError:
            return {}, cost, pt, ct
