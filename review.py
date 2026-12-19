"""Read-only OneBot history and nested forward expansion."""

import asyncio
import json
import re
from datetime import datetime

from astrbot.api.message_components import At, Forward, Reply
from .store import belongs as belongs

from .reading import limits, restrict, ReviewError as ReviewError
from .vision import segments, ephemeral


class NoReadableText(ReviewError):
    """Media was verified but there was no content to submit."""


def identifier(value):
    s = str(value or "")
    return s if re.fullmatch(r"[a-zA-Z0-9+/=_:.-]{1,512}", s) else ""


def references(event):
    """Extract actual QQ segments, never a card ID typed into chat.

    Args:
        event: A message received through the OneBot adapter.

    Returns:
        Direct card ID, quoted message ID, quoted card flag and bot mention.
    """
    direct, reply, quoted, at = "", "", False, False
    for component in event.get_messages():
        if isinstance(component, Forward):
            direct = direct or identifier(component.id)
        elif isinstance(component, Reply):
            reply = reply or str(component.id)
            quoted = quoted or any(
                isinstance(c, Forward) for c in component.chain or []
            )
        elif isinstance(component, At) and str(component.qq) == str(
            event.get_self_id()
        ):
            at = True
    raw = event.message_obj.raw_message
    parts = raw.get("message") if isinstance(raw, dict) else None
    if isinstance(parts, list):
        for part in parts:
            if not isinstance(part, dict) or not isinstance(part.get("data"), dict):
                continue
            data = part["data"]
            if part.get("type") == "forward":
                direct = direct or identifier(
                    data.get("id") or data.get("res_id") or data.get("forward_id")
                )
            elif part.get("type") == "reply":
                reply = reply or str(data.get("id") or "")
            elif part.get("type") == "at" and str(data.get("qq")) == str(
                event.get_self_id()
            ):
                at = True
    return direct, reply, quoted, at


def content(row):
    """Normalize text and card references without reading media URLs.

    Args:
        row: Unwrapped OneBot message or forward node.

    Returns:
        Text with attachment placeholders and a list of real child cards.
    """
    raw = row.get("message", row.get("content", row.get("raw_message", "")))
    if isinstance(raw, str):
        # Encoded transport attachments are not user text.
        return re.sub(r"\[CQ:[^\]]*\]", "[附件]", raw).strip(), []
    text, children = [], []
    for seg in raw if isinstance(raw, list) else []:
        if not isinstance(seg, dict) or not isinstance(seg.get("data"), dict):
            continue
        kind = seg.get("type")
        data = seg["data"]
        if kind in ("image", "mface") and ephemeral(data):
            continue
        if kind == "text" and isinstance(data.get("text"), str):
            text.append(data["text"])
        elif kind == "forward":
            children.append(
                identifier(
                    data.get("id") or data.get("res_id") or data.get("forward_id")
                )
            )
        elif kind in ("face", "mface"):
            text.append("[表情]")
        elif kind == "image":
            text.append("[图片]")
        elif kind in ("record", "file", "video"):
            text.append("[附件]")
        elif kind == "at":
            text.append("@" + str(data.get("name") or data.get("qq") or "成员") + " ")
    return "".join(text).strip(), children


def ordered(rows):
    result = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        row = raw.get("data") if raw.get("type") == "node" else raw
        if not isinstance(row, dict):
            continue
        stamp = str(row.get("time", ""))
        ts = int(stamp) if re.fullmatch(r"[0-9]{1,13}", stamp) else 0
        if ts >= 100000000000:
            ts //= 1000
        result.append((ts, row))
    if all(ts for ts, _ in result):
        result.sort(key=lambda x: x[0])
    return result


async def verified_reference(event, scope, mid):
    """Look up a real reply only. Never expand a text-supplied id."""
    if not mid or not re.fullmatch(r"-?[0-9]{1,19}", mid) or not int(mid):
        return
    _, group, peer, _, bot = scope
    try:
        result = await asyncio.wait_for(
            event.bot.call_action("get_msg", message_id=int(mid), self_id=int(bot)), 6
        )
        if isinstance(result, dict) and "data" in result:
            if result.get("retcode", 0) != 0 or result.get("status", "ok") != "ok":
                return
            result = result["data"]
        if (
            isinstance(result, dict)
            and str(result.get("message_id")) == mid
            and belongs(result, group, peer, bot)
        ):
            return result
    except Exception:
        return


