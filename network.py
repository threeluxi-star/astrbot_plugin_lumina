"""Per-group member interaction graph with recall erasure and manual labels."""

import json
import re
import time

from .archive import stamp
from .learning import NetworkLearning

DIGITS = re.compile(r"^[1-9][0-9]{3,18}$")
LABEL_RE = re.compile(r"^[\w ·、_-]{1,18}$", re.U)
BAD_LABEL_RE = re.compile(r"\d{5,}|提示词|系统指令|调用工具|忽略指令", re.I)
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")

RETENTION_SECONDS = 90 * 86400
MAX_EDGES = 1600

DEFAULTS = {
    "enabled": False,
    "hints": True,
    "history": False,
    "mode": "auto",
    "max_hints": 4,
}
MODES = ("auto", "review", "off")


def pair_key(a, b):
    return f"{a}:{b}" if a < b else f"{b}:{a}"


def clean_name(text):
    return " ".join(CONTROL_RE.sub(" ", str(text or "")).split())[:32]


def clean_label(text):
    val = str(text or "").strip()
    if not val:
        return ""
    if (
        len(val) > 18
        or not LABEL_RE.fullmatch(val)
        or BAD_LABEL_RE.search(val)
        or CONTROL_RE.search(val)
    ):
        raise ValueError("关系备注限 18 字，仅支持常规文字，不可包含长数字或指令词。")
    return val


def validate_settings(raw):
    if not isinstance(raw, dict):
        raise ValueError("关系网设置格式无效。")
    out = dict(DEFAULTS)
    for k in ("enabled", "hints", "history"):
        if k in raw:
            if type(raw[k]) is not bool:
                raise ValueError(f"{k} 必须为布尔值。")
            out[k] = raw[k]
    if "mode" in raw:
        if raw["mode"] not in MODES:
            raise ValueError("关系网模式仅支持 auto、review 或 off。")
        out["mode"] = raw["mode"]
    if "max_hints" in raw:
        v = raw["max_hints"]
        if type(v) is not int or not 1 <= v <= 8:
            raise ValueError("每次最多参考关系数应在 1 到 8 之间。")
        out["max_hints"] = v
    return out


