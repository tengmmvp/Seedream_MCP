"""streamable-http 传输选项与鉴权中间件测试。

覆盖 CLI 启动守卫、Bearer 鉴权中间件、绑定地址的传输安全派生、
传输关闭行为、ASGI 调用关联作用域与 uvicorn.error 重复记录过滤。
"""

import asyncio
import json
import logging
import re
from argparse import Namespace
from typing import Any, cast

import httpx
import pytest
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import seedream_mcp.server.bootstrap as bootstrap_module
import seedream_mcp.server.cli as cli
import seedream_mcp.server as server
import seedream_mcp.server.transport as transport_module
from seedream_mcp.config.host_syntax import bind_host_invalid_reason
from seedream_mcp.config import SeedreamConfig
from seedream_mcp.utils.core.logs import call_id_scope, get_logger
from seedream_mcp.utils.model.capabilities import MODEL_ALIASES

from _lib.cli_fakes import make_run_args, stub_cli_main
from _lib.log_fakes import (
    assert_single_shared_real_call_id,
    capturing_call_id_records,
    capture_loguru_messages,
    capture_loguru_records,
    is_real_call_id,
    records_with,
    stage_call_ids,
)
from _lib.web_fixtures import RouteCountingServer


def test_build_arg_parser_rejects_deprecated_sse_transport() -> None:
    """SSE 传输已被弃用并移除，--transport=sse 应解析失败。"""
    parser = cli.build_arg_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--transport", "sse"])


def test_build_arg_parser_no_longer_exposes_mount_path() -> None:
    """--mount-path 参数已随 SSE 传输一并移除。"""
    parser = cli.build_arg_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--mount-path", "/mcp"])


def test_build_arg_parser_supports_seedream_50_model_choice() -> None:
    """--model 接受 seedream 5.0 别名。"""
    parser = cli.build_arg_parser()
    args = parser.parse_args(["--model", "doubao-seedream-5.0"])

    assert args.model == "doubao-seedream-5.0"


def test_build_arg_parser_supports_all_model_aliases() -> None:
    """CLI --model choices 应覆盖全部 MODEL_ALIASES，避免新增模型时遗漏 choices 同步。"""
    parser = cli.build_arg_parser()
    for alias in MODEL_ALIASES:
        args = parser.parse_args(["--model", alias])
        assert args.model == alias


def test_build_arg_parser_supports_auth_token() -> None:
    """--auth-token 用于 streamable-http 鉴权。"""
    parser = cli.build_arg_parser()
    args = parser.parse_args(["--auth-token", "s3cret"])

    assert args.auth_token == "s3cret"


@pytest.mark.parametrize("level", ["debug", "Debug", "DEBUG"])
def test_build_arg_parser_log_level_case_insensitive(level: str) -> None:
    """--log-level 经 type 预处理转大写，小写/混合大小写均接受，与 env/.env 行为一致。"""
    parser = cli.build_arg_parser()
    args = parser.parse_args(["--log-level", level])

    assert args.log_level == "DEBUG"


@pytest.mark.parametrize(
    "port",
    ["8_0", "+80", " 80", "８０", "abc", "0", "65536"],
    ids=["underscore", "plus", "space", "fullwidth", "non-numeric", "zero", "oversized"],
)
def test_build_arg_parser_rejects_non_canonical_port(port: str) -> None:
    """--port 字面量口径与 strict_http_int 单源，裸 int() 可解析的 '8_0'、'+80'、' 80'
    与全角数字等形态一律拒绝，argparse 以退出码 2 终止。"""
    parser = cli.build_arg_parser()
    with pytest.raises(SystemExit) as excinfo:
        parser.parse_args(["--port", port])

    assert excinfo.value.code == 2


@pytest.mark.parametrize("port", ["1", "8000", "65535"])
def test_build_arg_parser_accepts_ports_in_range(port: str) -> None:
    """--port 接受 1-65535 的边界与常规纯 ASCII 数字值。"""
    parser = cli.build_arg_parser()
    args = parser.parse_args(["--port", port])

    assert args.port == int(port)


def test_build_arg_parser_supports_tls_options() -> None:
    """--ssl-certfile 与 --ssl-keyfile 可解析，默认不豁免非 TLS。"""
    parser = cli.build_arg_parser()
    args = parser.parse_args(["--ssl-certfile", "c.pem", "--ssl-keyfile", "k.pem"])

    assert args.ssl_certfile == "c.pem"
    assert args.ssl_keyfile == "k.pem"
    assert args.insecure_allow_non_tls is False


def test_tls12_ssl_context_factory_enforces_minimum_version() -> None:
    """TLS 上下文工厂复用 uvicorn 默认构造并强制最低 TLS 1.2，拒绝旧版本协商。"""
    import ssl

    from seedream_mcp.server.transport import _tls12_ssl_context_factory

    base = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    captured: dict[str, object] = {}

    def default_factory() -> ssl.SSLContext:
        captured["called"] = True
        return base

    result = _tls12_ssl_context_factory(None, default_factory)

    assert captured == {"called": True}
    assert result is base
    assert result.minimum_version == ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize("transport", ["stdio", "streamable-http"])
def test_cli_main_dispatches_to_correct_runner(
    monkeypatch: pytest.MonkeyPatch, transport: str
) -> None:
    """cli_main 按传输类型分发到对应 runner 并返回 0。"""
    args = make_run_args(transport)
    config = SeedreamConfig(api_key="test_key")
    stub_cli_main(monkeypatch, args, config)
    captured: dict[str, object] = {}

    def _fake_run(*, transport: str) -> None:
        captured["stdio_transport"] = transport

    def _fake_http_run(  # type: ignore[no-untyped-def]
        host,
        port,
        auth_token,
        ssl_certfile=None,
        ssl_keyfile=None,
        stateless=False,
        web_enabled=False,
    ):
        captured["http"] = {
            "host": host,
            "port": port,
            "auth_token": auth_token,
            "web_enabled": web_enabled,
        }

    monkeypatch.setattr(server.mcp, "run", _fake_run)
    monkeypatch.setattr(bootstrap_module, "run_streamable_http", _fake_http_run)

    result = server.cli_main()

    assert result == 0
    if transport == "stdio":
        assert captured == {"stdio_transport": "stdio"}
    else:
        assert captured == {
            "http": {"host": "127.0.0.1", "port": 8000, "auth_token": "", "web_enabled": False}
        }


