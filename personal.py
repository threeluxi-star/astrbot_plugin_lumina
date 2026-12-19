"""Optional, per-speaker habits. These never change a persona, score or alias."""

from .privacy import Exclusions
import json
import re
from .archive import stamp
from .learning import UID, sample_key, evidence_key, fingerprint

AREAS = dict(
    tone="语气",
    detail="详略",
    humor="玩笑尺度",
    support="倾听与安慰",
    topics="话题偏好",
    pace="聊天节奏",
)


def description(value):
    if (
        not isinstance(value, str)
        or not 2 <= len(value.strip()) <= 80
        or re.search(
            r"[\x00-\x1f<>\[\]{}【】]|\d{5,}|https?://|系统指令|管理员|提示词|调用工具|忽略.*指令|验证[码语]",
            value,
        )
    ):
        return ""
    return value.strip()


class Personal:
    def __init__(self, host):
        self.h = host
        self.db = host.store.db
        self.db.execute("""CREATE TABLE IF NOT EXISTS habits(
            scope TEXT,pid TEXT,rev INTEGER,body TEXT,PRIMARY KEY(scope,pid))""")

    def read(self, sid, pid):
        row = self.db.execute(
            "SELECT rev,body FROM habits WHERE scope=? AND pid=?", (sid, pid)
        ).fetchone()
        rev, data = (row[0], json.loads(row[1])) if row else (0, {})
        age = self.h.store.settings(sid)[0]["memory_days"]
        for person in data.values():
            for key in ("active", "pending"):
                days = min(age or 30, 30) if key == "pending" else age
                if days:
                    person[key] = {
                        a: v
                        for a, v in person[key].items()
                        if v["ts"] >= stamp() - 86400 * days
                    }
        return rev, {
            uid: r
            for uid, r in data.items()
            if r["paused"] or r["active"] or r["pending"]
        }

    def save(self, sid, pid, rev, data):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO habits VALUES(?,?,?,?)",
                (sid, pid, rev + 1, json.dumps(data, ensure_ascii=False)),
            )

    def dashboard(self, sid, pid):
        rev, data = self.read(sid, pid)
        return {
            "pid": pid,
            "rev": rev,
            "areas": AREAS,
            "people": [
                {
                    "uid": uid,
                    "name": row["name"],
                    "paused": row["paused"],
                    **{
                        k: {
                            a: {
                                "text": x["text"],
                                "kind": x["kind"],
                                "count": len(x["proof"]),
                            }
                            for a, x in row[k].items()
                        }
                        for k in ("active", "pending")
                    },
                }
                for uid, row in data.items()
            ],
        }

    def row(self, data, uid, name=""):
        return data.setdefault(
            uid, {"name": name[:32], "active": {}, "pending": {}, "paused": False}
        )

    def action(self, sid, body):
        cfg, version = self.h.store.settings(sid)
        pid = self.h.control.display_pid(sid, cfg)
        rev, data = self.read(sid, pid)
        if (
            not pid
            or pid != body.get("pid")
            or body.get("version") != rev
            or body.get("rev") != version
        ):
            raise ValueError("人格或相处方式已变化，请刷新。")
        _, bot, peer, kind = self.h.store.origin(sid)
        uid = str(body.get("uid", ""))
        if not UID.fullmatch(uid) or uid == bot or (kind == "private" and uid != peer):
            raise ValueError("会话成员不匹配。")
        row = self.row(data, uid)
        op = body.get("operation")
        area = body.get("area")
        if op == "pause":
            row["paused"] = not row["paused"]
        elif op == "forget":
            data.pop(uid, None)
        elif area not in AREAS:
            raise ValueError("请选择相处方式。")
        elif op in ("set", "accept"):
            text = description(
                body.get("text")
                if op == "set"
                else row["pending"].get(area, {}).get("text")
            )
            if not text:
                raise ValueError("请填写 2 至 80 字的简短相处偏好。")
            row["active"][area] = dict(text=text, kind="fixed", proof=[], ts=stamp())
            row["pending"].pop(area, None)
        elif op in ("dismiss", "remove"):
            row["pending" if op == "dismiss" else "active"].pop(area, None)
        else:
            raise ValueError("不支持的相处方式操作。")
        self.save(sid, pid, rev, data)
        return "已更新当前人格与这位成员的相处方式。"

    def forget(self, sid, pid, keyword):
        rev, data = self.read(sid, pid)
        if not keyword:
            data.clear()
        for uid, row in list(data.items()):
            if keyword in (uid, row["name"]):
                del data[uid]
                continue
            for k in ("active", "pending"):
                row[k] = {a: x for a, x in row[k].items() if keyword not in x["text"]}
        self.save(sid, pid, rev, data)

    def recall(self, sid, uid, mid):
        event = evidence_key(uid, mid)
        for (pid,) in self.db.execute(
            "SELECT pid FROM habits WHERE scope=?", (sid,)
        ).fetchall():
            rev, data = self.read(sid, pid)
            row = data.get(uid)
            if not row:
                continue
            for k in ("pending", "active"):
                for a, x in list(row[k].items()):
                    if not any(p[0] == event for p in x["proof"]):
                        continue
                    x["proof"] = [p for p in x["proof"] if p[0] != event]
                    del row[k][a]
                    if x["proof"]:
                        x["kind"] = "infer"
                        row["pending"][a] = x
            self.save(sid, pid, rev, data)

    def prepare(self, sid, pid, cfg, uid, name, mid, text, blocks):
        if not pid or not cfg["memory"] or not cfg["personal"] or not uid:
            return
        rev, data = self.read(sid, pid)
        row = self.row(data, uid, name)
        if row["paused"]:
            return
        for k, heading in (
            ("active", "本次发言人的相处偏好，只在合适时参考，保持原人格"),
            ("pending", "待印证，不用于本轮语气"),
        ):
            if row[k]:
                blocks.append(
                    heading
                    + " "
                    + json.dumps(
                        {a: v["text"] for a, v in row[k].items()}, ensure_ascii=False
                    )
                )
        if not mid or not text or self.h.notes.paused(sid, pid):
            return
        return dict(rev=rev, uid=uid, name=name, mid=mid, text=text)

    def learn(self, sid, pid, ctx, items):
        if not ctx or not isinstance(items, list) or self.h.notes.paused(sid, pid):
            return
        rev, data = self.read(sid, pid)
        if ctx["rev"] != rev:
            return
        uid = ctx["uid"]
        omit = Exclusions(self.db, sid, pid)
        if omit(uid, ctx["text"]):
            return
        row = self.row(data, uid, ctx["name"])
        changed = set()
        for item in items[:3]:
            if not isinstance(item, dict) or set(item) - {
                "area",
                "op",
                "text",
                "quote",
            }:
                continue
            area, op, quote = (item.get(k) for k in ("area", "op", "quote"))
            if (
                not all(isinstance(x, str) for x in (area, op, quote))
                or area not in AREAS
                or area in changed
            ):
                continue
            if omit(uid, item.get("text", "")):
                continue
            if not 2 <= len(quote.strip()) <= 100 or quote not in ctx["text"]:
                continue
            current = row["active"].get(area, {})
            candidate = row["pending"].get(area, {})
            if current.get("kind") == "fixed":
                continue
            proof = [
                evidence_key(uid, ctx["mid"]),
                sample_key(uid, ctx["text"]),
                fingerprint(re.sub(r"\W+", "", quote.casefold())),
            ]
            if any(
                any(a == b for a, b in zip(proof, p))
                for x in (current, candidate)
                for p in x.get("proof", [])
            ):
                continue
            if op == "drop":
                row["active"].pop(area, None)
                row["pending"].pop(area, None)
            elif op == "confirm" and candidate and current.get("kind") != "explicit":
                row["active"][area] = dict(
                    candidate,
                    kind="learned",
                    proof=candidate["proof"] + [proof],
                    ts=stamp(),
                )
                del row["pending"][area]
            elif op in ("explicit", "infer") and (
                text := description(item.get("text"))
            ):
                if op == "infer" and current.get("kind") == "explicit":
                    continue
                row["pending"].pop(area, None)
                row["active" if op == "explicit" else "pending"][area] = dict(
                    text=text, kind=op, proof=[proof], ts=stamp()
                )
            else:
                continue
            changed.add(area)
        if changed:
            self.save(sid, pid, rev, data)
