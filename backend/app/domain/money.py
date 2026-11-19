"""금액 변환·표시. 내부 금액은 항상 원 단위 int."""
import re

_MANWON = re.compile(r"\d+")


def manwon_to_won(text: str | None) -> int | None:
    """'30,000'(만원, 쉼표·공백 허용) → 300_000_000. 비었거나 숫자가 아니면 None(0으로 채우지 않는다)."""
    if text is None:
        return None
    s = str(text).replace(",", "").strip()
    if not _MANWON.fullmatch(s):
        return None
    return int(s) * 10_000


def format_won(won: int) -> str:
    """300_000_000 → '3억 원', 120_000_000 → '1억 2,000만 원'. 1만 원 미만 단위는 1만 원 이상일 때 생략."""
    if won < 0:
        return "-" + format_won(-won)
    eok, rest = divmod(won, 100_000_000)
    man = rest // 10_000
    if eok == 0 and man == 0:
        return f"{won:,}원"
    parts = []
    if eok:
        parts.append(f"{eok:,}억")
    if man:
        parts.append(f"{man:,}만")
    return " ".join(parts) + " 원"
