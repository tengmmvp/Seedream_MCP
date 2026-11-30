"""Web 操作台路由注册测试：注册形态、幂等性与默认关闭形态。

默认关闭是部署面的关键契约：未调用 register_web_routes 时构建的 app 不含任何
/web 路径端点，404 即为未开启 Web 的全部暴露面。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from _lib.log_fakes import capture_loguru_records
from _lib.web_fixtures import (
    EXPECTED_WEB_PATHS,
    RouteCountingServer,
    build_web_app,
    make_images_root_unresolvable,
    prepare_static_dir,
    web_asgi_client,
    web_get,
    write_workspace_config,
)
from seedream_mcp.webapp.constants import WEB_API_BROWSE


class _FakeServer:
    """镜像 custom_route 与 _custom_starlette_routes 最小面的 MCPServer 替身，methods 归一化同 Route。"""

    def __init__(self) -> None:
        self._custom_starlette_routes: list[Any] = []

    def custom_route(self, path: str, methods: Any = None, include_in_schema: bool = True) -> Any:
        served = None if methods is None else {method.upper() for method in methods}
        if served and "GET" in served:
            served.add("HEAD")

        def decorator(handler: Any) -> Any:
            self._custom_starlette_routes.append(
                SimpleNamespace(path=path, methods=served, handler=handler)
            )
            return handler

        return decorator


async def _host_handler(request: Request) -> Response:
    del request
    return PlainTextResponse("host-handler")


def test_register_web_routes_registers_expected_paths(clean_web_routes: None) -> None:
    """注册后 MCPServer 自定义路由恰好覆盖全部 Web 端点路径，无多余亦无遗漏。

    项目内 custom_route 注册仅来自 Web 域，注册表内容恰为全部 Web 端点路径；
    兜底 catch-all 由 mount_web_static 直接追加到 app 路由表，不进入本断言集合。
    """
    from seedream_mcp.server.runtime import mcp
    from seedream_mcp.webapp import register_web_routes

    register_web_routes()

    registered = {getattr(route, "path", None) for route in mcp._custom_starlette_routes}
    assert registered == EXPECTED_WEB_PATHS


def test_register_web_routes_is_idempotent(clean_web_routes: None) -> None:
    """重复调用注册不产生重复路由。"""
    from seedream_mcp.server.runtime import mcp
    from seedream_mcp.webapp import register_web_routes

    register_web_routes()
    count_first = len(mcp._custom_starlette_routes)
    register_web_routes()

    assert len(mcp._custom_starlette_routes) == count_first


def test_register_web_routes_reregisters_for_recreated_server(
    clean_web_routes: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """宿主重造 MCPServer 实例后新实例照常注册，上一实例的登记不使新实例被跳过。"""
    import seedream_mcp.server.runtime as runtime_module
    from seedream_mcp.webapp import register_web_routes

    register_web_routes()
    fresh = _FakeServer()
    monkeypatch.setattr(runtime_module, "mcp", fresh)

    register_web_routes()

    registered = {route.path for route in fresh._custom_starlette_routes}
    assert registered == EXPECTED_WEB_PATHS


def test_register_web_routes_reregisters_after_route_table_cleared(
    clean_web_routes: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """路由表被外部清空后重复调用补注册全部路由：判重读活体表，不依赖实例登记。"""
    import seedream_mcp.server.runtime as runtime_module
    from seedream_mcp.webapp import register_web_routes

    fresh = _FakeServer()
    monkeypatch.setattr(runtime_module, "mcp", fresh)
    register_web_routes()
    fresh._custom_starlette_routes.clear()

    register_web_routes()

    registered = {route.path for route in fresh._custom_starlette_routes}
    assert registered == EXPECTED_WEB_PATHS


def test_register_web_routes_guard_falls_back_to_identity_without_route_table(
    clean_web_routes: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """私有路由表缺失时守卫退回纯身份判定：二次调用不再注册任何路由。"""
    import seedream_mcp.server.runtime as runtime_module
    from seedream_mcp.webapp import register_web_routes

    fresh = RouteCountingServer()
    monkeypatch.setattr(runtime_module, "mcp", fresh)

    register_web_routes()
    first_count = len(fresh.custom_route_calls)
    register_web_routes()

    assert first_count == len(EXPECTED_WEB_PATHS)
    assert len(fresh.custom_route_calls) == first_count


async def test_register_web_routes_keeps_console_route_beside_host_method(
    tmp_path: Path, clean_web_routes: None, reset_http_app_state: None
) -> None:
    """宿主已在同路径注册了 GET 时，操作台的 POST 路由仍注册且两条各自服务。

    Starlette 对路径命中而方法不在集合内的路由回 PARTIAL 并继续向后匹配，
    两组方法可以并列服务，仅按路径判重会吞掉操作台路由。
    """
    from seedream_mcp.server.runtime import mcp

    write_workspace_config(tmp_path)
    mcp.custom_route(WEB_API_BROWSE, methods=["GET"], include_in_schema=False)(_host_handler)
    app = build_web_app()

    served = [
        route.methods for route in mcp._custom_starlette_routes if route.path == WEB_API_BROWSE
    ]
    assert served == [{"GET", "HEAD"}, {"POST"}]
    async with web_asgi_client(app) as client:
        host_response = await client.get(WEB_API_BROWSE)
        console_response = await client.post(WEB_API_BROWSE, json={"show_details": True})

    assert host_response.status_code == 200
    assert host_response.text == "host-handler"
    assert console_response.status_code == 200
    assert "count" in console_response.json()


def test_register_web_routes_skips_route_already_registered_with_same_method(
    clean_web_routes: None,
) -> None:
    """宿主已在同路径注册了相同方法时仅跳过该条并告警，告警附路径与方法。"""
    from seedream_mcp.server.runtime import mcp
    from seedream_mcp.webapp import register_web_routes

    mcp.custom_route(WEB_API_BROWSE, methods=["POST"], include_in_schema=False)(_host_handler)
    records: list[dict[str, Any]] = []
    with capture_loguru_records(records, level="WARNING"):
        register_web_routes()

    routes_at_path = [
        route for route in mcp._custom_starlette_routes if route.path == WEB_API_BROWSE
    ]
    assert [route.endpoint for route in routes_at_path] == [_host_handler]
    assert {route.path for route in mcp._custom_starlette_routes} == EXPECTED_WEB_PATHS
    assert [record["message"] for record in records] == [
        "Web 路由 /web/api/browse POST 已注册，跳过重复注册"
    ]


async def test_web_endpoints_absent_when_not_registered(
    tmp_path: Path, clean_web_routes: None, reset_http_app_state: None
) -> None:
    """未注册时构建的 app 对 /、/web 与全部 API 路径回 404，锁定默认关闭。"""
    write_workspace_config(tmp_path)
    app = build_web_app(web_enabled=False)

    async with web_asgi_client(app) as client:
        root_response = await client.get("/")
        index_response = await client.get("/web")
        api_response = await client.get("/web/api/config-info")

    assert root_response.status_code == 404
    assert index_response.status_code == 404
    assert api_response.status_code == 404


async def test_root_redirects_to_web_index(
    tmp_path: Path, clean_web_routes: None, reset_http_app_state: None
) -> None:
    """Web 开启时根路径重定向到操作台入口。"""
    write_workspace_config(tmp_path)
    app = build_web_app()

    async with web_asgi_client(app) as client:
        response = await client.get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/web"


async def test_config_info_reachable_when_registered(
    tmp_path: Path, clean_web_routes: None, reset_http_app_state: None
) -> None:
    """注册并构建后 config-info 返回模型信息与图片目录可用性布尔。"""
    write_workspace_config(tmp_path)
    app = build_web_app()

    response = await web_get(app, "/web/api/config-info")

    assert response.status_code == 200
    payload = response.json()
    assert payload["models"]
    assert all("allowed_presets" in model for model in payload["models"])
    assert payload["images_root_available"] is True
    assert "images_root" not in payload
    # 格式过滤器选项的单一来源，缺失会使前端退化到仅「全部」。
    from seedream_mcp.utils.core.formats import SUPPORTED_IMAGE_EXTENSIONS_ORDERED

    assert payload["supported_extensions"] == list(SUPPORTED_IMAGE_EXTENSIONS_ORDERED)


async def test_config_info_response_is_not_cacheable(
    tmp_path: Path, clean_web_routes: None, reset_http_app_state: None
) -> None:
    """config-info 附 cache-control: no-store，鉴权探测状态不落代理缓存。"""
    write_workspace_config(tmp_path)
    app = build_web_app()

    response = await web_get(app, "/web/api/config-info")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


async def test_config_info_reports_images_root_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_web_routes: None,
    reset_http_app_state: None,
) -> None:
    """图片目录不可解析时回 False，且不出现任何路径字段。"""
    make_images_root_unresolvable(monkeypatch, tmp_path)
    app = build_web_app()

    response = await web_get(app, "/web/api/config-info")

    assert response.status_code == 200
    payload = response.json()
    assert payload["images_root_available"] is False
    assert "images_root" not in payload


def test_mount_web_static_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """重复挂载不叠加 Mount 条目，目录缺失时跳过不抛异常。"""
    from starlette.routing import Mount

    from seedream_mcp.webapp import constants as web_constants
    from seedream_mcp.webapp import routes as routes_module

    prepare_static_dir(monkeypatch, tmp_path)
    app: Any = type("_App", (), {"routes": []})()

    routes_module.mount_web_static(app)
    routes_module.mount_web_static(app)

    mounts = [r for r in app.routes if isinstance(r, Mount)]
    assert len(mounts) == 1
    assert mounts[0].path == "/web/static"

    missing_dir = tmp_path / "missing"
    monkeypatch.setattr(web_constants, "STATIC_DIR", missing_dir)
    empty_app: Any = type("_App", (), {"routes": []})()
    routes_module.mount_web_static(empty_app)
    assert empty_app.routes == []
