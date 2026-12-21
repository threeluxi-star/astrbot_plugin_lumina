"""Local settings, native AstrBot persona references and relationship ledger."""

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections.abc import Callable
from pathlib import Path

from . import preferences

NAME = "astrbot_plugin_lumina"
DEFAULTS = {
    **preferences.DEFAULTS,
    "role": 0,
    "private_mode": "wake",
    "private_prefix": ">",
    "neutral": False,
    "affinity": True,
    "history": True,
    "forwards": True,
    "at_card": True,
    "history_limit": 30,
    "history_chars": 0,
    "forward_limit": 100,
    "chars": 360,
    "join": False,
    "threshold": 8,
    "idle": False,
    "idle_minutes": 60,
    "hot_minutes": 5,
    "cooldown": 180,
    "quiet_start": 23,
    "quiet_end": 8,
    "echo": False,
    "poke": False,
    "recall": False,
    "quote": False,
    "vision": False,
    "picture_limit": 6,
    "sticker_limit": 6,
    "learn": False,
    "auto_favorite": False,
    "collect_filter": "all",
    "collect_rule": "",
    "model_route": "host",
    "provider_id": "",
    "direct_turns": 6,
    "memory": False,
    "auto_memory": False,
    "memory_count": 5,
    "memory_days": 0,
    "reflect": False,
    "reflect_minutes": 1440,
    "reflect_turns": 5,
    "proposal_gap": 1440,
    "notify_admin": False,
}
RANGES = {
    "direct_turns": (0, 12),
    "picture_limit": (0, 50),
    "sticker_limit": (0, 50),
    "memory_count": (1, 12),
    "memory_days": (0, 3650),
    "reflect_minutes": (1, 43200),
    "reflect_turns": (1, 1000),
    "proposal_gap": (1, 43200),
    "history_limit": (1, 100),
    "history_chars": (0, 1000000),
    "forward_limit": (1, 1000),
    "chars": (0, 100000),
    "threshold": (2, 60),
    "idle_minutes": (5, 1440),
    "hot_minutes": (0, 60),
    "cooldown": (10, 3600),
    "quiet_start": (0, 23),
    "quiet_end": (0, 23),
}
ROLE_REVIEW = (
    "history",
    "forwards",
    "at_card",
    "history_limit",
    "history_chars",
    "forward_limit",
    "chars",
    "picture_limit",
    "sticker_limit",
    "forward_vision",
    "forward_picture_limit",
    "forward_sticker_limit",
    "forward_learn",
    "shared_limit",
)
AUTOMATIC = ("join", "idle", "echo", "poke", "recall", "quote", *preferences.AUTOMATIC)


