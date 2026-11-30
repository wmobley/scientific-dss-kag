"""The default endpoint is TACC Tejas with its models; a configured key turns model features on."""
import pytest
from scientific_dss_kag.settings import (DEFAULT_BASE_URL, DEFAULT_EMBEDDING_MODEL, DEFAULT_RESPONSE_MODEL, GatewaySettings, OpenAISettings)

NAMES = ("DSS_GATEWAY_URL", "DSS_GATEWAY_TOKEN", "OPENAI_BASE_URL", "OPENAI_API_KEY", "DSS_OPENAI_ENABLED", "OPENAI_RESPONSE_API",
         "OPENAI_RESPONSE_MODEL", "OPENAI_EMBEDDING_MODEL")


@pytest.fixture
def clean(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no .env here
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_defaults_are_tejas(clean):
    settings = OpenAISettings.from_env()
    assert settings.endpoint == "https://ai.tejas.tacc.utexas.edu/v1" == DEFAULT_BASE_URL
    assert (settings.response_model, settings.embedding_model) == ("gpt-oss-120b", "E5-Mistral-7B-Instruct")
    assert (DEFAULT_RESPONSE_MODEL, DEFAULT_EMBEDDING_MODEL) == (settings.response_model, settings.embedding_model)
    assert settings.response_api == "chat" and OpenAISettings().endpoint == DEFAULT_BASE_URL


def test_a_key_enables_model_features_and_false_opts_out(clean):
    assert OpenAISettings.from_env().enabled is False  # no key, nothing to call
    clean.setenv("OPENAI_API_KEY", "k" * 20)
    assert OpenAISettings.from_env().enabled is True
    clean.setenv("DSS_OPENAI_ENABLED", "false")
    assert OpenAISettings.from_env().enabled is False
    clean.setenv("DSS_OPENAI_ENABLED", "true")
    assert OpenAISettings.from_env().enabled is True


def test_explicit_values_still_win_and_blank_ones_fall_back(clean):
    clean.setenv("OPENAI_RESPONSE_MODEL", "Qwen3-32B")
    clean.setenv("OPENAI_EMBEDDING_MODEL", "  ")
    settings = OpenAISettings.from_env()
    assert settings.response_model == "Qwen3-32B" and settings.embedding_model == DEFAULT_EMBEDDING_MODEL
    clean.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    assert OpenAISettings.from_env().endpoint == "https://api.openai.com/v1"


def test_the_gateway_upstream_defaults_to_tejas(clean):
    clean.setenv("OPENAI_API_KEY", "k" * 20)
    clean.setenv("DSS_GATEWAY_TOKEN", "t" * 20)
    assert GatewaySettings.from_env().upstream == "https://ai.tejas.tacc.utexas.edu/v1"