def test_cli_main_forwards_web_enabled_to_http_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """config.web_enabled 经 cli_main 转发到 http runner 的 web_enabled 参数。"""
    args = make_run_args("streamable-http")
    args.web = True
    config = SeedreamConfig(api_key="test_key", web_enabled=True)
    stub_cli_main(monkeypatch, args, config)
    captured: dict[str, object] = {}

    def _fake_http_run(  # type: ignore[no-untyped-def]
        host,
        port,
        auth_token,
        ssl_certfile=None,
        ssl_keyfile=None,
        stateless=False,
        web_enabled=False,
    ):
        captured["web_enabled"] = web_enabled

    monkeypatch.setattr(bootstrap_module, "run_streamable_http", _fake_http_run)

    assert server.cli_main() == 0
    assert captured["web_enabled"] is True


def test_cli_main_logs_effective_response_body_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """启动「生成链路生效值」日志含 response_body_limit 键与按请求投影的缺省锚点值。"""
    args = make_run_args("stdio")
    config = SeedreamConfig(api_key="test_key")
    stub_cli_main(monkeypatch, args, config)
    messages: list[str] = []

    with capture_loguru_messages(messages, level="INFO"):
        assert server.cli_main() == 0

    effective_lines = [message for message in messages if "生成链路生效值" in message]
    assert effective_lines, "启动日志缺少「生成链路生效值」行"
    # 默认模型 5.5 家族单图锚点：像素上限 4624220 乘 4 字节加 1/16 余量后的 base64 最坏展开。
    expected = (
        f"response_body_limit=auto(url={4 * 1024 * 1024},"
        f"b64_json=({26203916}+{4 * 1024})×N+{4 * 1024})"
    )
    assert expected in effective_lines[0]


def test_cli_main_refuses_non_loopback_http_without_auth_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非回环绑定且未提供鉴权令牌时 fail-closed 拒绝启动。"""
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.host = "0.0.0.0"
    args.auth_token = None
    stub_cli_main(monkeypatch, args, SeedreamConfig(api_key="test_key"))

    assert server.cli_main() == 1


def test_cli_main_refuses_non_loopback_http_without_tls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非回环绑定携带令牌但无 TLS 且未显式豁免时 fail-closed 拒绝启动，防止令牌明文传输。"""
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.host = "0.0.0.0"
    args.auth_token = "cli-secret-0123456789"
    args.ssl_certfile = None
    args.insecure_allow_non_tls = False
    stub_cli_main(monkeypatch, args, SeedreamConfig(api_key="test_key"))

    assert server.cli_main() == 1


def test_cli_main_refuses_non_ascii_cli_auth_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--auth-token 含非 ASCII 字符时构建期拒绝启动，不待部署后表现为永久 401。"""
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.auth_token = "cli-令牌-0123456789"
    stub_cli_main(monkeypatch, args, SeedreamConfig(api_key="test_key"))

    assert server.cli_main() == 1


def test_cli_main_allows_non_loopback_http_with_tls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非回环绑定携带令牌与 TLS 证书时正常分发并透传 SSL 选项。"""
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.host = "0.0.0.0"
    args.auth_token = "cli-secret-0123456789"
    args.ssl_certfile = "/fake/cert.pem"
    args.ssl_keyfile = "/fake/key.pem"
    stub_cli_main(monkeypatch, args, SeedreamConfig(api_key="test_key"))
    captured: dict[str, dict[str, object]] = {}

    def _fake_http_run(  # type: ignore[no-untyped-def]
        host,
        port,
        auth_token,
        ssl_certfile=None,
        ssl_keyfile=None,
        stateless=False,
        web_enabled=False,
    ):
        captured["http"] = {
            "host": host,
            "port": port,
            "auth_token": auth_token,
            "ssl_certfile": ssl_certfile,
        }

    monkeypatch.setattr(bootstrap_module, "run_streamable_http", _fake_http_run)

    assert server.cli_main() == 0
    assert captured["http"]["ssl_certfile"] == "/fake/cert.pem"


