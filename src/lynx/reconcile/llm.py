"""Ranking of ambiguous candidates by a language model.

The model sees the entity (names, years, places, coordinates, context) and the plausible
Wikidata candidates, and answers with JSON: the chosen QID or "nessuno", a confidence and a short
reason. Its choice is never approved automatically: it becomes a *proposed* registry entry.

Providers:

- ``ollama``: a local model through Ollama (https://ollama.com), POST {url}/api/chat;
- ``openai``: any OpenAI-compatible chat API (OpenAI, Mistral, vLLM, LM Studio, ...),
  POST {url}/chat/completions, key in the environment variable named by ``api_key_env``;
- ``none``: no model; ambiguous entities only go to the review CSV.

Answers are cached by model and prompt, so a re-run asks nothing new.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from lynx.reconcile.model import PERSON, Candidate, Entity

LOGGER = logging.getLogger(__name__)
PROVIDERS = ("ollama", "openai", "none")

SYSTEM = (
    "Sei un esperto di authority control per i beni culturali. Devi stabilire se una entità di un "
    "catalogo corrisponde a uno degli elementi Wikidata proposti. Scegli un elemento solo se i dati "
    "sono coerenti (nome, date, luoghi, tipo); in caso di dubbio rispondi \"nessuno\". "
    "Per un luogo scegli l'entità geografica o amministrativa principale (paese, regione, comune, città, "
    "sito archeologico) e non frazioni, circoscrizioni elettorali, stazioni, scuole, lingue, squadre o "
    "navi; il \"tipo\" del catalogo (per esempio luogo di ritrovamento) indica il ruolo del luogo nel "
    "catalogo, non una classe Wikidata. "
    "Rispondi solo con JSON: {\"scelta\": \"Q...\" oppure \"nessuno\", \"confidenza\": numero tra 0 e 1, "
    "\"motivo\": \"una frase in italiano\"}."
)


@dataclass
class LlmSettings:
    provider: str = "ollama"
    model: str = "qwen2.5:7b-instruct"
    url: str = "http://localhost:11434"
    api_key_env: str = ""
    timeout: int = 120


@dataclass
class Ranking:
    qid: str                 # "" when the model chose none
    confidence: float
    reason: str


def build_prompt(entity: Entity, candidates: list[Candidate]) -> str:
    what = "Persona" if entity.kind == PERSON else "Luogo"
    lines = [f"{what} del catalogo: {entity.summary()}", "", "Candidati Wikidata:"]
    lines += [f"- {candidate.summary()}" for candidate in candidates]
    return "\n".join(lines)


def parse_answer(text: str, candidates: list[Candidate]) -> Ranking:
    """The model's JSON answer; anything unexpected (unknown QID, broken JSON) counts as none."""

    match = re.search(r"\{.*\}", text or "", re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    choice = str(data.get("scelta", "")).strip()
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidenza", 0))))
    except (TypeError, ValueError):
        confidence = 0.0
    reason = str(data.get("motivo", "")).strip()
    if choice not in {c.qid for c in candidates}:
        if choice and choice.lower() != "nessuno":
            reason = f"risposta non valida ({choice!r}); {reason}".strip("; ")
        return Ranking("", confidence if choice.lower() == "nessuno" else 0.0, reason)
    return Ranking(choice, confidence, reason)


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int) -> Any:
    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class LlmRanker:
    def __init__(self, settings: LlmSettings, cache_path: Path | None = None,
                 poster: Callable[[str, dict[str, Any], dict[str, str], int], Any] = post_json):
        if settings.provider not in PROVIDERS:
            raise ValueError(f"llm provider must be one of {', '.join(PROVIDERS)}")
        self.settings = settings
        self.cache_path = cache_path
        self.poster = poster
        self.cache: dict[str, str] = {}
        self.calls = 0
        self.failed = 0
        if cache_path is not None and cache_path.is_file():
            try:
                self.cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                LOGGER.warning("Ignoring unreadable cache %s", cache_path)

    @property
    def enabled(self) -> bool:
        return self.settings.provider != "none"

    def _ask(self, prompt: str) -> str:
        s = self.settings
        messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
        if s.provider == "ollama":
            data = self.poster(s.url.rstrip("/") + "/api/chat",
                               {"model": s.model, "messages": messages, "stream": False, "format": "json",
                                "options": {"temperature": 0}}, {}, s.timeout)
            return (data or {}).get("message", {}).get("content", "")
        key = os.environ.get(s.api_key_env, "") if s.api_key_env else ""
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        data = self.poster(s.url.rstrip("/") + "/chat/completions",
                           {"model": s.model, "messages": messages, "temperature": 0,
                            "response_format": {"type": "json_object"}}, headers, s.timeout)
        return (data or {}).get("choices", [{}])[0].get("message", {}).get("content", "")

    def rank(self, entity: Entity, candidates: list[Candidate]) -> Ranking | None:
        """The model's choice, or None when there is no model or the call failed."""

        if not self.enabled or not candidates:
            return None
        prompt = build_prompt(entity, candidates)
        key = hashlib.sha256(f"{self.settings.model}\n{SYSTEM}\n{prompt}".encode("utf-8")).hexdigest()
        if key not in self.cache:
            try:
                self.cache[key] = self._ask(prompt)
                self.calls += 1
            except (OSError, ValueError, KeyError, IndexError) as exc:
                self.failed += 1
                LOGGER.warning("Language model call failed for %s: %s", entity.uri, exc)
                return None
        return parse_answer(self.cache[key], candidates)

    def save(self) -> None:
        if self.cache_path is not None and self.cache:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
