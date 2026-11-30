"""SDK 适配函数的运行期私有路径探测测试。

覆盖 _tighten_flat_tool_schemas 与 _skip_json_pre_parse_for_optional_str。
私有路径缺失时函数记一条 ERROR 并整体不落地，不抛异常，不阻断启动。
探测只在 SDK 升级改动私有面时触发，正常路径由 test_server_lifespan 的私有面守护覆盖。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase, FuncMetadata

import seedream_mcp.server._registration as server

from _lib.log_fakes import RecordingLogger


class _FakeTool:
    """记录 parameters 是否被收紧改写的工具替身，fn_metadata 形态由用例定制。"""

    def __init__(self, fn_metadata: Any = None) -> None:
        self.parameters: dict[str, Any] = {}
        if fn_metadata is not None:
            self.fn_metadata = fn_metadata


class _FakeToolManager:
    """返回工具替身清单的工具管理器。"""

    def __init__(self, tools: list[_FakeTool]) -> None:
        self._tools = tools

    def list_tools(self) -> list[_FakeTool]:
        return list(self._tools)


class _SampleArgModel(ArgModelBase):
    """健康 arg_model 替身，支持收紧处的子类化与 FuncMetadata 构造。"""

    value: int = 0


def _install_fake_mcp(
    monkeypatch: pytest.MonkeyPatch, capture: RecordingLogger, tool_manager: Any
) -> None:
    """以替身接管 server 模块的 mcp 与 logger，隔离真实注册面。"""
    monkeypatch.setattr(server, "logger", capture)
    monkeypatch.setattr(server, "mcp", SimpleNamespace(_tool_manager=tool_manager))


# ==================== _tighten_flat_tool_schemas 探测 ====================


def test_tighten_skips_silently_when_tool_manager_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """mcp 对象缺少 _tool_manager 属性时整体不落地，不抛异常。"""
    capture = RecordingLogger()
    monkeypatch.setattr(server, "logger", capture)
    monkeypatch.setattr(server, "mcp", object())

    server._tighten_flat_tool_schemas()

    assert len(capture.errors) == 1
    assert "mcp._tool_manager" in capture.errors[0]
    assert "inputSchema 收紧被跳过" in capture.errors[0]
    assert "additionalProperties" in capture.errors[0]
    assert "守护测试将失败" in capture.errors[0]


def test_tighten_skips_when_list_tools_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """工具管理器缺少 list_tools 方法时整体不落地，不抛异常。"""
    capture = RecordingLogger()
    monkeypatch.setattr(server, "logger", capture)
    monkeypatch.setattr(server, "mcp", SimpleNamespace(_tool_manager=object()))

    server._tighten_flat_tool_schemas()

    assert len(capture.errors) == 1
    assert "mcp._tool_manager.list_tools" in capture.errors[0]
    assert "inputSchema 收紧被跳过" in capture.errors[0]


def test_tighten_skips_when_tool_fn_metadata_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """工具缺少 fn_metadata 属性时整体不落地，不改写任何工具。"""
    capture = RecordingLogger()
    tool = _FakeTool()
    _install_fake_mcp(monkeypatch, capture, _FakeToolManager([tool]))

    server._tighten_flat_tool_schemas()

    assert len(capture.errors) == 1
    assert "fn_metadata" in capture.errors[0]
    assert "inputSchema 收紧被跳过" in capture.errors[0]
    assert tool.parameters == {}


def test_tighten_skips_when_fn_metadata_arg_model_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """fn_metadata 存在但 arg_model 为 None 时整体不落地，不改写任何工具。"""
    capture = RecordingLogger()
    tool = _FakeTool(fn_metadata=SimpleNamespace(arg_model=None))
    _install_fake_mcp(monkeypatch, capture, _FakeToolManager([tool]))

    server._tighten_flat_tool_schemas()

    assert len(capture.errors) == 1
    assert "fn_metadata.arg_model" in capture.errors[0]
    assert tool.parameters == {}


def test_tighten_aborts_whole_registry_when_later_tool_lacks_arg_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """后位工具缺 arg_model 时整体不落地，先遍历到的健康工具保持未收紧。"""
    capture = RecordingLogger()
    healthy = _FakeTool(fn_metadata=SimpleNamespace(arg_model=_SampleArgModel))
    broken = _FakeTool(fn_metadata=SimpleNamespace(arg_model=None))
    _install_fake_mcp(monkeypatch, capture, _FakeToolManager([healthy, broken]))

    server._tighten_flat_tool_schemas()

    assert len(capture.errors) == 1
    assert "fn_metadata.arg_model" in capture.errors[0]
    assert healthy.parameters == {}
    assert healthy.fn_metadata.arg_model is _SampleArgModel
    assert broken.parameters == {}


# ==================== _skip_json_pre_parse_for_optional_str 探测 ====================


def _healthy_metadata_tool() -> _FakeTool:
    """携带真实 FuncMetadata 的健康工具替身，探测通过时元数据会被置换。"""
    return _FakeTool(fn_metadata=FuncMetadata(arg_model=_SampleArgModel))


def test_pre_parse_skip_aborts_when_tool_manager_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """mcp 对象缺少 _tool_manager 属性时整体不落地，不抛异常。"""
    capture = RecordingLogger()
    monkeypatch.setattr(server, "logger", capture)
    monkeypatch.setattr(server, "mcp", object())

    server._skip_json_pre_parse_for_optional_str()

    assert len(capture.errors) == 1
    assert "mcp._tool_manager.list_tools" in capture.errors[0]
    assert "JSON 预解析补偿未落地" in capture.errors[0]
    assert "守护测试将失败" in capture.errors[0]


def test_pre_parse_skip_aborts_when_list_tools_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """工具管理器缺少 list_tools 方法时整体不落地，工具保持原元数据。"""
    capture = RecordingLogger()
    healthy = _healthy_metadata_tool()
    original = healthy.fn_metadata
    monkeypatch.setattr(server, "logger", capture)
    monkeypatch.setattr(
        server, "mcp", SimpleNamespace(_tool_manager=SimpleNamespace(_tools=[healthy]))
    )

    server._skip_json_pre_parse_for_optional_str()

    assert len(capture.errors) == 1
    assert "mcp._tool_manager.list_tools" in capture.errors[0]
    assert "JSON 预解析补偿未落地" in capture.errors[0]
    assert healthy.fn_metadata is original


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(_FakeTool(), id="fn_metadata_missing"),
        pytest.param(
            _FakeTool(fn_metadata=SimpleNamespace(arg_model=_SampleArgModel)),
            id="fn_metadata_not_func_metadata",
        ),
    ],
)
def test_pre_parse_skip_aborts_when_fn_metadata_not_func_metadata(
    monkeypatch: pytest.MonkeyPatch, broken: _FakeTool
) -> None:
    """任一工具的 fn_metadata 缺失或不是 FuncMetadata 时整体不落地，健康工具保持原元数据。"""
    capture = RecordingLogger()
    healthy = _healthy_metadata_tool()
    original = healthy.fn_metadata
    _install_fake_mcp(monkeypatch, capture, _FakeToolManager([healthy, broken]))

    server._skip_json_pre_parse_for_optional_str()

    assert len(capture.errors) == 1
    assert "tool.fn_metadata" in capture.errors[0]
    assert "JSON 预解析补偿未落地" in capture.errors[0]
    assert healthy.fn_metadata is original