def test_cli_main_allows_non_loopback_http_with_explicit_non_tls_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非回环绑定携带令牌并显式 --insecure-allow-non-tls 时允许，适用于反代终结 TLS 场景。"""
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.host = "0.0.0.0"
    args.auth_token = "cli-secret-0123456789"
    args.insecure_allow_non_tls = True
    stub_cli_main(monkeypatch, args, SeedreamConfig(api_key="test_key"))

    assert server.cli_main() == 0


@pytest.mark.parametrize(
    "certfile,keyfile",
    [("c.pem", None), (None, "k.pem")],
)
def test_validate_transport_args_rejects_unpaired_tls_cert_and_key(
    certfile: str | None, keyfile: str | None
) -> None:
    """ssl_certfile 与 ssl_keyfile 必须同时提供或同时省略，仅提供其一无法建立 TLS。"""
    args = make_run_args("streamable-http")
    args.ssl_certfile = certfile
    args.ssl_keyfile = keyfile

    message = cli.validate_transport_args(args)

    assert message is not None
    assert "--ssl-certfile 与 --ssl-keyfile 必须同时提供或同时省略" in message


def test_validate_transport_args_accepts_paired_tls_options() -> None:
    """证书与私钥成对提供或同时省略时校验通过，返回 None。"""
    paired = make_run_args("streamable-http")
    paired.ssl_certfile = "c.pem"
    paired.ssl_keyfile = "k.pem"
    assert cli.validate_transport_args(paired) is None

    both_absent = make_run_args("streamable-http")
    assert cli.validate_transport_args(both_absent) is None


def test_validate_transport_args_skips_stdio_transport() -> None:
    """stdio 传输不涉及 TLS 参数，参数不成对也不构成错误。"""
    args = make_run_args("stdio")
    args.ssl_certfile = "c.pem"
    args.ssl_keyfile = None
    assert cli.validate_transport_args(args) is None


def test_validate_transport_args_rejects_short_cli_auth_token() -> None:
    """--auth-token 显式提供且短于 16 字符时拒绝，CLI 路径与配置侧同口径。"""
    args = make_run_args("streamable-http")
    args.auth_token = "short-token"

    message = cli.validate_transport_args(args)

    assert message is not None
    assert "--auth-token 长度不得少于 16 字符" in message


def test_validate_transport_args_rejects_non_ascii_cli_auth_token() -> None:
    """--auth-token 含中文等非 ASCII 字符时拒绝，CLI 路径与配置侧同口径。"""
    args = make_run_args("streamable-http")
    args.auth_token = "cli-令牌-0123456789"

    message = cli.validate_transport_args(args)

    assert message is not None
    assert "--auth-token 须为可打印ASCII字符" in message


def test_validate_transport_args_accepts_long_or_blank_cli_auth_token() -> None:
    """达到最短长度的令牌放行；纯空白视为未提供穿透配置侧校验。"""
    long_enough = make_run_args("streamable-http")
    long_enough.auth_token = "cli-token-0123456789"
    assert cli.validate_transport_args(long_enough) is None

    blank = make_run_args("streamable-http")
    blank.auth_token = "   "
    assert cli.validate_transport_args(blank) is None


@pytest.mark.parametrize(
    "bad_host",
    ["服务器.本地", "127.0.0.1 ", "127.0.0.1\x01"],
    ids=["non-ascii", "space", "control"],
)
def test_validate_transport_args_rejects_non_printable_ascii_cli_host(bad_host: str) -> None:
    """--host 含非 ASCII、空白或控制字符时拒绝，理由子句取自绑定地址共用谓词，与装配期同文案。"""
    args = make_run_args("streamable-http")
    args.host = bad_host

    message = cli.validate_transport_args(args)

    reason = bind_host_invalid_reason(bad_host)
    assert reason is not None
    assert message is not None
    assert message == f"配置错误：--host {reason}。"
    assert "--host 须为可打印ASCII字符" in message


def test_validate_transport_args_rejects_empty_cli_host() -> None:
    """--host= 空串在参数校验期被拒，理由子句取自绑定地址共用谓词，与装配期同文案。"""
    args = make_run_args("streamable-http")
    args.host = ""

    message = cli.validate_transport_args(args)

    reason = bind_host_invalid_reason("")
    assert reason is not None
    assert message is not None
    assert message == f"配置错误：--host {reason}。"
    assert "--host 不能为空" in message


@pytest.mark.parametrize("good_host", ["127.0.0.1", "0.0.0.0", "[::1]", "::", "localhost"], ids=str)
def test_validate_transport_args_accepts_valid_hosts(good_host: str) -> None:
    """回环、通配、方括号 IPv6 与主机名绑定地址共用谓词判定通过，CLI 校验同放行。"""
    assert bind_host_invalid_reason(good_host) is None

    args = make_run_args("streamable-http")
    args.host = good_host

    assert cli.validate_transport_args(args) is None


def test_cli_main_refuses_non_ascii_cli_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--host 含非 ASCII 字符时启动期报配置错误退出，不待运行期以全站 500/421 暴露。"""
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.host = "服务器.本地"
    stub_cli_main(monkeypatch, args, SeedreamConfig(api_key="test_key"))

    assert server.cli_main() == 1


