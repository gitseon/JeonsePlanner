import pytest

from app.domain.money import format_won, manwon_to_won
from app.domain.regions import ADJACENT_GU, SEOUL_GU, to_lawd_cd


def test_money():
    assert manwon_to_won("30,000") == 300_000_000 and manwon_to_won("") is None
    assert format_won(120_000_000) == "1억 2,000만 원"


@pytest.mark.parametrize("text,expected", [
    (" 30,000 ", 300_000_000), ("5000", 50_000_000), ("0", 0), ("   ", None), (None, None), ("abc", None), ("1.5", None),
])
def test_manwon_to_won_edge_cases(text, expected):
    assert manwon_to_won(text) == expected


@pytest.mark.parametrize("won,expected", [
    (300_000_000, "3억 원"), (120_000_000, "1억 2,000만 원"), (50_000_000, "5,000만 원"),
    (1_200_000_000_000, "12,000억 원"), (0, "0원"), (5_000, "5,000원"), (-120_000_000, "-1억 2,000만 원"),
])
def test_format_won(won, expected):
    assert format_won(won) == expected


def test_region():
    assert to_lawd_cd("마포") == to_lawd_cd("마포구") == "11440"
    assert len(SEOUL_GU) == 25 and "서대문구" in ADJACENT_GU["마포구"]


def test_all_seoul_codes_exact():
    assert SEOUL_GU == {
        "종로구": "11110", "중구": "11140", "용산구": "11170", "성동구": "11200", "광진구": "11215",
        "동대문구": "11230", "중랑구": "11260", "성북구": "11290", "강북구": "11305", "도봉구": "11320",
        "노원구": "11350", "은평구": "11380", "서대문구": "11410", "마포구": "11440", "양천구": "11470",
        "강서구": "11500", "구로구": "11530", "금천구": "11545", "영등포구": "11560", "동작구": "11590",
        "관악구": "11620", "서초구": "11650", "강남구": "11680", "송파구": "11710", "강동구": "11740",
    }


def test_to_lawd_cd_aliases_and_unknown():
    assert to_lawd_cd("중구") == "11140"
    assert to_lawd_cd("중") is None  # 너무 모호
    assert to_lawd_cd(" 강남 ") == "11680"
    assert to_lawd_cd("판교구") is None and to_lawd_cd("") is None and to_lawd_cd("구") is None


def test_adjacent_gu_symmetric_and_valid():
    assert set(ADJACENT_GU) == set(SEOUL_GU)
    for a, neighbors in ADJACENT_GU.items():
        assert neighbors and a not in neighbors and len(set(neighbors)) == len(neighbors)
        for b in neighbors:
            assert b in SEOUL_GU
            assert a in ADJACENT_GU[b], f"{a}->{b} 인데 {b}->{a} 없음"


def test_adjacent_gu_well_known_borders():
    assert {"서대문구", "은평구", "용산구", "영등포구"} <= set(ADJACENT_GU["마포구"])
    assert "송파구" in ADJACENT_GU["강남구"] and "강남구" in ADJACENT_GU["서초구"]


def test_normalize_gu_canonicalizes_or_none():
    from app.domain.regions import normalize_gu

    assert normalize_gu("마포") == "마포구" and normalize_gu(" 마포구 ") == "마포구"
    assert normalize_gu("중구") == "중구"
    assert normalize_gu("중") is None and normalize_gu("분당구") is None and normalize_gu("") is None
