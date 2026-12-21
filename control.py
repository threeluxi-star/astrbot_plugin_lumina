"""Shared command and dashboard actions; no platform endpoint supplied by chat."""

import re
import secrets
import time

from .archive import stamp
from .render import preview_segments

BROWSE = {
    "分支",
    "存档",
    "读档",
    "回退",
    "上一句",
    "重生",
    "重新生成",
    "新对话",
    "压缩",
    "上下文",
    "共享分支",
}
GROUP_MANAGER_COMMANDS = {"人设", "人格", "新对话"}
COMMANDS = BROWSE | {
    "记忆",
    "水群",
    "清缓冲",
    "模型",
    "思考",
    "接管",
    "旁听",
    "人设",
    "人格",
    "清空识图缓存",
    "通道",
    "画图",
}
WEB = {
    "archive_now",
    "notes_rollback",
    "notes_resume",
    "notes_forget",
    "notes_purge",
    "notes_save",
    "scene",
    "force_idle",
    "force_join",
    "clear_buffer",
    "reset_routes",
    "clear_visuals",
    "draw_probe",
    "cli_probe",
    "try_segments",
    "reconnect",
    "private_test",
    "send_regeneration",
    "judge_preview",
    "notes_edit",
    "library_list",
    "persona_book",
    "library_edit",
    "native_clear",
    "native_cleanup",
    "folder_export",
    "folder_sync",
    "folder_import",
    "gpt_probe",
    "upload_clip",
    "download_clip",
}
MODES = {
    "默认": "host",
    "跟随": "host",
    "自定义": "direct",
    "GPT": "gpt",
    "桥接": "gpt",
    "直连": "direct",
    "反重力": "ag",
}


def number(s, default=0):
    if not s:
        return default
    if not re.fullmatch(r"[1-9][0-9]{0,12}", str(s)):
        raise ValueError("请输入有效的正整数编号。")
    return int(s)