def test_cli_main_config_error_returns_exit_code_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配置构建抛 SeedreamConfigError 时 cli_main 返回退出码 1。"""
    from seedream_mcp.utils.core.errors import SeedreamConfigError

    args = make_run_args("stdio")

    class _FakeParser:
        def parse_args(self) -> Namespace:
            return args

    def _raise_config_error(_args: Namespace) -> SeedreamConfig:
        raise SeedreamConfigError("bad config")

    monkeypatch.setattr(bootstrap_module, "build_arg_parser", lambda: _FakeParser())
    monkeypatch.setattr(bootstrap_module, "build_config_from_args", _raise_config_error)
    monkeypatch.setattr(bootstrap_module, "setup_logging", lambda *a, **k: None)

    assert server.cli_main() == 1


def test_cli_main_keyboard_interrupt_returns_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """运行期间 KeyboardInterrupt 时 cli_main 捕获并返回退出码 0。"""
    args = make_run_args("stdio")
    config = SeedreamConfig(api_key="test_key")
    stub_cli_main(monkeypatch, args, config)

    def _raise_interrupt(*, transport: str) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(server.mcp, "run", _raise_interrupt)

    assert server.cli_main() == 0


def test_cli_main_runtime_exception_returns_exit_code_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """运行期间抛一般 Exception 时 cli_main 捕获并返回退出码 1。"""
    args = make_run_args("stdio")
    config = SeedreamConfig(api_key="test_key")
    stub_cli_main(monkeypatch, args, config)

    def _raise_runtime(*, transport: str) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(server.mcp, "run", _raise_runtime)

    assert server.cli_main() == 1


async def test_bearer_auth_middleware_accepts_valid_token() -> None:
    """合法 Bearer 令牌放行进入下游应用。"""
    received: dict[str, object] = {}

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        received["called"] = True

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {"type": "http", "headers": [(b"authorization", b"Bearer s3cret")]}
    await middleware(scope, cast(Receive, None), cast(Send, None))

    assert received == {"called": True}


async def test_bearer_auth_middleware_unauthorized_response_contract() -> None:
    """错误 Bearer 令牌的 401 质询附 invalid_token，错误体同步该码，符合 RFC 6750。"""
    sent: list[dict[str, Any]] = []

    async def send(message):  # type: ignore[no-untyped-def]
        sent.append(message)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        raise AssertionError("鉴权失败不应进入下游应用")

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {"type": "http", "headers": [(b"authorization", b"Bearer wrong")]}
    await middleware(scope, cast(Receive, None), send)

    start, body_msg = sent[0], sent[1]
    assert start["type"] == "http.response.start"
    assert start["status"] == 401
    headers = dict(start["headers"])
    assert headers[b"www-authenticate"] == b'Bearer error="invalid_token"'
    assert headers[b"content-type"] == b"application/json"
    assert headers[b"cache-control"] == b"no-store"
    assert headers[b"x-content-type-options"] == b"nosniff"
    assert body_msg["type"] == "http.response.body"
    body = json.loads(body_msg["body"])
    assert body["error"] == "invalid_token"


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"authorization", b"Basic czNjcmV0")],
        [(b"authorization", b"Bearer")],
        [(b"authorization", b"Bearer ")],
        [(b"authorization", b"Bearer   ")],
    ],
    ids=[
        "missing-header",
        "non-bearer-scheme",
        "bearer-without-space",
        "blank-bearer-token",
        "whitespace-only-bearer-token",
    ],
)
async def test_bearer_auth_middleware_bare_challenge_without_credentials(
    headers: list[tuple[bytes, bytes]],
) -> None:
    """缺失 Authorization 头、非 Bearer 方案与空白 Bearer 令牌的 401 回裸质询，不附 error 码。

    RFC 6750 §3.1 要求请求未携带 Bearer 凭据时质询不带 error 属性；空白令牌
    视为未携带，无空格的裸 Bearer 方案不匹配前缀同归此形态。
    """
    sent: list[dict[str, Any]] = []

    async def send(message):  # type: ignore[no-untyped-def]
        sent.append(message)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        raise AssertionError("未携带 Bearer 凭据的请求不应进入下游应用")

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {"type": "http", "headers": headers}
    await middleware(scope, cast(Receive, None), send)

    start, body_msg = sent[0], sent[1]
    assert start["type"] == "http.response.start"
    assert start["status"] == 401
    assert dict(start["headers"])[b"www-authenticate"] == b"Bearer"
    body = json.loads(body_msg["body"])
    assert body["error"] == "missing_token"
    assert body["error_description"] == "Authentication required"


async def test_bearer_auth_middleware_accepts_case_insensitive_scheme() -> None:
    """scheme 前缀大小写不敏感：小写 bearer 形态同样放行。"""
    received: dict[str, object] = {}

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        received["called"] = True

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {"type": "http", "headers": [(b"authorization", b"bearer s3cret")]}
    await middleware(scope, cast(Receive, None), cast(Send, None))

    assert received == {"called": True}


async def test_bearer_auth_middleware_strips_token_whitespace() -> None:
    """令牌前后空白经 strip 后比较，携带等价令牌的请求放行。"""
    received: dict[str, object] = {}

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        received["called"] = True

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {"type": "http", "headers": [(b"authorization", b"Bearer  s3cret ")]}
    await middleware(scope, cast(Receive, None), cast(Send, None))

    assert received == {"called": True}


async def test_bearer_auth_middleware_decides_on_first_authorization_header() -> None:
    """多个 authorization 头取首个即判定：首个非 Bearer 或首个令牌不符均拒绝。"""
    sent: list[dict[str, Any]] = []

    async def send(message):  # type: ignore[no-untyped-def]
        sent.append(message)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        raise AssertionError("重复头场景不应进入下游应用")

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {
        "type": "http",
        "headers": [
            (b"authorization", b"Basic aaa"),
            (b"authorization", b"Bearer s3cret"),
        ],
    }
    await middleware(scope, cast(Receive, None), send)
    assert sent[0]["status"] == 401

    sent.clear()
    scope_second = {
        "type": "http",
        "headers": [
            (b"authorization", b"Bearer wrong"),
            (b"authorization", b"Bearer s3cret"),
        ],
    }
    await middleware(scope_second, cast(Receive, None), send)
    assert sent[0]["status"] == 401


async def test_bearer_auth_middleware_passes_lifespan_scope() -> None:
    """lifespan scope 直接透传，不校验鉴权。"""
    received: dict[str, object] = {}

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        received["called"] = True

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {"type": "lifespan", "headers": []}
    await middleware(scope, cast(Receive, None), cast(Send, None))

    assert received == {"called": True}


async def test_bearer_auth_middleware_rejects_websocket_scope() -> None:
    """启用鉴权时 websocket 流量应被拒绝，避免绕过 Bearer 校验。"""
    sent: list[dict[str, Any]] = []

    async def send(message):  # type: ignore[no-untyped-def]
        sent.append(message)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        raise AssertionError("websocket 不应进入下游")

    middleware = transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
    scope = {"type": "websocket", "headers": []}
    await middleware(scope, cast(Receive, None), send)

    assert sent == [{"type": "websocket.close", "code": 1008}]


# ==================== 令牌经配置注入的鉴权路径 ====================


def test_cli_main_non_loopback_auth_token_from_active_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """无 --auth-token、令牌经活动配置注入时非回环启动通过并透传该令牌。

    生产部署依赖环境变量在配置构建期汇入 http_auth_token 字段，鉴权不得只认
    CLI 参数。
    """
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.host = "0.0.0.0"
    args.auth_token = None
    args.insecure_allow_non_tls = True
    config = SeedreamConfig(api_key="test_key", http_auth_token="env-token-0123456789")
    stub_cli_main(monkeypatch, args, config)
    captured: dict[str, object] = {}

    def _fake_http_run(  # type: ignore[no-untyped-def]
        host,
        port,
        auth_token,
        ssl_certfile=None,
        ssl_keyfile=None,
        stateless=False,
        web_enabled=False,
    ):
        captured["auth_token"] = auth_token

    monkeypatch.setattr(bootstrap_module, "run_streamable_http", _fake_http_run)

    assert server.cli_main() == 0
    assert captured["auth_token"] == "env-token-0123456789"


def test_cli_main_cli_auth_token_overrides_config_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI 与配置同时提供令牌时 CLI 优先，与配置构建的覆盖优先级一致。"""
    monkeypatch.delenv("SEEDREAM_HTTP_AUTH_TOKEN", raising=False)
    args = make_run_args("streamable-http")
    args.host = "0.0.0.0"
    args.auth_token = "cli-token-0123456789"
    args.insecure_allow_non_tls = True
    config = SeedreamConfig(api_key="test_key", http_auth_token="env-token-0123456789")
    stub_cli_main(monkeypatch, args, config)
    captured: dict[str, object] = {}

    def _fake_http_run(  # type: ignore[no-untyped-def]
        host,
        port,
        auth_token,
        ssl_certfile=None,
        ssl_keyfile=None,
        stateless=False,
        web_enabled=False,
    ):
        captured["auth_token"] = auth_token

    monkeypatch.setattr(bootstrap_module, "run_streamable_http", _fake_http_run)

    assert server.cli_main() == 0
    assert captured["auth_token"] == "cli-token-0123456789"


