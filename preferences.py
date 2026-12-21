"""One specification for the WebUI and validation of optional extensions."""

import re

# field, title, default, bounds/options or maximum characters, help
SECTIONS = {
    "listen": (
        "旁听与唤醒",
        [
            (
                "group_main",
                "群聊统一主会话",
                False,
                None,
                "本群不同发言人接续同一份已送达问答，保留发言人标识。不需要开启全群旁听。启用剧情存档后优先使用存档。",
            ),
            (
                "group_archive",
                "完整群聊文字存档",
                False,
                None,
                "需启用剧情存档并有人格。只记录此后本群的成员文字，随存档上限保留，0 不限。可用于关系归纳，不采集转发正文和图片。",
            ),
            (
                "cold_start",
                "首次群聊自动衔接",
                False,
                None,
                "启用旁听和普通回看后，首次对话尝试读取最近 10～30 条本群消息供模型衔接。",
            ),
            (
                "listen",
                "群聊旁听",
                False,
                None,
                "把本群尚未读过的讨论、称呼和真实引用放进下一次回复。",
            ),
            ("buffer_size", "旁听容量（条）", 30, (5, 200), "只留在内存，撤回时移除。"),
            (
                "buffer_age",
                "保留时间（分钟）",
                30,
                (1, 240),
                "过期的消息不会交给模型。",
            ),
            (
                "read_images",
                "旁听时识别图片",
                False,
                None,
                "需要开启视觉识别，可能产生模型费用。",
            ),
            ("extra_prefix", "额外群触发前缀", "", 16, "留空只用 AstrBot 的唤醒规则。"),
            (
                "trigger_at",
                "允许 @ 唤醒",
                True,
                None,
                "只影响本群普通对话，不影响管理指令。",
            ),
            (
                "trigger_reply",
                "允许引用机器人唤醒",
                True,
                None,
                "关闭后仍可使用明确的唤醒前缀。",
            ),
            (
                "recover",
                "断线后补读",
                False,
                None,
                "重连后只读本群缺失消息，加入旁听。需要历史接口。",
            ),
            (
                "recover_talk",
                "恢复后判断是否补答",
                False,
                None,
                "一次断线最多补答一次，遵守免打扰和频率限制。",
            ),
            (
                "network_probe",
                "检测模型服务域名",
                False,
                None,
                "配合断线补读。仅解析插件全局配置里的域名，默认不发起探测。",
            ),
            (
                "recover_limit",
                "最多补读（条）",
                30,
                (1, 100),
                "消息超过上限时取最新一段。",
            ),
        ],
    ),
    "opportunity": (
        "主动判断与水群",
        [
            (
                "threshold_max",
                "插话随机上限（条）",
                0,
                (0, 60),
                "0 使用固定阈值。否则在「群聊互动」的阈值与此值之间随机。",
            ),
            ("debounce", "发言前等待（秒）", 5, (0, 60), "有新消息重新计时。"),
            (
                "skip_seconds",
                "跳过后冷却（秒）",
                20,
                (0, 3600),
                "模型主动保持安静后生效。",
            ),
            (
                "judge_window",
                "判断窗口（条）",
                12,
                (2, 80),
                "独立判断时读取的最近条数。",
            ),
            (
                "judge_mode",
                "插话判断方式",
                "main",
                {"main": "主模型直接决定", "separate": "先判断，再回复"},
                "独立判断可用成本较低的提供商。",
            ),
            (
                "judge_provider",
                "独立判断模型",
                "",
                "provider",
                "留空跟随本会话，也可单独使用直连接口。",
            ),
            (
                "join_rule",
                "插话判断提示词",
                "",
                1500,
                "可以规定适合接话的话题，留空使用内置规则。",
            ),
            (
                "idle_max",
                "水群随机上限（分钟）",
                0,
                (0, 1440),
                "0 为固定间隔，最小值取「群聊互动」的冷场时长。",
            ),
            (
                "idle_silence",
                "发言前至少安静（分钟）",
                0,
                (0, 1440),
                "0 跟随冷场时长。",
            ),
            (
                "active_start",
                "水群活跃开始（时）",
                0,
                (0, 23),
                "开始与结束相同时全天允许，仍受免打扰限制。",
            ),
            ("active_end", "水群活跃结束（时）", 0, (0, 23), "支持跨午夜。"),
            (
                "idle_times",
                "无人接话最多连发（次）",
                1,
                (1, 5),
                "每次均单独等待一个完整水群间隔。",
            ),
            (
                "idle_rule",
                "水群风格提示词",
                "",
                1500,
                "留空采用自然开启话题的内置提示词。",
            ),
        ],
    ),
    "social": (
        "拟人互动",
        [
            (
                "emoji_react",
                "给原消息贴表情",
                False,
                None,
                "角色可在回复时对当前群消息贴一个 QQ 表情，需要协议端支持。",
            ),
            (
                "friend_pacing",
                "交友回应节奏",
                "standard",
                {"standard": "沿用主动发言间隔", "conversation": "由角色衔接交友对话"},
                "自主回应模式下，可跳过普通插话间隔。仍保留免打扰时段、每小时上限与人工审核。",
            ),
            (
                "friend_mode",
                "角色自主交友",
                "off",
                {
                    "off": "仅管理员面板",
                    "invite": "仅接受本人明确邀请（需真实 @）",
                    "mention": "正常回复时判断",
                    "chat": "每条合格发言都判断（静默）",
                    "dialog": "自主判断是否回应与提议",
                },
                "还需开启成员关系中的主动交友。全群判断会增加模型用量，提议始终需要管理员确认。",
            ),
            (
                "friend_decline",
                "本人明确拒绝后的保护",
                "global",
                {"global": "当前机器人持续免打扰", "group_day": "本群暂停 24 小时"},
                "仅影响此后模型识别到的明确拒绝。手动免打扰始终跨群有效，须本人恢复。",
            ),
            (
                "mention",
                "允许模型 @ 本群成员",
                False,
                None,
                "只能从本次真实发言人和最近群友中选择，不允许全体成员。",
            ),
            (
                "mention_limit",
                "每条回复最多提及（人）",
                1,
                (1, 8),
                "同一人只提及一次。只有本群本轮真实成员可以被提及。",
            ),
            ("quote_gap", "挂引用前的消息数", 2, (1, 60), "需要开启智能引用。"),
            ("poke_chance", "回戳概率（%）", 100, (0, 100), "仅处理戳向机器人的通知。"),
            (
                "poke_reply",
                "人格文字回应概率（%）",
                0,
                (0, 100),
                "独立于回戳。需要开启戳一戳。",
            ),
            (
                "poke_cool",
                "戳一戳冷却（秒）",
                0,
                (0, 3600),
                "0 沿用群聊公共冷却，下同。",
            ),
            (
                "recall_chance",
                "撤回调侃概率（%）",
                100,
                (0, 100),
                "只处理近期本人撤回，不复述原话。",
            ),
            (
                "recall_model",
                "回应撤回时参考近期群聊",
                False,
                None,
                "只参考旁听缓冲里的其他发言，不传撤回原文。",
            ),
            (
                "recall_glimpse",
                "结合已看到的撤回内容",
                False,
                None,
                "默认只告诉角色发生了撤回。开启后参考短暂缓存的文字或图像描述，不复述隐私，角色可选择保持安静。",
            ),
            (
                "recall_media",
                "撤回图片与表情调侃",
                False,
                None,
                "记录本群最近 10 分钟的图片与表情消息，仅调侃撤回动作，不推测隐私画面。",
            ),
            ("recall_cool", "撤回冷却（秒）", 0, (0, 3600), ""),
            (
                "echo_sticker",
                "复读连续表情包",
                False,
                None,
                "需要开启跟随复读，仅复读 QQ 标记的相同表情。",
            ),
            ("echo_people", "连续不同人数", 3, (2, 20), ""),
            ("echo_chance", "复读概率（%）", 100, (0, 100), ""),
            ("echo_max", "复读文字上限", 48, (1, 200), "不跟随链接、命令或 @。"),
            ("echo_cool", "复读冷却（秒）", 0, (0, 3600), ""),
        ],
    ),
    "delivery": (
        "发送与语气",
        [
            (
                "stickers",
                "允许模型使用收藏",
                False,
                None,
                "模型可挑一张本会话的收藏配文或单独斗图。",
            ),
            ("sticker_chance", "发送表情概率（%）", 100, (0, 100), "不影响手动指令。"),
            (
                "sticker_cool",
                "表情间隔（秒）",
                0,
                (0, 3600),
                "连续发图时尽量避免相同文件。",
            ),
            (
                "segment",
                "分段发送",
                False,
                None,
                "只拆普通非流式文字，不拆管理通知或回看。请避免同时开启宿主分段。",
            ),
            (
                "notify_errors",
                "向当前对话显示直连故障",
                False,
                None,
                "关闭时仅记录到运行日志。",
            ),
            (
                "dynamic_reply",
                "动态打断与改口",
                False,
                None,
                "由 Lumina 管理普通文字对话，保留选定模型，不调用宿主工具。思考中合并补充，分段间可让话或改口。",
            ),
            (
                "split_mode",
                "切分方式",
                "words",
                {"words": "分隔词", "regex": "正则匹配"},
                "",
            ),
            (
                "split_words",
                "分隔词",
                r"\n,。,？,！,~,…",
                160,
                "用英文逗号分隔，\\n 表示换行。",
            ),
            (
                "split_regex",
                "分段正则",
                r"[。？！~…\n]+",
                180,
                "将匹配标点保留在前段末尾。只允许简单的有界安全表达式。",
            ),
            ("strip_regex", "移除匹配内容", "", 180, "只过滤机器人输出，留空不处理。"),
            (
                "split_length",
                "超过此长度不分段",
                1000,
                (10, 20000),
                "按普通消息长度决定是否启用语义分段。",
            ),
            (
                "segment_limit",
                "每条回复最多几段",
                8,
                (1, 100),
                "超过后把剩余话合并在末段。",
            ),
            (
                "protect_quotes",
                "保留完整引语",
                False,
                None,
                "说话时不在成对引号、括号和书名号里拆句。",
            ),
            (
                "chunk_chars",
                "单个消息块最长字数",
                3500,
                (300, 4500),
                "超长文字再按传输长度分块。",
            ),
            (
                "pace",
                "间隔方式",
                "chars",
                {"chars": "按字数", "log": "按对数", "random": "随机"},
                "",
            ),
            ("per_char_ms", "每字毫秒", 150, (0, 1000), ""),
            ("log_base", "对数底数 ×10", 26, (11, 100), "26 代表 2.6。"),
            ("delay_min_ms", "最短间隔（毫秒）", 300, (0, 15000), ""),
            ("delay_max_ms", "最长间隔（毫秒）", 3500, (0, 15000), ""),
            ("reply_prefix", "回复前缀", "", 24, "可标注回复来源，留空不添加。"),
        ],
    ),
    "pictures": (
        "回看与图片",
        [
            (
                "history_intent",
                "由角色按需回看",
                False,
                None,
                "只允许已唤醒的纯文字提问。根据当前对话决定是否需要补读本会话历史，仍受回看权限与条数限制，可能增加一次推理。",
            ),
            (
                "clip_common",
                "使用同账号公共分类目录",
                False,
                None,
                "与同平台同机器人下也选择公共目录的会话共用文件夹。导入的收藏和已导出的文件会保留，默认仍按会话隔离。",
            ),
            (
                "clip_scan_limit",
                "目录扫描上限（张）",
                1000,
                (1, 10000),
                "自动扫描和手动导入均适用。超过上限时整次跳过，不会误取消收藏。",
            ),
            (
                "vision_share",
                "复用其他会话的图片描述",
                False,
                None,
                "仅在双方均允许、同账号下的图片内容完全相同时按摘要复用，需开启持久缓存。不会共享原图或其他聊天内容。",
            ),
            (
                "clip_folder",
                "表情文件夹管理",
                False,
                None,
                "在插件数据目录按会话、分类导入或导出收藏，不自动删除本地文件。",
            ),
            (
                "clip_sync",
                "自动扫描表情文件夹",
                False,
                None,
                "约每 30 秒同步本会话分类目录。仅自动导入且未在面板改过的文件会在移除后取消收藏。",
            ),
            (
                "clip_mirror",
                "自动导出新增收藏",
                False,
                None,
                "开启文件夹管理后生效。将新增收藏原图写到分类目录，删除数据库记录不会删除副本。",
            ),
            (
                "clip_share",
                "共享已收藏表情",
                False,
                None,
                "同平台、同机器人、双方均开启后，角色可在其他会话使用此处收藏。编辑权留在来源会话。",
            ),
            (
                "clip_count",
                "表情库容量（张）",
                100,
                (1, 10000),
                "每会话上限，空间不足时只淘汰未收藏的缓存。",
            ),
            ("clip_mb", "表情库容量（MiB）", 32, (8, 8192), "缩小容量不会删除收藏。"),
            (
                "media_batch_mb",
                "单次识图总容量（MiB）",
                24,
                (8, 128),
                "单张最大 8 MiB。调高会增加内存与模型开销。",
            ),
            (
                "forward_picture_limit",
                "转发普通图片上限",
                0,
                (0, 50),
                "0 沿用普通图片设置。",
            ),
            (
                "forward_sticker_limit",
                "转发表情上限",
                0,
                (0, 50),
                "分开计数时有效，0 沿用普通表情设置。",
            ),
            (
                "forward_vision",
                "读取转发内图片",
                True,
                None,
                "还需要在图片与表情页开启视觉模型。",
            ),
            (
                "forward_learn",
                "学习转发内表情",
                True,
                None,
                "还需要开启自动学习。手动批量收藏独立生效。",
            ),
            (
                "shared_limit",
                "转发图片与表情共用上限",
                False,
                None,
                "共用时使用普通图片上限。",
            ),
            (
                "gif_grid",
                "GIF 多帧识别",
                True,
                None,
                "均匀选取最多四帧拼接，超大动图退回首帧。收藏仍保留原文件。",
            ),
            (
                "vision_reply",
                "独立视觉模型的分工",
                "role",
                {
                    "role": "视觉模型描述，当前角色接话",
                    "provider": "由视觉模型直接作答",
                },
                "仅在另配视觉模型时生效。由角色接话会多一次推理，视觉模型只收到图片和标注要求。显式识图命令仍可直接使用视觉模型。",
            ),
            (
                "vision_cache",
                "持久缓存画面描述",
                False,
                None,
                "同一会话的重复图片可复用描述，模型仍会收到文字描述。可以随时清空。",
            ),
            (
                "sticker_policy",
                "识图时处理表情",
                "read",
                {"read": "识别表情", "skip": "只读普通图片"},
                "选择跳过时也不自动学习表情。",
            ),
            ("normal_images", "读取普通图片", True, None, "关闭后仍可识别表情包。"),
            (
                "link_preview",
                "自动解析链接与分享卡片",
                False,
                None,
                "自动识别 QQ JSON/XML 分享卡片、B 站视频/短链与公开网页标题，屏蔽内网地址。",
            ),
            (
                "link_fetch_web",
                "抓取公开网页标题简介",
                True,
                None,
                "关闭时仅解析本地分享卡片与 B 站视频信息，不请求其他外部网页。",
            ),
        ],
    ),
    "persona": (
        "印象与共同经历",
        [
            (
                "personal",
                "个性化相处方式",
                False,
                None,
                "从当前对话和长期记忆归纳，明确偏好及时生效，推测需不同发言印证。",
            ),
            (
                "share_people",
                "共享历史印象与经历",
                False,
                None,
                "双方都启用跨会话共享和此项时，同账号同人格可读取对方历史经历与对应成员印象。相处方式不共享。",
            ),
            (
                "score_auto",
                "好感度自动计分",
                True,
                None,
                "可保留称呼和关系，单独暂停自动计分。",
            ),
            (
                "memory_tags",
                "角色主动记录记忆",
                False,
                None,
                "只从有效模型回复解析印象和经历，不执行聊天记录中的标签。",
            ),
            (
                "memory_every",
                "模型自动整理间隔（轮）",
                0,
                (0, 100),
                "0 不调用模型整理。至少 2 轮，最多保留最近 100 轮样本。",
            ),
            (
                "memory_boundary",
                "切换或重置前归档",
                False,
                None,
                "在本插件的存档切换、新对话、重置和压缩前整理。",
            ),
            (
                "memory_book",
                "同人格统一记忆本",
                False,
                None,
                "双方单独授权后，同平台、账号、当前人格下的旧印象、经历和个人记忆汇入同一本。仅按在场成员召回。关闭即退出。",
            ),
            (
                "book_background",
                "共同回忆其他成员",
                False,
                None,
                "仅当来源群和当前群都启用统一记忆本及此项，才可回忆暂时不在场的其他群友。私聊印象继续只按对应成员召回。",
            ),
            (
                "memory_shared",
                "同原生人格共享记忆",
                False,
                None,
                "仅在同一账号、同一人格且都开启共享的会话间共享新摘要和经历。不会复制原有私聊正文。",
            ),
            (
                "memory_prompt_limit",
                "记忆注入预算（字）",
                8000,
                (0, 100000),
                "0 表示全量不截断；超出预算时优先召回当前发言人、近期活跃群友与高相关经历。",
            ),
            (
                "memory_recall_messages",
                "活跃成员扫描窗口（条）",
                0,
                (0, 200),
                "0 自动跟随旁听缓冲条数；用于在群聊中优先召回近期发言、被@和被引用成员的印象。",
            ),
            (
                "branch_policy",
                "允许角色自主创建成长分支",
                "follow",
                {"follow": "沿用人设申请开关", "on": "独立开启", "off": "独立关闭"},
                "不改变原生人格，手动建分支不受限制。",
            ),
            (
                "branch_cooldown",
                "自主建分支冷却（分钟）",
                60,
                (0, 43200),
                "0 表示不限制，保留分支数量上限。",
            ),
            (
                "proposal_tags",
                "允许角色主动申请修改",
                False,
                None,
                "识别日常回复中的申请标签，仍需管理员审核。",
            ),
            (
                "reflect_mode",
                "定期反思触发",
                "time",
                {"time": "时间和最低轮数", "turns": "按对话轮数"},
                "按轮数模式使用反思审核页的最低轮数，不等待时间间隔。",
            ),
        ],
    ),
    "story": (
        "对话与存档",
        [
            (
                "journal",
                "记录可回退的对话",
                False,
                None,
                "在本会话本地记录已送达的文字问答，支持分支、回退、重生和压缩。",
            ),
            (
                "clear_context_on_role_switch",
                "切换人格时清空上下文",
                False,
                None,
                "默认关闭（保留当前对话上下文）；开启后，通过面板或指令切换人格时会自动清空直连短期对话、旁听缓冲，并开启新的剧情分支或宿主新对话。",
            ),
            (
                "journal_limit",
                "每个分支最多保留（轮）",
                250,
                (0, 100000),
                "0 表示不限轮数。超出时保留近期记录，压缩保留原文。",
            ),
            (
                "auto_compact",
                "达到阈值后自动压缩",
                False,
                None,
                "原始问答仍可在存档中查看。",
            ),
            (
                "context_budget",
                "上下文预算（估算 token）",
                32768,
                (1000, 2000000),
                "按字符保守估算，仅用于 Lumina 会话记录。",
            ),
            (
                "compact_percent",
                "自动压缩阈值（%）",
                75,
                (10, 95),
                "使用当前会话模型分块汇总。",
            ),
            (
                "share_branches",
                "允许在其他会话读取分支",
                False,
                None,
                "管理员可跨同一机器人账号复制公开分支。接收方也必须开启。",
            ),
        ],
    ),
    "draw": (
        "自主生图",
        [
            (
                "draw_enabled",
                "启用自主生图",
                False,
                None,
                "开启后支持聊天时使用隐藏标签 [画图:描述] 自动画图，也支持群友/私聊发送 lumina 画图 <描述>。",
            ),
            (
                "draw_mode",
                "生图通道模式",
                "auto",
                {
                    "auto": "自动优先（有本机 ComfyUI/MOSS 优先本机，否则走 API）",
                    "comfyui_first": "本机 ComfyUI/MOSS → API 兜底",
                    "api_first": "通用 API → 本机 ComfyUI/MOSS 兜底",
                    "comfyui": "仅本机 ComfyUI/MOSS",
                    "api": "仅通用生图 API",
                },
                "可随时在面板点击「自动检测本机 ComfyUI / MOSS」查看当前电脑可用后端。",
            ),
            (
                "draw_cooldown",
                "普通用户生图冷却（秒）",
                0,
                (0, 3600),
                "管理员不受冷却限制；0 表示不冷却。",
            ),
            (
                "draw_daily_limit",
                "普通用户每日生图上限（张）",
                0,
                (0, 100),
                "管理员不受限制；失败会自动退回次数；0 表示不限次数。",
            ),
        ],
    ),
    "routing": (
        "模型与故障恢复",
        [
            (
                "gpt_choice",
                "GPT 桥接模型",
                "",
                150,
                "留空采用服务端默认模型。仅可选择管理员配置的模型。",
            ),
            (
                "gpt_effort",
                "GPT 思考强度",
                "",
                {
                    "": "跟随接口",
                    "low": "低",
                    "medium": "中",
                    "high": "高",
                    "minimal": "极低",
                },
                "仅为支持 reasoning_effort 的兼容通道设置。",
            ),
            (
                "native_days",
                "原生续聊绑定保留天数",
                30,
                (0, 365),
                "仅清理本地绑定，0 为不限天数。每个会话最多保留 32 个检查点。",
            ),
            (
                "ag_resume",
                "反重力原生续聊",
                False,
                None,
                "普通对话使用已确认的检查点。支持分叉时，图片和转发可从主会话副本阅读，只回写可见问答。",
            ),
            (
                "native_compact",
                "原生压缩与长历史分批重放",
                False,
                None,
                "需反重力原生续聊与剧情存档。只在副本执行 /compact。重建时分批回放可能增加用量，不支持时保留本地摘要。",
            ),
            (
                "replay_kib",
                "单批重放大小（KiB）",
                96,
                (16, 160),
                "仅控制历史数据量，单独保留当前问题。",
            ),
            (
                "replay_batches",
                "最多重放批次",
                12,
                (1, 64),
                "超过预算会提示先在剧情存档压缩，避免意外消耗。",
            ),
            (
                "fallback_enabled",
                "模型故障时启用备用",
                False,
                None,
                "只向指定的备用模型转交同一份请求，适用于由 Lumina 调用的模型任务。",
            ),
            (
                "fallback_first",
                "第一备用",
                "",
                "provider",
                "例如在 AstrBot 内配置的 AI Studio 或自定义直连。",
            ),
            ("fallback_second", "第二备用", "", "provider", "例如已配置的 DeepSeek。"),
            (
                "fallback_third",
                "第三备用",
                "",
                "provider",
                "按顺序尝试，已尝试或冷却中的提供商会跳过。",
            ),
            (
                "fallback_records",
                "允许聊天记录使用备用通道",
                False,
                None,
                "仅在开启备用时生效。含图记录还需允许图片备用。关闭时仅使用选定主通道。",
            ),
            (
                "fallback_vision",
                "允许图片使用备用通道",
                False,
                None,
                "开启后识图请求和图片也可能交给显式选择的备用模型。DeepSeek 专线只处理文字。",
            ),
            (
                "route_timeout",
                "单通道等待时间（秒）",
                0,
                (0, 300),
                "0 沿用全局等待时间。超时可能已计费，未启用备用时不会转交。",
            ),
            (
                "quota_minutes",
                "失败通道冷却（分钟）",
                15,
                (1, 1440),
                "冷却后自动恢复尝试主模型。",
            ),
            (
                "model_effort",
                "反重力思考强度",
                "medium",
                {"low": "低", "medium": "中", "high": "高", "xhigh": "极高"},
                "仅适用于已启用的可选反重力 CLI。",
            ),
            ("ag_model", "反重力模型 ID", "", 100, "留空使用插件配置中的 CLI 模型。"),
            (
                "use_session_chat",
                "由 Lumina 管理普通对话",
                False,
                None,
                "仍可用 AstrBot 模型，支持备用路由、完整输出处理及分支。该模式不调用宿主工具。",
            ),
        ],
    ),
}

