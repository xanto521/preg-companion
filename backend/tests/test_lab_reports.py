import json
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.lab_reports import (
    BodySection, RangeInput, ReportInput, ResultInput, detail, find_duplicate, list_facets,
    list_reports, summarize,
)
from app.db.connection import create_sqlite_engine
from app.db.models import Attachment, Base, LabReport, LabResult, Pregnancy
from app.domain.gestation import gestational_days
from app.domain.lab_reports import (
    CATALOG_BY_CODE, FLAG_HIGH, FLAG_LOW, FLAG_NORMAL, evaluate, normalize_ranges,
    parse_bounds, parse_payload, pick_range, resolve_item,
)

SAMPLE = {
    "report": {
        "hospital": {"name1": "上海市第八人民医院", "name2": "上海市第六人民医院 徐汇分院"},
        "reportType": "检验报告单", "sampleId": "15",
    },
    "patient": {
        "name": "屈培君", "gender": "女", "age": 36, "patientType": "门诊",
        "medicalRecordNo": "E500B88A5", "department": "早孕门诊", "diagnosis": "妊娠状态", "doctor": "章烨",
    },
    "specimen": {"type": "血清", "samplingTime": "2026/11/13 8:53:47"},
    "testResults": [
        {
            "name": "△β绒毛膜促性腺激素", "shortName": "HCG", "result": 353.06, "unit": "mIU/ml",
            "referenceRanges": {
                "nonPregnant": "<5.0",
                "pregnancy": {"week1-10": "202-231000", "week11-15": "22536-234990", "week16-22": "8007-50064"},
            },
        },
        {
            "name": "#孕酮", "shortName": "Progesterone", "result": 54.60, "unit": "nmol/L",
            "referenceRanges": {
                "male": "0-0.64",
                "female": {"follicularPhase": "0-0.95", "lutealPhase": "3.82-50.56", "postMenopause": "0-0.64"},
                "pregnancy": {"earlyPregnancy": "8.90-468.41", "midPregnancy": "71.55-303.05"},
            },
        },
    ],
    "processInfo": {
        "receiveTime": "2026/11/13 9:15:38", "reportTime": "2026/11/13 11:59:53",
        "tester": "蒋明明", "reviewer": "徐旻一",
    },
}

HCG_RANGES = {"nonPregnant": "<5.0", "pregnancy": {"week1-10": "202-231000", "week11-15": "22536-234990"}}
PROGESTERONE_RANGES = {"pregnancy": {"earlyPregnancy": "8.90-468.41", "midPregnancy": "71.55-303.05"}}
CBC_FIXTURE = Path(__file__).parent / "fixtures" / "lab_report_cbc.json"
LABELLED_FIXTURE = Path(__file__).parent / "fixtures" / "lab_report_labelled_ranges.json"
THYROID_FIXTURE = Path(__file__).parent / "fixtures" / "lab_report_thyroid.json"
ULTRASOUND_FIXTURE = Path(__file__).parent / "fixtures" / "lab_report_ultrasound.json"
ULTRASOUND_RAWTEXT_FIXTURE = Path(__file__).parent / "fixtures" / "lab_report_ultrasound_rawtext.json"


