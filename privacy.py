"""Persistent, local forget rules. Never persist clear-text search terms."""

import hashlib
import re
import secrets
import unicodedata


def normalized(s):
    return "".join(unicodedata.normalize("NFKC", str(s)).casefold().split())


class Exclusions:
    def __init__(self, db, sid, pid):
        self.db, self.sid, self.pid = db, sid, pid
        db.execute("""CREATE TABLE IF NOT EXISTS exclusions(
            scope TEXT,pid TEXT,salt BLOB,width INTEGER,value BLOB,
            PRIMARY KEY(scope,pid,width,value))""")
        self.rules = {}
        self.people = {}
        self.salt = None
        for salt, n, value in db.execute(
            "SELECT salt,width,value FROM exclusions WHERE scope=? AND pid=?",
            (sid, pid),
        ):
            self.salt = salt
            if n < 0:
                self.people.setdefault(-n, set()).add(value)
            else:
                self.rules.setdefault(n, set()).add(value)

    def digest(self, value):
        return hashlib.blake2b(value.encode(), key=self.salt, digest_size=16).digest()

    def add(self, term, person=""):
        term = normalized(term)
        if not term:
            raise ValueError("请输入要遗忘的关键词或成员账号。")
        self.salt = self.salt or secrets.token_bytes(16)
        key = self.digest((str(person) + "/" if person else "") + term)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO exclusions VALUES(?,?,?,?,?)",
                (
                    self.sid,
                    self.pid,
                    self.salt,
                    -len(term) if person else len(term),
                    key,
                ),
            )
        (self.people if person else self.rules).setdefault(len(term), set()).add(key)

    def __call__(self, uid, *texts):
        if not self.rules and not self.people:
            return False
        for raw in (uid, *texts):
            value = normalized(raw or "")
            for n, keys in self.people.items():
                if uid and any(
                    self.digest(str(uid) + "/" + value[i : i + n]) in keys
                    for i in range(len(value) - n + 1)
                ):
                    return True
            for n, keys in self.rules.items():
                if any(
                    self.digest(value[i : i + n]) in keys
                    for i in range(len(value) - n + 1)
                ):
                    return True
        return False


def record_speech(host, sid, pid, uid, mid, name, text, *, source_time=None):
    """Only original typed group text. No role output, image captions or pasted components."""
    if (
        not text
        or not pid
        or not mid
        or mid == "0"
        or not re.fullmatch(r"[1-9]\d{3,18}", uid)
    ):
        return
    cfg, _ = host.store.settings(sid)
    _, bot, _, kind = host.store.origin(sid)
    if (
        kind != "group"
        or bot == uid
        or not cfg.get("group_archive")
        or not cfg["journal"]
    ):
        return
    if host.notes.paused(sid, pid) or Exclusions(host.store.db, sid, pid)(uid, text):
        return
    from .learning import evidence_key, sample_key
    from .archive import stamp

    db = host.store.db
    with db:
        db.execute(
            """INSERT OR IGNORE INTO group_speech(scope,pid,marker,uid,name,body,ref,ts)
             VALUES(?,?,?,?,?,?,?,?)""",
            (
                sid,
                pid,
                evidence_key(uid, mid),
                uid,
                str(name)[:40],
                text[:12000],
                sample_key(uid, text[:320]),
                min(stamp(), int(source_time)) if source_time else stamp(),
            ),
        )
        if cfg["journal_limit"]:
            db.execute(
                """DELETE FROM group_speech WHERE scope=? AND pid=? AND id <= (
              SELECT id FROM group_speech WHERE scope=? AND pid=? ORDER BY id DESC LIMIT 1 OFFSET ?)""",
                (sid, pid, sid, pid, cfg["journal_limit"]),
            )
