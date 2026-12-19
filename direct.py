"""Optional server-side adapters for two text and image model protocols."""

import asyncio
import hashlib
import ipaddress
import json
import math
import os
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from time import monotonic
from urllib.parse import quote, urlsplit, urlunsplit

import aiohttp
from . import metering


class DirectError(ValueError):
    """Only operator-safe, fixed messages may leave the transport layer."""


def endpoint(protocol, base, model):
    if protocol not in ("openai", "gemini"):
        raise DirectError("请选择有效的直连协议。")
    if not base or any(ord(c) < 33 for c in base) or any(c in base for c in "?#\\"):
        raise DirectError("请填写不含凭据或查询参数的 HTTPS 接口地址。")
    try:
        url = urlsplit(base)
        host = url.hostname
        port = url.port
    except ValueError:
        raise DirectError("接口地址格式错误。") from None
    if (
        not host
        or port == 0
        or url.username is not None
        or url.password is not None
        or "%" in url.netloc
    ):
        raise DirectError("接口地址无效，请勿在地址里添加密钥。")
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if url.scheme != "https" and not (local and url.scheme == "http"):
        raise DirectError("远程接口必须使用 HTTPS，仅本机回环地址允许 HTTP。")
    path = url.path.rstrip("/")
    if not model or len(model) > 200 or re.search(r"[\x00-\x20\x7f]", model):
        raise DirectError("请配置有效的直连模型 ID。")
    if protocol == "openai":
        if not path.endswith("/chat/completions"):
            path += "/chat/completions"
    else:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,190}", model):
            raise DirectError("Gemini 模型 ID 应只填写模型名称。")
        if "/models/" in path:
            path = path.split("/models/", 1)[0]
        if not path.endswith(("/v1beta", "/v1")):
            path += "/v1beta"
        path += "/models/" + quote(model, safe="") + ":generateContent"
    return urlunsplit((url.scheme, url.netloc, path, "", ""))


@dataclass(frozen=True)
class Target:
    protocol: str
    url: str = field(repr=False)
    model: str
    key: str = field(repr=False)
    tokens: int
    temperature: float

    @classmethod
    def read(cls, config, *, independent=False):
        def value(k):
            return str(config.get(k, "") or "").strip()

        protocol = value("direct_protocol") or "openai"
        model = value("direct_model")
        if protocol == "gemini":
            model = model.removeprefix("models/")
        url = endpoint(protocol, value("direct_base"), model)
        key = value("direct_key") or (
            "" if independent else os.environ.get("LUMINA_API_KEY", "").strip()
        )
        if (
            (not key and not url.startswith("http:"))
            or not key.isascii()
            or re.search(r"[\x00-\x20\x7f]", key)
        ):
            if independent:
                raise DirectError(
                    "请配置 GPT 桥接专用密钥或服务器环境变量 LUMINA_GPT_KEY。"
                )
            raise DirectError("请配置直连密钥，或设置服务器环境变量 LUMINA_API_KEY。")
        tokens = config.get("direct_max_tokens", 8192)
        temp = config.get("direct_temperature", 0.8)
        if (
            type(tokens) is not int
            or not 64 <= tokens <= 65536
            or type(temp) not in (float, int)
            or not math.isfinite(temp)
            or not 0 <= temp <= 2
        ):
            raise DirectError("输出上限须为 64～65536，温度须为 0～2。")
        return cls(protocol, url, model, key, tokens, temp)

    def request(self, system, text, images, turns):
        # Only the already validated JPEG frames produced by vision.prepare are accepted.
        encoded = []
        for src in images or []:
            if not isinstance(src, str) or not src.startswith("base64:///9j/"):
                raise DirectError("只接受 Lumina 已验证的图片。")
            encoded.append(src[9:])
        if self.protocol == "openai":
            msgs = [{"role": "system", "content": system}]
            for user, answer in turns:
                msgs.extend(
                    [
                        {"role": "user", "content": user},
                        {"role": "assistant", "content": answer},
                    ]
                )
            content = text
            if encoded:
                content = [{"type": "text", "text": text}] + [
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + item},
                    }
                    for item in encoded
                ]
            msgs.append({"role": "user", "content": content})
            headers = {"Authorization": "Bearer " + self.key} if self.key else {}
            return headers, {
                "model": self.model,
                "messages": msgs,
                "temperature": self.temperature,
                "max_tokens": self.tokens,
                "stream": False,
            }
        contents = []
        for user, answer in turns:
            contents.extend(
                [
                    {"role": "user", "parts": [{"text": user}]},
                    {"role": "model", "parts": [{"text": answer}]},
                ]
            )
        parts = [{"text": text}] + [
            {"inlineData": {"mimeType": "image/jpeg", "data": item}} for item in encoded
        ]
        contents.append({"role": "user", "parts": parts})
        headers = {"x-goog-api-key": self.key} if self.key else {}
        return headers, {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": self.tokens,
                "temperature": self.temperature,
            },
        }

    def extract(self, data):
        try:
            if self.protocol == "openai":
                parts = data["choices"][0]["message"]["content"]
            else:
                parts = data["candidates"][0]["content"]["parts"]
            if isinstance(parts, list):
                parts = "".join(
                    p["text"]
                    for p in parts
                    if isinstance(p, dict)
                    and not p.get("thought")
                    and isinstance(p.get("text"), str)
                )
            if isinstance(parts, str) and parts.strip():
                if self.key and len(self.key) >= 8 and self.key in parts:
                    raise DirectError("返回内容包含敏感凭据，已停止输出。")
                return parts.strip()
        except (KeyError, TypeError, IndexError):
            pass
        raise DirectError("接口未返回有效文本，请核对协议、模型和输入能力。")