class ParsePayloadTest(TestCase):
    def test_sample_payload_is_flattened(self):
        parsed = parse_payload(json.loads(json.dumps(SAMPLE)))
        self.assertEqual(parsed.hospital, "上海市第八人民医院")
        self.assertEqual(parsed.hospital_second, "上海市第六人民医院 徐汇分院")
        self.assertEqual(parsed.report_type, "检验报告单")
        self.assertEqual(parsed.doctor, "章烨")
        self.assertEqual(parsed.sampling_at.isoformat(), "2026-11-13T08:53:47")
        self.assertEqual(parsed.report_date, date(2026, 11, 13))
        self.assertEqual(parsed.reviewer, "徐旻一")
        self.assertEqual([item.item_code for item in parsed.results], ["hcg", "progesterone"])
        self.assertEqual([item.value_num for item in parsed.results], [353.06, 54.6])
        self.assertEqual(parsed.warnings, [])

    def test_reference_range_bounds(self):
        self.assertEqual(parse_bounds("<5.0"), (None, 5.0))
        self.assertEqual(parse_bounds("≤5.0"), (None, 5.0))
        self.assertEqual(parse_bounds(">100"), (100.0, None))
        self.assertEqual(parse_bounds("0-0.64"), (0.0, 0.64))
        self.assertEqual(parse_bounds("3.5--9.5"), (3.5, 9.5))
        self.assertEqual(parse_bounds("0--1"), (0.0, 1.0))
        self.assertEqual(parse_bounds("0.16--0.38"), (0.16, 0.38))
        self.assertEqual(parse_bounds("22536～234990"), (22536.0, 234990.0))
        self.assertEqual(parse_bounds("50.56-3.82"), (3.82, 50.56))
        self.assertEqual(parse_bounds("阴性"), (None, None))

    def test_pregnancy_week_matching_drives_flag(self):
        ranges = normalize_ranges(HCG_RANGES)
        early = pick_range(ranges, gestational_days(date(2027, 7, 13), date(2026, 11, 13)))
        self.assertEqual(early.label, "孕 1–10 周")
        self.assertEqual(early.ga_from, 0)
        self.assertEqual(early.ga_to, 76)
        self.assertEqual(evaluate(353.06, early), FLAG_NORMAL)
        self.assertEqual(evaluate(5.0, early), FLAG_LOW)
        self.assertEqual(pick_range(ranges, 70).label, "孕 1–10 周")
        late = pick_range(ranges, 12 * 7)
        self.assertEqual(late.label, "孕 11–15 周")
        self.assertEqual(evaluate(353.06, late), FLAG_LOW)
        self.assertEqual(evaluate(30000, late), FLAG_NORMAL)
        self.assertEqual(evaluate(300000, late), FLAG_HIGH)
        self.assertIsNone(pick_range(ranges, None))

    def test_general_range_is_used_when_no_pregnancy_range_exists(self):
        ranges = normalize_ranges({"adult": "125-350"})
        matched = pick_range(ranges, 38)
        self.assertEqual(matched.label, "成人")
        self.assertEqual(evaluate(210, matched), FLAG_NORMAL)
        self.assertEqual(evaluate(100, matched), FLAG_LOW)
        # 有孕期分段但孕周未知时不拿未孕范围硬套。
        self.assertIsNone(pick_range(normalize_ranges(HCG_RANGES), None))

    def test_stage_ranges_and_units(self):
        ranges = normalize_ranges(PROGESTERONE_RANGES)
        self.assertEqual([item.label for item in ranges], ["孕早期", "孕中期"])
        self.assertEqual(pick_range(ranges, 40).label, "孕早期")
        self.assertEqual(pick_range(ranges, 120).label, "孕中期")
        self.assertEqual(evaluate(54.6, pick_range(ranges, 40)), FLAG_NORMAL)
        self.assertEqual(evaluate(7.9, pick_range(ranges, 40)), FLAG_LOW)

    def test_unknown_items_keep_a_stable_code(self):
        self.assertEqual(resolve_item("△β绒毛膜促性腺激素", "HCG")[0], "hcg")
        self.assertEqual(resolve_item("#孕酮", "Progesterone")[0], "progesterone")
        self.assertEqual(resolve_item("抗心磷脂抗体", None)[0], "x-抗心磷脂抗体")

    def test_payload_without_results_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_payload({"report": {}, "testResults": []})

    def test_flat_string_range_is_accepted(self):
        ranges = normalize_ranges("3.5--9.5")
        self.assertEqual(len(ranges), 1)
        self.assertEqual((ranges[0].low, ranges[0].high), (3.5, 9.5))
        self.assertEqual(ranges[0].label, "")

    def test_flat_string_with_labels_is_split(self):
        ranges = normalize_ranges("男性:0-0.64 | 女性: | 卵泡期:0-0.95 | 孕早期:8.90-468.41")
        self.assertEqual([item.label for item in ranges], ["孕早期", "男性", "卵泡期"])
        self.assertEqual(pick_range(ranges, 40).label, "孕早期")
        self.assertEqual((ranges[1].low, ranges[1].high), (0.0, 0.64))
        self.assertEqual(ranges[2].group, "female")

    def test_semicolon_separated_ranges(self):
        ranges = normalize_ranges("正常人群: 0.27--4.20; 妊娠早期: 0.05--5.17;")
        self.assertEqual([item.label for item in ranges], ["孕早期", "正常人群"])
        self.assertEqual(pick_range(ranges, 33).label, "孕早期")


