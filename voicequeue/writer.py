"""Learn the author's voice from their own posts and write drafts in it."""
from __future__ import annotations

import difflib
import json
import random
import re
import unicodedata
from typing import Any

from . import llm
from .config import Secrets, Settings
from .store import Store

KINDS = {"short": "短帖", "long": "长帖", "reply": "回复", "quote": "引用"}
LINK = re.compile(r"https?://\S+")
# Phrases that make a post read like a content farm. Extend in settings.banned.
CLICHE = re.compile(r"(值得注意的是|总而言之|综上所述|让我们一起|不得不说|干货|划重点|建议收藏|"
                    r"一文读懂|颠覆|炸裂|震惊|赋能|抓手|闭环|In conclusion|game[- ]changer|delve)", re.I)


# ---------- length, the way X counts it ----------
def weighted_len(text: str) -> int:
    """X counts CJK and most non-Latin characters as 2, URLs as 23."""
    text = LINK.sub("x" * 23, text)
    n = 0
    for ch in text:
        o = ord(ch)
        light = (o <= 0x10FF or 0x2000 <= o <= 0x200D or 0x2010 <= o <= 0x201F or 0x2032 <= o <= 0x2037)
        n += 1 if light else 2
    return n


def limit_for(kind: str, settings: Settings) -> int:
    if kind == "long" and settings.premium:
        return 25_000
    return 280


# ---------- voice samples ----------
def parse_archive(raw: str) -> list[str]:
    """Accepts X's data-export tweets.js, a JSON list, or plain text (blank-line separated)."""
    raw = raw.strip().lstrip("﻿")
    if raw.startswith("window.YTD"):
        raw = raw[raw.index("=") + 1:].strip()
    texts: list[str] = []
    if raw.startswith("["):
        for item in json.loads(raw):
            t = item.get("tweet", item) if isinstance(item, dict) else {"full_text": str(item)}
            text = t.get("full_text") or t.get("text") or ""
            if text.startswith("RT @"):
                continue
            texts.append(text)
    else:
        texts = re.split(r"\n\s*\n", raw)
    out = []
    for t in texts:
        t = LINK.sub("", t)
        t = re.sub(r"^(@\w+\s+)+", "", t).strip()   # drop leading @mentions of replies
        if len(t) >= 4:
            out.append(t)
    return out


