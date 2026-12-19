"""Explicit, local exchange of favorite images. Only one level of categories."""

import hashlib
import os
from pathlib import Path
import re
import stat
import json
import tempfile

from .vision import prepare, Picture

LIMIT = 8 * 1024**2
EXTENSIONS = {".png", ".gif", ".jpg", ".jpeg", ".webp"}


def relative(sid):
    return "stickers/" + hashlib.sha256(sid.encode()).hexdigest()[:24]


def safe(path, root, *, directory=False):
    info = path.lstat()
    if (
        path.is_symlink()
        or getattr(info, "st_file_attributes", 0) & 0x400
        or not path.resolve(strict=True).is_relative_to(root)
        or (
            not stat.S_ISDIR(info.st_mode)
            if directory
            else not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or not 0 < info.st_size <= LIMIT
        )
    ):
        raise ValueError("文件夹或文件不安全，已跳过。")
    return info


def child(root, parent, name):
    folder = parent / name
    safe(parent, root, directory=True)
    folder.mkdir(mode=0o700, exist_ok=True)
    safe(folder, root, directory=True)
    return folder


def library(db, sid):
    row = db.execute(
        "SELECT platform,bot,settings FROM scopes WHERE id=?", (sid,)
    ).fetchone()
    if row and json.loads(row[2]).get("clip_common"):
        digest = hashlib.sha256(json.dumps(list(row[:2])).encode()).hexdigest()[:24]
        return "stickers/shared-" + digest
    return relative(sid)


def location(db, sid):
    dbpath = db.execute("PRAGMA database_list").fetchone()[2]
    if not dbpath:
        raise ValueError("当前没有插件文件目录。")
    root = Path(dbpath).resolve(strict=True).parent
    top = root
    for part in library(db, sid).split("/"):
        top = child(root, top, part)
    return top


def write(top, name, raw):
    suffix = next(
        (
            s
            for head, s in (
                (b"GIF", ".gif"),
                (b"\x89PNG", ".png"),
                (b"\xff\xd8", ".jpg"),
                (b"RIFF", ".webp"),
            )
            if raw.startswith(head)
        ),
        None,
    )
    if not suffix or len(raw) > LIMIT:
        raise ValueError("图片无效")
    category = re.sub(r"[^\w \-·]", "_", name)[:44].strip() or "收藏"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM\d|LPT\d", category, re.I):
        category = "_" + category
    folder = child(top, top, category)
    target = folder / (hashlib.sha256(raw).hexdigest() + suffix)
    try:
        with target.open("xb") as stream:
            stream.write(raw)
        return True
    except FileExistsError:
        return False


def entries(top, limit=1000):
    return [top / name for name in scan(top, limit=limit)]


def metadata(top):
    result = {}
    for name in (".sticker-meta.json", ".lumina-meta.json"):
        file = top / name
        try:
            expected = safe(file, top)
        except FileNotFoundError:
            continue
        with file.open("rb") as stream:
            if not os.path.samestat(expected, os.fstat(stream.fileno())):
                raise ValueError("描述文件已变化")
            payload = json.loads(stream.read(LIMIT + 1).decode("utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError("表情描述文件格式错误")
        for key, row in payload.items():
            if not isinstance(row, dict) or not isinstance(row.get("caption"), str):
                continue
            caption = " ".join(row["caption"].split())[:80]
            if not re.search(
                r"[\x00-\x1f<>【】\[\]\u202a-\u202e\u2066-\u2069]", caption
            ):
                result[key] = caption
    return result


def save_metadata(top, updates):
    if not updates:
        return
    safe(top, top, directory=True)
    file = top / ".lumina-meta.json"
    notes = {}
    try:
        info = safe(file, top)
    except FileNotFoundError:
        info = None
    if info:
        with file.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError("描述文件已变化")
            notes = json.loads(stream.read(LIMIT + 1).decode("utf-8-sig"))
        if not isinstance(notes, dict):
            raise ValueError("表情描述文件格式错误")
    for sha, caption in updates.items():
        if caption:
            notes[sha] = {"caption": caption[:80]}
        else:
            notes.pop(sha, None)
    raw = json.dumps(notes, ensure_ascii=False, sort_keys=True).encode()
    if len(raw) > LIMIT:
        raise ValueError("描述文件过大，已保留原有说明")
    with tempfile.NamedTemporaryFile(dir=top, delete=False) as temp:
        temp.write(raw)
    generated = Path(temp.name)
    try:
        safe(top, top, directory=True)
        if (not info and file.exists()) or (
            info and not os.path.samestat(info, safe(file, top))
        ):
            raise ValueError("描述文件已变化，请重试。")
        os.replace(generated, file)
    finally:
        generated.unlink(missing_ok=True)


def load(top, path, notes=None):
    safe(path.parent, top, directory=True)
    info = safe(path, top)
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("文件已变化。")
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("图片过大。")
    thumb, _ = prepare(raw)
    sha = hashlib.sha256(raw).hexdigest()
    meta = notes if notes is not None else metadata(top)
    caption = meta.get(sha, meta.get(path.stem, ""))
    return Picture(sha, raw, thumb, "", path.parent.name[:48], True, caption=caption)


def scan(top, limit=1000):
    """Stable, bounded snapshot. A partial scan is never evidence of a deletion."""
    safe(top, top, directory=True)
    items = {}
    with os.scandir(top) as dirs:
        for number, entry in enumerate(dirs):
            if number >= 10000:
                raise ValueError("分类过多，未执行同步。")
            if not entry.is_dir(follow_symlinks=False):
                if entry.is_symlink():
                    raise ValueError("含有链接，已停止同步。")
                continue
            folder = Path(entry.path)
            safe(folder, top, directory=True)
            with os.scandir(folder) as files:
                for n, row in enumerate(files):
                    path = Path(row.path)
                    if path.suffix.lower() not in EXTENSIONS:
                        continue
                    if len(items) >= limit:
                        raise ValueError(f"超过本次 {limit} 张扫描上限，未执行同步。")
                    info = safe(path, top)
                    items[path.relative_to(top).as_posix()] = (
                        info.st_size,
                        info.st_mtime_ns,
                        info.st_ino,
                    )
    return items
