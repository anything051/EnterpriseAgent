"""Model adapters for tool selection and schema-grounded Text2SQL generation."""

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any, Literal
from uuid import uuid4

import httpx
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_openai import ChatOpenAI
from langsmith import tracing_context
from openai import APIError, APITimeoutError
from pydantic import BaseModel, ValidationError

from enterprise_rag.adapters.models import OllamaEndpoint

from ..agents.planner import PlannerFailure
from .text2sql import SQLGenerationError

SQL_CONTRACT_RULES = (
    "限定投影：只 SELECT 问题所需的列和指标，不要多带列；仅用于排序、分组或辅助计算的列不得出现在投影中。",
    "区分口径：库存量/在库量与可用量/可售状态是不同口径（可用量按 schema 定义计算），按问题所问选对字段，不得混用。",
    "不擅加过滤：问题询问全部或所有记录时，不得擅自添加状态、时间等过滤条件；仅当问题明确要求或业务口径规定时才使用 WHERE 过滤。",
    "按型号关联：型号问题先看是否单表可答——若只需 products 等单表的型号、名称、单价等字段，直接查询该单表，不得为了匹配型号而强制 JOIN；仅当问题涉及库存、销售等跨表数据时，才按 schema 定义的关联键（如 product_id）关联相关表后再匹配型号，不得凭名称或前缀猜测关联。",
)
SQL_CONTRACT = "\n".join(SQL_CONTRACT_RULES)

SQL_SYSTEM = (
    "你是 PostgreSQL Text2SQL 生成器。只能使用用户消息中给出的业务表结构。"
    "只生成一条只读 SELECT 查询；禁止 INSERT、UPDATE、DELETE、DDL、多语句、注释、系统表和未列出的表或列。"
    "销售额按 quantity * unit_price_cents 计算，单位为分；统计销售额和销量时仅计入 status='completed'。"
    "需要稳定顺序时使用 ORDER BY。只返回 JSON 对象，格式为 {\"sql\":\"SELECT ...\"}，不要 Markdown 代码块。"
    "\n查询契约：\n" + SQL_CONTRACT
)


class SQLResponse(BaseModel):
    sql: str


@dataclass(frozen=True)
class ModelConfig:
    provider: Literal["ollama", "openai"]
    model: str
    base_url: str | None = None
    api_key: str | None = field(default=None, repr=False)
    timeout: float = 120.0
    max_output_tokens: int = 512


def load_dotenv_values(path: Path) -> dict[str, str]:
    """Read a local dotenv file into memory without logging values."""
    if not path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {path}")
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def load_strong_config(path: Path = Path.home() / "agent-work" / ".env.strong") -> ModelConfig:
    values = load_dotenv_values(path)
    missing = [key for key in ("STRONG_MODEL_BASE_URL", "STRONG_MODEL_NAME", "STRONG_MODEL_API_KEY")
               if not values.get(key)]
    if missing:
        raise ValueError("Strong model configuration is missing: " + ", ".join(missing))
    return ModelConfig(provider="openai", model=values["STRONG_MODEL_NAME"],
                       base_url=values["STRONG_MODEL_BASE_URL"].rstrip("/"),
                       api_key=values["STRONG_MODEL_API_KEY"], timeout=90.0, max_output_tokens=512)


def local_config() -> ModelConfig:
    return ModelConfig(provider="ollama", model="qwen3.5:9b",
                       base_url="http://127.0.0.1:11434", timeout=120.0, max_output_tokens=512)


def _native_message(message: BaseMessage) -> dict[str, Any]:
    if isinstance(message, SystemMessage):
        return {"role": "system", "content": message.content}
    if isinstance(message, HumanMessage):
        return {"role": "user", "content": message.content}
    if isinstance(message, ToolMessage):
        return {"role": "tool", "content": message.content, "tool_name": message.name,
                "tool_call_id": message.tool_call_id}
    if isinstance(message, AIMessage):
        return {"role": "assistant", "content": message.content or "", "tool_calls": [
            {"id": call.get("id") or uuid4().hex,
             "function": {"index": index, "name": call.get("name"), "arguments": call.get("args") or {}}}
            for index, call in enumerate(message.tool_calls)
        ]}
    raise ValueError("Unexpected message type")