async def post(url, headers, payload, timeout):
    # No redirects or environment proxies. Never replay a paid request on failure.
    async with (
        aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=timeout),
            trust_env=False,
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as client,
        client.post(
            url, headers=headers, json=payload, allow_redirects=False
        ) as response,
    ):
        if response.status != 200:
            failure = DirectError(
                f"直连接口返回 HTTP {response.status}，请检查地址、权限和配额。"
            )
            failure.retry_after = response.headers.get("Retry-After")
            raise failure
        raw = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            if len(raw) + len(chunk) > 4 * 1024 * 1024:
                raise DirectError("直连响应过大。")
            raw.extend(chunk)
        return json.loads(raw)


def bridge_models(config):
    preferred = str(config.get("gpt_model") or "").strip()
    choices = config.get("gpt_models") or []
    if not isinstance(choices, list):
        raise DirectError("桥接模型清单格式无效。")
    models = list(
        dict.fromkeys(
            [
                m.strip()
                for m in [preferred, *choices]
                if isinstance(m, str) and m.strip()
            ]
        )
    )
    if len(models) > 64 or any(
        not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./:-]{0,149}", m) for m in models
    ):
        raise DirectError("请检查 GPT 模型 ID 和数量。")
    return models


def bridge_target(config, cfg):
    models = bridge_models(config)
    model = cfg.get("gpt_choice") or (models[0] if models else "")
    if not model or model not in models:
        raise DirectError("请先配置 GPT 兼容桥接地址和允许的模型。")
    # Never borrow the general endpoint's credential for another server.
    key = str(config.get("gpt_key") or os.environ.get("LUMINA_GPT_KEY") or "").strip()
    return Target.read(
        dict(
            direct_protocol="openai",
            direct_base=config.get("gpt_base", ""),
            direct_key=key,
            direct_model=model,
            direct_max_tokens=config.get("direct_max_tokens", 8192),
            direct_temperature=config.get("direct_temperature", 0.8),
        ),
        independent=True,
    )


def fallback_target(config, route):
    prefix, protocol, base = {
        "@studio": ("studio", "gemini", "https://generativelanguage.googleapis.com"),
        "@deepseek": ("deepseek", "openai", "https://api.deepseek.com/v1"),
    }[route]
    key = (
        os.environ.get("LUMINA_" + prefix.upper() + "_KEY")
        or str(config.get(prefix + "_key") or "")
    ).strip()
    model = str(config.get(prefix + "_model") or "").strip()
    if not key or not model:
        raise DirectError("请配置独立的备用密钥与模型 ID。")
    return Target.read(
        {
            "direct_protocol": protocol,
            "direct_base": base,
            "direct_model": model,
            "direct_key": key,
            "direct_max_tokens": config.get("direct_max_tokens", 8192),
            "direct_temperature": config.get("direct_temperature", 0.8),
        }
    )


