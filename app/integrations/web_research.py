"""Live web research for the investigator: online presence and adverse media, using
Gemini with Google Search grounding. Every claim must come with a link the credit
manager can open.

Enable with MCM_WEB_RESEARCH=gemini (needs Gemini configured; use EFL's Vertex AI project
for real borrowers). Everything else (PEP, sanctions, director network) still comes from
the regular sources, because screening lists need a licensed provider, not a web search.

NOTE: written against the google-genai SDK but not yet run against the live API from this
build environment. Test it on dummy names in EFL's project before relying on it.
"""
from __future__ import annotations

import json
import re

from ..config import settings

ALLOWED_CATEGORIES = {"fraud", "default", "raid", "regulatory", "dispute", "positive", "other"}

_PRESENCE_PROMPT = """You are helping an Indian NBFC's credit team check a business's public footprint.
Business: "{name}". Address on file: "{address}". State: "{state}".
Search the web. Report ONLY what the sources show. Return JSON only:
{{"website": {{"found": bool, "url": str|null}},
  "maps": {{"found": bool, "category": str|null, "premises": "industrial|commercial|residential|unknown", "address_match": bool|null}},
  "social": [{{"platform": str, "url": str}}],
  "notes": [str]}}"""

_MEDIA_PROMPT = """You are an adverse-media screener for an Indian NBFC.
Subject: "{name}" ({context}). Search news and public records from the last 5 years.
Only include items clearly about THIS subject (same name AND matching city/business). If unsure, leave it out.
Do not include anything about religion, caste, health, family life or political opinions.
Return JSON only: {{"articles": [{{"title": str, "publisher": str, "date": "YYYY-MM-DD", "url": str,
"category": "fraud|default|raid|regulatory|dispute|positive|other", "summary": str}}]}}"""


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    return json.loads(m.group(0)) if m else {}


class GeminiWebResearch:
    name = "Gemini + Google Search"

    def __init__(self):
        from google import genai
        if settings.use_vertex:
            self.client = genai.Client(vertexai=True, project=settings.gcp_project, location=settings.gcp_location)
        else:
            self.client = genai.Client(api_key=settings.gemini_api_key)

    def _ask(self, prompt: str) -> tuple[dict, list[dict]]:
        from google.genai import types
        resp = self.client.models.generate_content(
            model=settings.gemini_model, contents=[prompt],
            config=types.GenerateContentConfig(temperature=0, tools=[types.Tool(google_search=types.GoogleSearch())]),
        )
        sources = []
        try:
            for ch in resp.candidates[0].grounding_metadata.grounding_chunks or []:
                if ch.web:
                    sources.append({"title": ch.web.title, "url": ch.web.uri})
        except (AttributeError, IndexError, TypeError):
            pass
        return _json(resp.text), sources

    def web_presence(self, name, address=None, state=None):
        out, sources = self._ask(_PRESENCE_PROMPT.format(name=name, address=address or "", state=state or ""))
        if not sources:  # no grounding = nothing verified
            return {"status": "unavailable", "reason": "web search returned no sources"}
        out["sources"] = sources
        return out

    def adverse_media(self, name, context=None):
        out, sources = self._ask(_MEDIA_PROMPT.format(name=name, context=context or "business in India"))
        grounded = {s["url"] for s in sources}
        arts = []
        for a in out.get("articles") or []:
            if a.get("category") not in ALLOWED_CATEGORIES:
                a["category"] = "other"
            a["grounded"] = bool(grounded)  # article links come from a grounded answer
            arts.append(a)
        return {"articles": arts, "sources": sources}


class WithWebResearch:
    """Wraps any DataSources and sends web_presence / adverse_media to the web researcher."""

    def __init__(self, base, researcher):
        self._base, self._web = base, researcher
        self.name = f"{base.name} + {researcher.name}"
        self.live = base.live

    def __getattr__(self, item):
        return getattr(self._base, item)

    def web_presence(self, name, address=None, state=None):
        return self._web.web_presence(name, address, state)

    def adverse_media(self, name, context=None):
        return self._web.adverse_media(name, context)
