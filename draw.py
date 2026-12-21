"""Optional autonomous image generation: universal HTTP API + auto-detected local ComfyUI/MOSS."""

import asyncio
import base64
import copy
import ipaddress
import json
import os
import random
import re
import time
from datetime import datetime
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import aiohttp

VALID_ASPECTS = {"1:1", "16:9", "9:16", "4:3", "3:4"}
COMFY_DIMENSIONS = {
    "1:1": (768, 768),
    "16:9": (1024, 576),
    "9:16": (576, 1024),
    "4:3": (896, 672),
    "3:4": (672, 896),
}
OPENAI_SIZES = {
    "1:1": "1024x1024",
    "16:9": "1536x1024",
    "9:16": "1024x1536",
    "4:3": "1536x1024",
    "3:4": "1024x1536",
}
_LOOPBACK_HOST = ".".join(("127", "0", "0", "1"))
AUTO_COMFYUI_URLS = tuple(f"http://{_LOOPBACK_HOST}:{port}" for port in (8188, 8189))
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_DRAWS_PER_REPLY = 3
MAX_LORAS_PER_DRAW = 3
DMD_LORA_RE = re.compile(r"(?:8[-_ ]?steps?[-_ ]?dmd|dmd2?)", re.I)
DUPLICATE_LORA_NAMES = {"moss_ohwx_char_000001200.safetensors"}
PROBE_NODES = (
    "UNETLoader",
    "CLIPLoader",
    "VAELoader",
    "LoraLoaderModelOnly",
    "CheckpointLoaderSimple",
    "ModelAttentionBackend",
)
MODE_LABELS = {
    "auto": "自动优先",
    "comfyui_first": "本机 ComfyUI/MOSS → API 兜底",
    "api_first": "通用 API → 本机 ComfyUI/MOSS 兜底",
    "comfyui": "仅本机 ComfyUI/MOSS",
    "api": "仅通用生图 API",
}


class DrawError(ValueError):
    """Safe, user-facing error from the image generation layer."""


def _clean_text(raw):
    text = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", str(raw or ""))
    return " ".join(text.split()).strip()


def _parse_lora_list(raw_val):
    items = []
    seen = set()
    for token in re.split(r"[,，;；]", str(raw_val or "")):
        part = token.strip()
        if not part:
            continue
        name = part
        strength = 0.8
        m = re.fullmatch(r"(.+?)\s*[:：]\s*(-?\d+(?:\.\d+)?)", part)
        if m:
            name = m.group(1).strip()
            try:
                strength = float(m.group(2))
            except ValueError:
                strength = 0.8
        if not name or ".." in name or "/" in name or "\\" in name:
            continue
        clean = os.path.basename(name).strip()
        if not clean:
            continue
        if not clean.lower().endswith(".safetensors"):
            clean += ".safetensors"
        key = clean.lower()
        if key in seen:
            continue
        seen.add(key)
        clamped = round(max(-4.0, min(4.0, strength)), 2)
        items.append({"name": clean, "strength": clamped})
        if len(items) >= MAX_LORAS_PER_DRAW:
            break
    return items


def parse_draw_spec(raw):
    """Parse `[画图:比例|steps=...|cfg=...|seed=...|lora=...|描述]` into a draw spec dict."""
    body = _clean_text(raw)
    if not body or len(body) > 800:
        return None
    if re.search(r"https?://|file:///", body, re.I):
        return None
    aspect_ratio = "1:1"
    steps = None
    cfg = None
    seed = None
    loras = []
    prompt = body

    if "|" in body or "｜" in body:
        parts = [p.strip() for p in re.split(r"[|｜]", body)]
        idx = 0
        while idx < len(parts) - 1:
            seg = parts[idx]
            if seg in VALID_ASPECTS:
                aspect_ratio = seg
                idx += 1
                continue
            kv = re.fullmatch(r"(steps|cfg|guidance|seed|lora|loras)\s*=\s*(.+)", seg, re.I)
            if not kv:
                break
            key = kv.group(1).lower()
            val = kv.group(2).strip()
            if key == "steps":
                try:
                    steps = max(8, min(60, int(round(float(val)))))
                except ValueError:
                    pass
            elif key in ("cfg", "guidance"):
                try:
                    cfg = round(max(1.0, min(8.0, float(val))), 2)
                except ValueError:
                    pass
            elif key == "seed":
                try:
                    seed = max(0, min(2_147_483_647, int(val)))
                except ValueError:
                    pass
            elif key in ("lora", "loras"):
                parsed_loras = _parse_lora_list(val)
                if parsed_loras:
                    loras = parsed_loras
            idx += 1
        prompt = " | ".join(p for p in parts[idx:] if p).strip()
    else:
        match = re.fullmatch(r"(1:1|16:9|9:16|4:3|3:4)\s*[:：,，]\s*(.+)", body)
        if match and match.group(1) in VALID_ASPECTS:
            aspect_ratio = match.group(1)
            prompt = match.group(2).strip()

    if len(prompt) < 2:
        return None
    spec = {"aspect_ratio": aspect_ratio, "prompt": prompt[:750]}
    if steps is not None:
        spec["steps"] = steps
    if cfg is not None:
        spec["cfg"] = cfg
    if seed is not None:
        spec["seed"] = seed
    if loras:
        spec["loras"] = loras
    return spec