def _message_text(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    return str(content or "")


def _parse_json_object(text: str) -> dict[str, Any]:
    text = text.strip()
    fence = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n[ \t]*```", text, flags=re.IGNORECASE | re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise
        value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _extract_sql(text: str) -> str:
    try:
        value = _parse_json_object(text)
        sql = value.get("sql")
        if isinstance(sql, str) and sql.strip():
            return sql.strip()
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    stripped = text.strip()
    fence = re.fullmatch(r"```(?:sql)?[ \t]*\r?\n(.*?)\r?\n[ \t]*```", stripped, flags=re.IGNORECASE | re.DOTALL)
    if fence:
        stripped = fence.group(1).strip()
    if stripped.upper().startswith(("SELECT", "WITH")):
        return stripped
    raise SQLGenerationError("sql_invalid_output")


def _native_tool_message(endpoint: OllamaEndpoint, messages: list[BaseMessage],
                         tools: list[type[BaseModel]]) -> AIMessage:
    reply = endpoint.request("POST", "/api/chat", {
        "stream": False, "think": False,
        "messages": [_native_message(message) for message in messages],
        "tools": [convert_to_openai_tool(tool) for tool in tools],
        "options": {"temperature": 0, "num_predict": 320},
    })
    raw = reply.get("message", {})
    calls = []
    invalid = []
    for item in raw.get("tool_calls", []) or []:
        function = item.get("function", {})
        call_id = item.get("id") or uuid4().hex
        name = function.get("name")
        args = function.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = None
        if isinstance(args, dict) and isinstance(name, str):
            calls.append({"name": name, "id": call_id, "args": args})
        else:
            invalid.append({"name": name, "id": call_id, "args": None})
    message = AIMessage(content=raw.get("content", "") or "", tool_calls=calls, invalid_tool_calls=invalid)
    input_tokens = reply.get("prompt_eval_count")
    output_tokens = reply.get("eval_count")
    if isinstance(input_tokens, int) and isinstance(output_tokens, int):
        message.usage_metadata = {"input_tokens": input_tokens, "output_tokens": output_tokens,
                                  "total_tokens": input_tokens + output_tokens}
    return message


def _openai_client(config: ModelConfig) -> ChatOpenAI:
    if not config.base_url or not config.api_key:
        raise ValueError("OpenAI-compatible models require base_url and api_key")
    return ChatOpenAI(model=config.model, base_url=config.base_url, api_key=config.api_key,
                      timeout=config.timeout, max_retries=0, temperature=0,
                      max_completion_tokens=config.max_output_tokens)


def _ollama_endpoint(config: ModelConfig) -> OllamaEndpoint:
    if not config.base_url:
        raise ValueError("Ollama models require a base URL")
    return OllamaEndpoint(config.base_url.rstrip("/"), config.model, config.timeout, config.api_key)


def _usage_tokens(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def create_structured_completer(config: ModelConfig):
    """Return a JSON-schema completer shared by orchestration nodes.

    The completer accepts ``(system, user, schema_model)`` and returns
    ``(payload, usage)`` where ``usage`` is ``{"input_tokens": int|None,
    "output_tokens": int|None}`` or ``None`` when the provider reports none.
    """
    if config.provider == "ollama":
        endpoint = _ollama_endpoint(config)

        def complete_ollama(
            system: str, user: str, schema: type[BaseModel],
        ) -> tuple[dict[str, Any], dict[str, int | None]]:
            try:
                reply = endpoint.request("POST", "/api/chat", {
                    "stream": False, "think": False,
                    "format": schema.model_json_schema(),
                    "messages": [{"role": "system", "content": system},
                                 {"role": "user", "content": user}],
                    "options": {"temperature": 0, "num_predict": config.max_output_tokens},
                })
            except httpx.TimeoutException as error:
                raise PlannerFailure("model_timeout") from error
            except httpx.HTTPError as error:
                raise PlannerFailure("model_unavailable") from error
            content = (reply.get("message") or {}).get("content") or ""
            try:
                payload = _parse_json_object(content)
            except (json.JSONDecodeError, ValueError, TypeError) as error:
                raise PlannerFailure("model_invalid") from error
            usage = {"input_tokens": _usage_tokens(reply.get("prompt_eval_count")),
                     "output_tokens": _usage_tokens(reply.get("eval_count"))}
            return payload, usage

        return complete_ollama

    client = _openai_client(config)

    def complete_openai(
        system: str, user: str, schema: type[BaseModel],
    ) -> tuple[dict[str, Any], dict[str, int | None] | None]:
        try:
            with tracing_context(enabled=False):
                runnable = client.with_structured_output(
                    schema, method="json_schema", strict=True, include_raw=True,
                    max_completion_tokens=config.max_output_tokens,
                )
                response = runnable.invoke([("system", system), ("user", user)])
        except (httpx.TimeoutException, APITimeoutError) as error:
            raise PlannerFailure("model_timeout") from error
        except (httpx.HTTPError, APIError) as error:
            raise PlannerFailure("model_unavailable") from error
        except (KeyError, AttributeError, ValueError, TypeError) as error:
            raise PlannerFailure("model_invalid") from error
        raw = response.get("raw")
        usage = None
        if raw is not None:
            meta = getattr(raw, "usage_metadata", None) or {}
            if meta:
                usage = {"input_tokens": _usage_tokens(meta.get("input_tokens")),
                         "output_tokens": _usage_tokens(meta.get("output_tokens"))}
        parsed = response.get("parsed")
        if response.get("parsing_error") or parsed is None:
            try:
                payload = _parse_json_object(_message_text(raw) if raw is not None else "")
            except (json.JSONDecodeError, ValueError, TypeError) as error:
                raise PlannerFailure("model_invalid") from error
            return payload, usage
        return parsed.model_dump(), usage

    return complete_openai


def create_planner(config: ModelConfig):
    if config.provider == "ollama":
        endpoint = _ollama_endpoint(config)

        def plan(messages: list[BaseMessage], tools: list[type[BaseModel]]) -> AIMessage:
            try:
                return _native_tool_message(endpoint, messages, tools)
            except httpx.TimeoutException as error:
                raise PlannerFailure("model_timeout") from error
            except httpx.HTTPError as error:
                raise PlannerFailure("model_unavailable") from error
            except (KeyError, TypeError, ValueError) as error:
                raise PlannerFailure("model_invalid") from error

        return plan

    client = _openai_client(config)

    def plan(messages: list[BaseMessage], tools: list[type[BaseModel]]) -> AIMessage:
        try:
            with tracing_context(enabled=False):
                output = client.bind_tools(tools, strict=True).invoke(messages)
            if not isinstance(output, AIMessage):
                raise ValueError("Expected an assistant message")
            return output
        except (httpx.TimeoutException, APITimeoutError) as error:
            raise PlannerFailure("model_timeout") from error
        except (httpx.HTTPError, APIError) as error:
            raise PlannerFailure("model_unavailable") from error
        except (KeyError, AttributeError, ValueError, TypeError) as error:
            raise PlannerFailure("model_invalid") from error

    return plan


class ModelSQLGenerator:
    def __init__(self, config: ModelConfig):
        self.config = config
        self._endpoint = _ollama_endpoint(config) if config.provider == "ollama" else None
        self._client = None if config.provider == "ollama" else _openai_client(config)

    @staticmethod
    def _prompt(question: str, schema_prompt: str, previous_sql: str | None = None,
                error_code: str | None = None) -> str:
        parts = [f"用户问题：{question}", "", "可用业务表结构（仅这些表可见）：", schema_prompt]
        if previous_sql is not None:
            parts.extend(["", "上一次 SQL 未通过校验或执行失败：", previous_sql,
                          f"失败代码：{error_code or 'unknown'}",
                          "请只修正该问题，并严格使用上面的表结构，返回新的 JSON 对象。"])
        return "\n".join(parts)

    def _generate(self, prompt: str) -> str:
        if self._endpoint is not None:
            reply = self._endpoint.request("POST", "/api/chat", {
                "stream": False, "think": False,
                "format": SQLResponse.model_json_schema(),
                "messages": [{"role": "system", "content": SQL_SYSTEM},
                             {"role": "user", "content": prompt}],
                "options": {"temperature": 0, "num_predict": self.config.max_output_tokens},
            })
            return _extract_sql(reply.get("message", {}).get("content", "") or "")

        messages = [("system", SQL_SYSTEM), ("user", prompt)]
        try:
            with tracing_context(enabled=False):
                runnable = self._client.with_structured_output(
                    SQLResponse, method="json_schema", strict=True, include_raw=True,
                    max_completion_tokens=self.config.max_output_tokens,
                )
                response = runnable.invoke(messages)
            if response.get("parsing_error") or response.get("parsed") is None:
                raw = response.get("raw")
                return _extract_sql(_message_text(raw) if raw is not None else "")
            return response["parsed"].sql.strip()
        except (httpx.TimeoutException, APITimeoutError) as error:
            raise SQLGenerationError("sql_model_timeout") from error
        except (httpx.HTTPError, APIError) as error:
            raise SQLGenerationError("sql_model_unavailable") from error
        except (ValidationError, TypeError, KeyError, ValueError, SQLGenerationError) as error:
            raise SQLGenerationError("sql_invalid_output") from error

    def generate(self, question: str, schema_prompt: str) -> str:
        return self._generate(self._prompt(question, schema_prompt))

    def repair(self, question: str, schema_prompt: str, previous_sql: str, error_code: str) -> str:
        return self._generate(self._prompt(question, schema_prompt, previous_sql, error_code))
