"""Local visual descriptions and explicitly requested bulk collection."""

import asyncio
import base64
import contextlib
import json
import hashlib
import time

from .store import clean_label
from .reading import ReviewError
from . import folders
from .vision import (
    Batch,
    Picture,
    decode,
    label_request,
    parse_object,
    policy_key,
    prepare,
    read_labels,
    segments,
)


class ScopedCache:
    def __init__(self, db, sid, valid=lambda: True, allowed=None):
        self.allowed = allowed
        self.valid = valid
        self.db = db
        self.sid = sid
        self.borrowed = {}

    def check(self):
        # A cached description may already be in a queued prompt. Recheck
        # both grants and the cache row before it is used or delivered.
        if not self.borrowed:
            return
        if not self.valid():
            raise ReviewError("本次共用的图片描述已失效。")
        for (source, key, sha), proof in self.borrowed.items():
            row = self.db.execute(
                """SELECT s.rev,here.rev,v.rowid,v.caption,s.kind,s.peer,here.kind,here.peer
                FROM scopes here JOIN scopes s ON s.bot=here.bot AND s.platform=here.platform
                JOIN visuals v ON v.scope=s.id
                WHERE here.id=? AND s.id=? AND v.key=? AND v.sha=?""",
                (self.sid, source, key, sha),
            ).fetchone()
            if (
                not row
                or tuple(row[:4]) != proof
                or not self.allowed(row[4] == "group", row[5])
                or not self.allowed(row[6] == "group", row[7])
            ):
                raise ReviewError("共用的图片描述或授权已变更，已停止本次阅读。")

    def key(self, cfg, meme):
        # A classification cannot be reused for changed criteria or a different frame layout.
        return (
            str(int(cfg["gif_grid"]))
            + ":"
            + (policy_key(cfg) if meme and cfg["auto_favorite"] else "base")
            + ":"
            + str(int(meme))
        )

    def get(self, cfg, meme, *, source="", sha=""):
        column, value = ("sha", sha) if sha else ("source", source)
        if not value or not self.valid():
            return None
        row = self.db.execute(
            f"""SELECT * FROM visuals WHERE scope=? AND key=? AND {column}=? ORDER BY ts DESC LIMIT 1""",
            (self.sid, self.key(cfg, meme), value),
        ).fetchone()
        if (
            not row
            and sha
            and self.allowed
            and cfg.get("vision_share")
            and cfg.get("vision_cache")
        ):
            # A URL or file id from a forwarded node is never proof of an image.
            # Compare decoded bytes before consulting other consenting scopes.
            for candidate in self.db.execute(
                """SELECT v.*,s.settings,s.peer,s.kind,s.rev,here.rev AS dest_rev,
                          here.settings AS dest_settings,here.kind AS dest_kind,here.peer AS dest_peer,
                          v.rowid AS cache_id FROM scopes here
                   JOIN scopes s ON s.bot=here.bot AND s.platform=here.platform AND s.id!=here.id
                   JOIN visuals v ON v.scope=s.id
                   WHERE here.id=? AND v.sha=? AND v.key=? ORDER BY v.ts DESC""",
                (self.sid, sha, self.key(cfg, meme)),
            ):
                other = json.loads(candidate["settings"])
                dest = json.loads(candidate["dest_settings"])
                if (
                    all(
                        side.get(flag)
                        for side in (dest, other)
                        for flag in ("vision", "vision_share", "vision_cache")
                    )
                    and self.allowed(candidate["kind"] == "group", candidate["peer"])
                    and self.allowed(
                        candidate["dest_kind"] == "group", candidate["dest_peer"]
                    )
                ):
                    self.borrowed[candidate["scope"], candidate["key"], sha] = (
                        candidate["rev"],
                        candidate["dest_rev"],
                        candidate["cache_id"],
                        candidate["caption"],
                    )
                    row = candidate
                    break
        if not row:
            return None
        return Picture(
            row["sha"],
            b"",
            b"",
            "",
            row["mood"],
            meme,
            row["style"],
            row["caption"],
            None if row["decision"] is None else bool(row["decision"]),
            row["policy"],
            row["source"] if row["scope"] == self.sid else "",
            True,
            row["frames"],
        )

    def put(self, cfg, pic):
        if not pic.caption or not self.valid():
            return
        with self.db:
            self.db.execute(
                """INSERT OR REPLACE INTO visuals(scope,key,sha,source,caption,mood,style,decision,policy,frames,ts)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    self.sid,
                    self.key(cfg, pic.meme),
                    pic.sha,
                    pic.source,
                    pic.caption[:260],
                    pic.name[:48],
                    pic.style,
                    pic.matches,
                    pic.rule_key,
                    pic.frames,
                    int(time.time()),
                ),
            )
            self.db.execute(
                """DELETE FROM visuals WHERE scope=? AND rowid NOT IN (
                              SELECT rowid FROM visuals WHERE scope=? ORDER BY ts DESC,rowid DESC LIMIT 2000)""",
                (self.sid, self.sid),
            )


class Media:
    def __init__(self, host):
        self.h = host
        self.versions = {}
        self.syncing = set()
        self.db_index = host.store.db
        self.db_index.execute(
            "CREATE TABLE IF NOT EXISTS folder_files(scope TEXT,sha TEXT,path TEXT,stamp TEXT,owned INTEGER,rev INTEGER,PRIMARY KEY(scope,sha))"
        )
        self.exports = {}
        self.folder_locks = {}
        host.plus.archive.mirror = self.mirror
        self.db = host.store.db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS visuals(scope TEXT,key TEXT,sha TEXT,source TEXT,caption TEXT,mood TEXT,
          style TEXT,decision INTEGER,policy TEXT,frames INTEGER,ts INTEGER,PRIMARY KEY(scope,key,sha));
        CREATE INDEX IF NOT EXISTS image_source ON visuals(scope,key,source);
        CREATE INDEX IF NOT EXISTS image_recency ON visuals(scope,ts);
        CREATE INDEX IF NOT EXISTS image_content ON visuals(sha,key);
        """)

    def scheduled_folders(self):
        return [
            r[0]
            for r in self.db.execute(
                "SELECT id,settings FROM scopes WHERE settings LIKE '%clip_sync%'"
            )
            if (opts := json.loads(r[1])).get("clip_sync") and opts.get("clip_folder")
        ]

    async def synchronize(self, sid, version):
        if sid in self.syncing:
            raise ValueError("正在同步表情。")
        cfg, rev = self.h.store.settings(sid)
        _, _, peer, kind = self.h.store.origin(sid)

        def valid():
            if (
                self.h.simulation
                or self.h.closed
                or not cfg["clip_folder"]
                or version != rev
                or not self.h.allowed(kind == "group", peer)
            ):
                raise ValueError("当前会话未授权目录同步。")
            self.h.plus.live(sid, version)

        valid()
        self.syncing.add(sid)
        try:
            top = folders.location(self.db, sid)
            before = {
                r["sha"]: r
                for r in self.db.execute(
                    "SELECT * FROM folder_files WHERE scope=?", (sid,)
                )
            }
            lookup = {(r["path"], r["stamp"]): r["sha"] for r in before.values()}
            files = await asyncio.to_thread(folders.scan, top, cfg["clip_scan_limit"])
            metadata = await asyncio.to_thread(folders.metadata, top)
            meta_key = hashlib.sha256(
                json.dumps(metadata, sort_keys=True).encode()
            ).hexdigest()[:16]
            seen = set()
            added = moved = removed = 0
            for name, meta in sorted(files.items()):
                valid()
                tag = str(meta) + meta_key
                known = lookup.get((name, tag))
                if known:
                    seen.add(known)
                    continue
                pic = await asyncio.to_thread(folders.load, top, top / name, metadata)
                valid()
                old = before.get(pic.sha)
                if (
                    pic.sha in seen
                    or old
                    and old["path"] != name
                    and old["path"] in files
                ):
                    continue
                seen.add(pic.sha)
                existing = self.h.plus.archive.clip(sid, pic.sha)
                owned = not existing or bool(
                    old and old["owned"] and old["rev"] == existing["rev"]
                )
                if not existing:
                    # Directory sync never evicts unrelated database favorites.
                    self.h.plus.archive.save_clip(
                        sid, pic, pic.name, True, mirror=False
                    )
                    added += 1
                elif (
                    old
                    and old["owned"]
                    and old["rev"] == existing["rev"]
                    and (
                        pic.name != existing["name"]
                        or pic.caption
                        and pic.caption != existing["note"]
                    )
                ):
                    with self.db:
                        self.db.execute(
                            "UPDATE clips SET name=?,note=?,rev=rev+1 WHERE scope=? AND sha=? AND rev=?",
                            (
                                clean_label(pic.name, 48),
                                pic.caption or existing["note"],
                                sid,
                                pic.sha,
                                old["rev"],
                            ),
                        )
                    moved += 1
                current = self.h.plus.archive.clip(sid, pic.sha)
                with self.db:
                    self.db.execute(
                        "INSERT OR REPLACE INTO folder_files VALUES(?,?,?,?,?,?)",
                        (sid, pic.sha, name, tag, int(owned), current["rev"]),
                    )
            valid()
            if (
                await asyncio.to_thread(folders.scan, top, cfg["clip_scan_limit"])
                != files
                or await asyncio.to_thread(folders.metadata, top) != metadata
            ):
                raise ValueError("目录发生变化，已暂停移除。")
            valid()
            with self.db:
                for sha in before.keys() - seen:
                    old = before[sha]
                    if old["owned"]:
                        removed += self.db.execute(
                            "UPDATE clips SET fav=0,rev=rev+1 WHERE scope=? AND sha=? AND rev=? AND fav=1",
                            (sid, sha, old["rev"]),
                        ).rowcount
                    self.db.execute(
                        "DELETE FROM folder_files WHERE scope=? AND sha=?", (sid, sha)
                    )
            msg = f"目录同步 · 新增 {added}，改分类 {moved}，移出收藏 {removed}"
            if added + moved + removed:
                self.h.plus.archive.log(sid, msg)
            return msg
        except (OSError, OverflowError, SyntaxError) as exc:
            raise ValueError("表情目录不可用或文件损坏，已停止同步。") from exc
        finally:
            self.syncing.discard(sid)

    def folder_changed(self, sid):
        # Never treat a switch to another root as evidence of a file deletion.
        with self.db:
            self.db.execute("DELETE FROM folder_files WHERE scope=?", (sid,))

    async def sync_notes(self, top, notes):
        async with self.folder_locks.setdefault(top, asyncio.Lock()):
            await asyncio.to_thread(folders.save_metadata, top, notes)

    def mirror(self, sid, number):
        # Keep only ids until the worker can re-check scope and consent.
        if self.h.closed or self.h.simulation:
            return
        cfg, rev = self.h.store.settings(sid)
        if not cfg["clip_folder"] or not cfg["clip_mirror"]:
            return
        _, _, peer, kind = self.h.store.origin(sid)
        key = sid, rev
        waiting = self.exports.setdefault(key, set())
        waiting.add(number)
        job = "folder:" + str(rev)

        async def drain():
            try:
                while waiting and not self.h.closed:
                    if self.h.store.settings(sid)[1] != rev or not self.h.allowed(
                        kind == "group", peer
                    ):
                        return
                    row = self.db.execute(
                        "SELECT name,body,sha,note FROM clips WHERE scope=? AND id=? AND fav=1",
                        (sid, waiting.pop()),
                    ).fetchone()
                    if row:
                        top = folders.location(self.db, sid)
                        await asyncio.to_thread(
                            folders.write, top, row["name"], row["body"]
                        )
                        if row["note"] and self.h.store.settings(sid)[1] == rev:
                            await self.sync_notes(top, {row["sha"]: row["note"]})
            finally:
                self.exports.pop(key, None)

        self.h.plus.spawn(sid, job, drain)
        if (sid, job) not in self.h.plus.work:
            self.exports.pop(key, None)
            self.h.plus.archive.log(sid, "导出任务繁忙，可稍后手动导出收藏。")

    def clear(self, sid):
        self.versions[sid] = self.versions.get(sid, 0) + 1
        with self.db:
            self.db.execute("DELETE FROM visuals WHERE scope=?", (sid,))
        cache = self.h.plus.decisions_cache
        for k in list(cache):
            if k[0] == sid:
                cache.pop(k, None)

    def dashboard(self, sid, snap):
        if self.h.store.settings(sid)[0].get("clip_folder"):
            snap["clipFolder"] = folders.library(self.db, sid)
        snap["cacheSize"] = self.db.execute(
            "SELECT count(*) FROM visuals WHERE scope=?", (sid,)
        ).fetchone()[0]
        captions = {
            r["sha"]: r["caption"]
            for r in self.db.execute(
                """SELECT sha,caption FROM visuals
            WHERE scope=? AND sha IN (SELECT sha FROM clips WHERE scope=?) ORDER BY ts""",
                (sid, sid),
            )
        }
        ids = {
            r["id"]: r["sha"]
            for r in self.db.execute("SELECT id,sha FROM clips WHERE scope=?", (sid,))
        }
        for c in snap["clips"]:
            c["caption"] = c.get("note") or captions.get(ids.get(c["id"]), "")

    def batch(self, sid, client, bot, cfg, guard):
        version = self.versions.get(sid, 0)
        cache = (
            ScopedCache(
                self.db,
                sid,
                lambda: version == self.versions.get(sid, 0) and not self.h.closed,
                self.h.allowed,
            )
            if cfg["vision"] and cfg["vision_cache"]
            else None
        )

        def authorized():
            guard()
            if cache:
                cache.check()

        return Batch(client, bot, cfg, authorized, cache=cache)

    async def for_role(self, batch, umo, cfg, prompt, *, records):
        """A dedicated image provider sees only pixels, never the conversation."""
        from copy import copy

        batch.guard()
        images = batch.images
        if not images:
            return prompt
        options = copy(cfg)
        options.visual_input = True
        options.reading_records = records
        system = (
            label_request(batch.cfg)
            + " 请逐张描述可见文字、人物动作、场景及动图变化，不编造缺失内容。"
        )
        raw = await self.h.router.generate(
            umo, options, "只读图像描述。", system, images=images
        )
        batch.guard()
        fresh = [p for p in batch.pictures if not p.cached]
        original = batch.instructions()
        try:
            data = parse_object(raw)
        except ValueError:
            if len(fresh) != 1 or raw.lstrip().startswith(("{", "[", chr(96) * 3)):
                raise ReviewError("独立视觉模型未返回可核实的逐图描述。") from None
            data = {"labels": [{"caption": raw.strip()}]}
        labels = data.get("labels")
        if not isinstance(labels, list) or len(labels) != len(fresh):
            raise ReviewError("识图数量不匹配，已停止本次阅读。")
        read_labels(fresh, data, batch.cfg)
        for p, item in zip(fresh, labels):
            details = item.get("caption") if isinstance(item, dict) else item
            if not isinstance(details, str) or not details.strip():
                raise ReviewError("缺少可用图片描述。")
            p.caption = details.strip()[:800]
        batch.persist()
        for p in fresh:
            p.cached = True
        return prompt.replace(original, batch.instructions(), 1)

    async def describe(self, batch, umo):
        batch.guard()
        if batch.images:
            system = (
                label_request(batch.cfg)
                + " 每一张附图请给出可见信息的简短客观描述，动图拼图按时间顺序解读。"
            )
            if (sid := getattr(batch.cfg, "sid", None)) and not str(
                self.h.config.get("vision_provider") or ""
            ).strip():
                from .continuity import background

                role = await self.h.plus.identity(umo, batch.cfg)
                batch.guard()
                if role:
                    system += (
                        "\n当前角色："
                        + role.get("name", "")
                        + background(self.h, sid, batch.cfg, role, limit=3)
                        + "\n仅输出画面描述，不将聊天背景写入图片标签。"
                    )
            raw = await self.h.plus.complete(
                umo, "请识别这些图片。", system, batch.images, cfg=batch.cfg
            )
            batch.guard()
            read_labels(
                [p for p in batch.pictures if not p.cached],
                parse_object(raw),
                batch.cfg,
            )
            batch.persist()
        return "；".join(
            p.caption or p.name for p in batch.pictures if p.caption or p.name
        )[:400]

    async def folder(self, sid, cfg, rev, body):
        _, _, peer, kind = self.h.store.origin(sid)

        def check():
            self.h.plus.live(sid, rev)
            if (
                self.h.closed
                or self.h.simulation
                or not cfg["clip_folder"]
                or body.get("confirm") is not True
                or not self.h.allowed(kind == "group", peer)
            ):
                raise ValueError("请确认本会话已授权表情文件夹。")

        check()
        try:
            top = folders.location(self.db, sid)
        except OSError:
            raise ValueError("无法访问插件表情目录。") from None
        importing = body["action"] == "folder_import"
        items = (
            await asyncio.to_thread(folders.entries, top, cfg["clip_scan_limit"])
            if importing
            else [
                r[0]
                for r in self.db.execute(
                    "SELECT id FROM clips WHERE scope=? AND fav=1 ORDER BY id", (sid,)
                )
            ]
        )
        notes = await asyncio.to_thread(folders.metadata, top) if importing else {}
        done = skipped = 0
        for item in items:
            check()
            try:
                if importing:
                    pic = await asyncio.to_thread(folders.load, top, item, notes)
                    check()
                    old = self.h.plus.archive.clip(sid, pic.sha)
                    if old and old["fav"]:
                        skipped += 1
                        continue
                    self.h.plus.archive.save_clip(
                        sid, pic, pic.name, True, explicit=not old, mirror=False
                    )
                else:
                    row = self.db.execute(
                        "SELECT name,body,sha,note FROM clips WHERE scope=? AND id=? AND fav=1",
                        (sid, item),
                    ).fetchone()
                    if row:
                        notes[row["sha"]] = row["note"]
                    if not row or not await asyncio.to_thread(
                        folders.write, top, row["name"], row["body"]
                    ):
                        skipped += 1
                        continue
                done += 1
            except (OSError, ValueError, SyntaxError, OverflowError):
                skipped += 1
        check()
        if not importing and notes:
            await self.sync_notes(top, notes)
        return (
            "导入" if importing else "导出"
        ) + f" {done} 张，重复、无效或不可用 {skipped} 张。"

    async def upload(self, sid, rev, body):
        name = clean_label(body.get("name"), 48)
        data = body.get("image")
        if not name or not isinstance(data, str):
            raise ValueError("请填写分类并选择图片。")
        try:
            raw = decode(data)
            thumb, _ = await asyncio.to_thread(prepare, raw)
        except Exception as exc:
            raise ValueError(
                "仅允许有效的 JPEG、PNG、GIF 或 WebP 图片，每张最多 8 MiB。"
            ) from exc
        self.h.plus.live(sid, rev)
        pic = Picture(hashlib.sha256(raw).hexdigest(), raw, thumb, "", name, True)
        existing = self.h.plus.archive.clip(sid, pic.sha)
        number = self.h.plus.archive.save_clip(
            sid, pic, name, True, explicit=not existing
        )
        return (
            "本会话已有相同文件，已收藏" if existing else "已导入并收藏"
        ) + f" #{number}。"

    def download(self, sid, body):
        number = body.get("id")
        if type(number) is not int or not 0 < number < 2**63:
            raise ValueError("表情编号无效。")
        row = self.db.execute(
            "SELECT body,rev FROM clips WHERE scope=? AND id=?", (sid, number)
        ).fetchone()
        if (
            not row
            or type(body.get("item_rev")) is not int
            or row["rev"] != body["item_rev"]
        ):
            raise ValueError("表情已更新或不属于当前会话。")
        raw = row["body"]
        ext = next(
            (
                e
                for head, e in (
                    (b"GIF", "gif"),
                    (b"\x89PNG", "png"),
                    (b"\xff\xd8", "jpg"),
                    (b"RIFF", "webp"),
                )
                if raw.startswith(head)
            ),
            None,
        )
        if not ext:
            raise ValueError("无法确定图片格式。")
        return {
            "name": f"lumina-{number}.{ext}",
            "image": base64.b64encode(raw).decode("ascii"),
        }

    async def bulk(self, event, scope, group_name, *, stickers_only=False):
        from .review import NoReadableText, ReviewError, read_records, references

        sid, group, peer, _, bot = scope
        if not event.is_admin():
            raise ValueError("批量收藏仅限 AstrBot 管理员。")
        name = clean_label(group_name, 48)
        if not name:
            raise ValueError("请填写收藏分类，例如「收图 开心」。")
        cfg, rev = self.h.store.settings(sid)
        if not self.h.allowed(group, peer) or not await self.h.enabled(
            event.unified_msg_origin, model=False
        ):
            raise ValueError("会话未启用。")

        def guard():
            if (
                self.h.closed
                or self.h.store.settings(sid)[1] != rev
                or not self.h.allowed(group, peer)
            ):
                raise ReviewError("会话设置已更改。")

        batch = Batch(
            event.bot,
            bot,
            cfg
            | {
                "vision": True,
                "learn": False,
                "sticker_policy": "read",
                "normal_images": True,
            },
            guard,
            manual="stickers" if stickers_only else True,
        )
        parts = segments(event.message_obj.raw_message)
        ref, reply, _, _ = references(event)
        if not ref and not reply and parts:
            await batch.row(parts)
        else:
            with contextlib.suppress(NoReadableText):
                await read_records(
                    event,
                    cfg,
                    group,
                    peer,
                    bot,
                    "",
                    self.h.zone,
                    True,
                    guard,
                    card_only=True,
                    media=batch,
                )
        if not await self.h.enabled(event.unified_msg_origin, model=False):
            raise ValueError("会话已停用。")
        guard()
        if not batch.pictures:
            raise ValueError(
                "未找到 QQ 标记的表情包，请检查表情上限。"
                if stickers_only
                else "没有可保存的图片，请检查卡片、协议端和上限。"
            )
        new = known = blocked = 0
        for pic in batch.pictures:
            existing = self.h.plus.archive.clip(sid, pic.sha)
            try:
                self.h.plus.archive.save_clip(
                    sid, pic, name, True, explicit=not existing
                )
                if existing:
                    known += 1
                else:
                    new += 1
            except ValueError:
                blocked += 1
        return f"分类「{name}」· 新增 {new} 张 · 库中已有 {known} 张 · 去重 {batch.duplicates} 次 · 读取失败 {batch.failures} 张 · 超限或空间不足 {blocked + batch.limited} 张"