def validate_draw_url(raw_url, *, allow_loopback_http=True):
    """Allow HTTPS remotes or loopback HTTP only; reject embedded credentials."""
    url = str(raw_url or "").strip()
    if not url or any(ord(c) < 33 for c in url) or any(c in url for c in "?#\\"):
        raise DrawError("请填写不含凭据或查询参数的合法地址。")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise DrawError("接口地址格式错误。") from exc
    if (
        not host
        or port == 0
        or parsed.username is not None
        or parsed.password is not None
        or "%" in parsed.netloc
    ):
        raise DrawError("接口地址无效，请勿在地址里添加密钥。")
    try:
        is_loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        is_loopback = host.lower() == "localhost"
    if parsed.scheme == "https":
        pass
    elif allow_loopback_http and parsed.scheme == "http" and is_loopback:
        pass
    else:
        raise DrawError("远程接口必须使用 HTTPS，仅本机回环地址允许 HTTP。")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))


def _extract_combo_choices(node_info, field_name):
    """Extract string options list from a ComfyUI `/object_info/{Node}` response."""
    try:
        required = node_info.get("input", {}).get("required", {})
        spec = required.get(field_name)
        if isinstance(spec, list) and spec and isinstance(spec[0], list):
            return [str(x) for x in spec[0] if isinstance(x, str)]
    except Exception:
        pass
    return []


def _pick_preferred(items, keywords, preferred_tags=()):
    matches = [name for name in items if any(kw in name.lower() for kw in keywords)]
    if not matches:
        return ""
    for tag in preferred_tags:
        for name in matches:
            if tag in name.lower():
                return name
    return matches[0]


def detect_comfyui_capabilities(stats, object_info_map):
    """Pure detector for GPU, MOSS-Image components, and standard checkpoints."""
    info = object_info_map if isinstance(object_info_map, dict) else {}
    gpu = ""
    vram_gb = 0.0
    devices = (stats or {}).get("devices") if isinstance(stats, dict) else None
    if isinstance(devices, list) and devices:
        dev = devices[0] if isinstance(devices[0], dict) else {}
        gpu = str(dev.get("name") or "")[:80]
        vram_total = dev.get("vram_total")
        if isinstance(vram_total, (int, float)) and vram_total > 0:
            vram_gb = round(vram_total / (1024**3), 1)

    unets = _extract_combo_choices(info.get("UNETLoader") or {}, "unet_name")
    clips = _extract_combo_choices(info.get("CLIPLoader") or {}, "clip_name")
    clip_types = _extract_combo_choices(info.get("CLIPLoader") or {}, "type")
    vaes = _extract_combo_choices(info.get("VAELoader") or {}, "vae_name")
    loras = _extract_combo_choices(info.get("LoraLoaderModelOnly") or {}, "lora_name")
    checkpoints = _extract_combo_choices(
        info.get("CheckpointLoaderSimple") or {}, "ckpt_name"
    )
    has_attn = bool(info.get("ModelAttentionBackend"))

    moss_unet = _pick_preferred(unets, ("moss",), ("sft", "int8"))
    moss_clip = _pick_preferred(clips, ("qwen",), ("int8", "9b"))
    moss_vae = _pick_preferred(vaes, ("flux2", "ae."), ("flux2",))
    moss_type_ok = (not clip_types) or ("moss_image" in clip_types)
    moss_dmd = ""
    for lora in loras:
        low = lora.lower()
        if "moss" in low and ("dmd" in low or "8step" in low or "8-step" in low):
            moss_dmd = lora
            if "latest" in low:
                break

    moss_ready = bool(moss_unet and moss_clip and moss_vae and moss_type_ok)
    if moss_ready:
        engine = "moss"
        engine_label = "本机 MOSS-Image" + (" (DMD 8步)" if moss_dmd else "")
    elif checkpoints:
        engine = "checkpoint"
        engine_label = f"本机 ComfyUI ({checkpoints[0][:28]})"
    else:
        engine = "none"
        engine_label = "ComfyUI 在线（未检测到可用模型）"

    return {
        "engine": engine,
        "engine_label": engine_label,
        "gpu": gpu,
        "vram_gb": vram_gb,
        "moss_ready": moss_ready,
        "checkpoints_count": len(checkpoints),
        "loras_count": len(loras),
        "models": {
            "unet": moss_unet,
            "clip": moss_clip,
            "vae": moss_vae,
            "dmd_lora": moss_dmd,
            "loras": list(loras),
            "checkpoint": checkpoints[0] if checkpoints else "",
            "has_attention_backend": has_attn,
        },
    }


def _node_ref_id(ref):
    if isinstance(ref, list) and ref and isinstance(ref[0], (str, int)):
        return str(ref[0])
    return ""


def _resolve_requested_loras(requested, available, *, skip_dmd=True):
    if not requested or not available:
        return []
    by_exact = {str(name).lower(): str(name) for name in available}
    by_base = {}
    for name in available:
        s = str(name)
        by_base.setdefault(os.path.basename(s.replace("\\", "/")).lower(), s)
    resolved = []
    seen = set()
    for item in requested:
        if not isinstance(item, dict):
            continue
        raw_name = str(item.get("name") or "").strip()
        if not raw_name:
            continue
        low = raw_name.lower()
        base = os.path.basename(raw_name.replace("\\", "/")).lower()
        matched = by_exact.get(low) or by_base.get(base)
        if not matched:
            continue
        m_low = matched.lower()
        m_base = os.path.basename(matched.replace("\\", "/")).lower()
        if m_low in seen or m_base in DUPLICATE_LORA_NAMES:
            continue
        if skip_dmd and DMD_LORA_RE.search(m_base):
            continue
        try:
            strength = max(-4.0, min(4.0, float(item.get("strength", 0.8))))
        except (TypeError, ValueError):
            strength = 0.8
        seen.add(m_low)
        resolved.append({"name": matched, "strength": strength})
        if len(resolved) >= MAX_LORAS_PER_DRAW:
            break
    return resolved


