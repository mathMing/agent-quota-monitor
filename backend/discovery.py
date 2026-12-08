"""Read-only local CLI credential auto-discovery for multi-account onboarding."""

from __future__ import annotations

import glob
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from backend.db import Database, mask_secret
from backend.providers.base import decode_jwt_payload


def _candidate_id(provider: str, source_type: str, source_ref: str) -> str:
    digest = hashlib.sha1(f"{provider}:{source_type}:{source_ref}".encode("utf-8")).hexdigest()[:12]
    return f"cand_{digest}"


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _glob_home_paths(home: Path, patterns: list[str], extra_dirs: list[str] | None = None) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    for pat in patterns:
        for match in sorted(glob.glob(str(home / pat))):
            p = Path(match).resolve()
            if p.is_file() and str(p) not in seen:
                seen.add(str(p))
                found.append(p)
    for d in extra_dirs or []:
        dp = Path(os.path.expanduser(d.strip()))
        if dp.is_file() and str(dp.resolve()) not in seen:
            seen.add(str(dp.resolve()))
            found.append(dp.resolve())
        elif dp.is_dir():
            for pat in ("auth.json", "oauth_creds.json", ".credentials.json"):
                cand = dp / pat
                if cand.is_file() and str(cand.resolve()) not in seen:
                    seen.add(str(cand.resolve()))
                    found.append(cand.resolve())
    return found


