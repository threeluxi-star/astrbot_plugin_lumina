"""Per-scope revisions of an existing AstrBot persona. No independent persona library."""

from .archive import digest, stamp
from .store import clean_label

MAX_PATHS = 8
MAX_TEXT = 32000


def number(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("分支或版本编号无效。")
    return value


def content(text):
    if (
        not isinstance(text, str)
        or not text.strip()
        or len(text) > MAX_TEXT
        or "\0" in text
    ):
        raise ValueError("请提供 1～32000 字的人格正文。")
    return text


class Growth:
    def __init__(self, host):
        self.h = host
        self.db = host.store.db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS growth_paths(
          id INTEGER PRIMARY KEY AUTOINCREMENT,scope TEXT NOT NULL,pid TEXT NOT NULL,
          name TEXT NOT NULL,source TEXT NOT NULL,origin TEXT NOT NULL,created INTEGER NOT NULL,
          active INTEGER NOT NULL DEFAULT 0, turns INTEGER NOT NULL DEFAULT 0, UNIQUE(scope,pid,name));
        CREATE UNIQUE INDEX IF NOT EXISTS active_growth_path
          ON growth_paths(scope,pid) WHERE active=1;
        CREATE TABLE IF NOT EXISTS growth_versions(
          id INTEGER PRIMARY KEY AUTOINCREMENT,path INTEGER NOT NULL,body TEXT NOT NULL,
          via TEXT NOT NULL,summary TEXT NOT NULL,ts INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS growth_by_path ON growth_versions(path,id DESC);
        CREATE TABLE IF NOT EXISTS growth_meta(
          scope TEXT NOT NULL,pid TEXT NOT NULL,
          auto_branched INTEGER NOT NULL DEFAULT 0,
          last_auto_fork INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(scope,pid));
        """)

    def active(self, sid, pid):
        if not sid or not pid:
            return None
        row = self.db.execute(
            """SELECT b.*,v.id AS version,v.body
             FROM growth_paths b LEFT JOIN growth_versions v ON v.path=b.id
             WHERE b.scope=? AND b.pid=? AND b.active=1 ORDER BY v.id DESC LIMIT 1""",
            (sid, pid),
        ).fetchone()
        if row and not row["version"]:
            raise ValueError("当前成长分支缺少版本，请检查插件数据。")
        return row

    def in_use(self, sid):
        return (
            self.db.execute(
                "SELECT 1 FROM growth_paths WHERE scope=? AND active=1 LIMIT 1", (sid,)
            ).fetchone()
            is not None
        )

    def resolve(self, sid, base):
        if not base:
            return base
        branch = self.active(sid, base["name"])
        if not branch:
            return base
        return dict(
            base,
            prompt=branch["body"],
            growth_id=branch["id"],
            growth_version=branch["version"],
        )

    def prompt(self, sid, pid):
        native = self.h.native_prompt(pid)
        if native is None:
            return None
        active = self.active(sid, pid)
        return active["body"] if active else native

    def destination(self, sid, pid):
        branch = self.active(sid, pid)
        return (
            (branch["id"], branch["version"], branch["name"]) if branch else (0, 0, "")
        )

    def original(self, proposal):
        sid, pid = proposal["scope"], proposal["pid"]
        path, version, _ = self.destination(sid, pid)
        if path != proposal["growth_id"] or version != proposal["growth_version"]:
            return None
        text = self.prompt(sid, pid)
        return (
            text if text is not None and digest(text) == proposal["signature"] else None
        )

    @staticmethod
    def warning(row):
        if row["growth_id"]:
            return (
                "只会更新来源会话的成长分支「"
                + row["growth_name"]
                + "」，原生人格不变。"
            )
        return "将更新 AstrBot 原生人格，影响使用原版的其他会话。"

    def dashboard(self, sid, pid):
        base = self.h.native_prompt(pid) if pid else None
        if base is None:
            return {"pid": pid or "", "available": False, "branches": []}
        original = digest(base)
        branches = []
        active = 0
        for b in self.db.execute(
            """SELECT id,name,source,origin,active,created FROM growth_paths
                WHERE scope=? AND pid=? ORDER BY active DESC,id""",
            (sid, pid),
        ):
            versions = [
                dict(x)
                for x in self.db.execute(
                    """SELECT id,ts,via,summary,length(body) AS size FROM growth_versions
                WHERE path=? ORDER BY id DESC""",
                    (b["id"],),
                )
            ]
            if b["active"]:
                active = b["id"]
            branches.append(
                {
                    "id": b["id"],
                    "name": b["name"],
                    "source": b["source"],
                    "drift": b["origin"] != original,
                    "created": b["created"],
                    "versions": versions,
                }
            )
        return {
            "available": True,
            "pid": pid,
            "active": active,
            "original": original,
            "branches": branches,
        }

    def version(self, sid, pid, branch, version):
        row = self.db.execute(
            """SELECT v.* FROM growth_versions v JOIN growth_paths b ON b.id=v.path
                   WHERE b.scope=? AND b.pid=? AND b.id=? AND v.id=?""",
            (sid, pid, branch, version),
        ).fetchone()
        if not row:
            raise ValueError("该版本不存在或不属于当前会话。")
        return row["body"]

    def _append(self, branch, body, via, summary):
        text = content(body)
        latest = self.db.execute(
            "SELECT body FROM growth_versions WHERE path=? ORDER BY id DESC LIMIT 1",
            (branch,),
        ).fetchone()
        if latest and latest[0] == text:
            raise ValueError("正文没有变化。")
        self.db.execute(
            "INSERT INTO growth_versions(path,body,via,summary,ts) VALUES(?,?,?,?,?)",
            (branch, text, via, summary[:160], stamp()),
        )
        # Retain the fork point plus the most recent fifteen versions.
        self.db.execute(
            """DELETE FROM growth_versions WHERE path=?
            AND id!=(SELECT MIN(id) FROM growth_versions WHERE path=?)
            AND id NOT IN (SELECT id FROM growth_versions WHERE path=? ORDER BY id DESC LIMIT 15)""",
            (branch, branch, branch),
        )

    def _advance(self, sid, rev):
        if not self.db.execute(
            "UPDATE scopes SET rev=rev+1 WHERE id=? AND rev=?", (sid, rev)
        ).rowcount:
            raise ValueError("会话已变更，请刷新。")

    def _changed(self, sid):
        # Keep the journal and facts, isolate reflection samples and pending work.
        self.h.plus.sessions.pop(sid, None)
        self.h.invalidate(sid)
        self.h.outreach.invalidate(sid, clear=True)

    def approve(self, row, updated, summary, rev):
        sid = row["scope"]
        if not row["growth_id"] or self.original(row) is None:
            raise ValueError("成长分支已变化，未写入。")
        with self.db:
            if not self.db.execute(
                """UPDATE proposals SET state='approved'
                 WHERE scope=? AND code=? AND state='pending' AND ts>?""",
                (sid, row["code"], stamp() - 86400),
            ).rowcount:
                raise ValueError("申请已过期或已处理。")
            self._append(row["growth_id"], updated, "approved", summary)
            self._advance(sid, rev)
        self._changed(sid)
        self.h.plus.archive.log(sid, "已将审核通过的修订写入当前成长分支")
        return "已批准，仅更新当前会话的成长分支「" + row["growth_name"] + "」。"

    def _has_pending_proposal(self, sid):
        try:
            return (
                self.db.execute(
                    "SELECT 1 FROM proposals WHERE scope=? AND state='pending' AND ts>?",
                    (sid, stamp() - 86400),
                ).fetchone()
                is not None
            )
        except Exception:
            return False

    def ensure_default_branch(self, sid, pid, name="本群成长"):
        if not sid or not pid:
            return None
        origin = self.h.store.origin(sid)
        if not origin or origin[3] != "group":
            return None
        base = self.h.native_prompt(pid)
        if base is None:
            return None
        meta = self.db.execute(
            "SELECT auto_branched FROM growth_meta WHERE scope=? AND pid=?",
            (sid, pid),
        ).fetchone()
        if meta and meta["auto_branched"]:
            return None
        existing = self.db.execute(
            "SELECT 1 FROM growth_paths WHERE scope=? AND pid=? LIMIT 1",
            (sid, pid),
        ).fetchone()
        if existing:
            return None
        if self._has_pending_proposal(sid):
            return None
        try:
            branch_name = clean_label(name, 28) if name else "本群成长"
        except ValueError:
            branch_name = "本群成长"
        now = stamp()
        with self.db:
            cur = self.db.execute(
                """INSERT INTO growth_paths(scope,pid,name,source,origin,created,active)
                   VALUES(?,?,?,?,?,?,1)""",
                (sid, pid, branch_name, "原版", digest(base), now),
            )
            bid = cur.lastrowid
            self._append(bid, base, "fork", "群聊默认独立成长分支")
            self.db.execute(
                """INSERT INTO growth_meta(scope,pid,auto_branched,last_auto_fork)
                   VALUES(?,?,1,0)
                   ON CONFLICT(scope,pid) DO UPDATE SET auto_branched=1""",
                (sid, pid),
            )
        self.h.plus.archive.log(sid, f"已为本群自动创建默认成长分支「{branch_name}」")
        return {"id": bid, "name": branch_name}

    def auto_fork(self, sid, pid, name, reason="", cooldown_sec=3600):
        if not sid or not pid:
            return {"ok": False, "reason": "会话或人格未就绪"}
        base = self.h.native_prompt(pid)
        if base is None:
            return {"ok": False, "reason": "未绑定有效原生人格"}
        try:
            clean_name = clean_label(name, 28)
        except ValueError:
            return {"ok": False, "reason": "分支名称无效"}
        if self._has_pending_proposal(sid):
            return {"ok": False, "reason": "当前会话有待审核的人设修改申请"}
        count = self.db.execute(
            "SELECT COUNT(*) FROM growth_paths WHERE scope=? AND pid=?",
            (sid, pid),
        ).fetchone()[0]
        if count >= MAX_PATHS:
            return {"ok": False, "reason": f"分支数量已达上限 ({MAX_PATHS})"}
        now = stamp()
        meta = self.db.execute(
            "SELECT last_auto_fork FROM growth_meta WHERE scope=? AND pid=?",
            (sid, pid),
        ).fetchone()
        if (
            cooldown_sec > 0
            and meta
            and meta["last_auto_fork"]
            and now - meta["last_auto_fork"] < cooldown_sec
        ):
            return {"ok": False, "reason": "角色自主建枝冷却中"}
        final_name = clean_name
        existing_names = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM growth_paths WHERE scope=? AND pid=?", (sid, pid)
            )
        }
        for idx in range(2, MAX_PATHS + 2):
            if final_name not in existing_names:
                break
            final_name = f"{clean_name[:25]} {idx}"
        if final_name in existing_names:
            return {"ok": False, "reason": "该分支名称已存在"}
        current = self.active(sid, pid)
        source_body = current["body"] if current else base
        source_name = current["name"] if current else "原版"
        origin_hash = current["origin"] if current else digest(base)
        clean_reason = " ".join(str(reason or "").split()).strip()[:120]
        summary = (
            f"角色自主新建：{clean_reason}" if clean_reason else "角色自主新建成长分支"
        )
        with self.db:
            self.db.execute(
                "UPDATE growth_paths SET active=0 WHERE scope=? AND pid=?",
                (sid, pid),
            )
            cur = self.db.execute(
                """INSERT INTO growth_paths(scope,pid,name,source,origin,created,active)
                   VALUES(?,?,?,?,?,?,1)""",
                (sid, pid, final_name, source_name, origin_hash, now),
            )
            bid = cur.lastrowid
            self._append(bid, source_body, "fork", summary)
            self.db.execute(
                """INSERT INTO growth_meta(scope,pid,auto_branched,last_auto_fork)
                   VALUES(?,?,1,?)
                   ON CONFLICT(scope,pid) DO UPDATE SET last_auto_fork=excluded.last_auto_fork""",
                (sid, pid, now),
            )
        self._changed(sid)
        note = f" · {clean_reason}" if clean_reason else ""
        self.h.plus.archive.log(sid, f"角色自主新建成长分支「{final_name}」{note}")
        return {"ok": True, "id": bid, "name": final_name}

    async def action(self, sid, body):
        from .evolution import difference

        h = self.h
        cfg, rev = h.store.settings(sid)
        h.plus.live(sid, body.get("rev"))
        pid = h.control.display_pid(sid, cfg)
        if not cfg["role"] and not cfg["neutral"]:
            pid = (await h.control.profile(sid, cfg, rev, h.control.active.get(sid)))[
                "name"
            ]
        if not pid or body.get("pid") != pid:
            raise ValueError("请先选择有效的原生人格，再刷新页面。")
        base = h.native_prompt(pid)
        if base is None or body.get("original") != digest(base):
            raise ValueError("原生人格已变化，请刷新后重试。")
        op = body.get("operation")
        bid = number(body.get("id", 0))
        vid = number(body.get("version", 0))
        branch = self.db.execute(
            "SELECT * FROM growth_paths WHERE scope=? AND pid=? AND id=?",
            (sid, pid, bid),
        ).fetchone()
        if bid and not branch:
            raise ValueError("成长分支不属于当前会话及人格。")
        if op == "read":
            text = self.version(sid, pid, bid, vid) if bid else base
            return {
                "version": {"body": text, "diff": difference(base, text) if bid else ""}
            }
        if op not in ("fork", "rename", "switch", "edit", "restore", "delete"):
            raise ValueError("未知的成长分支操作。")
        if not bid and op not in ("fork", "switch"):
            raise ValueError("请在 AstrBot 人格设定中管理原版。")
        if op != "rename" and body.get("confirm") is not True:
            raise ValueError("请先确认此分支操作。")
        if (
            h.plus.decisions.locked()
            or any(key[0] == sid for key in h.direct.pending)
            or sid in h.reading
            or sid in h.jobs
        ):
            raise ValueError("当前会话仍有操作进行中，请稍后重试。")
        if self.db.execute(
            "SELECT 1 FROM proposals WHERE scope=? AND state='pending' AND ts>?",
            (sid, stamp() - 86400),
        ).fetchone():
            raise ValueError("请先处理当前会话的待审核申请。")
        if op in ("fork", "rename"):
            name = clean_label(body.get("name"), 32)
            if (
                not name
                or self.db.execute(
                    "SELECT 1 FROM growth_paths WHERE scope=? AND pid=? AND name=?",
                    (sid, pid, name),
                ).fetchone()
            ):
                raise ValueError("请填写不重复的名称，最多 32 字。")
        active, current, _ = self.destination(sid, pid)
        with self.db:
            if op == "fork":
                if (
                    self.db.execute(
                        "SELECT count(*) FROM growth_paths WHERE scope=? AND pid=?",
                        (sid, pid),
                    ).fetchone()[0]
                    >= MAX_PATHS
                ):
                    raise ValueError("每个会话的同一人格最多创建 8 个成长分支。")
                source = branch["name"] if branch else "原生人格"
                text = self.version(sid, pid, bid, vid) if branch else base
                origin = branch["origin"] if branch else digest(base)
                bid = self.db.execute(
                    "INSERT INTO growth_paths(scope,pid,name,source,origin,created) VALUES(?,?,?,?,?,?)",
                    (sid, pid, name, source, origin, stamp()),
                ).lastrowid
                self._append(bid, text, "fork", "从「" + source + "」创建")
            if op in ("switch", "fork"):
                if active == bid:
                    raise ValueError("已在使用该版本。")
                self.db.execute(
                    "UPDATE growth_paths SET active=0 WHERE scope=? AND pid=? AND active=1",
                    (sid, pid),
                )
                if bid:
                    self.db.execute(
                        "UPDATE growth_paths SET active=1 WHERE id=?", (bid,)
                    )
            elif op == "rename":
                self.db.execute(
                    "UPDATE growth_paths SET name=? WHERE id=?", (name, bid)
                )
            elif op == "delete":
                if active == bid:
                    raise ValueError("请先切换至其他分支或原版。")
                self.db.execute("DELETE FROM growth_versions WHERE path=?", (bid,))
                self.db.execute("DELETE FROM growth_paths WHERE id=?", (bid,))
            elif op in ("restore", "edit"):
                if active != bid or (op == "edit" and vid != current):
                    raise ValueError("当前生效分支或版本已变化。")
                if op == "edit":
                    self._append(
                        bid,
                        body.get("text"),
                        op,
                        clean_label(body.get("summary", ""), 140) or "手动修订",
                    )
                else:
                    self._append(
                        bid,
                        self.version(sid, pid, bid, vid),
                        op,
                        "恢复历史版本 #" + str(vid),
                    )
            self._advance(sid, rev)
        if op not in ("rename", "delete"):
            self._changed(sid)
        status = {
            "fork": "已创建并切换至新分支",
            "switch": "已切换成长分支" if bid else "已恢复使用原生人格",
            "rename": "已修改分支名称",
            "edit": "已保存分支新版本",
            "restore": "已恢复所选版本",
            "delete": "已删除该分支",
        }[op]
        h.plus.archive.log(sid, status)
        return status + "，原生人格未修改。"