def patch_comfyui_workflow(template, prompt, aspect_ratio="1:1", *, steps=None, cfg=None, seed=None):
    """Deep-copy a ComfyUI API workflow JSON and inject prompt, size, seed, steps, and cfg."""
    if not isinstance(template, dict) or not template:
        raise DrawError("自定义 ComfyUI 工作流 JSON 必须是包含节点的非空对象。")
    wf = copy.deepcopy(template)
    width, height = COMFY_DIMENSIONS.get(aspect_ratio, COMFY_DIMENSIONS["1:1"])
    eff_seed = int(seed) if seed is not None else random.randint(1, 2_147_483_647)

    sampler_nodes = []
    for nid, node in wf.items():
        if not isinstance(node, dict):
            continue
        ctype = str(node.get("class_type") or "")
        if ctype in (
            "KSampler",
            "KSamplerAdvanced",
            "SamplerCustom",
            "SamplerCustomAdvanced",
        ):
            sampler_nodes.append((str(nid), node))

    patched_prompt = False
    for _, node in sampler_nodes:
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        pos_id = _node_ref_id(inputs.get("positive"))
        if pos_id and pos_id in wf:
            pnode = wf[pos_id]
            pinputs = pnode.get("inputs") if isinstance(pnode, dict) else None
            if isinstance(pinputs, dict) and "text" in pinputs:
                pinputs["text"] = prompt
                patched_prompt = True
        lat_id = _node_ref_id(inputs.get("latent_image"))
        if lat_id and lat_id in wf:
            lnode = wf[lat_id]
            linputs = lnode.get("inputs") if isinstance(lnode, dict) else None
            if isinstance(linputs, dict) and "width" in linputs and "height" in linputs:
                linputs["width"] = width
                linputs["height"] = height
        if isinstance(inputs.get("seed"), int):
            inputs["seed"] = eff_seed
        if steps is not None and "steps" in inputs:
            inputs["steps"] = int(steps)
        if cfg is not None and "cfg" in inputs:
            inputs["cfg"] = float(cfg)

    if not patched_prompt:
        for node in wf.values():
            if not isinstance(node, dict) or node.get("class_type") != "CLIPTextEncode":
                continue
            title = str((node.get("_meta") or {}).get("title") or "").lower()
            inputs = node.get("inputs")
            if isinstance(inputs, dict) and ("positive" in title or "正向" in title):
                inputs["text"] = prompt
                patched_prompt = True
                break
    if not patched_prompt:
        for node in wf.values():
            if not isinstance(node, dict) or node.get("class_type") != "CLIPTextEncode":
                continue
            inputs = node.get("inputs")
            if isinstance(inputs, dict) and "text" in inputs:
                inputs["text"] = prompt
                patched_prompt = True
                break
    if not patched_prompt:
        raise DrawError("自定义 ComfyUI 工作流中未找到可写入提示词的 CLIPTextEncode 节点。")

    for node in wf.values():
        if not isinstance(node, dict):
            continue
        ctype = str(node.get("class_type") or "")
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        if "LatentImage" in ctype and "width" in inputs and "height" in inputs:
            inputs["width"] = width
            inputs["height"] = height
        elif ctype == "SeedNode" and "seed" in inputs:
            inputs["seed"] = eff_seed
        elif ctype == "RandomNoise" and "noise_seed" in inputs:
            inputs["noise_seed"] = eff_seed
        elif ctype == "SaveImage":
            inputs["filename_prefix"] = f"Lumina/{uuid4().hex[:8]}"

    return wf


def build_moss_workflow(
    models,
    prompt,
    aspect_ratio="1:1",
    *,
    steps=None,
    cfg=None,
    seed=None,
    loras=None,
):
    """Build a MOSS-Image ComfyUI API workflow from auto-detected model names."""
    width, height = COMFY_DIMENSIONS.get(aspect_ratio, COMFY_DIMENSIONS["1:1"])
    eff_seed = int(seed) if seed is not None else random.randint(1, 2_147_483_647)
    dmd = models.get("dmd_lora") or ""
    has_attn = bool(models.get("has_attention_backend"))

    wf = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": models["unet"],
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": models["clip"],
                "type": "moss_image",
                "device": "default",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": models["vae"]},
        },
        "4": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": prompt, "clip": ["2", 0]},
        },
        "5": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "worst quality, low quality, bad anatomy, malformed hands, extra fingers, watermark, logo, text",
                "clip": ["2", 0],
            },
        },
    }
    model_ref = ["1", 0]
    if has_attn:
        wf["17"] = {
            "class_type": "ModelAttentionBackend",
            "inputs": {"attention": "pytorch attention", "model": model_ref},
        }
        model_ref = ["17", 0]
    wf["6"] = {
        "class_type": "ModelSamplingAuraFlow",
        "inputs": {"shift": 5, "sampling": "flow", "model": model_ref},
    }
    model_ref = ["6", 0]
    resolved_loras = _resolve_requested_loras(loras, models.get("loras") or [], skip_dmd=True)
    for i, item in enumerate(resolved_loras):
        nid = str(20 + i)
        wf[nid] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "lora_name": item["name"],
                "strength_model": item["strength"],
                "model": model_ref,
            },
        }
        model_ref = [nid, 0]
    if steps is not None and int(steps) >= 16:
        use_dmd = False
        eff_steps = int(steps)
        cfg_val = float(cfg) if cfg is not None else 3
    elif dmd:
        use_dmd = True
        eff_steps = int(steps) if steps is not None else 8
        cfg_val = float(cfg) if cfg is not None else 1
    else:
        use_dmd = False
        eff_steps = int(steps) if steps is not None else 20
        cfg_val = float(cfg) if cfg is not None else 4
    if use_dmd and dmd:
        wf["7"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "lora_name": dmd,
                "strength_model": 0.7,
                "model": model_ref,
            },
        }
        model_ref = ["7", 0]
    wf["8"] = {
        "class_type": "EmptyFlux2LatentImage",
        "inputs": {"width": width, "height": height, "batch_size": 1},
    }
    wf["9"] = {"class_type": "SeedNode", "inputs": {"seed": eff_seed}}
    wf["10"] = {
        "class_type": "KSampler",
        "inputs": {
            "seed": ["9", 0],
            "steps": eff_steps,
            "cfg": cfg_val,
            "sampler_name": "euler",
            "scheduler": "simple",
            "denoise": 1,
            "model": model_ref,
            "positive": ["4", 0],
            "negative": ["5", 0],
            "latent_image": ["8", 0],
        },
    }
    wf["11"] = {
        "class_type": "VAEDecode",
        "inputs": {"samples": ["10", 0], "vae": ["3", 0]},
    }
    wf["12"] = {
        "class_type": "SaveImage",
        "inputs": {
            "filename_prefix": f"Lumina/{uuid4().hex[:8]}",
            "images": ["11", 0],
        },
    }
    return wf