class LabelledRangePayloadTest(TestCase):
    def setUp(self):
        self.parsed = parse_payload(json.loads(LABELLED_FIXTURE.read_text(encoding="utf-8")))

    def test_truncated_test_type_is_completed(self):
        self.assertEqual(self.parsed.report_type, "抗甲状腺球蛋白抗体测定(TGAb)")
        self.assertEqual(self.parsed.warnings, [])
        self.assertEqual(self.parsed.sample_id, "722")
        self.assertEqual(len(self.parsed.results), 4)

    def test_week_and_stage_labels_are_matched(self):
        by_code = {result.item_code: result for result in self.parsed.results}
        hcg = by_code["hcg"]
        self.assertEqual([item.label for item in hcg.ranges], ["孕 1–10 周", "孕 11–15 周", "孕 16–22 周", "未孕"])
        matched = pick_range(hcg.ranges, 33)
        self.assertEqual((matched.label, matched.ga_from, matched.ga_to), ("孕 1–10 周", 0, 76))
        self.assertEqual(evaluate(hcg.value_num, matched), FLAG_NORMAL)
        matched = pick_range(hcg.ranges, 90)
        self.assertEqual(matched.label, "孕 11–15 周")
        progesterone = by_code["progesterone"]
        self.assertEqual(pick_range(progesterone.ranges, 33).label, "孕早期")
        self.assertEqual(evaluate(progesterone.value_num, pick_range(progesterone.ranges, 33)), FLAG_NORMAL)

    def test_female_ranges_are_preferred_without_pregnancy_range(self):
        by_code = {result.item_code: result for result in self.parsed.results}
        prolactin = by_code["prolactin"]
        self.assertEqual(pick_range(prolactin.ranges, 33).label, "女性")
        self.assertEqual(evaluate(prolactin.value_num, pick_range(prolactin.ranges, 33)), FLAG_NORMAL)
        estradiol = by_code["estradiol"]
        self.assertEqual(pick_range(estradiol.ranges, 33).label, "卵泡期")
        self.assertEqual(evaluate(estradiol.value_num, pick_range(estradiol.ranges, 33)), FLAG_NORMAL)


class ThyroidPayloadTest(TestCase):
    def setUp(self):
        self.parsed = parse_payload(json.loads(THYROID_FIXTURE.read_text(encoding="utf-8")))

    def test_semicolon_panel_is_parsed(self):
        self.assertEqual(self.parsed.warnings, [])
        self.assertEqual(self.parsed.report_type, "抗甲状腺球蛋白抗体测定(TGAb)")
        by_code = {result.item_code: result for result in self.parsed.results}
        self.assertEqual(set(by_code), {"tsh", "tpoab", "tgab", "trab"})
        tsh = by_code["tsh"]
        self.assertEqual(
            [item.label for item in tsh.ranges],
            ["孕早期", "孕中期", "孕晚期", "正常人群"],
        )
        matched = pick_range(tsh.ranges, 33)
        self.assertEqual((matched.label, matched.ga_from, matched.ga_to), ("孕早期", 0, 97))
        self.assertEqual(evaluate(tsh.value_num, matched), FLAG_NORMAL)

    def test_antibody_flags(self):
        by_code = {result.item_code: result for result in self.parsed.results}
        for code in ("tpoab", "tgab"):
            result = by_code[code]
            self.assertEqual(evaluate(result.value_num, pick_range(result.ranges, 33)), FLAG_HIGH)
        trab = by_code["trab"]
        self.assertEqual((trab.value_num, trab.value_text), (0.25, "<0.25"))
        self.assertEqual(evaluate(trab.value_num, pick_range(trab.ranges, 33)), FLAG_NORMAL)


