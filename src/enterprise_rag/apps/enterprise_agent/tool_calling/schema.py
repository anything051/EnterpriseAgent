"""Small, explicit business schema catalog and deterministic schema linking."""

from dataclasses import dataclass
import re

SCHEMA_NAME = "enterprise_demo"


@dataclass(frozen=True)
class ColumnSpec:
    name: str
    data_type: str
    description: str = ""
    synonyms: tuple[str, ...] = ()


@dataclass(frozen=True)
class TableSpec:
    name: str
    description: str
    columns: tuple[ColumnSpec, ...]
    keywords: tuple[str, ...] = ()

    @property
    def qualified_name(self) -> str:
        return f"{SCHEMA_NAME}.{self.name}"


@dataclass(frozen=True)
class SchemaCatalog:
    tables: dict[str, TableSpec]

    def table_names(self) -> tuple[str, ...]:
        return tuple(self.tables)

    def allowed_columns(self) -> dict[str, set[str]]:
        return {name: {column.name for column in table.columns} for name, table in self.tables.items()}

    def all_allowed_column_names(self) -> set[str]:
        return {column.name for table in self.tables.values() for column in table.columns}

    def render(self, table_names: tuple[str, ...] | list[str]) -> str:
        blocks = []
        for name in table_names:
            table = self.tables[name]
            lines = [f"TABLE {table.qualified_name}", f"-- {table.description}"]
            for column in table.columns:
                comment = f" -- {column.description}" if column.description else ""
                lines.append(f"  {column.name} {column.data_type}{comment}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)


@dataclass(frozen=True)
class LinkedSchema:
    question: str
    table_names: tuple[str, ...]
    scores: dict[str, float]
    prompt: str


class SchemaLinker:
    """Select only tables whose declared business terms or columns occur in a question."""

    def __init__(self, catalog: SchemaCatalog, *, max_tables: int = 3):
        if max_tables < 1:
            raise ValueError("max_tables must be positive")
        self.catalog = catalog
        self.max_tables = max_tables

    @staticmethod
    def _normalise(text: str) -> str:
        return re.sub(r"\s+", "", text).lower()

    def score(self, question: str) -> dict[str, float]:
        text = self._normalise(question)
        scores: dict[str, float] = {}
        for name, table in self.catalog.tables.items():
            value = 0.0
            if name.lower() in text:
                value += 6.0
            for keyword in table.keywords:
                if keyword and self._normalise(keyword) in text:
                    value += 3.0 + min(len(keyword), 8) * 0.05
            for column in table.columns:
                if column.name.lower() in text:
                    value += 2.5
                for synonym in column.synonyms:
                    if synonym and self._normalise(synonym) in text:
                        value += 2.0 + min(len(synonym), 8) * 0.05
            if value > 0:
                scores[name] = round(value, 3)
        return scores

    def link(self, question: str) -> LinkedSchema:
        scores = self.score(question)
        ordered = sorted(scores, key=lambda name: (-scores[name], name))[: self.max_tables]
        names = tuple(ordered)
        return LinkedSchema(question=question, table_names=names, scores=scores,
                            prompt=self.catalog.render(names))


def default_catalog() -> SchemaCatalog:
    tables = (
        TableSpec(
            name="customers",
            description="青禾公司客户主数据；区域、等级和客户名称均以本表为准。",
            keywords=("客户", "客户数", "会员", "用户", "客户名称", "客户等级"),
            columns=(
                ColumnSpec("customer_id", "text", "客户编号"),
                ColumnSpec("customer_name", "text", "客户名称"),
                ColumnSpec("region", "text", "客户所属区域，例如华东、华南、华北、西南"),
                ColumnSpec("tier", "text", "客户等级：战略、重点、普通", synonyms=("等级",)),
                ColumnSpec("created_date", "date", "客户建档日期", synonyms=("建档",)),
            ),
        ),
        TableSpec(
            name="products",
            description=(
                "青禾公司产品主数据；unit_price_cents 为目录单价，单位为分。"
                "product_id 是 P001 等编号；A100、B200、C300 等是产品名称中的型号。"
            ),
            keywords=("产品", "商品", "品类", "类别", "型号", "单价", "价格", "活跃", "SKU",
                      "A100", "B200", "C300", "D400", "N100", "N200", "A200"),
            columns=(
                ColumnSpec("product_id", "text", "产品编号，例如 P001、P002、P003"),
                ColumnSpec("product_name", "text", "产品名称"),
                ColumnSpec("category", "text", "产品类别：服务器、存储、网络", synonyms=("品类",)),
                ColumnSpec("unit_price_cents", "integer", "目录单价，单位：分", synonyms=("单价", "价格")),
                ColumnSpec("active", "boolean", "是否在售"),
            ),
        ),
        TableSpec(
            name="sales_orders",
            description=(
                "销售订单明细。status=completed 表示已完成；统计销售额和销量时只计入 completed。"
                "quantity * unit_price_cents 得到订单金额（分）。"
            ),
            keywords=("订单", "销售", "销售额", "营收", "销量", "成交", "取消", "退货", "已完成",
                      "笔数", "件数", "客单价"),
            columns=(
                ColumnSpec("order_id", "text", "订单编号"),
                ColumnSpec("customer_id", "text", "客户编号，关联 customers.customer_id"),
                ColumnSpec("product_id", "text", "产品编号，关联 products.product_id"),
                ColumnSpec("order_date", "date", "下单日期"),
                ColumnSpec("region", "text", "订单所属区域"),
                ColumnSpec("quantity", "integer", "销售数量（件）", synonyms=("件数", "销量")),
                ColumnSpec("unit_price_cents", "integer", "成交单价，单位：分"),
                ColumnSpec("status", "text", "订单状态：completed、cancelled、returned"),
            ),
        ),
        TableSpec(
            name="inventory_snapshots",
            description="仓库库存快照；可用库存 = on_hand - reserved。",
            keywords=("库存", "在库", "预留", "可用", "安全库存", "仓库", "补货", "缺货", "盘点"),
            columns=(
                ColumnSpec("snapshot_date", "date", "快照日期"),
                ColumnSpec("warehouse", "text", "仓库名称，例如上海仓、深圳仓"),
                ColumnSpec("product_id", "text", "产品编号，关联 products.product_id"),
                ColumnSpec("on_hand", "integer", "在库数量"),
                ColumnSpec("reserved", "integer", "预留数量"),
                ColumnSpec("safety_stock", "integer", "安全库存阈值"),
            ),
        ),
        TableSpec(
            name="support_tickets",
            description="客户支持工单；时长单位为小时。status=resolved 表示已解决。",
            keywords=("工单", "支持", "客服", "响应", "解决", "处理", "优先级", "投诉", "售后", "时长", "小时"),
            columns=(
                ColumnSpec("ticket_id", "text", "工单编号"),
                ColumnSpec("customer_id", "text", "客户编号，关联 customers.customer_id"),
                ColumnSpec("opened_date", "date", "开单日期"),
                ColumnSpec("region", "text", "工单所属区域"),
                ColumnSpec("category", "text", "工单分类：故障、咨询、变更、投诉"),
                ColumnSpec("priority", "text", "优先级：high、medium、low"),
                ColumnSpec("status", "text", "状态：open、pending、resolved"),
                ColumnSpec("first_response_hours", "numeric", "首次响应时长（小时）"),
                ColumnSpec("resolution_hours", "numeric", "解决时长（小时）"),
            ),
        ),
    )
    return SchemaCatalog({table.name: table for table in tables})


DEFAULT_CATALOG = default_catalog()


def schema_digest(catalog: SchemaCatalog = DEFAULT_CATALOG) -> str:
    from hashlib import sha256

    rendered = catalog.render(catalog.table_names())
    return sha256(rendered.encode("utf-8")).hexdigest()