def build_checkpoint_workflow(
    checkpoint_name,
    prompt,
    aspect_ratio="1:1",
    *,
    steps=None,
    cfg=None,
    seed=None,
    loras=None,
    available_loras=None,
):
    """Build a standard ComfyUI txt2img API workflow for CheckpointLoaderSimple."""
    width, height = COMFY_DIMENSIONS.get(aspect_ratio, COMFY_DIMENSIONS["1:1"])
    eff_seed = int(seed) if seed is not None else random.randint(1, 2_147_483_647)
    eff_steps = int(steps) if steps is not None else 20
    eff_cfg = float(cfg) if cfg is not None else 7
    wf = {
        "1": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": checkpoint_name},
        },
        "2": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": prompt, "clip": ["1", 1]},
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": "worst quality, low quality, bad anatomy, watermark, text",
                "clip": ["1", 1],
            },
        },
        "4": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
        },
    }
    model_ref = ["1", 0]
    resolved_loras = _resolve_requested_loras(loras, available_loras or [], skip_dmd=True)
    for i, item in enumerate(resolved_loras):
        nid = str(20 + i)
        wf[nid] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "lora_name": item["name"],
                "strength_model": item["strength"],
                "model": model_ref,
            },
        }
        model_ref = [nid, 0]
    wf["5"] = {
        "class_type": "KSampler",
        "inputs": {
            "seed": eff_seed,
            "steps": eff_steps,
            "cfg": eff_cfg,
            "sampler_name": "euler",
            "scheduler": "normal",
            "denoise": 1,
            "model": model_ref,
            "positive": ["2", 0],
            "negative": ["3", 0],
            "latent_image": ["4", 0],
        },
    }
    wf["6"] = {
        "class_type": "VAEDecode",
        "inputs": {"samples": ["5", 0], "vae": ["1", 2]},
    }
    wf["7"] = {
        "class_type": "SaveImage",
        "inputs": {
            "filename_prefix": f"Lumina/{uuid4().hex[:8]}",
            "images": ["6", 0],
        },
    }
    return wf


def resolve_order(mode, comfy_online, api_ready):
    """Resolve provider attempt order from mode and detected availability."""
    key = str(mode or "auto").strip().lower()
    if key == "comfyui_first":
        return ["comfyui", "api"]
    if key == "api_first":
        return ["api", "comfyui"]
    if key == "comfyui":
        return ["comfyui"]
    if key == "api":
        return ["api"]
    if comfy_online:
        return ["comfyui", "api"] if api_ready else ["comfyui"]
    if api_ready:
        return ["api", "comfyui"]
    return ["comfyui", "api"]


class DrawLimiter:
    """Per-user cooldown and daily cap with admin bypass and queue ceiling."""

    def __init__(self, host, *, max_queue=6):
        self.host = host
        self.max_queue = max_queue
        self._users = {}
        self.running = 0
        self.queued = 0

    def _day(self):
        zone = getattr(self.host, "zone", None)
        return datetime.now(zone).strftime("%Y-%m-%d")

    def reserve(
        self,
        uid,
        *,
        is_admin=False,
        cooldown_sec=0,
        daily_limit=0,
        bypass_cooldown=False,
    ):
        if self.queued >= self.max_queue:
            return False, f"当前画图队列已满（最多排队 {self.max_queue} 张），请稍后再试。"
        uid = str(uid or "").strip()
        if is_admin or not uid:
            return True, ""
        now = time.time()
        day = self._day()
        rec = self._users.get(uid)
        if not rec or rec["day"] != day:
            rec = {"day": day, "count": 0, "last": 0.0}
            self._users[uid] = rec
        if not bypass_cooldown and cooldown_sec > 0 and rec["last"] > 0:
            wait = int(cooldown_sec - (now - rec["last"]))
            if wait > 0:
                return False, f"画图冷却中，请 {wait} 秒后再试。"
        if daily_limit > 0 and rec["count"] >= daily_limit:
            return False, f"今日画图次数已达上限（{daily_limit} 张）。"
        rec["count"] += 1
        rec["last"] = now
        return True, ""

    def refund(self, uid):
        uid = str(uid or "").strip()
        rec = self._users.get(uid)
        if rec and rec["count"] > 0:
            rec["count"] -= 1
            rec["last"] = 0.0


def _guess_mime(filename, content_type=""):
    ct = str(content_type or "").lower()
    if "jpeg" in ct or "jpg" in ct:
        return "image/jpeg"
    if "webp" in ct:
        return "image/webp"
    if "png" in ct:
        return "image/png"
    low = str(filename or "").lower()
    if low.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if low.endswith(".webp"):
        return "image/webp"
    return "image/png"


