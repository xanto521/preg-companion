"""检验报告：导入解析结果、时间线查询与多维筛选。"""

import json
from collections import defaultdict
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, PositiveInt, field_validator, model_validator
from sqlalchemy import Text, cast, delete, func, or_, select
from starlette.datastructures import UploadFile

from app.api.attachment_requests import (
    attachment_response, attachment_root, check_upload, store_attachment as store_owner_attachment,
)
from app.api.auth import require_recorder
from app.db.connection import start_write
from app.db.models import Attachment, LabReport, LabResult, Pregnancy, utc_now
from app.db.session import Database
from app.domain.gestation import gestational_days
from app.domain.lab_reports import (
    CATALOG_BY_CODE, FLAG_HIGH, FLAG_LABELS, FLAG_LOW, ParsedResult, RefRange,
    evaluate, normalize_ranges, parse_bounds, parse_payload, pick_range, range_text,
    resolve_item, sort_items,
)
from app.domain.pregnancy import current_pregnancy

router = APIRouter(tags=["lab reports"], dependencies=[Depends(require_recorder)])
AttachmentKind = Literal["report", "other"]
ATTACHMENT_KINDS = {"report", "other"}
MAX_RAW_BYTES = 256_000
HISTORY_LIMIT = 12


class RangeInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = Field(default="参考范围", max_length=40)
    group: Literal["pregnancy", "female", "non_pregnancy", "other"] = "other"
    text: str = Field(default="", max_length=80)
    low: FiniteFloat | None = None
    high: FiniteFloat | None = None
    ga_from: int | None = Field(default=None, ge=0, le=320)
    ga_to: int | None = Field(default=None, ge=0, le=320)