def scan_local_credentials(
    db: Database,
    extra_paths: list[str] | None = None,
    home_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Scan local CLI credential files & environment variable names (strictly read-only)."""
    home = home_dir or Path.home()
    existing = db.list_accounts(include_raw_credentials=True)
    imported_refs: set[tuple[str, str]] = set()
    for acc in existing:
        creds = acc.get("credentials") or {}
        for k in ("auth_file_path", "env_var"):
            v = str(creds.get(k) or "").strip()
            if v:
                imported_refs.add((acc["provider"], os.path.expanduser(v)))

    candidates: list[dict[str, Any]] = []

    # 1. Codex CLI (~/.codex*/auth.json, ~/.config/codex*/auth.json)
    for p in _glob_home_paths(home, [".codex*/auth.json", ".config/codex*/auth.json"], extra_paths):
        if p.name != "auth.json":
            continue
        data = _read_json_safe(p)
        if not data:
            continue
        tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else data
        tok = str(tokens.get("access_token") or data.get("access_token") or "")
        if not tok and not data.get("OPENAI_API_KEY"):
            continue
        if not tok:
            continue  # Skip API-key-only codex auth.json for OAuth quota
        claims = decode_jwt_payload(str(tokens.get("id_token") or tok))
        identity = str(claims.get("email") or tokens.get("account_id") or "")
        profile_tag = p.parent.name.lstrip(".")
        candidates.append(
            {
                "candidate_id": _candidate_id("codex", "file", str(p)),
                "provider": "codex",
                "suggested_label": f"Codex ({identity or profile_tag})",
                "source_type": "file",
                "source_ref": str(p),
                "identity_preview": identity or profile_tag,
                "masked_secret": mask_secret(tok),
                "already_imported": ("codex", str(p)) in imported_refs,
            }
        )

    # 2. Gemini CLI (~/.gemini*/oauth_creds.json)
    for p in _glob_home_paths(home, [".gemini*/oauth_creds.json"], extra_paths):
        if p.name != "oauth_creds.json":
            continue
        data = _read_json_safe(p)
        if not data or not (data.get("access_token") or data.get("refresh_token")):
            continue
        tok = str(data.get("access_token") or data.get("refresh_token") or "")
        email = ""
        if data.get("id_token"):
            email = str(decode_jwt_payload(str(data["id_token"])).get("email") or "")
        if not email:
            ga = _read_json_safe(p.parent / "google_accounts.json")
            if ga and ga.get("active"):
                email = str(ga["active"])
        profile_tag = p.parent.name.lstrip(".")
        candidates.append(
            {
                "candidate_id": _candidate_id("gemini_cli", "file", str(p)),
                "provider": "gemini_cli",
                "suggested_label": f"Gemini CLI ({email or profile_tag})",
                "source_type": "file",
                "source_ref": str(p),
                "identity_preview": email or profile_tag,
                "masked_secret": mask_secret(tok),
                "already_imported": ("gemini_cli", str(p)) in imported_refs,
            }
        )

    # 3. Hermes Agent (~/.hermes*/auth.json)
    for p in _glob_home_paths(home, [".hermes*/auth.json"], extra_paths):
        if p.name != "auth.json" or ".codex" in str(p) or ".claude" in str(p):
            continue
        if "hermes" not in str(p).lower() and not (p.parent / "state.db").exists() and not (p.parent / "config.yaml").exists():
            continue
        data = _read_json_safe(p)
        if not data:
            continue
        tok = str(
            data.get("access_token")
            or data.get("refresh_token")
            or data.get("token")
            or (data.get("portal") or {}).get("access_token")
            or ""
        )
        if not tok:
            continue
        profile_tag = p.parent.name.lstrip(".")
        candidates.append(
            {
                "candidate_id": _candidate_id("hermes", "file", str(p)),
                "provider": "hermes",
                "suggested_label": f"Hermes ({profile_tag})",
                "source_type": "file",
                "source_ref": str(p),
                "identity_preview": profile_tag,
                "masked_secret": mask_secret(tok),
                "already_imported": ("hermes", str(p)) in imported_refs,
                "extra_config": {"state_db_path": str(p.parent / "state.db")},
            }
        )

    # 4. Claude Code (~/.claude*/.credentials.json)
    for p in _glob_home_paths(home, [".claude*/.credentials.json"], extra_paths):
        if p.name != ".credentials.json":
            continue
        data = _read_json_safe(p)
        if not data:
            continue
        oauth = data.get("claudeAiOauth") if isinstance(data.get("claudeAiOauth"), dict) else data
        tok = str(oauth.get("accessToken") or oauth.get("access_token") or "")
        if not tok:
            continue
        sub = str(oauth.get("subscriptionType") or p.parent.name.lstrip("."))
        candidates.append(
            {
                "candidate_id": _candidate_id("claude_code", "file", str(p)),
                "provider": "claude_code",
                "suggested_label": f"Claude Code ({sub})",
                "source_type": "file",
                "source_ref": str(p),
                "identity_preview": sub,
                "masked_secret": mask_secret(tok),
                "already_imported": ("claude_code", str(p)) in imported_refs,
            }
        )

    # 5. OpenCode (~/.local/share/opencode/auth.json + Windows APPDATA/LOCALAPPDATA)
    opencode_patterns = [".local/share/opencode/auth.json"]
    if os.name == "nt":
        opencode_patterns.extend(
            [
                "AppData/Local/opencode/auth.json",
                "AppData/Roaming/opencode/auth.json",
            ]
        )
    for p in _glob_home_paths(home, opencode_patterns):
        data = _read_json_safe(p)
        if not data:
            continue
        candidates.append(
            {
                "candidate_id": _candidate_id("opencode", "file", str(p)),
                "provider": "opencode",
                "suggested_label": "OpenCode (Local)",
                "source_type": "file",
                "source_ref": str(p),
                "identity_preview": "opencode/auth.json",
                "masked_secret": "[local json]",
                "already_imported": ("opencode", str(p)) in imported_refs,
            }
        )

    # 6. Environment variables (report variable name + masked preview only!)
    env_mapping = [
        ("DEEPSEEK_API_KEY", "deepseek", "DeepSeek (ENV)"),
        ("GEMINI_API_KEY", "gemini_api", "Gemini API (ENV)"),
        ("OPENROUTER_API_KEY", "openrouter", "OpenRouter (ENV)"),
        ("MOONSHOT_API_KEY", "moonshot", "Moonshot (ENV)"),
        ("KIMI_API_KEY", "kimi_coding", "Kimi Coding (ENV)"),
        ("SILICONFLOW_API_KEY", "siliconflow", "SiliconFlow (ENV)"),
        ("ZAI_API_KEY", "zai_glm", "Z.ai GLM (ENV)"),
        ("ZHIPUAI_API_KEY", "zai_glm", "智谱 GLM (ENV)"),
        ("OPENAI_API_KEY", "openai_api", "OpenAI API (ENV)"),
        ("MINIMAX_API_KEY", "minimax_coding", "MiniMax (ENV)"),
        ("GITHUB_TOKEN", "github_copilot", "GitHub Copilot (ENV)"),
    ]
    for env_name, provider, label in env_mapping:
        val = os.environ.get(env_name, "").strip()
        if val:
            candidates.append(
                {
                    "candidate_id": _candidate_id(provider, "env", env_name),
                    "provider": provider,
                    "suggested_label": label,
                    "source_type": "env",
                    "source_ref": env_name,
                    "identity_preview": f"${env_name}",
                    "masked_secret": mask_secret(val),
                    "already_imported": (provider, env_name) in imported_refs,
                }
            )

    return candidates


def import_discovered_candidates(
    db: Database,
    candidate_ids: list[str],
    extra_paths: list[str] | None = None,
    home_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Create account records for selected discovered candidates."""
    all_cands = {c["candidate_id"]: c for c in scan_local_credentials(db, extra_paths=extra_paths, home_dir=home_dir)}
    created: list[dict[str, Any]] = []
    for cid in candidate_ids:
        cand = all_cands.get(cid)
        if not cand or cand.get("already_imported"):
            continue
        if cand["source_type"] == "file":
            auth_mode = "file"
            creds = {"auth_file_path": cand["source_ref"]}
        else:
            auth_mode = "env"
            creds = {"env_var": cand["source_ref"]}
        cfg = cand.get("extra_config") or {}
        if cand["provider"] == "zai_glm" and cand["source_ref"] == "ZHIPUAI_API_KEY":
            cfg["region"] = "cn"
        acc = db.create_account(
            {
                "provider": cand["provider"],
                "label": cand["suggested_label"],
                "group_tag": "本机导入",
                "auth_mode": auth_mode,
                "credentials": creds,
                "config": cfg,
                "enabled": True,
            }
        )
        created.append(acc)
    return created
