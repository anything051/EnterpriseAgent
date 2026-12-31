"""Tiered-memory read, write, relevance selection, and source labeling."""

from datetime import datetime, timezone
import math
import re
from typing import Callable, Iterable

from .extractor import RuleBasedMemoryExtractor
from .models import (
    MemoryContext, MemoryItem, MemoryList, MemoryMessage, SessionEndResponse,
)
from .store import SQLiteMemoryStore, utc

CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
ASCII_RE = re.compile(r"[a-z0-9][a-z0-9_.:-]*")
STOP_TERMS = frozenset({
    "什么", "怎么", "如何", "哪个", "哪些", "是否", "可以", "请", "一下", "之前", "上次",
    "记得", "说过", "告诉", "我的", "我们", "你们", "这个", "那个", "以及", "还是", "然后",
    "用户", "助手",
})
STOP_CHARS = frozenset("的了吗呢吧啊是在和与及我你他她它这那有请")
MIN_RELEVANCE = 0.12
FACT_KEY_ALIASES = {
    "preference:response_style": "偏好 回答 风格",
    "preference:output_format": "偏好 输出 格式",
    "preference:region": "偏好 地区 区域",
    "preference:sku": "偏好 商品 库存",
    "preference:beverage": "偏好 饮品",
    "preference:activity": "偏好 活动",
    "preference:food": "偏好 饮食",
    "preference:schedule": "偏好 报告 周期",
    "preference:theme": "偏好 主题",
    "fact:warehouse_discrepancy": "仓库 盘点 差异 登记 时限",
    "fact:safety_stock": "安全库存",
    "fact:duty_owner": "负责人 值班",
    "identity:name": "姓名 名字 身份",
}


def _terms(text: str) -> set[str]:
    lowered = text.lower()
    terms = {word for word in ASCII_RE.findall(lowered) if len(word) >= 2}
    for run in CJK_RE.findall(lowered):
        if len(run) == 1 and run not in STOP_CHARS:
            terms.add(run)
        for index in range(len(run) - 1):
            bigram = run[index:index + 2]
            if bigram not in STOP_TERMS and not all(char in STOP_CHARS for char in bigram):
                terms.add(bigram)
    return terms


def _record_text(record: MemoryItem | dict) -> str:
    if isinstance(record, MemoryItem):
        key = record.fact_key or ""
        alias = FACT_KEY_ALIASES.get(key, "")
        if not alias:
            alias = next((value for prefix, value in FACT_KEY_ALIASES.items() if key.startswith(prefix)), "")
        return " ".join(part for part in (key, alias, record.content) if part)
    if isinstance(record, dict):
        return " ".join(
            str(record.get(key) or "") for key in ("fact_key", "content", "summary")
        )
    return str(record)


def _score_with_query_terms(query_terms: set[str], record: MemoryItem | dict) -> float:
    if not query_terms:
        return 0.0
    record_terms = _terms(_record_text(record))
    if not record_terms:
        return 0.0
    shared = query_terms & record_terms
    if not shared:
        return 0.0
    score = len(shared) / math.sqrt(len(query_terms) * len(record_terms))
    text = _record_text(record).lower()
    for term in query_terms:
        if len(term) >= 3 and term.isascii() and term in text:
            score = min(1.0, score + 0.1)
            break
    return round(score, 4)


def relevance_score(query: str, record: MemoryItem | dict) -> float:
    if not query or not query.strip():
        return 0.0
    return _score_with_query_terms(_terms(query), record)


def select_relevant_memories(records: Iterable[MemoryItem | dict], query: str, limit: int = 5) -> list:
    if not query or not query.strip() or limit <= 0:
        return []
    query_terms = _terms(query)
    scored = []
    for record in records:
        score = _score_with_query_terms(query_terms, record)
        if score < MIN_RELEVANCE:
            continue
        if isinstance(record, MemoryItem):
            scored.append((score, record.model_copy(update={"score": score})))
        else:
            scored.append((score, {**record, "score": score}))
    tier_rank = {"episodic": 0, "working": 1, "semantic": 2}
    scored.sort(key=lambda pair: (
        pair[0],
        tier_rank.get(pair[1].tier if isinstance(pair[1], MemoryItem) else pair[1].get("tier", ""), 0),
        _timestamp(pair[1]),
    ), reverse=True)
    return [record for _, record in scored[:limit]]


