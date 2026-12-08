"""Data models for Agent Quota Monitor."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class QuotaWindow:
    """Normalized rolling or fixed quota window."""

    id: str
    label: str
    used_percent: float
    remaining_percent: float | None = None
    reset_at: str | None = None
    window_seconds: int | None = None
    used_amount: float | None = None
    limit_amount: float | None = None
    unit: str = "%"
    is_secondary: bool = False

    def __post_init__(self) -> None:
        self.used_percent = max(0.0, min(100.0, round(float(self.used_percent), 2)))
        if self.remaining_percent is None:
            self.remaining_percent = round(max(0.0, 100.0 - self.used_percent), 2)
        else:
            self.remaining_percent = max(0.0, min(100.0, round(float(self.remaining_percent), 2)))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BalanceItem:
    """Normalized monetary or credit balance."""

    currency: str
    total_balance: float
    granted_balance: float | None = None
    topped_up_balance: float | None = None
    used_balance: float | None = None
    limit_balance: float | None = None
    label: str = "可用余额"
    is_available: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QuotaSnapshot:
    """Normalized snapshot returned by every provider adapter."""

    status: str = "unknown"  # healthy | warning | rate_limited | exhausted | error | disabled | unknown
    plan: str | None = None
    account_identity: str | None = None
    windows: list[QuotaWindow] = field(default_factory=list)
    balances: list[BalanceItem] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    raw_redacted: dict[str, Any] = field(default_factory=dict)
    error_message: str | None = None
    error_hint: str | None = None
    fetched_at: str | None = None
    latency_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "plan": self.plan,
            "account_identity": self.account_identity,
            "windows": [w.to_dict() for w in self.windows],
            "balances": [b.to_dict() for b in self.balances],
            "metrics": self.metrics,
            "raw_redacted": self.raw_redacted,
            "error_message": self.error_message,
            "error_hint": self.error_hint,
            "fetched_at": self.fetched_at,
            "latency_ms": self.latency_ms,
        }


@dataclass
class FieldSpec:
    """Form field specification exposed to the UI."""

    name: str
    label: str
    field_type: str = "text"  # text | password | textarea | select | number | checkbox | file_path
    placeholder: str = ""
    default: Any = ""
    required: bool = False
    help_text: str = ""
    options: list[dict[str, str]] = field(default_factory=list)
    auth_modes: list[str] = field(default_factory=list)  # empty means shown for all auth_modes

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProviderSpec:
    """Metadata describing a supported agent/platform provider."""

    id: str
    name: str
    short_name: str
    category: str  # core_agent | api_wallet | coding_plan | custom
    category_label: str
    color: str
    badge: str
    auth_modes: list[dict[str, str]]
    credential_fields: list[FieldSpec]
    config_fields: list[FieldSpec] = field(default_factory=list)
    doc_hint: str = ""
    supports_auto_discover: bool = False
    supports_batch: bool = True
    supports_manual_update: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "short_name": self.short_name,
            "category": self.category,
            "category_label": self.category_label,
            "color": self.color,
            "badge": self.badge,
            "auth_modes": self.auth_modes,
            "credential_fields": [f.to_dict() for f in self.credential_fields],
            "config_fields": [f.to_dict() for f in self.config_fields],
            "doc_hint": self.doc_hint,
            "supports_auto_discover": self.supports_auto_discover,
            "supports_batch": self.supports_batch,
            "supports_manual_update": self.supports_manual_update,
        }