class BodySection(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    label: str = Field(min_length=1, max_length=40)
    text: str = Field(min_length=1, max_length=4000)


class ResultInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    short_name: str | None = Field(default=None, max_length=100)
    value_num: FiniteFloat | None = None
    value_text: str | None = Field(default=None, max_length=100)
    unit: str | None = Field(default=None, max_length=40)
    ranges: list[RangeInput] = Field(default_factory=list, max_length=30)


class ReportInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    report_date: date
    kind: Literal["lab", "ultrasound"] = "lab"
    report_type: str | None = Field(default=None, max_length=60)
    exam_item: str | None = Field(default=None, max_length=120)
    instrument: str | None = Field(default=None, max_length=120)
    body: list[BodySection] = Field(default_factory=list, max_length=20)
    impressions: list[str] = Field(default_factory=list, max_length=20)
    hospital: str | None = Field(default=None, max_length=150)
    hospital_second: str | None = Field(default=None, max_length=150)
    department: str | None = Field(default=None, max_length=100)
    doctor: str | None = Field(default=None, max_length=100)
    patient_name: str | None = Field(default=None, max_length=60)
    patient_type: str | None = Field(default=None, max_length=40)
    medical_record_no: str | None = Field(default=None, max_length=60)
    diagnosis: str | None = Field(default=None, max_length=100)
    sample_id: str | None = Field(default=None, max_length=60)
    sample_type: str | None = Field(default=None, max_length=40)
    sampling_at: datetime | None = None
    received_at: datetime | None = None
    reported_at: datetime | None = None
    tester: str | None = Field(default=None, max_length=60)
    reviewer: str | None = Field(default=None, max_length=60)
    summary: str | None = Field(default=None, max_length=4000)
    viewer_visible: bool = True
    viewer_note: str | None = Field(default=None, max_length=2000)
    results: list[ResultInput] = Field(default_factory=list, max_length=80)
    raw: dict[str, Any] | None = None

    @field_validator("impressions")
    @classmethod
    def trim_impressions(cls, values: list[str]) -> list[str]:
        return [value.strip()[:200] for value in values if value.strip()]

    @model_validator(mode="after")
    def validate_local_time(self) -> "ReportInput":
        for field in ("sampling_at", "received_at", "reported_at"):
            value = getattr(self, field)
            if value is not None and value.tzinfo is not None:
                raise ValueError("请填写单据上的当地时间。")
        return self

    @model_validator(mode="after")
    def validate_kind(self) -> "ReportInput":
        if self.kind == "lab" and not self.results:
            raise ValueError("检验报告至少需要一个检验项目。")
        if self.kind == "ultrasound" and self.results:
            raise ValueError("超声报告不需要检验项目。")
        return self


class ReportEdit(ReportInput):
    version: PositiveInt


class HistoryPoint(BaseModel):
    report_id: int
    day: date
    value: float | None
    value_text: str | None
    flag: str


class RangeOut(BaseModel):
    label: str
    group: str
    text: str
    low: float | None
    high: float | None
    ga_from: int | None
    ga_to: int | None


class ResultOut(BaseModel):
    name: str
    short_name: str | None
    item_code: str
    item_name: str
    category: str
    value_num: float | None
    value_text: str | None
    unit: str | None
    ranges: list[RangeOut]
    matched_index: int | None
    flag: str
    flag_label: str
    reference: str
    reference_label: str | None
    history: list[HistoryPoint] = Field(default_factory=list)


class AttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    filename: str | None
    mime: str | None
    size_bytes: int | None


class ReportSummary(BaseModel):
    id: int
    version: int
    report_date: date
    ga_days: int | None
    kind: str
    report_type: str | None
    exam_item: str | None
    impressions: list[str]
    hospital: str | None
    hospital_second: str | None
    doctor: str | None
    department: str | None
    sample_id: str | None
    viewer_visible: bool
    result_count: int
    attention_count: int
    results_preview: list[ResultOut]
    attachments: list[AttachmentOut]
    image_id: int | None


class ReportDetail(ReportSummary):
    instrument: str | None
    body: list[BodySection]
    patient_name: str | None
    patient_type: str | None
    medical_record_no: str | None
    diagnosis: str | None
    sample_type: str | None
    sampling_at: datetime | None
    received_at: datetime | None
    reported_at: datetime | None
    tester: str | None
    reviewer: str | None
    summary: str | None
    viewer_note: str | None
    results: list[ResultOut]
    updated_at: datetime


class ReportPage(BaseModel):
    total: int
    items: list[ReportSummary]


class FacetValue(BaseModel):
    value: str
    label: str
    count: int
    category: str | None = None


class Facets(BaseModel):
    hospitals: list[FacetValue]
    doctors: list[FacetValue]
    items: list[FacetValue]
    report_types: list[FacetValue]


class PreviewRequest(BaseModel):
    payload: Any
    report_date: date | None = None


class ReportDraft(BaseModel):
    report_date: date | None
    ga_days: int | None
    kind: str
    report_type: str | None
    exam_item: str | None
    instrument: str | None
    body: list[BodySection]
    impressions: list[str]
    hospital: str | None
    hospital_second: str | None
    department: str | None
    doctor: str | None
    patient_name: str | None
    patient_type: str | None
    medical_record_no: str | None
    diagnosis: str | None
    sample_id: str | None
    sample_type: str | None
    sampling_at: datetime | None
    received_at: datetime | None
    reported_at: datetime | None
    tester: str | None
    reviewer: str | None
    summary: str | None
    results: list[ResultOut]
    warnings: list[str]
    duplicate_id: int | None


def find_report(db: Database, report_id: int) -> LabReport:
    report = db.get(LabReport, report_id)
    if not report or report.deleted_at is not None:
        raise HTTPException(404, "这份检查报告不存在。")
    return report


def report_results(db: Database, report_ids: list[int]) -> dict[int, list[LabResult]]:
    grouped: dict[int, list[LabResult]] = defaultdict(list)
    if not report_ids:
        return grouped
    for result in db.scalars(
        select(LabResult).where(LabResult.report_id.in_(report_ids))
        .order_by(LabResult.report_id, LabResult.position, LabResult.id)
    ):
        grouped[result.report_id].append(result)
    return grouped


def report_attachments(db: Database, report_ids: list[int]) -> dict[int, list[Attachment]]:
    grouped: dict[int, list[Attachment]] = defaultdict(list)
    if not report_ids:
        return grouped
    for attachment in db.scalars(
        select(Attachment).where(
            Attachment.owner_type == "lab_report", Attachment.owner_id.in_(report_ids),
        ).order_by(Attachment.id)
    ):
        grouped[attachment.owner_id].append(attachment)
    return grouped


def display_identity(item_code: str, name: str, short_name: str | None) -> tuple[str, str]:
    item = CATALOG_BY_CODE.get(item_code)
    if item is not None:
        return item.name, item.category
    _, item_name, category = resolve_item(name, short_name)
    return item_name, category


def build_result(
    *, name: str, short_name: str | None, item_code: str, value_num: float | None,
    value_text: str | None, unit: str | None, ranges: list[RefRange], ga_days: int | None,
    history: list[HistoryPoint] | None = None,
) -> ResultOut:
    item_name, category = display_identity(item_code, name, short_name)
    matched = pick_range(ranges, ga_days)
    flag = evaluate(value_num, matched)
    return ResultOut(
        name=name, short_name=short_name, item_code=item_code, item_name=item_name, category=category,
        value_num=value_num, value_text=value_text, unit=unit,
        ranges=[RangeOut(**range.__dict__) for range in ranges],
        matched_index=next((index for index, item in enumerate(ranges) if item is matched), None),
        flag=flag, flag_label=FLAG_LABELS[flag],
        reference=range_text(matched) if matched else "—",
        reference_label=(matched.label or None) if matched else None,
        history=history or [],
    )


def result_out(result: LabResult, ga_days: int | None, history: list[HistoryPoint] | None = None) -> ResultOut:
    return build_result(
        name=result.name, short_name=result.short_name, item_code=result.item_code,
        value_num=result.value_num, value_text=result.value_text, unit=result.unit,
        ranges=normalize_ranges(result.ranges), ga_days=ga_days, history=history,
    )


def report_ga(pregnancy: Pregnancy | None, report: LabReport) -> int | None:
    if pregnancy is None:
        return report.ga_days
    return gestational_days(pregnancy.edd_date, report.report_date)


def summarize(
    report: LabReport, results: list[LabResult], attachments: list[Attachment], ga_days: int | None,
) -> ReportSummary:
    views = [result_out(result, ga_days) for result in results]
    image = next((item for item in attachments if (item.mime or "").startswith("image/")), None)
    return ReportSummary(
        id=report.id, version=report.version, report_date=report.report_date, ga_days=ga_days,
        kind=report.kind, exam_item=report.exam_item, impressions=report.impressions or [],
        report_type=report.report_type, hospital=report.hospital, hospital_second=report.hospital_second,
        doctor=report.doctor, department=report.department, sample_id=report.sample_id,
        viewer_visible=report.viewer_visible, result_count=len(views),
        attention_count=sum(1 for view in views if view.flag in (FLAG_HIGH, FLAG_LOW)),
        results_preview=views[:4],
        attachments=[AttachmentOut.model_validate(item) for item in attachments],
        image_id=image.id if image else None,
    )


def history_by_item(
    db: Database, pregnancy: Pregnancy | None, codes: set[str],
) -> dict[str, list[HistoryPoint]]:
    if not codes or pregnancy is None:
        return {}
    rows = db.execute(
        select(LabResult, LabReport.report_date, LabReport.id)
        .join(LabReport, LabReport.id == LabResult.report_id)
        .where(
            LabReport.pregnancy_id == pregnancy.id, LabReport.deleted_at.is_(None),
            LabResult.item_code.in_(codes),
        )
        .order_by(LabReport.report_date, LabReport.id, LabResult.position)
    ).all()
    grouped: dict[str, list[HistoryPoint]] = defaultdict(list)
    for result, day, report_id in rows:
        ga_days = gestational_days(pregnancy.edd_date, day)
        matched = pick_range(normalize_ranges(result.ranges), ga_days)
        grouped[result.item_code].append(HistoryPoint(
            report_id=report_id, day=day, value=result.value_num, value_text=result.value_text,
            flag=evaluate(result.value_num, matched),
        ))
    return {code: points[-HISTORY_LIMIT:] for code, points in grouped.items()}


def detail(db: Database, report: LabReport, pregnancy: Pregnancy | None) -> ReportDetail:
    results = report_results(db, [report.id]).get(report.id, [])
    attachments = report_attachments(db, [report.id]).get(report.id, [])
    ga_days = report_ga(pregnancy, report)
    history = history_by_item(db, pregnancy, {result.item_code for result in results})
    summary = summarize(report, results, attachments, ga_days)
    return ReportDetail(
        **summary.model_dump(),
        instrument=report.instrument,
        body=[BodySection(**item) for item in report.body or []],
        patient_name=report.patient_name, patient_type=report.patient_type,
        medical_record_no=report.medical_record_no, diagnosis=report.diagnosis,
        sample_type=report.sample_type, sampling_at=report.sampling_at,
        received_at=report.received_at, reported_at=report.reported_at,
        tester=report.tester, reviewer=report.reviewer,
        summary=report.summary, viewer_note=report.viewer_note, updated_at=report.updated_at,
        results=[result_out(result, ga_days, history.get(result.item_code)) for result in results],
    )


def clean_ranges(ranges: list[RangeInput]) -> list[dict[str, Any]]:
    cleaned = []
    for item in ranges:
        low, high = item.low, item.high
        if low is None and high is None:
            low, high = parse_bounds(item.text)
        cleaned.append({
            "label": item.label, "group": item.group, "text": item.text,
            "low": low, "high": high, "ga_from": item.ga_from, "ga_to": item.ga_to,
        })
    return cleaned


def apply_payload(report: LabReport, payload: ReportInput, db: Database, pregnancy: Pregnancy) -> None:
    if payload.raw is not None and len(json.dumps(payload.raw, ensure_ascii=False)) > MAX_RAW_BYTES:
        raise HTTPException(422, "原始 JSON 过大，请只保留解析结果。")
    for key, value in payload.model_dump(exclude={"results", "raw", "version", "body"}).items():
        setattr(report, key, value)
    report.body = [item.model_dump() for item in payload.body] or None
    report.ga_days = gestational_days(pregnancy.edd_date, payload.report_date)
    if payload.raw is not None:
        report.raw = payload.raw
    db.add(report)
    db.flush()
    for position, item in enumerate(payload.results):
        item_code, _, _ = resolve_item(item.name, item.short_name)
        db.add(LabResult(
            report_id=report.id, position=position, item_code=item_code, name=item.name,
            short_name=item.short_name, value_num=item.value_num, value_text=item.value_text,
            unit=item.unit, ranges=clean_ranges(item.ranges),
        ))
    db.flush()


def find_duplicate(
    db: Database, pregnancy_id: int, report_date: date, hospital: str | None,
    sample_id: str | None, item_codes: set[str] | None = None,
) -> int | None:
    query = select(LabReport.id).where(
        LabReport.pregnancy_id == pregnancy_id, LabReport.deleted_at.is_(None),
        LabReport.report_date == report_date,
    )
    if sample_id:
        query = query.where(LabReport.sample_id == sample_id)
    else:
        query = query.where(func.coalesce(LabReport.hospital, "") == (hospital or ""))
    candidates = list(db.scalars(query.order_by(LabReport.id).limit(5)))
    if not item_codes:
        return candidates[0] if candidates else None
    # 同一次采血可能拆成多张单子（激素、甲功…），项目有重叠才算重复。
    for candidate in candidates:
        existing = set(db.scalars(
            select(LabResult.item_code).where(LabResult.report_id == candidate)
        ))
        if existing & item_codes:
            return candidate
    return None


def assert_version(report: LabReport, version: int) -> None:
    if report.version != version:
        raise HTTPException(409, "报告已更新，请重新打开后再操作。")


@router.post("/lab-reports/preview")
def preview_report(payload: PreviewRequest, db: Database) -> ReportDraft:
    raw = payload.payload
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(422, "JSON 格式有误，请检查粘贴内容。") from exc
    if not isinstance(raw, dict):
        raise HTTPException(422, "请粘贴解析后的 JSON 对象。")
    try:
        parsed = parse_payload(raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    pregnancy = current_pregnancy(db)
    report_date = payload.report_date or parsed.report_date
    ga_days = gestational_days(pregnancy.edd_date, report_date) if pregnancy and report_date else None
    warnings = list(parsed.warnings)
    duplicate_id = None
    if pregnancy and report_date:
        duplicate_id = find_duplicate(
            db, pregnancy.id, report_date, parsed.hospital, parsed.sample_id,
            {item.item_code for item in parsed.results},
        )
        if duplicate_id:
            warnings.append("同一天已有相同的报告，保存后会多出一条记录。")
    results = [_preview_result(item, ga_days) for item in parsed.results]
    return ReportDraft(
        report_date=report_date, ga_days=ga_days,
        kind=parsed.kind, exam_item=parsed.exam_item, instrument=parsed.instrument,
        body=[BodySection(**item) for item in parsed.body], impressions=parsed.impressions,
        report_type=parsed.report_type,
        hospital=parsed.hospital, hospital_second=parsed.hospital_second, department=parsed.department,
        doctor=parsed.doctor, patient_name=parsed.patient_name, patient_type=parsed.patient_type,
        medical_record_no=parsed.medical_record_no, diagnosis=parsed.diagnosis,
        sample_id=parsed.sample_id, sample_type=parsed.sample_type, sampling_at=parsed.sampling_at,
        received_at=parsed.received_at, reported_at=parsed.reported_at,
        tester=parsed.tester, reviewer=parsed.reviewer, summary=parsed.summary,
        results=results, warnings=warnings, duplicate_id=duplicate_id,
    )


def _preview_result(item: ParsedResult, ga_days: int | None) -> ResultOut:
    return build_result(
        name=item.name, short_name=item.short_name, item_code=item.item_code,
        value_num=item.value_num, value_text=item.value_text, unit=item.unit,
        ranges=item.ranges, ga_days=ga_days,
    )


@router.post("/lab-reports", status_code=201)
def create_report(payload: ReportInput, db: Database) -> ReportDetail:
    start_write(db)
    pregnancy = current_pregnancy(db)
    if pregnancy is None:
        raise HTTPException(409, "请先设置预产期。")
    report = LabReport(pregnancy_id=pregnancy.id, report_date=payload.report_date)
    apply_payload(report, payload, db, pregnancy)
    db.commit()
    return detail(db, report, pregnancy)


@router.get("/lab-reports")
def list_reports(
    db: Database,
    date_from: date | None = None,
    date_to: date | None = None,
    item: Annotated[list[str], Query()] = [],
    hospital: Annotated[list[str], Query()] = [],
    doctor: Annotated[list[str], Query()] = [],
    report_type: Annotated[list[str], Query()] = [],
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReportPage:
    pregnancy = current_pregnancy(db)
    if pregnancy is None:
        return ReportPage(total=0, items=[])
    query = select(LabReport).where(
        LabReport.pregnancy_id == pregnancy.id, LabReport.deleted_at.is_(None),
    )
    if date_from:
        query = query.where(LabReport.report_date >= date_from)
    if date_to:
        query = query.where(LabReport.report_date <= date_to)
    if hospital:
        query = query.where(or_(
            LabReport.hospital.in_(hospital), LabReport.hospital_second.in_(hospital),
        ))
    if doctor:
        query = query.where(LabReport.doctor.in_(doctor))
    if report_type:
        query = query.where(LabReport.report_type.in_(report_type))
    if item:
        codes = [code for code in item if not code.startswith("exam:")]
        exams = [code.removeprefix("exam:") for code in item if code.startswith("exam:")]
        matches = []
        if codes:
            matches.append(LabReport.id.in_(
                select(LabResult.report_id).where(LabResult.item_code.in_(codes))
            ))
        if exams:
            matches.append(LabReport.exam_item.in_(exams))
        if matches:
            query = query.where(or_(*matches))
    if q and q.strip():
        keyword = f"%{q.strip()}%"
        query = query.where(or_(
            LabReport.hospital.like(keyword), LabReport.hospital_second.like(keyword),
            LabReport.doctor.like(keyword), LabReport.department.like(keyword),
            LabReport.sample_id.like(keyword), LabReport.summary.like(keyword),
            LabReport.exam_item.like(keyword), LabReport.report_type.like(keyword),
            cast(LabReport.impressions, Text).like(keyword), cast(LabReport.body, Text).like(keyword),
            LabReport.id.in_(select(LabResult.report_id).where(LabResult.name.like(keyword))),
        ))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    reports = list(db.scalars(
        query.order_by(LabReport.report_date.desc(), LabReport.sampling_at.desc(), LabReport.id.desc())
        .offset(offset).limit(limit)
    ))
    ids = [report.id for report in reports]
    results = report_results(db, ids)
    attachments = report_attachments(db, ids)
    return ReportPage(total=total, items=[
        summarize(report, results.get(report.id, []), attachments.get(report.id, []),
                  report_ga(pregnancy, report))
        for report in reports
    ])


@router.get("/lab-reports/facets")
def list_facets(
    db: Database, date_from: date | None = None, date_to: date | None = None,
) -> Facets:
    pregnancy = current_pregnancy(db)
    if pregnancy is None:
        return Facets(hospitals=[], doctors=[], items=[], report_types=[])
    query = select(LabReport.id, LabReport.hospital, LabReport.hospital_second, LabReport.doctor, LabReport.report_type).where(
        LabReport.pregnancy_id == pregnancy.id, LabReport.deleted_at.is_(None),
    )
    if date_from:
        query = query.where(LabReport.report_date >= date_from)
    if date_to:
        query = query.where(LabReport.report_date <= date_to)
    rows = db.execute(query).all()
    hospitals: dict[str, int] = defaultdict(int)
    doctors: dict[str, int] = defaultdict(int)
    report_types: dict[str, int] = defaultdict(int)
    for _, primary, second, doctor, report_type in rows:
        for name in {primary, second}:
            if name:
                hospitals[name] += 1
        if doctor:
            doctors[doctor] += 1
        if report_type:
            report_types[report_type] += 1

    item_counts: dict[str, int] = defaultdict(int)
    item_labels: dict[str, str] = {}
    item_categories: dict[str, str] = {}
    seen_reports: dict[str, set[int]] = defaultdict(set)
    report_ids = [row[0] for row in rows]
    for report_id, exam_item in db.execute(
        select(LabReport.id, LabReport.exam_item)
        .where(LabReport.id.in_(report_ids), LabReport.exam_item.is_not(None))
    ).all():
        code = f"exam:{exam_item}"
        if report_id in seen_reports[code]:
            continue
        seen_reports[code].add(report_id)
        item_counts[code] += 1
        item_labels.setdefault(code, exam_item)
        item_categories.setdefault(code, "超声")
    if report_ids:
        for item_code, name, short_name, report_id in db.execute(
            select(LabResult.item_code, LabResult.name, LabResult.short_name, LabResult.report_id)
            .where(LabResult.report_id.in_(report_ids))
        ).all():
            if report_id in seen_reports[item_code]:
                continue
            seen_reports[item_code].add(report_id)
            item_counts[item_code] += 1
            item_name, category = display_identity(item_code, name, short_name)
            item_labels.setdefault(item_code, item_name)
            item_categories.setdefault(item_code, category)

    def sorted_facets(counts: dict[str, int]) -> list[FacetValue]:
        return [
            FacetValue(value=value, label=value, count=count)
            for value, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        ]

    items = [
        FacetValue(value=code, label=label, count=item_counts[code], category=item_categories[code])
        for code, label, category in sort_items([
            (code, label, item_categories[code]) for code, label in item_labels.items()
        ])
    ]
    return Facets(
        hospitals=sorted_facets(hospitals), doctors=sorted_facets(doctors),
        items=items, report_types=sorted_facets(report_types),
    )


@router.get("/lab-reports/{report_id}")
def read_report(report_id: int, db: Database) -> ReportDetail:
    report = find_report(db, report_id)
    return detail(db, report, current_pregnancy(db))


@router.put("/lab-reports/{report_id}")
def edit_report(report_id: int, payload: ReportEdit, db: Database) -> ReportDetail:
    start_write(db)
    report = find_report(db, report_id)
    assert_version(report, payload.version)
    pregnancy = db.get(Pregnancy, report.pregnancy_id)
    if pregnancy is None:
        raise HTTPException(409, "找不到这份报告所属的孕期。")
    db.execute(delete(LabResult).where(LabResult.report_id == report.id))
    report.version += 1
    apply_payload(report, payload, db, pregnancy)
    db.commit()
    return detail(db, report, pregnancy)


@router.delete("/lab-reports/{report_id}", status_code=204)
def delete_report(report_id: int, version: PositiveInt, db: Database) -> None:
    start_write(db)
    report = find_report(db, report_id)
    assert_version(report, version)
    report.deleted_at = utc_now()
    report.version += 1
    db.commit()


@router.post("/lab-reports/{report_id}/attachments", status_code=201)
async def upload_attachment(
    report_id: int, request: Request, db: Database,
) -> AttachmentOut:
    check_upload(request)
    async with request.form(max_files=1, max_fields=1, max_part_size=1024) as form:
        upload = form.get("file")
        kind = form.get("kind", "report")
        if not isinstance(upload, UploadFile) or not isinstance(kind, str) or kind not in ATTACHMENT_KINDS:
            raise HTTPException(422, "请选择附件和正确的附件类型。")
        attachment = await run_in_threadpool(
            _store_attachment, report_id, kind, upload, attachment_root(request), db,
        )
    return AttachmentOut.model_validate(attachment)


def _store_attachment(report_id: int, kind: AttachmentKind, upload: UploadFile, root, db: Database) -> Attachment:
    start_write(db)
    report = find_report(db, report_id)
    attachment = store_owner_attachment(
        db, root, owner_type="lab_report", owner_id=report.id, kind=kind, upload=upload,
    )
    db.commit()
    return attachment


@router.get("/lab-reports/{report_id}/attachments/{attachment_id}")
def download_attachment(
    report_id: int, attachment_id: int, request: Request, db: Database, inline: bool = False,
) -> FileResponse:
    find_report(db, report_id)
    attachment = db.scalar(
        select(Attachment).where(
            Attachment.id == attachment_id, Attachment.owner_type == "lab_report",
            Attachment.owner_id == report_id,
        )
    )
    if attachment is None:
        raise HTTPException(404, "附件不存在。")
    return attachment_response(request, attachment, inline=inline)
