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


class FakeGraph:
    """run_turn 이 부르는 graph.invoke 만 흉내 낸다. script 의 이벤트를 요청 세션 id 로 버스에 발행한 뒤 답을 돌려준다.

    script 항목: (type, step, payload). barrier 가 있으면 첫 이벤트 뒤에 기다린다(동시 요청 겹치기용).
    """

    def __init__(self, bus, script=(), answer=None, error=None, replan_round=0, barrier=None):
        self.bus = bus
        self.script = list(script)
        self.answer = answer if answer is not None else {"text": "답변", "disclaimer": None}
        self.error = error
        self.replan_round = replan_round
        self.barrier = barrier
        self.calls: list[tuple[str, str]] = []

    def invoke(self, inp, config=None, **kwargs):
        from app.events import Event

        sid = inp["session_id"]
        self.calls.append((sid, inp["message"]))
        for i, (type_, step, payload) in enumerate(self.script):
            self.bus.publish(Event.now(sid, type_, step, dict(payload)))
            if i == 0 and self.barrier is not None:
                self.barrier.wait(timeout=10)
        if self.error is not None:
            raise self.error
        return {"answer": self.answer, "conditions": {"gu": "마포구"}, "replan_round": self.replan_round,
                "intent": "plan"}
