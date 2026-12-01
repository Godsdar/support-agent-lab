"""LLM-as-judge grader.

The judge sees the question, the gold reference answer, the key facts a correct
answer must contain, the candidate answer, and the text of the chunks the
candidate cited. It returns a structured verdict (Pydantic-validated). Its own
reliability is measured against human labels in ``judge-calibration``.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.llm.base import LLMProvider
from app.schemas import Usage

JUDGE_SYSTEM = """\
You grade answers produced by a customer-support assistant for Quokka Cloud (a fictional cloud provider). \
You compare a candidate answer with a gold reference answer written by a human who read the handbook.

Grade strictly:
- pass only if the candidate states every key fact correctly (numbers, plans, durations, codes) and \
contains no claim that contradicts the reference or the cited sources;
- extra correct detail is fine; different wording is fine;
- if the reference says the handbook does not cover the question, pass only if the candidate also declines \
to answer instead of inventing facts;
- if the reference contains an answer, a candidate that declines to answer fails;
- list every candidate claim that the reference and cited sources do not support in unsupported_claims.

Score 1-5: 5 fully correct and supported, 4 correct with minor omissions of non-key detail, 3 partially \
correct, 2 mostly wrong, 1 wrong or unsupported. verdict is pass for 4-5 and fail otherwise.\
"""


class JudgeVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reasoning: str = Field(description="2-4 sentences comparing the candidate with the reference")
    score: int = Field(ge=1, le=5, description="1-5 as defined in the rubric")
    verdict: Literal["pass", "fail"] = Field(description="pass for score 4-5, else fail")
    unsupported_claims: list[str] = Field(description="candidate claims not supported by reference or sources")


def build_judge_input(
    *,
    question: str,
    reference_answer: str,
    candidate_answer: str,
    must_include: list[str] | None = None,
    answerable: bool | None = None,
    candidate_answerable: bool | None = None,
    cited_sources: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "question": question,
        "reference_answer": reference_answer,
        "key_facts": must_include or [],
        "candidate_answer": candidate_answer,
        "cited_sources": cited_sources or [],
    }
    # Machine-readable hints, used by the offline heuristic judge; harmless for an LLM.
    if must_include is not None:
        payload["must_include"] = must_include
    if answerable is not None:
        payload["answerable"] = answerable
    if candidate_answerable is not None:
        payload["candidate_answerable"] = candidate_answerable
    return payload


async def judge(provider: LLMProvider, payload: dict[str, Any]) -> tuple[JudgeVerdict, Usage]:
    content = (
        "Grade the candidate answer. All inputs are in the JSON below.\n"
        f"<judge_input>\n{json.dumps(payload, indent=2)}\n</judge_input>"
    )
    verdict, usage = await provider.parse(
        system=JUDGE_SYSTEM, messages=[{"role": "user", "content": content}], output_model=JudgeVerdict, max_tokens=4000
    )
    # Keep the verdict consistent with the rubric even if the model mislabels it.
    expected = "pass" if verdict.score >= 4 else "fail"
    if verdict.verdict != expected:
        verdict = verdict.model_copy(update={"verdict": expected})
    return verdict, usage
