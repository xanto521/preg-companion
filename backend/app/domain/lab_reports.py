"""解析检验报告 JSON、归一化参考范围并按孕周判定结果。

报告里的参考范围有几种常见写法：``<5.0``、``202-231000``、按孕周分段、
按性别与月经周期分段。这里统一转成带数值上下限的条目，读报告时再用当前
孕周挑出「适用」的一条，因此校正预产期后历史报告会跟着重算。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

FLAG_NORMAL = "normal"
FLAG_HIGH = "high"
FLAG_LOW = "low"
FLAG_UNKNOWN = "unknown"
FLAG_LABELS = {FLAG_NORMAL: "正常", FLAG_HIGH: "偏高", FLAG_LOW: "偏低", FLAG_UNKNOWN: "未判定"}


@dataclass(frozen=True)
class CatalogItem:
    code: str
    name: str
    category: str
    unit: str | None = None


# 常见产检检验项目。code 用于筛选与跨报告对比，name 用于标签，unit 只在报告未写单位时兜底。
CATALOG: tuple[CatalogItem, ...] = (
    CatalogItem("hcg", "β-HCG", "激素", "mIU/ml"),
    CatalogItem("progesterone", "孕酮", "激素", "nmol/L"),
    CatalogItem("estradiol", "雌二醇", "激素", "pmol/L"),
    CatalogItem("prolactin", "泌乳素", "激素", "ng/ml"),
    CatalogItem("tsh", "促甲状腺激素", "甲状腺", "mIU/L"),
    CatalogItem("ft4", "游离甲状腺素", "甲状腺", "pmol/L"),
    CatalogItem("ft3", "游离三碘甲状腺原氨酸", "甲状腺", "pmol/L"),
    CatalogItem("tpoab", "甲状腺过氧化物酶抗体", "甲状腺", "IU/ml"),
    CatalogItem("tgab", "甲状腺球蛋白抗体", "甲状腺", "IU/ml"),
    CatalogItem("trab", "促甲状腺素受体抗体", "甲状腺", "IU/L"),
    CatalogItem("hemoglobin", "血红蛋白", "血常规", "g/L"),
    CatalogItem("rbc", "红细胞计数", "血常规", "10^12/L"),
    CatalogItem("wbc", "白细胞计数", "血常规", "10^9/L"),
    CatalogItem("platelet", "血小板计数", "血常规", "10^9/L"),
    CatalogItem("hematocrit", "红细胞压积", "血常规", "%"),
    CatalogItem("mcv", "平均红细胞体积", "血常规", "fL"),
    CatalogItem("mch", "平均血红蛋白量", "血常规", "pg"),
    CatalogItem("mchc", "平均血红蛋白浓度", "血常规", "g/L"),
    CatalogItem("rdw", "红细胞分布宽度", "血常规", "%"),
    CatalogItem("rdw_cv", "RDW-CV", "血常规", "%"),
    CatalogItem("pdw", "血小板分布宽度", "血常规", "fL"),
    CatalogItem("mpv", "平均血小板体积", "血常规", "fL"),
    CatalogItem("pct", "血小板压积", "血常规"),
    CatalogItem("p_lcr", "大型血小板比率", "血常规", "%"),
    CatalogItem("neutrophil", "中性粒细胞百分比", "血常规", "%"),
    CatalogItem("lymphocyte_ratio", "淋巴细胞百分比", "血常规", "%"),
    CatalogItem("monocyte_ratio", "单核细胞百分比", "血常规", "%"),
    CatalogItem("eosinophil_ratio", "嗜酸性粒细胞百分比", "血常规", "%"),
    CatalogItem("basophil_ratio", "嗜碱性粒细胞百分比", "血常规", "%"),
    CatalogItem("neutrophil_count", "中性粒细胞数", "血常规", "10^9/L"),
    CatalogItem("lymphocyte_count", "淋巴细胞数", "血常规", "10^9/L"),
    CatalogItem("monocyte_count", "单核细胞数", "血常规", "10^9/L"),
    CatalogItem("eosinophil_count", "嗜酸性粒细胞数", "血常规", "10^9/L"),
    CatalogItem("basophil_count", "嗜碱性粒细胞数", "血常规", "10^9/L"),
    CatalogItem("glucose", "葡萄糖", "生化", "mmol/L"),
    CatalogItem("hba1c", "糖化血红蛋白", "生化", "%"),
    CatalogItem("alt", "丙氨酸氨基转移酶", "生化", "U/L"),
    CatalogItem("ast", "天门冬氨酸氨基转移酶", "生化", "U/L"),
    CatalogItem("tbil", "总胆红素", "生化", "μmol/L"),
    CatalogItem("creatinine", "肌酐", "生化", "μmol/L"),
    CatalogItem("urea", "尿素", "生化", "mmol/L"),
    CatalogItem("uric_acid", "尿酸", "生化", "μmol/L"),
    CatalogItem("crp", "C 反应蛋白", "免疫", "mg/L"),
    CatalogItem("vitamin_d", "25-羟维生素 D", "生化", "ng/ml"),
    CatalogItem("ferritin", "铁蛋白", "生化", "ng/ml"),
    CatalogItem("urine_protein", "尿蛋白", "尿常规"),
    CatalogItem("urine_glucose", "尿糖", "尿常规"),
    CatalogItem("urine_ketone", "尿酮体", "尿常规"),
)

CATALOG_BY_CODE = {item.code: item for item in CATALOG}

ALIASES: dict[str, str] = {
    "hcg": "hcg", "b-hcg": "hcg", "β-hcg": "hcg", "βhcg": "hcg", "bhcg": "hcg",
    "总hcg": "hcg", "人绒毛膜促性腺激素": "hcg", "β人绒毛膜促性腺激素": "hcg",
    "β绒毛膜促性腺激素": "hcg", "绒毛膜促性腺激素": "hcg", "游离βhcg": "hcg",
    "progesterone": "progesterone", "prog": "progesterone", "p": "progesterone",
    "孕酮": "progesterone", "血清孕酮": "progesterone",
    "estradiol": "estradiol", "e2": "estradiol", "雌二醇": "estradiol",
    "prolactin": "prolactin", "prl": "prolactin", "泌乳素": "prolactin",
    "垂体泌乳素": "prolactin", "催乳素": "prolactin",
    "tsh": "tsh", "促甲状腺激素": "tsh", "促甲状腺素": "tsh", "超敏促甲状腺激素": "tsh",
    "ft4": "ft4", "游离甲状腺素": "ft4", "游离t4": "ft4",
    "ft3": "ft3", "游离三碘甲状腺原氨酸": "ft3", "游离t3": "ft3",
    "tpoab": "tpoab", "抗甲状腺过氧化物酶抗体": "tpoab", "甲状腺过氧化物酶抗体": "tpoab",
    "tgab": "tgab", "甲状腺球蛋白抗体": "tgab", "抗甲状腺球蛋白抗体": "tgab",
    "trab": "trab", "促甲状腺素受体抗体": "trab", "促甲状腺激素受体抗体": "trab",
    "hgb": "hemoglobin", "hb": "hemoglobin", "血红蛋白": "hemoglobin",
    "rbc": "rbc", "红细胞计数": "rbc", "红细胞": "rbc",
    "wbc": "wbc", "白细胞计数": "wbc", "白细胞": "wbc",
    "plt": "platelet", "血小板计数": "platelet", "血小板": "platelet",
    "hct": "hematocrit", "红细胞压积": "hematocrit", "红细胞比容": "hematocrit",
    "mcv": "mcv", "红细胞平均体积": "mcv", "平均红细胞体积": "mcv",
    "mch": "mch", "平均血红蛋白量": "mch",
    "mchc": "mchc", "平均血红蛋白浓度": "mchc",
    "rdw": "rdw", "红细胞分布宽度": "rdw",
    "rdw-cv": "rdw_cv",
    "pdw": "pdw", "血小板分布宽度": "pdw",
    "mpv": "mpv", "平均血小板体积": "mpv",
    "pct": "pct", "血小板压积": "pct",
    "p-lcr": "p_lcr", "大型血小板比率": "p_lcr", "大血小板比率": "p_lcr",
    "neut%": "neutrophil", "neut": "neutrophil", "中性粒细胞百分比": "neutrophil",
    "中性粒细胞比率": "neutrophil",
    "淋巴细胞百分比": "lymphocyte_ratio", "淋巴细胞比率": "lymphocyte_ratio",
    "单核细胞百分比": "monocyte_ratio", "单核细胞比率": "monocyte_ratio",
    "嗜酸性粒细胞百分比": "eosinophil_ratio", "嗜酸性粒细胞比率": "eosinophil_ratio",
    "嗜碱性粒细胞百分比": "basophil_ratio", "嗜碱性粒细胞比率": "basophil_ratio",
    "中性粒细胞数": "neutrophil_count", "中性粒细胞计数": "neutrophil_count",
    "淋巴细胞数": "lymphocyte_count", "淋巴细胞计数": "lymphocyte_count",
    "单核细胞数": "monocyte_count", "单核细胞计数": "monocyte_count",
    "嗜酸性粒细胞数": "eosinophil_count", "嗜酸性粒细胞": "eosinophil_count",
    "嗜碱性粒细胞数": "basophil_count", "嗜碱性粒细胞": "basophil_count",
    "glu": "glucose", "葡萄糖": "glucose", "血糖": "glucose", "空腹血糖": "glucose",
    "hba1c": "hba1c", "糖化血红蛋白": "hba1c",
    "alt": "alt", "丙氨酸氨基转移酶": "alt", "谷丙转氨酶": "alt",
    "ast": "ast", "天门冬氨酸氨基转移酶": "ast", "谷草转氨酶": "ast",
    "tbil": "tbil", "总胆红素": "tbil",
    "cr": "creatinine", "crea": "creatinine", "肌酐": "creatinine",
    "urea": "urea", "尿素": "urea", "尿素氮": "urea",
    "ua": "uric_acid", "尿酸": "uric_acid",
    "crp": "crp", "c反应蛋白": "crp", "c-反应蛋白": "crp",
    "25-oh-vd": "vitamin_d", "25羟维生素d": "vitamin_d", "维生素d": "vitamin_d",
    "ferritin": "ferritin", "铁蛋白": "ferritin",
    "尿蛋白": "urine_protein", "尿糖": "urine_glucose", "尿酮体": "urine_ketone",
}

# 报告里不带孕周数字的阶段写法，按产科习惯折算成天数区间。
PREGNANCY_STAGES: dict[str, tuple[str, int, int]] = {
    "earlypregnancy": ("孕早期", 0, 97),
    "firsttrimester": ("孕早期", 0, 97),
    "midpregnancy": ("孕中期", 98, 195),
    "secondtrimester": ("孕中期", 98, 195),
    "latepregnancy": ("孕晚期", 196, 294),
    "thirdtrimester": ("孕晚期", 196, 294),
    "pregnancy": ("妊娠期", 0, 294),
    "孕早期": ("孕早期", 0, 97),
    "孕中期": ("孕中期", 98, 195),
    "孕晚期": ("孕晚期", 196, 294),
    "妊娠早期": ("孕早期", 0, 97),
    "妊娠中期": ("孕中期", 98, 195),
    "妊娠晚期": ("孕晚期", 196, 294),
    "妊娠期": ("妊娠期", 0, 294),
}

NON_PREGNANCY_LABELS = {
    "nonpregnant": "未孕",
    "male": "男性",
    "female": "女性",
    "adult": "成人",
    "成人": "成人",
    "follicularphase": "卵泡期",
    "lutealphase": "黄体期",
    "postmenopause": "绝经后",
    "menopause": "绝经后",
    "ovulationphase": "排卵期",
    "未怀孕个体": "未孕",
    "未孕": "未孕",
    "非妊娠": "未孕",
    "非孕期": "未孕",
    "男性": "男性",
    "女性": "女性",
    "卵泡期": "卵泡期",
    "黄体期": "黄体期",
    "排卵期": "排卵期",
    "绝经后": "绝经后",
    "正常人群": "正常人群",
    "正常人": "正常人群",
    "普通人群": "正常人群",
}

UNIT_ALIASES = {"miu/ml": "mIU/ml", "miu/l": "mIU/L", "iu/l": "IU/L", "u/l": "U/L"}

# 同一份报告里既有男性也有女性范围时，这个应用默认按女性参考值展示。
FEMALE_LABELS = {
    "female", "女性", "卵泡期", "follicularphase", "排卵期", "ovulationphase",
    "黄体期", "lutealphase", "绝经后", "postmenopause", "menopause",
}

RANGE_PATTERN = re.compile(r"^(-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)$")
LIMIT_PATTERN = re.compile(r"^([<>≤≥]=?)(-?\d+(?:\.\d+)?)$")
WEEK_PATTERN = re.compile(r"^week(\d+)[-_](\d+)$")
FLAT_SPLIT_PATTERN = re.compile(r"[|｜;；]")
LABEL_VALUE_PATTERN = re.compile(r"^(.*?)[：:]\s*(.*)$")
SPACED_VALUE_PATTERN = re.compile(r"^(.+?)\s+([<>≤≥]?-?\d.*)$")
GLUED_VALUE_PATTERN = re.compile(r"^(.+?)([<>≤≥]-?\d+(?:\.\d+)?)$")
FLAT_WEEK_PATTERN = re.compile(r"^(\d+)[-~](\d+)周$")


@dataclass
class RefRange:
    label: str
    group: str
    text: str
    low: float | None = None
    high: float | None = None
    ga_from: int | None = None
    ga_to: int | None = None


@dataclass
class ParsedResult:
    name: str
    short_name: str | None
    item_code: str
    item_name: str
    category: str
    value_num: float | None
    value_text: str | None
    unit: str | None
    ranges: list[RefRange] = field(default_factory=list)


@dataclass
class ParsedReport:
    hospital: str | None
    hospital_second: str | None
    report_type: str | None
    report_date: date | None
    sampling_at: datetime | None
    received_at: datetime | None
    reported_at: datetime | None
    department: str | None
    doctor: str | None
    patient_name: str | None
    patient_type: str | None
    medical_record_no: str | None
    diagnosis: str | None
    sample_id: str | None
    sample_type: str | None
    tester: str | None
    reviewer: str | None
    summary: str | None
    results: list[ParsedResult]
    kind: str = "lab"
    exam_item: str | None = None
    instrument: str | None = None
    body: list[dict[str, str]] = field(default_factory=list)
    impressions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def normalize_key(text: str | None) -> str:
    if not text:
        return ""
    value = unicodedata.normalize("NFKC", str(text)).strip().lower()
    value = re.sub(r"[\s\u3000]+", "", value)
    return value.strip("△▲#*＊:：·-")


def clean_name(text: str | None) -> str:
    """去掉报告里用于标注自费/组合项目的符号，保留原文其余部分。"""
    value = unicodedata.normalize("NFKC", str(text or "")).strip()
    return value.lstrip("△▲#*＊ ").strip() or "未命名项目"


def resolve_item(name: str | None, short_name: str | None) -> tuple[str, str, str]:
    """返回 (item_code, 展示名, 分类)；未知项目用名称做稳定编码。"""
    for candidate in (short_name, name):
        code = ALIASES.get(normalize_key(candidate))
        if code:
            item = CATALOG_BY_CODE[code]
            return item.code, item.name, item.category
    display = clean_name(name or short_name)
    return f"x-{normalize_key(display)}"[:80], display, "其他"


def parse_bounds(text: str | None) -> tuple[float | None, float | None]:
    if not text:
        return None, None
    value = unicodedata.normalize("NFKC", str(text))
    for source in ("～", "~", "—", "–", "−", "－", "至"):
        value = value.replace(source, "-")
    value = re.sub(r"\s+", "", value)
    # 检验单常把区间写成 3.5--9.5，折叠成单个连字符再解析。
    value = re.sub(r"(?<=\d)-{2,}(?=-?\d)", "-", value)
    limit = LIMIT_PATTERN.match(value)
    if limit:
        number = float(limit.group(2))
        return (None, number) if limit.group(1)[0] in "<≤" else (number, None)
    span = RANGE_PATTERN.match(value)
    if span:
        low, high = float(span.group(1)), float(span.group(2))
        return (high, low) if low > high else (low, high)
    return None, None


def _range_from_key(path: list[str]) -> tuple[str, str, int | None, int | None]:
    """把 referenceRanges 里的键翻译成中文标签与孕周区间。"""
    key = normalize_key(path[-1])
    if key in {"referencerange", "参考范围", "参考值", "参考区间"}:
        return "", "other", None, None
    week = WEEK_PATTERN.match(key)
    if week:
        start, end = int(week.group(1)), int(week.group(2))
        # 「孕 1–10 周」覆盖 1w0d 到 10w6d；第 1 周之前也算进第一段。
        return f"孕 {start}–{end} 周", "pregnancy", 0 if start <= 1 else start * 7, end * 7 + 6
    if key in PREGNANCY_STAGES:
        label, low, high = PREGNANCY_STAGES[key]
        return label, "pregnancy", low, high
    if key in NON_PREGNANCY_LABELS:
        group = "female" if key in FEMALE_LABELS else "non_pregnancy"
        return NON_PREGNANCY_LABELS[key], group, None, None
    group = "pregnancy" if any(normalize_key(part) == "pregnancy" for part in path[:-1]) else "other"
    raw = str(path[-1]).strip()
    return (raw or "参考范围"), group, None, None


def _range_order(item: RefRange) -> tuple[int, int]:
    return (0 if item.group == "pregnancy" else 1, item.ga_from if item.ga_from is not None else 9999)


def _label_meta(label: str) -> tuple[str, str, int | None, int | None]:
    """扁平字符串里的标签（孕 1-10 周、卵泡期、未怀孕个体…）转成范围元数据。"""
    text = label.strip()
    key = normalize_key(text)
    week = FLAT_WEEK_PATTERN.match(key)
    if week:
        start, end = int(week.group(1)), int(week.group(2))
        return f"孕 {start}–{end} 周", "pregnancy", 0 if start <= 1 else start * 7, end * 7 + 6
    if key in PREGNANCY_STAGES:
        stage_label, low, high = PREGNANCY_STAGES[key]
        return stage_label, "pregnancy", low, high
    if key in {"未怀孕个体", "未孕", "非妊娠", "非孕期"}:
        return "未孕", "non_pregnancy", None, None
    if key in NON_PREGNANCY_LABELS:
        group = "female" if key in FEMALE_LABELS else "non_pregnancy"
        return NON_PREGNANCY_LABELS[key], group, None, None
    return text, "other", None, None


def _split_flat_part(part: str) -> tuple[str, str]:
    match = LABEL_VALUE_PATTERN.match(part)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    match = SPACED_VALUE_PATTERN.match(part)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    match = GLUED_VALUE_PATTERN.match(part)
    if match:
        return match.group(1).strip(), match.group(2).strip()
    low, high = parse_bounds(part)
    if low is not None or high is not None:
        return "", part
    return part, ""


def _flat_ranges(text: str) -> list[RefRange]:
    """解析「男性:0-0.64 | 女性: | 卵泡期:0-0.95」这种单行拼接的范围。"""
    ranges = []
    for part in (chunk.strip() for chunk in FLAT_SPLIT_PATTERN.split(text)):
        if not part:
            continue
        label, value = _split_flat_part(part)
        if not value:
            continue
        low, high = parse_bounds(value)
        if low is None and high is None:
            continue
        range_label, group, ga_from, ga_to = _label_meta(label)
        ranges.append(RefRange(range_label, group, value, low, high, ga_from, ga_to))
    if not ranges:
        low, high = parse_bounds(text)
        return [RefRange("", "other", text.strip(), low, high)]
    ranges.sort(key=_range_order)
    return ranges


def normalize_ranges(raw: Any) -> list[RefRange]:
    """接受报告原始嵌套结构、单行拼接字符串，也接受已归一化过的条目列表。"""
    if isinstance(raw, str):
        text = raw.strip()
        return _flat_ranges(text) if text else []
    ranges: list[RefRange] = []

    def visit(node: Any, path: list[str]) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                visit(value, [*path, str(key)])
            return
        if isinstance(node, (list, tuple)):
            for value in node:
                if isinstance(value, dict) and "text" in value:
                    ranges.append(RefRange(
                        label=str(value.get("label") or ""),
                        group=str(value.get("group") or "other"),
                        text=str(value.get("text") or ""),
                        low=_float_or_none(value.get("low")),
                        high=_float_or_none(value.get("high")),
                        ga_from=_int_or_none(value.get("ga_from")),
                        ga_to=_int_or_none(value.get("ga_to")),
                    ))
                else:
                    visit(value, path)
            return
        if node is None:
            return
        text = str(node).strip()
        if not text or not path:
            return
        label, group, ga_from, ga_to = _range_from_key(path)
        low, high = parse_bounds(text)
        ranges.append(RefRange(label, group, text, low, high, ga_from, ga_to))

    visit(raw, [])
    # 孕期范围排在前面，方便界面直接展示「当前孕周适用」的那条。
    ranges.sort(key=_range_order)
    return ranges


def pick_range(ranges: list[RefRange], ga_days: int | None) -> RefRange | None:
    pregnancy = [item for item in ranges if item.group == "pregnancy"]
    if pregnancy:
        if ga_days is not None:
            for item in pregnancy:
                if item.ga_from is not None and item.ga_from <= ga_days <= (item.ga_to or 0):
                    return item
        loose = [item for item in pregnancy if item.ga_from is None]
        return loose[0] if len(loose) == 1 else None
    # 没有孕期范围时优先用女性范围，其次才是唯一的通用范围。
    female = [
        item for item in ranges
        if item.group == "female" and (item.low is not None or item.high is not None)
    ]
    if female:
        return female[0]
    fallback = [item for item in ranges if item.low is not None or item.high is not None]
    return fallback[0] if len(fallback) == 1 else None


def evaluate(value_num: float | None, matched: RefRange | None) -> str:
    if value_num is None or matched is None:
        return FLAG_UNKNOWN
    if matched.low is not None and value_num < matched.low:
        return FLAG_LOW
    if matched.high is not None and value_num > matched.high:
        return FLAG_HIGH
    return FLAG_NORMAL


def range_text(item: RefRange) -> str:
    if item.text:
        return item.text
    if item.low is not None and item.high is not None:
        return f"{_number(item.low)}–{_number(item.high)}"
    if item.high is not None:
        return f"< {_number(item.high)}"
    if item.low is not None:
        return f"> {_number(item.low)}"
    return "—"


def _number(value: float) -> str:
    return f"{value:g}"


def _float_or_none(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _int_or_none(value: Any) -> int | None:
    number = _float_or_none(value)
    return int(number) if number is not None else None


def parse_local_datetime(value: Any) -> datetime | None:
    """解析医院单据上的本地时间（不带时区），保留原始时钟读数。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text = unicodedata.normalize("NFKC", str(value)).strip()
    text = text.replace("T", " ").replace("年", "-").replace("月", "-").replace("日", " ")
    text = re.sub(r"\s+", " ", text).strip()
    for pattern in (
        "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M",
        "%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M",
        "%Y/%m/%d", "%Y-%m-%d", "%Y.%m.%d",
    ):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def parse_value(raw: Any) -> tuple[float | None, str | None]:
    """数值结果返回 float；带比较符或文字的结果保留原文。"""
    if raw is None or raw == "":
        return None, None
    if isinstance(raw, bool):
        return None, str(raw)
    if isinstance(raw, (int, float)):
        return float(raw), None
    text = unicodedata.normalize("NFKC", str(raw)).strip()
    if not text:
        return None, None
    numeric = text.replace(",", "")
    comparator = re.fullmatch(r"([<>≤≥])(-?\d+(?:\.\d+)?)", numeric)
    if comparator:
        return float(comparator.group(2)), text
    try:
        return float(numeric), None
    except ValueError:
        return None, text


