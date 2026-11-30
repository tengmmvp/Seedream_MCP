"""streamable-http 端到端测试：经 httpx ASGITransport 或真端口 uvicorn 驱动真实 ASGI 栈。

覆盖 Bearer 鉴权、请求体上限、健康检查等中间件集成，
tools/call 平铺参数反序列化与 CallToolResult 返回，
SDK 内层 DNS rebinding 防护按绑定地址重配，
以及真端口 uvicorn 生产启动器冒烟与逃逸异常单条记录。

httpx.ASGITransport 不驱动 ASGI lifespan，
触达 MCP 应用的用例以共享 _asgi_fakes._LifespanManager 显式运行 session_manager 生命周期。
401/413 由中间件在应用前短路，不依赖 lifespan。
"""

import asyncio
import json
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
import uvicorn

import seedream_mcp.server.runtime as runtime
import seedream_mcp.server.transport as transport_module
from seedream_mcp.client import SeedreamClient
from seedream_mcp.config import SeedreamConfig
from seedream_mcp.server.transport import _transport_security_for_host
from seedream_mcp.utils.core.errors import SeedreamValidationError

from _lib.asgi_fakes import _LifespanManager, _assemble_streamable_http_app, build_transport_app
from _lib.log_fakes import capturing_call_id_records, is_real_call_id, records_with
from _lib.web_fixtures import web_asgi_client

# MCPServer streamable-http 默认 MCP 端点路径。
_MCP_PATH = "/mcp"


def _mcp_request(method: str, request_id: int = 1) -> bytes:
    """构造 MCP JSON-RPC 2.0 请求体。"""
    return json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method}).encode("utf-8")


def _tools_call_request(name: str, arguments: dict[str, Any]) -> bytes:
    """构造 MCP tools/call JSON-RPC 2.0 请求体，arguments 为工具级平铺参数。"""
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    ).encode("utf-8")


# 传输栈复位 fixture reset_http_app_state，
# 在 lifespan 复位之上额外清空 streamable-http 会话管理器引用。


async def test_e2e_valid_token_tools_list_returns_200(reset_http_app_state: None) -> None:
    """合法 Bearer + 正常请求体经两中间件放行，触达 MCP 应用返回 200。

    stateless 模式下 ServerSession 以 Initialized 态启动，tools/list 无需先发 initialize。
    json_response=True 使响应为确定性 JSON 200，避免 SSE 流在 ASGITransport 下的不确定性。
    """
    app = build_transport_app("s3cret", stateless=True, json_response=True)

    async with _LifespanManager(app):
        async with web_asgi_client(app) as client:
            response = await client.post(
                _MCP_PATH,
                content=_mcp_request("tools/list"),
                headers={
                    "authorization": "Bearer s3cret",
                    "content-type": "application/json",
                    "accept": "application/json, text/event-stream",
                },
            )

    assert response.status_code == 200
    # 响应体须为合法 JSON-RPC 2.0，且 tools/list 结果非空。
    body = response.json()
    assert body["jsonrpc"] == "2.0"
    assert body["id"] == 1
    assert "error" not in body
    tools = body["result"]["tools"]
    assert isinstance(tools, list)
    assert len(tools) > 0