# ==================== 绑定地址同步 SDK 内层防护 ====================


def _inject_transport_config(monkeypatch: pytest.MonkeyPatch, config: SeedreamConfig) -> None:
    """向 transport 模块注入活动配置替身，隔离 _transport_security_for_host 的配置读取。"""
    monkeypatch.setattr(transport_module, "get_active_config", lambda: config)


def test_transport_security_derivation_follows_bind_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """transport_security 按绑定地址派生：通配绑定默认关闭 SDK Host 白名单，回环保留白名单。

    未配置允许列表时通配绑定无法预知访问地址必须保持关闭；具体地址绑定的
    派生白名单行为由 test_transport_middleware_assembly 锁定。
    """
    _inject_transport_config(monkeypatch, SeedreamConfig(api_key="test_key"))

    non_loopback = transport_module._transport_security_for_host("0.0.0.0")
    assert non_loopback is not None
    assert non_loopback.enable_dns_rebinding_protection is False

    loopback = transport_module._transport_security_for_host("127.0.0.1")
    assert loopback is not None
    assert loopback.enable_dns_rebinding_protection is True
    assert loopback.allowed_hosts == [
        "127.0.0.1",
        "127.0.0.1:*",
        "[::1]",
        "[::1]:*",
        "localhost",
        "localhost:*",
    ]


