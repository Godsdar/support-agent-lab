"""Unit tests: chunking, SLA arithmetic, retrieval metrics, JWT, dataset integrity."""

from __future__ import annotations

import json
import time
from pathlib import Path

import jwt
import pytest
from fastapi import HTTPException

from app.agent.sla import calculate_sla_credit
from app.auth import create_access_token, decode_token, hash_password, verify_password
from app.config import get_settings
from app.ingest.markdown import chunk_document, load_corpus, parse_document, slugify
from evals import metrics

KB = get_settings().kb_dir
DATASET = Path(__file__).resolve().parents[1] / "evals" / "datasets" / "kb-qa" / "v1.jsonl"


# ------------------------------------------------------------------ chunking
def test_slugify_matches_eval_anchor_convention() -> None:
    assert slugify("Handling 429 Responses") == "handling-429-responses"
    assert slugify("  SSO: SAML 2.0 / OIDC ") == "sso-saml-2-0-oidc"


def test_parse_document_reads_front_matter_and_sections() -> None:
    doc = parse_document("---\ndoc_id: d\ntitle: T\ncategory: api\n---\n# T\n\nIntro.\n\n## One\nA.\n\n## Two\nB.\n")
    assert (doc.doc_id, doc.title, doc.category, doc.intro) == ("d", "T", "api", "Intro.")
    assert [s.anchor for s in doc.sections] == ["one", "two"]


def test_duplicate_section_anchor_is_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        parse_document("---\ndoc_id: d\n---\n## Same\nA\n## Same\nB\n")


def test_long_sections_split_on_paragraphs_with_overlap() -> None:
    paragraphs = [" ".join([f"w{i}"] * 60) for i in range(5)]
    doc = parse_document("---\ndoc_id: d\ntitle: T\n---\n## Long\n" + "\n\n".join(paragraphs))
    chunks = chunk_document(doc, max_words=130)
    # 60-word paragraphs, 130-word windows: each window holds the previous paragraph plus one new one
    assert [c.chunk_id for c in chunks] == ["d#long:1", "d#long:2", "d#long:3", "d#long:4"]
    assert all(max(len(c.content.split()), 120) <= 130 for c in chunks)
    assert {p for c in chunks for p in c.content.split("\n\n")} == set(paragraphs)
    # each window after the first repeats the previous window's last paragraph
    assert chunks[1].content.startswith(chunks[0].content.split("\n\n")[-1])


def test_corpus_has_unique_chunk_ids_and_twenty_documents() -> None:
    docs = load_corpus(KB)
    chunk_ids = [c.chunk_id for d in docs for c in chunk_document(d)]
    assert len(docs) == 20
    assert len(chunk_ids) == len(set(chunk_ids))


# ----------------------------------------------------------------------- SLA
@pytest.mark.parametrize(
    ("plan", "minutes", "days", "uptime", "credit"),
    [
        ("business", 90, 30, 99.7917, 10),  # worked example in the handbook
        ("team", 500, 31, 98.8799, 25),
        ("enterprise", 30, 30, 99.9306, 10),
        ("business", 43.2, 30, 99.9, 0),  # exactly at the commitment: no credit
        ("enterprise", 43200, 30, 0.0, 50),  # full outage: capped at 50%
        ("starter", 600, 30, 98.6111, 0),  # no SLA on Starter
    ],
)
def test_sla_credit_schedule(plan: str, minutes: float, days: int, uptime: float, credit: int) -> None:
    result = calculate_sla_credit(plan, minutes, days)  # type: ignore[arg-type]
    assert result.uptime_percent == pytest.approx(uptime, abs=1e-3)
    assert result.credit_percent == credit


def test_sla_credit_dollar_amount_and_validation() -> None:
    assert calculate_sla_credit("business", 90, 30, monthly_fee_usd=399).credit_usd == 39.9
    with pytest.raises(ValueError):
        calculate_sla_credit("team", -1, 30)
    with pytest.raises(ValueError):
        calculate_sla_credit("team", 10, 27)
    with pytest.raises(ValueError):
        calculate_sla_credit("team", 50000, 30)


# ------------------------------------------------------------------- metrics
def test_retrieval_metrics() -> None:
    retrieved = metrics.to_units(["a#x:1", "a#x:2", "b#y", "c#z"])
    assert retrieved == ["a#x", "b#y", "c#z"]
    relevant = {"b#y", "d#w"}
    assert metrics.recall_at_k(retrieved, relevant, 3) == 0.5
    assert metrics.reciprocal_rank(retrieved, relevant) == 0.5
    assert metrics.hit_at_k(retrieved, relevant, 1) == 0.0
    assert 0 < metrics.ndcg_at_k(retrieved, relevant, 3) < 1
    assert metrics.ndcg_at_k(["b#y", "d#w"], relevant, 3) == pytest.approx(1.0)


def test_cohen_kappa() -> None:
    assert metrics.cohen_kappa(["pass", "fail"] * 5, ["pass", "fail"] * 5) == 1.0
    assert metrics.cohen_kappa(["pass", "pass", "fail", "fail"], ["pass", "fail", "pass", "fail"]) == 0.0
    assert metrics.percentile([1, 2, 3, 4, 100], 95) == 100


# ----------------------------------------------------------------------- JWT
def test_token_round_trip_and_password_hashing() -> None:
    token, ttl = create_access_token("demo@quokka.example", "user")
    principal = decode_token(token)
    assert (principal.email, principal.role, ttl) == ("demo@quokka.example", "user", 3600)
    hashed = hash_password("s3cret")
    assert verify_password("s3cret", hashed) and not verify_password("wrong", hashed)


@pytest.mark.parametrize("tamper", ["expired", "audience", "alg_none", "signature", "role"])
def test_invalid_tokens_are_rejected(tamper: str) -> None:
    s = get_settings()
    now = int(time.time())
    claims = {
        "sub": "x@quokka.example",
        "role": "admin",
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "iat": now,
        "exp": now + 60,
    }
    key = s.jwt_secret.get_secret_value()
    if tamper == "expired":
        claims.update(iat=now - 120, exp=now - 60)
    if tamper == "audience":
        claims["aud"] = "someone-else"
    if tamper == "role":
        claims["role"] = "superuser"
    token = jwt.encode(claims, key, algorithm="HS256")
    if tamper == "alg_none":
        token = jwt.encode(claims, None, algorithm="none")
    if tamper == "signature":
        token = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    with pytest.raises(HTTPException) as err:
        decode_token(token)
    assert err.value.status_code == 401


# ------------------------------------------------------------------- dataset
def test_eval_dataset_labels_point_at_real_sections() -> None:
    sections = {}
    for doc in load_corpus(KB):
        for s in doc.sections:
            sections[f"{doc.doc_id}#{s.anchor}"] = s.text.lower()
    cases = [json.loads(line) for line in DATASET.read_text().splitlines()]
    assert len(cases) == 30
    for case in cases:
        assert case["answerable"] == bool(case["relevant"]), case["id"]
        for anchor in case["relevant"]:
            assert anchor in sections, (case["id"], anchor)
        if case["answerable"] and "calculation" not in case["tags"]:
            blob = " ".join(sections[a] for a in case["relevant"])
            for fact in case["must_include"]:
                assert fact.lower() in blob, (case["id"], fact)
