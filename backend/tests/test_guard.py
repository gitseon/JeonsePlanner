"""conftest 의 autouse 가드: 실제 키 환경변수 제거 + 외부 소켓 연결 차단."""
import os
import socket

import pytest


@pytest.mark.parametrize("name", ["GMS_KEY", "DATA_GO_KR_KEY", "FSS_FINLIFE_KEY", "ECOS_KEY"])
def test_real_keys_are_removed_from_environment(name):
    assert name not in os.environ


def test_external_connection_is_blocked():
    with pytest.raises(RuntimeError, match="network"):
        socket.create_connection(("example.com", 80), timeout=1)
    s = socket.socket()
    try:
        with pytest.raises(RuntimeError, match="network"):
            s.connect(("93.184.216.34", 80))
    finally:
        s.close()


def test_loopback_socketpair_still_works():
    a, b = socket.socketpair()      # asyncio·TestClient 가 쓴다(Windows 에서는 loopback 연결)
    a.close()
    b.close()