class CbcPayloadTest(TestCase):
    def setUp(self):
        self.parsed = parse_payload(json.loads(CBC_FIXTURE.read_text(encoding="utf-8")))

    def test_every_item_gets_its_reported_range(self):
        self.assertEqual(len(self.parsed.results), 25)
        self.assertEqual(self.parsed.warnings, [])
        self.assertEqual(self.parsed.report_type, "血常规, CRP")
        self.assertEqual(self.parsed.summary, "此结果已复查")
        self.assertEqual(self.parsed.doctor, "侯美芹")
        self.assertEqual(self.parsed.sampling_at.isoformat(), "2026-11-15T10:11:52")
        for result in self.parsed.results:
            self.assertEqual(len(result.ranges), 1, result.name)
            self.assertIsNotNone(result.ranges[0].low, result.name)
            self.assertIsNotNone(result.ranges[0].high, result.name)
            self.assertIn(result.item_code, CATALOG_BY_CODE, result.name)

    def test_flags_follow_the_reported_range(self):
        by_code = {result.item_code: result for result in self.parsed.results}
        monocyte = by_code["monocyte_count"]
        self.assertEqual(evaluate(monocyte.value_num, pick_range(monocyte.ranges, 40)), FLAG_HIGH)
        crp = by_code["crp"]
        self.assertEqual((crp.value_num, crp.value_text), (0.8, "<0.80"))
        self.assertEqual(evaluate(crp.value_num, pick_range(crp.ranges, 40)), FLAG_NORMAL)
        self.assertEqual(by_code["hematocrit"].item_name, "红细胞压积")
        self.assertEqual(by_code["wbc"].value_num, 6.66)


class UltrasoundPayloadTest(TestCase):
    def setUp(self):
        self.parsed = parse_payload(json.loads(ULTRASOUND_FIXTURE.read_text(encoding="utf-8")))

    def test_description_and_impressions_are_kept(self):
        parsed = self.parsed
        self.assertEqual(parsed.kind, "ultrasound")
        self.assertEqual(parsed.report_type, "超声检查报告")
        self.assertEqual(parsed.report_date, date(2026, 11, 27))
        self.assertEqual(parsed.sampling_at, datetime(2026, 11, 27, 9, 8, 11))
        self.assertEqual(parsed.reported_at, datetime(2026, 11, 27, 9, 58, 25))
        self.assertEqual(parsed.exam_item, "经阴道子宫附件")
        self.assertEqual(parsed.instrument, "VOLUSON S10 EXPERT")
        self.assertEqual(parsed.sample_id, "454484")
        self.assertEqual(parsed.medical_record_no, "20260000201352")
        self.assertEqual(parsed.doctor, "李会")
        self.assertEqual(
            [section["label"] for section in parsed.body],
            ["检查方式", "子宫", "左卵巢", "右卵巢", "盆腔"],
        )
        self.assertEqual(parsed.impressions, ["宫内早孕", "左侧附件区未见明显异常", "盆腔未见积液"])
        self.assertEqual(parsed.results, [])
        self.assertEqual(parsed.warnings, [])

    def test_ultrasound_payload_has_no_results(self):
        with self.assertRaises(ValidationError):
            ReportInput(report_date=date(2026, 11, 27), kind="lab", results=[])
        payload = ReportInput(
            report_date=date(2026, 11, 27), kind="ultrasound",
            exam_item="经阴道子宫附件",
            body=[BodySection(label="子宫", text="宫内早孕")],
            impressions=["宫内早孕"],
        )
        self.assertEqual((payload.kind, payload.results), ("ultrasound", []))


