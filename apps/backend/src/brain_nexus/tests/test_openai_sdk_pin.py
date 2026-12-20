"""The installed ``openai`` SDK matches the pin and exposes every interface the adapter uses (batch 6 lane A).

Pure introspection of the installed package source (no client is constructed, no network, no key). If an SDK
upgrade renames a parameter or a usage field, this fails before any adapter code could silently send a wrong call.
What this can NOT prove (model availability, account access, prices) is listed in
``docs/sandbox/OPENAI_STAGING_EVALUATION.md`` for human verification against the official OpenAI documentation.
"""

from __future__ import annotations

import inspect
import re
import typing
from pathlib import Path

import openai
import pytest

BACKEND = Path(__file__).resolve().parents[3]
PIN = "3.63.0"


def params(fn) -> set[str]:
    return set(inspect.signature(fn).parameters)


def test_installed_version_matches_the_exact_pin():
    assert openai.__version__ == PIN
    assert re.search(r'"openai==' + re.escape(PIN) + '"', (BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    lock = (BACKEND / "uv.lock").read_text(encoding="utf-8")
    assert re.search(r'name = "openai"\nversion = "' + re.escape(PIN) + '"', lock)


def test_client_constructor_accepts_what_the_adapter_passes():
    assert {"api_key", "admin_api_key", "max_retries", "timeout", "base_url", "http_client"} <= params(openai.OpenAI)


def test_responses_create_and_usage_fields():
    from openai.resources.responses.responses import Responses
    from openai.types.responses.response import Response
    from openai.types.responses.response_usage import InputTokensDetails, OutputTokensDetails, ResponseUsage

    assert {"model", "input", "max_output_tokens", "store", "reasoning", "text", "timeout"} <= params(Responses.create)
    assert {"id", "status", "usage", "error", "incomplete_details", "output", "model"} <= set(Response.model_fields)
    assert isinstance(inspect.getattr_static(Response, "output_text"), property)
    assert {"input_tokens", "output_tokens", "total_tokens", "input_tokens_details",
            "output_tokens_details"} <= set(ResponseUsage.model_fields)
    assert "cached_tokens" in InputTokensDetails.model_fields and "reasoning_tokens" in OutputTokensDetails.model_fields


def test_chat_completions_create_exists_but_is_not_used():
    """Documented alternative; the adapter uses the Responses API only."""
    from openai.resources.chat.completions import Completions
    from openai.types.completion_usage import CompletionUsage

    assert {"model", "messages", "max_completion_tokens", "timeout"} <= params(Completions.create)
    assert {"prompt_tokens", "completion_tokens", "total_tokens"} <= set(CompletionUsage.model_fields)
    src = (BACKEND / "src/brain_nexus/connectors/adapters/openai_adapter.py").read_text(encoding="utf-8")
    assert "chat.completions" not in src


def test_embeddings_images_speech_signatures():
    from openai.resources.audio.speech import Speech
    from openai.resources.embeddings import Embeddings
    from openai.resources.images import Images
    from openai.types.create_embedding_response import Usage

    assert {"input", "model", "encoding_format", "dimensions", "timeout"} <= params(Embeddings.create)
    assert {"prompt_tokens", "total_tokens"} <= set(Usage.model_fields)
    assert {"prompt", "model", "n", "size", "quality", "response_format", "timeout"} <= params(Images.generate)
    assert {"input", "model", "voice", "response_format", "timeout"} <= params(Speech.create)


def test_error_classes_and_no_provider_side_idempotency_header():
    for name in ("APIConnectionError", "APITimeoutError", "APIStatusError", "RateLimitError", "AuthenticationError",
                 "PermissionDeniedError", "BadRequestError", "NotFoundError", "UnprocessableEntityError",
                 "InternalServerError", "APIResponseValidationError"):
        assert isinstance(getattr(openai, name), type), name
    src = Path(inspect.getsourcefile(openai._base_client)).read_text(encoding="utf-8")
    assert "self._idempotency_header = None" in src  # duplicate suppression is the gateway's ledger
    assert hasattr(openai._base_client.SyncAPIClient, "_parse_retry_after_header")


@pytest.mark.parametrize("model", ["gpt-5.4-nano", "gpt-5.4-mini"])
def test_commented_suggestions_exist_as_sdk_literals_only(model):
    """The example config's UNVERIFIED suggestions are at least known to the installed SDK. This is NOT evidence of
    availability, account access or price: a human must verify each against the official OpenAI documentation."""
    from openai.types import embedding_model
    from openai.types.shared import chat_model

    assert model in typing.get_args(chat_model.ChatModel)
    assert "text-embedding-3-small" in typing.get_args(embedding_model.EmbeddingModel)
