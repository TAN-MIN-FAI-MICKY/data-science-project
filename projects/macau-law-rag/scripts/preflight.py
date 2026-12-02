from __future__ import annotations

import argparse
import json
import os
import re
import tomllib
from pathlib import Path

from macaugov_rag.config import Settings
from macaugov_rag.store import load_documents


def missing_configured_languages(available: set[str], configured: tuple[str, ...]) -> list[str]:
    return sorted(set(configured) - available)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate MacauGov-RAG deployment configuration and corpus")
    parser.add_argument("--environment", choices=["development", "staging", "production"])
    parser.add_argument("--env-file", help="load KEY=VALUE settings without echoing secrets")
    parser.add_argument("--min-documents", type=int, default=50)
    args = parser.parse_args()
    if args.env_file:
        env_path = Path(args.env_file)
        if not env_path.exists():
            print(json.dumps({"status": "error", "errors": [f"env file not found: {env_path}"]}))
            return 1
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))
    if args.environment:
        os.environ["MACAUGOV_RAG_ENV"] = args.environment
    settings = Settings.from_env()
    errors: list[str] = []
    warnings: list[str] = []
    if not settings.data_path.exists():
        errors.append(f"corpus does not exist: {settings.data_path}")
    else:
        try:
            documents = load_documents(settings.data_path)
            if len(documents) < args.min_documents:
                errors.append(f"corpus has {len(documents)} documents; minimum is {args.min_documents}")
            languages = {document.language for document in documents}
            missing_languages = missing_configured_languages(languages, settings.supported_languages)
            if missing_languages:
                warnings.append(f"corpus is missing configured languages: {missing_languages}")
        except (OSError, ValueError) as exc:
            errors.append(f"corpus validation failed: {type(exc).__name__}: {exc}")
    if settings.environment == "production" and not settings.api_keys:
        errors.append("MACAUGOV_RAG_API_KEYS must be configured in production")
    if settings.environment == "production" and any(len(key) < 32 for key in settings.api_keys):
        errors.append("every MACAUGOV_RAG_API_KEYS entry must contain at least 32 characters")
    if settings.environment == "production":
        ui_api_key = os.getenv("MACAUGOV_RAG_UI_API_KEY", "")
        if not ui_api_key or ui_api_key not in settings.api_keys or ui_api_key.startswith("REPLACE_"):
            errors.append("MACAUGOV_RAG_UI_API_KEY must match one of MACAUGOV_RAG_API_KEYS")
        api_url = os.getenv("MACAUGOV_RAG_API_URL", "")
        if not api_url or not api_url.startswith(("https://", "http://")):
            errors.append("MACAUGOV_RAG_API_URL must be an HTTP(S) URL")
        password = os.getenv("POSTGRES_PASSWORD", "")
        if password and (
            len(password) < 32
            or password.startswith("REPLACE_")
            or not re.fullmatch(r"[A-Za-z0-9_-]+", password)
        ):
            errors.append("POSTGRES_PASSWORD must be a 32+ character URL-safe secret; do not use the example placeholder")
        if os.getenv("MACAUGOV_RAG_REQUIRE_LOGIN", "false").lower() in {"1", "true", "yes"}:
            oidc_file = Path(".streamlit/secrets.toml")
            if not oidc_file.exists():
                errors.append("OIDC is required but .streamlit/secrets.toml is missing")
            else:
                try:
                    oidc = tomllib.loads(oidc_file.read_text(encoding="utf-8"))
                    auth = oidc.get("auth", {})
                    required_oidc = {"redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url"}
                    if not required_oidc.issubset(auth):
                        errors.append("OIDC auth settings are incomplete in .streamlit/secrets.toml")
                except (OSError, tomllib.TOMLDecodeError):
                    errors.append(".streamlit/secrets.toml is not readable valid TOML")
    if settings.retriever in {"dense", "semantic-hybrid"} and not settings.qdrant_url:
        errors.append("dense retrieval requires MACAUGOV_RAG_QDRANT_URL")
    if settings.llm_endpoint and not settings.llm_model:
        errors.append("MACAUGOV_RAG_LLM_MODEL is required when LLM endpoint is configured")
    report = {
        "status": "error" if errors else "ok",
        "errors": errors,
        "warnings": warnings,
        "data_path": str(settings.data_path),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
