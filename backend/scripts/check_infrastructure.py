#!/usr/bin/env python3
"""Infrastructure connectivity checks (run from backend/ with .venv)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings, get_settings
from app.database import (
    Neo4jAuthenticationError,
    Neo4jConfigurationError,
    Neo4jConnectionError,
    Neo4jManager,
)
from app.llm.exceptions import InsufficientQuotaError, LLMError
from app.llm.model_selection import (
    pick_gemini_test_model,
    pick_groq_test_model,
    pick_openai_test_model,
)
from app.llm.providers import GeminiProvider, GroqProvider, OpenAIProvider
from app.llm.schemas import GenerateInput

TEST_SYSTEM = "You are a connectivity test assistant."
TEST_USER = "Reply with exactly: CONNECTION_OK"

PICKERS: dict[str, Callable[[list[str]], str | None]] = {
    "gemini": pick_gemini_test_model,
    "openai": pick_openai_test_model,
    "groq": pick_groq_test_model,
}


def _is_set(value: str | None) -> bool:
    return bool(value and str(value).strip())


def _env_status(settings: Settings) -> dict[str, str]:
    fields = {
        "NEO4J_URI": settings.neo4j_uri,
        "NEO4J_USERNAME": settings.neo4j_username,
        "NEO4J_PASSWORD": settings.neo4j_password,
        "GEMINI_API_KEY": settings.gemini_api_key,
        "OPENAI_API_KEY": settings.openai_api_key,
        "GROQ_API_KEY": settings.groq_api_key,
        "LLM_PROVIDER": settings.llm_provider,
        "LLM_MODEL": settings.llm_model,
    }
    return {key: "SET" if _is_set(value) else "MISSING" for key, value in fields.items()}


def _check_neo4j(settings: Settings) -> dict:
    result: dict = {
        "target": "neo4j",
        "env_configured": settings.neo4j_configured(),
        "connection": "skipped",
    }

    if not settings.neo4j_configured():
        result["reason"] = "Neo4j env incomplete (NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD)"
        return result

    manager = Neo4jManager(settings)
    try:
        probe = manager.run_readonly_probe()
        result["connection"] = "ok"
        result["probe"] = probe
    except Neo4jConfigurationError:
        result["connection"] = "failed"
        result["error_type"] = "Neo4jConfigurationError"
    except Neo4jAuthenticationError:
        result["connection"] = "failed"
        result["error_type"] = "Neo4jAuthenticationError"
    except Neo4jConnectionError:
        result["connection"] = "failed"
        result["error_type"] = "Neo4jConnectionError"
    finally:
        manager.close()

    return result


def _check_llm_provider(provider_name: str, provider_cls, settings: Settings) -> dict:
    key_field = {
        "gemini": settings.gemini_api_key,
        "openai": settings.openai_api_key,
        "groq": settings.groq_api_key,
    }[provider_name]

    result: dict = {
        "provider": provider_name,
        "env_configured": _is_set(key_field),
        "authentication": "skipped",
        "list_models": "skipped",
        "model_list_count": 0,
        "test_model_selected": None,
        "test_model_selection": "skipped",
        "generation": "skipped",
        "latency_ms": None,
        "input_tokens": None,
        "output_tokens": None,
        "finish_reason": None,
        "error_type": None,
        "notes": None,
    }

    if not _is_set(key_field):
        result["notes"] = f"{provider_name.upper()} API key missing"
        return result

    try:
        provider = provider_cls(settings)
    except Exception as exc:
        result["authentication"] = "failed"
        result["error_type"] = type(exc).__name__
        result["notes"] = str(exc).split("\n")[0][:200]
        return result

    try:
        models = provider.list_models()
        model_ids = [m.model_id for m in models]
        result["list_models"] = "ok"
        result["authentication"] = "ok"
        result["model_list_count"] = len(model_ids)
        result["sample_models"] = model_ids[:15]

        picker = PICKERS[provider_name]
        test_model = picker(model_ids)
        if not test_model:
            result["test_model_selection"] = "no_suitable_model"
            result["generation"] = "skipped"
            result["notes"] = (
                "No preferred test model found in account list; "
                "no fallback to first model"
            )
            return result

        result["test_model_selected"] = test_model
        result["test_model_selection"] = "ok"

        output = provider.generate(
            GenerateInput(
                system_prompt=TEST_SYSTEM,
                user_prompt=TEST_USER,
                model_id=test_model,
            )
        )
        result["generation"] = "ok" if "CONNECTION_OK" in output.text else "unexpected_output"
        result["response_preview"] = output.text[:80]
        result["latency_ms"] = output.latency_ms
        result["input_tokens"] = output.input_tokens
        result["output_tokens"] = output.output_tokens
        result["finish_reason"] = output.finish_reason
    except InsufficientQuotaError as exc:
        result["authentication"] = result.get("authentication") or "ok"
        result["list_models"] = result.get("list_models") or "ok"
        result["generation"] = "failed"
        result["error_type"] = "InsufficientQuotaError"
        result["notes"] = (
            "Model list succeeded but generation blocked by quota/billing. "
            "Review OpenAI usage and billing settings."
        )
        if provider_name == "openai":
            result["notes"] = (
                "API key authenticated (list_models ok) but chat generation "
                "failed: InsufficientQuotaError. User billing/quota review required."
            )
    except LLMError as exc:
        if result["list_models"] == "ok":
            result["authentication"] = "ok"
        result["generation"] = "failed"
        result["error_type"] = type(exc).__name__
        result["notes"] = str(exc)[:200]
    except Exception as exc:
        result["generation"] = "failed"
        result["error_type"] = type(exc).__name__
        result["notes"] = str(exc).split("\n")[0][:200]

    return result


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Infrastructure connectivity checks")
    parser.add_argument(
        "--provider",
        choices=["neo4j", "gemini", "openai", "groq", "all"],
        default="all",
        help="Run checks for a single target or all (default)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    get_settings.cache_clear()
    settings = get_settings()

    report: dict = {"environment": _env_status(settings)}

    if args.provider in ("neo4j", "all"):
        report["neo4j"] = _check_neo4j(settings)

    llm_checks: list[dict] = []
    targets = {
        "gemini": GeminiProvider,
        "openai": OpenAIProvider,
        "groq": GroqProvider,
    }
    for name, cls in targets.items():
        if args.provider in (name, "all"):
            llm_checks.append(_check_llm_provider(name, cls, settings))
    if llm_checks:
        report["llm_providers"] = llm_checks

    print(json.dumps(report, indent=2, ensure_ascii=False))

    failures = 0
    neo = report.get("neo4j")
    if neo and neo.get("connection") == "failed":
        failures += 1

    for item in report.get("llm_providers", []):
        if item.get("authentication") == "failed":
            failures += 1
        elif item.get("test_model_selection") == "no_suitable_model":
            failures += 1
        elif item.get("generation") == "failed" and item.get("error_type") not in (
            "InsufficientQuotaError",
        ):
            failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())