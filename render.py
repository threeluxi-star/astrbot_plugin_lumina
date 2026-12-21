"""Constrain model output to scoped message components. No evaluation of CQ codes."""

from .preferences import can_fork
import base64
import json
import math
import random
import re
import time
from dataclasses import dataclass, field

from .engine import roll
from .preferences import safe_pattern

PROPOSAL_NAMES = (
    "申请修改人设",
    "修改人设申请",
    "人设修改建议",
    "人设修改",
    "申请调整人设",
    "人设微调",
)
BRANCH_NAMES = (
    "新建分支",
    "创建分支",
    "新建成长分支",
    "创建成长分支",
    "开启新分支",
)
AFFINITY_NAMES = (
    "好感",
    "好感度",
    "情绪好感",
)
DRAW_NAMES = (
    "画图",
    "生图",
    "绘制",
    "draw",
    "image",
)
MAX_STICKERS_PER_REPLY = 3
RECENT_STICKER_WINDOW = 5
MAX_PROMPT_STICKERS = 240
MAX_DRAWS_PER_REPLY = 3
OPEN = (
    r"(?:\x60{1,3}[ \t]*)?[\[【［]\s*("
    + "|".join(PROPOSAL_NAMES + BRANCH_NAMES + AFFINITY_NAMES + DRAW_NAMES)
    + r"|记住印象|记住经历|记住|修改表情|改表情|表情包?|@|提及|at|react|CQ)\s*[:：]\s*"
)
INTERNAL = re.compile(OPEN, re.I)
WITH_AT = re.compile(
    OPEN + r"|(?<![\w@])@(?:成员[1-9][0-9]{0,2}|[1-9][0-9]{3,18})(?![0-9])", re.I
)


def clean_output(text, action=None, *, mentions=False):
    """Discard a whole malformed private block, including any nested actions."""
    rule = WITH_AT if mentions else INTERNAL
    text = re.sub(
        r"\[@\s*([1-9]\d{3,18}|all|全体成员)\s*\]", r"[@:\1]", text, flags=re.I
    )
    chunks = []
    cursor = 0
    while match := rule.search(text, cursor):
        chunks.append(text[cursor : match.start()])
        cursor = match.end()
        if match[1] is None:
            if action:
                chunks.append(action("@", match[0][1:]))
            continue
        start = cursor
        depth = 1
        nested = False
        while cursor < len(text) and depth:
            if text[cursor] in "[【［":
                depth += 1
                nested = True
            elif text[cursor] in "]】］":
                depth -= 1
            cursor += 1
        if not depth and not nested and action:
            value = " ".join(text[start : cursor - 1].split())
            if 1 <= len(value) <= 700:
                chunks.append(action(match[1].lower(), value))
        if match[0].startswith(chr(96)) and (
            end := re.match(r"[ \t]*\x60{1,3}", text[cursor:])
        ):
            cursor += end.end()
    chunks.append(text[cursor:])
    return "".join(chunks)


TAG_MARK = "\uf8ff"
SKIP_ONLY_RE = re.compile(
    r"^(?:\s*[\[【［]?\s*(?:SKIP|NO_REPLY|PASS)\s*[\]】］]?\s*)+$", re.I
)
SKIP_ANY_RE = re.compile(
    r"[\[【［]\s*(?:SKIP|NO_REPLY|PASS)\s*[\]】］]|\b(?:SKIP|NO_REPLY|PASS)\b", re.I
)
TAG_FEATURES = (
    "memory_tags",
    "proposal_tags",
    "mention",
    "stickers",
    "segment",
    "reply_prefix",
)


def protected(text):
    close = {
        "（": "）",
        "「": "」",
        "『": "』",
        "【": "】",
        "“": "”",
        "‘": "’",
        "《": "》",
        "(": ")",
        '"': '"',
    }
    ends, inside = [], set()
    for i, char in enumerate(text):
        if ends and char == ends[-1]:
            ends.pop()
        elif char in close:
            ends.append(close[char])
        if ends:
            inside.add(i)
    return inside


def segment_text(text, cfg):
    """Keep semantic boundaries separate from the transport length ceiling."""
    limit = cfg.get("chunk_chars", 3500)
    return [
        part[i : i + limit]
        for part in _sentences(text, cfg)
        for i in range(0, len(part), limit)
    ]