class Direct:
    def __init__(self, host):
        self.h = host
        self.turns = OrderedDict()
        self.pending = {}
        self.gate = asyncio.Semaphore(4)
        self.probe = asyncio.Lock()
        self.tasks = set()

    def status(self):
        try:
            target = Target.read(self.h.config)
            return {"ready": True, "protocol": target.protocol, "model": target.model}
        except DirectError as exc:
            return {"ready": False, "error": str(exc)}

    def bridge_status(self):
        try:
            target = bridge_target(self.h.config, {})
            return dict(
                ready=True, models=bridge_models(self.h.config), model=target.model
            )
        except DirectError as exc:
            return dict(ready=False, models=[], error=str(exc))

    def identity(self, cfg=None):
        target = (
            bridge_target(self.h.config, cfg)
            if cfg and cfg.get("model_route") == "gpt"
            else Target.read(self.h.config)
        )
        return hashlib.sha256(
            json.dumps([target.protocol, target.url, target.model, target.key]).encode()
        ).digest()

    def providers(self):
        try:
            return sorted(
                {p.meta().id for p in self.h.context.get_all_providers() if p.meta().id}
            )
        except (AttributeError, TypeError):
            return []

    def validate(self, patch):
        if not isinstance(patch, dict):
            return
        if patch.get("model_route") == "gpt":
            bridge_target(self.h.config, patch)
        elif patch.get("model_route") == "direct":
            Target.read(self.h.config)
        elif (
            patch.get("model_route") == "native"
            and patch.get("provider_id") not in self.providers()
        ):
            raise DirectError("指定的 AstrBot 对话提供商不可用，请刷新后重选。")

    async def generate(
        self, prompt, system, images=None, turns=(), *, backup="", bridge=None
    ):
        if self.h.closed:
            raise DirectError("插件已停用。")
        target = (
            bridge_target(self.h.config, bridge)
            if bridge is not None
            else fallback_target(self.h.config, backup)
            if backup
            else Target.read(self.h.config)
        )
        headers, payload = target.request(system, prompt, images, turns)
        if bridge is not None:
            if bridge.get("gpt_effort"):
                payload["reasoning_effort"] = bridge["gpt_effort"]
            payload.pop("max_tokens", None)
            payload.pop("temperature", None)

        async def run():
            async with self.gate:
                return await post(target.url, headers, payload, self.h.timeout)

        job = asyncio.create_task(run())
        self.tasks.add(job)
        try:
            raw = await asyncio.wait_for(job, self.h.timeout)
            answer = target.extract(raw)
            metering.observe(raw)
            if bridge is not None and hasattr(bridge, "sid"):
                usage = raw.get("usage") or {}
                bridge.bridge_report = {
                    "model": target.model,
                    "effort": bridge.get("gpt_effort", ""),
                }
                if isinstance(usage, dict):
                    for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                        if type(usage.get(k)) is int and 0 <= usage[k] < 2**53:
                            bridge.bridge_report[k] = usage[k]
            return answer
        except DirectError:
            raise
        except TimeoutError:
            raise DirectError("直连超时，未自动重试。") from None
        except (aiohttp.ClientError, OSError):
            raise DirectError("无法连接直连接口，请检查网络。") from None
        except (ValueError, RecursionError):
            raise DirectError("直连响应格式不正确，请检查接口协议。") from None
        finally:
            self.tasks.discard(job)

    async def test(self):
        if self.probe.locked():
            raise DirectError("已有连接测试正在进行。")
        async with self.probe:
            await self.generate("仅回复 OK", "这是一次连接测试。")
        return "连接测试通过，接口已返回有效文字。"

    def forget(self, sid, uid=None):
        for key in list(self.turns):
            if key[0] == sid and (uid is None or key[1] in (uid, "@public")):
                self.turns.pop(key, None)
        for key, job in list(self.pending.items()):
            if key[0] == sid and (uid is None or key[1] == uid):
                job.cancel()

    async def close(self):
        jobs = [*self.tasks, *self.pending.values()]
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
        self.turns.clear()
        self.pending.clear()
        self.tasks.clear()

    def history(self, key, limit):
        now = monotonic()
        while self.turns and now - next(iter(self.turns.values()))[0] >= 3600:
            self.turns.popitem(last=False)
        if not limit:
            return []
        return self.turns.get(key, (0, []))[1][-limit:]

    def remember(self, key, limit, turns, text, answer):
        if limit:
            self.turns[key] = (
                monotonic(),
                (turns + [(text[:2400], answer[:2400])])[-limit:],
            )
            self.turns.move_to_end(key)
            while len(self.turns) > 128:
                self.turns.popitem(last=False)