class Control:
    def __init__(self, host):
        self.h = host
        self.active = {}
        self.clients = {}
        self.last_test = {}
        self.regenerations = {}
        self.replay_epoch = {}
        self.people = {}

    def rp(self, rest):
        verb, _, arg = rest.strip().partition(" ")
        v = verb.lower()
        if v in ("", "帮助", "help", "列表", "list"):
            return "人格列表"
        if v in ("退出", "关闭", "关", "off", "exit", "none", "clear"):
            return "人设 无"
        if v in ("默认", "跟随默认", "继承", "inherit", "default"):
            return "人设 默认"
        keys = {
            "undo": "上一句",
            "撤回": "上一句",
            "back": "上一句",
            "回退": "回退",
            "上一句": "上一句",
            "压缩": "压缩",
            "compact": "压缩",
            "load": "读档",
            "读档": "读档",
            "branch": "分支",
            "分支": "分支",
            "重生": "重生",
            "重新生成": "重生",
            "regenerate": "重生",
            "regen": "重生",
            "retry": "重生",
        }
        if v in keys:
            return (keys[v] + " " + arg).strip()
        return "人设 " + rest.strip()

    def alias(self, sub, arg, cfg):
        if self.h.config.get("ag_alias") is not True:
            return sub, arg
        aliases = {
            "加好友": "交友",
            "强度": "思考",
            "load": "读档",
            "branch": "分支",
            "clearbuffer": "清缓冲",
            "clear": "清缓冲",
            "rp": "人设",
            "修改表情": "改表情",
            "人设审核": "审核",
            "审核人设": "审核",
            "persona-review": "审核",
            "回滚人设": "人格回滚",
            "persona-rollback": "人格回滚",
            "proactive": "主动",
            "压缩上下文": "压缩",
            "on": "开",
            "off": "关",
            "退出": "关",
            "添加好友": "交友",
            "查记录": "回看",
            "聊天记录": "回看",
            "回顾": "回看",
            "回档": "读档",
            "重试": "重生",
            "重写": "重生",
            "切换人格": "人格",
            "清空缓冲": "清缓冲",
            "撤回": "上一句",
            "undo": "上一句",
            "back": "上一句",
            "regen": "重生",
            "regenerate": "重生",
            "retry": "重生",
            "reset": "新对话",
            "重置": "新对话",
            "new": "新对话",
            "compact": "压缩",
            "存表情": "收图",
            "偷图": "收图",
            "sticker": "收图",
            "idle": "水群",
            "自主水群": "水群",
            "memory": "记忆",
            "model": "模型",
            "effort": "思考",
            "persona": "人设",
            "生图": "画图",
            "draw": "画图",
            "image": "画图",
            "人设回滚": "人格回滚",
        }
        if re.fullmatch(r"(?:回看|查记录|聊天记录|history)[0-9]+条?", sub, re.I):
            return "回看", re.sub(r"^\D+", "", sub) + " " + arg
        sub = aliases.get(sub.lower(), sub)
        if sub == "人设":
            if arg.lower() in ("inherit", "default", "跟随默认", "继承"):
                arg = "默认"
            elif arg.lower() in ("off", "退出", "关", "none", "clear"):
                arg = "无"
        if sub == "记忆":
            verb, _, tail = arg.partition(" ")
            mapped = {
                "status": "状态",
                "查看": "状态",
                "summarize": "总结",
                "rollback": "回滚",
                "forget": "忘记",
                "clear": "清空",
            }
            arg = (mapped.get(verb.lower(), verb) + " " + tail).strip()
        if sub in ("主动", "水群", "接管", "旁听"):
            if arg.lower() in ("on", "true", "开启", "加入", "add", "1"):
                arg = "开"
            elif arg.lower() in ("off", "false", "关闭", "移除", "remove", "0"):
                arg = "关"
        if sub in ("开", "关") and not arg:
            return "接管", sub
        if sub == "读档" and not arg:
            return "分支", ""
        if (
            sub == "模型"
            and arg
            and " " not in arg
            and arg not in MODES
            and self.h.config.get("ag_enabled")
            and (
                cfg["model_route"] == "ag"
                or arg
                in {"neon", "hydrogen", "carbon", "argon", "flash", "sonnet", "opus"}
            )
            and arg not in self.h.direct.providers()
        ):
            return sub, "反重力 " + arg
        return sub, arg

    def touch(self, sid, event):
        self.active[sid] = event.unified_msg_origin
        if event.is_private_chat():
            self.regenerations.pop(sid, None)
            self.replay_epoch[sid] = self.replay_epoch.get(sid, 0) + 1
            self.clients[sid] = event.bot

    def display_pid(self, sid, cfg):
        if cfg["neutral"]:
            return ""
        if cfg["role"]:
            return self.h.store.native_name(cfg["role"]) or ""
        return self.people.get(sid, "")

    async def profile(self, sid, cfg, rev, umo):
        if not umo:
            raise ValueError("请在此会话发送一次消息后刷新。")
        self.h.plus.live(sid, rev)
        if not await self.h.enabled(umo, model=False):
            raise ValueError("此会话已停用。")
        role = await self.h.plus.identity(umo, cfg)
        self.h.plus.live(sid, rev)
        if not role:
            raise ValueError("未取得可用的原生人格。")
        self.people[sid] = role["name"]
        return role

    async def boundary(self, sid, cfg):
        uid = self.display_pid(sid, cfg)
        umo = self.active.get(sid)
        if cfg["memory_boundary"] and cfg["memory"] and uid and umo:
            await self.h.notes.boundary(sid, uid, umo)

    def dashboard(self, sid, snap):
        if not sid:
            return
        h = self.h
        cfg = snap["settings"]
        pid = self.display_pid(sid, cfg)
        snap["notebook"] = h.notes.dashboard(sid, pid, cfg)
        snap["journal"] = h.history.dashboard(sid, pid, cfg)
        if draft := self.regenerations.get(sid):
            if (
                draft["until"] > time.monotonic()
                and draft["pid"] == pid
                and cfg["journal"]
                and h.allowed(False, draft["peer"])
                and h.growth.prompt(sid, pid) == draft["role"]["prompt"]
                and self.h.history.stamp(sid, pid) == draft["scene"]
                and draft["rev"] == snap["rev"]
                and self.clients.get(sid) is draft["client"]
            ):
                snap["journal"]["ready"] = {
                    key: draft[key] for key in ("ticket", "peer", "text")
                }
            else:
                self.regenerations.pop(sid, None)
        snap["router"] = h.router.view(self.active.get(sid))
        snap["onlineSession"] = bool(self.active.get(sid))
        h.evolution.dashboard(sid, snap)
        h.media.dashboard(sid, snap)
        snap["reflection"]["turns"] = h.evolution.count(sid, pid)
        room = h.rooms.get(sid)
        snap["listening"] = []
        snap["connectivity"] = (
            h.recovery.scopes[sid].state if sid in h.recovery.scopes else "等待会话"
        )
        if room:
            now = time.time()
            room.prune(cfg, now)
            if cfg["listen"]:
                snap["listening"] = [
                    {
                        "speaker": x.name or "群友",
                        "mid": x.mid,
                        "ts": int(x.ts),
                        "body": x.text,
                        "quote": x.quote,
                        "unread": x.order > room.consumed and not x.own,
                    }
                    for x in reversed(room.lines)
                ]
            snap["schedule"] = {
                "next": 1 if now < room.hot_until else room.target or cfg["threshold"],
                "idleCount": room.idle_count,
                "due": int((room.idle_start or room.activity) + room.idle_wait)
                if not room.idle_done
                else 0,
                "cool": 0
                if now < room.hot_until
                else max(
                    0, int(max(room.last_auto + cfg["cooldown"], room.skip_until) - now)
                ),
            }

    async def scene(
        self, sid, cfg, rev, pid, umo, mode, arg="", scene_id=0, token=None
    ):
        h = self.h
        if not cfg["journal"]:
            raise ValueError("请先在对话与存档中开启记录。")
        book = h.history
        current = book.stamp(sid, pid)
        if (
            token
            and tuple(token) != current
            and not (
                tuple(token) == (0, 0)
                and current[1] == 0
                and len(book.list(sid, pid)) == 1
            )
        ):
            raise ValueError("分支状态已变化，请刷新后操作。")
        if mode == "import":
            if any(k[0] == sid for k in h.direct.pending):
                raise ValueError("请等待生成完成。")
            await h.notes.boundary(sid, pid, umo)
            h.plus.live(sid, rev)
            result = book.import_file(sid, pid, current, arg)
            h.direct.forget(sid)
            h.invalidate(sid)
            return result
        if mode == "regen":
            role = await self.profile(sid, cfg, rev, umo)
            if not role or role["name"] != pid:
                raise ValueError("当前人格已经变化。")
            _, bot, peer, kind = h.store.origin(sid)
            self.regenerations.pop(sid, None)
            client = self.clients.get(sid)
            before = self.replay_epoch.get(sid)
            result = await book.regenerate(
                None, (sid, kind == "group", peer, "", bot), pid, role, cfg, rev
            )
            if (
                kind == "private"
                and client
                and not h.simulation
                and self.clients.get(sid) is client
                and before == self.replay_epoch.get(sid)
            ):
                rows = book.recent(sid, pid, 1)
                if rows and rows[-1][0] == peer and rows[-1][2]:
                    self.regenerations[sid] = dict(
                        ticket=secrets.token_hex(16),
                        scene=book.stamp(sid, pid),
                        rev=rev,
                        umo=umo,
                        role=role,
                        pid=pid,
                        peer=peer,
                        client=client,
                        text=rows[-1][2],
                        until=time.monotonic() + 120,
                    )
            return result
        if mode == "compact":
            return await book.compact(sid, pid, umo, expected=current)
        if mode in ("new", "fork", "switch", "undo", "load"):
            if any(key[0] == sid for key in h.direct.pending):
                raise ValueError("本会话还有正在生成的回复。")
            await h.notes.boundary(sid, pid, umo)
            h.plus.live(sid, rev)
            if mode == "switch":
                book.edit(sid, pid, current, mode, scene_id)
                target = scene_id
            else:
                if mode == "load" and not scene_id:
                    raise ValueError("请指定分支编号。")
                target, _ = book.branch(
                    sid,
                    pid,
                    current,
                    source=scene_id if mode == "load" else None,
                    title=arg if mode in ("new", "fork") else "",
                    undo=number(arg, 1) if mode == "undo" else 0,
                    new=mode == "new",
                )
            h.direct.forget(sid)
            h.invalidate(sid)
            return f"已切换到分支 #{target}，原分支仍保留。"
        if mode in ("rename", "delete", "share"):
            book.edit(sid, pid, current, mode, scene_id, arg)
            return "分支已更新。"
        raise ValueError("不支持的分支操作。")

    async def message(self, event, scope, sub, arg):
        sid, group, _, uid, _ = scope
        h = self.h
        cfg, rev = h.store.settings(sid)
        umo = event.unified_msg_origin
        if sub == "画图":
            if not arg or arg.strip().lower() in ("状态", "status", "检测", "probe"):
                force = arg.strip().lower() in ("检测", "probe")
                probe = await h.draw.probe_comfyui(force=force)
                return h.draw.format_status_text(cfg, probe=probe)
            if not cfg.get("draw_enabled"):
                return "当前会话未开启自主生图，请管理员在 Lumina 面板 →「图片与表情」中开启。"
            from .draw import parse_draw_spec

            spec = parse_draw_spec(arg)
            if not spec:
                return "画图描述无效。用法：lumina 画图 <画面描述>（不要包含网址，可加比例前缀如 16:9|星空下的海边）"
            bot_api = getattr(event, "bot", None) or self.clients.get(sid)
            if not bot_api:
                return "当前无法获取发送接口，请稍后再试。"
            msg_obj = getattr(event, "message_obj", None)
            msg_id = str(getattr(msg_obj, "message_id", "") or "")
            ok, reply = h.draw.schedule_delivery(
                sid=sid,
                scope=scope,
                cfg=cfg,
                spec=spec,
                bot_api=bot_api,
                uid=str(uid or ""),
                reply_msg_id=msg_id,
                notify_error=True,
                is_admin=bool(event.is_admin()),
            )
            return reply
        allowed = event.is_admin() or (not group and sub in BROWSE - {"共享分支"})
        if not allowed and group and sub in GROUP_MANAGER_COMMANDS:
            allowed = await h.groups.is_group_manager(event, scope)
        if not allowed:
            return "此操作仅限 AstrBot 管理员。"
        if sub in ("人格", "人设"):
            if arg in ("无", "关闭"):
                await self.boundary(sid, cfg)
                h.configure(sid, rev, {"role": 0, "neutral": True})
                current_cfg, _ = h.store.settings(sid)
                cleared = await h.clear_context_after_role_switch(
                    sid, cfg, current_cfg, umo=umo
                )
                return (
                    "本会话已暂停角色扮演，保留原有档案，并已清空当前上下文。"
                    if cleared
                    else "本会话已暂停角色扮演，保留原有档案。"
                )
            catalog = await h.native_catalog()
            match = next(
                (
                    p
                    for p in catalog["nativeRoles"]
                    if p["name"] == arg or f"A{-p['id']}" == arg.upper()
                ),
                None,
            )
            if not match and arg and arg != "默认":
                candidates = [
                    p
                    for p in catalog["nativeRoles"]
                    if arg.casefold() in p["name"].casefold()
                ]
                if len(candidates) != 1:
                    raise ValueError("未匹配到唯一人格，请指定完整名称或编号。")
                match = candidates[0]
            await self.boundary(sid, cfg)
            h.configure(
                sid, rev, {"role": match["id"] if match else 0, "neutral": False}
            )
            current_cfg, _ = h.store.settings(sid)
            cleared = await h.clear_context_after_role_switch(
                sid, cfg, current_cfg, umo=umo
            )
            return (
                "当前人格已更新，并已清空当前上下文。"
                if cleared
                else "当前人格已更新。"
            )
        if sub == "清缓冲":
            h.invalidate(sid)
            return "已清空本群旁听缓冲。"
        if sub == "清空识图缓存":
            h.media.clear(sid)
            return "已清空本会话的画面描述，已有收藏保留。"
        if sub == "通道":
            status = h.router.view(umo)
            return f"当前来源 · {status.get('source') or cfg['model_route']} · 冷却 {len(status['paused'])} 条"
        if sub in ("模型", "思考", "接管", "水群", "旁听"):
            if not arg:
                return (
                    "当前模型来源 "
                    + cfg["model_route"]
                    + " · 思考 "
                    + cfg["model_effort"]
                    + " · 旁听 "
                    + ("开" if cfg["listen"] else "关")
                    + " · 水群 "
                    + ("开" if cfg["idle"] else "关")
                )
            if sub == "模型":
                route = MODES.get(arg, "native")
                patch = {"model_route": route}
                if arg.startswith("反重力 "):
                    patch = {
                        "model_route": "ag",
                        "ag_model": arg.split(" ", 1)[1].strip(),
                    }
                elif route == "native":
                    patch["provider_id"] = arg
            elif sub == "思考":
                patch = {"model_effort": arg.lower()}
            elif sub == "水群" and arg in ("测试", "立即"):
                return await self.trigger(sid, "idle")
            else:
                if sub != "接管" and not group:
                    raise ValueError("仅可在群聊使用。")
                if arg not in ("开", "关"):
                    raise ValueError("请指定开或关。")
                key = {"接管": "use_session_chat", "水群": "idle", "旁听": "listen"}[
                    sub
                ]
                patch = {key: arg == "开"}
                if not group and sub == "接管":
                    patch["private_mode"] = "all" if arg == "开" else "prefix"
            if sub == "模型":
                h.store.prepare(sid, rev, patch)
                h.router.validate(cfg, patch)
                await self.boundary(sid, cfg)
            h.configure(sid, rev, patch)
            return "本会话设置已更新。"
        role = await self.profile(sid, cfg, rev, umo)
        pid = role["name"]
        if sub == "记忆":
            verb, _, value = arg.partition(" ")
            notes, version = h.notes.read(sid, pid)
            if verb in ("", "状态"):
                return f"当前人格 · {pid} · {len(notes)} 条整理记录 · 版本 {version}。"
            if verb in ("总结", "整理", "归档"):
                count = await h.notes.organize(sid, pid, umo, manual=True)
                return f"已整理 {count} 条记忆。"
            if verb in ("回滚", "忘记", "清空"):
                if verb == "清空" and value != "确认":
                    raise ValueError(
                        "永久删除该人格在本会话的所有记忆，请发送「记忆 清空 确认」。"
                    )
                return h.notes.manage(
                    sid,
                    pid,
                    {"回滚": "rollback", "忘记": "forget", "清空": "purge"}[verb],
                    (value or str(version - 1)) if verb == "回滚" else value,
                    version,
                )
            raise ValueError(
                "可用「记忆 总结」「记忆 回滚」「记忆 忘记 关键词」「记忆 清空 确认」。"
            )
        if not cfg["journal"]:
            raise ValueError("请先在对话与存档中开启记录。")
        if sub in ("分支", "共享分支") and not arg:
            items = (
                h.history.public(sid, pid)
                if sub == "共享分支"
                else h.history.list(sid, pid)
            )
            return (
                "\n".join(
                    f"#{x['id']} {x['title']}" + (" · 当前" if x.get("active") else "")
                    for x in items
                )
                or "暂无分支。"
            )
        if sub == "上下文":
            current = h.history.active(sid, pid)
            used = h.history.usage(current)
            return f"{current['title']} · 估算占用 {used}/{cfg['context_budget']} token · 自动压缩阈值 {cfg['compact_percent']}%"
        if sub in ("重生", "重新生成"):
            if arg:
                raise ValueError("重新生成无需参数。")
            if any(key[0] == sid for key in h.direct.pending):
                raise ValueError("请等待上一条回复完成。")
            await h.history.regenerate(event, scope, pid, role, cfg, rev)
            return None
        if sub in ("读档", "共享分支"):
            if arg.isascii() and arg.isdigit():
                target = number(arg)
            else:
                candidates = h.history.list(sid, pid) + (
                    h.history.public(sid, pid) if event.is_admin() else []
                )
                matches = [r["id"] for r in candidates if r["title"] == arg]
                if len(matches) != 1:
                    raise ValueError("请通过分支编号指定唯一存档。")
                target = matches[0]
            if not event.is_admin() and target not in {
                r["id"] for r in h.history.list(sid, pid)
            }:
                raise ValueError("只可读取自己的存档。")
            return await self.scene(sid, cfg, rev, pid, umo, "load", scene_id=target)
        mode = {
            "新对话": "new",
            "存档": "fork",
            "分支": "fork",
            "压缩": "compact",
            "回退": "undo",
            "上一句": "undo",
        }[sub]
        return await self.scene(sid, cfg, rev, pid, umo, mode, arg)

    async def trigger(self, sid, kind):
        h = self.h
        room = h.rooms.get(sid)
        cfg, rev = h.store.settings(sid)
        if not room or not room.activity or not cfg[kind]:
            raise ValueError("请先启用对应群聊功能并收到群消息。")
        if room.busy or sid in h.jobs or sid in h.reading:
            raise ValueError("当前会话正在处理请求。")
        if not room.available(cfg, h.zone, h.hourly, time.time(), kind):
            raise ValueError("当前处于冷却、非活跃时段或免打扰。")
        await h.speak(room, kind, rev, room.serial)
        return room.status

    async def send_regeneration(self, sid, rev, body):
        import asyncio

        h = self.h
        draft = self.regenerations.get(sid)
        platform, bot, peer, kind = h.store.origin(sid)
        cfg, version = h.store.settings(sid)
        if (
            not draft
            or kind != "private"
            or h.simulation
            or not cfg["journal"]
            or rev != version
            or body.get("confirm") is not True
            or body.get("peer") != peer
            or body.get("ticket") != draft["ticket"]
            or rev != draft["rev"]
            or body.get("text") != draft["text"]
            or not h.allowed(False, peer)
        ):
            raise ValueError("请重新生成并核对当前私聊和完整内容。")
        client = draft["client"]
        umo = draft["umo"]
        if not await h.enabled(umo) or await h.plus.identity(umo, cfg) != draft["role"]:
            raise ValueError("当前会话或人格已变化。")
        if (
            draft["until"] <= time.monotonic()
            or self.clients.get(sid) is not client
            or self.active.get(sid) != umo
            or self.regenerations.get(sid) is not draft
        ):
            raise ValueError("该预览已过期。")
        if peer not in await h.friends.require_snapshot(sid, client):
            raise ValueError("无法确认该联系人仍是当前账号的好友。")
        h.plus.live(sid, rev)
        if (
            self.regenerations.get(sid) is not draft
            or self.clients.get(sid) is not client
            or self.active.get(sid) != umo
            or time.monotonic() >= draft["until"]
            or h.history.stamp(sid, draft["pid"]) != draft["scene"]
            or not h.allowed(False, peer)
            or h.plus.archive.reviewing(platform, bot, peer)
            or h.growth.prompt(sid, draft["pid"]) != draft["role"]["prompt"]
            or any(k[0] == sid for k in h.direct.pending)
            or sid in h.reading
        ):
            raise ValueError("预览已过期，或私聊状态已变化。")
        self.regenerations.pop(sid)
        try:
            result = await asyncio.wait_for(
                client.call_action(
                    "send_private_msg",
                    self_id=int(bot),
                    user_id=int(peer),
                    message=[{"type": "text", "data": {"text": draft["text"]}}],
                ),
                10,
            )
            data = result.get("data", result) if isinstance(result, dict) else None
            if not (
                isinstance(data, dict)
                and data.get("message_id")
                and result.get("status", "ok") == "ok"
                and not result.get("retcode", 0)
            ):
                raise ValueError("协议端未确认")
        except Exception as exc:
            raise ValueError("投递结果未确认，请在 QQ 核对，不会重试。") from exc
        return "已向原私聊投递本次重生成的文字。"

    async def private_test(self, sid, rev, body):
        import asyncio

        h = self.h
        _, bot, peer, kind = h.store.origin(sid)
        client = self.clients.get(sid)
        umo = self.active.get(sid)
        if (
            h.simulation
            or kind != "private"
            or not client
            or not umo
            or body.get("confirm") is not True
            or body.get("peer") != peer
            or not h.allowed(False, peer)
            or not await h.enabled(umo, model=False)
        ):
            raise ValueError("请确认当前已接入的私聊对象和发送权限。")
        value = body.get("text")
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
            raise ValueError("请填写 1～500 字的测试文字。")
        h.plus.live(sid, rev)
        if sid in self.last_test and self.last_test[sid] > time.monotonic() - 15:
            raise ValueError("请等待 15 秒再发送测试消息。")
        self.last_test[sid] = time.monotonic()
        try:
            result = await asyncio.wait_for(
                client.call_action(
                    "send_private_msg",
                    self_id=int(bot),
                    user_id=int(peer),
                    message=[{"type": "text", "data": {"text": value.strip()}}],
                ),
                10,
            )
            if (
                not isinstance(result, dict)
                or not result.get("message_id")
                or result.get("retcode", 0)
                or result.get("status") == "failed"
            ):
                raise ValueError
        except Exception as exc:
            raise ValueError("未确认测试消息的发送结果，请检查协议端。") from exc
        if not h.closed:
            h.plus.archive.log(sid, "已确认测试私信 · 未调用模型")
        return "协议端已确认向当前私聊对象发送测试文字。"

    async def judge_preview(self, sid, cfg, rev):
        h = self.h
        room = h.rooms.get(sid)
        if not room or not room.lines or not await h.groups.allowed(room, rev):
            raise ValueError("请先开启群聊旁听或插话，并接收群友消息。")
        prompt = room.auto_prompt("join", time.time(), cfg)
        if not room.lines:
            raise ValueError("旁听记录已过期。")
        yes = await h.judge(room.umo, cfg, prompt)
        h.plus.live(sid, rev)
        return (
            "建议接话" if yes else "建议保持安静"
        ) + " · 仅测试判断，不发送，不消耗旁听记录。"

    async def action(self, sid, body):
        h = self.h
        action = body["action"]
        cfg, rev = h.store.settings(sid)
        h.plus.live(sid, body.get("rev"))
        umo = self.active.get(sid)
        if action == "send_regeneration":
            return await self.send_regeneration(sid, rev, body)
        if action == "private_test":
            return await self.private_test(sid, rev, body)
        if action == "judge_preview":
            if body.get("confirm") is not True:
                raise ValueError("请确认一次模型判断。")
            return await self.judge_preview(sid, cfg, rev)
        if action == "folder_sync":
            if body.get("confirm") is not True:
                raise ValueError("请确认目录同步。")
            return await h.media.synchronize(sid, rev)
        if action in ("folder_export", "folder_import"):
            return await h.media.folder(sid, cfg, rev, body)
        if action == "gpt_probe":
            if body.get("confirm") is not True or h.simulation:
                raise ValueError("需要确认一次 GPT 通道测试。")
            await h.direct.generate(
                "仅回复 OK", "独立连通测试，无聊天材料。", bridge=cfg
            )
            return (
                "本机 Codex CLI 已返回有效文字。"
                if h.direct.bridge_status().get("mode") == "codex_cli"
                else "GPT 兼容桥接已返回有效文字。"
            )
        if action == "upload_clip":
            return await h.media.upload(sid, rev, body)
        if action == "download_clip":
            return h.media.download(sid, body)
        if action == "try_segments":
            return {
                "preview": preview_segments(
                    body.get("text", ""), cfg | {"segment": True}
                )
            }
        if action == "clear_visuals":
            h.media.clear(sid)
            return "图片描述缓存已清空。"
        if action == "draw_probe":
            probe = await h.draw.probe_comfyui(force=True)
            if probe.get("online"):
                gpu = (
                    f" · {probe['gpu']} {probe['vram_gb']}GB"
                    if probe.get("gpu") and probe.get("vram_gb")
                    else ""
                )
                return f"已检测到 {probe['engine_label']} ({probe['url']}){gpu}"
            return f"未检测到本机 ComfyUI / MOSS：{probe.get('error') or '无响应'}"
        if action == "clear_buffer":
            h.invalidate(sid)
            return "旁听缓冲已清空。"
        if action == "reset_routes":
            h.router.clear(umo)
            return "已清除冷却。"
        if action in ("force_idle", "force_join", "cli_probe", "reconnect"):
            if body.get("confirm") is not True:
                raise ValueError("请先确认操作。")
            if action == "cli_probe":
                return await h.router.test_cli(cfg)
            if action == "reconnect":
                cur = h.recovery.scopes.get(sid)
                if not cur or sid not in h.rooms or not cfg["recover"]:
                    raise ValueError("请先启用断线补读并接收一次群消息。")
                cur.read_since = max(cur.last_ok, stamp() - cfg["buffer_age"] * 60)
                await h.recovery.read(h.rooms[sid], cfg, rev, cur, time.time())
                return cur.state
            return await self.trigger(sid, action[6:])
        pid = self.display_pid(sid, cfg)
        if not pid or body.get("pid") != pid:
            raise ValueError("当前人格已变化或尚未确定，请发一条消息后刷新。")
        if action == "native_cleanup":
            from .maintenance import cleanup

            return await cleanup(h, sid, pid, body)
        if action == "native_clear":
            return h.history.clear_points(sid, pid, cfg, body)
        if action == "persona_book":
            return dict(items=h.notes.pooled(sid, pid, cfg))
        if action in ("library_list", "library_edit"):
            return h.notes.library(sid, pid, body)
        if action == "archive_now":
            count = await h.notes.organize(sid, pid, umo, manual=True)
            return f"已整理 {count} 条记忆。"
        if action.startswith("notes_"):
            return h.notes.manage(
                sid, pid, action[6:], body.get("value", ""), body.get("note_rev")
            )
        if action == "scene":
            mode = body.get("operation")
            n = number(body.get("id", 0))
            if mode == "export":
                return {"archive": h.history.export_file(sid, pid, n)}
            if mode == "view":
                return {
                    "detail": h.history.details(
                        sid, pid, n, number(body.get("before", 0))
                    )
                }
            if (
                not isinstance(body.get("token"), list)
                or len(body["token"]) != 2
                or any(type(v) is not int for v in body["token"])
            ):
                raise ValueError("分支版本无效。")
            return await self.scene(
                sid, cfg, rev, pid, umo, mode, body.get("value", ""), n, body["token"]
            )
        raise ValueError("操作无效。")