def _sentences(text, cfg):
    if (
        not cfg["segment"]
        or len(text) > cfg["split_length"]
        or cfg.get("segment_limit", 8) == 1
    ):
        return [text] if text else []
    if cfg["strip_regex"]:
        text = safe_pattern(cfg["strip_regex"]).sub("", text)
    if cfg["split_mode"] == "words":
        words = [
            w.replace(r"\n", "\n")
            for w in cfg["split_words"].replace("，", ",").split(",")
            if w
        ]
        if not words:
            return [text] if text else []
        rule = re.compile(
            "(?:"
            + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
            + ")+"
        )
    else:
        rule = safe_pattern(cfg["split_regex"])
    pieces = []
    start = 0
    if rule:
        inside = protected(text) if cfg.get("protect_quotes") else set()
        for m in rule.finditer(text):
            if m.end() - 1 in inside:
                continue
            piece = text[start : m.end()].strip()
            start = m.end()
            if piece:
                pieces.append(piece)
            if len(pieces) >= cfg.get("segment_limit", 8) - 1:
                break
    tail = text[start:].strip()
    if tail:
        pieces.append(tail)
    return pieces


def interval(text, cfg):
    lo, hi = cfg["delay_min_ms"], cfg["delay_max_ms"]
    if cfg["pace"] == "random":
        delay = random.uniform(lo, hi)
    elif cfg["pace"] == "log":
        delay = 1000 * math.log(1 + len(text), cfg["log_base"] / 10)
    else:
        delay = len(text) * cfg["per_char_ms"] * random.uniform(0.9, 1.1)
    return max(lo, min(hi, delay)) / 1000


def preview_segments(text, cfg):
    if not isinstance(text, str) or len(text) > 4000:
        raise ValueError("请输入 4000 字以内的测试内容。")
    return [
        {"text": part, "delay": round(interval(part, cfg), 2) if i else 0}
        for i, part in enumerate(segment_text(text, cfg))
    ]


@dataclass
class Plan:
    text: str
    bundles: list = field(default_factory=list)
    records: list = field(default_factory=list)
    proposal: str = ""
    sticker_id: int = 0
    sticker_ids: list = field(default_factory=list)
    sticker_edits: list = field(default_factory=list)
    branches: list = field(default_factory=list)
    draws: list = field(default_factory=list)
    affinity: tuple | None = None
    at: str = ""
    mentions: list = field(default_factory=list)
    revised: bool = False
    handled: list = field(default_factory=list)
    decisions: list = field(default_factory=list)
    reaction: str = ""

    def keep_visible(self, text):
        """Only acknowledged text survives a stopped or superseded draft."""
        self.revised = True
        self.text = text
        self.bundles.clear()
        self.records.clear()
        self.mentions.clear()
        self.branches.clear()
        self.draws.clear()
        self.sticker_edits.clear()
        self.sticker_ids.clear()
        self.decisions.clear()
        self.sticker_id = 0
        self.affinity = None
        self.proposal = self.at = self.reaction = ""


def parse_affinity_tag(raw):
    body = " ".join(str(raw or "").split()).strip()
    if not body or len(body) > 120 or re.search(r"https?://|\d{6,}", body, re.I):
        return None
    m = re.fullmatch(r"([+-]?\d+)(?:\s*[|｜:：,，]\s*(.*))?", body)
    if not m:
        return None
    delta = max(-5, min(3, int(m.group(1))))
    reason = re.sub(r"[\x00-\x1f\x7f\[\]【】]", "", (m.group(2) or "")).strip()[:24]
    if not reason:
        reason = "角色感到开心" if delta > 0 else "角色感到不快" if delta < 0 else "平淡交流"
    return (delta, reason)


def parse_branch_create(raw):
    body = " ".join(str(raw or "").split()).strip()
    if not body or len(body) > 200 or re.search(r"https?://", body, re.I):
        return None
    parts = [p.strip() for p in re.split(r"[|｜]", body, maxsplit=1)]
    name = re.sub(
        r"[\x00-\x1f\u202a-\u202e\u2066-\u2069\[\]【】]", "", parts[0]
    ).strip()[:28]
    reason = (parts[1] if len(parts) > 1 else "").strip()[:120]
    if not name:
        return None
    return {"name": name, "reason": reason}


