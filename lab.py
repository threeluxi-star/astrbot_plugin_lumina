"""Isolated OneBot simulation and a separate opt-in model-only probe."""

import asyncio
import json
import logging
import secrets
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

from .routing import Router
from .vision import decode, prepare


class VirtualContext:
    """Deliberately owns no references to a live bot, provider or persona database."""

    def __init__(self):
        self.registered_web_apis = []
        self.conversation_manager = self
        self.persona_manager = self
        self.mock = ""
        self.last = ""
        self.prompt = "你是一个喜欢天文的虚构测试角色。"
        self.instructions = ""

    def get_config(self, *args, **kwargs):
        return {
            "admins_id": ["10101"],
            "wake_prefix": ["/"],
            "plugin_set": ["*"],
            "provider_settings": {"enable": True},
        }

    async def get_curr_conversation_id(self, umo):
        return None

    def get_persona_v3_by_id(self, pid):
        return {"name": "模拟人格", "prompt": self.prompt}

    async def resolve_selected_persona(self, **kwargs):
        return "模拟人格", self.get_persona_v3_by_id("模拟人格"), None, False

    async def get_persona(self, pid):
        return SimpleNamespace(system_prompt=self.prompt)

    async def update_persona(self, pid, system_prompt):
        self.prompt = system_prompt
        return await self.get_persona(pid)

    async def get_all_personas(self):
        return [SimpleNamespace(persona_id="模拟人格", system_prompt=self.prompt)]

    async def get_current_chat_provider_id(self, umo):
        return "offline"

    def get_all_providers(self):
        return []

    async def llm_generate(self, **kw):
        system = kw["system_prompt"]
        text = kw["prompt"]
        self.instructions = system[-3000:]
        self.last = text[-1800:]
        out = self.mock or "这是一条模拟回复。"
        if "change" in system and "addition" in system:
            out = '{"change":true,"addition":"可以多用简短的口语。","reason":"模拟审核流程"}'
        elif "独立判断" in system or '"reply"' in system:
            out = '{"reply":true}'
        elif "experiences" in system:
            out = '{"summary":"模拟聊天的共同记录","experiences":["计划一起看星星"],"impressions":[]}'
        elif "完整人格" in system:
            out = json.dumps(
                {"content": self.prompt + "\n使用简短口语。", "summary": "缩短措辞"}
            )
        elif kw.get("image_urls"):
            labels = [
                {
                    "mood": "开心",
                    "style": "二次元",
                    "caption": "一张测试图片",
                    "collectMatch": True,
                }
                for _ in kw["image_urls"]
            ]
            out = json.dumps(
                {"labels": labels, "answer": self.mock or "模拟识图成功。"}
            )
        return SimpleNamespace(completion_text=out)


class Wire:
    def __init__(self):
        self.messages = []
        self.rows = deque(maxlen=45)
        self.card = []
        self.n = 0

    async def call_action(self, action, **kw):
        if action == "get_group_member_info":
            return {"card": "测试机器人"}
        if action == "get_msg":
            return next(
                (dict(x) for x in self.rows if x["message_id"] == kw.get("message_id")),
                None,
            )
        if action == "get_forward_msg":
            return {"messages": self.card}
        if action in ("get_group_msg_history", "get_friend_msg_history"):
            return {"messages": list(self.rows)}
        if action in ("send_group_msg", "send_private_msg"):
            self.out(kw.get("message", []))
        elif action == "group_poke":
            self.messages.append("〔回戳〕")
        else:
            raise ValueError("未模拟此操作。")
        self.n += 1
        return {"message_id": self.n}

    def out(self, parts):
        text = []
        for p in parts:
            kind = p["type"]
            data = p["data"]
            if kind == "text":
                text.append(data.get("text", ""))
            if kind == "image":
                text.append("〔发送表情〕")
            if kind == "at":
                text.append("@" + str(data["qq"]) + " ")
            if kind == "reply":
                text.append("〔引用〕")
        self.messages.append("".join(text))

    async def send_private_msg(self, **kwargs):
        self.out(kwargs["message"])

    async def send_group_msg(self, **kwargs):
        self.out(kwargs["message"])