class UltrasoundRawTextTest(TestCase):
    def setUp(self):
        self.parsed = parse_payload(json.loads(ULTRASOUND_RAWTEXT_FIXTURE.read_text(encoding="utf-8")))

    def test_nested_description_uses_raw_text(self):
        parsed = self.parsed
        self.assertEqual(parsed.kind, "ultrasound")
        self.assertEqual(parsed.report_type, "超声检查报告单")
        self.assertEqual(parsed.report_date, date(2026, 12, 14))
        self.assertEqual(parsed.sampling_at, datetime(2026, 12, 14, 9, 9))
        self.assertEqual(parsed.reported_at, datetime(2026, 12, 14, 9, 9))
        self.assertEqual(parsed.exam_item, "子宫、附件、盆腔（经阴道检查）")
        self.assertEqual(parsed.instrument, "Voluson-E6 · 6MHz")
        self.assertEqual(parsed.doctor, "张施翌")
        self.assertEqual((parsed.tester, parsed.reviewer), ("张施翌", "诸丽君"))
        self.assertEqual(parsed.sample_id, "F20261214C0068")
        self.assertEqual(parsed.medical_record_no, "0E500B88A5")
        self.assertEqual([section["label"] for section in parsed.body], ["子宫", "附件", "盆腔"])
        self.assertTrue(parsed.body[0]["text"].startswith("前位大小79×57×64mm"))
        self.assertIn("直径12mm", parsed.body[0]["text"])
        self.assertEqual(
            parsed.impressions,
            ["早孕8周6天", "子宫小肌瘤", "双侧卵巢未见明显异常(O-RADS 1类)"],
        )
        self.assertEqual(parsed.warnings, [])


class ReportPayloadTest(TestCase):
    def test_female_range_group_is_accepted(self):
        payload = ReportInput(
            report_date=date(2026, 11, 15),
            results=[ResultInput(
                name="雌二醇", value_num=510.45, unit="pmol/L",
                ranges=[RangeInput(group="female", text="77.07-921.17", low=77.07, high=921.17)],
            )],
        )
        self.assertEqual(payload.results[0].ranges[0].group, "female")