def voice_examples(store: Store, k: int = 14) -> tuple[list[str], list[tuple[str, str]]]:
    """Good examples (own posts + drafts the author approved) and bad ones with the reason."""
    good = [s["text"] for s in store.samples("archive", "paste", "approved")]
    rng = random.Random()
    # favour recently approved drafts: they are the freshest signal of taste
    approved = [s["text"] for s in store.samples("approved")][:k // 2]
    rest = [t for t in good if t not in approved]
    picked = approved + rng.sample(rest, min(len(rest), k - len(approved)))
    bad = []
    for p in store.posts("rejected", limit=12):
        if p["reason"]:
            bad.append((p["text"], p["reason"]))
    return picked, bad[:6]


# ---------- prompt ----------
SYSTEM = (
    "你替一个真人写 X（推特）帖子。目标只有一个：读起来就是他本人随手写的，"
    "而不是 AI、资讯号小编或营销号。只输出 JSON。"
)

RULES = """写作规则：
1. 模仿“作者本人的帖子”的语气、长度、用词和标点习惯。他不用的词你也不用。
2. 有判断，说人话。不要总结腔、科普腔、口号和金句腔，不要排比，不要 emoji 堆砌，不要话题标签（除非作者样本里常用）。
3. 不编造作者的经历、数据或引语。写不出真实感就写观点，不写经历。
4. 不带链接。
5. 每条都要不一样：换话题、换开头、换长短。
6. 短帖、回复、引用：不超过 {short} 个计数单位（中文字算 2，英文字母算 1）。长帖：{long}。
7. 回复：针对对方原帖说一句有信息量的话，先认可对的部分再给自己的判断，不要“说得太对了”这种空话。
8. 引用：一两句点评，让人想点开原帖。
9. 使用{language}。"""


def build_prompt(store: Store, settings: Settings, kinds: list[str], idea: str = "",
                 target_text: str = "", instruction: str = "") -> str:
    good, bad = voice_examples(store)
    long_rule = "可以写到 800 字左右，分段" if settings.premium else "同样不超过 280 个计数单位"
    parts = [f"作者人设：{settings.persona}", "", RULES.format(short=280, long=long_rule, language=settings.language)]
    if settings.banned:
        parts.append("禁止出现这些词：" + "、".join(settings.banned))
    if good:
        parts += ["", "作者本人的帖子（学他怎么说话，不要照抄内容）："] + [f"---\n{t[:600]}" for t in good]
    if bad:
        parts += ["", "作者退回过的稿子和理由（别再这样写）："]
        parts += [f"---\n{t[:300]}\n退回理由：{r}" for t, r in bad]
    recent = store.recent_texts(30)
    if recent:
        parts += ["", "最近已经写过的（不要重复这些话题和说法）："] + [f"- {t[:70]}" for t in recent]
    parts.append("")
    if idea:
        parts.append(f"作者给的想法（围绕它写，保留他的意思，可以补充但别跑题）：{idea}")
    else:
        parts.append("作者没给想法：从他样本里常聊的话题出发，写他可能会说的新话。")
    if target_text:
        parts.append(f"要回复或引用的原帖：{target_text}")
    if instruction:
        parts.append(f"作者的修改要求：{instruction}")
    parts += [
        "",
        "本批稿件类型：" + ", ".join(kinds),
        '输出格式：{"drafts": [{"kind": "short|long|reply|quote", "text": "成稿"}]}，顺序和数量与本批稿件类型一致。',
    ]
    return "\n".join(parts)


# ---------- checks ----------
def check(text: str, kind: str, settings: Settings, recent: list[str]) -> str:
    """Return '' if the draft is usable, otherwise a short reason."""
    if not text.strip():
        return "空稿"
    if weighted_len(text) > limit_for(kind, settings):
        return "超长"
    if LINK.search(text):
        return "含链接"
    if CLICHE.search(text):
        return "套话"
    for word in settings.banned:
        if word and word in text:
            return f"含禁用词：{word}"
    norm = unicodedata.normalize("NFKC", text)[:200]
    for r in recent:
        if difflib.SequenceMatcher(None, norm, r[:200]).ratio() > 0.75:
            return "和最近的稿子太像"
    return ""


def write(store: Store, settings: Settings, secrets: Secrets, kinds: list[str], *,
          idea: str = "", target: str = "", target_text: str = "") -> dict[str, Any]:
    kinds = [k for k in kinds if k in KINDS][:10] or ["short"]
    prompt = build_prompt(store, settings, kinds, idea=idea, target_text=target_text or target)
    data = llm.parse_json(llm.chat(secrets, SYSTEM, prompt))
    recent = store.recent_texts(60)
    made, dropped = [], []
    for i, d in enumerate(data.get("drafts", [])[:len(kinds)]):
        kind = d.get("kind") if d.get("kind") in KINDS else kinds[i]
        text = str(d.get("text", "")).strip()
        why = check(text, kind, settings, recent)
        if why:
            dropped.append({"text": text, "reason": why})
            continue
        recent.append(text)
        made.append(store.add_post(kind, text, target=target, idea=idea))
    return {"made": made, "dropped": dropped}


def rewrite(store: Store, settings: Settings, secrets: Secrets, pid: str, instruction: str) -> dict[str, Any]:
    post = store.get(pid)
    prompt = build_prompt(store, settings, [post["kind"]], idea=post["idea"] or post["text"],
                          target_text=post["target"],
                          instruction=f"在这版基础上改：{post['text']}\n要求：{instruction}")
    data = llm.parse_json(llm.chat(secrets, SYSTEM, prompt))
    drafts = data.get("drafts") or []
    if not drafts:
        raise llm.LLMError("模型没有给出改稿")
    text = str(drafts[0].get("text", "")).strip()
    why = check(text, post["kind"], settings, [])
    if why:
        raise llm.LLMError(f"改出来的稿子不合格：{why}")
    return store.update(pid, text=text)