async def test_e2e_missing_bearer_token_returns_401(reset_http_app_state: None) -> None:
    """无 Authorization 头由 Bearer 中间件最外层短路返回 401 裸质询，不触达应用。"""
    app = build_transport_app("s3cret")
    async with web_asgi_client(app) as client:
        response = await client.post(
            _MCP_PATH,
            content=_mcp_request("tools/list"),
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"] == "missing_token"
    assert response.json()["error_description"] == "Authentication required"


async def test_e2e_wrong_bearer_token_returns_401(reset_http_app_state: None) -> None:
    """错误 Bearer 令牌经 hmac.compare_digest 判定不匹配，返回 401 并附 invalid_token 质询。"""
    app = build_transport_app("s3cret")
    async with web_asgi_client(app) as client:
        response = await client.post(
            _MCP_PATH,
            content=_mcp_request("tools/list"),
            headers={
                "authorization": "Bearer wrong-token",
                "content-type": "application/json",
            },
        )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == 'Bearer error="invalid_token"'
    assert response.json()["error"] == "invalid_token"
    assert response.json()["error_description"] == "Invalid or expired token"


async def test_e2e_oversized_body_returns_413(reset_http_app_state: None) -> None:
    """请求体超 Content-Length 上限由请求体中间件在鉴权前返回 413。

    不携带令牌仍回 413 而非 401，证明拦截位于鉴权层之外；上限取配置合法下限
    1MB 并以 1MB+1 请求体走全栈，单值与配置解析由 test_request_body_limit 覆盖。
    """
    app = build_transport_app("s3cret", body_limit=1024 * 1024)
    async with web_asgi_client(app) as client:
        response = await client.post(
            _MCP_PATH,
            content=b"x" * (1024 * 1024 + 1),
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 413
    assert response.json()["error"] == "request_too_large"
    assert response.json()["error_description"] == "Request body exceeds limit"


async def test_e2e_large_mcp_body_traverses_admission(reset_http_app_state: None) -> None:
    """超过准入阈值的大请求体经传输层流式准入到达 MCP 应用。

    5MB 非法 JSON 走全栈（准入中间件取许可限时读体，tee 原样转发），
    MCP 应用以 -32700 解析错误应答，证明流式准入对 /mcp 载体透明。
    """
    app = build_transport_app("s3cret", stateless=True, json_response=True)
    async with _LifespanManager(app):
        async with web_asgi_client(app) as client:
            response = await client.post(
                _MCP_PATH,
                content=b"x" * (5 * 1024 * 1024),
                headers={
                    "authorization": "Bearer s3cret",
                    "content-type": "application/json",
                    "accept": "application/json, text/event-stream",
                },
            )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32700


async def test_e2e_health_check_returns_200_without_token(reset_http_app_state: None) -> None:
    """GET /health 由最外层健康检查中间件短路返回 200，无需 Bearer 令牌。"""
    app = build_transport_app("s3cret")
    async with web_asgi_client(app) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_e2e_tools_call_flat_params_success(
    monkeypatch: pytest.MonkeyPatch, reset_http_app_state: None
) -> None:
    """平铺参数经真实 tools/call 路径反序列化成功，返回 200 与结构化输出。

    text_to_image 以类级 fake 替换并捕获入参，锁定平铺键名到客户端入参的透传链路；
    auto_save 显式关闭以避免占位 URL 触发真实下载，structuredContent 经 outputSchema
    校验。
    """
    captured: dict[str, Any] = {}

    async def fake_text_to_image(self: Any, **kwargs: Any) -> dict[str, Any]:
        del self
        captured.update(kwargs)
        return {
            "success": True,
            "data": [{"url": "https://example.com/out.png"}],
            "usage": {"generated_images": 1},
            "status": "completed",
        }

    monkeypatch.setattr(SeedreamClient, "text_to_image", fake_text_to_image)
    app = build_transport_app("s3cret", stateless=True, json_response=True)

    async with _LifespanManager(app):
        async with web_asgi_client(app) as client:
            response = await client.post(
                _MCP_PATH,
                content=_tools_call_request(
                    "text_to_image",
                    {
                        "prompt": "一只戴墨镜的猫坐在月球上",
                        "size": "2K",
                        "watermark": False,
                        "response_format": "url",
                        "auto_save": False,
                    },
                ),
                headers={
                    "authorization": "Bearer s3cret",
                    "content-type": "application/json",
                    "accept": "application/json, text/event-stream",
                },
            )

    assert response.status_code == 200
    body = response.json()
    assert body["jsonrpc"] == "2.0"
    assert body["id"] == 1
    assert "error" not in body
    result = body["result"]
    assert result["isError"] is False
    structured = result["structuredContent"]
    assert structured["tool"] == "text_to_image"
    assert structured["success"] is True
    assert structured["data"][0]["url"] == "https://example.com/out.png"
    # 平铺参数经完整调用链透传到客户端入参。
    assert captured["prompt"] == "一只戴墨镜的猫坐在月球上"
    assert captured["size"] == "2K"
    assert captured["watermark"] is False


async def test_e2e_tools_call_error_result_is_error_passthrough(
    monkeypatch: pytest.MonkeyPatch, reset_http_app_state: None
) -> None:
    """下游校验失败经处理器封装为 isError 结果透传，仍以 HTTP 200 的 JSON-RPC 返回。

    工具级失败不上升为 JSON-RPC error，客户端据 isError 分支处理。
    """
    captured: dict[str, Any] = {}

    async def failing_text_to_image(self: Any, **kwargs: Any) -> dict[str, Any]:
        del self, kwargs
        captured["called"] = True
        raise SeedreamValidationError("提示词不能为空", field="prompt", value="")

    monkeypatch.setattr(SeedreamClient, "text_to_image", failing_text_to_image)
    app = build_transport_app("s3cret", stateless=True, json_response=True)

    async with _LifespanManager(app):
        async with web_asgi_client(app) as client:
            response = await client.post(
                _MCP_PATH,
                content=_tools_call_request(
                    "text_to_image", {"prompt": "一只猫", "auto_save": False}
                ),
                headers={
                    "authorization": "Bearer s3cret",
                    "content-type": "application/json",
                    "accept": "application/json, text/event-stream",
                },
            )

    assert response.status_code == 200
    body = response.json()
    assert body["jsonrpc"] == "2.0"
    assert "error" not in body
    assert captured.get("called") is True
    result = body["result"]
    assert result["isError"] is True
    structured = result["structuredContent"]
    assert structured["success"] is False
    assert structured["status"] == "failed"
    assert "提示词不能为空" in structured["error"]["message"]


async def _post_mcp_with_host(
    app: Any, host_header: str, origin_header: str | None = None
) -> httpx.Response:
    """以指定 Host 头与可选 Origin 头经完整 ASGI 栈发起 tools/list 请求。"""
    async with _LifespanManager(app):
        async with web_asgi_client(app, "http://127.0.0.1:8000") as client:
            headers = {
                "host": host_header,
                "authorization": "Bearer s3cret",
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
            }
            if origin_header is not None:
                headers["origin"] = origin_header
            return await client.post(
                _MCP_PATH,
                content=_mcp_request("tools/list"),
                headers=headers,
            )


async def test_e2e_non_loopback_bind_accepts_non_loopback_host(
    reset_http_app_state: None,
) -> None:
    """通配绑定未配置 hosts 时 SDK 内层 Host 校验关闭，外部域名 Host 正常返回 200。

    通配绑定派生不出白名单，防护由强制 Bearer 鉴权承担。
    """
    app = build_transport_app("s3cret", stateless=True, json_response=True, host="0.0.0.0")

    response = await _post_mcp_with_host(app, "mcp.example.com")

    assert response.status_code == 200
    body = response.json()
    assert body["jsonrpc"] == "2.0"
    assert "error" not in body


async def test_e2e_cors_preflight_answered_without_token(
    reset_http_app_state: None,
) -> None:
    """配置允许 origin 时 OPTIONS 预检由 CORS 层在鉴权之外应答，免 Bearer 令牌。"""
    config = SeedreamConfig(api_key="test_key", http_allowed_origins=("https://app.example.com",))
    app = _assemble_streamable_http_app("s3cret", config=config)

    async with web_asgi_client(app, "http://127.0.0.1:8000") as client:
        response = await client.options(
            _MCP_PATH,
            headers={
                "origin": "https://app.example.com",
                "access-control-request-method": "POST",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://app.example.com"
    assert "POST" in response.headers["access-control-allow-methods"]


async def test_e2e_loopback_bind_guard_rejects_external_host_before_sdk_allowlist(
    reset_http_app_state: None,
) -> None:
    """回环绑定下外部域名 Host 被最外层自定义 Host 守卫以 403 先行短路。

    分层断言同时锁定 SDK 内层白名单仍按回环绑定配置，自定义守卫失效时内层仍兜底。
    """
    app = build_transport_app("s3cret", stateless=True, json_response=True, host="127.0.0.1")

    response = await _post_mcp_with_host(app, "mcp.example.com")

    assert response.status_code == 403
    assert response.json()["error"] == "invalid_host"
    assert response.json()["error_description"] == "Host not allowed"
    security = _transport_security_for_host("127.0.0.1")
    assert security.enable_dns_rebinding_protection is True
    assert "127.0.0.1:*" in security.allowed_hosts


async def test_e2e_loopback_bind_accepts_default_port_header_forms(
    reset_http_app_state: None,
) -> None:
    """回环绑定下无端口 Host 与 Origin 头经外层守卫与 SDK 内层白名单双双放行。

    --port 80/443 部署的客户端按 RFC 9110 省略端口，白名单缺裸形态时无端口
    头被 SDK 内层 421/403 误拒。
    """
    app = build_transport_app("s3cret", stateless=True, json_response=True, host="127.0.0.1")

    response = await _post_mcp_with_host(app, "127.0.0.1", "http://127.0.0.1")

    assert response.status_code == 200
    body = response.json()
    assert body["jsonrpc"] == "2.0"
    assert "error" not in body


async def test_e2e_localhost_bind_keeps_sdk_host_allowlist(
    reset_http_app_state: None,
) -> None:
    """localhost 绑定保留 SDK 内层 Host 白名单，外部域名 Host 被内层以 421 拒绝。

    localhost 若按派生逻辑关闭内层防护，hosts 污染使监听实际暴露公网后请求将失去
    全部 Host 头防线。第二个 app 经 streamable_http_app 无条件新建会话管理器，两次
    lifespan 进入各运行一次。
    """
    app = build_transport_app("s3cret", stateless=True, json_response=True, host="localhost")

    allowed = await _post_mcp_with_host(app, "localhost:8000")
    assert allowed.status_code == 200
    body = allowed.json()
    assert body["jsonrpc"] == "2.0"
    assert "error" not in body

    app = build_transport_app("s3cret", stateless=True, json_response=True, host="localhost")
    rejected = await _post_mcp_with_host(app, "mcp.example.com")
    assert rejected.status_code == 421

    security = _transport_security_for_host("localhost")
    assert security.enable_dns_rebinding_protection is True
    assert "localhost:*" in security.allowed_hosts


# ==================== 生产启动器真端口冒烟 ====================


def _pick_free_port() -> int:
    """占用一个 127.0.0.1 随机空闲端口并释放，返回端口号供服务器绑定。

    bind 失败时换下一个端口重试一次，仍失败则上抛。
    """
    for _ in range(2):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", 0))
                return int(sock.getsockname()[1])
        except OSError:
            continue
    raise OSError("两次尝试均未能绑定 127.0.0.1 空闲端口")


async def _start_smoke_server_and_wait(
    port: int, thread_errors: list[BaseException]
) -> tuple[threading.Thread, bool]:
    """后台线程运行生产启动器并等待端口可连接，返回线程与是否就绪。

    服务线程先于端口可连接退出时立即返回失败，不空耗等待时限；未就绪时线程
    句柄仍随返回值交回，供调用方收尾后换端口重试。
    """

    def _serve() -> None:
        try:
            transport_module.run_streamable_http("127.0.0.1", port, "")
        except BaseException as exc:
            thread_errors.append(exc)

    thread = threading.Thread(target=_serve, name="seedream-http-smoke", daemon=True)
    thread.start()
    deadline = time.monotonic() + 20.0
    while True:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                return thread, True
        except OSError:
            if not thread.is_alive() or time.monotonic() > deadline:
                return thread, False
            await asyncio.sleep(0.05)


async def test_smoke_wait_fails_fast_when_server_thread_dies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """服务线程即刻致命失败时就绪等待立即返回失败，不空耗等待时限。"""

    def _fatal(host: str, port: int, token: str) -> None:
        raise RuntimeError("startup boom")

    monkeypatch.setattr(transport_module, "run_streamable_http", _fatal)
    thread_errors: list[BaseException] = []
    started = time.monotonic()

    thread, listening = await _start_smoke_server_and_wait(_pick_free_port(), thread_errors)

    assert listening is False
    assert not thread.is_alive()
    assert len(thread_errors) == 1
    assert time.monotonic() - started < 5.0


@dataclass
class _RunningServer:
    """真端口生产启动器句柄：就绪端口、服务线程、捕获的 uvicorn.Server 与线程抛出的异常。"""

    port: int
    thread: threading.Thread
    servers: list[uvicorn.Server]
    thread_errors: list[BaseException]

    def stop(self) -> None:
        """置 should_exit 并以 30 秒上限 join 线程，防关闭链挂死。"""
        for server in self.servers:
            server.should_exit = True
        self.thread.join(timeout=30.0)


async def _start_production_server(monkeypatch: pytest.MonkeyPatch) -> _RunningServer:
    """后台线程经 run_streamable_http 启动生产栈并等待端口可连接。

    uvicorn.Server 替换为捕获子类以回收 should_exit 句柄。
    端口被抢等监听未就绪时收尾线程并换端口重试一次。
    """
    created_servers: list[uvicorn.Server] = []

    class _CapturingServer(uvicorn.Server):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            created_servers.append(self)

    monkeypatch.setattr(uvicorn, "Server", _CapturingServer)

    thread_errors: list[BaseException] = []
    thread: threading.Thread | None = None
    listening = False
    port = 0
    for _ in range(2):
        port = _pick_free_port()
        thread, listening = await _start_smoke_server_and_wait(port, thread_errors)
        if listening:
            break
        # 监听未就绪：收尾本线程后丢弃失败痕迹，换端口重试一次。
        for created in created_servers:
            created.should_exit = True
        thread.join(timeout=30.0)
        thread_errors.clear()
    if not listening:
        pytest.fail("streamable-http 冒烟服务器未在时限内开始监听")

    assert thread is not None
    return _RunningServer(port, thread, created_servers, thread_errors)


@pytest.mark.slow
async def test_run_streamable_http_sse_smoke_and_graceful_shutdown(
    monkeypatch: pytest.MonkeyPatch, reset_http_app_state: None
) -> None:
    """生产启动器真端口冒烟：默认 SSE 模式完成工具列表后优雅关闭无异常无挂起。

    run_streamable_http 在后台线程以真实 uvicorn 监听随机端口，全链走生产代码。
    """
    from mcp.client import Client

    running = await _start_production_server(monkeypatch)

    try:
        async with Client(
            f"http://127.0.0.1:{running.port}/mcp", mode="legacy", read_timeout_seconds=10.0
        ) as client:
            server_info = client.server_info
            assert server_info is not None
            assert server_info.version == runtime.SERVER_VERSION
            tools = await client.list_tools()
            assert len(tools.tools) == 7

        assert running.servers, "uvicorn.Server 未按生产路径构造"
        running.servers[-1].should_exit = True
    finally:
        running.stop()

    assert not running.thread.is_alive(), "run_streamable_http 优雅关闭链挂起"
    assert running.thread_errors == []


@pytest.mark.slow
async def test_run_streamable_http_logs_escaped_exception_once(
    monkeypatch: pytest.MonkeyPatch, reset_http_app_state: None
) -> None:
    """生产启动器真端口：响应已开始后的逃逸异常恰记一条带真实 call_id 的 ERROR。

    uvicorn 对同一异常的「Exception in ASGI application」重复记录被 uvicorn.error 过滤器丢弃。
    真端口链路锁定项目记录与 uvicorn 记录同处一个请求 task 上下文。
    """
    failure = RuntimeError("mid-stream failure")

    class _EscapingEndpoint:
        """发出响应头后抛出预设异常的裸 ASGI 端点。"""

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            del scope, receive
            await send({"type": "http.response.start", "status": 200, "headers": []})
            raise failure

    # 注册须先于服务线程启动：路由表在 streamable_http_app 构造时一次性拷贝。
    probe_path = "/probe/escaped-exception"
    runtime.mcp.custom_route(probe_path, methods=["GET"], include_in_schema=False)(
        _EscapingEndpoint()
    )
    records: list[Any] = []
    with capturing_call_id_records(records, level="ERROR"):
        running = await _start_production_server(monkeypatch)
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", running.port)
            writer.write(f"GET {probe_path} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode("ascii"))
            await writer.drain()
            # uvicorn 先记录逃逸异常再关闭传输，读到 EOF 时记录已落定。
            response = await asyncio.wait_for(reader.read(), timeout=10.0)
            writer.close()
        finally:
            running.stop()

    assert response.startswith(b"HTTP/1.1 200"), response[:64]
    (escaped_record,) = records_with(records, "未捕获异常")
    assert is_real_call_id(escaped_record["extra"]["call_id"])
    assert escaped_record["exception"].value is failure
    assert records_with(records, "Exception in ASGI application") == []