class LabReportQueryTest(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        engine = create_sqlite_engine(Path(folder) / "lab.db")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        self.pregnancy = Pregnancy(edd_date=date(2027, 7, 13), edd_source="manual")
        self.db.add(self.pregnancy)
        self.db.commit()

    def add_report(self, day, *, hospital="上海市第八人民医院", second=None, doctor="章烨",
                   sample_id=None, results=None):
        report = LabReport(
            pregnancy_id=self.pregnancy.id, report_date=day, report_type="检验报告单",
            hospital=hospital, hospital_second=second, doctor=doctor, sample_id=sample_id,
            ga_days=gestational_days(self.pregnancy.edd_date, day), viewer_visible=True,
        )
        self.db.add(report)
        self.db.flush()
        for position, (name, short_name, value, unit, raw_ranges) in enumerate(results or []):
            self.db.add(LabResult(
                report_id=report.id, position=position, item_code=resolve_item(name, short_name)[0],
                name=name, short_name=short_name, value_num=value, unit=unit,
                ranges=[item.__dict__ for item in normalize_ranges(raw_ranges)],
            ))
        self.db.commit()
        return report

    def test_list_filters_and_facets(self):
        first = self.add_report(
            date(2026, 11, 13), second="上海市第六人民医院 徐汇分院", sample_id="15",
            results=[
                ("△β绒毛膜促性腺激素", "HCG", 353.06, "mIU/ml", HCG_RANGES),
                ("#孕酮", "Progesterone", 54.6, "nmol/L", PROGESTERONE_RANGES),
            ],
        )
        second = self.add_report(
            date(2026, 11, 20), hospital="上海市第一妇婴保健院", doctor="李医生",
            results=[("△β绒毛膜促性腺激素", "HCG", 4200, "mIU/ml", HCG_RANGES)],
        )
        self.add_report(
            date(2026, 9, 1), hospital="上海市第一妇婴保健院", doctor="李医生",
            results=[("#孕酮", "Progesterone", 60, "nmol/L", PROGESTERONE_RANGES)],
        )

        page = list_reports(self.db)
        self.assertEqual(page.total, 3)
        self.assertEqual([item.id for item in page.items], [second.id, first.id, page.items[2].id])
        self.assertEqual(page.items[1].result_count, 2)

        by_item = list_reports(self.db, item=["progesterone"])
        self.assertEqual(by_item.total, 2)
        self.assertTrue(all(any(view.item_code == "progesterone" for view in item.results_preview) for item in by_item.items))

        by_hospital = list_reports(self.db, hospital=["上海市第六人民医院 徐汇分院"])
        self.assertEqual([item.id for item in by_hospital.items], [first.id])

        by_doctor = list_reports(self.db, doctor=["李医生"])
        self.assertEqual(by_doctor.total, 2)

        by_date = list_reports(self.db, date_from=date(2026, 11, 1), date_to=date(2026, 11, 30))
        self.assertEqual(by_date.total, 2)

        by_keyword = list_reports(self.db, q="章烨")
        self.assertEqual([item.id for item in by_keyword.items], [first.id])

        facets = list_facets(self.db)
        self.assertEqual({item.value: item.count for item in facets.hospitals}, {
            "上海市第一妇婴保健院": 2, "上海市第八人民医院": 1, "上海市第六人民医院 徐汇分院": 1,
        })
        self.assertEqual({item.value: item.count for item in facets.items}, {
            "hcg": 2, "progesterone": 2,
        })
        self.assertEqual(facets.items[0].label, "β-HCG")
        self.assertEqual({item.value: item.count for item in facets.doctors}, {"李医生": 2, "章烨": 1})

    def test_detail_flags_and_history(self):
        ranges = HCG_RANGES
        first = self.add_report(
            date(2026, 11, 13),
            results=[("△β绒毛膜促性腺激素", "HCG", 353.06, "mIU/ml", ranges)],
        )
        second = self.add_report(
            date(2026, 11, 20), hospital="上海市第一妇婴保健院",
            results=[("△β绒毛膜促性腺激素", "HCG", 4200, "mIU/ml", ranges)],
        )
        # 12 周时同一数值应判为偏低；用一份 12 周的报告验证孕周参与判定。
        third = self.add_report(
            date(2027, 1, 4),
            results=[("△β绒毛膜促性腺激素", "HCG", 353.06, "mIU/ml", ranges)],
        )
        first_detail = detail(self.db, first, self.pregnancy)
        self.assertEqual(first_detail.ga_days, 38)
        result = first_detail.results[0]
        self.assertEqual(result.flag, FLAG_NORMAL)
        self.assertEqual(result.reference, "202-231000")
        self.assertEqual(result.reference_label, "孕 1–10 周")
        self.assertEqual(len(result.history), 3)
        self.assertEqual([point.value for point in result.history], [353.06, 4200.0, 353.06])

        late_detail = detail(self.db, third, self.pregnancy)
        self.assertEqual(late_detail.results[0].flag, FLAG_LOW)
        self.assertEqual(late_detail.results[0].reference_label, "孕 11–15 周")
        self.assertEqual(late_detail.attention_count, 1)

        summary = summarize(second, [self.db.query(LabResult).filter_by(report_id=second.id).one()], [], 98)
        self.assertEqual(summary.attention_count, 1)
        self.assertEqual(summary.image_id, None)
        self.assertEqual(len(summary.results_preview), 1)

    def test_attachment_marks_image(self):
        report = self.add_report(
            date(2026, 11, 13),
            results=[("△β绒毛膜促性腺激素", "HCG", 353.06, "mIU/ml", HCG_RANGES)],
        )
        self.db.add(Attachment(
            owner_type="lab_report", owner_id=report.id, kind="report", filename="report.jpg",
            mime="image/jpeg", size_bytes=1024, storage_path="2026/11/report.jpg",
        ))
        self.db.commit()
        self.assertEqual(detail(self.db, report, self.pregnancy).image_id is not None, True)

    def test_duplicate_detection_uses_sample_id_or_hospital(self):
        self.add_report(date(2026, 11, 13), sample_id="15",
                        results=[("△β绒毛膜促性腺激素", "HCG", 353.06, "mIU/ml", HCG_RANGES)])
        self.assertEqual(find_duplicate(self.db, self.pregnancy.id, date(2026, 11, 13), "任意医院", "15"), 1)
        self.assertEqual(
            find_duplicate(self.db, self.pregnancy.id, date(2026, 11, 13), "任意医院", "15", {"hcg"}), 1,
        )
        self.assertIsNone(
            find_duplicate(self.db, self.pregnancy.id, date(2026, 11, 13), "任意医院", "15", {"tsh", "tgab"}),
        )
        self.assertIsNone(find_duplicate(self.db, self.pregnancy.id, date(2026, 11, 14), "上海市第八人民医院", "15"))
        self.assertEqual(
            find_duplicate(self.db, self.pregnancy.id, date(2026, 11, 13), "上海市第八人民医院", None), 1,
        )
