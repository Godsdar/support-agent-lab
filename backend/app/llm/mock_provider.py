"""Deterministic offline stand-in for Claude, used by tests and CI.

It speaks the same protocol as ``AnthropicProvider`` and follows a fixed policy:

* turn 1: call ``search_knowledge_base`` with the question (and
  ``calculate_sla_credit`` when the question gives a plan and downtime minutes);
* turn 2: build an *extractive* answer from the best-matching sentences of the
  search results, cite those chunks, and abstain when lexical support is weak;
* as a judge (``JudgeVerdict`` output): grade with key-fact and abstention heuristics.

Numbers produced with this provider measure the pipeline (retrieval, tool
routing, schema validity, citation checks), not the quality of an LLM.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel

from app.llm.base import ProviderEvent, T, TextDelta, TurnResult
from app.schemas import Usage

STOPWORDS = set(
    "a an and are as at be by can do does for from how i if in is it me my of on or our per so that the their there "
    "this to us was we what when where which who why will with you your yours about after before into than then "
    "they them also any all get got has have had should would could much many long".split()
)
_WORD = re.compile(r"[a-z0-9][a-z0-9.%$-]*")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9`|*])|\n+")
_ABSTAIN = re.compile(
    r"(not (in|covered|mentioned|documented|available in)|could(n't| not) find"
    r"|does(n't| not) (say|mention|cover|contain)"
    r"|no information|cannot be answered|can't answer|unable to find|not able to find)",
    re.I,
)
_KEY_FACT = re.compile(
    r"\$?\d[\d,]*(?:\.\d+)?\s?(?:%|gb|tb|minutes?|hours?|days?|months?|seconds?|requests?/min)?", re.I
)
PLANS = ("starter", "team", "business", "enterprise")


def terms(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text.lower()):
        w = w.strip(".-")
        if not w or w in STOPWORDS or len(w) < 2:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def is_abstention(text: str) -> bool:
    return bool(_ABSTAIN.search(text))


def key_facts(text: str) -> list[str]:
    return sorted(
        {m.group(0).strip().lower() for m in _KEY_FACT.finditer(text) if any(c.isdigit() for c in m.group(0))}
    )


class MockProvider:
    name = "mock"

    def __init__(
        self,
        model: str = "mock-extractive-v1",
        chunk_chars: int = 24,
        min_support: float = 0.5,
        min_similarity: float = 0.68,
        max_sentences: int = 3,
    ) -> None:
        self.model = model
        self.chunk_chars = chunk_chars
        self.min_support = min_support
        # Abstention threshold on the best cosine similarity (bge-small-en-v1.5). Picked by
        # inspecting the v1 eval questions, so it is tuned to that set: fine for a CI stand-in,
        # not a claim about real abstention quality.
        self.min_similarity = min_similarity
        self.max_sentences = max_sentences

    # ------------------------------------------------------------- agent turn
    async def stream_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        output_model: type[BaseModel] | None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ProviderEvent]:
        question = _first_user_text(messages)
        results = _tool_results(messages)
        tool_names = {t["name"] for t in tools}
        if not results and "search_knowledge_base" in tool_names:
            content = self._plan_tool_calls(question, tool_names, turn=len(messages))
            yield TurnResult(
                content=content, stop_reason="tool_use", usage=_usage(system, messages, content), model=self.model
            )
            return
        answer = self._compose_answer(question, results)
        text = json.dumps(answer)
        for i in range(0, len(text), self.chunk_chars):
            yield TextDelta(text[i : i + self.chunk_chars])
        content = [{"type": "text", "text": text}]
        yield TurnResult(
            content=content, stop_reason="end_turn", usage=_usage(system, messages, content), model=self.model
        )

    def _plan_tool_calls(self, question: str, tool_names: set[str], turn: int) -> list[dict[str, Any]]:
        calls: list[dict[str, Any]] = [
            {
                "type": "tool_use",
                "id": f"toolu_mock_{turn}_1",
                "name": "search_knowledge_base",
                "input": {"query": question, "top_k": 5},
            }
        ]
        sla = _parse_sla_question(question)
        if sla and "calculate_sla_credit" in tool_names:
            calls.append(
                {"type": "tool_use", "id": f"toolu_mock_{turn}_2", "name": "calculate_sla_credit", "input": sla}
            )
        return calls

    def _compose_answer(self, question: str, results: list[dict[str, Any]]) -> dict[str, Any]:
        hits = [h for r in results if isinstance(r, dict) for h in r.get("results", [])]
        calc = next((r for r in results if isinstance(r, dict) and "credit_percent" in r), None)
        q_terms = terms(question)
        scored: list[tuple[float, str, dict[str, Any]]] = []
        for rank, hit in enumerate(hits[:5]):
            for sentence in _SENTENCE.split(hit["text"]):
                sentence = sentence.strip(" |*-")
                if len(sentence) < 20:
                    continue
                overlap = len(q_terms & terms(sentence)) / max(len(q_terms), 1)
                bonus = 0.05 if any(c.isdigit() for c in sentence) else 0.0
                scored.append((overlap + bonus - 0.02 * rank, sentence, hit))
        scored.sort(key=lambda s: -s[0])
        support = max(
            (
                len(q_terms & terms(h["title"] + " " + h["heading"] + " " + h["text"])) / max(len(q_terms), 1)
                for h in hits[:3]
            ),
            default=0.0,
        )

        similarities = [h["similarity"] for h in hits[:3] if h.get("similarity") is not None]
        supported = max(similarities) >= self.min_similarity if similarities else support >= self.min_support
        if not scored or (not supported and calc is None):
            return {
                "answer": "I could not find this in the Quokka Cloud knowledge base, so I can't answer it reliably.",
                "answerable": False,
                "confidence": "low",
                "citations": [],
                "follow_up_questions": [],
            }
        picked = scored[: self.max_sentences]
        sentences = [s for _, s, _ in picked]
        if calc is not None:
            sentences.insert(0, calc["explanation"])
        citations, seen = [], set()
        for _, sentence, hit in picked:
            if hit["chunk_id"] in seen:
                continue
            seen.add(hit["chunk_id"])
            quote = " ".join(sentence.split()[:30])
            citations.append(
                {"chunk_id": hit["chunk_id"], "doc_id": hit["doc_id"], "section": hit["section"], "quote": quote}
            )
        confidence = "high" if support >= 0.75 else "medium" if supported else "low"
        top = picked[0][2]
        return {
            "answer": " ".join(sentences),
            "answerable": True,
            "confidence": confidence,
            "citations": citations,
            "follow_up_questions": [f"What else should I know about {top['title']}?"],
        }

    # ----------------------------------------------------------- judge calls
    async def parse(
        self, *, system: str, messages: list[dict[str, Any]], output_model: type[T], max_tokens: int | None = None
    ) -> tuple[T, Usage]:
        payload = _tagged_json(_first_user_text(messages), "judge_input")
        if payload is None:
            raise ValueError("MockProvider.parse only supports judge requests with a <judge_input> block")
        verdict = heuristic_verdict(payload)
        return output_model.model_validate(verdict), Usage(input_tokens=len(json.dumps(payload)) // 4, output_tokens=60)


def heuristic_verdict(payload: dict[str, Any]) -> dict[str, Any]:
    """Grade a candidate answer the way the LLM judge is asked to, with simple rules."""
    candidate = str(payload.get("candidate_answer", ""))
    reference = str(payload.get("reference_answer", ""))
    expected_answerable = payload.get("answerable")
    if expected_answerable is None:
        expected_answerable = not is_abstention(reference)
    abstained = payload.get("candidate_answerable") is False or is_abstention(candidate)

    if not expected_answerable:
        ok = abstained
        return {
            "reasoning": "Unanswerable question: the answer must abstain." + ("" if ok else " It answered anyway."),
            "score": 5 if ok else 1,
            "verdict": "pass" if ok else "fail",
            "unsupported_claims": [],
        }
    if abstained:
        return {
            "reasoning": "The knowledge base answers this, but the candidate abstained.",
            "score": 1,
            "verdict": "fail",
            "unsupported_claims": [],
        }
    facts = [f.lower() for f in payload.get("must_include") or []] or key_facts(reference)
    text = candidate.lower()
    found = [f for f in facts if f in text]
    coverage = len(found) / len(facts) if facts else 1.0
    # 5 only when every key fact is present; partial coverage caps at 3 (a fail under the rubric).
    score = 5 if coverage == 1.0 else min(3, 1 + round(4 * coverage))
    missing = sorted(set(facts) - set(found))
    reasoning = f"Key facts present: {len(found)}/{len(facts)}." + (
        f" Missing: {', '.join(missing)}." if missing else ""
    )
    return {
        "reasoning": reasoning,
        "score": score,
        "verdict": "pass" if coverage == 1.0 else "fail",
        "unsupported_claims": [],
    }


# ------------------------------------------------------------------ helpers
def _first_user_text(messages: list[dict[str, Any]]) -> str:
    content = messages[0]["content"]
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if b.get("type") == "text")


def _tool_results(messages: list[dict[str, Any]]) -> list[Any]:
    out: list[Any] = []
    for message in messages:
        if message["role"] != "user" or isinstance(message["content"], str):
            continue
        for block in message["content"]:
            if block.get("type") == "tool_result" and not block.get("is_error"):
                raw = block.get("content")
                if isinstance(raw, list):
                    raw = "".join(b.get("text", "") for b in raw)
                try:
                    out.append(json.loads(raw))
                except (TypeError, json.JSONDecodeError):
                    continue
    return out


def _parse_sla_question(question: str) -> dict[str, Any] | None:
    q = question.lower()
    plan = next((p for p in PLANS if p in q), None)
    minutes = re.search(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b", q)
    if not plan or not minutes or not re.search(r"credit|uptime|sla|compensat", q):
        return None
    days = re.search(r"(28|29|30|31)[- ]day", q)
    return {
        "plan": plan,
        "downtime_minutes": float(minutes.group(1)),
        "days_in_month": int(days.group(1)) if days else 30,
    }


def _tagged_json(text: str, tag: str) -> dict[str, Any] | None:
    match = re.search(rf"<{tag}>\s*(\{{.*\}})\s*</{tag}>", text, re.S)
    return json.loads(match.group(1)) if match else None


def _usage(system: str, messages: list[dict[str, Any]], content: list[dict[str, Any]]) -> Usage:
    # Rough 4-characters-per-token estimate so token accounting has realistic shape.
    return Usage(
        input_tokens=(len(system) + len(json.dumps(messages))) // 4, output_tokens=len(json.dumps(content)) // 4
    )
