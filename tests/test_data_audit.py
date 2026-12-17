"""Regression cases from the fifth audit of official lifecycle pages."""

from datetime import date

import pytest

from endofmodel import Status, check

TODAY = date(2026, 12, 10)
DP = "document-parse"
IE = "information-extract"
DC = "document-classify"
OCR = "ocr"
VR = "voxtral-mini-transcribe-realtime-3-0"
DS = "deepseek-r1-distill-llama-70b"


def _assert_schedule(model, provider, deprecated_on, retires_on, replacement):
    deprecated = date.fromisoformat(deprecated_on) if deprecated_on else None
    retires = date.fromisoformat(retires_on) if retires_on else None
    status = Status.RETIRED if retires and retires <= TODAY else Status.DEPRECATED
    result = check(model, provider, today=TODAY)
    assert result.provider == provider
    assert result.status is status
    assert result.deprecated_on == deprecated
    assert result.retires_on == retires
    assert result.replacement == replacement


@pytest.mark.parametrize(
    "model, deprecated_on, retires_on, replacement",
    [
        ("mistral-saba-latest", "2025-06-10", "2025-09-30", "mistral-small-2603"),
        ("devstral-small-latest", "2026-02-27", "2026-03-31", "mistral-medium-3-5"),
        ("pixtral-large-latest", "2026-02-27", "2026-05-31", "mistral-medium-3-5"),
        ("devstral-latest", "2026-05-22", "2026-07-31", "mistral-medium-3-5"),
        ("devstral-medium-latest", "2026-05-22", "2026-07-31", "mistral-medium-3-5"),
        ("magistral-medium-latest", "2026-05-22", "2026-07-31", "mistral-medium-3-5"),
        ("magistral-small-latest", "2026-04-30", "2026-07-31", "mistral-small-2603"),
        ("mistral-medium-latest", "2026-10-31", "2027-04-30", "mistral-large-4-0"),
        ("voxtral-mini-latest", "2026-10-31", "2027-04-30", "voxtral-mini-transcribe-3-0"),
        ("voxtral-mini-realtime-latest", "2026-10-31", "2027-04-30", VR),
    ],
)
def test_mistral_published_latest_aliases(model, deprecated_on, retires_on, replacement):
    _assert_schedule(model, "mistral", deprecated_on, retires_on, replacement)


@pytest.mark.parametrize(
    "model, deprecated_on, retires_on, replacement",
    [
        ("claude-haiku-4-5", None, "2027-02-28", None),
        ("claude-haiku-4-5-20251001", None, "2027-02-28", None),
        ("virtual-try-on-001", "2026-09-14", "2027-03-15", None),
        ("gemini-omni-flash-preview", "2026-11-06", None, "gemini-omni-1.2-flash"),
        ("claude-haiku-4-5@20251001", None, "2027-02-28", None),
    ],
)
def test_vertex_model_card_dates(model, deprecated_on, retires_on, replacement):
    _assert_schedule(model, "vertex", deprecated_on, retires_on, replacement)


@pytest.mark.parametrize(
    "model, deprecated_on, retires_on, replacement",
    [("deepseek-r1-distill-llama-70b-specdec", "2025-03-17", "2025-03-24", DS)],
)
def test_groq_conflicting_specdec_notice_uses_earlier_date(
    model, deprecated_on, retires_on, replacement
):
    _assert_schedule(model, "groq", deprecated_on, retires_on, replacement)


@pytest.mark.parametrize(
    "model, deprecated_on, retires_on, replacement",
    [
        ("s2.1-pro-free", None, None, "s3-pro-free"),
        ("fish-audio/s2.1-pro-free", None, None, "s3-pro-free"),
        ("speech-1.6", "2026-02-28", None, None),
        ("fish-audio/speech-1.6", "2026-02-28", None, None),
        ("speech-1.5", "2026-02-28", None, None),
        ("fish-audio/speech-1.5", "2026-02-28", None, None),
    ],
)
def test_fish_audio_deprecations(model, deprecated_on, retires_on, replacement):
    _assert_schedule(model, "fish-audio", deprecated_on, retires_on, replacement)


