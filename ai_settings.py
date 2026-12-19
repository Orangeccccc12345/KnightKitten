"""Local AI settings with the API key protected by Windows DPAPI."""

from __future__ import annotations

import base64
import ctypes
import json
import os
from ctypes import wintypes
from pathlib import Path
from typing import Any

LANGUAGES = {"zh": "简体中文", "en": "English", "ja": "日本語"}


def normalize_language(value: object) -> str:
    return value if isinstance(value, str) and value in LANGUAGES else "zh"


def _settings_path() -> Path:
    root = Path(os.getenv("APPDATA") or Path.home()) / "KnightKitten"
    # Keep the provider-neutral profile separate from the legacy bundled provider.
    return root / "chat_settings.json"


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _protect(value: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Secure key storage is only available on Windows.")
    source_buffer = ctypes.create_string_buffer(value)
    source = _DataBlob(len(value), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = _DataBlob()
    if not ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)
    ):
        raise OSError("Could not protect the API key.")
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(result.pbData)


def _unprotect(value: bytes) -> bytes:
    if os.name != "nt":
        return b""
    source_buffer = ctypes.create_string_buffer(value)
    source = _DataBlob(len(value), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = _DataBlob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)
    ):
        return b""
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(result.pbData)


def load_settings() -> dict[str, str]:
    try:
        data = json.loads(_settings_path().read_text(encoding="utf-8"))
        try:
            protected = base64.b64decode(data.get("api_key_protected", ""), validate=True)
            key = _unprotect(protected).decode("utf-8") if protected else ""
        except Exception:
            key = ""
        return {
            "base_url": str(data.get("base_url", "")),
            "model": str(data.get("model", "")),
            "api_key": key,
            "language": normalize_language(data.get("language")),
        }
    except Exception:
        return {"base_url": "", "model": "", "api_key": "", "language": "zh"}


def save_language(language: str) -> None:
    """Save the startup language without requiring an API key or changing it."""
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    data["language"] = normalize_language(language)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def save_settings(base_url: str, model: str, api_key: str, language: str = "zh") -> None:
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    key_to_save = api_key.strip()
    if not key_to_save:
        saved = load_settings()
        if saved["base_url"] == base_url.strip():
            key_to_save = saved["api_key"]
    if not key_to_save:
        raise ValueError("An API key is required.")
    data: dict[str, Any] = {
        "base_url": base_url.strip(),
        "model": model.strip(),
        "language": normalize_language(language),
        "api_key_protected": base64.b64encode(_protect(key_to_save.encode("utf-8"))).decode("ascii"),
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
