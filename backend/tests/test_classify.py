import pytest

from app.classify import guess_category, guess_district


@pytest.mark.parametrize("name,expected", [
    ("CCTV조사 정비판정_무안군 기술진단-둔전1.xlsx", "둔전"),
    ("맨홀 조사 보고서) 몽탄_사창.xlsm", "사창"),
    ("연막 조사 보고서) 운남_영해마을.xlsm", "영해"),
])
def test_district_from_alias(name, expected):
    guess = guess_district(name, [])
    assert (guess.district, guess.source) == (expected, "별칭 사전")


def test_district_mismatch_warns():
    guess = guess_district("연막 조사 보고서) 운남_영해마을.xlsm", ["몽탄_사창마을"])
    assert guess.district == "영해"
    assert "사창" in guess.warning


def test_unknown_district_is_guessed_from_file_name():
    guess = guess_district("CCTV조사 정비판정_장성군 기술진단-북이2.xlsx", [])
    assert (guess.district, guess.source) == ("북이", "파일명 추정")


@pytest.mark.parametrize("path,expected", [
    ("CCTV조사/CCTV조사 정비판정_무안군 기술진단-사창.xlsx", "CCTV조사"),
    ("맨홀조사/맨홀 조사 보고서) 운남_둔전.xlsm", "맨홀조사"),
    ("송연 조사.xlsx", "연막조사"),
    ("기타자료.xlsx", "기타"),
])
def test_category(path, expected):
    assert guess_category(path) == expected
