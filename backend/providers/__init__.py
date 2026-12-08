"""Provider registry exposing all supported agent/platform adapters."""

from __future__ import annotations

from typing import Any

from backend.providers.api_wallets import (
    KimiCodingProvider,
    MoonshotProvider,
    OpenAIApiProvider,
    OpenRouterProvider,
    SiliconFlowProvider,
)
from backend.providers.base import BaseProvider
from backend.providers.claude import ClaudeCodeProvider
from backend.providers.codex import CodexProvider
from backend.providers.coding_plans import (
    GitHubCopilotProvider,
    MiniMaxCodingProvider,
    OpenCodeProvider,
    ZaiGlmProvider,
)
from backend.providers.custom import CustomHttpProvider, ManualTrackerProvider, NewApiProvider
from backend.providers.deepseek import DeepSeekHarnessProvider, DeepSeekProvider
from backend.providers.gemini import GeminiApiProvider, GeminiCliProvider
from backend.providers.hermes import HermesProvider

_PROVIDERS: list[BaseProvider] = [
    CodexProvider(),
    GeminiCliProvider(),
    DeepSeekProvider(),
    DeepSeekHarnessProvider(),
    HermesProvider(),
    ClaudeCodeProvider(),
    GeminiApiProvider(),
    OpenRouterProvider(),
    MoonshotProvider(),
    SiliconFlowProvider(),
    OpenAIApiProvider(),
    ZaiGlmProvider(),
    KimiCodingProvider(),
    GitHubCopilotProvider(),
    MiniMaxCodingProvider(),
    OpenCodeProvider(),
    NewApiProvider(),
    CustomHttpProvider(),
    ManualTrackerProvider(),
]

PROVIDER_REGISTRY: dict[str, BaseProvider] = {p.spec.id: p for p in _PROVIDERS}


def get_provider(provider_id: str) -> BaseProvider | None:
    return PROVIDER_REGISTRY.get(provider_id)


def list_provider_specs() -> list[dict[str, Any]]:
    return [p.spec.to_dict() for p in _PROVIDERS]
