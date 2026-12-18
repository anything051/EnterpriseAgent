"""Deterministic local extraction of session summaries and memory facts."""

from datetime import datetime, timezone
from hashlib import sha256
import re

from .models import ExtractionResult, FactCandidate, MemoryMessage

SKU_RE = re.compile(r"\b(A100|B200|C300)\b", re.IGNORECASE)
DATE_RE = re.compile(
    r"(?:有效期(?:至|到)|有效至|截止(?:日期)?(?:为|是)?|until)\s*[:：]?\s*"
    r"(\d{4})[-年/.](\d{1,2})[-月/.](\d{1,2})日?",
    re.IGNORECASE,
)
EXPLICIT_RE = re.compile(r"^(?:请)?(?:记住|记录)(?:一下)?[：:，,\s]*(.+)$")
LABEL_RE = re.compile(r"^(事实|偏好|信息|资料)[：:]\s*(.+)$")
PREFERENCE_RE = re.compile(
    r"^(?:我|用户)(?:更|比较|通常|一般)?(?:喜欢|偏好|倾向(?:于)?|习惯|希望)"
    r"(?:收到|看到|使用|用|看)?(.+)$"
)
IDENTITY_RE = re.compile(r"^(?:我叫|我的名字是|我的姓名是)\s*([^，。！？\n]{1,40})")
QUESTION_END_RE = re.compile(r"(?:[?？]|吗|呢|什么|多少|怎么|如何|哪(?:个|些)?|是否|能否)\s*[。！!]?$")

RESPONSE_STYLE_WORDS = ("简洁", "详细", "简短", "完整", "直接", "口语", "正式", "回答", "回复")
OUTPUT_FORMAT_WORDS = ("表格", "列表", "要点", "json", "markdown", "pdf", "csv", "输出格式", "格式")
REGION_WORDS = ("华东", "华南")
BEVERAGE_WORDS = ("咖啡", "茶", "饮料")
ACTIVITY_WORDS = ("徒步", "旅行", "运动", "健身", "跑步")
FOOD_WORDS = ("饮食", "口味", "吃辣", "清淡")
SCHEDULE_WORDS = ("日报", "周报", "月报")
THEME_WORDS = ("深色", "浅色", "主题", "夜间模式")
WAREHOUSE_WORDS = ("盘点差异", "差异登记", "仓库差异", "仓库制度")


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", "", value.strip().lower())


def _short_hash(value: str) -> str:
    return sha256(normalize_text(value).encode("utf-8")).hexdigest()[:12]


def fact_key(kind: str, content: str) -> str:
    """Map related values to one conflict slot while keeping unrelated topics apart."""

    text = content.strip().lower()
    if kind == "identity":
        return "identity:name"
    if kind == "preference":
        if any(word in text for word in OUTPUT_FORMAT_WORDS):
            return "preference:output_format"
        if any(word in text for word in RESPONSE_STYLE_WORDS):
            return "preference:response_style"
        if any(word in text for word in REGION_WORDS):
            return "preference:region"
        sku = SKU_RE.search(text)
        if sku:
            return "preference:sku"
        if any(word in text for word in BEVERAGE_WORDS):
            return "preference:beverage"
        if any(word in text for word in ACTIVITY_WORDS):
            return "preference:activity"
        if any(word in text for word in FOOD_WORDS):
            return "preference:food"
        if any(word in text for word in SCHEDULE_WORDS):
            return "preference:schedule"
        if any(word in text for word in THEME_WORDS):
            return "preference:theme"
        return f"preference:{_short_hash(content)}"

    if "身份" in text or "姓名" in text or "名字" in text:
        return "identity:name"
    if "安全库存" in text:
        sku = SKU_RE.search(text)
        return f"fact:safety_stock:{sku.group(1).lower()}" if sku else "fact:safety_stock"
    if any(word in text for word in WAREHOUSE_WORDS):
        return "fact:warehouse_discrepancy"
    if "负责人" in text or "值班" in text:
        return "fact:duty_owner"
    subject = re.split(r"(?:是|为|改为|调整为|变成|更新为|=|：|:)", text, maxsplit=1)[0].strip("，,。；; ")
    if 2 <= len(subject) < len(text):
        return f"fact:{_short_hash(subject)}"
    return f"fact:{_short_hash(content)}"


def _clip(value: str, limit: int) -> str:
    cleaned = re.sub(r"\s+", " ", value).strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def _valid_until(text: str) -> datetime | None:
    match = DATE_RE.search(text)
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return datetime(year, month, day, 23, 59, 59, tzinfo=timezone.utc)
    except ValueError:
        return None