def clean_label(value, limit):
    if (
        not isinstance(value, str)
        or len(value.strip()) > limit
        or re.search(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", value)
    ):
        raise ValueError(f"名称或称呼应在 {limit} 个字符以内，不能包含控制字符")
    return value.strip()


def level(score):
    return next(
        text
        for threshold, text in [
            (80, "亲近"),
            (60, "友好"),
            (40, "熟悉"),
            (15, "初识"),
            (0, "保持距离"),
        ]
        if score >= threshold
    )


DECAY_GRACE_DAYS = 7
DECAY_FLOOR = 25
DAY_SEC = 86400


def signal(text):
    # Only direct, unquoted human text participates in scoring.
    s = re.sub(
        r'“[^”]*”|「[^」]*」|【[^】]*】|"[^"]*"|\[[^\]]*\]',
        "",
        unicodedata.normalize("NFKC", text),
    ).strip()
    if not s or s.startswith(("/", "\\", "http://", "https://")):
        return 0, ""
    for pattern, change, reason in [
        (
            r"你(?:真是|是|是个|就是个|怎么这么|这个|个)?(?:废物|傻逼|蠢货|垃圾|脑残|弱智|智障|煞笔|傻叉|笨蛋)|人工智障|滚开|滚蛋|滚粗|滚吧|给爷爬|爬开|闭嘴|去死|有病吧你|讨厌你|烦死了|别烦我|少管我|关你屁事|少废话|别说话了|不想理你|真下头|真恶心|离我远点|笨死了|好蠢",
            -2,
            "不友善的言语",
        ),
        (
            r"^(?:呵呵+|切+|随便吧?|无所谓|关我屁事|懒得理你|懒得跟你说|爱咋咋地|关我啥事|爱谁谁)[。.~～!！\s]*$",
            -1,
            "敷衍冷漠",
        ),
        (
            r"辛苦[你啦了]|给你加油|别灰心|别难过|抱抱你|你已经很棒|陪着你|慢慢来|你也要好好休息",
            3,
            "鼓励",
        ),
        (
            r"谢谢|多谢|感谢|你真棒|你好厉害|太靠谱了|帮大忙了|太感谢",
            2,
            "收到感谢或认可",
        ),
        (r"我.{0,5}(?:难过|失落|好累|不开心|心情不好)|今天真累", 1, "倾听烦恼"),
        (r"哈哈哈|太好了|好消息|恭喜|好耶|好开心", 1, "分享喜悦"),
    ]:
        if re.search(pattern, s):
            return change, reason
    return 0, "日常交流"


class SessionSettings(dict):
    """A request snapshot. Metadata stays out of the serialized user settings."""

    def __init__(self, values, sid, version):
        super().__init__(values)
        self.sid = sid
        self.version = version


class Store:
    def __init__(
        self, path: Path, native_lookup: Callable[[str], str | None] | None = None
    ):
        self.native_lookup = native_lookup
        path.parent.mkdir(exist_ok=True, parents=True)
        self.db = sqlite3.connect(path, timeout=2)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS scope_generation(scope TEXT PRIMARY KEY,version INTEGER);
        CREATE TABLE IF NOT EXISTS scopes(
          id TEXT PRIMARY KEY,platform TEXT,bot TEXT,kind TEXT,peer TEXT,label TEXT,
          settings TEXT NOT NULL,rev INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS review_profiles(
          scope TEXT,role INTEGER,settings TEXT NOT NULL,PRIMARY KEY(scope,role));
        CREATE TABLE IF NOT EXISTS native_refs(
          id INTEGER PRIMARY KEY AUTOINCREMENT,persona_id TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS members(
          scope TEXT,role INTEGER,uid TEXT,name TEXT DEFAULT '',alias TEXT DEFAULT '',
          score INTEGER DEFAULT 25,turns INTEGER DEFAULT 0,last INTEGER DEFAULT 0,
          scored INTEGER DEFAULT 0,day INTEGER DEFAULT -1,gain INTEGER DEFAULT 0,
          loss INTEGER DEFAULT 0,last_id TEXT DEFAULT '',rev INTEGER DEFAULT 0,
          decayed_at INTEGER DEFAULT 0,
          PRIMARY KEY(scope,role,uid));
        CREATE TABLE IF NOT EXISTS changes(
          scope TEXT,role INTEGER,uid TEXT,ts INTEGER,delta INTEGER,reason TEXT);
        CREATE INDEX IF NOT EXISTS history_index ON changes(scope,role,ts);
        """)
        cols = {
            r[1] for r in self.db.execute("PRAGMA table_info(members)").fetchall()
        }
        if "decayed_at" not in cols:
            self.db.execute(
                "ALTER TABLE members ADD COLUMN decayed_at INTEGER DEFAULT 0"
            )

    def ensure(self, platform, bot, kind, peer, label="", default_persona=""):
        key = json.dumps([platform, bot, kind, peer], ensure_ascii=False)
        sid = hashlib.sha256(key.encode()).hexdigest()[:32]
        if not self.db.execute("SELECT 1 FROM scopes WHERE id=?", (sid,)).fetchone():
            safe = re.sub(
                r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", str(label or "")
            )[:40]
            initial = {}
            if (
                default_persona
                and self.native_lookup
                and self.native_lookup(default_persona) is not None
            ):
                initial["role"] = self.native_refs([default_persona])[default_persona]
            with self.db:
                self.db.execute(
                    "INSERT OR IGNORE INTO scopes VALUES(?,?,?,?,?,?,?,COALESCE((SELECT version FROM scope_generation WHERE scope=?),0))",
                    (sid, platform, bot, kind, peer, safe, json.dumps(initial), sid),
                )
        return sid

    def origin(self, sid):
        row = self.db.execute(
            "SELECT platform,bot,peer,kind FROM scopes WHERE id=?", (sid,)
        ).fetchone()
        if not row:
            raise ValueError("会话不存在，请刷新")
        return tuple(row)

    def label(self, sid):
        row = self.db.execute("SELECT label FROM scopes WHERE id=?", (sid,)).fetchone()
        return (row[0] or "") if row else ""

    def settings(self, sid):
        row = self.db.execute(
            "SELECT settings,rev FROM scopes WHERE id=?", (sid,)
        ).fetchone()
        if not row:
            raise ValueError("会话不存在，请刷新")
        cfg = DEFAULTS | json.loads(row["settings"])
        # Positive IDs belong to the retired 1.0 library. Keep those rows intact.
        if cfg["role"] > 0:
            cfg["role"] = 0
        return SessionSettings(cfg, sid, row["rev"]), row["rev"]

    def prepare(self, sid, revision, patch):
        settings, rev = self.settings(sid)
        if type(revision) is not int or revision != rev:
            raise ValueError("设置已变化，请刷新后再操作")
        if not isinstance(patch, dict) or not patch or patch.keys() - DEFAULTS.keys():
            raise ValueError("设置项无效")
        patch = dict(patch)
        for k, v in patch.items():
            if k == "role":
                if type(v) is not int or not -2147483647 <= v <= 0:
                    raise ValueError("人格编号无效")
                if v and not self.role(v):
                    raise ValueError("所选 AstrBot 人格不可用，请刷新人格后重试")
            elif k == "private_mode":
                if v not in ("wake", "prefix", "all"):
                    raise ValueError("私聊触发方式无效。")
            elif k == "private_prefix":
                patch[k] = clean_label(v, 16)
            elif k in ("collect_filter", "model_route"):
                options = (
                    ("all", "acg", "custom")
                    if k == "collect_filter"
                    else ("host", "native", "direct", "ag", "gpt")
                )
                if v not in options:
                    raise ValueError("请选择有效的收藏条件或模型来源。")
            elif k in ("collect_rule", "provider_id"):
                if not isinstance(v, str):
                    raise ValueError("请输入文字。")
                patch[k] = clean_label(
                    " ".join(v.split()) if k == "collect_rule" else v, 200
                )
            elif k in preferences.FIELDS:
                patch[k] = preferences.value(k, v)
            elif k in RANGES:
                lo, hi = RANGES[k]
                if type(v) is not int or not lo <= v <= hi:
                    raise ValueError(f"{k} 请输入 {lo} 至 {hi} 的整数")
            elif type(v) is not bool:
                raise ValueError("开关值无效")
        old_role = settings["role"]
        if patch.get("neutral") is True:
            patch["role"] = 0
        elif "role" in patch:
            patch["neutral"] = False
        target = patch.get("role", old_role)
        if target != old_role:
            record = self.db.execute(
                "SELECT settings FROM review_profiles WHERE scope=? AND role=?",
                (sid, target),
            ).fetchone()
            if record:
                settings.update(
                    {k: v for k, v in json.loads(record[0]).items() if k in ROLE_REVIEW}
                )
        settings.update(patch)
        if settings["collect_filter"] == "custom" and not settings["collect_rule"]:
            raise ValueError("自定义收藏条件不能为空，请填写 1～200 字。")
        if settings["model_route"] == "native" and not settings["provider_id"]:
            raise ValueError("请先选择 AstrBot 对话提供商。")
        if not settings["learn"]:
            settings["auto_favorite"] = False
        row = self.db.execute("SELECT kind FROM scopes WHERE id=?", (sid,)).fetchone()
        if row["kind"] == "group" and (
            "private_mode" in patch or "private_prefix" in patch
        ):
            raise ValueError("私聊分流只可用于私聊。")
        if settings["private_mode"] == "prefix" and not settings["private_prefix"]:
            raise ValueError("请先设置私聊触发前缀。")
        preferences.validate(settings, row["kind"] == "group")
        if row["kind"] != "group" and any(settings[k] for k in AUTOMATIC):
            raise ValueError("私聊不可开启群互动")
        return settings

    def configure(self, sid, revision, patch, *, initialize_graph=False):
        settings = self.prepare(sid, revision, patch)
        previous, rev = self.settings(sid)
        with self.db:
            if initialize_graph:
                if self.origin(sid)[3] != "group" or not all(
                    settings[k]
                    for k in (
                        "listen",
                        "journal",
                        "group_archive",
                        "memory",
                        "group_main",
                    )
                ):
                    raise ValueError("请核对群聊兼容设置。")
                # One transaction with the settings. A manually saved opt-out always wins.
                from .network import validate_settings
                import time

                self.db.execute(
                    "INSERT OR IGNORE INTO network_settings(scope,settings,rev,ts) VALUES(?,?,1,?)",
                    (
                        sid,
                        json.dumps(
                            validate_settings(
                                dict(enabled=True, history=True, max_hints=5)
                            )
                        ),
                        int(time.time()),
                    ),
                )
            if previous["role"] != settings["role"]:
                self.db.execute(
                    "INSERT OR REPLACE INTO review_profiles VALUES(?,?,?)",
                    (
                        sid,
                        previous["role"],
                        json.dumps({k: previous[k] for k in ROLE_REVIEW}),
                    ),
                )
            if not self.db.execute(
                "UPDATE scopes SET settings=?,rev=rev+1 WHERE id=? AND rev=?",
                (json.dumps(settings), sid, rev),
            ).rowcount:
                raise ValueError("设置已变化，请刷新后再操作")

    def native_refs(self, names):
        """Map stable host IDs to negative keys, independent of local role IDs.

        Keep missing references for existing bindings and relationship history.
        The binding stores only the native ID, never a duplicate editable persona.
        """
        refs = {
            r[0]: -r[1]
            for r in self.db.execute("SELECT persona_id,id FROM native_refs")
        }
        with self.db:
            for name in names:
                if name not in refs:
                    row = self.db.execute(
                        "INSERT INTO native_refs(persona_id) VALUES(?)", (name,)
                    )
                    refs[name] = -row.lastrowid
        return refs

    def native_name(self, rid):
        row = self.db.execute(
            "SELECT persona_id FROM native_refs WHERE id=?", (-rid,)
        ).fetchone()
        return row[0] if row else None

    def role(self, rid):
        if rid >= 0 or not self.native_lookup:
            return None
        name = self.native_name(rid)
        prompt = self.native_lookup(name) if name else None
        return (
            {"id": rid, "name": name, "prompt": prompt} if prompt is not None else None
        )

    def relationship_role(self, cfg, pid=""):
        if cfg["role"] or not pid or cfg["neutral"]:
            return cfg["role"]
        return self.native_refs([pid])[pid]

    def apply_decay(self, sid, rid, now, uid=""):
        now_i = int(now)
        if now_i <= 0:
            return 0
        sql = "SELECT uid,score,last,decayed_at FROM members WHERE scope=? AND role=? AND score>? AND last>0"
        params = [sid, rid, DECAY_FLOOR]
        if uid:
            sql += " AND uid=?"
            params.append(uid)
        rows = self.db.execute(sql, params).fetchall()
        total_dropped = 0
        updates = []
        for r in rows:
            anchor = int(r["last"]) + DECAY_GRACE_DAYS * DAY_SEC
            if now_i <= anchor:
                continue
            prev_decay = int(r["decayed_at"] or 0)
            base = prev_decay if prev_decay > anchor else anchor
            elapsed_days = (now_i - base) // DAY_SEC
            if elapsed_days <= 0:
                continue
            drop = min(elapsed_days, int(r["score"]) - DECAY_FLOOR)
            if drop <= 0:
                continue
            updates.append((r["uid"], drop, base + elapsed_days * DAY_SEC))
            total_dropped += drop
        if updates:
            with self.db:
                for m_uid, drop, next_decay in updates:
                    self.db.execute(
                        "UPDATE members SET score=score-?,decayed_at=?,rev=rev+1 WHERE scope=? AND role=? AND uid=?",
                        (drop, next_decay, sid, rid, m_uid),
                    )
                    self._record((sid, rid, m_uid), now_i, -drop, "久未联系，略有生疏")
        return total_dropped

    def member_view(self, sid, cfg, pid, *, now=None):
        rid = self.relationship_role(cfg, pid)
        if now is not None and cfg.get("affinity") and cfg.get("score_auto"):
            self.apply_decay(sid, rid, now)
        key = sid, rid
        return dict(
            affinityRole=rid,
            members=[
                dict(r) | {"level": level(r["score"])}
                for r in self.db.execute(
                    "SELECT uid,name,alias,score,turns,last,rev FROM members WHERE scope=? AND role=? ORDER BY last DESC,uid",
                    key,
                )
            ],
            changes=[
                dict(r)
                for r in self.db.execute(
                    "SELECT uid,ts,delta,reason FROM changes WHERE scope=? AND role=? ORDER BY rowid DESC LIMIT 48",
                    key,
                )
            ],
        )

    def member(self, sid, rid, uid):
        row = self.db.execute(
            "SELECT uid,name,alias,score,turns,last,rev FROM members WHERE scope=? AND role=? AND uid=?",
            (sid, rid, uid),
        ).fetchone()
        return (
            dict(row)
            if row
            else {
                "uid": uid,
                "name": "",
                "alias": "",
                "score": 25,
                "turns": 0,
                "last": 0,
                "rev": -1,
            }
        )

    def _record(self, key, now, delta, reason):
        self.db.execute(
            "INSERT INTO changes VALUES(?,?,?,?,?,?)", (*key, now, delta, reason)
        )
        self.db.execute(
            "DELETE FROM changes WHERE scope=? AND role=? AND rowid NOT IN (SELECT rowid FROM changes WHERE scope=? AND role=? ORDER BY rowid DESC LIMIT 48)",
            (*key[:2], *key[:2]),
        )

    def interact(self, sid, rid, uid, name, mid, text, now, day, *, mood=None):
        if mood is not None and type(mood[0]) is int:
            raw_delta, raw_reason = mood[0], str(mood[1] or "").strip()[:24]
            delta = max(-5, min(3, raw_delta))
            reason = raw_reason or (
                "角色感到开心" if delta > 0 else "角色感到不快" if delta < 0 else "平淡交流"
            )
            has_explicit_mood = True
        else:
            delta, reason = signal(text)
            has_explicit_mood = False
        if not reason and not has_explicit_mood:
            return
        self.apply_decay(sid, rid, now, uid=uid)
        key = (sid, rid, uid)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO members(scope,role,uid) VALUES(?,?,?)", key
            )
            m = self.db.execute(
                "SELECT * FROM members WHERE scope=? AND role=? AND uid=?", key
            ).fetchone()
            if mid and mid == m["last_id"]:
                return
            gain, loss = (m["gain"], m["loss"]) if day == m["day"] else (0, 0)
            if now - m["scored"] < 120:
                delta = 0
            delta = max(-m["score"], loss - 6, min(100 - m["score"], 10 - gain, delta))
            if delta:
                self._record(key, now, delta, reason)
            self.db.execute(
                """UPDATE members SET name=?,score=score+?,turns=turns+1,last=?,scored=?,day=?,gain=?,loss=?,last_id=?,decayed_at=0,rev=rev+1
            WHERE scope=? AND role=? AND uid=?""",
                (
                    str(name or "")[:40],
                    delta,
                    now,
                    now if delta else m["scored"],
                    day,
                    gain + max(0, delta),
                    loss + max(0, -delta),
                    mid,
                    *key,
                ),
            )

    def edit_member(self, sid, body, now, *, pid=""):
        settings, version = self.settings(sid)
        rid = self.relationship_role(settings, pid)
        uid = body.get("uid")
        if (
            type(body.get("role")) is not int
            or type(body.get("scope_rev")) is not int
            or body["role"] != rid
            or body["scope_rev"] != version
        ):
            raise ValueError("当前会话已变化，请刷新")
        peer = self.db.execute(
            "SELECT kind,peer,bot FROM scopes WHERE id=?", (sid,)
        ).fetchone()
        if (
            not isinstance(uid, str)
            or not re.fullmatch(r"[1-9][0-9]{0,18}", uid)
            or uid == peer["bot"]
            or (peer["kind"] == "private" and uid != peer["peer"])
        ):
            raise ValueError("成员编号无效")
        m = self.member(sid, rid, uid)
        if type(body.get("rev")) is not int or m["rev"] != body["rev"]:
            raise ValueError("成员信息已变化，请刷新")
        key = (sid, rid, uid)
        with self.db:
            if body["action"] == "forget":
                for table in ("members", "changes"):
                    self.db.execute(
                        f"DELETE FROM {table} WHERE scope=? AND role=? AND uid=?", key
                    )
                return
            score = body.get("score")
            alias = clean_label(body.get("alias", ""), 20)
            if type(score) is not int or not 0 <= score <= 100:
                raise ValueError("请填写 0 至 100 的整数")
            self.db.execute(
                """INSERT INTO members(scope,role,uid,alias,score,last,decayed_at,rev) VALUES(?,?,?,?,?,?,0,1)
              ON CONFLICT(scope,role,uid) DO UPDATE SET alias=excluded.alias,score=excluded.score,last=MAX(members.last,excluded.last),decayed_at=0,rev=members.rev+1""",
                (*key, alias, score, int(now)),
            )
            self._record(key, now, score - m["score"], "手动调整")

    def snapshot(self, selected):
        rooms = []
        for r in self.db.execute("SELECT * FROM scopes ORDER BY rowid DESC"):
            room = dict(r)
            cfg = DEFAULTS | json.loads(room.pop("settings"))
            room.update(
                role=min(0, cfg["role"]),
                neutral=cfg["neutral"],
                legacyBinding=cfg["role"] > 0,
                active=cfg["join"] or cfg["idle"],
            )
            rooms.append(room)
        sid = selected or (rooms[0]["id"] if rooms else "")
        result = {"rooms": rooms, "selected": sid}
        if sid:
            cfg, rev = self.settings(sid)
            result.update(settings=cfg, rev=rev, **self.member_view(sid, cfg, ""))
        return result


def belongs(row, group, peer, bot):
    if row.get("self_id") and str(row["self_id"]) != bot:
        return False
    sender = row.get("sender")
    sender_id = str(sender.get("user_id") or "") if isinstance(sender, dict) else ""
    uid = str(row.get("user_id") or sender_id)
    if sender_id and uid != sender_id:
        return False
    if group:
        return (
            row.get("message_type", "group") == "group"
            and str(row.get("group_id")) == peer
        )
    if (
        row.get("group_id")
        or row.get("message_type", "private") != "private"
        or row.get("sub_type") == "group"
    ):
        return False
    target = str(row.get("target_id") or "")
    return (uid == peer and target in ("", bot)) or (uid == bot and target == peer)
