"""Tests for the AI layer's plain-Python parts. No API calls are made."""

import pytest

import ai_organize_receipts as ai


def _extraction(total, breakdown, subtotal=0, tax=0, tip=0):
    return {"total": total, "subtotal": subtotal, "tax": tax, "tip": tip,
            "breakdown": [{"category": c, "amount": a, "description": ""} for c, a in breakdown]}


def test_arithmetic_ok_when_breakdown_matches_total():
    ext = _extraction(884.66, [("lodging", 719.49), ("meals", 69.17), ("parking_tolls", 96.00)])
    assert ai.arithmetic_problems(ext) == []


def test_arithmetic_flags_breakdown_that_does_not_add_up():
    problems = ai.arithmetic_problems(_extraction(100.00, [("meals", 90.00)]))
    assert problems and "breakdown" in problems[0]


def test_arithmetic_flags_subtotal_tax_tip_mismatch():
    ext = _extraction(42.76, [("meals", 42.76)], subtotal=31.50, tax=3.26, tip=7.00)
    assert any("subtotal" in p for p in ai.arithmetic_problems(ext))


def test_score_trips_counts_correct_placements():
    key = [{"receipt_id": "R1", "trip": "T1"}, {"receipt_id": "R2", "trip": "T1"},
           {"receipt_id": "R3", "trip": "T2"}, {"receipt_id": "R4", "trip": "local"}]
    grouping = {"trips": [{"receipt_ids": ["R1", "R2"]}, {"receipt_ids": ["R3", "R4"]}],
                "local_receipt_ids": []}
    correct, total, wrong = ai.score_trips(key, grouping)
    assert (correct, total) == (3, 4)
    assert wrong == [("R4", "local", "T2")]


def test_score_trips_reports_missing_receipts():
    key = [{"receipt_id": "R1", "trip": "T1"}]
    correct, total, wrong = ai.score_trips(key, {"trips": [], "local_receipt_ids": []})
    assert correct == 0 and wrong == [("R1", "T1", "missing")]


def _check_strict(schema, path="schema"):
    """Structured outputs need every object to list all its fields as required, with no extras."""
    if schema.get("type") == "object":
        assert schema.get("additionalProperties") is False, path
        assert set(schema["required"]) == set(schema["properties"]), path
        for name, sub in schema["properties"].items():
            _check_strict(sub, f"{path}.{name}")
    if schema.get("type") == "array":
        _check_strict(schema["items"], f"{path}[]")


@pytest.mark.parametrize("schema", [ai.EXTRACT_SCHEMA, ai.GROUP_SCHEMA])
def test_output_schemas_are_strict(schema):
    _check_strict(schema)


def test_category_lists_agree():
    enum = ai.EXTRACT_SCHEMA["properties"]["primary_category"]["enum"]
    import generate_receipts
    assert set(enum) == set(generate_receipts.CATEGORIES)


def test_missing_api_key_gives_a_helpful_message(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ai, "ROOT", tmp_path)            # a folder with no .env file
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        ai.make_client()


def test_env_file_is_read_without_overriding_existing_values(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("# comment\nTEST_ONLY_VALUE='from-file'\nTEST_KEEP=from-file\n")
    monkeypatch.setattr(ai, "ROOT", tmp_path)
    monkeypatch.delenv("TEST_ONLY_VALUE", raising=False)
    monkeypatch.setenv("TEST_KEEP", "already-set")
    ai.load_env_file()
    import os
    assert os.environ["TEST_ONLY_VALUE"] == "from-file"
    assert os.environ["TEST_KEEP"] == "already-set"
