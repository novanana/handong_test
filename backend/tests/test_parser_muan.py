"""Stage 1 acceptance: the nine 무안 survey files are read with the right headers, data rows and totals."""
from pathlib import Path

import pytest

from app.parser import parse_file
from conftest import MUAN_DIR, muan_files, requires_muan

pytestmark = requires_muan

# file -> (key sheet, header rows, data rows, total rows, excluded rows) for the first table of that sheet
EXPECTED = {
    "CCTV조사/CCTV조사 정비판정_무안군 기술진단-사창.xlsx": ("summary", [2, 3], list(range(4, 25)), [25], []),
    "CCTV조사/CCTV조사 정비판정_무안군 기술진단-둔전1.xlsx": ("summary", [2, 3], list(range(4, 14)), [14], []),
    "CCTV조사/CCTV조사 정비판정_무안군 기술진단-영해.xlsx": ("summary", [2, 3], [4, 5, 6], [7], []),
    "맨홀조사/맨홀 조사 보고서) 몽탄_사창.xlsm": ("결함집계(표)", [1, 2, 3, 4], [6], [7], [5]),
    "맨홀조사/맨홀 조사 보고서) 운남_둔전.xlsm": ("결함집계(표)", [1, 2, 3, 4], [6], [7], [5]),
    "맨홀조사/맨홀 조사 보고서) 운남_영해.xlsm": ("결함집계(표)", [1, 2, 3, 4], [6], [7], [5]),
    "연막조사/연막 조사 보고서) 몽탄_사창마을.xlsm": ("조사결과표", [4, 5, 6], list(range(7, 15)), [25], [26]),
    "연막조사/연막 조사 보고서) 운남_둔전마을.xlsm": ("조사결과표", [4, 5, 6], [7, 8, 9], [25], [26]),
    "연막조사/연막 조사 보고서) 운남_영해마을.xlsm": ("조사결과표", [4, 5, 6], [7], [25], [26]),
}


@pytest.fixture(scope="module")
def parsed():
    return {str(f.relative_to(MUAN_DIR)).replace("\\", "/"): parse_file(f) for f in muan_files()}


def _sheet(result, name):
    return next(s for s in result.sheets if s.name == name)


def test_all_nine_files_are_covered(parsed):
    assert set(parsed) == set(EXPECTED)


@pytest.mark.parametrize("rel", EXPECTED)
def test_key_sheet_structure(parsed, rel):
    sheet_name, header, data, totals, excluded = EXPECTED[rel]
    table = _sheet(parsed[rel], sheet_name).tables[0]
    assert table.header_rows == header
    assert [r.row for r in table.rows] == data
    assert [r.row for r in table.totals] == totals
    assert [e.row for e in table.excluded] == excluded


@pytest.mark.parametrize("rel", [k for k in EXPECTED if k.startswith("CCTV")])
def test_cctv_columns(parsed, rel):
    table = _sheet(parsed[rel], "summary").tables[0]
    names = [c.name for c in table.columns]
    for needed in ["관로번호", "관경(mm)", "종합판정", "부분굴착(m)", "부분비굴착(개소)", "준설량(m³)"]:
        assert needed in names
    judgement = names.index("종합판정")
    assert {r.values[judgement] for r in table.rows} >= {"부분굴착\n(+부분비굴착)"} or any(
        "부분굴착" in str(r.values[judgement]) for r in table.rows)


@pytest.mark.parametrize("rel", [k for k in EXPECTED if k.startswith("맨홀")])
def test_manhole_multirow_labels_and_totals(parsed, rel):
    table = _sheet(parsed[rel], "결함집계(표)").tables[0]
    labels = [c.label for c in table.columns]
    assert "구조적결함 균열 수평 대" in labels
    assert "구조적결함 파손 내부" in labels  # weight numbers (80, 100) are not part of the label
    total = dict(zip(labels, table.totals[0].values))
    expected = {"사창": (4, 24), "둔전": (5, 4), "영해": (0, 2)}
    district = next(d for d in expected if d in rel)
    assert (total["굴착보수개소"], total["부분보수개소"]) == expected[district]


@pytest.mark.parametrize("rel", [k for k in EXPECTED if k.startswith("연막")])
def test_smoke_meta_and_labels(parsed, rel):
    table = _sheet(parsed[rel], "조사결과표").tables[0]
    assert "처리구역" in table.meta
    assert table.title == "송연(연막)조사결과집계표"
    labels = [c.label for c in table.columns]
    assert "누연이상항목 우수계 우수받이" in labels
    assert "누연이상항목 배수설비계 오수배기관" in labels


def test_every_sheet_parses(parsed):
    assert sum(len(r.sheets) for r in parsed.values()) == 57  # CCTV 11+12+11, 맨홀 5+4+4, 연막 4+3+3


def test_broken_reference_is_reported(parsed):
    sheet = _sheet(parsed["맨홀조사/맨홀 조사 보고서) 몽탄_사창.xlsm"], "결함집계(표)")
    assert {"row": 38, "col": 15, "value": "#REF!"} in sheet.errors


def test_csv_with_cp949(tmp_path: Path):
    f = tmp_path / "샘플.csv"
    f.write_bytes("구분,관경,연장\n사창,200,\"1,234.5\"\n합계,,1234.5\n".encode("cp949"))
    table = parse_file(f).sheets[0].tables[0]
    assert [c.label for c in table.columns] == ["구분", "관경", "연장"]
    assert table.rows[0].values == ["사창", 200, 1234.5]
    assert [r.row for r in table.totals] == [3]
