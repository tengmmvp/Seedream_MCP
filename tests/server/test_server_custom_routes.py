"""SDK 私有路由表助手的单元测试与单一来源守护。

locate_custom_routes 与 custom_route_registered 是 Web 路由注册与端点发现路由共用的幂等复查面。
Starlette 为同路径不同方法的两条路由各自服务，判重因此同时看路径与方法，
仅按路径判重会吞掉宿主先注册了其他方法的操作台路由。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

import seedream_mcp
from _lib.log_fakes import capture_loguru_records
from seedream_mcp.server.runtime import custom_route_registered, locate_custom_routes

_MISSING_TABLE_ERROR = (
    "SDK 私有路由表 mcp._custom_starlette_routes 缺失，跳过路由幂等复查，请适配新版 MCP SDK"
)


def test_locate_custom_routes_returns_live_table_reference() -> None:
    """返回的是表对象本身。"""
    table: list[Any] = []
    server = SimpleNamespace(_custom_starlette_routes=table)

    located = locate_custom_routes(server)

    assert located is table


def test_locate_custom_routes_errors_and_returns_none_when_table_missing() -> None:
    """属性缺失时记一条 ERROR 并返回 None。"""
    records: list[dict[str, Any]] = []
    with capture_loguru_records(records, level="ERROR"):
        located = locate_custom_routes(SimpleNamespace())

    assert located is None
    assert [record["message"] for record in records] == [_MISSING_TABLE_ERROR]


async def _ok(request: Request) -> Response:
    del request
    return Response()


def test_custom_route_registered_reads_starlette_route_methods_face() -> None:
    """真实 Route 的 GET 自动附 HEAD，判重读到的即 Starlette 实际服务的方法集。"""
    route = Route("/x", _ok, methods=["GET"])

    assert custom_route_registered([route], "/x", ["GET"]) is True
    assert custom_route_registered([route], "/x", ["HEAD"]) is True
    assert custom_route_registered([route], "/x", ["POST"]) is False


@pytest.mark.parametrize(
    ("route", "wanted", "expected"),
    [
        pytest.param(
            SimpleNamespace(path="/x", methods={"POST"}), ["POST"], True, id="exact_duplicate"
        ),
        pytest.param(
            SimpleNamespace(path="/x", methods={"GET", "HEAD"}),
            ["GET"],
            True,
            id="strict_superset_route_covers_candidate",
        ),
        pytest.param(
            SimpleNamespace(path="/x", methods={"GET", "HEAD"}),
            ["POST"],
            False,
            id="host_registered_other_method",
        ),
        pytest.param(
            SimpleNamespace(path="/x", methods={"GET"}),
            ["GET", "POST"],
            False,
            id="partial_overlap",
        ),
        pytest.param(
            SimpleNamespace(path="/x", methods={"GET", "POST"}),
            ["POST", "GET"],
            True,
            id="same_set_different_order",
        ),
        pytest.param(
            SimpleNamespace(path="/x", methods={"HEAD"}), ["GET"], False, id="head_only_route"
        ),
        pytest.param(
            SimpleNamespace(path="/x", methods=None), ["POST"], True, id="methods_none_covers_any"
        ),
        pytest.param(
            SimpleNamespace(path="/x", methods=set()), ["POST"], True, id="methods_empty_covers_any"
        ),
        pytest.param(
            SimpleNamespace(path="/x"), ["POST"], True, id="methods_attribute_missing_covers_any"
        ),
    ],
)
def test_custom_route_registered_method_coverage(
    route: Any, wanted: list[str], expected: bool
) -> None:
    """同路径路由按方法覆盖判定：methods 为假值时覆盖任意方法，否则候选方法集须为其子集。"""
    assert custom_route_registered([route], "/x", wanted) is expected


def test_custom_route_registered_ignores_other_paths() -> None:
    """异路径路由不参与判重。"""
    table = [
        SimpleNamespace(path="/x", methods={"GET"}),
        SimpleNamespace(path="/y", methods={"POST"}),
    ]

    assert custom_route_registered(table, "/x", ["POST"]) is False
    assert custom_route_registered(table, "/y", ["POST"]) is True


def test_custom_route_registered_requires_single_route_to_cover_all_methods() -> None:
    """两条同路径路由各覆盖一部分方法时不判重复：判重要求单条路由整体覆盖候选方法集。"""
    table = [
        SimpleNamespace(path="/x", methods={"GET"}),
        SimpleNamespace(path="/x", methods={"POST"}),
    ]

    assert custom_route_registered(table, "/x", ["POST"]) is True
    assert custom_route_registered(table, "/x", ["GET", "POST"]) is False


@pytest.mark.parametrize(
    "routes", [pytest.param(None, id="none_table"), pytest.param([], id="empty_table")]
)
def test_custom_route_registered_treats_absent_table_as_empty(routes: Any) -> None:
    """None 表与空表均不判重复。"""
    assert custom_route_registered(routes, "/x", ["GET"]) is False


def test_private_route_table_literal_confined_to_runtime() -> None:
    """_custom_starlette_routes 字面量只出现在 server/runtime.py，探测与缺失告警保持单一来源。"""
    package_root = Path(seedream_mcp.__file__).resolve().parent

    holders = sorted(
        path.relative_to(package_root).as_posix()
        for path in package_root.rglob("*.py")
        if "_custom_starlette_routes" in path.read_text(encoding="utf-8")
    )

    assert holders == ["server/runtime.py"]
