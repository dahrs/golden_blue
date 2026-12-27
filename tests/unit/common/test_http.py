from __future__ import annotations

from golden_blue.common.http import DEFAULT_TIMEOUT_S, USER_AGENT, make_client


def test_make_client_sets_generic_user_agent_and_timeout() -> None:
    with make_client() as client:
        assert client.headers["User-Agent"] == USER_AGENT
        assert USER_AGENT.startswith("golden_blue/")
        assert client.timeout.read == DEFAULT_TIMEOUT_S