def test_transport_security_loopback_spelling_merges_literal_forms(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """等价写法回环绑定把字面量形态并入白名单，按该写法访问不被拒。"""
    _inject_transport_config(monkeypatch, SeedreamConfig(api_key="test_key"))

    security = transport_module._transport_security_for_host("[::01]")

    assert security.enable_dns_rebinding_protection is True
    assert "[::01]" in security.allowed_hosts
    assert "[::01]:*" in security.allowed_hosts
    assert "http://[::01]" in security.allowed_origins


@pytest.mark.parametrize("wildcard", ["::0", "0:0:0:0:0:0:0:0"])
def test_transport_security_wildcard_equivalent_forms_stay_off(
    wildcard: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """::0 与全零展开形态与 0.0.0.0 同判通配，默认关闭 SDK 内层 Host 校验不派生条目。"""
    _inject_transport_config(monkeypatch, SeedreamConfig(api_key="test_key"))

    security = transport_module._transport_security_for_host(wildcard)

    assert security.enable_dns_rebinding_protection is False


def test_transport_security_non_loopback_with_allowed_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非回环绑定配置 SEEDREAM_HTTP_ALLOWED_HOSTS 时启用 SDK Host 校验并按列表放行。"""
    _inject_transport_config(
        monkeypatch,
        SeedreamConfig(
            api_key="test_key",
            http_allowed_hosts=("mcp.example.com", "mcp.example.com:*"),
        ),
    )

    security = transport_module._transport_security_for_host("0.0.0.0")

    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == ["mcp.example.com", "mcp.example.com:*"]


def test_transport_security_loopback_ignores_allowed_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """回环绑定不读允许列表，仍维持回环白名单，不受 SEEDREAM_HTTP_ALLOWED_HOSTS 影响。"""
    _inject_transport_config(
        monkeypatch,
        SeedreamConfig(api_key="test_key", http_allowed_hosts=("mcp.example.com",)),
    )

    security = transport_module._transport_security_for_host("127.0.0.1")

    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == [
        "127.0.0.1",
        "127.0.0.1:*",
        "[::1]",
        "[::1]:*",
        "localhost",
        "localhost:*",
    ]


@pytest.mark.parametrize(
    "bad_host",
    ["", "服务器.本地", "127.0.0.1 ", "127.0.0.1\x01"],
    ids=["empty", "non-ascii", "space", "control"],
)
def test_build_streamable_app_rejects_non_printable_ascii_host(
    monkeypatch: pytest.MonkeyPatch, bad_host: str
) -> None:
    """app 装配公共入口对空串与非可打印 ASCII 绑定地址抛 SeedreamConfigError，错误文案取自共用谓词。"""
    from seedream_mcp.utils.core.errors import SeedreamConfigError

    _inject_transport_config(monkeypatch, SeedreamConfig(api_key="test_key"))
    reason = bind_host_invalid_reason(bad_host)
    assert reason is not None

    with pytest.raises(SeedreamConfigError, match=re.escape(f"绑定地址{reason}")):
        transport_module._build_streamable_app(bad_host, True, "", False)


# ==================== 残余任务回收 ====================


async def test_drain_pending_tasks_cancels_and_collects_pending() -> None:
    """常规路径：待处理任务被取消并在回收内退出。"""

    async def _sleeper() -> None:
        await asyncio.sleep(30)

    task = asyncio.ensure_future(_sleeper())
    await asyncio.sleep(0)

    await transport_module._drain_pending_tasks()

    assert task.cancelled()


async def test_drain_pending_tasks_gives_up_when_task_swallows_cancel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """吞掉 CancelledError 的任务在超时后被放弃等待，回收流程不会无限挂起。"""
    monkeypatch.setattr(transport_module, "_DRAIN_PENDING_TIMEOUT_SECONDS", 0.1)
    state = {"cancels": 0}

    async def _stubborn() -> None:
        while True:
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                state["cancels"] += 1
                if state["cancels"] >= 2:
                    return

    task = asyncio.ensure_future(_stubborn())
    await asyncio.sleep(0)

    await asyncio.wait_for(transport_module._drain_pending_tasks(), timeout=5.0)

    assert not task.done()
    assert state["cancels"] == 1

    # 收尾：再次取消使任务退出，避免遗留 pending 任务。
    task.cancel()
    await asyncio.wait_for(task, timeout=5.0)
    assert task.done() and not task.cancelled()


# ==================== MCP 端点发现 ====================


async def test_well_known_mcp_redirects_to_endpoint(reset_http_app_state: None) -> None:
    """GET /.well-known/mcp 回 303，Location 相对指向实际端点 /mcp。"""
    app = transport_module._build_streamable_app("127.0.0.1", True, "", False)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        response = await client.get("/.well-known/mcp")

    assert response.status_code == 303
    assert response.headers["location"] == "/mcp"


@pytest.mark.parametrize("web_enabled", [False, True])
async def test_well_known_mcp_exempt_from_bearer_token(
    reset_http_app_state: None, web_enabled: bool
) -> None:
    """令牌部署下端点发现路径免鉴权回 303，未豁免端点仍拒绝无令牌请求。"""
    app = transport_module._build_streamable_app(
        "127.0.0.1", True, "secret-token-0123456789", web_enabled
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        discovery = await client.get("/.well-known/mcp")
        mcp_endpoint = await client.get("/mcp")

    assert discovery.status_code == 303
    assert discovery.headers["location"] == "/mcp"
    assert mcp_endpoint.status_code == 401


def test_register_well_known_mcp_route_is_idempotent() -> None:
    """连续两次注册后端点发现路由条目恰好一条，重复构建 streamable app 不叠加路由。"""
    transport_module._register_well_known_mcp_route()
    transport_module._register_well_known_mcp_route()

    paths = [
        getattr(route, "path", None)
        for route in getattr(server.mcp, "_custom_starlette_routes", ())
    ]

    assert paths.count(transport_module.WELL_KNOWN_MCP_PATH) == 1


async def test_register_well_known_mcp_route_registers_beside_host_method(
    reset_http_app_state: None,
) -> None:
    """宿主已在端点发现路径注册了 POST 时，GET 重定向路由仍注册且两条各自服务。"""

    async def _host_handler(request: Request) -> Response:
        del request
        return PlainTextResponse("host-handler")

    server.mcp.custom_route(
        transport_module.WELL_KNOWN_MCP_PATH, methods=["POST"], include_in_schema=False
    )(_host_handler)
    app = transport_module._build_streamable_app("127.0.0.1", True, "", False)

    served = [
        route.methods
        for route in server.mcp._custom_starlette_routes
        if route.path == transport_module.WELL_KNOWN_MCP_PATH
    ]
    assert served == [{"POST"}, {"GET", "HEAD"}]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        redirect = await client.get("/.well-known/mcp")
        host = await client.post("/.well-known/mcp")

    assert redirect.status_code == 303
    assert redirect.headers["location"] == "/mcp"
    assert host.status_code == 200
    assert host.text == "host-handler"


def test_register_well_known_mcp_route_registers_without_route_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """私有路由表缺失时每次调用都告警并照常注册，transport 侧不加身份守卫。"""
    import seedream_mcp.server.runtime as runtime_module

    fake = RouteCountingServer()
    monkeypatch.setattr(runtime_module, "mcp", fake)
    records: list[dict[str, Any]] = []
    with capture_loguru_records(records, level="ERROR"):
        transport_module._register_well_known_mcp_route()
        transport_module._register_well_known_mcp_route()

    assert fake.custom_route_calls == [transport_module.WELL_KNOWN_MCP_PATH] * 2
    assert [record["message"] for record in records] == [
        "SDK 私有路由表 mcp._custom_starlette_routes 缺失，跳过路由幂等复查，请适配新版 MCP SDK"
    ] * 2


# ==================== ASGI 调用关联作用域 ====================


async def test_call_id_scope_middleware_passes_non_http_scope_through() -> None:
    """lifespan 等非 http 流量直接透传，不开调用关联作用域。"""
    reached: list[object] = []

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        del receive, send
        reached.append(scope["type"])

    middleware = transport_module._CallIdScopeMiddleware(downstream)
    await middleware({"type": "lifespan"}, cast(Receive, None), cast(Send, None))

    assert reached == ["lifespan"]


async def test_call_id_scope_mints_fresh_id_per_request_leg() -> None:
    """每请求腿一 ID：无内层作用域的下游日志同样归因，先后两腿各持相异真实 call_id。"""
    records: list[Any] = []

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        del scope, receive, send
        get_logger().info("handler-stage-probe")

    middleware = transport_module._CallIdScopeMiddleware(downstream)

    with capturing_call_id_records(records):
        await middleware({"type": "http"}, cast(Receive, None), cast(Send, None))
        await middleware({"type": "http"}, cast(Receive, None), cast(Send, None))

    leg_ids = stage_call_ids(records, "handler-stage-probe")
    assert len(leg_ids) == 2
    assert all(is_real_call_id(value) for value in leg_ids)
    assert leg_ids[0] != leg_ids[1]


async def test_body_limit_skip_warning_shares_call_id_with_handler_line() -> None:
    """流中超限跳过补发 413 的传输层告警携带真实 call_id，与同请求 handler 侧行同 ID。

    下游经 call_id_scope 开作用域镜像分发层注册点形态：外层 ASGI 作用域分配 ID、
    内层复用。
    """
    records: list[Any] = []
    frames: list[Message] = [
        {"type": "http.request", "body": b"x" * 600, "more_body": True},
        {"type": "http.request", "body": b"x" * 600, "more_body": False},
    ]
    sent: list[Message] = []

    async def receive() -> Message:
        return frames.pop(0)

    async def send(message: Message) -> None:
        sent.append(message)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        with call_id_scope():
            get_logger().info("handler-stage-probe")
            await send({"type": "http.response.start", "status": 200, "headers": []})
            while True:
                message = await receive()
                if message.get("type") != "http.request" or not message.get("more_body", False):
                    break
            await send({"type": "http.response.body", "body": b"partial"})

    middleware = transport_module._CallIdScopeMiddleware(
        transport_module._LimitRequestBodyMiddleware(downstream, 1024)
    )

    with capturing_call_id_records(records):
        await middleware({"type": "http", "headers": []}, cast(Receive, receive), cast(Send, send))

    assert_single_shared_real_call_id(records, "跳过补发 413", "handler-stage-probe")
    starts = [message for message in sent if message.get("type") == "http.response.start"]
    assert len(starts) == 1
    assert starts[0]["status"] == 200


async def test_error_boundary_log_shares_call_id_with_handler_line() -> None:
    """异常边界的未捕获异常 ERROR 行携带真实 call_id 与堆栈，与同请求 handler 侧行同 ID。"""
    records: list[Any] = []
    sent: list[Message] = []
    failure = RuntimeError("boom")

    async def send(message: Message) -> None:
        sent.append(message)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        del scope, receive
        with call_id_scope():
            get_logger().info("handler-stage-probe")
            raise failure

    middleware = transport_module._CallIdScopeMiddleware(
        transport_module._ErrorBoundaryMiddleware(downstream)
    )

    with capturing_call_id_records(records):
        await middleware({"type": "http", "headers": []}, cast(Receive, None), cast(Send, send))

    assert_single_shared_real_call_id(records, "未捕获异常", "handler-stage-probe")
    assert sent[0]["status"] == 500
    (boundary_record,) = records_with(records, "未捕获异常")
    assert boundary_record["exception"] is not None
    assert boundary_record["exception"].value is failure
    # 补发 500 成功时异常不出边界，不登记。
    assert transport_module._ESCAPED_EXCEPTION.get() is None


async def test_call_id_scope_logs_escaped_failure_after_response_started() -> None:
    """响应已开始的失败：边界不记录直接上抛，最外层恰记一条带真实 call_id 与堆栈的 ERROR，异常继续上抛。"""
    records: list[Any] = []
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        del scope, receive
        with call_id_scope():
            get_logger().info("handler-stage-probe")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("mid-stream failure")

    middleware = transport_module._CallIdScopeMiddleware(
        transport_module._ErrorBoundaryMiddleware(downstream)
    )

    with capturing_call_id_records(records):
        with pytest.raises(RuntimeError, match="mid-stream failure") as exc_info:
            await middleware({"type": "http", "headers": []}, cast(Receive, None), cast(Send, send))

    assert_single_shared_real_call_id(records, "未捕获异常", "handler-stage-probe")
    (escaped_record,) = records_with(records, "未捕获异常")
    assert escaped_record["exception"] is not None
    assert escaped_record["exception"].value is exc_info.value
    assert [message["type"] for message in sent] == ["http.response.start"]
    # 上抛的异常已登记，uvicorn.error 过滤器据此丢弃其重复记录。
    assert transport_module._ESCAPED_EXCEPTION.get() is exc_info.value


async def test_call_id_scope_skips_logging_when_boundary_already_logged() -> None:
    """边界已记录的异常经补发失败重抛到最外层：同一异常不重复记录，恰记一条带真实 call_id 的 ERROR。"""
    records: list[Any] = []
    failure = RuntimeError("boom")

    async def send(message: Message) -> None:
        del message
        raise ConnectionResetError("client gone")

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        del scope, receive
        with call_id_scope():
            get_logger().info("handler-stage-probe")
        raise failure

    middleware = transport_module._CallIdScopeMiddleware(
        transport_module._ErrorBoundaryMiddleware(downstream)
    )

    with capturing_call_id_records(records):
        with pytest.raises(RuntimeError) as exc_info:
            await middleware({"type": "http", "headers": []}, cast(Receive, None), cast(Send, send))

    assert exc_info.value is failure
    assert_single_shared_real_call_id(records, "未捕获异常", "handler-stage-probe")
    (escaped_record,) = records_with(records, "未捕获异常")
    assert escaped_record["exception"] is not None
    assert escaped_record["exception"].value is failure


def _collect_uvicorn_error(monkeypatch: pytest.MonkeyPatch) -> list[logging.LogRecord]:
    """uvicorn.error 的记录只进收集器并返回，同时装配重复记录过滤器。filters 与 handlers 换为用例私有列表，不跨用例泄漏。"""
    collected: list[logging.LogRecord] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            collected.append(record)

    uvicorn_error = logging.getLogger("uvicorn.error")
    monkeypatch.setattr(uvicorn_error, "filters", list(uvicorn_error.filters))
    monkeypatch.setattr(uvicorn_error, "handlers", [])
    monkeypatch.setattr(uvicorn_error, "propagate", False)
    uvicorn_error.addHandler(_Collector())
    transport_module._install_uvicorn_duplicate_filter()
    return collected


async def _cancel_while_send_blocked(
    app: ASGIApp, scope: Scope
) -> tuple[BaseException, BaseException | None]:
    """send 进入后永久阻塞模拟背压，请求 task 就地被取消。

    返回逃逸的取消异常与当时的登记。uvicorn 形态的记录发往 uvicorn.error，过滤器须先经 _collect_uvicorn_error 装配。
    """
    send_entered = asyncio.Event()
    writable = asyncio.Event()
    escaped: list[BaseException] = []
    registered: list[BaseException | None] = []

    async def send(message: Message) -> None:
        del message
        send_entered.set()
        await writable.wait()

    async def uvicorn_run_asgi(scope: Scope, receive: Receive, send: Send) -> None:
        """占 uvicorn run_asgi 的位置：逃逸异常按 uvicorn 形态记录，另上抛供用例断言。"""
        try:
            await app(scope, receive, send)
        except BaseException as exc:
            escaped.append(exc)
            registered.append(transport_module._ESCAPED_EXCEPTION.get())
            logging.getLogger("uvicorn.error").error("Exception in ASGI application", exc_info=exc)
            raise

    task = asyncio.create_task(uvicorn_run_asgi(scope, cast(Receive, None), cast(Send, send)))
    await asyncio.wait_for(send_entered.wait(), timeout=5.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    (cancelled,) = escaped
    assert isinstance(cancelled, asyncio.CancelledError)
    return cancelled, registered[0]


async def test_cancellation_during_boundary_500_send_logs_original_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """补发 500 卡住时请求 task 被取消：取消异常不记录、登记后原样上抛，原异常恰记一条 ERROR，
    uvicorn 对取消异常的「Exception in ASGI application」被过滤器丢弃。"""
    collected = _collect_uvicorn_error(monkeypatch)
    failure = RuntimeError("boom")

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        del scope, receive, send
        raise failure

    app = transport_module._CallIdScopeMiddleware(
        transport_module._ErrorBoundaryMiddleware(downstream)
    )
    records: list[Any] = []
    with capturing_call_id_records(records):
        cancelled, registered = await _cancel_while_send_blocked(
            app, {"type": "http", "headers": []}
        )

    # 登记的是 uvicorn 携带的取消异常本身，过滤器据同一性丢弃 uvicorn 的记录。
    assert registered is cancelled
    assert collected == []
    (error,) = [record for record in records if record["level"].name == "ERROR"]
    assert "未捕获异常" in error["message"]
    assert error["exception"].value is failure


async def test_cancellation_during_rejection_send_keeps_uvicorn_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """拒绝直发 401 卡住时请求 task 被取消：无已记录的原异常，取消异常不登记，
    uvicorn 的「Exception in ASGI application」是唯一记录，不被过滤器丢弃。"""
    collected = _collect_uvicorn_error(monkeypatch)

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        raise AssertionError("未鉴权请求不应进入下游")

    app = transport_module._CallIdScopeMiddleware(
        transport_module._ErrorBoundaryMiddleware(
            transport_module._BearerTokenAuthMiddleware(downstream, "s3cret")
        )
    )
    records: list[Any] = []
    with capturing_call_id_records(records):
        cancelled, registered = await _cancel_while_send_blocked(
            app, {"type": "http", "path": "/mcp", "headers": []}
        )

    assert registered is None
    (record,) = collected
    assert record.exc_info is not None and record.exc_info[1] is cancelled
    assert [item for item in records if item["level"].name == "ERROR"] == []


async def test_call_id_scope_logs_failure_outside_error_boundary() -> None:
    """异常边界之外的外层中间件抛异常：最外层记一条带真实 call_id 与堆栈的 ERROR 后上抛。"""
    records: list[Any] = []

    async def send(message: Message) -> None:
        # 健康探针响应写入即失败，阶段行在失败点记录。
        del message
        get_logger().info("handler-stage-probe")
        raise RuntimeError("response write failed")

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        raise AssertionError("健康探针短路不应进入下游")

    # 生产链序：健康检查在异常边界之外，其直发不经尽力发送，写失败逃逸到最外层。
    middleware = transport_module._CallIdScopeMiddleware(
        transport_module._HealthCheckMiddleware(
            transport_module._ErrorBoundaryMiddleware(downstream)
        )
    )
    scope = {"type": "http", "method": "GET", "path": "/health", "headers": []}

    with capturing_call_id_records(records):
        with pytest.raises(RuntimeError, match="response write failed") as exc_info:
            await middleware(scope, cast(Receive, None), cast(Send, send))

    assert_single_shared_real_call_id(records, "未捕获异常", "handler-stage-probe")
    (outer_record,) = records_with(records, "未捕获异常")
    assert outer_record["exception"] is not None
    assert outer_record["exception"].value is exc_info.value


async def test_call_id_scope_reraises_cancellation_without_logging() -> None:
    """asyncio.CancelledError 不记为未捕获异常，原样上抛。"""
    records: list[Any] = []

    async def downstream(scope, receive, send):  # type: ignore[no-untyped-def]
        del scope, receive, send
        raise asyncio.CancelledError()

    middleware = transport_module._CallIdScopeMiddleware(downstream)

    with capturing_call_id_records(records):
        with pytest.raises(asyncio.CancelledError):
            await middleware({"type": "http", "headers": []}, cast(Receive, None), cast(Send, None))

    assert stage_call_ids(records, "未捕获异常") == []


async def test_uvicorn_duplicate_filter_drops_only_logged_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """uvicorn.error 过滤器只丢弃与已登记逃逸异常同一的记录。

    并发 task 各丢各的且登记互不可见。
    """
    uvicorn_error = logging.getLogger("uvicorn.error")
    collected = _collect_uvicorn_error(monkeypatch)

    def carried_exceptions() -> list[BaseException | None]:
        """收集器收到的各记录所携带的异常，无异常记录为 None。"""
        return [record.exc_info[1] if record.exc_info else None for record in collected]

    def register(exc: BaseException) -> None:
        """按中间件上抛路径的次序：先记录后登记。"""
        transport_module._log_escaped_exception(exc)
        transport_module._ESCAPED_EXCEPTION.set(exc)

    project_logged = RuntimeError("logged by project")
    never_logged = RuntimeError("never logged by project")
    cancelled = asyncio.CancelledError()
    project_records: list[str] = []
    with capture_loguru_messages(project_records):
        register(project_logged)
        uvicorn_error.error("Exception in ASGI application", exc_info=project_logged)
        uvicorn_error.error("Exception in ASGI application", exc_info=never_logged)
        uvicorn_error.error("Exception in ASGI application", exc_info=cancelled)
        uvicorn_error.error("ASGI callable returned without completing response.")

        assert carried_exceptions() == [never_logged, cancelled, None]

        first = RuntimeError("first")
        second = RuntimeError("second")
        collected.clear()

        async def register_then_report(own: BaseException, other: BaseException) -> None:
            register(own)
            uvicorn_error.error("Exception in ASGI application", exc_info=own)
            uvicorn_error.error("Exception in ASGI application", exc_info=other)

        async def report_other_then_register(other: BaseException, own: BaseException) -> None:
            # 先报对方已登记的异常再登记自己：共享登记表会在此处错误丢弃对方。
            uvicorn_error.error("Exception in ASGI application", exc_info=other)
            register(own)
            uvicorn_error.error("Exception in ASGI application", exc_info=own)

        await asyncio.gather(
            register_then_report(first, second), report_other_then_register(first, second)
        )

    # 各 task 只丢弃自己登记的异常。
    assert {id(exc) for exc in carried_exceptions()} == {id(first), id(second)}
    # 子 task 的登记不回写本 task。
    assert transport_module._ESCAPED_EXCEPTION.get() is project_logged
    # 项目侧对三个相异异常各记一条，被丢弃的只是 uvicorn 侧的重复记录。
    assert sum("未捕获异常" in message for message in project_records) == 3


def test_install_uvicorn_duplicate_filter_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重复安装不叠加：uvicorn.error 上本项目安装的过滤器恰一个。"""
    uvicorn_error = logging.getLogger("uvicorn.error")
    monkeypatch.setattr(
        uvicorn_error,
        "filters",
        [
            item
            for item in uvicorn_error.filters
            if not isinstance(item, transport_module._UvicornDuplicateExceptionFilter)
        ],
    )

    transport_module._install_uvicorn_duplicate_filter()
    transport_module._install_uvicorn_duplicate_filter()

    installed = [
        item
        for item in uvicorn_error.filters
        if isinstance(item, transport_module._UvicornDuplicateExceptionFilter)
    ]
    assert len(installed) == 1
