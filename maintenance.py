"""Maintenance restricted to plugin-owned data and explicitly retired CLI copies."""

import os
import re
from pathlib import Path
from .learning import fingerprint

UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def owner_key(config):
    exe = str(config.get("ag_path") or "")
    if not exe or not Path(exe).is_absolute():
        return ""
    return fingerprint(os.path.normcase(os.path.abspath(exe)), str(Path.home()))


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS native_issued(id TEXT PRIMARY KEY,scope TEXT,pid TEXT,owner TEXT);
    CREATE TABLE IF NOT EXISTS scope_generation(scope TEXT PRIMARY KEY,version INTEGER);
    """)


def track(db, sid, pid, account, session):
    if account and UUID.fullmatch(str(session)):
        db.execute(
            "INSERT OR IGNORE INTO native_issued VALUES(?,?,?,?)",
            (session, sid, pid, account),
        )


def unused(db, sid, pid, account):
    if not account:
        return []
    return [
        r[0]
        for r in db.execute(
            """SELECT i.id FROM native_issued i
        WHERE i.scope=? AND i.pid=? AND i.owner=? AND NOT EXISTS
        (SELECT 1 FROM native_points p WHERE lower(p.id)=lower(i.id)) ORDER BY i.id LIMIT 32""",
            (sid, pid, account),
        )
        if UUID.fullmatch(r[0])
    ]


def busy(h, sid):
    return (
        h.closed
        or sid in h.reading
        or sid in h.jobs
        or sid in h.outreach.busy
        or sid in h.interrupts.lanes
        or sid in getattr(getattr(h, "media", None), "syncing", ())
        or getattr(getattr(h, "router", None), "cli", None)
        and getattr(h.router.cli, "cleaning", False)
        or h.plus.decisions.locked()
        or any(k[0] == sid for k in h.direct.pending)
        or any(k[0] == sid for k in h.plus.work)
        or (sid in h.interrupts.gates and h.interrupts.gates[sid].locked())
        or any(k[0] == sid and v.locked() for k, v in h.history.locks.items())
    )


async def cleanup(h, sid, pid, body):
    cli = h.router.cli
    owner = owner_key(h.config)
    ids = unused(h.store.db, sid, pid, owner)
    if (
        h.simulation
        or h.config.get("ag_cleanup") is not True
        or not owner
        or not ids
        or body.get("confirm") is not True
        or body.get("preview") != fingerprint(sid, pid, ids)
        or cli.procs
        or cli.cleaning
        or busy(h, sid)
        or h.direct.pending
        or h.jobs
        or h.reading
        or h.interrupts.lanes
        or h.plus.work
        or any(v.locked() for v in h.history.locks.values())
    ):
        raise ValueError(
            "当前有任务，或待清理清单已变化。需要指定 CLI 路径并开启外部清理。"
        )
    # No externally supplied session id is ever accepted here.
    cli.cleaning = True
    try:
        await cli.clean_retired(ids)
        with h.store.db:
            h.store.db.executemany(
                "DELETE FROM native_issued WHERE id=? AND owner=?",
                [(v, owner) for v in ids],
            )
        return f"已清理 {len(ids)} 个本插件失去引用的 CLI 副本。"
    finally:
        cli.cleaning = False


LOCAL = (
    "clips",
    "facts",
    "proposals",
    "diagnostics",
    "culture_settings",
    "culture_terms",
    "culture_ignored",
    "friend_context",
    "friend_judgments",
    "group_aliases",
    "friend_context_parts",
    "friend_anchor",
    "revisions",
    "counts",
    "friend_sources",
    "friend_settings",
    "growth_paths",
    "growth_meta",
    "native_points",
    "native_owners",
    "native_issued",
    "scenes",
    "group_speech",
    "folder_files",
    "network_owner",
    "visuals",
    "network_settings",
    "speech_progress",
    "notebook_controls",
    "notebooks",
    "notebook_heads",
    "persona_pool",
    "review_profiles",
    "members",
    "changes",
    "habits",
    "exclusions",
    "folder_files",
)


def deletion_token(h, sid):
    db = h.store.db
    version = h.store.settings(sid)[1]
    current = [
        tuple(t)
        for t in db.execute(
            "SELECT id,rev FROM scenes WHERE scope=? ORDER BY id", (sid,)
        )
    ]
    return fingerprint(
        sid,
        version,
        current,
        h.social.epochs.get(sid, 0),
        h.store.origin(sid),
        db.execute(
            "SELECT coalesce(sum(rev),0) FROM notebook_heads WHERE scope=?", (sid,)
        ).fetchone()[0],
    )


def remove(h, sid, body):
    db = h.store.db
    if (
        body.get("confirm") is not True
        or body.get("token") != deletion_token(h, sid)
        or body.get("rev") != h.store.settings(sid)[1]
        or busy(h, sid)
    ):
        raise ValueError("会话正在使用或内容已变化，请刷新后再操作。")
    if (
        db.execute(
            "SELECT 1 FROM friend_proposals WHERE scope=? AND status IN ('pending','uncertain')",
            (sid,),
        ).fetchone()
        or db.execute(
            "SELECT 1 FROM proposals WHERE scope=? AND state='pending'", (sid,)
        ).fetchone()
    ):
        raise ValueError("请先处理待审提议或核实未确认的申请。")
    tables = {
        r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    with db:
        db.execute(
            "DELETE FROM drafts WHERE request IN (SELECT id FROM proposals WHERE scope=?)",
            (sid,),
        )
        db.execute(
            "DELETE FROM exchanges WHERE scene IN (SELECT id FROM scenes WHERE scope=?)",
            (sid,),
        )
        db.execute(
            "DELETE FROM growth_versions WHERE path IN (SELECT id FROM growth_paths WHERE scope=?)",
            (sid,),
        )
        for table in ("friend_origin", "friend_invalid"):
            db.execute(
                f"DELETE FROM {table} WHERE id IN (SELECT id FROM friend_proposals WHERE scope=?)",
                (sid,),
            )
        # Preserve duplicate prevention without restoring this room's notes.
        db.execute(
            "DELETE FROM friend_proposals WHERE scope=? AND status NOT IN ('sent','friend','blocked','refused')",
            (sid,),
        )
        db.execute(
            """UPDATE friend_proposals SET scope='',target_name='',note='',reason='',questions='[]',detail='' WHERE scope=?""",
            (sid,),
        )
        db.execute("DELETE FROM contact_rules WHERE scope=? AND muted=0", (sid,))
        db.execute(
            "UPDATE contact_rules SET policy='{}',rev=rev+1,umo='',pid='',due=0,incoming=0,last_mid='',recent='[]',result='',awaiting=0 WHERE scope=?",
            (sid,),
        )
        for table, key in (
            ("network_edges", "scope"),
            ("network_names", "scope"),
            ("network_notes", "scope"),
            ("network_scanned", "bucket"),
            ("network_learning", "bucket"),
        ):
            db.execute(
                f"DELETE FROM {table} WHERE {key}=? OR {key} LIKE ?", (sid, sid + ":%")
            )
        for table in LOCAL:
            if table in tables:
                db.execute(f"DELETE FROM {table} WHERE scope=?", (sid,))
        db.execute(
            "INSERT OR REPLACE INTO scope_generation VALUES(?,?)",
            (sid, body["rev"] + 1),
        )
        db.execute("DELETE FROM scopes WHERE id=?", (sid,))
    h.invalidate(sid)
    h.direct.forget(sid)
    h.recovery.forget(sid)
    h.router.clear(h.control.active.get(sid))
    for mapping in (
        h.rooms,
        h.control.active,
        h.control.clients,
        getattr(h.control, "regenerations", {}),
        getattr(h.control, "replay_epoch", {}),
        h.control.people,
        h.plus.sessions,
        h.plus.queues,
        h.plus.last_label,
        h.outreach.live,
        h.friends.rosters,
        h.friends.diagnostics,
        h.culture.batches,
    ):
        mapping.pop(sid, None)
    for mapping in (
        h.notes.pending,
        h.interrupts.handled,
        h.social.withdrawn,
        h.plus.decisions_cache,
        h.seen,
    ):
        for k in list(mapping):
            if k[0] == sid:
                mapping.pop(k, None)
    for k in list(h.network.recent):
        if k == sid or k.startswith(sid + ":"):
            h.network.recent.pop(k, None)
    h.social.cold = {k for k in h.social.cold if k[0] != sid}
    return "已移除 Lumina 会话和本地聊天资料。外部文件、宿主记录、免打扰和防重复状态已保留。"