class Sandbox:
    def __init__(self, cls):
        self.app = object.__new__(cls)
        self.app.context = VirtualContext()
        self.app.logger = logging.getLogger("lumina.lab")
        self.app.setup({}, Path(":memory:"), simulation=True)
        self.app.routes = []
        self.wire = Wire()
        self.last = time.monotonic()
        self.sequence = 1000
        self.hist = deque(maxlen=60)
        self.lock = asyncio.Lock()

    async def run(self, body):
        from aiocqhttp import Event
        from astrbot.api.platform import PlatformMetadata
        from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
            AiocqhttpMessageEvent,
        )
        from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_platform_adapter import (
            AiocqhttpAdapter,
        )

        class SandboxEvent(AiocqhttpMessageEvent):
            async def send(self, chain):
                await self.send_message(
                    bot=self.bot,
                    message_chain=chain,
                    event=self.message_obj.raw_message,
                    is_group=not self.is_private_chat(),
                    session_id=self.get_group_id() or self.get_sender_id(),
                )
                self._has_send_oper = True

        self.last = time.monotonic()
        kind = body.get("kind", "group")
        text = body.get("text", "")
        mock = body.get("mock", "")
        if kind not in (
            "group",
            "at",
            "private",
            "poke",
            "recall",
            "forward",
            "photo",
            "sticker",
            "join",
            "idle",
            "reflection",
            "command",
        ):
            raise ValueError("请选择模拟事件。")
        if any(not isinstance(v, str) or len(v) > 3000 for v in (text, mock)):
            raise ValueError("模拟输入最多 3000 字。")
        actor = body.get("actor", 1)
        if type(actor) is not int or not 1 <= actor <= 3:
            raise ValueError("请选择模拟发言人。")
        group = kind != "private"
        uid = 10100 + actor
        bot = 10999
        h = self.app
        h.context.mock = mock
        h.context.instructions = ""
        h.context.last = ""
        self.sequence += 1

        def part(value):
            return {"type": "text", "data": {"text": value}}

        msg = [part(text)] if text else []
        if kind == "forward":
            self.wire.card = [
                {
                    "message": [part(line)],
                    "sender": {"nickname": f"模拟成员{i % 3 + 1}"},
                }
                for i, line in enumerate(text.splitlines())
                if line
            ]
            msg = [
                {"type": "forward", "data": {"id": "demo"}},
                part("总结这份合并转发"),
            ]
        if kind in ("photo", "sticker"):
            data = body.get("image", "")
            if not isinstance(data, str) or len(data) > 2100000:
                raise ValueError("模拟图片请限制在 1.5 MiB 以内。")
            try:
                raw = decode(data)
                await asyncio.to_thread(prepare, raw)
            except Exception as exc:
                raise ValueError("无效的测试图片。") from exc
            msg.append(
                {
                    "type": "image",
                    "data": {
                        "file": "base64://" + data,
                        "sub_type": int(kind == "sticker"),
                    },
                }
            )
        if kind in ("at", "forward", "photo", "sticker"):
            msg.insert(0, {"type": "at", "data": {"qq": str(bot)}})
        src = {
            "post_type": "message",
            "message_type": "group" if group else "private",
            "sub_type": "normal" if group else "friend",
            "user_id": uid,
            "self_id": bot,
            "sender": {"user_id": uid, "nickname": f"成员{actor}"},
            "message_id": self.sequence,
            "time": int(time.time()),
            "message": msg,
        }
        if group:
            src["group_id"] = 10888
        if kind == "poke":
            src.update(
                post_type="notice", notice_type="notify", sub_type="poke", target_id=bot
            )
        if kind == "recall":
            prev = next(
                (
                    x
                    for x in reversed(self.wire.rows)
                    if x["user_id"] == uid and x["message_type"] == "group"
                ),
                None,
            )
            if not prev:
                raise ValueError("该成员还没有群消息可撤回。")
            self.wire.rows.remove(prev)
            src.update(
                post_type="notice",
                notice_type="group_recall",
                operator_id=uid,
                message_id=prev["message_id"],
            )
        self.wire.messages.clear()
        adapter = object.__new__(AiocqhttpAdapter)
        adapter.bot = self.wire
        msg_obj = await adapter.convert_message(Event.from_payload(src))
        event = SandboxEvent(
            msg_obj.message_str,
            msg_obj,
            PlatformMetadata("aiocqhttp", "Lumina Lab", "lab"),
            msg_obj.session_id,
            self.wire,
        )
        if actor == 1:
            event.role = "admin"
        scope = h.scope(event)
        if not scope:
            raise ValueError("模拟消息无效。")
        sid = scope[0]
        cfg, ver = h.store.settings(sid)
        if ver == 0:
            prefs = {
                "journal": True,
                "affinity": True,
                "memory": True,
                "auto_memory": True,
                "memory_tags": True,
                "vision": True,
                "learn": True,
                "auto_favorite": True,
                "stickers": True,
                "sticker_cool": 0,
                "segment": True,
                "delay_min_ms": 0,
                "delay_max_ms": 0,
                "reflect": True,
                "reflect_turns": 1,
            }
            if group:
                prefs.update(
                    listen=True,
                    mention=True,
                    echo=True,
                    poke=True,
                    recall=True,
                    join=True,
                    idle=True,
                    quote=True,
                    quiet_start=0,
                    quiet_end=0,
                )
            h.configure(sid, ver, prefs)
        h.control.touch(sid, event)
        event.is_at_or_wake_command = kind in (
            "at",
            "private",
            "forward",
            "photo",
            "sticker",
            "command",
        )
        event.is_wake = True
        if kind in ("join", "idle"):
            answer = await h.control.trigger(sid, kind)
            self.wire.messages.append(answer)
        elif kind == "reflection":
            self.wire.messages.append(await h.plus.reflect(sid, True))
        elif text.startswith("/lumina ") or kind == "command":
            cmd = text.removeprefix("/lumina ").strip()
            allowed = {
                "帮助",
                "状态",
                "好感",
                "人格列表",
                "表情列表",
                "发表情",
                "记住",
                "我的记忆",
                "忘记",
                "记忆",
                "存档",
                "读档",
                "分支",
                "重生",
                "上一句",
                "压缩",
                "新对话",
                "上下文",
                "回看",
                "清缓冲",
                "水群",
                "旁听",
            }
            if cmd.partition(" ")[0] not in allowed:
                raise ValueError("离线测试台不处理模型配置、审核或外部服务指令。")
            await h.command(event, cmd)
        else:
            if src["post_type"] == "message":
                self.wire.rows.append(src)
            if room := h.rooms.get(sid):
                room.sent.clear()
                room.last_auto = 0
            await h.observe(event)
            if not event.is_stopped() and event.is_at_or_wake_command:
                await h.direct_chat(event)
        if h.plus.work:
            await asyncio.gather(*list(h.plus.work.values()), return_exceptions=True)
        room = h.rooms.get(sid)
        profile = h.context.get_persona_v3_by_id(None)
        self.hist.append(
            {
                "actor": actor,
                "text": text or "〔事件〕",
                "kind": kind,
                "replies": list(self.wire.messages),
            }
        )
        return {
            "rows": list(self.hist),
            "context": h.context.instructions,
            "input": h.context.last,
            "buffer": len(room.lines) if room else 0,
            "memory": len(
                h.plus.archive.recall(sid, profile["name"], str(uid), "", 60)
            ),
            "clips": self.app.store.db.execute(
                "SELECT count(*) FROM clips WHERE scope=?", (sid,)
            ).fetchone()[0],
            "score": h.store.member(sid, 0, str(uid))["score"],
        }