class DrawManager:
    def __init__(self, host):
        self.h = host
        self._lock = asyncio.Lock()
        self._tasks = set()
        self._session = None
        self._probe_cache = None
        self._probe_at = 0.0
        self.limiter = DrawLimiter(host)

    def _cfg(self):
        return getattr(self.h, "config", None) or {}

    def _timeout(self):
        raw = self._cfg().get("draw_timeout", 180)
        return max(30, min(300, raw)) if type(raw) is int else 180

    async def _http(self):
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self):
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    def api_status(self):
        cfg = self._cfg()
        protocol = str(cfg.get("draw_api_protocol") or "openai").strip().lower()
        if protocol not in ("openai", "gemini"):
            protocol = "openai"
        raw_base = str(cfg.get("draw_api_base") or "").strip()
        model = str(cfg.get("draw_api_model") or "").strip()
        size = str(cfg.get("draw_api_size") or "1K").strip().upper()
        if size not in ("1K", "2K", "4K"):
            size = "1K"
        key = str(cfg.get("draw_api_key") or "").strip() or os.environ.get(
            "LUMINA_DRAW_API_KEY", ""
        ).strip()

        if not model:
            return {
                "ready": False,
                "protocol": protocol,
                "model": "",
                "size": size,
                "error": "未填写生图 API 模型 ID",
            }
        if not raw_base and protocol == "gemini":
            raw_base = "https://generativelanguage.googleapis.com"
        if not raw_base:
            return {
                "ready": False,
                "protocol": protocol,
                "model": model,
                "size": size,
                "error": "未填写生图 API 接口地址",
            }
        try:
            url = validate_draw_url(raw_base)
        except DrawError as exc:
            return {
                "ready": False,
                "protocol": protocol,
                "model": model,
                "size": size,
                "error": str(exc),
            }
        if not key and not url.startswith("http://"):
            return {
                "ready": False,
                "protocol": protocol,
                "model": model,
                "size": size,
                "error": "未配置 API 密钥（或环境变量 LUMINA_DRAW_API_KEY）",
            }
        return {
            "ready": True,
            "protocol": protocol,
            "base": url,
            "model": model,
            "size": size,
            "error": "",
        }

    def custom_workflow(self):
        raw = str(self._cfg().get("draw_comfyui_workflow") or "").strip()
        if not raw:
            return None, ""
        try:
            data = json.loads(raw)
        except Exception:
            return None, "自定义 ComfyUI 工作流 JSON 解析失败"
        if not isinstance(data, dict) or not data:
            return None, "自定义 ComfyUI 工作流 JSON 必须是包含节点的非空对象"
        return data, ""

    async def probe_comfyui(self, *, force=False):
        now = time.monotonic()
        if not force and self._probe_cache and now - self._probe_at < 60:
            return self._probe_cache

        raw_url = str(self._cfg().get("draw_comfyui_url") or "").strip()
        workflow, wf_err = self.custom_workflow()
        if raw_url:
            try:
                candidates = [validate_draw_url(raw_url)]
            except DrawError as exc:
                result = {
                    "online": False,
                    "checked": True,
                    "url": "",
                    "engine": "none",
                    "engine_label": "地址无效",
                    "gpu": "",
                    "vram_gb": 0.0,
                    "moss_ready": False,
                    "custom_workflow_ready": bool(workflow),
                    "checkpoints_count": 0,
                    "models": {},
                    "error": str(exc),
                    "checked_at": int(time.time()),
                }
                self._probe_cache, self._probe_at = result, now
                return result
        else:
            candidates = list(AUTO_COMFYUI_URLS)

        session = await self._http()
        last_err = ""
        for base in candidates:
            try:
                async with session.get(
                    f"{base}/system_stats",
                    timeout=aiohttp.ClientTimeout(total=2.5),
                ) as resp:
                    if resp.status != 200:
                        last_err = f"HTTP {resp.status}"
                        continue
                    stats = await resp.json(content_type=None)
            except Exception as exc:
                last_err = type(exc).__name__
                continue

            info_map = {}
            for node in PROBE_NODES:
                try:
                    async with session.get(
                        f"{base}/object_info/{node}",
                        timeout=aiohttp.ClientTimeout(total=3.0),
                    ) as resp:
                        if resp.status == 200:
                            body = await resp.json(content_type=None)
                            if isinstance(body, dict) and node in body:
                                info_map[node] = body[node]
                except Exception:
                    continue

            caps = detect_comfyui_capabilities(stats, info_map)
            if workflow and caps["engine"] == "none":
                caps["engine"] = "custom_workflow"
                caps["engine_label"] = "本机 ComfyUI（自定义工作流）"
            result = {
                "online": True,
                "checked": True,
                "url": base,
                **caps,
                "custom_workflow_ready": bool(workflow),
                "workflow_error": wf_err,
                "error": "",
                "checked_at": int(time.time()),
            }
            self._probe_cache, self._probe_at = result, now
            return result

        result = {
            "online": False,
            "checked": True,
            "url": candidates[0] if raw_url and candidates else "",
            "engine": "none",
            "engine_label": "未检测到本机 ComfyUI / MOSS",
            "gpu": "",
            "vram_gb": 0.0,
            "moss_ready": False,
            "custom_workflow_ready": bool(workflow),
            "workflow_error": wf_err,
            "checkpoints_count": 0,
            "models": {},
            "error": f"未连接（{last_err or '无响应'}）",
            "checked_at": int(time.time()),
        }
        self._probe_cache, self._probe_at = result, now
        return result

    def status(self):
        api = self.api_status()
        comfy = self._probe_cache or {
            "online": False,
            "checked": False,
            "url": "",
            "engine": "none",
            "engine_label": "尚未检测（点下方按钮检测）",
            "gpu": "",
            "vram_gb": 0.0,
            "moss_ready": False,
            "checkpoints_count": 0,
            "error": "",
        }
        workflow, wf_err = self.custom_workflow()
        return {
            "api": {
                "ready": api["ready"],
                "protocol": api["protocol"],
                "model": api["model"],
                "size": api["size"],
                "error": api["error"],
            },
            "comfyui": {
                "online": comfy.get("online", False),
                "checked": comfy.get("checked", False),
                "url": comfy.get("url", ""),
                "engine": comfy.get("engine", "none"),
                "engine_label": comfy.get("engine_label", ""),
                "gpu": comfy.get("gpu", ""),
                "vram_gb": comfy.get("vram_gb", 0.0),
                "moss_ready": comfy.get("moss_ready", False),
                "custom_workflow_ready": bool(workflow),
                "workflow_error": wf_err,
                "checkpoints_count": comfy.get("checkpoints_count", 0),
                "loras_count": comfy.get("loras_count", 0),
                "error": comfy.get("error", ""),
            },
            "running": self.limiter.running,
            "queued": self.limiter.queued,
        }

    def available_loras(self):
        models = (self._probe_cache or {}).get("models") or {}
        raw = models.get("loras") or []
        out = []
        seen = set()
        for name in raw:
            s = str(name or "").strip()
            if not s:
                continue
            base = os.path.basename(s.replace("\\", "/")).lower()
            if base in seen or base in DUPLICATE_LORA_NAMES or DMD_LORA_RE.search(base):
                continue
            seen.add(base)
            out.append(s)
        return out

    def prompt_hint(self, cfg):
        if not cfg.get("draw_enabled"):
            return ""
        lines = [
            "你现在具备真实画图/生图能力！当对方请你画图、创作插画/头像/场景，或配一张图特别应景时，"
            "可在回复正文末尾附带隐形标签 [画图:详细的画面描述] 或 [画图:16:9|详细的画面描述]"
            "（支持 1:1、16:9、9:16、4:3、3:4；系统会自动剥离并在后台画好发到聊天里）。",
            "进阶参数（可选，本机 ComfyUI/MOSS 支持）：[画图:比例|steps=步数|cfg=强度|seed=种子|lora=文件名:强度,文件名2:强度|详细画面描述]"
            "（steps 8–60，cfg 1–8，最多叠加 3 个 LoRA；MOSS 步数 ≥16 且未指定 cfg 时会自动卸下加速 LoRA 走 CFG 3 精修）。",
        ]
        loras = self.available_loras()
        if loras:
            sample = loras[:30]
            lines.append(
                "当前本机检测到的可用 LoRA（按需选用，角色类 LoRA 仅明确点名该角色时才挂，画自己或其他角色切勿误挂）："
                + "、".join(sample)
                + (f" 等共 {len(loras)} 个" if len(loras) > 30 else "")
            )
        lines.append(
            "规则：平时单画 1 张即可，对方要求一次画多张/不同姿势或视角时，每次回复最多可带 3 个 [画图:...] 标签"
            "（后台会按顺序画好一张发一张）；若画的是你自己，请保持你当前人设里的外观特征；"
            "不要在正文里声称不能画图，也不要把标签念出来；普通聊天没要求画图时不要乱画。"
        )
        return "\n".join(lines)

    def format_status_text(self, cfg, probe=None):
        st = self.status()
        c = probe or st["comfyui"]
        a = st["api"]
        mode = cfg.get("draw_mode", "auto")
        cd = int(cfg.get("draw_cooldown", 0) or 0)
        dl = int(cfg.get("draw_daily_limit", 0) or 0)
        limit_text = (
            "全员不限次数与冷却"
            if cd <= 0 and dl <= 0
            else f"管理员不限；普通用户冷却 {f'{cd}s' if cd > 0 else '不限'} / 每日 {f'{dl} 张' if dl > 0 else '不限'}"
        )
        lines = [
            f"🎨 自主生图：{'已开启' if cfg.get('draw_enabled') else '已关闭'}",
            f"• 通道模式：{MODE_LABELS.get(mode, mode)}",
            "• 本机 ComfyUI/MOSS："
            + (
                f"在线 · {c.get('engine_label')} ({c.get('url')})"
                + (
                    f" · {c['gpu']} {c['vram_gb']}GB"
                    if c.get("gpu") and c.get("vram_gb")
                    else ""
                )
                + (
                    f" · LoRA {c['loras_count']} 个"
                    if c.get("loras_count", 0) > 0
                    else ""
                )
                if c.get("online")
                else f"离线（{c.get('error') or '未检测到'}）"
            ),
            "• 通用 API："
            + (
                f"就绪（{a['protocol']} · {a['model']}）"
                if a.get("ready")
                else f"未配置（{a.get('error') or '待填写'}）"
            ),
            f"• 限流规则：{limit_text}",
            f"• 当前队列：执行中 {st['running']} / 排队 {st['queued']}",
        ]
        if cfg.get("draw_enabled"):
            lines.append("• 用法：lumina 画图 <画面描述>（可加比例/steps/cfg/seed/lora 前缀如 16:9|海边星空）")
        return "\n".join(lines)

    async def _read_bounded_bytes(self, resp):
        chunks = []
        total = 0
        async for chunk in resp.content.iter_chunked(65536):
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                raise DrawError("返回图片超过 10 MB 上限，已放弃下载。")
            chunks.append(chunk)
        return b"".join(chunks)

    async def _generate_comfyui(
        self,
        prompt,
        aspect_ratio,
        *,
        steps=None,
        cfg=None,
        seed=None,
        loras=None,
    ):
        started = time.monotonic()
        probe = await self.probe_comfyui(force=not bool(self._probe_cache))
        if not probe.get("online"):
            raise DrawError(probe.get("error") or "本机 ComfyUI 未在线")
        workflow_tpl, wf_err = self.custom_workflow()
        if wf_err:
            raise DrawError(wf_err)
        if workflow_tpl:
            workflow = patch_comfyui_workflow(
                workflow_tpl, prompt, aspect_ratio, steps=steps, cfg=cfg, seed=seed
            )
            label = "本机 ComfyUI（自定义工作流）"
        elif probe.get("moss_ready"):
            workflow = build_moss_workflow(
                probe["models"],
                prompt,
                aspect_ratio,
                steps=steps,
                cfg=cfg,
                seed=seed,
                loras=loras,
            )
            label = probe.get("engine_label") or "本机 MOSS-Image"
        elif probe.get("models", {}).get("checkpoint"):
            workflow = build_checkpoint_workflow(
                probe["models"]["checkpoint"],
                prompt,
                aspect_ratio,
                steps=steps,
                cfg=cfg,
                seed=seed,
                loras=loras,
                available_loras=probe.get("models", {}).get("loras") or [],
            )
            label = probe.get("engine_label") or "本机 ComfyUI"
        else:
            raise DrawError("ComfyUI 在线但未检测到可用模型，请配置自定义工作流或安装 MOSS/Checkpoint 模型")

        base = probe["url"]
        session = await self._http()
        client_id = f"lumina-{uuid4().hex[:8]}"
        async with session.post(
            f"{base}/prompt",
            json={"prompt": workflow, "client_id": client_id},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status != 200:
                detail = (await resp.text())[:240]
                raise DrawError(f"ComfyUI 提交失败 (HTTP {resp.status}): {detail}")
            submitted = await resp.json(content_type=None)
        prompt_id = str(submitted.get("prompt_id") or "")
        if not prompt_id:
            raise DrawError("ComfyUI 未返回 prompt_id")

        deadline = time.monotonic() + self._timeout()
        while time.monotonic() < deadline:
            await asyncio.sleep(1.2)
            async with session.get(
                f"{base}/history/{quote(prompt_id, safe='')}",
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    continue
                hist = await resp.json(content_type=None)
            entry = hist.get(prompt_id) if isinstance(hist, dict) else None
            if not isinstance(entry, dict):
                continue
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                raise DrawError("ComfyUI 工作流执行出错")
            outputs = entry.get("outputs") or {}
            for node_out in outputs.values():
                images = node_out.get("images") if isinstance(node_out, dict) else None
                if not images:
                    continue
                img = images[0]
                params = urlencode(
                    {
                        "filename": img.get("filename", ""),
                        "subfolder": img.get("subfolder", ""),
                        "type": img.get("type", "output"),
                    }
                )
                async with session.get(
                    f"{base}/view?{params}",
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as view_resp:
                    if view_resp.status != 200:
                        raise DrawError(f"ComfyUI 读取成图失败 (HTTP {view_resp.status})")
                    data = await self._read_bounded_bytes(view_resp)
                    mime = _guess_mime(
                        img.get("filename", ""), view_resp.headers.get("Content-Type", "")
                    )
                    return {
                        "ok": True,
                        "bytes": data,
                        "mime": mime,
                        "provider": "comfyui",
                        "provider_label": label,
                        "elapsed_ms": int((time.monotonic() - started) * 1000),
                    }
        raise DrawError("ComfyUI 等待出图超时")

    async def _generate_api(self, prompt, aspect_ratio):
        started = time.monotonic()
        st = self.api_status()
        if not st["ready"]:
            raise DrawError(st["error"] or "生图 API 未配置")
        cfg = self._cfg()
        key = str(cfg.get("draw_api_key") or "").strip() or os.environ.get(
            "LUMINA_DRAW_API_KEY", ""
        ).strip()
        session = await self._http()
        timeout = aiohttp.ClientTimeout(total=min(120, self._timeout()))

        if st["protocol"] == "gemini":
            base = st["base"]
            if "/models/" in base:
                base = base.split("/models/", 1)[0]
            if not base.endswith(("/v1beta", "/v1")):
                base += "/v1beta"
            model = st["model"].removeprefix("models/")
            url = f"{base}/models/{quote(model, safe='')}:generateContent"
            headers = {"Content-Type": "application/json"}
            if key:
                headers["x-goog-api-key"] = key
            payload = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseModalities": ["IMAGE"],
                    "imageConfig": {
                        "aspectRatio": aspect_ratio if aspect_ratio in VALID_ASPECTS else "1:1",
                        "imageSize": st["size"],
                    },
                },
            }
            async with session.post(url, json=payload, headers=headers, timeout=timeout) as resp:
                body = await resp.json(content_type=None)
                if resp.status != 200:
                    msg = (body.get("error") or {}).get("message") if isinstance(body, dict) else ""
                    raise DrawError(f"Gemini API 错误 ({resp.status}): {str(msg)[:200]}")
            parts = (((body or {}).get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            img_part = next(
                (p for p in parts if isinstance(p, dict) and (p.get("inlineData") or {}).get("data")),
                None,
            )
            if not img_part:
                raise DrawError("Gemini API 未返回图片数据")
            inline = img_part["inlineData"]
            raw_bytes = base64.b64decode(inline["data"])
            if len(raw_bytes) > MAX_IMAGE_BYTES:
                raise DrawError("返回图片超过 10 MB 上限")
            return {
                "ok": True,
                "bytes": raw_bytes,
                "mime": _guess_mime("", inline.get("mimeType") or "image/png"),
                "provider": "api",
                "provider_label": f"Gemini API ({model})",
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            }

        # OpenAI-compatible Images API
        base = st["base"]
        if not base.endswith("/images/generations"):
            base += "/images/generations"
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {
            "model": st["model"],
            "prompt": prompt,
            "size": OPENAI_SIZES.get(aspect_ratio, "1024x1024"),
            "n": 1,
        }
        async with session.post(base, json=payload, headers=headers, timeout=timeout) as resp:
            body = await resp.json(content_type=None)
            if resp.status != 200:
                msg = (body.get("error") or {}).get("message") if isinstance(body, dict) else ""
                raise DrawError(f"生图 API 错误 ({resp.status}): {str(msg)[:200]}")
        item = ((body or {}).get("data") or [{}])[0]
        if isinstance(item, dict) and item.get("b64_json"):
            raw_bytes = base64.b64decode(item["b64_json"])
            if len(raw_bytes) > MAX_IMAGE_BYTES:
                raise DrawError("返回图片超过 10 MB 上限")
            return {
                "ok": True,
                "bytes": raw_bytes,
                "mime": "image/png",
                "provider": "api",
                "provider_label": f"生图 API ({st['model']})",
                "elapsed_ms": int((time.monotonic() - started) * 1000),
            }
        if isinstance(item, dict) and item.get("url"):
            img_url = validate_draw_url(item["url"], allow_loopback_http=False)
            async with session.get(img_url, timeout=aiohttp.ClientTimeout(total=30)) as dl:
                if dl.status != 200:
                    raise DrawError(f"下载 API 成图失败 (HTTP {dl.status})")
                raw_bytes = await self._read_bounded_bytes(dl)
                mime = _guess_mime(img_url, dl.headers.get("Content-Type", ""))
                return {
                    "ok": True,
                    "bytes": raw_bytes,
                    "mime": mime,
                    "provider": "api",
                    "provider_label": f"生图 API ({st['model']})",
                    "elapsed_ms": int((time.monotonic() - started) * 1000),
                }
        raise DrawError("生图 API 未返回图片数据")

    async def generate(
        self,
        prompt,
        aspect_ratio="1:1",
        *,
        mode="auto",
        steps=None,
        cfg=None,
        seed=None,
        loras=None,
    ):
        clean = str(prompt or "").strip()
        if not clean:
            raise DrawError("画图描述不能为空")
        if mode in ("auto", "comfyui_first", "comfyui") and not self._probe_cache:
            await self.probe_comfyui()
        comfy_online = bool(self._probe_cache and self._probe_cache.get("online"))
        api_ready = self.api_status()["ready"]
        order = resolve_order(mode, comfy_online, api_ready)

        self.limiter.queued += 1
        try:
            async with self._lock:
                self.limiter.queued -= 1
                self.limiter.running += 1
                try:
                    errors = []
                    for provider in order:
                        try:
                            if provider == "comfyui":
                                return await self._generate_comfyui(
                                    clean,
                                    aspect_ratio,
                                    steps=steps,
                                    cfg=cfg,
                                    seed=seed,
                                    loras=loras,
                                )
                            return await self._generate_api(clean, aspect_ratio)
                        except Exception as exc:
                            errors.append(f"{provider}: {str(exc)[:180]}")
                    raise DrawError("全部生图通道均失败（" + "；".join(errors) + "）")
                finally:
                    self.limiter.running -= 1
        except Exception:
            if self.limiter.queued > 0 and not self._lock.locked():
                self.limiter.queued -= 1
            raise

    async def _send_onebot(self, bot_api, scope, message):
        _, group, peer, _, bot = scope
        if not bot_api or not hasattr(bot_api, "call_action"):
            return
        if group:
            await asyncio.wait_for(
                bot_api.call_action(
                    "send_group_msg",
                    group_id=int(peer),
                    self_id=int(bot),
                    message=message,
                ),
                20,
            )
        else:
            await asyncio.wait_for(
                bot_api.call_action(
                    "send_private_msg",
                    user_id=int(peer),
                    self_id=int(bot),
                    message=message,
                ),
                20,
            )

    def schedule_delivery(
        self,
        *,
        sid,
        scope,
        cfg,
        spec,
        bot_api,
        uid="",
        reply_msg_id="",
        notify_error=False,
        is_admin=False,
        bypass_cooldown=False,
    ):
        ok, reason = self.limiter.reserve(
            uid,
            is_admin=is_admin,
            cooldown_sec=cfg.get("draw_cooldown", 0),
            daily_limit=cfg.get("draw_daily_limit", 0),
            bypass_cooldown=bypass_cooldown,
        )
        if not ok:
            return False, reason

        async def _worker():
            try:
                res = await self.generate(
                    spec["prompt"],
                    spec.get("aspect_ratio", "1:1"),
                    mode=cfg.get("draw_mode", "auto"),
                    steps=spec.get("steps"),
                    cfg=spec.get("cfg"),
                    seed=spec.get("seed"),
                    loras=spec.get("loras"),
                )
                if self.h.closed:
                    return
                b64 = base64.b64encode(res["bytes"]).decode("ascii")
                msg = []
                if reply_msg_id:
                    msg.append({"type": "reply", "data": {"id": str(reply_msg_id)}})
                msg.append({"type": "image", "data": {"file": f"base64://{b64}"}})
                await self._send_onebot(bot_api, scope, msg)
                self.h.plus.archive.log(
                    sid,
                    f"生图完成 · {res['provider_label']} ({res['elapsed_ms'] / 1000:.1f}s)",
                )
            except asyncio.CancelledError:
                self.limiter.refund(uid)
                raise
            except Exception as exc:
                self.limiter.refund(uid)
                self.h.plus.archive.log(sid, f"生图失败 · {str(exc)[:140]}")
                if notify_error and not self.h.closed:
                    try:
                        err_msg = []
                        if reply_msg_id:
                            err_msg.append({"type": "reply", "data": {"id": str(reply_msg_id)}})
                        err_msg.append(
                            {
                                "type": "text",
                                "data": {"text": f"画图失败了：{str(exc)[:140]}"},
                            }
                        )
                        await self._send_onebot(bot_api, scope, err_msg)
                    except Exception:
                        pass

        task = asyncio.create_task(_worker())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True, "🎨 收到！正在画图，画好后马上发出来~"
