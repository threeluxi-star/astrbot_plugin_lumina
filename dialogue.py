"""Per-speaker friendship context. Nothing in this module can submit a request."""

import asyncio
from collections import deque
import json
import re
import unicodedata
from .archive import stamp
from .learning import evidence_key, fingerprint
from .privacy import Exclusions

DAY = 86400
STATES = dict(
    pending="仅待人审，未发送",
    sent="已提交，未确认通过",
    friend="核对时已是好友",
    refused="对方拒绝",
    uncertain="结果不明，禁止重试",
    blocked="已停止",
    failed="未成功",
    cancelled="已取消，未发出",
    expired="已过期，未发出",
)


def canonical(s):
    return "".join(unicodedata.normalize("NFKC", str(s)).casefold().split())


def admin_for(host, event, uid):
    return bool(event.is_admin() or uid == str(host.config.get("review_admin") or ""))


def clean(s):
    return re.sub(r"[\x00-\x1f<>\[\]]", "", str(s or "")).strip()[:40]


class Dialogue:
    def init_context(self):
        self.rosters = {}
        self.snapshots = {}
        self.diagnostics = {}
        migrate = not self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='friend_anchor'"
        ).fetchone()
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS friend_origin(id TEXT PRIMARY KEY,issuer TEXT,pid TEXT,version INTEGER,source TEXT);
        CREATE TABLE IF NOT EXISTS friend_context(scope TEXT,pid TEXT,issuer TEXT,target TEXT,name TEXT,
            ts INTEGER,source TEXT,policy INTEGER,PRIMARY KEY(scope,pid,issuer));
        CREATE TABLE IF NOT EXISTS group_aliases(scope TEXT,pid TEXT,uid TEXT,name TEXT,ts INTEGER,
            PRIMARY KEY(scope,pid,uid,name));
        CREATE TABLE IF NOT EXISTS friend_context_parts(scope TEXT,source TEXT,part TEXT,PRIMARY KEY(scope,source,part));
        CREATE TABLE IF NOT EXISTS friend_invalid(id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS friend_anchor(scope TEXT,pid TEXT,issuer TEXT,id TEXT,PRIMARY KEY(scope,pid,issuer));
        CREATE TABLE IF NOT EXISTS friend_pauses(scope TEXT,uid TEXT,until_ts INTEGER,
            PRIMARY KEY(scope,uid));
        CREATE TABLE IF NOT EXISTS friend_judgments(id TEXT PRIMARY KEY,scope TEXT,mode TEXT);
        CREATE INDEX IF NOT EXISTS friend_timeout ON friend_proposals(status,ts);
        """)

        if migrate:
            # Only an exact, unwithdrawn active nomination is recoverable.
            with self.db:
                self.db.execute(
                    """INSERT OR IGNORE INTO friend_anchor
                    SELECT c.scope,c.pid,c.issuer,p.id FROM friend_context c JOIN friend_origin o
                    ON c.source=o.source AND c.pid=o.pid AND c.issuer=o.issuer AND c.policy=o.version
                    JOIN friend_proposals p ON p.id=o.id AND p.scope=c.scope AND p.target=c.target
                    WHERE p.status='pending' AND p.ts>?""",
                    (stamp() - DAY,),
                )

    def mark(self, sid, stage, reason):
        self.diagnostics.setdefault(sid, deque(maxlen=60)).appendleft(
            dict(ts=stamp(), stage=stage, reason=reason)
        )

    def friend_state(self, sid, target):
        key = self.h.store.origin(sid)[:2]
        until, known = self.snapshots.get(key, (0, None))
        if known is not None and until > stamp():
            return target in known

    async def verify(self, sid, client, *, fresh=False):
        platform, bot, peer, kind = self.h.store.origin(sid)
        key = platform, bot
        if not fresh and self.snapshots.get(key, (0, None))[0] > stamp():
            return self.snapshots[key][1]
        self.snapshots[key] = (stamp() + 10, None)
        if self.h.simulation or not client or not self.h.allowed(kind == "group", peer):
            return None

        async def read(op):
            value = await asyncio.wait_for(client.call_action(op, self_id=int(bot)), 4)
            if isinstance(value, dict) and "data" in value:
                if value.get("retcode", 0) != 0 or value.get("status", "ok") != "ok":
                    raise ValueError
                return value["data"]
            return value

        try:
            me = await read("get_login_info")
            if not isinstance(me, dict) or str(me.get("user_id")) != bot:
                raise ValueError
            rows = await read("get_friend_list")
            if not isinstance(rows, list) or any(
                not isinstance(x, dict) or not str(x.get("user_id")).isdigit()
                for x in rows
            ):
                raise ValueError
            known = frozenset(str(x["user_id"]) for x in rows)
        except Exception:
            self.mark(sid, "核验", "账号或好友列表无法核实，暂停新提议与提交")
            return None
        if self.h.closed or not self.h.allowed(kind == "group", peer):
            return None
        self.snapshots[key] = (stamp() + 60, known)
        with self.db:
            for row in self.db.execute(
                "SELECT id,target FROM friend_proposals WHERE platform=? AND bot=? AND status IN ('pending','sent','uncertain')",
                (platform, bot),
            ).fetchall():
                if row["target"] in known:
                    self.db.execute(
                        "UPDATE friend_proposals SET status='friend',detail='已在好友列表',changed=? WHERE id=?",
                        (stamp(), row["id"]),
                    )
        self.mark(sid, "核验", "已核实当前账号与好友列表")
        return known

    async def require_snapshot(self, sid, client):
        known = await self.verify(sid, client, fresh=True)
        if known is None:
            raise ValueError("账号或好友列表不可核实，已停止。")
        return known

    def expire(self):
        now = stamp()
        with self.db:
            self.db.execute(
                """UPDATE friend_proposals SET status='expired',detail='超过 24 小时，未提交',changed=?
                WHERE status='pending' AND ts<=?""",
                (now, now - DAY),
            )
            self.db.execute("DELETE FROM friend_pauses WHERE until_ts<=?", (now,))
            self.db.execute("DELETE FROM friend_context WHERE ts<=?", (now - 1800,))
            self.db.execute(
                "DELETE FROM friend_context_parts WHERE NOT EXISTS (SELECT 1 FROM friend_context c WHERE c.scope=friend_context_parts.scope AND c.source=friend_context_parts.source)"
            )

    def alias(self, sid, uid, name):
        pid = self.h.control.display_pid(sid, self.h.store.settings(sid)[0])
        name = clean(name)
        if (
            not pid
            or not name
            or not self.enabled(sid)[0]
            or Exclusions(self.db, sid, pid)(uid, name)
        ):
            return
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO group_aliases VALUES(?,?,?,?,?)",
                (sid, pid, uid, name, stamp()),
            )
            self.db.execute(
                """DELETE FROM group_aliases WHERE scope=? AND pid=? AND uid=? AND rowid NOT IN (
                SELECT rowid FROM group_aliases WHERE scope=? AND pid=? AND uid=? ORDER BY ts DESC,rowid DESC LIMIT 8)""",
                (sid, pid, uid, sid, pid, uid),
            )

    async def refresh_roster(self, sid, event, uid):
        if (
            self.h.simulation
            or not admin_for(self.h, event, uid)
            or not self.enabled(sid)[0]
        ):
            return
        _, bot, group, kind = self.h.store.origin(sid)
        if kind != "group" or not self.h.allowed(True, group):
            return
        if self.rosters.get(sid, (0, None))[0] > stamp():
            return
        await self.read_roster(sid, event.bot, uid)

    async def read_roster(self, sid, client, uid):
        _, bot, group, kind = self.h.store.origin(sid)
        if (
            kind != "group"
            or self.h.closed
            or self.h.simulation
            or not client
            or not self.h.allowed(True, group)
            or not self.enabled(sid)[0]
        ):
            return
        self.rosters[sid] = (stamp() + 15, None)
        try:
            reply = await asyncio.wait_for(
                client.call_action(
                    "get_group_member_list",
                    group_id=int(group),
                    self_id=int(bot),
                    no_cache=True,
                ),
                4,
            )
            if isinstance(reply, dict) and (
                reply.get("retcode", 0) or reply.get("status", "ok") != "ok"
            ):
                return
            rows = reply.get("data") if isinstance(reply, dict) else reply
            if not isinstance(rows, list):
                return
            people = {}
            for r in rows:
                key = str(r["user_id"])
                if (
                    str(r.get("group_id")) != group
                    or key in people
                    or not key.isdigit()
                ):
                    return
                people[key] = [clean(r.get("card")), clean(r.get("nickname"))]
            if (
                uid in people
                and bot in people
                and not self.h.closed
                and self.h.allowed(True, group)
            ):
                self.rosters[sid] = (stamp() + 120, people)
                return people
        except Exception:
            if not self.h.closed:
                self.h.plus.archive.log(
                    sid, "群成员名单暂不可用，保留聊天，暂停称呼点名建单"
                )

    def prior(self, sid, pid, uid):
        self.expire()
        row = self.db.execute(
            "SELECT * FROM friend_context WHERE scope=? AND pid=? AND issuer=?",
            (sid, pid, uid),
        ).fetchone()
        on, rev = self.enabled(sid)
        if not on:
            return None
        if row and row["policy"] == rev:
            return row
        # A mere discussion expires after half an hour. Only a single
        # reversible, issuer-bound nomination can outlive that discussion.
        rows = self.db.execute(
            """SELECT p.target,p.target_name AS name,o.source,p.ts,p.id FROM friend_origin o
            JOIN friend_proposals p ON p.id=o.id JOIN friend_anchor a ON a.scope=p.scope AND a.issuer=o.issuer AND a.pid=o.pid
            WHERE p.scope=? AND o.issuer=? AND o.pid=? AND o.version=? AND p.ts>? AND p.target<>o.issuer
            AND p.status IN ('pending','cancelled') AND NOT EXISTS (SELECT 1 FROM friend_invalid i WHERE i.id=o.id)
            ORDER BY p.ts DESC,p.rowid DESC""",
            (sid, uid, pid, rev, stamp() - DAY),
        ).fetchall()
        if (
            rows
            and len({r["target"] for r in rows}) == 1
            and not self.blocked(sid, rows[0]["target"])
        ):
            current = self.db.execute(
                "SELECT id FROM friend_anchor WHERE scope=? AND pid=? AND issuer=?",
                (sid, pid, uid),
            ).fetchone()
            if current and rows[0]["id"] == current[0]:
                return dict(rows[0]) | {"name": clean(rows[0]["name"].split(" · ")[-1])}
        return None

    def bind_origin(self, sid, item, uid, pid, source, name):
        rev = self.enabled(sid)[1]
        with self.db:
            self.db.execute(
                "INSERT INTO friend_origin VALUES(?,?,?,?,?)",
                (item["id"], uid, pid, rev, source),
            )
            self.db.execute(
                "INSERT OR REPLACE INTO friend_anchor VALUES(?,?,?,?)",
                (sid, pid, uid, item["id"]),
            )
            self.db.execute(
                "INSERT OR IGNORE INTO friend_sources VALUES(?,?,?)",
                (sid, source, item["id"]),
            )
            self.db.execute(
                "INSERT OR REPLACE INTO friend_context VALUES(?,?,?,?,?,?,?,?)",
                (sid, pid, uid, item["target"], clean(name), stamp(), source, rev),
            )

    def feedback(self, sid, uid="", pid="", admin=False):
        self.expire()
        platform, bot, peer, kind = self.h.store.origin(sid)
        if not uid:
            return ""
        base = """SELECT p.*,o.issuer,o.pid AS owner_pid,s.peer AS origin_group, s.kind AS origin_kind FROM friend_proposals p
            JOIN scopes s ON s.id=p.scope LEFT JOIN friend_origin o ON p.id=o.id
            WHERE p.platform=? AND p.bot=? AND (p.ts>? OR p.status='uncertain')"""
        params = (platform, bot, stamp() - DAY * 2)
        if kind == "group":
            if not self.enabled(sid)[0]:
                return ""
            base += " AND p.scope=? AND (o.pid IS NULL OR o.pid=?)"
            params += (sid, pid)
        elif uid != peer:
            return ""
        else:
            base += " AND (o.pid IS NULL OR o.pid=?)"
            params += (pid,)
        # A private nomination must never be revealed to its subject.
        base += " AND (o.issuer=? AND (p.target=? OR ?=1) OR p.target=? AND p.status IN ('friend','sent'))"
        params += (uid, uid, int(admin), uid)
        facts = []
        for r in self.db.execute(base + " ORDER BY p.rowid DESC LIMIT 24", params):
            if (
                not self.h.allowed(r["origin_kind"] == "group", r["origin_group"])
                or not self.enabled(r["scope"])[0]
            ):
                continue
            label = (
                "本人"
                if r["target"] == uid
                else re.sub(r"\d{5,}", "", r["target_name"]) or "之前的人选"
            )
            state = STATES.get(r["status"], "未知")
            if self.friend_state(sid, r["target"]) is True:
                state = STATES["friend"]
            facts.append([label, state])
            if len(facts) >= 4:
                break
        if not facts:
            return ""
        return (
            "仅与发言人相关的核实状态。不要主动公开、复述内部流程，提议不等于已发送，提交不等于已成为好友。多目标不明确时请自然询问。"
            + json.dumps(facts, ensure_ascii=False)
        )

    def chat_material(self, sid, event, uid, mid, text, cfg, *, extra_at=()):
        from .friends import valid_uin

        on, rev = self.enabled(sid)
        if not on or not valid_uin(uid) or not mid or self.blocked(sid, uid):
            return
        _, bot, _, _ = self.h.store.origin(sid)
        pid = self.h.control.display_pid(sid, cfg)
        admin = admin_for(self.h, event, uid)
        ctx = dict(
            context={},
            handles={"F1": uid},
            names={"F1": "当前发言人 " + clean(event.get_sender_name())},
            rev=rev,
            source=evidence_key(uid, mid),
            uid=uid,
            pid=pid,
            admin=admin,
            previous="",
            explicit=set(),
            ambiguous=False,
            verified=self.friend_state(sid, uid) is not None,
            mode=cfg["friend_mode"],
            invited_at=any(
                p.get("type") == "at" and str((p.get("data") or {}).get("qq")) == bot
                for p in event.message_obj.raw_message.get("message", [])
                if isinstance(p, dict)
            ),
            numeric=set(),
            roster_required=False,
        )
        if not admin:
            if ctx["mode"] == "invite" and not ctx["invited_at"]:
                return
            self.mark(sid, "判断", "本轮仅可提议本人")
            return ctx
        omit = Exclusions(self.db, sid, pid)
        roster = self.rosters.get(sid, (0, None))
        live = roster[1] if roster[0] > stamp() else None
        identities = {}
        if live is not None and (bot not in live or uid not in live):
            live = None
        ctx["roster_required"] = live is None

        def add(target, *names):
            if (
                not valid_uin(target)
                or target in (uid, bot)
                or live is not None
                and target not in live
            ):
                return
            for name in names:
                if name and not omit(target, name):
                    identities.setdefault(target, set()).add(clean(name))

        for p in [*event.message_obj.raw_message.get("message", []), *extra_at]:
            if isinstance(p, dict) and p.get("type") == "at":
                info = p.get("data") or {}
                target = str(info.get("qq", ""))
                if valid_uin(target) and target != bot:
                    ctx["explicit"].add(target)
                    add(target, info.get("name") or "本条提及")
        for target in re.findall(r"(?<!\d)[1-9][0-9]{4,11}(?!\d)", text):
            if target != bot:
                ctx["explicit"].add(target)
                ctx["numeric"].add(target)
                add(target, "本条明确号码")
        for target, labels in (live or {}).items():
            add(target, *labels)
        for target, alias, name in self.db.execute(
            "SELECT uid,alias,name FROM members WHERE scope=? AND role=?",
            (sid, self.h.store.relationship_role(cfg, pid)),
        ):
            add(target, alias, name)
        for target, name in self.db.execute(
            "SELECT uid,name FROM group_aliases WHERE scope=? AND pid=? AND ts>?",
            (sid, pid, stamp() - 90 * DAY),
        ):
            add(target, name)
        room = self.h.rooms.get(sid)
        if room:
            for target, name in room.names.items():
                add(target, name)
        if cfg["memory"]:
            for n in self.h.notes.read(sid, pid)[0]:
                if not n["uid"] or (
                    cfg["memory_days"] and n["ts"] < stamp() - cfg["memory_days"] * DAY
                ):
                    continue
                for alias in re.findall(
                    r"(?:群称|被称为|昵称|叫他|叫她|外号|又名|绰号|自称|别名|大家叫)(?:是|为|叫)?[：:「“\s]*([\w·-]{2,15})",
                    n["body"],
                ):
                    add(n["uid"], alias)
        if live and cfg.get("journal") and cfg.get("memory"):
            scene = self.h.history.active(sid, pid, False)
            if scene:
                for target, name in self.db.execute(
                    "SELECT uid,name FROM exchanges WHERE scene=? AND uid!='' ORDER BY n DESC LIMIT 100",
                    (scene["id"],),
                ):
                    add(target, name)
        prev = self.prior(sid, pid, uid)
        if prev:
            add(prev["target"], prev["name"] or "最近核实的人选")
        norm = canonical(text)
        # Retain independent mentions and ties. A name contained entirely in
        # another match is not evidence for a second member.
        spans = {}
        for target, names in identities.items():
            for name in names:
                word = canonical(name)
                if word:
                    for m in re.finditer(re.escape(word), norm):
                        spans.setdefault(m.span(), set()).add(target)
        hits = set()
        end = -1
        for (start, stop), ids in sorted(
            spans.items(), key=lambda p: (p[0][0], -p[0][1])
        ):
            if stop > end:
                if not ids.intersection(ctx["explicit"]):
                    hits.update(ids)
                end = stop
        chosen = ctx["explicit"] | hits
        ctx["ambiguous"] = len(chosen) > 1
        if ctx["ambiguous"]:
            self.mark(sid, "消歧", "本轮涉及多人或同名，等待澄清")
            return ctx
        if not chosen and prev and prev["target"] in identities:
            chosen = {prev["target"]}
            ctx["previous"] = prev["target"]
        # Resolve indirect references only against this group's recent speakers.
        # The model may select a local handle and its corresponding evidence id.
        if not chosen and room and cfg.get("listen") and live:
            for row in reversed(room.lines):
                if len(ctx["context"]) >= 10:
                    break
                if (
                    row.own
                    or row.uid not in identities
                    or row.uid not in live
                    or not row.text
                    or row.ts < stamp() - 1800
                    or omit(row.uid, row.text)
                    or row.uid in ctx["handles"].values()
                    or self.blocked(sid, row.uid)
                ):
                    continue
                key = "F" + str(len(ctx["handles"]) + 1)
                ref = fingerprint(ctx["source"], row.mid, row.uid)[:8]
                ctx["handles"][key] = row.uid
                ctx["names"][key] = " / ".join(sorted(identities[row.uid]))[:48]
                ctx["context"][key] = [ref, re.sub(r"\d{5,}", "…", row.text[:120])]
        for target in chosen:
            if target not in identities or self.blocked(sid, target):
                continue
            ctx["handles"]["F2"] = target
            ctx["names"]["F2"] = (
                "上次已核实 · " if ctx["previous"] else "本次点名 · "
            ) + " / ".join(sorted(identities[target]))[:58]
        self.mark(
            sid, "判断", "同一发言人续指" if ctx["previous"] else "等待角色按上下文判断"
        )
        return ctx

    def roster_ok(self, sid, ctx, target):
        if target == ctx["uid"] or target in ctx.get("numeric", ()):
            return True
        until, live = self.rosters.get(sid, (0, None))
        _, bot, _, _ = self.h.store.origin(sid)
        return bool(
            until > stamp()
            and live
            and bot in live
            and ctx["uid"] in live
            and target in live
        )

    def permitted(self, sid, ctx, item):
        action = item.get("intent")
        if action == "cancel":
            prev = self.prior(sid, ctx["pid"], ctx["uid"])
            with self.db:
                if (
                    prev
                    and not ctx["ambiguous"]
                    and (
                        ctx["previous"] == prev["target"]
                        or ctx["handles"].get(item.get("target")) == prev["target"]
                    )
                ):
                    self.db.execute(
                        """UPDATE friend_proposals SET status='cancelled',changed=?,detail='原提议者已撤销'
                        WHERE scope=? AND status='pending' AND target=? AND id IN
                        (SELECT id FROM friend_origin WHERE issuer=? AND pid=? AND source=?)""",
                        (
                            stamp(),
                            sid,
                            prev["target"],
                            ctx["uid"],
                            ctx["pid"],
                            prev["source"],
                        ),
                    )
                self.db.execute(
                    "DELETE FROM friend_anchor WHERE scope=? AND issuer=? AND pid=?",
                    (sid, ctx["uid"], ctx["pid"]),
                )
                self.db.execute(
                    "DELETE FROM friend_context WHERE scope=? AND issuer=? AND pid=?",
                    (sid, ctx["uid"], ctx["pid"]),
                )
            return False
        if action not in ("request", "continue") or ctx["ambiguous"]:
            return False
        if ctx["admin"] and item.get("intent") and item.get("willing") is not True:
            return False
        if item.get("willing") is not True or item.get("target") not in ctx["handles"]:
            return False
        target = ctx["handles"][item["target"]]
        if item["target"] in ctx["context"]:
            return (
                action in ("request", "consider")
                and item.get("willing") is True
                and item.get("ref") == ctx["context"][item["target"]][0]
            )
        if ctx["previous"]:
            prev = self.prior(sid, ctx["pid"], ctx["uid"])
            return bool(
                action == "continue"
                and prev
                and target == ctx["previous"] == prev["target"]
            )
        return action != "continue" and (
            not ctx["admin"] or target != ctx["uid"] or item.get("self") is True
        )
