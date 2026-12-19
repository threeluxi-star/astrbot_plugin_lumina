"""Local attribution of model suggestions. Store fingerprints, never evidence text."""

from .privacy import Exclusions
import hashlib
import json
import re
from collections import Counter, defaultdict, deque

from .archive import stamp

LABELS = dict(
    game="一起玩游戏",
    joke="互相打趣",
    help="互相帮忙",
    hobby="交流爱好",
    plan="相约活动",
    team="一起协作",
)
UID = re.compile(r"[1-9]\d{3,18}")
WINDOW = 90 * 86400


def fingerprint(*items):
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()[
        :24
    ]


def sample_key(uid, text):
    return fingerprint(uid, re.sub(r"\W+", "", text.casefold())[:320])


def evidence_key(uid, mid):
    return fingerprint(uid, str(mid))


class NetworkLearning:
    def init_learning(self):
        self.recent = defaultdict(lambda: deque(maxlen=48))
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS group_speech(id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT,pid TEXT,marker TEXT,uid TEXT,name TEXT,body TEXT,ref TEXT,ts INTEGER,UNIQUE(scope,pid,marker));
        CREATE INDEX IF NOT EXISTS speech_rows ON group_speech(scope,pid,id);
        CREATE INDEX IF NOT EXISTS speech_mark ON group_speech(scope,pid,ref);
        CREATE TABLE IF NOT EXISTS network_scanned(bucket TEXT,ref TEXT,PRIMARY KEY(bucket,ref));
        CREATE TABLE IF NOT EXISTS network_owner(scope TEXT PRIMARY KEY, persona TEXT);
        CREATE TABLE IF NOT EXISTS network_learning(bucket TEXT PRIMARY KEY,state TEXT);
        """)

    def bucket(self, sid):
        pid = self.h.control.display_pid(sid, self.h.store.settings(sid)[0])
        if not pid:
            return (
                sid + ":unbound"
                if self.db.execute(
                    "SELECT 1 FROM network_owner WHERE scope=?", (sid,)
                ).fetchone()
                else sid
            )
        # Assign pre-upgrade rows once. Subsequent personas have their own notes.
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO network_owner VALUES(?,?)", (sid, pid)
            )
        owner = self.db.execute(
            "SELECT persona FROM network_owner WHERE scope=?", (sid,)
        ).fetchone()
        return sid if owner[0] == pid else sid + ":" + fingerprint(pid)

    def load_learning(self, key):
        row = self.db.execute(
            "SELECT state FROM network_learning WHERE bucket=?", (key,)
        ).fetchone()
        return (
            json.loads(row[0])
            if row
            else {"seen": [], "votes": [], "rev": 0, "recalled": []}
        )

    def save_learning(self, key, state):
        state["votes"] = [v for v in state["votes"] if v["ts"] >= stamp() - WINDOW][
            -1600:
        ]
        state["seen"] = list(dict.fromkeys(state["seen"]))[-5000:]
        state["recalled"] = state["recalled"][-512:]
        state["rev"] += 1
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO network_learning VALUES(?,?)",
                (key, json.dumps(state, ensure_ascii=False)),
            )

    def remember_line(self, key, uid, name, mid, text):
        if not isinstance(text, str) or not text.strip():
            return
        self.recent[key].append(
            (stamp(), uid, name[:32], text.strip()[:320], evidence_key(uid, mid))
        )

    def retract(self, sid, uid, mid):
        marker = evidence_key(uid, mid)
        with self.db:
            refs = {
                r[0]
                for r in self.db.execute(
                    "SELECT ref FROM group_speech WHERE scope=? AND marker=?",
                    (sid, marker),
                )
            }
            self.db.execute(
                "DELETE FROM group_speech WHERE scope=? AND marker=?", (sid, marker)
            )
        # A persona may have changed between receipt and withdrawal.
        keys = {
            self.bucket(sid),
            sid,
            *(k for k in self.recent if k.startswith(sid + ":")),
        }
        keys.update(
            row[0]
            for row in self.db.execute(
                "SELECT bucket FROM network_learning WHERE bucket LIKE ?", (sid + ":%",)
            )
        )
        with self.db:
            for key in keys:
                self.db.execute(
                    "DELETE FROM network_edges WHERE scope=? AND mid=? AND sender=?",
                    (key, str(mid), str(uid)),
                )
                state = self.load_learning(key)
                erased = {
                    sample_key(r[1], r[3]) for r in self.recent[key] if r[4] == marker
                }
                self.recent[key] = deque(
                    (r for r in self.recent[key] if r[4] != marker), maxlen=48
                )
                erased.update(refs)
                state["recalled"].extend([marker, *erased])
                state["votes"] = [
                    v
                    for v in state["votes"]
                    if v["event"] != marker and v["ref"] not in erased
                ]
                self.save_learning(key, state)

    def forget_evidence(self, sid, pid, omit, purge):
        key = self.bucket(sid)
        if self.h.control.display_pid(sid, self.h.store.settings(sid)[0]) != pid:
            return
        state = self.load_learning(key)
        erased = set()
        with self.db:
            rows = self.db.execute(
                "SELECT id,uid,body,ref FROM group_speech WHERE scope=? AND pid=?",
                (sid, pid),
            ).fetchall()
            for i, uid, body, ref in rows:
                if purge or omit(uid, body):
                    erased.add(ref)
                    self.db.execute("DELETE FROM group_speech WHERE id=?", (i,))
            for _, uid, _, text, _ in self.recent[key]:
                if purge or omit(uid, text):
                    erased.add(sample_key(uid, text))
            self.recent.pop(key, None)
            state["votes"] = [
                v
                for v in state["votes"]
                if not purge
                and v["via"] != "M"
                and v["ref"] not in erased
                and not any(omit(x) for x in v["pair"].split(":"))
            ]
            self.save_learning(key, state)

    def history_samples(self, sid, pid, cfg, times=None):
        history, memory = {}, []
        now = stamp()
        cutoff = now - WINDOW
        omit = Exclusions(self.db, sid, pid)
        if pid and cfg["journal"]:

            def retain(rows):
                for uid, name, text, ts in rows:
                    if not UID.fullmatch(uid) or omit(uid, name, text):
                        continue
                    key = sample_key(uid, text)
                    if key not in history or ts > history[key][0]:
                        history[key] = (ts, (uid, name, text))

            if cfg["group_archive"]:
                retain(
                    self.db.execute(
                        """SELECT uid,name,substr(body,1,320),ts FROM group_speech g
                       WHERE scope=? AND pid=? AND ts BETWEEN ? AND ?
                       AND NOT EXISTS (SELECT 1 FROM network_scanned c WHERE c.bucket=? AND g.ref=c.ref)
                       ORDER BY ts DESC,id DESC LIMIT 64""",
                        (sid, pid, cutoff, now, self.bucket(sid)),
                    )
                )
            scene = self.h.history.active(sid, pid, False)
            if scene:
                retain(
                    self.db.execute(
                        """SELECT uid,name,substr(question,1,320),ts FROM exchanges
                       WHERE scene=? AND uid!='' AND ts BETWEEN ? AND ? ORDER BY ts DESC,n DESC""",
                        (scene["id"], cutoff, now),
                    )
                )
        if pid and cfg["memory"] and not self.h.notes.paused(sid, pid):
            for row in self.h.notes.read(sid, pid)[0]:
                if cfg["memory_days"] and row["ts"] < now - 86400 * cfg["memory_days"]:
                    continue
                if not omit(row["uid"], row["body"]):
                    memory.append((row["uid"], "", row["body"][:320]))
        if times is not None:
            times.update({ref: item[0] for ref, item in history.items()})
        return [
            r for _, r in sorted(history.values(), key=lambda v: v[0], reverse=True)
        ], memory

    def evidence(self, sid, pid, cfg, progress_only=False):
        settings, version = self.get_settings(sid)
        if not settings["enabled"] or settings["mode"] == "off" or not pid:
            return {}
        if self.h.control.display_pid(sid, cfg) != pid:
            return {}
        key = self.bucket(sid)
        state = self.load_learning(key)
        _, bot, _, _ = self.h.store.origin(sid)
        omit = Exclusions(self.db, sid, pid)
        seen = set(state["seen"])
        seen.update(
            v[0]
            for v in self.db.execute(
                "SELECT ref FROM network_scanned WHERE bucket=?", (key,)
            )
        )
        withdrawn = set(state["recalled"])
        names = {
            r[0]: r[1]
            for r in self.db.execute(
                "SELECT uid,name FROM network_names WHERE scope=? ORDER BY ts DESC LIMIT 300",
                (key,),
            )
        }
        aliases = {
            r[0]: r[1] or r[2]
            for r in self.db.execute(
                "SELECT uid,alias,name FROM members WHERE scope=? AND role=? LIMIT 300",
                (sid, self.h.store.relationship_role(cfg, pid)),
            )
        }
        roster, refs, materials = {}, {}, {}
        included, scanned = set(), set()
        source_times = {}

        def member(uid, name=""):
            if not UID.fullmatch(str(uid)) or uid == bot:
                return ""
            token = "P" + str(len(roster) + 1)
            return roster.setdefault(
                uid, (token, (aliases.get(uid) or name or names.get(uid) or token)[:32])
            )[0]

        def add(kind, uid, name, text, mid=""):
            ref = sample_key(uid, text)
            if ref in withdrawn or mid in withdrawn or not text or uid == bot:
                return
            if kind != "D":
                scanned.add(ref)
            if ref in included:
                return
            included.add(ref)
            handle = member(uid, name)
            if not handle and kind != "M":
                return
            token = kind + str(len(refs) + 1)
            refs[token] = (uid, ref, mid or ref, kind)
            materials[token] = [handle, text]

        for ts, uid, name, text, mid in list(self.recent[key])[-16:]:
            if ts >= stamp() - 7200 and not omit(uid, text):
                add("D", uid, name, text, mid)
                source_times[mid] = ts
        progress = {}
        pages = (
            self.history_samples(sid, pid, cfg, source_times)
            if settings["history"]
            else ([], [])
        )
        for kind, rows, limit in zip(("H", "M"), pages, (24, 8)):
            covered = seen | withdrawn
            fresh = [r for r in rows if sample_key(r[0], r[2]) not in covered]
            progress[kind] = [len(rows) - len(fresh), len(rows)]
            if (
                kind == "H"
                and cfg.get("group_archive")
                and cfg["journal"]
                and progress_only
            ):
                total, done = self.db.execute(
                    """SELECT COUNT(*),COUNT(c.ref) FROM group_speech g LEFT JOIN network_scanned c
                    ON c.bucket=? AND c.ref=g.ref WHERE g.scope=? AND g.pid=? AND g.ts BETWEEN ? AND ?""",
                    (key, sid, pid, stamp() - WINDOW, stamp()),
                ).fetchone()
                if total:
                    progress[kind] = [done, total]
            batch = fresh[:limit]
            if kind == "H":
                batch.reverse()  # Newest page first, chronological within that page.
            for row in batch:
                add(kind, *row)
        if progress_only:
            return progress
        if not refs:
            return {}
        for uid, name in list(aliases.items())[:50]:
            if name and any(name in t for _, t in materials.values()):
                member(uid, name)
        # Bind recent real at/quote edges to the same evidence ids. One
        # utterance remains one vote even when it appears in the history scan.
        direct = {}
        by_event = {v[2]: k for k, v in refs.items() if v[3] == "D"}
        for mid, sender, target, via in self.db.execute(
            "SELECT mid,sender,target,via FROM network_edges WHERE scope=? AND via IN ('at','quote','both') ORDER BY ts DESC,rowid DESC LIMIT 32",
            (key,),
        ):
            ref = by_event.get(evidence_key(sender, mid))
            if (
                ref
                and not omit(target, names.get(target, ""))
                and (handle := member(target))
            ):
                direct.setdefault(ref, []).append([handle, via])
                if len(direct) >= 8:
                    break
        return dict(
            key=key,
            scanned=scanned,
            source_times=source_times,
            revision=state["rev"],
            version=version,
            refs=refs,
            roster={i[0]: u for u, i in roster.items()},
            source={
                "成员": dict(roster.values()),
                "材料": materials,
                "真实指向": direct,
            },
            guard=self.source_guard(sid, pid, cfg),
        )

    def source_guard(self, sid, pid, cfg):
        scene = self.h.history.active(sid, pid, False) if cfg["journal"] else None
        return (
            self.h.notes.read(sid, pid)[1] if cfg["memory"] else 0,
            (scene["id"], scene["rev"]) if scene and scene["rev"] else None,
        )

    def apply_links(self, sid, pid, ctx, links):
        if not ctx:
            return
        cfg, _ = self.h.store.settings(sid)
        key = ctx["key"]
        state = self.load_learning(key)
        if (
            key != self.bucket(sid)
            or self.get_settings(sid)[1] != ctx["version"]
            or state["rev"] != ctx["revision"]
            or self.source_guard(sid, pid, cfg) != ctx["guard"]
        ):
            return
        scanned = ctx.get("scanned", ())
        state["seen"].extend(scanned)
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO network_scanned VALUES(?,?)",
                ((key, ref) for ref in scanned),
            )
        claimed = set()
        for entry in links[:4] if isinstance(links, list) and len(links) <= 4 else []:
            if not isinstance(entry, dict) or set(entry) != {"peers", "kind", "refs"}:
                continue
            pair, kind, refs = entry["peers"], entry["kind"], entry["refs"]
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or pair[0] == pair[1]
                or not isinstance(kind, str)
                or kind not in LABELS
                or not isinstance(refs, list)
                or not 1 <= len(refs) <= 6
                or not all(isinstance(t, str) and t in ctx["roster"] for t in pair)
                or not all(isinstance(t, str) and t in ctx["refs"] for t in refs)
            ):
                continue
            if len(set(refs)) != len(refs):
                continue
            ids = sorted(ctx["roster"][t] for t in pair)
            speakers = {ctx["refs"][k][0] for k in refs if ctx["refs"][k][3] != "M"}
            has_both = all(uid in speakers for uid in ids)
            pk = ":".join(ids)
            if pk in claimed or any(
                ctx["refs"][t][0] and ctx["refs"][t][0] not in ids for t in refs
            ):
                continue
            claimed.add(pk)
            if self.db.execute(
                "SELECT 1 FROM network_notes WHERE scope=? AND pair_key=?", (key, pk)
            ).fetchone():
                continue
            for t in refs:
                sender, ref, mid, via = ctx["refs"][t]
                if via == "M":
                    if sender and sender not in ids:
                        continue
                    # A memory can suggest, never independently confirm a pair.
                    names = [ctx["source"]["成员"][p] for p in pair]
                    if not all(name in ctx["source"]["材料"][t][1] for name in names):
                        continue
                elif sender not in ids:
                    continue
                elif not has_both and not any(
                    p in pair and ctx["roster"][p] != sender
                    for p, _ in ctx["source"].get("真实指向", {}).get(t, ())
                ):
                    other = next(p for p in pair if ctx["roster"][p] != sender)
                    name = ctx["source"]["成员"][other]
                    if (
                        len(name) < 2
                        or name == other
                        or name not in ctx["source"]["材料"][t][1]
                        or list(ctx["source"]["成员"].values()).count(name) != 1
                    ):
                        continue
                if any(
                    v["pair"] == pk and (v["ref"] == ref or v["event"] == mid)
                    for v in state["votes"]
                ):
                    continue
                state["votes"].append(
                    dict(
                        pair=pk,
                        kind=kind,
                        ref=ref,
                        event=mid,
                        sender=sender,
                        via=via,
                        ts=ctx.get("source_times", {}).get(mid, stamp()),
                    )
                )
                with self.db:
                    for p in pair:
                        self.db.execute(
                            "INSERT OR IGNORE INTO network_names VALUES(?,?,?,?)",
                            (key, ctx["roster"][p], ctx["source"]["成员"][p], stamp()),
                        )
        self.save_learning(key, state)

    def decorate_pairs(self, key, mode, stats, notes):
        groups = defaultdict(list)
        for v in self.load_learning(key)["votes"]:
            if v["ts"] >= stamp() - WINDOW:
                groups[v["pair"]].append(v)
        for pk, rows in groups.items():
            a, b = pk.split(":")
            item = stats.setdefault(
                pk, dict(pair=pk, a=a, b=b, count=0, direct=0, weight=0, last=0)
            )
            rows.sort(key=lambda entry: entry["ts"])
            item["last"] = max(item["last"], rows[-1]["ts"])
            item["sources"] = dict(Counter(r["via"] for r in rows))
            item["proof"] = [
                {
                    "from": v["sender"] if v["via"] != "M" else "",
                    "via": v["via"],
                    "ts": v["ts"],
                    "label": LABELS[v["kind"]],
                }
                for v in rows[-6:][::-1]
            ]
            if pk in notes or mode == "off":
                continue
            speech = [r for r in rows if r["via"] != "M"][-8:]
            kind = (speech or rows)[-1]["kind"]
            agreed = [r for r in speech if r["kind"] == kind]
            strong = len(agreed) > len(speech) / 2 and {
                v["sender"] for v in agreed
            } == {a, b}
            notes[pk] = {
                "label": LABELS[kind],
                "status": "learned" if mode == "auto" and strong else "candidate",
            }
            item["votes"] = len(agreed)
