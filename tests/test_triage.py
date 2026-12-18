"""Acceptance tests for the R19–R23 ticket triage bonus."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from copilot.triage import TicketTriage, apply_priority_rules, triage_message
from tests.fakes import FakeChatModel


SAFETY_WORDS = (
    "fire",
    "smoke",
    "spark",
    "sparks",
    "shock",
    "burn",
    "burnt",
    "poison",
    "poisoning",
    "vomit",
    "vomiting",
    "sick",
    "hospital",
    "aag",
    "dhuan",
    "dhuaan",
    "bimar",
    "bimaar",
    "ulti",
)
LEGAL_WORDS = (
    "lawyer",
    "wakeel",
    "court",
    "police",
    "legal",
    "viral",
    "social media",
    "facebook",
    "tiktok",
)


def _triage(**overrides: Any) -> TicketTriage:
    values: dict[str, Any] = {
        "category": "complaint",
        "priority": "normal",
        "language": "english",
        "order_id": None,
        "summary": "Customer needs help.",
        "needs_human": False,
    }
    values.update(overrides)
    return TicketTriage(**values)


def test_R19a_ticket_triage_has_exact_fields_and_allowed_values() -> None:
    assert set(TicketTriage.model_fields) == {
        "category",
        "priority",
        "language",
        "order_id",
        "summary",
        "needs_human",
    }
    assert TicketTriage.model_fields["order_id"].default is None

    with pytest.raises(ValidationError):
        _triage(category="sales")
    with pytest.raises(ValidationError):
        _triage(priority="medium")
    with pytest.raises(ValidationError):
        _triage(language="spanish")
    with pytest.raises(ValidationError):
        TicketTriage(
            category="complaint",
            priority="normal",
            language="english",
            summary="Help.",
            needs_human=False,
            extra="not allowed",
        )


def test_R19b_triage_message_calls_structured_output_once_then_rules() -> None:
    message = "Blender wala order QB-1008 kaam nahi kar raha"
    model = FakeChatModel(
        responses=[],
        structured_responses=[
            {
                "category": "refund",
                "priority": "normal",
                "language": "roman_urdu",
                "order_id": None,
                "summary": "Blender not working",
                "needs_human": False,
            }
        ],
    )

    result = triage_message(message, model)

    assert isinstance(result, TicketTriage)
    assert result.order_id == "QB-1008"
    assert len(model.structured_schemas) == 1
    assert model.structured_schemas[0] is TicketTriage
    assert model.structured_inputs == [message]


def test_R19c_cli_triage_uses_configured_model_and_prints_result(
    monkeypatch: Any,
    capsys: Any,
) -> None:
    import importlib

    cli = importlib.import_module("copilot.cli")
    model = FakeChatModel(
        responses=[],
        structured_responses=[
            {
                "category": "product_question",
                "priority": "low",
                "language": "roman_urdu",
                "order_id": None,
                "summary": "Asks about basmati rice",
                "needs_human": False,
            }
        ],
    )
    requested: list[str] = []
    monkeypatch.setattr(cli.config, "get_model", lambda: requested.append("get_model") or model)

    cli.main(["triage", "Basmati rice hai? order QB 1017"])

    output = json.loads(capsys.readouterr().out)
    assert requested == ["get_model"]
    assert output["category"] == "product_question"
    assert output["order_id"] == "QB-1017"


def test_R20a_ai_order_id_is_normalized() -> None:
    result = apply_priority_rules(_triage(order_id="qb 1001"), "No ID here.")

    assert result.order_id == "QB-1001"


def test_R20b_missing_ai_order_id_falls_back_to_message() -> None:
    result = apply_priority_rules(
        _triage(order_id=None),
        "Mera order QB 1017 abhi tak nahi aaya, 3 ghante ho gaye",
    )

    assert result.order_id == "QB-1017"


def test_R20c_no_order_id_stays_none() -> None:
    assert apply_priority_rules(_triage(order_id=None), "Please help.").order_id is None
    assert apply_priority_rules(_triage(order_id="not-an-id"), "Please help.").order_id is None


def test_R21a_safety_words_are_urgent_and_need_human() -> None:
    for word in SAFETY_WORDS:
        result = apply_priority_rules(
            _triage(priority="normal", needs_human=False),
            f"The customer reported {word.upper()} at home.",
        )
        assert result.priority == "urgent", word
        assert result.needs_human is True, word


def test_R21b_shocked_does_not_match_shock() -> None:
    result = apply_priority_rules(
        _triage(priority="normal", needs_human=False),
        "The customer was shocked by the price.",
    )

    assert result.priority == "normal"
    assert result.needs_human is False


def test_R22a_legal_words_are_at_least_high_and_need_human() -> None:
    for word in LEGAL_WORDS:
        result = apply_priority_rules(
            _triage(priority="normal", needs_human=False),
            f"The customer mentioned {word.title()} in the message.",
        )
        assert result.priority == "high", word
        assert result.needs_human is True, word

    high = apply_priority_rules(_triage(priority="high"), "I will speak to my lawyer.")
    assert high.priority == "high"


def test_R22b_legal_words_do_not_downgrade_urgent() -> None:
    result = apply_priority_rules(_triage(priority="urgent"), "There was smoke and I called the police.")

    assert result.priority == "urgent"
    assert result.needs_human is True


def test_R23a_summary_is_one_line_and_capped_at_120() -> None:
    result = apply_priority_rules(
        _triage(summary="first line\nsecond line   " + ("x" * 150)),
        "Please help.",
    )

    assert "\n" not in result.summary
    assert len(result.summary) <= 120
    assert result.summary.startswith("first line second line")


def test_R19d_invalid_structured_output_falls_back_safely() -> None:
    message = "QB-1001 milk was damaged, please help"
    model = FakeChatModel(
        responses=[],
        structured_responses=[
            {
                "category": "sales",
                "priority": "medium",
                "language": "spanish",
                "summary": "bad output",
                "needs_human": False,
            }
        ],
    )

    result = triage_message(message, model)

    assert result.category == "other"
    assert result.language == "mixed"
    assert result.needs_human is True
    assert result.order_id == "QB-1001"
    assert len(model.structured_schemas) == 1
    assert len(model.structured_inputs) == 1


def test_R19e_none_output_falls_back_without_network_or_second_call() -> None:
    model = FakeChatModel(responses=[], structured_responses=[None])

    result = triage_message("Please help", model)

    assert result.category == "other"
    assert result.needs_human is True
    assert result.summary == "Please help"
    assert len(model.structured_schemas) == 1


def test_R19g_triage_masks_pii_before_the_structured_model_call() -> None:
    message = "Call 0300-1234567 about order QB-1001"
    model = FakeChatModel(
        responses=[],
        structured_responses=[
            {
                "category": "refund",
                "priority": "normal",
                "language": "english",
                "order_id": "QB-1001",
                "summary": "Customer called about a refund",
                "needs_human": False,
            }
        ],
    )

    result = triage_message(message, model)

    assert model.structured_inputs == ["Call [PHONE] about order QB-1001"]
    assert result.order_id == "QB-1001"


def test_R19f_cli_triage_missing_configuration_is_friendly(
    monkeypatch: Any,
    capsys: Any,
) -> None:
    import importlib

    cli = importlib.import_module("copilot.cli")

    def fail() -> Any:
        raise ValueError("GOOGLE_API_KEY is missing. Add it to your local .env file.")

    monkeypatch.setattr(cli.config, "get_model", fail)

    with pytest.raises(SystemExit) as exit_info:
        cli.main(["triage", "Please help"])

    captured = capsys.readouterr()
    assert exit_info.value.code == "Configuration error: GOOGLE_API_KEY is missing. Add it to your local .env file."
    assert "Traceback" not in captured.err
    assert "Traceback" not in captured.out