@pytest.mark.parametrize(
    "model, deprecated_on, retires_on, replacement",
    [
        ("anthropic/claude-opus-4-5", None, "2027-01-22", None),
        ("anthropic/claude-sonnet-4-5", None, "2027-01-22", None),
        ("openai/gpt-5", None, "2026-12-11", None),
        ("openai/gpt-5-mini", None, "2026-12-11", None),
        ("openai/gpt-5-nano", None, "2026-12-11", None),
        ("google/gemini-2.5-flash", None, "2026-03-20", None),
        ("google/gemini-2.5-pro", None, "2026-04-01", None),
        ("google/gemini-3-pro-preview", None, "2026-04-01", None),
    ],
)
def test_perplexity_third_party_ids_use_its_own_schedule(
    model, deprecated_on, retires_on, replacement
):
    _assert_schedule(model, "perplexity", deprecated_on, retires_on, replacement)


@pytest.mark.parametrize(
    "model, deprecated_on, retires_on, replacement",
    [
        ("document-parse-260630", None, "2026-11-02", DP),
        ("document-parse-260128", None, "2026-10-12", DP),
        ("document-parse-251217", "2026-07-31", None, DP),
        ("document-parse-250618", "2026-02-26", None, DP),
        ("document-parse-250508", "2025-09-05", None, DP),
        ("document-parse-250404", "2025-09-05", None, DP),
        ("document-parse-250116", "2025-05-15", None, DP),
        ("document-parse-240910", None, None, DP),
        ("layout-analysis-0.3.1", None, None, DP),
        ("layout-analysis-0.3.0", None, None, DP),
        ("layout-analysis-0.2.1", None, None, DP),
        ("layout-analysis-0.2.0", None, None, DP),
        ("layout-analyzer-0.1.0", None, None, DP),
        ("information-extract-260904", None, "2026-12-14", IE),
        ("information-extract-260610", "2026-10-06", None, IE),
        ("information-extract-260304", "2026-10-06", None, IE),
        ("information-extract-260114", "2026-06-16", None, IE),
        ("information-extract-250930", "2026-02-18", None, IE),
        ("information-extract-250804", "2026-02-18", None, IE),
        ("information-extract-250630", "2025-09-05", None, IE),
        ("information-extract-250529", "2025-09-05", None, IE),
        ("document-classify-260904", None, "2026-12-14", DC),
        ("document-classify-260304", None, None, DC),
        ("document-classify-260114", None, None, DC),
        ("document-classify-250830", "2026-02-26", None, DC),
        ("air-waybill-extraction-250415", "2026-05-06", None, None),
        ("air-waybill-extraction-4.1.6", "2026-05-06", None, None),
        ("bill-of-lading-and-shipping-request-extraction-250415", "2026-05-06", None, None),
        ("bill-of-lading-and-shipping-request-extraction-4.1.6", "2026-05-06", None, None),
        ("commercial-invoice-and-packing-list-extraction-250415", "2026-05-06", None, None),
        ("commercial-invoice-and-packing-list-extraction-4.1.6", "2026-05-06", None, None),
        ("kr-export-declaration-certificate-extraction-250415", "2026-05-06", None, None),
        ("kr-export-declaration-certificate-extraction-4.1.6", "2026-05-06", None, None),
        ("receipt-extraction-3.2.0", "2026-05-06", None, None),
        ("receipt-extractor-1.0.0", "2026-05-06", None, None),
        ("ocr-260630", None, "2026-11-02", OCR),
        ("ocr-250904", None, "2026-10-12", OCR),
        ("ocr-2.2.1", "2025-10-13", None, OCR),
        ("ocr-2.1.1", None, None, OCR),
        ("ocr-2.1.0", None, None, OCR),
        ("ocr-1.0.0", None, None, OCR),
    ],
)
def test_upstage_deprecated_document_models(model, deprecated_on, retires_on, replacement):
    _assert_schedule(model, "upstage", deprecated_on, retires_on, replacement)


@pytest.mark.parametrize(
    "model, provider, retires_on, status",
    [
        ("gpt-5", None, "2026-12-11", Status.DEPRECATED),
        ("openai/gpt-5", None, "2026-12-11", Status.DEPRECATED),
    ],
)
def test_perplexity_entries_do_not_change_the_author_answer(model, provider, retires_on, status):
    result = check(model, provider, today=TODAY)
    assert result.status == status
    assert result.provider == (provider or "openai")
    assert result.retires_on == (date.fromisoformat(retires_on) if retires_on else None)


def test_perplexity_entries_do_not_change_the_openrouter_answer():
    # openrouter.json is rewritten by the daily sync, so no date of OpenRouter's is fixed
    # here (a fixed one fails the sync the day OpenRouter changes it). Asked about
    # OpenRouter, the answer comes from OpenRouter's file, never OpenAI's date.
    result = check("openai/gpt-5", "openrouter", today=TODAY)
    assert result.provider == "openrouter"
    assert result.retires_on != date(2026, 12, 11)