def _without_validity(text: str) -> str:
    return re.sub(
        r"[，,；;]?\s*(?:有效期(?:至|到)|有效至|截止(?:日期)?(?:为|是)?|until).*$",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip(" ，,。；;！!")


def _is_question(sentence: str) -> bool:
    return bool(QUESTION_END_RE.search(sentence.strip()))


def _candidate(sentence: str, index: int, explicit: bool = False, label: str | None = None) -> FactCandidate | None:
    valid_until = _valid_until(sentence)
    content = _without_validity(sentence)
    if not content:
        return None

    if label == "偏好" or (PREFERENCE_RE.match(content) and not _is_question(content)) or (
        explicit and any(word in content for word in RESPONSE_STYLE_WORDS + OUTPUT_FORMAT_WORDS)
    ):
        kind = "preference"
    elif label in {"事实", "信息", "资料"}:
        kind = "fact"
    elif PREFERENCE_RE.match(content):
        kind = "preference"
    else:
        kind = "fact"

    preference_match = PREFERENCE_RE.match(content)
    identity_match = IDENTITY_RE.match(content)
    if kind == "preference" and preference_match:
        value = preference_match.group(1).strip(" ，,。；;！!")
        if not value:
            return None
        content = value
        confidence = 0.95 if explicit else 0.85
    elif kind == "fact" and identity_match:
        value = identity_match.group(1).strip(" ，,。；;！!")
        if not value:
            return None
        content = value
        confidence = 0.95 if explicit else 0.9
    else:
        content = content.strip(" ，,。；;！!")
        if not content:
            return None
        confidence = 0.95 if explicit else 0.8

    return FactCandidate(
        kind=kind,
        fact_key="identity:name" if identity_match and kind == "fact" else fact_key(kind, content),
        content=content,
        confidence=confidence,
        valid_until=valid_until,
        source_message_index=index,
        source_excerpt=_clip(sentence, 500),
    )


class RuleBasedMemoryExtractor:
    """Extract explicit facts, preferences, and an extractive session summary."""

    def extract(
        self,
        messages: list[MemoryMessage | dict],
        explicit_facts: list[FactCandidate | dict] | None = None,
    ) -> ExtractionResult:
        parsed = [
            message if isinstance(message, MemoryMessage) else MemoryMessage.model_validate(message)
            for message in messages
        ]
        summary = self._summary(parsed)
        candidates = [
            fact if isinstance(fact, FactCandidate) else FactCandidate.model_validate(fact)
            for fact in (explicit_facts or [])
        ]
        for index, message in enumerate(parsed):
            if message.role != "user":
                continue
            for sentence in re.split(r"[。！？!?；;\n]+", message.content):
                sentence = sentence.strip()
                if not sentence:
                    continue
                label = None
                explicit = False
                if match := EXPLICIT_RE.match(sentence):
                    sentence = match.group(1).strip()
                    explicit = True
                elif match := LABEL_RE.match(sentence):
                    label, sentence = match.group(1), match.group(2).strip()
                    explicit = True
                elif _is_question(sentence) or not (PREFERENCE_RE.match(sentence) or IDENTITY_RE.match(sentence)):
                    continue
                candidate = _candidate(sentence, index, explicit=explicit, label=label)
                if candidate is not None:
                    candidates.append(candidate)

        deduplicated: list[FactCandidate] = []
        seen: set[tuple[str, str]] = set()
        for candidate in candidates:
            key = candidate.fact_key or fact_key(candidate.kind, candidate.content)
            normalized = normalize_text(candidate.content)
            marker = (key, normalized)
            if marker in seen:
                continue
            seen.add(marker)
            deduplicated.append(candidate.model_copy(update={"fact_key": key}))
        return ExtractionResult(summary=summary, facts=deduplicated, turn_count=len(parsed))

    @staticmethod
    def _summary(messages: list[MemoryMessage]) -> str:
        user_messages = [message.content for message in messages if message.role == "user"]
        assistant_messages = [message.content for message in messages if message.role == "assistant"]
        parts = [f"{len(messages)}条消息"]
        if user_messages:
            parts.append(f"用户：{_clip(user_messages[0], 180)}")
            if len(user_messages) > 1:
                parts.append(f"后续：{_clip(user_messages[-1], 120)}")
        if assistant_messages:
            parts.append(f"助手：{_clip(assistant_messages[-1], 180)}")
        return "；".join(parts)[:600]