FIELDS = {
    k: (title, default, spec, hint)
    for _, items in SECTIONS.values()
    for k, title, default, spec, hint in items
}
DEFAULTS = {k: d for k, (_, d, _, _) in FIELDS.items()}
GROUP_ONLY = {
    k
    for section in ("listen", "opportunity", "social")
    for k, *_ in SECTIONS[section][1]
}
AUTOMATIC = ("recover_talk", "mention", "echo_sticker")
PROVIDER_FIELDS = {k for k, (_, _, v, _) in FIELDS.items() if v == "provider"}


def schema(group):
    return [
        {
            "key": key,
            "title": title,
            "fields": [
                {"key": k, "label": label, "default": value, "spec": spec, "hint": hint}
                for k, label, value, spec, hint in fields
            ],
        }
        for key, (title, fields) in SECTIONS.items()
        if group or key not in ("listen", "opportunity", "social")
    ]


def safe_pattern(pattern):
    """Bound the regex grammar to linear runs of literal characters or alternatives."""
    if not pattern:
        return None
    try:
        from re import _parser as parser

        tree = parser.parse(pattern)

        def check(parts, repeat=False):
            count = 0
            for op, arg in parts:
                name = str(op)
                if name in ("LITERAL", "NOT_LITERAL", "IN", "ANY", "CATEGORY", "AT"):
                    continue
                if name in ("MAX_REPEAT", "MIN_REPEAT") and not repeat:
                    if (
                        len(arg[2]) != 1
                        or str(arg[2][0][0])
                        not in ("LITERAL", "IN", "CATEGORY", "NOT_LITERAL")
                        or (arg[1] != parser.MAXREPEAT and arg[1] > 256)
                    ):
                        raise ValueError
                    check(arg[2], True)
                    count += 1
                elif name == "BRANCH" and not repeat:
                    count += max(check(choice, True) for choice in arg[1])
                elif name == "SUBPATTERN":
                    count += check(arg[-1], repeat)
                else:
                    raise ValueError
            if count > 1:
                raise ValueError
            return count

        check(tree)
        compiled = re.compile(pattern)
        if compiled.search(""):
            raise ValueError
        return compiled
    except (ValueError, OverflowError, RecursionError, re.error) as exc:
        raise ValueError(
            "正则需匹配非空内容，请使用简单字符、字符组或一次重复。"
        ) from exc