def normalize_unit(unit: Any) -> str | None:
    if unit is None or str(unit).strip() == "":
        return None
    text = unicodedata.normalize("NFKC", str(unit)).strip()
    return UNIT_ALIASES.get(text.lower(), text)


ULTRASOUND_SECTIONS = (
    ("method", "检查方式"),
    ("uterus", "子宫"),
    ("leftOvary", "左卵巢"),
    ("rightOvary", "右卵巢"),
    ("adnexa", "附件"),
    ("pelvicCavity", "盆腔"),
)

ULTRASOUND_FIELD_LABELS = {
    "position": "位置", "size": "大小", "morphology": "形态",
    "gestationalSac": "孕囊", "gestationalSacSize": "孕囊大小",
    "embryoLength": "胚胎长", "cervix": "宫颈", "lesion": "病灶",
    "length": "长径", "anteroposterior": "前后径", "transverse": "横径",
    "width": "宽", "height": "高",
}

RAW_SECTION_SPLIT = re.compile(r"(?=(?:子宫|附件|盆腔|宫颈|胎儿|其他)\s*[：:])")
RAW_SECTION_MATCH = re.compile(r"^([^：:]{1,12})[：:]\s*(.*)$", re.S)


def _hospital_names(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    report = payload.get("report") or {}
    raw = report.get("hospital") or payload.get("hospital")
    if isinstance(raw, dict):
        return (
            _text(raw.get("name1") or raw.get("name")),
            _text(raw.get("name2") or raw.get("branch")),
        )
    return _text(raw), None


def _flatten_ultrasound_value(value: Any) -> str:
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            text = _flatten_ultrasound_value(item)
            if text:
                parts.append(f"{ULTRASOUND_FIELD_LABELS.get(key, key)}：{text}")
        return "；".join(parts)
    if isinstance(value, (list, tuple)):
        return "、".join(filter(None, (_flatten_ultrasound_value(item) for item in value)))
    return _text(value) or ""


def _split_raw_description(text: str) -> list[dict[str, str]]:
    sections = []
    for part in (chunk.strip() for chunk in RAW_SECTION_SPLIT.split(text.strip())):
        if not part:
            continue
        match = RAW_SECTION_MATCH.match(part)
        if match:
            sections.append({"label": match.group(1).strip(), "text": match.group(2).strip()})
        else:
            sections.append({"label": "超声描述", "text": part})
    return sections


def _parse_ultrasound(payload: dict[str, Any]) -> ParsedReport:
    """超声报告没有检验项目，正文按段落保存，结论按条保存。"""
    report = payload.get("report") or {}
    patient = payload.get("patient") or {}
    process = payload.get("processInfo") or payload.get("process") or {}
    description = payload.get("ultrasoundDescription") or payload.get("ultrasound_description") or {}
    if not isinstance(report, dict) or not isinstance(patient, dict) or not isinstance(description, dict):
        raise ValueError("超声报告结构无法识别，请确认 JSON 来自检查单解析工具。")

    raw_text = _text(description.get("rawText") or description.get("raw_text"))
    body = []
    if raw_text:
        # 有原文时优先保留原文，并按「子宫：/附件：/盆腔：」拆段。
        body = _split_raw_description(raw_text)
    else:
        for key, label in ULTRASOUND_SECTIONS:
            value = _flatten_ultrasound_value(description.get(key))
            if value:
                body.append({"label": label, "text": value})
        known = {key for key, _ in ULTRASOUND_SECTIONS} | {"rawText", "raw_text"}
        for key, raw in description.items():
            if key in known:
                continue
            value = _flatten_ultrasound_value(raw)
            if value:
                body.append({"label": str(key).strip() or "描述", "text": value})
    impressions = [
        str(item).strip()
        for item in (payload.get("ultrasoundImpression") or payload.get("ultrasound_impression") or [])
        if str(item).strip()
    ]
    if not body and not impressions:
        raise ValueError("这份超声报告里没有描述或结论。")

    hospital, hospital_second = _hospital_names(payload)
    examination = payload.get("examination") or {}
    examination_time = parse_local_datetime(
        report.get("examinationTime") or report.get("examination_time")
    )
    registration = parse_local_datetime(process.get("registrationTime"))
    sampling_at = examination_time or registration
    reported = parse_local_datetime(process.get("reportTime"))
    report_date = (sampling_at or reported).date() if (sampling_at or reported) else None
    warnings = []
    if report_date is None:
        warnings.append("没有读到检查日期，请手动选择报告日期。")

    diagnosing = _text(process.get("diagnosingDoctor") or process.get("diagnosing_doctor"))
    examiner = _text(process.get("examiner"))
    recorder = _text(process.get("recorder"))
    reviewer = _text(process.get("reviewDoctor") or process.get("reviewer"))
    doctor = diagnosing or examiner or reviewer
    device = _text(patient.get("instrument") or examination.get("device"))
    frequency = _text(examination.get("frequency"))
    instrument = " · ".join(part for part in (device, frequency) if part) or None

    return ParsedReport(
        hospital=hospital, hospital_second=hospital_second,
        report_type=_text(report.get("reportTitle") or report.get("reportType")) or "超声检查报告",
        report_date=report_date, sampling_at=sampling_at, received_at=None, reported_at=reported,
        department=_text(patient.get("department")),
        doctor=doctor,
        patient_name=_text(patient.get("name")),
        patient_type=_text(patient.get("patientType")),
        medical_record_no=_text(patient.get("outpatientNo") or patient.get("medicalRecordNo")),
        diagnosis=_text(patient.get("diagnosis")),
        sample_id=_text(report.get("ultrasoundId") or report.get("sampleId")),
        sample_type=None,
        tester=examiner or diagnosing, reviewer=recorder or reviewer,
        summary=None, results=[],
        kind="ultrasound",
        exam_item=_text(patient.get("examItem") or examination.get("item")),
        instrument=instrument,
        body=body, impressions=impressions, warnings=warnings,
    )


def parse_payload(payload: dict[str, Any]) -> ParsedReport:
    """把解析工具给出的 JSON 转成报告草稿，字段缺失时留空而不是报错。"""
    if payload.get("ultrasoundDescription") or payload.get("ultrasoundImpression"):
        return _parse_ultrasound(payload)
    report = payload.get("report") or {}
    patient = payload.get("patient") or {}
    specimen = payload.get("specimen") or {}
    process = payload.get("processInfo") or payload.get("process") or {}
    if not isinstance(report, dict) or not isinstance(patient, dict):
        raise ValueError("报告结构无法识别，请确认 JSON 来自检查单解析工具。")

    hospital, hospital_second = _hospital_names(payload)

    entries = payload.get("testResults") or payload.get("results") or payload.get("items") or []
    if not isinstance(entries, list):
        raise ValueError("结果列表格式无法识别。")
    results = []
    warnings = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = _text(entry.get("name")) or _text(entry.get("itemName")) or ""
        short_name = _text(entry.get("shortName") or entry.get("short_name") or entry.get("abbr"))
        value_num, value_text = parse_value(entry.get("result", entry.get("value")))
        item_code, item_name, category = resolve_item(name, short_name)
        ranges = normalize_ranges(
            entry.get("referenceRanges") or entry.get("reference_ranges")
            or entry.get("referenceRange") or entry.get("reference_range")
            or entry.get("ranges")
        )
        if not ranges:
            warnings.append(f"「{item_name}」没有参考范围，只记录数值。")
        elif all(item.low is None and item.high is None for item in ranges):
            warnings.append(f"「{item_name}」的参考范围无法解析，只记录数值。")
        results.append(ParsedResult(
            name=clean_name(name or short_name), short_name=short_name,
            item_code=item_code, item_name=item_name, category=category,
            value_num=value_num, value_text=value_text,
            unit=normalize_unit(entry.get("unit")), ranges=ranges,
        ))
    if not results:
        raise ValueError("这份 JSON 里没有检验项目。")

    sampling_at = parse_local_datetime(
        specimen.get("samplingTime") or payload.get("samplingTime") or report.get("samplingTime")
    )
    report_date = _parse_date(payload.get("reportDate") or report.get("reportDate") or report.get("date"))
    if report_date is None and sampling_at is not None:
        report_date = sampling_at.date()
    if report_date is None:
        warnings.append("没有读到采样日期，请手动选择报告日期。")

    test_type = _text(report.get("testType"))
    if test_type:
        # 解析工具偶尔把项目名截成「…(TGAb...」，补回省略号和缺失的右括号。
        test_type = re.sub(r"(?:\.{2,}|…+)\s*$", "", test_type).strip()
        if test_type.count("（") > test_type.count("）"):
            test_type = f"{test_type}）"
        if test_type.count("(") > test_type.count(")"):
            test_type = f"{test_type})"
        if not test_type or len(test_type) > 32:
            test_type = None

    return ParsedReport(
        hospital=hospital,
        hospital_second=hospital_second,
        report_type=_text(
            test_type or report.get("reportType")
            or report.get("reportTitle") or report.get("type")
        ),
        report_date=report_date,
        sampling_at=sampling_at,
        received_at=parse_local_datetime(process.get("receiveTime")),
        reported_at=parse_local_datetime(process.get("reportTime")),
        department=_text(patient.get("department")),
        doctor=_text(patient.get("doctor") or report.get("doctor")),
        patient_name=_text(patient.get("name")),
        patient_type=_text(patient.get("patientType")),
        medical_record_no=_text(patient.get("medicalRecordNo")),
        diagnosis=_text(patient.get("diagnosis")),
        sample_id=_text(report.get("sampleId")),
        sample_type=_text(specimen.get("type")),
        tester=_text(process.get("tester")),
        reviewer=_text(process.get("reviewer")),
        summary=_text(payload.get("remarks") or report.get("remarks") or specimen.get("remark")),
        results=results,
        warnings=warnings,
    )


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    parsed = parse_local_datetime(value)
    return parsed.date() if parsed else None


def sort_items(items: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """facets 输出顺序：常见项目分类靠前，其余按名称。"""
    order: dict[str, int] = {}
    for item in CATALOG:
        order.setdefault(item.category, len(order))
    return sorted(items, key=lambda item: (order.get(item[2], 99), item[1]))
