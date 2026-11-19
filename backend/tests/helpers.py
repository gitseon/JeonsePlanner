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