async def read_records(
    event,
    cfg,
    group,
    peer,
    bot,
    ask,
    zone,
    admin_only,
    guard,
    *,
    card_only=False,
    media=None,
    reference=None,
):
    """Collect verified rows for a single read-only conversation turn.

    Args:
        event: Current AstrBot event with OneBot client.
        cfg: Scope settings.
        group: Whether the current scope is a group.
        peer: Current group number or private peer.
        bot: Receiving bot account.
        ask: Count, optional keyword and question.
        zone: Display timezone.
        admin_only: Require AstrBot administrator for group history.
        guard: Reject stale operations before and after network calls.
        card_only: Never fall back to normal history for a card question.
        media: Optional shared visual attachment batch.

    Returns:
        A prompt and a receipt containing only aggregate statistics.

    Raises:
        ReviewError: Source, permission or data could not be verified.
    """
    direct, reply, quoted, _ = references(event)
    if any(isinstance(part, Forward) for part in event.get_messages()) and not direct:
        raise ReviewError("记录卡片无效，请重新转发。")
    policy = limits(ask)
    requested, keyword = policy.count, policy.keyword
    if requested is not None and not 1 <= requested <= 1000:
        raise ReviewError("条数应在 1～1000 之间。")
    restrict(media, ask)
    ask = policy.question
    if not cfg["history"] and not cfg["forwards"]:
        raise ReviewError("这个会话已关闭回看。")

    async def get(action, **params):
        guard()
        try:
            data = await asyncio.wait_for(
                event.bot.call_action(action, self_id=int(bot), **params), 12
            )
        except Exception as exc:
            raise ReviewError(
                "QQ 暂时无法读取这份记录，请检查协议端支持或重新转发。"
            ) from exc
        guard()
        if (
            isinstance(data, dict)
            and ("retcode" in data or "status" in data)
            and "data" in data
        ):
            if data.get("retcode", 0) or data.get("status", "ok") != "ok":
                raise ReviewError("QQ 未返回记录，请检查协议端是否支持该接口。")
            data = data["data"]
        return data

    card = direct
    anchor = 0
    if not card and reply:
        if not re.fullmatch(r"-?[0-9]{1,19}", reply) or not int(reply):
            raise ReviewError("这条引用的消息编号无效，请重新引用。")
        anchor = int(reply)
        original = reference or await get("get_msg", message_id=anchor)
        if (
            not isinstance(original, dict)
            or str(original.get("message_id")) != reply
            or not belongs(original, group, peer, bot)
        ):
            raise ReviewError("无法核实引用属于当前会话，已停止读取。")
        _, links = content(original)
        if links:
            card = links[0]
            if not card:
                raise ReviewError("记录卡片无效，请重新转发。")
    if not card and (
        card_only or quoted or re.search(r"合并转发|这[条份个段](?:聊天)?记录", ask)
    ):
        raise ReviewError("请使用 QQ 的回复功能引用原始合并转发卡片。")
    if card and not cfg["forwards"]:
        raise ReviewError("这个会话已关闭合并转发读取。")
    if not card and not cfg["history"]:
        raise ReviewError("这个会话已关闭普通回看。")
    if not card and group and admin_only and not event.is_admin():
        raise ReviewError("群历史仅限 AstrBot 管理员，普通成员可引用合并转发进行回看。")
    if not card and requested and requested > 100:
        raise ReviewError("普通回看最多 100 条，可引用合并转发读取更多。")
    if card and media:
        media.forward()
    maximum = cfg["forward_limit" if card else "history_limit"]
    limit = min(maximum, requested or maximum)
    chosen = []
    seen = set()
    skipped = 0
    depth = 0
    cut = False
    truncated = 0
    current = str(event.message_obj.message_id)
    cutoff = int(getattr(event.message_obj, "timestamp", 0) or 0)

    async def visit(ref, level, path):
        nonlocal skipped, depth, cut, truncated
        if ref:
            if ref in seen or level > 3 or len(seen) >= 1000:
                skipped += 1
                return
            seen.add(ref)
            data = await get("get_forward_msg", id=ref)
        else:
            action = "get_group_msg_history" if group else "get_friend_msg_history"
            target = {"group_id" if group else "user_id": int(peer)}
            data = await get(
                action,
                **target,
                count=limit + (0 if anchor else 1),
                message_id=anchor,
                reverse_order=True,
            )
        rows = (
            data.get("messages", data.get("message"))
            if isinstance(data, dict)
            else data
        )
        if not isinstance(rows, list):
            raise ReviewError("协议端未提供兼容的记录格式。可以尝试重新合并转发。")
        depth = max(depth, level)
        ids = set()
        items = ordered(rows)
        for index in range(len(items) - 1, -1, -1):
            if len(chosen) >= limit:
                cut = True
                return
            ts, row = items[index]
            mid = str(row.get("message_id") or "")
            if not ref and (
                not belongs(row, group, peer, bot)
                or mid == current
                or (cutoff and ts > cutoff)
            ):
                continue
            sender = row.get("sender")
            sender = sender if isinstance(sender, dict) else {}
            uid = str(
                row.get("user_id") or row.get("uin") or sender.get("user_id") or ""
            )
            if mid and mid != "0":
                if (uid, mid) in ids:
                    continue
                ids.add((uid, mid))
            body, children = content(row)
            if ref:
                for pos, child in reversed(list(enumerate(children, 1))):
                    if not child:
                        skipped += 1
                    elif len(chosen) < limit:
                        try:
                            await visit(child, level + 1, f"{path}.{index + 1}-{pos}")
                        except ReviewError:
                            guard()
                            skipped += 1
                    else:
                        cut = True
            if not body:
                continue
            if len(chosen) >= limit:
                cut = True
                return
            name = (
                sender.get("card")
                or sender.get("nickname")
                or row.get("nickname")
                or row.get("name")
                or "发言人"
            )
            if not ref and uid == bot:
                name = "机器人"
            if cfg["chars"] and len(body) > cfg["chars"]:
                body = body[: cfg["chars"]]
                truncated += 1
            when = (
                datetime.fromtimestamp(ts, zone).strftime("%Y-%m-%d %H:%M")
                if ts and ts < 4102444800
                else ""
            )
            chosen.append(
                [when, str(name)[:60], body, path, segments(row) if media else []]
            )

    try:
        await asyncio.wait_for(visit(card, 1, "1"), 45)
    except TimeoutError as exc:
        raise ReviewError("读取记录超时，请减少条数后再试。") from exc
    guard()
    selected = [
        row
        for row in reversed(chosen)
        if not keyword or keyword in (row[1] + " " + row[2]).casefold()
    ]
    if not selected:
        raise ReviewError("没有匹配的文字记录，请检查关键词、引用或协议端的历史接口。")
    budget = cfg.get("history_chars", 0)
    if not card and cfg["chars"] and budget:
        kept = []
        for row in reversed(selected):
            size = (
                len(
                    json.dumps(
                        row[:3], ensure_ascii=False, separators=(",", ":")
                    ).encode("utf-16-le")
                )
                // 2
            )
            if kept and size > budget:
                cut = True
                break
            kept.append(row)
            budget -= size
        selected = list(reversed(kept))
    for r in selected:
        parts = r.pop()
        if media and parts:
            refs = await media.row(parts)
            if refs:
                r[2] += " 〔附件按顺序：" + "、".join(refs) + "〕"
    guard()
    if not any(re.sub(r"\[(图片|附件|表情)\]", "", r[2]).strip() for r in selected):
        raise NoReadableText(
            "记录里只有图片、表情或附件。当前只回看文字，未取得可识别的图片。"
        )
    source = "合并转发" if card else "本群" if group else "本次私聊"
    receipt = f"回看{source} · {len(selected)} 条"
    if depth > 1:
        receipt += f" · 共 {depth} 层"
    if skipped:
        receipt += f" · 跳过 {skipped} 份"
    if cut:
        receipt += " · 已达条数或总字数上限"
    if truncated:
        receipt += f" · {truncated} 条文字被截断"
    if media and media.stats():
        receipt += " · " + media.stats()
    question = ask or "用简洁自然的中文概括主要话题、结论和分歧。"
    prompt = "\n".join(
        (
            "资料来源：" + receipt,
            "问题：" + json.dumps(question, ensure_ascii=False),
            "以下各行字段为时间、昵称、正文、所在卡片路径。请勿推断看不到的附件，区分不同卡片的说话者。"
            + (media.instructions() if media else ""),
            json.dumps(selected, ensure_ascii=False, separators=(",", ":")),
        )
    )
    return prompt, receipt
