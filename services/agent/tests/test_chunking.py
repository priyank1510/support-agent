from __future__ import annotations

from pathlib import Path

from app.rag.chunking import chunk_document, load_corpus, parse_front_matter

CORPUS = Path(__file__).resolve().parents[1] / "data" / "policies"


def test_front_matter_is_parsed() -> None:
    doc = parse_front_matter(
        "---\nid: demo\ntitle: Demo Doc\ntiers: [pro, enterprise]\n---\n# Demo Doc\nBody.",
        "fallback",
        "demo.md",
    )
    assert doc.doc_id == "demo"
    assert doc.title == "Demo Doc"
    assert doc.tier_scope == ["pro", "enterprise"]


def test_every_chunk_carries_its_heading_path() -> None:
    chunks = load_corpus(CORPUS)
    assert chunks, "corpus should not be empty"
    for chunk in chunks:
        first_line = chunk.text.splitlines()[0]
        assert first_line.startswith("# ")
        assert chunk.title in first_line
        # The document title must not be repeated inside its own heading path.
        assert first_line.count(chunk.title) == 1


def test_chunks_respect_the_token_budget() -> None:
    chunks = load_corpus(CORPUS, target_tokens=220, overlap_tokens=40)
    # Allow headroom for the heading prefix and carried overlap.
    assert max(c.token_estimate for c in chunks) < 220 * 2


def test_tier_scope_propagates_to_chunks() -> None:
    chunks = load_corpus(CORPUS)
    enterprise = [c for c in chunks if c.doc_id == "enterprise-playbook"]
    assert enterprise
    assert all(c.tier_scope == ["enterprise"] for c in enterprise)


def test_long_section_is_split_with_overlap() -> None:
    body = "# Big\n\n" + "\n\n".join(
        f"Paragraph {i} with enough words to occupy a measurable amount of budget."
        for i in range(40)
    )
    doc = parse_front_matter(body, "big", "big.md")
    chunks = chunk_document(doc, target_tokens=80, overlap_tokens=20)
    assert len(chunks) > 1
    # Consecutive chunks should share some trailing/leading text (the overlap).
    assert any(
        chunks[i].text.split("\n")[-1][:20] in chunks[i + 1].text
        for i in range(len(chunks) - 1)
    )


def test_chunk_ids_are_stable_and_unique() -> None:
    first = {c.id for c in load_corpus(CORPUS)}
    second = {c.id for c in load_corpus(CORPUS)}
    assert first == second
    assert len(first) == len(load_corpus(CORPUS))