class Lab:
    def __init__(self, host):
        self.h = host
        self.boxes = {}
        self.gate = asyncio.Lock()
        self.probe = asyncio.Lock()

    async def close(self):
        async with self.gate:
            for box in list(self.boxes.values()):
                async with box.lock:
                    await box.app.terminate()
            self.boxes.clear()

    async def dispatch(self, user, body):
        if body.get("action") == "lab_live":
            sid = body.get("scope")
            if not sid or body.get("confirm") is not True:
                raise ValueError("请确认会话和本次模型请求。")
            cfg, rev = self.h.store.settings(sid)
            self.h.plus.live(sid, body.get("rev"))
            text = body.get("text", "")
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 3000:
                raise ValueError("测试消息需为 1～3000 字。")
            umo = self.h.control.active.get(sid)
            _, _, peer, kind = self.h.store.origin(sid)
            if (
                not umo
                or not self.h.allowed(kind == "group", peer)
                or not await self.h.enabled(umo)
            ):
                raise ValueError("请先在允许的会话完成一次对话。")
            profile = await self.h.plus.identity(umo, cfg)
            system = profile["prompt"] if profile else "你是一个友好的对话助手。"
            turns = []
            if body.get("history") is True and profile and cfg["journal"]:
                turns = [
                    (q, a) for _, q, a in self.h.history.recent(sid, profile["name"], 6)
                ]
            self.h.plus.live(sid, rev)
            if self.probe.locked():
                raise ValueError("模型联调正在进行，请稍后再试。")
            async with self.probe:
                # Test requests never change production health or cooldowns.
                router = Router(self.h)
                router.paused = self.h.router.paused.copy()
                try:
                    answer = await router.generate(umo, cfg, text, system, turns=turns)
                    self.h.plus.live(sid, rev)
                    return {"answer": answer[:6000], "route": router.view(umo)}
                finally:
                    await router.close()
        token = body.get("token", "")
        if not isinstance(token, str) or (
            token
            and (len(token) != 24 or any(x not in "0123456789abcdef" for x in token))
        ):
            raise ValueError("模拟会话编号无效。")
        async with self.gate:
            if self.h.closed:
                raise ValueError("插件已停止。")
            if (
                body.get("reset") is True
                and (active := self.boxes.get((user, token)))
                and active.lock.locked()
            ):
                raise ValueError("该测试窗口还有进行中的请求，请稍后再清空。")
            for key, box in list(self.boxes.items()):
                if not box.lock.locked() and (
                    time.monotonic() - box.last > 1200
                    or (body.get("reset") is True and key == (user, token))
                ):
                    self.boxes.pop(key)
                    await box.app.terminate()
            if body.get("reset") is True:
                return {"token": "", "rows": []}
            box = self.boxes.get((user, token))
            if not box:
                if len(self.boxes) >= 4:
                    raise ValueError("模拟会话已满，请先清空其他测试窗口。")
                token = secrets.token_hex(12)
                box = self.boxes[user, token] = Sandbox(type(self.h))
        try:
            async with box.lock:
                if box.app.closed or self.h.closed:
                    raise ValueError("此测试窗口已失效，请重新打开。")
                return dict(await box.run(body), token=token)
        except BaseException:
            if not box.hist and self.boxes.get((user, token)) is box:
                self.boxes.pop((user, token), None)
                await box.app.terminate()
            raise
