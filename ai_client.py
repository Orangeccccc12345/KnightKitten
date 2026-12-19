"""Provider-neutral chat completion entry point for Knight Kitten."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    OpenAI,
    OpenAIError,
    PermissionDeniedError,
    RateLimitError,
)
from ai_settings import load_settings


def _app_directory() -> Path:
    """Find the source or executable directory for an external .env file."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIRECTORY = _app_directory()
load_dotenv(APP_DIRECTORY / ".env", override=False)

REQUEST_TIMEOUT_SECONDS = 30.0
SAFE_ERROR_CODES = {
    "configuration",
    "authentication",
    "permission",
    "rate_limit",
    "timeout",
    "connection",
    "endpoint",
    "service",
    "provider",
    "empty_response",
    "response",
    "unknown",
}


class AIClientError(RuntimeError):
    """A safe, user-facing AI setup or request error."""

    def __init__(self, message: str, *, safe_code: str = "unknown") -> None:
        super().__init__(message)
        self.safe_code = safe_code if safe_code in SAFE_ERROR_CODES else "unknown"


class AIConfigurationError(AIClientError):
    """Provider selection or API credentials are missing or invalid."""

    def __init__(self, message: str, *, safe_code: str = "configuration") -> None:
        super().__init__(message, safe_code=safe_code)


class AIRequestError(AIClientError):
    """The provider could not complete a request."""


def _provider_settings() -> tuple[str, str, str]:
    # Keep credentials and endpoints from the same configuration source.
    saved = load_settings()
    api_key, base_url, model = (saved[k].strip() for k in ("api_key", "base_url", "model"))
    if not any((api_key, base_url, model)):
        api_key = os.getenv("AI_API_KEY", "").strip()
        base_url = os.getenv("AI_BASE_URL", "").strip()
        model = os.getenv("AI_MODEL", "").strip()
    if not all((api_key, base_url, model)):
        raise AIConfigurationError("请在 AI 接口设置中填写接口地址、模型名称和 API Key。")
    return api_key, base_url, model


def _validate_messages(messages: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    if isinstance(messages, (str, bytes)) or not messages:
        raise AIConfigurationError("对话内容不能为空，请输入消息后重试。")

    normalized: list[dict[str, str]] = []
    valid_roles = {"system", "user", "assistant"}
    for index, message in enumerate(messages, start=1):
        if not isinstance(message, Mapping):
            raise AIConfigurationError(f"第 {index} 条对话格式无效。")
        role = message.get("role")
        content = message.get("content")
        if role not in valid_roles or not isinstance(content, str):
            raise AIConfigurationError(f"第 {index} 条对话缺少有效的角色或文本内容。")
        normalized.append({"role": role, "content": content})
    return normalized


def ask_cat(
    messages: Sequence[Mapping[str, Any]],
) -> str:
    """Send a chat completion through the selected OpenAI-compatible provider.

    Credentials come from local settings or the environment and are never included in
    returned errors or logs.
    """
    try:
        normalized = _validate_messages(messages)
        api_key, base_url, model = _provider_settings()
    except AIClientError:
        raise
    except Exception:
        # Inputs and environment configuration are never included in errors.
        raise AIConfigurationError(
            "AI 配置或对话内容无效，请检查配置后重试。"
        ) from None

    try:
        client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=REQUEST_TIMEOUT_SECONDS,
            max_retries=0,
        )
        response = client.chat.completions.create(
            model=model,
            messages=normalized,
        )
    except AuthenticationError:
        raise AIConfigurationError(
            "AI 服务未接受 API Key。请核对 Key 是否正确、有效，并属于所选服务商。",
            safe_code="authentication",
        ) from None
    except PermissionDeniedError:
        raise AIConfigurationError(
            "AI 服务拒绝了请求。请检查账号权限、服务商配置和模型访问权限。",
            safe_code="permission",
        ) from None
    except RateLimitError:
        raise AIRequestError(
            "AI 服务当前触发频率或额度限制。请稍后重试，并检查账号额度与使用限制。",
            safe_code="rate_limit",
        ) from None
    except APITimeoutError:
        raise AIRequestError(
            "AI 请求超时。请检查网络连接后重试。",
            safe_code="timeout",
        ) from None
    except APIConnectionError:
        raise AIRequestError(
            "无法连接 AI 服务。请检查网络、代理或防火墙设置。",
            safe_code="connection",
        ) from None
    except APIStatusError as exc:
        if exc.status_code == 429:
            message = "AI 服务当前触发频率或额度限制。请稍后重试，并检查账号额度与使用限制。"
        elif exc.status_code in (401, 403):
            message = "AI 服务鉴权失败或拒绝访问。请检查 API Key、账号权限和模型配置。"
        elif exc.status_code == 404:
            message = "AI 服务未找到所请求的模型或接口。请检查 provider 的地址和模型配置。"
        else:
            message = f"AI 服务返回错误（HTTP {exc.status_code}）。请稍后重试或检查服务状态。"
        safe_code = "rate_limit" if exc.status_code == 429 else (
            "authentication" if exc.status_code in (401, 403) else (
                "endpoint" if exc.status_code == 404 else "service"
            )
        )
        raise AIRequestError(message, safe_code=safe_code) from None
    except OpenAIError:
        raise AIRequestError(
            "AI 请求未能完成。请检查服务商配置后重试。",
            safe_code="provider",
        ) from None
    except Exception:
        # Never let an unexpected SDK/transport error print request headers,
        # provider responses, or values loaded from .env in a traceback.
        raise AIRequestError(
            "AI 请求未能完成。请检查网络和服务配置后重试。",
            safe_code="unknown",
        ) from None

    try:
        if not response.choices or not response.choices[0].message.content:
            raise AIRequestError("AI 服务返回了空回复，请重试。", safe_code="empty_response")
        return response.choices[0].message.content.strip()
    except AIClientError:
        raise
    except Exception:
        raise AIRequestError(
            "AI 服务返回内容无法读取，请重试。",
            safe_code="response",
        ) from None