def _timestamp(record: MemoryItem | dict) -> float:
    value = record.occurred_at if isinstance(record, MemoryItem) else record.get("occurred_at")
    if isinstance(value, datetime):
        return utc(value).timestamp()
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _as_datetime(value: datetime | str | None, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        return utc(value)
    if isinstance(value, str):
        try:
            return utc(datetime.fromisoformat(value))
        except ValueError:
            pass
    return fallback


class MemoryService:
    """Compose working, episodic, and semantic memory for one owner at a time."""

    def __init__(
        self,
        store: SQLiteMemoryStore,
        *,
        extractor: RuleBasedMemoryExtractor | None = None,
        working_loader: Callable[[str, str], list[dict]] | None = None,
    ):
        self.store = store
        self.extractor = extractor or RuleBasedMemoryExtractor()
        self.working_loader = working_loader

    def record_session(
        self,
        owner_id: str,
        thread_id: str,
        run_id: str,
        messages: list[MemoryMessage | dict],
        *,
        occurred_at: datetime | None = None,
        explicit_facts=None,
    ) -> SessionEndResponse:
        now = datetime.now(timezone.utc)
        event_time = utc(occurred_at) if occurred_at is not None else now
        parsed = [item if isinstance(item, MemoryMessage) else MemoryMessage.model_validate(item) for item in messages]
        extraction = self.extractor.extract(parsed, explicit_facts=explicit_facts)
        episodic, written = self.store.record_session(
            owner_id, thread_id, run_id, extraction.summary, event_time, now,
            extraction.turn_count, extraction.facts,
        )
        semantic = [item for item, _ in written]
        superseded = [previous for _, previous in written if previous is not None]
        return SessionEndResponse(episodic=episodic, semantic=semantic, superseded=superseded)

    def _working_items(
        self, owner_id: str, thread_id: str | None, now: datetime, rows: list | None = None,
    ) -> list[MemoryItem]:
        if not thread_id:
            return []
        if rows is None:
            if self.working_loader is None:
                return []
            rows = self.working_loader(owner_id, thread_id)
        items = []
        for index, row in enumerate(rows):
            if isinstance(row, MemoryItem):
                items.append(row)
                continue
            task = row.get("task") or {}
            run_id = str(row.get("run_id") or f"run-{index}")
            kind = task.get("kind") or "task"
            question = str(task.get("question") or "").strip()
            status = str(row.get("status") or "")
            content = f"{kind}: {question}" + (f" ({status})" if status else "")
            event_time = _as_datetime(row.get("started_at"), now)
            items.append(MemoryItem(
                memory_id=f"working:{thread_id}:{run_id}",
                tier="working",
                content=content,
                source=f"thread:{thread_id}/run:{run_id}/working",
                source_session=f"{thread_id}/{run_id}",
                thread_id=thread_id,
                run_id=run_id,
                created_at=event_time,
                occurred_at=event_time,
                confidence=None,
            ))
        return items

    def list_memories(
        self,
        owner_id: str,
        *,
        thread_id: str | None = None,
        tier: str | None = None,
        query: str | None = None,
        include_inactive: bool = False,
        limit: int = 50,
    ) -> MemoryList:
        now = datetime.now(timezone.utc)
        working = self._working_items(owner_id, thread_id, now)
        episodic = self.store.list_episodic(owner_id)
        semantic = self.store.list_semantic(owner_id, include_inactive=include_inactive, now=now)
        if query and query.strip():
            working = select_relevant_memories(working, query, limit=limit)
            episodic = select_relevant_memories(episodic, query, limit=limit)
            semantic = select_relevant_memories(semantic, query, limit=limit)
        else:
            working = working[:limit]
            episodic = episodic[:limit]
            semantic = semantic[:limit]
        if tier is not None:
            working = working if tier == "working" else []
            episodic = episodic if tier == "episodic" else []
            semantic = semantic if tier == "semantic" else []
        return MemoryList(working=working, episodic=episodic, semantic=semantic)

    def context(
        self,
        owner_id: str,
        query: str,
        *,
        thread_id: str | None = None,
        limit: int = 8,
        working: list[MemoryItem | dict] | None = None,
    ) -> MemoryContext:
        if not query or not query.strip() or limit <= 0:
            return MemoryContext(query=query or "", items=[], rendered="")
        now = datetime.now(timezone.utc)
        working_items = (
            self._working_items(owner_id, thread_id, now, rows=working)
            if working is not None else self._working_items(owner_id, thread_id, now)
        )
        semantic_all = self.store.list_semantic(owner_id, include_inactive=True, now=now)
        inactive_sources = {
            (item.thread_id, item.run_id) for item in semantic_all if not item.active
        }
        episodic = [
            item for item in self.store.list_episodic(owner_id)
            if (thread_id is None or item.thread_id != thread_id)
            and (item.thread_id, item.run_id) not in inactive_sources
        ]
        semantic = [item for item in semantic_all if item.active]
        candidates = [*working_items, *episodic, *semantic]
        items = select_relevant_memories(candidates, query, limit=limit)
        return MemoryContext(query=query, items=items, rendered=render_context(items))

    def delete(self, owner_id: str, memory_id: str) -> bool:
        return self.store.delete(owner_id, memory_id)

    def get(self, owner_id: str, memory_id: str) -> MemoryItem | None:
        return self.store.get(owner_id, memory_id)


def render_context(items: list[MemoryItem]) -> str:
    lines = []
    for item in items:
        confidence = f" confidence={item.confidence:.2f}" if item.confidence is not None else ""
        timestamp = item.occurred_at.isoformat()
        lines.append(f"[{item.tier} | {item.source} | {timestamp}{confidence}] {item.content}")
    return "\n".join(lines)
