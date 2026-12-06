"""Thin Gemini wrapper. Every call is temperature 0 and returns JSON where asked.

The LLM is used for two jobs only:
  1. reading documents (classify + extract fields), and
  2. writing the credit memo narrative from findings the rules already produced.
It never makes the approve/decline decision; app/policy.py does.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .config import settings


class LLMUnavailable(RuntimeError):
    pass


_client = None


def _get_client():
    global _client
    if _client is not None:
        return _client
    try:
        from google import genai
    except ImportError as e:  # pragma: no cover
        raise LLMUnavailable("google-genai not installed") from e
    if settings.use_vertex:
        _client = genai.Client(vertexai=True, project=settings.gcp_project, location=settings.gcp_location)
    elif settings.gemini_api_key:
        _client = genai.Client(api_key=settings.gemini_api_key)
    else:
        raise LLMUnavailable("No GEMINI_API_KEY or Vertex project configured")
    return _client


def _parse_json(text: str) -> Any:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    return json.loads(text)


def generate_json(prompt: str, file_bytes: bytes | None = None, mime_type: str | None = None) -> Any:
    from google.genai import types

    client = _get_client()
    contents: list[Any] = []
    if file_bytes is not None:
        contents.append(types.Part.from_bytes(data=file_bytes, mime_type=mime_type or "application/pdf"))
    contents.append(prompt)
    resp = client.models.generate_content(
        model=settings.gemini_model,
        contents=contents,
        config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json"),
    )
    return _parse_json(resp.text or "{}")


def generate_text(prompt: str) -> str:
    from google.genai import types

    client = _get_client()
    resp = client.models.generate_content(
        model=settings.gemini_model,
        contents=[prompt],
        config=types.GenerateContentConfig(temperature=0.2),
    )
    return resp.text or ""
