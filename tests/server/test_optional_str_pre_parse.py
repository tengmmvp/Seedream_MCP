"""_is_optional_str 判定规则与 _OptionalStrSafeFuncMetadata.pre_parse_json 的单元测试。

_is_optional_str 镜像上游 MCP python-sdk PR #3056 的窄规则：
联合去 None 并剥 Annotated 后恰为 str 才为真。
str | list[str] | None 判假以保留 SDK 的 JSON 预解析。
置换后的真实注册面由 test_server_lifespan 的私有面守护覆盖。
"""

from __future__ import annotations

from typing import Annotated, Any, Optional

import pytest
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase
from pydantic import Field

from seedream_mcp.server._registration import (
    _OptionalStrSafeFuncMetadata,
    _is_optional_str,
)


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param(str | None, id="pep604"),
        pytest.param(Optional[str], id="optional"),
        pytest.param(Annotated[str, Field(default=None)] | None, id="annotated_member"),
    ],
)
def test_is_optional_str_accepts_optional_string(annotation: Any) -> None:
    """str | None 的三种拼写均判真。"""
    assert _is_optional_str(annotation) is True


@pytest.mark.parametrize(
    "annotation",
    [
        pytest.param(str, id="str"),
        pytest.param(str | list[str] | None, id="str_or_list"),
        pytest.param(list[str] | None, id="list"),
        pytest.param(int | None, id="int"),
        pytest.param(
            Annotated[str, Field()] | Annotated[list[str], Field()] | None,
            id="annotated_str_or_list",
        ),
    ],
)
def test_is_optional_str_rejects_non_optional_string(annotation: Any) -> None:
    """非 str | None 的注解均判假，保留 SDK 的 JSON 预解析。"""
    assert _is_optional_str(annotation) is False


class _AliasedModel(ArgModelBase):
    """带 alias 的可选字符串字段与列表字段的参数模型替身。"""

    title: Annotated[str | None, Field(alias="alias_title")] = None
    tags: list[str] | None = None


def test_pre_parse_json_skips_optional_str_keys_and_keeps_key_order() -> None:
    """含 alias 的可选字符串键原文保留，其余键照常经 JSON 预解析。键序随入参且入参不被改写。"""
    metadata = _OptionalStrSafeFuncMetadata(arg_model=_AliasedModel)
    data: dict[str, Any] = {"alias_title": "null", "tags": '["a", "b"]'}

    parsed = metadata.pre_parse_json(data)

    assert parsed == {"alias_title": "null", "tags": ["a", "b"]}
    assert list(parsed) == ["alias_title", "tags"]
    assert data == {"alias_title": "null", "tags": '["a", "b"]'}