class GroupNetwork(NetworkLearning):
    def __init__(self, host):
        self.h = host
        self.db = host.store.db
        self.init_learning()
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS network_settings(
            scope TEXT PRIMARY KEY,
            settings TEXT NOT NULL,
            rev INTEGER NOT NULL DEFAULT 0,
            ts INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS network_edges(
            scope TEXT NOT NULL,
            mid TEXT NOT NULL,
            sender TEXT NOT NULL,
            target TEXT NOT NULL,
            via TEXT NOT NULL,
            ts INTEGER NOT NULL,
            PRIMARY KEY(scope, mid, sender, target)
        );
        CREATE INDEX IF NOT EXISTS network_edges_scope
            ON network_edges(scope, ts DESC);
        CREATE TABLE IF NOT EXISTS network_notes(
            scope TEXT NOT NULL,
            pair_key TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            ts INTEGER NOT NULL,
            PRIMARY KEY(scope, pair_key)
        );
        CREATE TABLE IF NOT EXISTS network_names(
            scope TEXT NOT NULL,
            uid TEXT NOT NULL,
            name TEXT NOT NULL,
            ts INTEGER NOT NULL,
            PRIMARY KEY(scope, uid)
        );
        """)

    def _require_group(self, sid):
        _, _, _, kind = self.h.store.origin(sid)
        if kind != "group":
            raise ValueError("群成员关系网仅支持群聊会话。")

    def get_settings(self, sid):
        row = self.db.execute(
            "SELECT settings, rev FROM network_settings WHERE scope=?", (sid,)
        ).fetchone()
        if not row:
            return dict(DEFAULTS), 0
        try:
            saved = json.loads(row["settings"])
        except ValueError:
            saved = {}
        return DEFAULTS | {k: saved[k] for k in DEFAULTS if k in saved}, row["rev"]

    def member_name(self, sid, uid):
        sid = self.bucket(sid)
        row = self.db.execute(
            "SELECT name FROM network_names WHERE scope=? AND uid=?", (sid, uid)
        ).fetchone()
        return row["name"] if row else ""

    def _prune(self, sid):
        cutoff = stamp() - RETENTION_SECONDS
        with self.db:
            self.db.execute(
                "DELETE FROM network_edges WHERE scope=? AND ts<?", (sid, cutoff)
            )
            self.db.execute(
                """DELETE FROM network_edges
                   WHERE scope=? AND rowid NOT IN (
                       SELECT rowid FROM network_edges
                       WHERE scope=? ORDER BY ts DESC LIMIT ?
                   )""",
                (sid, sid, MAX_EDGES),
            )

    def observe(
        self,
        sid,
        bot,
        mid,
        sender_uid,
        sender_name="",
        *,
        mentions=(),
        quote_uid="",
        quote_name="",
        text="",
        now=None,
    ):
        cfg, _ = self.get_settings(sid)
        if not cfg["enabled"] or cfg["mode"] == "off":
            return 0
        if not DIGITS.fullmatch(str(sender_uid or "")) or sender_uid == bot or not mid:
            return 0
        sid = self.bucket(sid)
        self.remember_line(sid, sender_uid, sender_name, mid, text)
        ts = int(now if now is not None else time.time())
        targets = {}
        for target in mentions or ():
            t = str(target or "")
            if DIGITS.fullmatch(t) and t != bot and t != sender_uid:
                targets[t] = "at"
        q = str(quote_uid or "")
        if DIGITS.fullmatch(q) and q != bot and q != sender_uid:
            targets[q] = "both" if q in targets else "quote"
        if not targets:
            if name := clean_name(sender_name):
                with self.db:
                    self.db.execute(
                        "INSERT OR REPLACE INTO network_names VALUES(?,?,?,?)",
                        (sid, sender_uid, name, ts),
                    )
            return 0
        with self.db:
            if name := clean_name(sender_name):
                self.db.execute(
                    "INSERT OR REPLACE INTO network_names VALUES(?,?,?,?)",
                    (sid, sender_uid, name, ts),
                )
            if q and (qname := clean_name(quote_name)):
                self.db.execute(
                    "INSERT OR REPLACE INTO network_names VALUES(?,?,?,?)",
                    (sid, q, qname, ts),
                )
            for target, via in targets.items():
                self.db.execute(
                    """INSERT OR REPLACE INTO network_edges(
                           scope, mid, sender, target, via, ts
                       ) VALUES(?,?,?,?,?,?)""",
                    (sid, str(mid), sender_uid, target, via, ts),
                )
        self._prune(sid)
        return len(targets)

    def recall(self, sid, uid, mid):
        if not mid:
            return
        if (
            self.get_settings(sid)[0]["enabled"]
            or self.db.execute(
                "SELECT 1 FROM group_speech WHERE scope=? LIMIT 1", (sid,)
            ).fetchone()
        ):
            self.retract(sid, uid, mid)

    def _pairs(self, sid):
        real = sid
        sid = self.bucket(real)
        cutoff = stamp() - RETENTION_SECONDS
        rows = self.db.execute(
            """SELECT sender, target, via, ts FROM network_edges
               WHERE scope=? AND ts>=? AND via!='dialog' ORDER BY ts DESC LIMIT ?""",
            (sid, cutoff, MAX_EDGES),
        ).fetchall()
        names = {
            r["uid"]: r["name"]
            for r in self.db.execute(
                "SELECT uid, name FROM network_names WHERE scope=?", (sid,)
            )
        }
        room = self.h.rooms.get(real)
        if room:
            for uid, name in room.names.items():
                if name:
                    names[uid] = name
        notes = {
            r["pair_key"]: {"label": r["label"], "status": r["status"], "ts": r["ts"]}
            for r in self.db.execute(
                "SELECT pair_key, label, status, ts FROM network_notes WHERE scope=?",
                (sid,),
            )
        }
        stats = {}
        weights = {"both": 3, "quote": 2, "at": 2, "dialog": 1}
        for r in rows:
            a, b = (r["sender"], r["target"])
            if a == b:
                continue
            pk = pair_key(a, b)
            item = stats.setdefault(
                pk,
                {
                    "pair": pk,
                    "a": min(a, b),
                    "b": max(a, b),
                    "count": 0,
                    "direct": 0,
                    "weight": 0,
                    "last": 0,
                },
            )
            item["count"] += 1
            item["mentions"] = item.get("mentions", 0) + int(r["via"] in ("at", "both"))
            item["quotes"] = item.get("quotes", 0) + int(r["via"] in ("quote", "both"))
            if r["via"] != "dialog":
                item["direct"] += 1
            item["weight"] += weights.get(r["via"], 1)
            item["last"] = max(item["last"], r["ts"])
        for pk, note in notes.items():
            if pk not in stats and ":" in pk:
                a, b = pk.split(":", 1)
                stats[pk] = {
                    "pair": pk,
                    "a": a,
                    "b": b,
                    "count": 0,
                    "direct": 0,
                    "weight": 0,
                    "last": note["ts"],
                }
        self.decorate_pairs(sid, self.get_settings(real)[0]["mode"], stats, notes)
        out = []
        for pk, item in stats.items():
            note = notes.get(pk)
            out.append(
                {
                    "pair": pk,
                    "a": item["a"],
                    "b": item["b"],
                    "nameA": names.get(item["a"]) or f"成员{item['a'][-4:]}",
                    "nameB": names.get(item["b"]) or f"成员{item['b'][-4:]}",
                    "count": item["count"],
                    "direct": item["direct"],
                    "weight": item["weight"],
                    "votes": item.get("votes", 0),
                    "mentions": item.get("mentions", 0),
                    "quotes": item.get("quotes", 0),
                    "proof": item.get("proof", []),
                    "sources": item.get("sources", {}),
                    "label": note["label"] if note else "",
                    "status": note["status"] if note else "auto",
                    "last": item["last"],
                }
            )
        out.sort(
            key=lambda x: (
                bool(x["label"]),
                x["weight"],
                x["count"],
                x["last"],
            ),
            reverse=True,
        )
        return out

    def hint(self, sid, active_uids=()):
        cfg, _ = self.get_settings(sid)
        if not cfg["enabled"] or not cfg["hints"] or cfg["mode"] == "off":
            return ""
        pairs = self._pairs(sid)
        if not pairs:
            return ""
        active = {str(u) for u in (active_uids or ()) if u}
        selected = []
        for item in pairs:
            if item["status"] in ("candidate", "dismissed"):
                continue
            if cfg["mode"] == "review" and not (
                item["label"] and item["status"] == "active"
            ):
                continue
            if not item["label"] or item["status"] not in ("learned", "active"):
                continue
            relevant = not active or item["a"] in active or item["b"] in active
            if not relevant:
                continue
            desc = item["label"]
            selected.append(f"{item['nameA']} ↔ {item['nameB']}：{desc}")
            if len(selected) >= cfg["max_hints"]:
                break
        if not selected:
            return ""
        return (
            "以下为本群成员互动关系参考，仅作聊天背景，不用于授权或推测隐私："
            + json.dumps(selected, ensure_ascii=False)
        )

    def dashboard(self, sid):
        cfg, rev = self.get_settings(sid)
        pairs = self._pairs(sid)
        options, _ = self.h.store.settings(sid)
        pid = self.h.control.display_pid(sid, options)
        progress = self.evidence(sid, pid, options, True)
        sid = self.bucket(sid)
        edges = self.db.execute(
            "SELECT COUNT(*) FROM network_edges WHERE scope=? AND via!='dialog'", (sid,)
        ).fetchone()[0]
        members = {p["a"] for p in pairs} | {p["b"] for p in pairs}
        return {
            "rev": rev,
            "settings": cfg,
            "pairs": pairs,
            "progress": progress,
            "pid": pid,
            "version": self.load_learning(sid)["rev"],
            "edgeCount": edges,
            "memberCount": len(members),
        }

    async def action(self, sid, body):
        self._require_group(sid)
        op = body.get("operation")
        cfg, rev = self.get_settings(sid)
        key = self.bucket(sid)
        state = self.load_learning(key)
        if (
            body.get("version", state["rev"]) != state["rev"]
            or body.get("policy_rev", rev) != rev
            or (
                "pid" in body
                and body["pid"]
                != self.h.control.display_pid(sid, self.h.store.settings(sid)[0])
            )
        ):
            raise ValueError("群关系或人格已变化，请刷新。")
        if op == "settings":
            if body.get("policy_rev") != rev:
                raise ValueError("关系网设置已在别处更新，请刷新。")
            updated = validate_settings(body.get("settings"))
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO network_settings VALUES(?,?,?,?)",
                    (sid, json.dumps(updated, ensure_ascii=False), rev + 1, stamp()),
                )
            self.recent.pop(key, None)
            return "群成员关系网设置已保存。"
        _, bot, _, _ = self.h.store.origin(sid)
        sid = key
        if bot in str(body.get("pair", "")).split(":"):
            raise ValueError("请选择两位不同的群友。")
        if op == "dismiss":
            pair = str(body.get("pair", ""))
            if not any(v["pair"] == pair for v in state["votes"]):
                raise ValueError("关系已变化。")
            with self.db:
                self.db.execute(
                    "INSERT OR REPLACE INTO network_notes VALUES(?,?,?,?,?)",
                    (sid, pair, "", "dismissed", stamp()),
                )
                self.save_learning(key, state)
            return "已忽略该关系。移除记录后可重新学习。"
        if op == "label":
            pk = str(body.get("pair") or "").strip()
            parts = pk.split(":")
            if (
                len(parts) != 2
                or not all(DIGITS.fullmatch(x) for x in parts)
                or parts[0] >= parts[1]
            ):
                raise ValueError("成员对标识无效。")
            label = clean_label(body.get("label") or "")
            with self.db:
                if label:
                    self.db.execute(
                        "INSERT OR REPLACE INTO network_notes VALUES(?,?,?,?,?)",
                        (sid, pk, label, "active", stamp()),
                    )
                else:
                    self.db.execute(
                        "DELETE FROM network_notes WHERE scope=? AND pair_key=?",
                        (sid, pk),
                    )
            self.save_learning(key, state)
            return "已更新成员关系备注。"
        if op == "delete_pair":
            pk = str(body.get("pair") or "").strip()
            parts = pk.split(":")
            if len(parts) != 2 or not all(DIGITS.fullmatch(x) for x in parts):
                raise ValueError("成员对标识无效。")
            a, b = parts
            with self.db:
                self.db.execute(
                    "DELETE FROM network_notes WHERE scope=? AND pair_key=?",
                    (sid, pk),
                )
                self.db.execute(
                    """DELETE FROM network_edges
                       WHERE scope=? AND ((sender=? AND target=?) OR (sender=? AND target=?))""",
                    (sid, a, b, b, a),
                )
            state["votes"] = [v for v in state["votes"] if v["pair"] != pk]
            self.save_learning(key, state)
            return "已移除该组关系记录。"
        if op == "clear":
            self.recent.pop(sid, None)
            self.save_learning(key, dict(state, seen=[], votes=[]))
            with self.db:
                self.db.execute("DELETE FROM network_scanned WHERE bucket=?", (key,))
                self.db.execute("DELETE FROM network_edges WHERE scope=?", (sid,))
                self.db.execute("DELETE FROM network_notes WHERE scope=?", (sid,))
                self.db.execute("DELETE FROM network_names WHERE scope=?", (sid,))
            return "已清空本群关系网记录。"
        raise ValueError("不支持的关系网操作。")