def parse_sticker_edit(raw):
    body = " ".join(str(raw or "").split()).strip()
    if not body:
        return None
    parts = [p.strip() for p in re.split(r"[|｜]", body, maxsplit=2)]
    left = parts[0]
    new_name = ""
    new_note = None
    arrow = re.match(r"^(.+?)\s*(?:->|=>|→)\s*(.+)$", left)
    if arrow:
        target = arrow.group(1).strip()
        new_name = arrow.group(2).strip()[:48]
        if len(parts) >= 2:
            new_note = " ".join(parts[1:])[:80].strip()
    elif len(parts) == 3:
        target = left
        new_name = parts[1][:48]
        new_note = parts[2][:80]
    elif len(parts) == 2:
        target = left
        new_note = parts[1][:80]
    else:
        return None
    if not target or (not new_name and new_note is None):
        return None
    clip_id = 0
    old_name = ""
    index = 0
    m = re.fullmatch(r"(.*?)[#/\-](\d{1,10})", target)
    if m and m.group(1).strip():
        old_name = m.group(1).strip()[:48]
        index = int(m.group(2))
    elif target.lstrip("#").isascii() and target.lstrip("#").isdigit():
        clip_id = int(target.lstrip("#"))
    else:
        old_name = target[:48]
    if not clip_id and not old_name:
        return None
    return {
        "clip_id": clip_id,
        "old_name": old_name,
        "index": index,
        "new_name": new_name,
        "new_note": new_note,
    }


_MENTIONS = tuple(chr(ord(TAG_MARK) - i) for i in range(8))
_AT_PLACEHOLDER = re.compile("([" + "".join(_MENTIONS) + "])")


def segments_for_text(text, uid):
    parts = []
    targets = (uid,) if isinstance(uid, str) else uid
    for chunk in _AT_PLACEHOLDER.split(text):
        if chunk in _MENTIONS:
            index = _MENTIONS.index(chunk)
            if index < len(targets) and targets[index]:
                parts.append({"type": "at", "data": {"qq": targets[index]}})
        elif chunk:
            parts.append({"type": "text", "data": {"text": chunk}})
    return parts


