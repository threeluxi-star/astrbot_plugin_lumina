"""Session-bound collections, memories and approval records."""

from .privacy import Exclusions
import base64
import hashlib
import re
import secrets
import time
import unicodedata

from .store import clean_label


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def terms(text):
    value = unicodedata.normalize("NFKC", text).lower()
    words = set(re.findall(r"[a-z0-9]{2,}", value))
    for block in re.findall(r"[\u3400-\u9fff]+", value):
        words.update(block[i : i + 2] for i in range(len(block) - 1))
    return words


def stamp():
    return int(time.time())


def library_config(db,sid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scopes'").fetchone():return {}
    row=db.execute("SELECT settings FROM scopes WHERE id=?",(sid,)).fetchone()
    if not row:return {}
    import json
    return json.loads(row[0])


class Archive:
    def __init__(self, db):
        self.db = db
        db.executescript("""
        CREATE TABLE IF NOT EXISTS clips(
          id INTEGER PRIMARY KEY AUTOINCREMENT,scope TEXT NOT NULL,sha TEXT NOT NULL,
          name TEXT NOT NULL,body BLOB NOT NULL,thumb BLOB NOT NULL,fav INTEGER NOT NULL,
          hits INTEGER DEFAULT 1,ts INTEGER NOT NULL,rev INTEGER DEFAULT 0, UNIQUE(scope,sha));
        CREATE TABLE IF NOT EXISTS facts(
          id INTEGER PRIMARY KEY AUTOINCREMENT,scope TEXT NOT NULL,pid TEXT NOT NULL,
          uid TEXT NOT NULL,body TEXT NOT NULL,origin TEXT NOT NULL,ts INTEGER NOT NULL,
          rev INTEGER DEFAULT 0,UNIQUE(scope,pid,uid,body));
        CREATE INDEX IF NOT EXISTS fact_by_scope ON facts(scope,pid,uid,ts);
        CREATE TABLE IF NOT EXISTS proposals(
          id INTEGER PRIMARY KEY AUTOINCREMENT,scope TEXT NOT NULL,pid TEXT NOT NULL,
          signature TEXT NOT NULL,addition TEXT NOT NULL,reason TEXT NOT NULL,code TEXT UNIQUE,
          owner TEXT NOT NULL,umo TEXT NOT NULL,ts INTEGER NOT NULL,state TEXT DEFAULT 'pending',
          delivered INTEGER DEFAULT 0);
        CREATE UNIQUE INDEX IF NOT EXISTS pending_role ON proposals(pid) WHERE state='pending';
        CREATE TABLE IF NOT EXISTS diagnostics(
          scope TEXT NOT NULL,ts INTEGER NOT NULL,detail TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS diag_scope ON diagnostics(scope);
        """)

        clip_cols = {r[1] for r in db.execute("PRAGMA table_info(clips)")}
        if "note" not in clip_cols:
            db.execute("ALTER TABLE clips ADD COLUMN note TEXT NOT NULL DEFAULT ''")
        # v4.0 approvals target native personas. Never infer a new destination
        # from the current UI selection when reopening an older database.
        existing = {r[1] for r in db.execute("PRAGMA table_info(proposals)")}
        for field, definition in (
            ("growth_id", "INTEGER NOT NULL DEFAULT 0"),
            ("growth_version", "INTEGER NOT NULL DEFAULT 0"),
            ("growth_name", "TEXT NOT NULL DEFAULT ''"),
        ):
            if field not in existing:
                db.execute(f"ALTER TABLE proposals ADD COLUMN {field} {definition}")

    def log(self, sid, message):
        with self.db:
            self.db.execute(
                "INSERT INTO diagnostics VALUES(?,?,?)", (sid, stamp(), message[:160])
            )
            self.db.execute(
                """DELETE FROM diagnostics WHERE scope=? AND rowid NOT IN
               (SELECT rowid FROM diagnostics WHERE scope=? ORDER BY rowid DESC LIMIT 120)""",
                (sid, sid),
            )

    def clip(self, sid, identity):
        return self.db.execute(
            "SELECT id,name,fav,note,rev FROM clips WHERE scope=? AND sha=?",
            (sid, identity),
        ).fetchone()

    def _sync_visuals(self, sid, sha, name, note):
        if not sha:
            return
        try:
            if note is not None and note:
                self.db.execute(
                    "UPDATE visuals SET mood=?,caption=? WHERE scope=? AND sha=?",
                    (name[:48], note[:260], sid, sha),
                )
            elif name:
                self.db.execute(
                    "UPDATE visuals SET mood=? WHERE scope=? AND sha=?",
                    (name[:48], sid, sha),
                )
        except Exception:
            pass

    def save_clip(self, sid, pic, name, favorite, explicit=False, note="",*,mirror=True):
        number=self._save_clip(sid,pic,name,favorite,explicit,note)
        if favorite and mirror and (handler:=getattr(self,"mirror",None)):
            handler(sid,number)
        return number

    def _save_clip(self, sid, pic, name, favorite, explicit=False, note=""):
        name = clean_label(name, 48) or "表情"
        config=library_config(self.db,sid)
        count_limit=config.get("clip_count",100)
        byte_limit=config.get("clip_mb",32)*1024**2
        raw_note = note if note else (getattr(pic, "caption", "") or "")
        safe_note = clean_label(raw_note[:80], 80) if isinstance(raw_note, str) else ""
        with self.db:
            old = self.clip(sid, pic.sha)
            if old:
                next_name = name if explicit or old["name"] == "表情" else old["name"]
                next_note = (
                    safe_note
                    if safe_note and (explicit or not old["note"])
                    else old["note"]
                )
                self.db.execute(
                    """UPDATE clips SET name=?,note=?,fav=?,ts=?,hits=hits+1,rev=rev+1
                 WHERE id=?""",
                    (
                        next_name,
                        next_note,
                        int(bool(favorite or old["fav"])),
                        stamp(),
                        old["id"],
                    ),
                )
                return old["id"]
            if not pic.raw:
                raise ValueError("缺少表情文件，未保存。")
            count, size = self.db.execute(
                "SELECT count(*),COALESCE(sum(length(body)),0) FROM clips WHERE scope=?",
                (sid,),
            ).fetchone()
            remove = []
            for row in self.db.execute(
                "SELECT id,length(body) AS n FROM clips WHERE scope=? AND fav=0 ORDER BY ts,id",
                (sid,),
            ):
                if count < count_limit and size+len(pic.raw)<=byte_limit:
                    break
                remove.append((row["id"],))
                count -= 1
                size -= row["n"]
            if count>=count_limit or size+len(pic.raw)>byte_limit:
                raise ValueError("本会话表情收藏空间已满，请先清理。")
            self.db.executemany("DELETE FROM clips WHERE id=?", remove)
            return self.db.execute(
                """INSERT INTO clips(scope,sha,name,note,body,thumb,fav,ts)
              VALUES(?,?,?,?,?,?,?,?)""",
                (
                    sid,
                    pic.sha,
                    name,
                    safe_note,
                    pic.raw,
                    pic.thumb,
                    int(favorite),
                    stamp(),
                ),
            ).lastrowid

    def correct_clip(
        self, sid, *, clip_id=0, old_name="", index=0, new_name="", new_note=None
    ):
        row = None
        if clip_id:
            row = self.db.execute(
                "SELECT id,sha,name,note,fav FROM clips WHERE scope=? AND id=?",
                (sid, clip_id),
            ).fetchone()
        if row is None and old_name:
            rows = self.db.execute(
                """SELECT id,sha,name,note,fav FROM clips
                   WHERE scope=? AND fav=1 AND lower(name)=lower(?)
                   ORDER BY hits DESC,ts DESC,id DESC""",
                (sid, old_name),
            ).fetchall()
            if index and rows:
                row = next((r for r in rows if r["id"] == index), None)
                if row is None and 0 < index <= len(rows):
                    row = rows[index - 1]
            elif len(rows) == 1:
                row = rows[0]
        if row is None:
            return None
        target_name = clean_label(new_name, 48) if new_name else row["name"]
        if not target_name:
            target_name = row["name"]
        if new_note is not None:
            target_note = clean_label(str(new_note)[:80], 80)
        else:
            target_note = row["note"]
        if target_name == row["name"] and target_note == row["note"]:
            return {
                "id": row["id"],
                "old_name": row["name"],
                "name": target_name,
                "note": target_note,
                "changed": False,
            }
        with self.db:
            self.db.execute(
                "UPDATE clips SET name=?,note=?,rev=rev+1 WHERE scope=? AND id=?",
                (target_name, target_note, sid, row["id"]),
            )
            self._sync_visuals(
                sid,
                row["sha"],
                target_name,
                target_note if new_note is not None else None,
            )
        return {
            "id": row["id"],
            "old_name": row["name"],
            "name": target_name,
            "note": target_note,
            "changed": True,
        }

    def favorite(self, sid, query):
        if not query:
            return None
        return self.db.execute(
            """SELECT name,body FROM clips WHERE scope=? AND fav=1
          AND (CAST(id AS TEXT)=? OR instr(lower(name),lower(?))>0)
          ORDER BY CAST(id AS TEXT)=? DESC,hits DESC,ts DESC LIMIT 1""",
            (sid, query, query, query),
        ).fetchone()

    def expire(self, sid, days):
        with self.db:
            if days:
                self.db.execute(
                    "DELETE FROM facts WHERE scope=? AND ts<?",
                    (sid, stamp() - days * 86400),
                )
            self.db.execute(
                "UPDATE proposals SET state='expired' WHERE state='pending' AND ts<=?",
                (stamp() - 86400,),
            )
            self.db.execute(
                "DELETE FROM proposals WHERE state!='pending' AND ts<?",
                (stamp() - 30 * 86400,),
            )

    def remember(self, sid, pid, uid, text, origin):
        text = clean_label(text, 240)
        if not text or not pid:
            raise ValueError("记忆内容不能为空。")
        if Exclusions(self.db,sid,pid)(uid,text):
            raise ValueError("内容符合当前人格的遗忘规则。")
        key = (sid, pid, uid)
        with self.db:
            existing = self.db.execute(
                "SELECT id FROM facts WHERE scope=? AND pid=? AND uid=? AND body=?",
                (*key, text),
            ).fetchone()
            if existing:
                return existing[0]
            count = self.db.execute(
                "SELECT count(*) FROM facts WHERE scope=? AND pid=? AND uid=?", key
            ).fetchone()[0]
            if count >= 60:
                oldest = self.db.execute(
                    "SELECT id FROM facts WHERE scope=? AND pid=? AND uid=? AND origin='自动' ORDER BY ts,id LIMIT 1",
                    key,
                ).fetchone()
                if not oldest:
                    raise ValueError("记忆已满，请先删除旧记录。")
                self.db.execute("DELETE FROM facts WHERE id=?", (oldest[0],))
            return self.db.execute(
                "INSERT INTO facts(scope,pid,uid,body,origin,ts) VALUES(?,?,?,?,?,?)",
                (*key, text, origin, stamp()),
            ).lastrowid

    def recall(self, sid, pid, uid, query, limit):
        rows = self.db.execute(
            "SELECT id,body FROM facts WHERE scope=? AND pid=? AND uid=? ORDER BY ts DESC,id DESC",
            (sid, pid, uid),
        ).fetchall()
        omit=Exclusions(self.db,sid,pid)
        rows=[r for r in rows if not omit(uid,r["body"])]
        keys = terms(query[:500])
        if keys:
            rows.sort(key=lambda x: len(keys & terms(x["body"])), reverse=True)
        return [dict(r) for r in rows[:limit]]

    def forget(self, sid, pid, uid, number):
        row=self.db.execute("SELECT body FROM facts WHERE scope=? AND pid=? AND uid=? AND id=?",(sid,pid,uid,number)).fetchone()
        if row:Exclusions(self.db,sid,pid).add(row[0],uid)
        with self.db:
            return bool(
                self.db.execute(
                    "DELETE FROM facts WHERE scope=? AND pid=? AND uid=? AND id=?",
                    (sid, pid, uid, number),
                ).rowcount
            )

    def edit(self, sid, body):
        item, rev = body.get("id"), body.get("item_rev")
        if (
            type(item) is not int
            or not 0 < item < 2**63
            or type(rev) is not int
            or not 0 <= rev < 2**63
        ):
            raise ValueError("记录编号或版本无效。")
        action = body["action"]
        key = (sid, item, rev)
        with self.db:
            if action == "clip":
                name = clean_label(body.get("name"), 48)
                if not name or type(body.get("fav")) is not bool:
                    raise ValueError("请检查表情名称和收藏状态。")
                has_note = "note" in body
                note = clean_label(body.get("note", ""), 80) if has_note else None
                old_row = self.db.execute(
                    "SELECT sha FROM clips WHERE scope=? AND id=? AND rev=?", key
                ).fetchone()
                if has_note:
                    cur = self.db.execute(
                        "UPDATE clips SET name=?,note=?,fav=?,rev=rev+1 WHERE scope=? AND id=? AND rev=?",
                        (name, note, int(body["fav"]), *key),
                    )
                else:
                    cur = self.db.execute(
                        "UPDATE clips SET name=?,fav=?,rev=rev+1 WHERE scope=? AND id=? AND rev=?",
                        (name, int(body["fav"]), *key),
                    )
                if cur.rowcount and old_row:
                    self._sync_visuals(sid, old_row["sha"], name, note)
            elif action == "fact":
                text = clean_label(body.get("text"), 240)
                if not text:
                    raise ValueError("请填写记忆内容。")
                cur = self.db.execute(
                    "UPDATE OR IGNORE facts SET body=?,ts=?,origin='手动',rev=rev+1 WHERE scope=? AND id=? AND rev=?",
                    (text, stamp(), *key),
                )
            elif action == "erase_fact":
                row=self.db.execute("SELECT pid,uid,body FROM facts WHERE scope=? AND id=? AND rev=?",key).fetchone()
                if row:Exclusions(self.db,sid,row[0]).add(row[2],row[1])
                cur = self.db.execute(
                    "DELETE FROM facts WHERE scope=? AND id=? AND rev=?", key
                )
            elif action == "erase_clip":
                cur = self.db.execute(
                    "DELETE FROM clips WHERE scope=? AND id=? AND rev=?", key
                )
            else:
                raise ValueError("操作无效。")
            if not cur.rowcount:
                raise ValueError("记录已更新、不存在或内容重复，请刷新。")

    def check_proposal(self, pid, gap):
        row = self.db.execute(
            "SELECT state,ts FROM proposals WHERE pid=? ORDER BY id DESC LIMIT 1",
            (pid,),
        ).fetchone()
        if row and row["state"] == "pending":
            raise ValueError("该人格已有待审核申请。")
        if row and stamp() - row["ts"] < gap * 60:
            raise ValueError("该人格仍在申请冷却期。")

    def propose(
        self,
        sid,
        pid,
        signature,
        addition,
        reason,
        owner,
        umo,
        gap,
        *,
        destination=(0, 0, ""),
    ):
        self.check_proposal(pid, gap)
        code = secrets.token_hex(6).upper()
        with self.db:
            self.db.execute(
                """INSERT INTO proposals(scope,pid,signature,addition,reason,code,owner,umo,ts,growth_id,growth_version,growth_name)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    sid,
                    pid,
                    signature,
                    addition,
                    reason,
                    code,
                    owner,
                    umo,
                    stamp(),
                    *destination,
                ),
            )
        return code

    def pending(self, code):
        return self.db.execute(
            """SELECT p.*,s.platform,s.bot,s.kind,s.peer FROM proposals p JOIN scopes s ON s.id=p.scope
          WHERE p.state='pending' AND p.code=? AND p.ts>?""",
            (code, stamp() - 86400),
        ).fetchone()

    def reviewing(self, platform, bot, uid):
        return self.db.execute(
            """SELECT 1 FROM proposals p JOIN scopes s ON s.id=p.scope
          WHERE p.state='pending' AND p.delivered AND s.platform=? AND s.bot=? AND p.owner=? AND p.ts>?""",
            (platform, bot, uid, stamp() - 86400),
        ).fetchone()

    def finish(self, code, state):
        with self.db:
            self.db.execute(
                "UPDATE proposals SET state=? WHERE code=? AND state='pending'",
                (state, code),
            )

    def cancel(self, sid):
        with self.db:
            self.db.execute(
                "UPDATE proposals SET state='cancelled' WHERE scope=? AND state='pending'",
                (sid,),
            )

    def snapshot(self, sid, days):
        self.expire(sid, days)

        def rows(sql):
            return [dict(r) for r in self.db.execute(sql, (sid,))]

        clips = rows(
            "SELECT id,name,note,thumb,hits,fav,ts,rev FROM clips WHERE scope=? ORDER BY fav DESC,ts DESC,id DESC"
        )
        for r in clips:
            r["thumb"] = base64.b64encode(r["thumb"]).decode("ascii")
        return {
            "clips": clips,
            "facts": rows(
                "SELECT id,pid,uid,body,origin,ts,rev FROM facts WHERE scope=? ORDER BY ts DESC,id DESC LIMIT 500"
            ),
            "proposals": rows(
                "SELECT code,pid,addition,reason,owner,ts,state,delivered,growth_id,growth_name FROM proposals WHERE scope=? ORDER BY state='pending' DESC,id DESC LIMIT 12"
            ),
            "diagnostics": rows(
                "SELECT ts,detail FROM diagnostics WHERE scope=? ORDER BY rowid DESC LIMIT 120"
            ),
        }