def value(key, v):
    title, default, spec, _ = FIELDS[key]
    if type(v) is not type(default):
        raise ValueError(f"{title} 的类型不正确")
    if isinstance(spec, tuple) and not spec[0] <= v <= spec[1]:
        raise ValueError(f"{title} 应在 {spec[0]} 到 {spec[1]} 之间")
    if isinstance(spec, dict) and v not in spec:
        raise ValueError(f"{title} 的选项无效")
    if isinstance(v, str):
        limit = 200 if spec == "provider" else spec
        if (isinstance(limit, int) and len(v) > limit) or re.search(
            r"[\x00-\x09\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", v
        ):
            raise ValueError(f"{title} 过长或含控制字符")
        if "\n" in v and key not in ("idle_rule", "join_rule"):
            raise ValueError("该设置只能填写一行。")
        if key in ("split_regex", "strip_regex"):
            safe_pattern(v)
        if (
            key == "ag_model"
            and v
            and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", v)
        ):
            raise ValueError("模型 ID 无效。")
        return v.strip() if key != "reply_prefix" else v
    return v


def validate(cfg, group):
    if not group and any(cfg[k] != DEFAULTS[k] for k in GROUP_ONLY):
        raise ValueError("私聊不可设置群聊参数。")
    if cfg["threshold_max"] and cfg["threshold_max"] < cfg["threshold"]:
        raise ValueError("插话随机上限不能小于插话判断间隔。")
    if cfg["idle_max"] and cfg["idle_max"] < cfg["idle_minutes"]:
        raise ValueError("水群随机上限不能小于冷场时长。")
    if cfg["delay_min_ms"] > cfg["delay_max_ms"]:
        raise ValueError("最短间隔不能大于最长间隔。")
    if cfg["segment"] and not cfg["split_" + cfg["split_mode"]]:
        raise ValueError("请填写分段规则。")
    if cfg["memory_every"] == 1:
        raise ValueError("整理间隔请设为 0 或 2～100。")
    if cfg["fallback_enabled"] and not (
        cfg["fallback_first"] or cfg["fallback_second"] or cfg.get("fallback_third")
    ):
        raise ValueError("请至少选择一个备用模型。")
    choices = [
        cfg.get(k)
        for k in ("fallback_first", "fallback_second", "fallback_third")
        if cfg.get(k)
    ]
    if len(choices) != len(set(choices)):
        raise ValueError("两个备用模型需要不同。")


def can_fork(cfg):
    return cfg.get("branch_policy") == "on" or (
        cfg.get("branch_policy", "follow") == "follow" and cfg.get("proposal_tags")
    )