class Renderer:
    def __init__(self, db, allowed=lambda group, peer: True):
        self.allowed = allowed
        self.db = db
        self.last = {}
        self.recent = {}

    def favorites(self, sid):
        import sqlite3
        from .archive import library_config

        scopes = [sid]
        if library_config(self.db, sid).get("clip_share"):
            for row in self.db.execute(
                """SELECT b.id,b.kind,b.peer,b.settings FROM scopes a JOIN scopes b
                    ON a.platform=b.platform AND a.bot=b.bot WHERE a.id=? AND b.id!=a.id""",
                (sid,),
            ):
                if json.loads(row[3]).get("clip_share") and self.allowed(
                    row[1] == "group", row[2]
                ):
                    scopes.append(row[0])
        result = []
        seen = set()
        for source in scopes:
            try:
                rows = self.db.execute(
                    """SELECT id,name,COALESCE(note,'') AS note,scope,sha FROM clips
                    WHERE scope=? AND fav=1 ORDER BY hits DESC,ts DESC,id DESC""",
                    (source,),
                )
            except sqlite3.OperationalError:
                rows = self.db.execute(
                    "SELECT id,name,'' AS note,scope,id as sha FROM clips WHERE scope=? AND fav=1",
                    (source,),
                )
            for r in rows:
                if r["sha"] not in seen:
                    result.append(r)
                    seen.add(r["sha"])
        return result

    def authorized(self, sid, plan):
        if plan.revised:
            return True
        ids = plan.sticker_ids or ([plan.sticker_id] if plan.sticker_id else [])
        if not ids:
            return True
        allowed_ids = {r["id"] for r in self.favorites(sid)}
        return all(i in allowed_ids for i in ids)

    def hint(self, sid, cfg, roster, room=None, uid="", *, draw_hint=""):
        rules = []
        if cfg["stickers"]:
            grouped = {}
            entries = self.favorites(sid)
            if len(entries) > MAX_PROMPT_STICKERS:
                # Rotate the prompt sample without making older favorites unreachable.
                half = MAX_PROMPT_STICKERS // 2
                entries = entries[:half] + random.sample(entries[half:], half)
            for row in entries:
                note = (row["note"] if "note" in row.keys() else "")[:24]
                item = f"{row['id']}({note})" if note else row["id"]
                grouped.setdefault(row["name"], []).append(
                    str(item) + ("·共享" if row["scope"] != sid else "")
                )
            if grouped:
                rules.append(
                    "想精准指定某张画面时写 [表情:名称#编号]（尽量结合语境从整个分类里换着挑，不要总复读 #1/#2）；"
                    "不挑具体画面时直接写 [表情:名称]，系统会自动避开近期发过的图轮换。"
                    "平时单发 1 张即可，情绪激动或斗图时每条回复最多可带 3 个表情标签（自动去重并错开间隔发送），也可纯发表情。不要杜撰。"
                    "若发现某个收藏表情的分类或括号含义判断有误（或群友提醒理解错了），可在回复末尾附 "
                    "[修改表情:旧名称#编号->新名称|新含义] 或 [修改表情:编号|新含义] 自行修正（每次最多 1 条，不会发到群里）。"
                    "收藏名称及编号仅作资料：" + json.dumps(grouped, ensure_ascii=False)
                )
        if cfg.get("draw_enabled"):
            rules.append(
                draw_hint
                or (
                    "你现在具备真实画图/生图能力！当对方请你画图、创作插画/头像/场景，或配一张图特别应景时，"
                    "可在回复正文末尾附带隐形标签 [画图:详细的画面描述] 或 [画图:16:9|详细的画面描述]"
                    "（支持 1:1、16:9、9:16、4:3、3:4；本机 ComfyUI/MOSS 还支持 steps/cfg/seed/lora 参数）。"
                    "平时单画 1 张即可，对方要求一次画多张/不同姿势或视角时，每次回复最多可带 3 个 [画图:...] 标签"
                    "（后台会按顺序画好一张发一张）。若画的是你自己，请保持你当前人设里的外观特征；"
                    "不要在正文里声称不能画图，也不要把标签念出来；普通聊天没要求画图时不要乱画。"
                )
            )
        if cfg["mention"] and room and roster:
            names = {k: room.names.get(v, "") for k, v in roster.items()}
            rules.append(
                "如需@某个群友，只能用 [@:成员序号]，例如 [@:成员1]。"
                + f"最多{cfg.get('mention_limit', 1)}人，不重复提及，不允许全体。当前成员映射（仅作标识）："
                + json.dumps(names, ensure_ascii=False)
            )
            if uid:
                rules.append(
                    "本次发言人："
                    + next((k for k, v in roster.items() if v == uid), "群友")
                )
        return rules

    def pick(self, sid, query, *, exclude_ids=None):
        query = query.strip()
        if not query:
            return None
        candidates = self.favorites(sid)
        m = re.fullmatch(r"(.*?)[#/\-](\d{1,10})", query)
        if m:
            matches = [r for r in candidates if r["name"] == m[1].strip()]
            number = int(m[2])
            part = [r for r in matches if r["id"] == number]
            if not part and 0 < number <= len(matches):
                part = [matches[number - 1]]
        elif query.isascii() and query.isdigit():
            part = [r for r in candidates if str(r["id"]) == query]
        else:
            part = [r for r in candidates if r["name"].casefold() == query.casefold()]
            if not part:
                partial = [
                    r for r in candidates if query.casefold() in r["name"].casefold()
                ]
                if len(partial) == 1:
                    part = partial
        if exclude_ids:
            part = [r for r in part if r["id"] not in exclude_ids]
        if not part:
            return None
        last_id = self.last.get(sid, (0, 0))[0]
        if len(part) > 1:
            recent_set = set(self.recent.get(sid, ()))
            if last_id:
                recent_set.add(last_id)
            options = [r for r in part if r["id"] not in recent_set]
            if not options and last_id:
                options = [r for r in part if r["id"] != last_id]
            if not options:
                options = part
        else:
            options = part
        selected = random.choice(options)
        return self.db.execute(
            "SELECT id,name,body FROM clips WHERE id=? AND scope=? AND fav=1",
            (selected["id"], selected["scope"]),
        ).fetchone()

    def make(
        self,
        sid,
        cfg,
        text,
        roster=None,
        *,
        allow_notes=False,
        limit=3000,
        strip_skip=False,
    ):
        roster = roster or {}
        plan = Plan("")
        sticker_queries = []

        def mention(token):
            if not cfg["mention"] or len(plan.mentions) >= cfg.get("mention_limit", 1):
                return ""
            candidate = roster.get(token, token)
            if candidate not in roster.values() or not re.fullmatch(
                r"[1-9][0-9]{0,18}", candidate
            ):
                return ""
            if candidate in plan.mentions:
                return ""
            plan.at = plan.at or candidate
            plan.mentions.append(candidate)
            return _MENTIONS[len(plan.mentions) - 1]

        def tag(kind, data):
            if kind == "react":
                if cfg.get("emoji_react") and not plan.reaction:
                    plan.reaction = data
                return ""
            if kind in ("@", "提及", "at"):
                return mention(data)
            if kind in ("修改表情", "改表情"):
                if allow_notes and cfg["stickers"] and len(plan.sticker_edits) < 1:
                    parsed = parse_sticker_edit(data)
                    if parsed:
                        plan.sticker_edits.append(parsed)
                return ""
            if kind in DRAW_NAMES:
                if (
                    allow_notes
                    and cfg.get("draw_enabled")
                    and len(plan.draws) < MAX_DRAWS_PER_REPLY
                ):
                    from .draw import parse_draw_spec

                    parsed_draw = parse_draw_spec(data)
                    if parsed_draw:
                        plan.draws.append(parsed_draw)
                return ""
            if kind.startswith("表情"):
                if len(sticker_queries) < MAX_STICKERS_PER_REPLY:
                    sticker_queries.append(data)
            elif kind in AFFINITY_NAMES:
                if (
                    allow_notes
                    and cfg.get("affinity")
                    and cfg.get("score_auto")
                    and plan.affinity is None
                ):
                    parsed_aff = parse_affinity_tag(data)
                    if parsed_aff is not None:
                        plan.affinity = parsed_aff
            elif (
                kind in BRANCH_NAMES
                and allow_notes
                and can_fork(cfg)
                and len(plan.branches) < 1
            ):
                parsed_branch = parse_branch_create(data)
                if parsed_branch:
                    plan.branches.append(parsed_branch)
            elif (
                kind in PROPOSAL_NAMES
                and allow_notes
                and cfg["proposal_tags"]
                and 4 <= len(data) <= 160
            ):
                plan.proposal = plan.proposal or data
            elif (
                kind.startswith("记住")
                and allow_notes
                and cfg["memory"]
                and cfg["memory_tags"]
                and len(plan.records) < 3
            ):
                plan.records.append((kind, data[:300]))
            return ""

        plain = clean_output(
            _AT_PLACEHOLDER.sub("", text[:12000]), tag, mentions=cfg["mention"]
        )
        plain = plain.strip()[:limit]
        clips = []
        if (
            sticker_queries
            and cfg["stickers"]
            and time.time() - self.last.get(sid, (0, 0))[1] >= cfg["sticker_cool"]
            and roll(cfg["sticker_chance"])
        ):
            chosen_ids = set()
            for query in sticker_queries:
                if len(clips) >= MAX_STICKERS_PER_REPLY:
                    break
                found = self.pick(sid, query, exclude_ids=chosen_ids)
                if found and found["id"] not in chosen_ids:
                    chosen_ids.add(found["id"])
                    clips.append(found)
        if clips and SKIP_ONLY_RE.fullmatch(plain):
            plain = ""
        elif strip_skip and SKIP_ANY_RE.search(plain):
            if clips:
                plain = SKIP_ANY_RE.sub("", plain).strip()
            else:
                return plan
        if not _AT_PLACEHOLDER.sub("", plain).strip() and not clips:
            return plan
        parts = segment_text(plain, cfg)
        for i, chunk in enumerate(parts):
            seq = segments_for_text(
                (_AT_PLACEHOLDER.sub("", cfg["reply_prefix"]) if i == 0 else "")
                + chunk,
                plan.mentions,
            )
            if seq:
                plan.bundles.append((interval(chunk, cfg) if i else 0, seq))
        if clips:
            plan.sticker_ids = [c["id"] for c in clips]
            plan.sticker_id = clips[0]["id"]
            if not plan.bundles:
                plan.bundles.append((0, []))
            for idx, clip in enumerate(clips):
                img_seg = {
                    "type": "image",
                    "data": {
                        "file": "base64://"
                        + base64.b64encode(clip["body"]).decode("ascii")
                    },
                }
                if idx == 0:
                    plan.bundles[-1][1].append(img_seg)
                else:
                    plan.bundles.append((round(random.uniform(0.6, 1.2), 2), [img_seg]))
        plan.text = _AT_PLACEHOLDER.sub("@群友", "".join(parts))
        for clip in clips:
            plan.text += f"（表情：{clip['name']}）"
        return plan

    def delivered(self, sid, plan):
        if not plan:
            return
        ids = plan.sticker_ids or ([plan.sticker_id] if plan.sticker_id else [])
        if ids:
            recent = list(self.recent.get(sid, ()))
            for cid in ids:
                if cid in recent:
                    recent.remove(cid)
                recent.append(cid)
            self.recent[sid] = recent[-RECENT_STICKER_WINDOW:]
            self.last[sid] = (ids[-1], time.time())
