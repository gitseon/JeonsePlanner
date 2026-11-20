"""모델 응답에서 텍스트를 꺼낸다. 공급자와 무관하게 쓰는 순수 함수(LLM 라이브러리를 import 하지 않는다).

OpenAI 계열은 `content` 가 문자열이고, Claude 는 문자열이거나 `[{"type": "text", "text": ...}, ...]` 블록 목록일 수 있다.
"""


def reply_text(reply) -> str | None:
    """응답 메시지(또는 content)의 텍스트. 텍스트가 없으면 None. 텍스트가 아닌 블록(thinking·tool_use 등)은 버린다."""
    content = getattr(reply, "content", reply)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "".join(parts) or None
    return None
