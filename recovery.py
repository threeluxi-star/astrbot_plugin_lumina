"""Read missing messages exclusively from the opted-in OneBot source."""

import asyncio
import re
import time
from collections import deque
from dataclasses import dataclass, field

from .review import belongs, content, ordered


@dataclass
class Cursor:
    next_check: float = 0
    last_ok: float = 0
    offline: float = 0
    read_since: float = 0
    backoff: float = 0
    seen: deque = field(default_factory=lambda: deque(maxlen=512))
    route_down: bool = False
    socket_seen: bool = False
    state: str = "等待状态检测"


class Recovery:
    def __init__(self, host):
        self.h = host
        self.scopes = {}
        self.platform = {}
        self.dns_cache = {}
        self.workers = {}

    def forget(self, sid):
        self.scopes.pop(sid, None)
        task = self.workers.get(sid)
        if task:
            task.cancel()

    async def close(self):
        tasks = list(self.workers.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.scopes.clear()
        self.workers.clear()
        self.platform.clear()

    def route_event(self, sid, ok):
        """Provider failures are separate from QQ availability and quota limits."""
        cur = self.scopes.get(sid)
        if not cur:
            return
        if not ok:
            if not cur.offline:
                cur.read_since = cur.last_ok
                cur.offline = time.time()
                self.h.plus.archive.log(sid, "模型网络异常，等待恢复")
            cur.route_down = True
            cur.state = "模型连接异常"
        elif cur.route_down:
            cur.route_down = False
            cur.next_check = 0

    async def dns_available(self, cfg):
        if not cfg.get("network_probe") or self.h.simulation:
            return None
        host = str(self.h.config.get("network_probe_host", "")).strip().lower()
        if len(host) > 253 or not re.fullmatch(
            r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}", host
        ):
            return None
        last = self.dns_cache.get(host)
        if last and last[0] > time.monotonic():
            return last[1]
        try:
            ok = bool(
                await asyncio.wait_for(
                    asyncio.get_running_loop().getaddrinfo(host, 443), 4
                )
            )
        except (OSError, TimeoutError):
            ok = False
        self.dns_cache[host] = (time.monotonic() + 18, ok)
        return ok

    def socket_ready(self, room, cur):
        # Observe the adapter's reverse WebSocket map only after this account
        # has been seen there. HTTP-only and other adapters keep polling status.
        clients = getattr(room.client, "__dict__", {}).get("_wsr_api_clients")
        if isinstance(clients, dict):
            connected = str(room.bot) in clients
            cur.socket_seen = cur.socket_seen or connected
            if cur.socket_seen and not connected:
                return False
        return True

    def observe(self, room, cfg, raw):
        if not cfg["recover"]:
            return
        now = time.time()
        cur = self.scopes.setdefault(room.sid, Cursor(last_ok=now, next_check=now + 20))
        self.socket_ready(room, cur)
        if mid := str(raw.get("message_id") or ""):
            cur.seen.append(mid)
        if cur.offline:
            cur.next_check = now

    def check(self, room, cfg, rev, now):
        cur = self.scopes.get(room.sid)
        if (
            not cfg["recover"]
            or not cur
            or cur.next_check > now
            or room.sid in self.workers
        ):
            return
        cur.next_check = now + 30
        task = asyncio.create_task(self.probe(room, cfg, rev, cur))
        self.workers[room.sid] = task
        task.add_done_callback(lambda done: self.workers.pop(room.sid, None))

    async def online(self, room):
        key = (id(room.client), room.bot)
        now = time.time()
        if key in self.platform and self.platform[key][0] > now:
            return self.platform[key][1]
        try:
            info = await asyncio.wait_for(
                room.client.call_action("get_status", self_id=int(room.bot)), 6
            )
            if not isinstance(info, dict) or info.get("retcode", 0):
                return None
            info = info.get("data", info)
            ok = (
                info.get("online", info.get("good")) if isinstance(info, dict) else None
            )
            if type(ok) is not bool:
                return None
        except Exception:
            ok = False
        self.platform[key] = now + 12, ok
        return ok

    async def probe(self, room, cfg, rev, cur):
        try:
            if not await self.h.groups.allowed(room, rev, check_model=False):
                return
            ws = self.socket_ready(room, cur)
            ok = await self.online(room) if ws else False
            dns = await self.dns_available(cfg)
            if self.scopes.get(room.sid) is not cur or not await self.h.groups.allowed(
                room, rev, check_model=False
            ):
                return
            if dns is False:
                self.route_event(room.sid, False)
                cur.state = "模型域名解析失败"
                return
            if cur.route_down and dns is True:
                self.route_event(room.sid, True)
            if cur.route_down and ok:
                cur.state = "等待模型成功响应"
                return
            if ok is None:
                cur.state = "协议端不支持状态检测"
                cur.next_check = time.time() + 600
                return
            now = time.time()
            if not ok:
                if not cur.offline:
                    cur.offline = now
                    cur.read_since = cur.last_ok
                    cur.state = "等待 QQ 重连" if ws else "等待 WebSocket 重连"
                    self.h.plus.archive.log(room.sid, "检测到协议端离线")
                return
            cur.last_ok = now
            if not cur.offline:
                cur.state = "在线"
                return
            if cur.backoff > now:
                return
            cur.backoff = now + 90
            await self.read(room, cfg, rev, cur, now)
            if not cur.route_down:
                cur.offline = 0
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            cur.state = "补读失败 · " + type(exc).__name__
            if not self.h.closed:
                self.h.plus.archive.log(room.sid, cur.state)

    async def read(self, room, cfg, rev, cur, now):
        if not cfg["recover"] or not await self.h.groups.allowed(
            room, rev, check_model=False
        ):
            return
        data = await asyncio.wait_for(
            room.client.call_action(
                "get_group_msg_history",
                self_id=int(room.bot),
                group_id=int(room.gid),
                count=cfg["recover_limit"],
                message_id=0,
                reverse_order=True,
            ),
            12,
        )
        if isinstance(data, dict) and "data" in data:
            data = data["data"]
        rows = (
            data.get("messages", data.get("message"))
            if isinstance(data, dict)
            else data
        )
        if not isinstance(rows, list):
            raise ValueError("Unsupported history")
        if not await self.h.groups.allowed(room, rev, check_model=False):
            return
        n = 0
        for ts, row in ordered(rows)[-cfg["recover_limit"] :]:
            mid = str(row.get("message_id") or "")
            user = str(
                row.get("user_id") or (row.get("sender") or {}).get("user_id") or ""
            )
            if (
                not belongs(row, True, room.gid, room.bot)
                or not mid
                or mid in cur.seen
                or (room.sid, mid) in self.h.seen
                or user == room.bot
                or not re.fullmatch(r"[1-9]\d{0,18}", user)
                or not max(int(cur.read_since), now - cfg["buffer_age"] * 60)
                <= ts
                <= now
            ):
                continue
            text, _ = content(row)
            if not text or text.startswith(("/", "\\", "!", "！", "#")):
                continue
            sender = row.get("sender", {})
            name = (
                sender.get("card") or sender.get("nickname")
                if isinstance(sender, dict)
                else ""
            )
            cur.seen.append(mid)
            if cfg.get("group_archive") and cfg["journal"]:
                from .privacy import record_speech

                raw_text = "".join(
                    str((p.get("data") or {}).get("text", ""))
                    for p in row.get("message", [])
                    if isinstance(p, dict) and p.get("type") == "text"
                ).strip()
                if raw_text:
                    record_speech(
                        self.h,
                        room.sid,
                        self.h.control.display_pid(room.sid, cfg),
                        user,
                        mid,
                        name,
                        raw_text,
                        source_time=ts,
                    )
            room.serial += 1
            room.add(cfg, user, mid, name, text, "", ts)
            n += 1
        if n:
            room.lines = deque(
                sorted(room.lines, key=lambda x: x.ts), maxlen=room.lines.maxlen
            )
            if cfg["recover_talk"]:
                room.recovery = True
                room.activity = now
                room.next_probe = now + cfg["debounce"]
        cur.state = f"已重连 · 补读 {n} 条"
        self.h.plus.archive.log(room.sid, cur.state)
