"""테스트 보조: 가짜 requests 응답과 실거래가 XML 생성기."""


class FakeResponse:
    def __init__(self, text: str, status_code: int = 200):
        self.text = text
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests

            # 실제 requests 예외 메시지처럼 키가 든 URL을 일부러 섞는다
            raise requests.HTTPError(f"{self.status_code} for url: https://apis.data.go.kr/x?serviceKey=SECRET")


def molit_xml(items: list[dict], total: int | None = None) -> str:
    """item dict 목록으로 실거래가 XML 응답을 만든다."""
    rows = "".join("<item>" + "".join(f"<{k}>{v}</{k}>" for k, v in it.items()) + "</item>" for it in items)
    n = len(items) if total is None else total
    return (
        "<response><header><resultCode>000</resultCode><resultMsg>OK</resultMsg></header>"
        f"<body><items>{rows}</items><numOfRows>1000</numOfRows><pageNo>1</pageNo>"
        f"<totalCount>{n}</totalCount></body></response>"
    )


def finlife_json(base: list[dict], options: list[dict], page: int = 1, max_page: int = 1,
                 err_cd: str = "000", err_msg: str = "정상") -> str:
    """FSS 전세자금대출 응답 JSON(synthetic — replace with real sample)."""
    import json

    return json.dumps({"result": {
        "prdt_div": "R", "total_count": len(base), "max_page_no": max_page, "now_page_no": page,
        "err_cd": err_cd, "err_msg": err_msg, "baseList": base, "optionList": options,
    }}, ensure_ascii=False)


def ecos_json(rows: list[dict]) -> str:
    """ECOS StatisticSearch 성공 응답 JSON(synthetic — replace with real sample)."""
    import json

    return json.dumps({"StatisticSearch": {"list_total_count": len(rows), "row": rows}}, ensure_ascii=False)
