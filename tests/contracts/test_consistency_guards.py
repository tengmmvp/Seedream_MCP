"""跨层一致性守护测试。

锁定五组易漂移的双源声明与零覆盖小面：schemas 枚举取值与 validators 白名单、
能力表参考图上限与组图总数上限、MCP 注册工具名与 handlers ToolMetadata 工具名、
webapp 错误状态表与错误档案及错误码槽位取值、
路径相似建议与 CLI 端口解析的边界行为；另含 loguru exc_info 关键字、security
标记级别与环境变量键清洗前缀的全源码静态守护，
错误段分隔符的拼装点消费与内联字面量边界守护，
error_text 两步坍缩形态的生产者收口守护，
吞异常 error 日志的堆栈携带守护，
run_* 入口的调用关联作用域开启守护，
download.py PermissionError 处理器归类守护，以及 repo-layout.md 仓库与 tests
结构契约的静态守护。新增取值或改名时两侧须同步，本文件在各处失败即暴露漂移。
"""

from __future__ import annotations

import argparse
import ast
import functools
import io
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

import seedream_mcp
from _lib.generation_fixtures import make_generation_context
from _lib.no_param_tools import NO_PARAM_TOOLS
from conftest import HOST_ENV_SCRUB_PREFIXES
from seedream_mcp.tools.schemas import (
    BackgroundMode,
    GenerationToolType,
    LayerDecompositionOptions,
    OptimizePromptOptions,
    OutputFormat,
    ResponseFormat,
    SequentialImageGenerationOptions,
)
from seedream_mcp.tools.handlers._metadata import (
    IMAGE_TO_IMAGE,
    LAYER_DECOMPOSE,
    MULTI_IMAGE_FUSION,
    SEQUENTIAL_GENERATION,
    TEXT_TO_IMAGE,
)
from seedream_mcp.definitions import conventions
from seedream_mcp.definitions.conventions import MAX_SEQUENTIAL_TOTAL_IMAGES
from seedream_mcp.utils.core.validators import (
    LAYER_DECOMPOSITION_OPTION_FIELDS,
    SEQUENTIAL_OPTION_FIELDS,
    VALID_BACKGROUND_MODES,
    VALID_GENERATION_TOOL_TYPES,
    VALID_OPTIMIZE_MODES,
    VALID_OUTPUT_FORMATS,
    VALID_RESPONSE_FORMATS,
    VALID_SIZE_PRESETS,
)
from seedream_mcp.utils.core import executors, sanitizers

# 生成工具元数据元组：新增生成工具漏更即测试失败。
_GENERATION_TOOL_METADATA = (
    TEXT_TO_IMAGE,
    IMAGE_TO_IMAGE,
    MULTI_IMAGE_FUSION,
    SEQUENTIAL_GENERATION,
    LAYER_DECOMPOSE,
)

# 环境键读取豁免只收真实旁路：动态键站点解不出静态文本，收录模块相对路径加调用原文。
_ENV_KEY_READ_EXEMPTIONS = frozenset(
    {
        "config/_builder.py:os.getenv(env_name)",
        "config/sources.py:os.getenv(env_key)",
        "utils/io/path.py:os.getenv(env_var)",
    }
)


@functools.cache
def _cached_read(source_path: Path) -> str:
    """按路径缓存源码文本；会话内源码树静态，全包扫描共用一份读取。"""
    return source_path.read_text(encoding="utf-8")


@functools.cache
def _cached_parse(source_path: Path) -> ast.Module:
    """按路径缓存语法树，消费方一律只读遍历；解析复用 _cached_read 的文本。"""
    return ast.parse(_cached_read(source_path))


def _static_key_text(node: ast.AST) -> tuple[str, bool]:
    """取键实参的静态文本与是否整体静态，首个动态部分截断后续文本。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left_text, left_static = _static_key_text(node.left)
        right_text, right_static = _static_key_text(node.right)
        if not left_static:
            return left_text, False
        return left_text + right_text, right_static
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
                return "".join(parts), False
            parts.append(value.value)
        return "".join(parts), True
    return "", False


def _is_environ_access(node: ast.AST) -> bool:
    """判定节点是否 os.environ 或 from os import environ 的裸名拼写。"""
    if isinstance(node, ast.Name):
        return node.id == "environ"
    return isinstance(node, ast.Attribute) and node.attr == "environ"


def _is_env_key_read(func: ast.AST) -> bool:
    """判定被调函数是否 os.getenv 或 os.environ.get，含 from os import 的裸名拼写。"""
    if isinstance(func, ast.Name):
        return func.id == "getenv"
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr == "getenv":
        return True
    return func.attr == "get" and _is_environ_access(func.value)


def _env_key_read_sites(tree: ast.Module) -> list[tuple[str, str]]:
    """提取语法树内全部环境键读取站点，含下标读取形态，返回 (读取原文, 键静态前缀)。"""
    sites: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_env_key_read(node.func):
            if node.args:
                prefix, _fully_static = _static_key_text(node.args[0])
            else:
                prefix = ""
            sites.append((ast.unparse(node), prefix))
        elif isinstance(node, ast.Subscript) and _is_environ_access(node.value):
            prefix, _fully_static = _static_key_text(node.slice)
            sites.append((ast.unparse(node), prefix))
    return sites


# PermissionError 及其内建超类拼写（OSError 连同 IOError/EnvironmentError 别名）：
# except 捕获任一或裸 except 即实际覆盖 PermissionError。
_PERMISSION_ERROR_COVERING_NAMES = frozenset(
    {"PermissionError", "OSError", "IOError", "EnvironmentError"}
)

# 宽捕获豁免只收非文件面真实旁路：DNS 解析兜底 OSError 不涉杀软文件持锁，
# 按终态域名失败处置是既有裁决。
_BROAD_CATCH_EXEMPTIONS = frozenset({"_resolve_public_ips_uncached:OSError"})


def _except_catches_permission_error(handler: ast.ExceptHandler) -> bool:
    """判定 except 捕获类型是否覆盖 PermissionError：裸 except、内建超类与元组逐项。"""
    caught = handler.type
    if caught is None:
        return True
    if isinstance(caught, ast.Name):
        return caught.id in _PERMISSION_ERROR_COVERING_NAMES
    return isinstance(caught, ast.Tuple) and any(
        isinstance(item, ast.Name) and item.id in _PERMISSION_ERROR_COVERING_NAMES
        for item in caught.elts
    )


def _permission_error_handler_classified(handler: ast.ExceptHandler) -> bool:
    """判定处理器体内是否出现三类归类形态之一：转可重试、作废路径、终态抛出。"""
    for node in ast.walk(handler):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "_raise_transient_file_lock":
                return True
            if isinstance(func, ast.Attribute) and func.attr == "restart":
                return True
        if isinstance(node, ast.Raise) and node.exc is not None:
            rendered = ast.unparse(node.exc)
            if "DownloadError" in rendered and "权限拒绝" in rendered:
                return True
    return False


def _permission_error_receiving_handlers(
    tree: ast.Module,
) -> list[tuple[str, ast.ExceptHandler]]:
    """产出 (所属函数, 实际收到 PermissionError 的 except 处理器)。

    异常派发命中的是首个覆盖捕获：同 try 内先序兄弟已覆盖 PermissionError
    时，后序更宽捕获不再实际收到它；豁免登记的 (函数, 捕获原文) 不计入。
    """
    receivers: list[tuple[str, ast.ExceptHandler]] = []

    def visit(nodes: list[ast.stmt], owner: str) -> None:
        for stmt in nodes:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(stmt.body, stmt.name)
            elif isinstance(stmt, ast.Try):
                visit(stmt.body, owner)
                intercepted = False
                for handler in stmt.handlers:
                    if _except_catches_permission_error(handler):
                        exempt = (
                            handler.type is not None
                            and f"{owner}:{ast.unparse(handler.type)}" in _BROAD_CATCH_EXEMPTIONS
                        )
                        if not intercepted and not exempt:
                            receivers.append((owner, handler))
                        intercepted = True
                    visit(handler.body, owner)
                visit(stmt.orelse, owner)
                visit(stmt.finalbody, owner)
            else:
                for field in ("body", "orelse", "finalbody"):
                    children = getattr(stmt, field, None)
                    if isinstance(children, list):
                        visit(children, owner)

    visit(tree.body, "<module>")
    return receivers


def _unclassified_permission_error_handlers(source: str) -> list[str]:
    """提取实际收到 PermissionError 而未归类的 except 处理器，返回行号定位文案。"""
    return [
        f"第 {handler.lineno} 行 except 处理器"
        for _owner, handler in _permission_error_receiving_handlers(ast.parse(source))
        if not _permission_error_handler_classified(handler)
    ]


def test_response_format_enum_matches_validator_whitelist() -> None:
    """ResponseFormat 枚举取值与 validators 白名单一致，新增格式须两侧同步。"""
    assert {item.value for item in ResponseFormat} == set(VALID_RESPONSE_FORMATS)


def test_generation_tool_type_enum_matches_validator_whitelist() -> None:
    """GenerationToolType 枚举取值与 VALID_GENERATION_TOOL_TYPES 一致。"""
    assert {item.value for item in GenerationToolType} == set(VALID_GENERATION_TOOL_TYPES)


def test_background_mode_enum_matches_validator_whitelist() -> None:
    """BackgroundMode 枚举取值与 VALID_BACKGROUND_MODES 一致，新增取值须两侧同步。"""
    assert {item.value for item in BackgroundMode} == set(VALID_BACKGROUND_MODES)


def test_output_format_enum_matches_validator_whitelist() -> None:
    """OutputFormat 枚举取值与 VALID_OUTPUT_FORMATS 一致，新增格式须两侧同步。"""
    assert {item.value for item in OutputFormat} == set(VALID_OUTPUT_FORMATS)


def test_optimize_mode_literal_matches_validator_whitelist() -> None:
    """OptimizePromptOptions.mode 的 Literal 取值与 VALID_OPTIMIZE_MODES 一致。"""
    from typing import get_args

    mode_annotation = OptimizePromptOptions.model_fields["mode"].annotation
    literal_values = {value for value in get_args(mode_annotation) if isinstance(value, str)}

    assert literal_values == set(VALID_OPTIMIZE_MODES)


def test_layer_decomposition_option_fields_match_schema() -> None:
    """LayerDecompositionOptions 字段集与校验器允许键集一致，新增子字段须两侧同步。"""
    assert frozenset(LayerDecompositionOptions.model_fields) == LAYER_DECOMPOSITION_OPTION_FIELDS


def test_sequential_option_fields_match_schema() -> None:
    """SequentialImageGenerationOptions 字段集与校验器允许键集一致，新增子字段须两侧同步。"""
    assert frozenset(SequentialImageGenerationOptions.model_fields) == SEQUENTIAL_OPTION_FIELDS


def test_unknown_family_presets_match_validator_whitelist() -> None:
    """unknown 家族的档位全集与 VALID_SIZE_PRESETS 一致，新增档位须两侧同步。"""
    from seedream_mcp.utils.model.capabilities import (
        MODEL_CAPABILITIES,
        MODEL_FAMILY_UNKNOWN,
    )

    assert set(MODEL_CAPABILITIES[MODEL_FAMILY_UNKNOWN].allowed_presets) == set(VALID_SIZE_PRESETS)


def test_family_reference_caps_fit_sequential_total_images() -> None:
    """能力表各家族 max_reference_images ≤ 组图总数上限 - 1，不留生成位的家族使组图错误指引自相矛盾。"""
    from seedream_mcp.utils.model.capabilities import MODEL_CAPABILITIES

    offenders = [
        f"{family}: {caps.max_reference_images}"
        for family, caps in MODEL_CAPABILITIES.items()
        if caps.max_reference_images > MAX_SEQUENTIAL_TOTAL_IMAGES - 1
    ]

    assert offenders == [], (
        f"家族参考图上限须不超过 {MAX_SEQUENTIAL_TOTAL_IMAGES - 1}（总数上限 "
        f"{MAX_SEQUENTIAL_TOTAL_IMAGES} 须留出至少一张生成位）: {offenders}"
    )


def test_background_form_derivations_in_sync() -> None:
    """background 调用形态单点派生：classify 返回值域与场景表一致，新增形态须两侧同步。"""
    from typing import get_args, get_type_hints

    from seedream_mcp.utils.core.validators import classify_background_form
    from seedream_mcp.utils.model.capabilities import BACKGROUND_FORM_SCENES

    declared_returns = {
        value
        for value in get_args(get_type_hints(classify_background_form)["return"])
        if isinstance(value, str)
    }
    assert declared_returns == set(BACKGROUND_FORM_SCENES), (
        f"classify_background_form 返回值域 {sorted(declared_returns)} 偏离场景表 "
        f"{sorted(BACKGROUND_FORM_SCENES)}，新增形态须两侧同步"
    )
    # 行为口径：参考图 0/1/2 张覆盖三形态。
    assert {classify_background_form(count) for count in range(3)} == set(BACKGROUND_FORM_SCENES)


async def test_mcp_registered_tool_names_match_impl_metadata() -> None:
    """server 注册的 MCP 工具名与 handlers ToolMetadata、browse_images 字面量及无参工具名单的并集一致。

    任一侧改名会使 structuredContent.tool 与注册名静默错位，两侧字面量分布在不同
    模块，靠本断言锁定一致。
    """
    from seedream_mcp.server.runtime import mcp

    tools = await mcp.list_tools()
    registered = {tool.name for tool in tools}
    declared = {metadata.tool_name for metadata in _GENERATION_TOOL_METADATA}
    declared.add("browse_images")
    declared |= NO_PARAM_TOOLS

    assert declared == registered


def test_webapp_error_status_map_derives_from_profiles() -> None:
    """webapp 状态表与错误档案同源：档案码段键值逐条一致，档案外登记段不撞键。"""
    from seedream_mcp.utils.core.errors import iter_error_profiles
    from seedream_mcp.webapp import _responses

    extra_status = {error.type: error.http_status for error in _responses._ENDPOINT_OWN_ERRORS}
    profile_status = {profile.error_code: profile.http_status for profile in iter_error_profiles()}
    assert not (
        set(profile_status) & set(extra_status)
    ), "档案外登记与档案错误码撞键，档案状态被静默覆盖"
    assert (
        _responses.ERROR_TYPE_STATUS == profile_status | extra_status
    ), "状态表偏离档案派生与档案外登记的并集"


def test_webapp_error_status_merge_rejects_conflicting_codes() -> None:
    """状态表合并对撞键 fail-fast，防按合并顺序静默覆盖一侧状态。"""
    from seedream_mcp.webapp import _responses

    with pytest.raises(ValueError, match="internal_error"):
        _responses._merge_error_type_status({"internal_error": 500}, {"internal_error": 400})


def test_webapp_error_status_profile_segment_rejects_conflicting_statuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """档案段状态表对同 error_code 不同 http_status fail-fast，防推导静默取后值。"""
    from seedream_mcp.webapp import _responses

    monkeypatch.setattr(
        _responses,
        "iter_error_profiles",
        lambda: [
            SimpleNamespace(error_code="conflicting_code", http_status=502),
            SimpleNamespace(error_code="conflicting_code", http_status=500),
        ],
    )

    with pytest.raises(AssertionError):
        _responses._profile_error_status()


# 错误码槽位的 AST 提取面：受跟踪错误构造调用（tools 层）与字符串形态的错误响应
# （webapp 层）的定位实参、任意调用的 error_type 关键字实参与 error_type 形参缺省值，
# 字面量与裸名两种取值形态同面提取；WebErrorInfo 构造不在提取面内，其状态随定义携带。
_LITERAL_ERROR_CODE_CALL_ARGS = {
    "build_error_dict": 0,
    "build_error_structured": 1,
    "respond_structured_error": 1,
}


def _call_tail_name(node: ast.Call) -> str | None:
    """取调用目标的末段名（`_responses.respond_structured_error` 取 respond_structured_error）。"""
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _parameter_default_pairs(args: ast.arguments) -> list[tuple[ast.arg, ast.expr | None]]:
    """形参与缺省值按位配对，覆盖位置参数与仅关键字参数两形态，无缺省为 None。"""
    positional = [*args.posonlyargs, *args.args]
    return [
        *zip(positional[len(positional) - len(args.defaults) :], args.defaults),
        *zip(args.kwonlyargs, args.kw_defaults),
    ]


def _error_type_slot_expressions(tree: ast.Module) -> list[ast.expr]:
    """收集源码内全部 error_type 槽位上的表达式节点，槽位形态见提取面注释。"""
    exprs: list[ast.expr] = []

    def add(node: ast.expr | None) -> None:
        if node is not None:
            exprs.append(node)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            index = _LITERAL_ERROR_CODE_CALL_ARGS.get(_call_tail_name(node) or "")
            if index is not None and len(node.args) > index:
                add(node.args[index])
            for keyword in node.keywords:
                if keyword.arg == "error_type":
                    add(keyword.value)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for param, default in _parameter_default_pairs(node.args):
                if param.arg == "error_type":
                    add(default)
    return exprs


def _error_type_literal_sites(tree: ast.Module) -> list[str]:
    """提取 error_type 槽位上的字符串字面量取值。"""
    return [
        expr.value
        for expr in _error_type_slot_expressions(tree)
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str)
    ]


def _error_type_name_sites(tree: ast.Module) -> list[str]:
    """提取 error_type 槽位上的裸名，definitions 常量与变量路由两类同名收录。"""
    return [expr.id for expr in _error_type_slot_expressions(tree) if isinstance(expr, ast.Name)]


def test_error_type_slot_values_registered() -> None:
    """error_type 槽位取值（字面量与 definitions 常量）须落在 webapp 状态表内，任一侧改名即漂移。"""
    from seedream_mcp.webapp import _responses

    known = set(_responses.ERROR_TYPE_STATUS)
    defined = vars(conventions)
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.glob("**/*.py")):
        tree = _cached_parse(source_path)
        offenders += [
            f"{source_path.name}: {literal}"
            for literal in _error_type_literal_sites(tree)
            if literal not in known
        ]
        # definitions 常量按取值比对登记；不可解析裸名为变量路由，与属性形态同样跳过
        offenders += [
            f"{source_path.name}: {name}"
            for name in _error_type_name_sites(tree)
            if name in defined and str(defined[name]) not in known
        ]

    assert offenders == [], f"错误码槽位取值未登记: {offenders}"


def test_error_type_literal_extraction_covers_slot_forms() -> None:
    """提取面覆盖定位实参、error_type 关键字实参与形参缺省三种字面量形态，裸名同面提取。"""
    source = (
        "def _fail(state, message, error_type='browse_failed'):\n"
        "    build_error_dict(error_type, message)\n"
        "    build_error_dict(BROWSE_FAILED_ERROR_TYPE, message)\n"
        "    build_error_dict('generation_failed', message)\n"
        "    build_error_structured(tool, 'model_info_failed', message)\n"
        "    respond_structured_error(tool, 'validation_error', message)\n"
        "    _fail(state, message, error_type='validation_error')\n"
    )
    tree = ast.parse(source)

    assert sorted(_error_type_literal_sites(tree)) == [
        "browse_failed",
        "generation_failed",
        "model_info_failed",
        "validation_error",
        "validation_error",
    ]
    assert _error_type_name_sites(tree) == ["error_type", "BROWSE_FAILED_ERROR_TYPE"]


def test_error_type_literal_extraction_skips_variable_and_carried_forms() -> None:
    """属性取码与展开传参不入提取面；变量路由入裸名面，非 definitions 常量不参与校验。"""
    source = (
        "code = compute()\n"
        "build_error_dict(code, message)\n"
        "build_error_structured(tool, profile.error_code, message)\n"
        "respond_structured_error(tool, *error_info)\n"
        "info = WebErrorInfo('endpoint_error', message, 400)\n"
    )
    tree = ast.parse(source)

    assert _error_type_literal_sites(tree) == []
    assert _error_type_name_sites(tree) == ["code"]


def test_start_log_placeholders_match_builder_arity() -> None:
    """各 ToolMetadata 的开始日志模板 {} 占位个数与 builder 参数个数一致。

    双源字面量分布两处，loguru 惰性格式化使错位只在落日志时打错误不抛异常，
    故按个数锁定并实际执行一次格式化兜底。
    """
    # sequential 的 max_images 取非 None 值，覆盖 builder 读取的全部上下文字段
    context = make_generation_context(
        prompt="生成提示词", sequential_image_generation_options={"max_images": 4}
    )

    for metadata in _GENERATION_TOOL_METADATA:
        values = metadata.start_log_values_builder(context)
        placeholders = metadata.start_log_message.count("{}")
        assert len(values) == placeholders, (
            f"{metadata.tool_name} 开始日志模板 {placeholders} 个占位 != "
            f"builder {len(values)} 个参数"
        )
        metadata.start_log_message.format(*values)


def test_loguru_calls_never_pass_exc_info_keyword() -> None:
    """全源码不出现 loguru 调用的 exc_info= 关键字，堆栈统一经 logger.exception。

    loguru 把未知关键字交 str.format 后丢弃，exc_info=True 的堆栈从不落日志；
    标准库桥接读取 record.exc_info 属性并以 exception= 转写，不含该关键字形态。
    """
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        relative = source_path.relative_to(package_root).as_posix()
        source_text = _cached_read(source_path)
        if re.search(r"\bexc_info\s*=", source_text):
            offenders.append(relative)

    assert offenders == []


def _attribute_chain_segments(expr: ast.expr) -> list[str]:
    """属性链各段名，链中调用续走其被调表达式：logger.bind(x).error 取 ['logger','bind','error']。"""
    segments: list[str] = []
    node: ast.expr = expr
    while True:
        if isinstance(node, ast.Attribute):
            segments.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Call):
            node = node.func
        else:
            break
    if isinstance(node, ast.Name):
        segments.append(node.id)
    else:
        segments.append("<call>")
    segments.reverse()
    return segments


def _is_error_level_log_call(call: ast.Call) -> bool:
    """判定调用是否 logger 变体的 error 级日志调用，含 self.logger 与 module_logger。"""
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr != "error":
        return False
    return any(
        segment == "logger" or segment.endswith("_logger")
        for segment in _attribute_chain_segments(func)[:-1]
    )


def _error_log_call_carries_stack(call: ast.Call) -> bool:
    """error 调用链相邻一层是否经 opt(exception=...) 携带堆栈；opt 后再接 bind 等中间层不计。"""
    node: ast.expr | None = call.func
    while isinstance(node, ast.Attribute):
        inner = node.value
        if isinstance(inner, ast.Call):
            inner_func = inner.func
            if (
                isinstance(inner_func, ast.Attribute)
                and inner_func.attr == "opt"
                and any(keyword.arg == "exception" for keyword in inner.keywords)
            ):
                return True
        node = inner
    return False


def _own_scope_nodes(body: list[ast.stmt]) -> Iterator[ast.AST]:
    """产出语句序列自身作用域内的节点。

    控制流块随语句执行，照常下探。
    嵌套函数与 lambda 节点整体到边界即止：其体仅被调用时执行，装饰器与默认值亦不计作自身语句。
    """
    stack: list[ast.AST] = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _handler_reraises(handler: ast.ExceptHandler) -> bool:
    """处理器体内是否重新上抛；嵌套函数与 lambda 作用域内的 raise 不外抛，不计。"""
    return any(isinstance(node, ast.Raise) for node in _own_scope_nodes(handler.body))


def _names_derived_from_caught_name(handler: ast.ExceptHandler) -> set[str]:
    """收集 except 块内由捕获名单跳赋值的变量名（var = f(exc) 形态）。

    嵌套函数与 lambda 内的赋值不外抛作用域，不计；多重中转变量超出轻量判定面。
    """
    caught = handler.name
    if caught is None:
        return set()
    derived: set[str] = set()
    for node in _own_scope_nodes(handler.body):
        target: ast.expr | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        if (
            isinstance(target, ast.Name)
            and value is not None
            and any(isinstance(child, ast.Name) and child.id == caught for child in ast.walk(value))
        ):
            derived.add(target.id)
    return derived


def _stackless_error_logs_consuming_exception(handler: ast.ExceptHandler) -> list[ast.Call]:
    """提取吞异常继续走且实参消费异常的裸 error 级日志调用。

    判定面三条件齐备才计入：处理器无重新上抛（栈由最终捕获方落盘）、日志未经
    opt(exception=...) 携带堆栈、实参或关键字引用捕获名或其单跳派生变量
    （静态文案不涉及丢栈）。
    """
    if handler.name is None or _handler_reraises(handler):
        return []
    consumed_names = {handler.name} | _names_derived_from_caught_name(handler)
    return [
        call
        for call in (node for node in ast.walk(handler) if isinstance(node, ast.Call))
        if _is_error_level_log_call(call)
        and not _error_log_call_carries_stack(call)
        and any(
            isinstance(child, ast.Name) and child.id in consumed_names for child in ast.walk(call)
        )
    ]


def test_swallowed_error_logs_carry_exception_stack() -> None:
    """吞异常继续走的 error 级日志必须经 opt(exception=True) 携带堆栈。

    只捕获不重新上抛时日志是堆栈的唯一落点，裸 logger.error(str(e)) 把排障
    信息降级为单行消息；判定面限定消费捕获名及其单跳派生变量的形态，零误报。
    """
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        relative = source_path.relative_to(package_root).as_posix()
        tree = _cached_parse(source_path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                offenders += [
                    f"{relative}: 第 {call.lineno} 行"
                    for call in _stackless_error_logs_consuming_exception(node)
                ]

    assert offenders == [], (
        "吞异常的 error 日志未携带堆栈，须改 logger.opt(exception=True).error 或重新上抛: "
        f"{offenders}"
    )


def test_stackless_error_log_extraction_targets_swallowing_handlers_only() -> None:
    """提取面命中吞异常且消费捕获名或其派生变量的裸 error 日志，上抛与携带堆栈形态不误报。"""
    source = (
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    logger.error('扫描失败: {}', e)\n"
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    logger.opt(exception=True).error('扫描失败: {}', e)\n"
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    logger.error('扫描失败: {}', e)\n"
        "    raise\n"
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    self.logger.error('扫描失败 {}', f'{path}: {e}')\n"
        "try:\n"
        "    scan(path)\n"
        "except OSError as e:\n"
        "    module_logger.error('扫描失败，静态文案')\n"
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    def inner():\n"
        "        raise RuntimeError(e)\n"
        "    logger.error('扫描失败: {}', e)\n"
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    message = format(e)\n"
        "    logger.error('扫描失败: {}', message)\n"
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    message = format(e)\n"
        "    logger.opt(exception=True).error('扫描失败: {}', message)\n"
        "try:\n"
        "    scan(path)\n"
        "except Exception as e:\n"
        "    message = '静态文案'\n"
        "    logger.error('扫描失败: {}', message)\n"
    )
    tree = ast.parse(source)
    handlers = [node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler)]

    assert [
        call.lineno
        for handler in handlers
        for call in _stackless_error_logs_consuming_exception(handler)
    ] == [4, 17, 27, 32]


def test_cpu_offload_threshold_single_definition_in_executors() -> None:
    """卸载尺寸阈值单点定义于 executors，sanitizers 侧出现同名定义即归属漂移。"""
    assert hasattr(executors, "CPU_OFFLOAD_SIZE_THRESHOLD")
    assert not hasattr(sanitizers, "CPU_OFFLOAD_SIZE_THRESHOLD")


def test_parallel_request_count_single_definition_in_conventions() -> None:
    """并行生成上限单点定义于 definitions/conventions，他处同名赋值即归属漂移。"""
    assert hasattr(conventions, "MAX_PARALLEL_REQUEST_COUNT")
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        relative = source_path.relative_to(package_root).as_posix()
        if relative == "definitions/conventions.py":
            continue
        source_text = _cached_read(source_path)
        if re.search(r"^MAX_PARALLEL_REQUEST_COUNT\s*=", source_text, re.MULTILINE):
            offenders.append(relative)

    assert offenders == []


# 段分隔符单源的十二个消费点：模块相对路径与函数名，任一回归为内联字面量即漂移。
_SEGMENT_JOINER_CONSUMER_SITES: tuple[tuple[str, str], ...] = (
    ("utils/core/errors.py", "format_error_for_user"),
    ("utils/core/errors.py", "failure_message_with_guidance"),
    ("server/_registration.py", "_validation_error_message"),
    ("tools/pipeline/results.py", "aggregate_parallel_generation_results"),
    ("webapp/_responses.py", "images_root_unavailable_error"),
    ("tools/handlers/browse_images.py", "_build_empty_browse_result"),
    ("utils/io/path.py", "read_scope_denial_message"),
    ("utils/core/validators.py", "capability_gate_error"),
    ("config/_builder.py", "_build_config_unlocked_body"),
    ("config/_model.py", "_validate_api_endpoint"),
    ("config/sources.py", "_request_state_key_rule_error"),
    ("config/sources.py", "_read_env_values"),
)


def _function_body_uses_name(module_relative: str, function_name: str, name: str) -> bool:
    """判定模块内目标函数体是否引用给定名字。"""
    tree = _cached_parse(_SRC_ROOT / module_relative)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name != function_name:
            continue
        return any(isinstance(child, ast.Name) and child.id == name for child in ast.walk(node))
    return False


def test_error_segment_joiner_consumed_at_assembly_sites() -> None:
    """十二处多段错误与提示文案拼装点统一消费段分隔符常量或组装原语，回归字面量即漂移。"""
    offenders = [
        f"{module_relative}: {function_name}"
        for module_relative, function_name in _SEGMENT_JOINER_CONSUMER_SITES
        if not (
            _function_body_uses_name(module_relative, function_name, "ERROR_TEXT_SEGMENT_JOINER")
            or _function_body_uses_name(module_relative, function_name, "assemble_error_segments")
        )
    ]

    assert offenders == [], f"拼装点未消费段分隔符常量或组装原语: {offenders}"


# joiner 名字引用的收敛终态：仅剩 sanitizers 的定义与 errors 的组装原语两处；
# 其余模块引用 joiner 名字即绕开组装原语的漂移。
_SEGMENT_JOINER_NAME_MODULES_ALLOWED = frozenset(
    {
        "utils/core/errors.py",
        "utils/core/sanitizers.py",
    }
)


def test_error_segment_joiner_name_confined_to_allowed_modules() -> None:
    """段分隔符名字引用收敛于允许清单，新调用点不得绕开组装原语直引常量。"""
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        module_relative = source_path.relative_to(package_root).as_posix()
        if module_relative in _SEGMENT_JOINER_NAME_MODULES_ALLOWED:
            continue
        tree = _cached_parse(source_path)
        if any(
            isinstance(node, ast.Name) and node.id == "ERROR_TEXT_SEGMENT_JOINER"
            for node in ast.walk(tree)
        ):
            offenders.append(module_relative)

    assert offenders == [], f"允许清单外模块引用 ERROR_TEXT_SEGMENT_JOINER: {sorted(offenders)}"


# 错误消息构造器的调用名注册表：异常类与错误载荷构造器，message 实参与组装原语
# 的段实参须为静态字符串、error_text/ErrorText 构造或经名传递；f-string、加法
# 拼接、format 与 % 格式化形态均为待迁移插值。
_ERROR_MESSAGE_CONSTRUCTOR_NAMES = frozenset(
    {
        "SeedreamMCPError",
        "SeedreamConfigError",
        "SeedreamAPIError",
        "SeedreamValidationError",
        "SeedreamTimeoutError",
        "SeedreamNetworkError",
        "DownloadError",
        "FileManagerError",
        "AutoSaveError",
        "PrepareInflightExhaustedError",
        "ToolError",
        "MCPError",
        "ResourceNotFoundError",
        "ArgumentTypeError",
        "SymlinkRejectedError",
        "NonRegularFileError",
        "assemble_error_segments",
        "build_error_dict",
        "build_error_structured",
        "WebErrorInfo",
        "respond_structured_error",
        "_replace",
    }
)


# 错误消息结构化迁移的待迁移模块棘轮：2026-11 全域迁移完成，终态为空——全仓
# 构造器实参不得出现插值形态（builtins 的 ValueError 等不入注册表，其迁移产物按
# error_text 构造形态天然合规）。
_ERROR_TEXT_PENDING_MODULES: frozenset[str] = frozenset()


def _is_interpolated_message_expression(node: ast.AST) -> bool:
    """判定直接实参形态是否为插值构造：f-string、加法拼接、format 调用与 % 格式化。

    只判直接实参层：error_text 调用内部的常量组合模板不在判定面，变量中介的
    插值（先赋值后传入）不在 AST 判定能力内，由评审与出口幂等净化兜底。
    """
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
    )


def test_error_messages_constructed_without_interpolation() -> None:
    """错误消息构造器实参不得为插值表达式：动态值须经 error_text 分类参数进入。

    允许清单为迁移棘轮：域迁移波次逐模块剔除，终态清单为空；清单外新增插值
    构造即漂移。
    """
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        module_relative = source_path.relative_to(package_root).as_posix()
        if module_relative in _ERROR_TEXT_PENDING_MODULES:
            continue
        tree = _cached_parse(source_path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _call_tail_name(node) not in _ERROR_MESSAGE_CONSTRUCTOR_NAMES:
                continue
            if any(
                _is_interpolated_message_expression(arg)
                for arg in (
                    *node.args,
                    *(keyword.value for keyword in node.keywords if keyword.arg == "message"),
                )
            ):
                offenders.append(f"{module_relative}:{node.lineno}")
    assert offenders == [], f"错误消息插值构造（待迁移清单外）: {sorted(offenders)}"


def _direct_error_text_collapse_sites(tree: ast.Module) -> list[str]:
    """提取 error_text(...) 调用结果直接链 .raw_text()/.safe_text() 的站点。"""
    sites: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr in ("raw_text", "safe_text")):
            continue
        if isinstance(func.value, ast.Call) and _call_tail_name(func.value) == "error_text":
            sites.append(f"第 {node.lineno} 行 .{func.attr}()")
    return sites


def test_error_text_collapse_funneled_through_producers() -> None:
    """全源码无 error_text(...) 直接链 .raw_text()/.safe_text() 的两步坍缩残留。

    构造即坍缩的站点统一经 raw_error_text/safe_error_text 生产者收口，通道语义
    随生产者单点声明；需要 ErrorText 载荷的场景（异常直收、段拼接、边界渲染）
    仍走 error_text 工厂，不在本守护判定面内。
    """
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        relative = source_path.relative_to(package_root).as_posix()
        tree = _cached_parse(source_path)
        offenders += [f"{relative}: {site}" for site in _direct_error_text_collapse_sites(tree)]

    assert offenders == [], (
        "error_text(...).raw_text()/.safe_text() 须改用 raw_error_text/safe_error_text 生产者: "
        f"{offenders}"
    )


def test_error_text_collapse_extraction_targets_direct_chains_only() -> None:
    """提取面只命中直链坍缩形态：载荷用途（变量中介、异常实参、段拼接）不入面。"""
    source = (
        "a = error_text(t, x=as_text(v)).raw_text()\n"
        "b = error_text(t, x=as_text(v)).safe_text()\n"
        "payload = error_text(t, x=as_text(v))\n"
        "c = payload.raw_text()\n"
        "d = fail(error_text(t, x=as_text(v)))\n"
        "e = assemble_error_segments(payload, error_text(t, x=as_text(v)))\n"
    )

    assert _direct_error_text_collapse_sites(ast.parse(source)) == [
        "第 1 行 .raw_text()",
        "第 2 行 .safe_text()",
    ]


# 判定保留的内联「；」站点：静态散文、枚举与事实并列的句内标点，非段装配。
# 收录模块相对路径加字面量片段，改动任一侧文本须重新判定。
_INLINE_JOINER_EXEMPTIONS = frozenset(
    {
        "server/cli.py: 模型别名；完整 Model ID 或 Endpoint ID 经 SEEDREAM_MODEL_ID 环境变量传入；",
        "tools/handlers/get_model_info.py: ；像素总量 ",
        "tools/schemas.py:  张，部分模型上限更低；",
        "tools/schemas.py:  张；",
        "tools/schemas.py: 图层拆分意图，建议不超过300个汉字或600个英文单词；",
        "tools/schemas.py: 图片透明通道，需当前模型支持；",
        "tools/schemas.py: ，需当前模型支持；",
        "tools/schemas.py: ；",
        "tools/schemas.py: 并行度上限（1-10），不得超过 request_count；",
        "utils/core/logs.py: 标准库日志未被 loguru 拦截，也不经控制字符防护；",
        "utils/model/capabilities.py: ；",
    }
)


def _string_literal_body(token_text: str) -> str:
    """剥出 STRING 字面量引号壳内正文，跳过字母前缀并按 1 或 3 连排引号去壳。"""
    prefix_end = 0
    while token_text[prefix_end].isalpha():
        prefix_end += 1
    quote = token_text[prefix_end]
    quote_length = 3 if token_text[prefix_end : prefix_end + 3] == quote * 3 else 1
    return token_text[prefix_end + quote_length : -quote_length]


def _inline_segment_joiner_sites(source: str) -> list[str]:
    """提取位于拼接或 f-string 插值边界的内联「；」字面量及整体恰为「；」的孤立 joiner 字面量，句内标点不入提取面。"""
    tokens = [
        token
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type
        not in (
            tokenize.COMMENT,
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.ENCODING,
            tokenize.ENDMARKER,
        )
    ]

    def is_brace(token: tokenize.TokenInfo | None, text: str) -> bool:
        return token is not None and token.type == tokenize.OP and token.string == text

    def unit_facing(index: int, forward: bool) -> bool:
        """判定偏移侧是否为朝向本侧的字符串单元边界，含显式 + 拼接的中转。"""
        step = 1 if forward else -1
        offset = index + step
        if not 0 <= offset < len(tokens):
            return False
        facing_type = tokenize.FSTRING_START if forward else tokenize.FSTRING_END
        neighbor = tokens[offset]
        if neighbor.type in (tokenize.STRING, facing_type):
            return True
        if neighbor.type == tokenize.OP and neighbor.string == "+":
            beyond = offset + step
            return 0 <= beyond < len(tokens) and tokens[beyond].type in (
                tokenize.STRING,
                facing_type,
            )
        return False

    sites: list[str] = []
    for index, token in enumerate(tokens):
        if token.type == tokenize.STRING:
            body = _string_literal_body(token.string)
            if (
                body == "；"
                or (body.startswith("；") and unit_facing(index, forward=False))
                or (body.endswith("；") and unit_facing(index, forward=True))
            ):
                sites.append(body)
        elif token.type == tokenize.FSTRING_MIDDLE:
            previous = tokens[index - 1] if index else None
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            heads_boundary = is_brace(previous, "}") or (
                previous is not None
                and previous.type == tokenize.FSTRING_START
                and unit_facing(index - 1, forward=False)
            )
            tails_boundary = is_brace(following, "{") or (
                following is not None
                and following.type == tokenize.FSTRING_END
                and unit_facing(index + 1, forward=True)
            )
            if (token.string.startswith("；") and heads_boundary) or (
                token.string.endswith("；") and tails_boundary
            ):
                sites.append(token.string)
    return sites


def test_error_segment_joiner_inline_literals_confined_to_exemptions() -> None:
    """拼接与插值边界的内联「；」全源码仅余判定保留站点，清单内外回归字面量即漂移。"""
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        relative = source_path.relative_to(package_root).as_posix()
        if relative == "utils/core/sanitizers.py":
            continue  # 常量定义站点，值本身即「；」。
        for snippet in _inline_segment_joiner_sites(_cached_read(source_path)):
            site = f"{relative}: {snippet}"
            if site not in _INLINE_JOINER_EXEMPTIONS:
                offenders.append(site)

    assert offenders == [], (
        "拼接边界出现未登记的内联「；」，错误与提示段装配须改用 "
        f"ERROR_TEXT_SEGMENT_JOINER 或重新判定豁免: {offenders}"
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('x = "a；"\n"b"', ["a；"]),
        ('x = """a；"""\n"b"', ["a；"]),
        ('x = "a；" + "b"', ["a；"]),
        ('x = "a"\n"；b"', ["；b"]),
        ('x = "；".join(parts)', ["；"]),
        ('x = """；""".join(parts)', ["；"]),
        ('x = b"""；""".join(parts)', ["；"]),
        ("x = f\"（{'；'.join(parts)}）\"", ["；"]),
        ('x = f"{p}；{q}"', ["；"]),
        ('x = f"{p}；"\n"b"', ["；"]),
        ('x = "一次写定的枚举句 a；b；c"', []),
        ('x = "完整句；"', []),
    ],
)
def test_inline_segment_joiner_extraction_targets_boundaries_only(
    source: str, expected: list[str]
) -> None:
    """提取面含拼接与插值边界的「；」及孤立「；」joiner 字面量，句内标点与孤立整句不入提取面。"""
    assert _inline_segment_joiner_sites(source) == expected


def test_security_marked_logs_are_warning_level() -> None:
    """security 标记的日志调用均为 warning，低于该级别的标记会被 sink 级别门丢弃。

    级别门取配置与 WARNING 的较小值，_sink_filter 的放行仅对过门记录生效。
    """
    package_root = Path(seedream_mcp.__file__).resolve().parent
    pattern = re.compile(r"\.bind\(security=True\)\s*\.\s*(\w+)\(")
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        source_text = _cached_read(source_path)
        for match in pattern.finditer(source_text):
            if match.group(1) != "warning":
                relative = source_path.relative_to(package_root).as_posix()
                offenders.append(f"{relative}: {match.group(0)}")

    assert offenders == []


def test_env_key_reads_covered_by_host_scrub_prefixes() -> None:
    """环境变量键读取站点的键静态前缀落在 conftest 清洗前缀内，动态键站点须登记豁免。"""
    package_root = Path(seedream_mcp.__file__).resolve().parent
    offenders: list[str] = []
    for source_path in sorted(package_root.rglob("*.py")):
        relative = source_path.relative_to(package_root).as_posix()
        for render, prefix in _env_key_read_sites(_cached_parse(source_path)):
            if prefix.startswith(HOST_ENV_SCRUB_PREFIXES):
                continue
            if f"{relative}:{render}" in _ENV_KEY_READ_EXEMPTIONS:
                continue
            offenders.append(f"{relative}: {render}")

    assert offenders == [], (
        "环境变量键读取不在 conftest 清洗前缀内，须同步 HOST_ENV_SCRUB_PREFIXES 或登记豁免: "
        f"{offenders}"
    )


@pytest.mark.parametrize(
    ("source", "expected_prefix"),
    [
        ('import os\nos.getenv("SEEDREAM_A")', "SEEDREAM_A"),
        ("import os\nos.getenv('ARK_B')", "ARK_B"),
        ('import os\nos.getenv(f"SEEDREAM_{name}")', "SEEDREAM_"),
        ('import os\nos.getenv("SEEDREAM_" + name)', "SEEDREAM_"),
        ("from os import getenv\ngetenv('SEEDREAM_C')", "SEEDREAM_C"),
        ("import os\nos.environ.get('ARK_D', '')", "ARK_D"),
        ("from os import environ\nenviron.get('SEEDREAM_E')", "SEEDREAM_E"),
        ("import os\nos.environ['ARK_F']", "ARK_F"),
        ("from os import environ\nenviron['SEEDREAM_G']", "SEEDREAM_G"),
        ("import os\nos.environ[name]", ""),
        ("import os\nos.getenv(name)", ""),
    ],
)
def test_env_key_site_extraction_covers_quote_and_composition_forms(
    source: str, expected_prefix: str
) -> None:
    """键提取对引号拼写、f-string/拼接与下标读取形态不敏感，纯动态键解出空前缀。"""
    sites = _env_key_read_sites(ast.parse(source))

    assert [prefix for _render, prefix in sites] == [expected_prefix]


def test_env_key_site_extraction_ignores_unrelated_reads() -> None:
    """非 environ 接收者的 .get 调用与下标读取不进入环境键扫描结果。"""
    source = (
        "values = {'SEEDREAM_X': '1'}\n"
        "item = values.get('SEEDREAM_X')\n"
        "session.get()\n"
        "entry = values['SEEDREAM_X']"
    )

    assert _env_key_read_sites(ast.parse(source)) == []


def test_download_permission_error_handlers_are_classified() -> None:
    """download.py 实际收到 PermissionError 的处理器必须显式归类为可重试、作废路径或终态之一。

    重试循环对 PermissionError 按权限拒绝默认判永久失败，新增 finalize 步骤若
    捕获（含经 OSError 与裸 except 的宽捕获）后未显式归类，瞬时杀软持锁会失去
    重试自愈；先序兄弟已截获或三类形态任一出现即合规，非文件面宽捕获须登记豁免。
    """
    package_root = Path(seedream_mcp.__file__).resolve().parent
    source = (package_root / "utils" / "io" / "download.py").read_text(encoding="utf-8")

    offenders = _unclassified_permission_error_handlers(source)

    assert offenders == [], (
        "捕获 PermissionError 的处理器未三择一归类（转可重试、作废路径、终态抛出）: " f"{offenders}"
    )


def test_permission_error_classification_reports_inline_violation() -> None:
    """判定函数报出内联的未归类处理器，宽捕获计入，先序截获与豁免形态不误报。"""
    source = (
        "try:\n"
        "    replace(path)\n"
        "except (PermissionError, RetryableDownloadError):\n"
        "    resume.restart()\n"
        "try:\n"
        "    truncate(fd)\n"
        "except PermissionError as exc:\n"
        "    _raise_transient_file_lock('终局截齐', exc)\n"
        "try:\n"
        "    save(path)\n"
        "except PermissionError as exc:\n"
        "    raise DownloadError(f'权限拒绝，不可重试: {exc}') from exc\n"
        "try:\n"
        "    finalize(fd)\n"
        "except PermissionError:\n"
        "    pass\n"
        "try:\n"
        "    finalize(fd)\n"
        "except OSError as exc:\n"
        "    raise DownloadError(f'域名解析失败: {exc}') from exc\n"
        "try:\n"
        "    replace(path)\n"
        "except PermissionError as exc:\n"
        "    _raise_transient_file_lock('续传临时文件重开', exc)\n"
        "except OSError:\n"
        "    resume.fd = None\n"
        "    raise\n"
        "try:\n"
        "    truncate(fd)\n"
        "except:\n"
        "    pass\n"
        "def _resolve_public_ips_uncached():\n"
        "    try:\n"
        "        getaddrinfo(host)\n"
        "    except OSError as exc:\n"
        "        raise DownloadError(f'域名解析失败: {exc}') from exc\n"
    )

    offenders = _unclassified_permission_error_handlers(source)

    assert offenders == [
        "第 15 行 except 处理器",
        "第 19 行 except 处理器",
        "第 30 行 except 处理器",
    ]


def test_style_prompt_prefix_names_registered_tools() -> None:
    """风格预设文案点名的工具存在于 handlers 元数据，工具改名时文案须同步。"""
    from seedream_mcp.server import _STYLE_PROMPT_PREFIX

    declared = {metadata.tool_name for metadata in _GENERATION_TOOL_METADATA}
    named = set(re.findall(r"([a-z][a-z_]+) 工具", _STYLE_PROMPT_PREFIX))

    assert named, "文案未解析到工具名点名，形态可能已变"
    assert named <= declared, f"文案点名了未注册的工具: {sorted(named - declared)}"


def _name_probing_references(tree: ast.Module) -> list[str]:
    """按行号排序返回 getattr/hasattr 的引用站点，裸名、属性访问与 import 别名同面提取。"""
    sites: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.alias):
            name = node.name
        else:
            continue
        if name in {"getattr", "hasattr"}:
            sites.append((node.lineno, ast.unparse(node)))
    return [f"第 {lineno} 行 {text}" for lineno, text in sorted(sites)]


def test_context_dispatches_by_class_without_name_probing() -> None:
    """context 不得引用 getattr 或 hasattr，字段一律按输入类声明派发取值。"""
    tree = _cached_parse(_SRC_ROOT / "tools" / "pipeline" / "context.py")
    references = _name_probing_references(tree)

    assert (
        not references
    ), f"context 引用了 getattr/hasattr，字段须按输入类声明派发取值: {references}"


def test_context_name_probing_extraction_covers_reference_forms() -> None:
    """调用、变量转存、partial、属性访问与 import 别名入提取面，dunder 定义与字符串提及不入。"""
    source = (
        "from builtins import getattr as probe\n"
        "value = probe(params, 'background')\n"
        "size = getattr(params, 'size')\n"
        "probe = hasattr\n"
        "p = functools.partial(getattr, params)\n"
        "present = builtins.hasattr(params, 'tools')\n"
        "def __getattr__(self, name):\n"
        "    return None\n"
        "note = '不做 getattr 嗅探'\n"
    )

    assert _name_probing_references(ast.parse(source)) == [
        "第 1 行 getattr as probe",
        "第 3 行 getattr",
        "第 4 行 hasattr",
        "第 5 行 getattr",
        "第 6 行 builtins.hasattr",
    ]


def _enters_scope_via_with(func: ast.FunctionDef | ast.AsyncFunctionDef, scope_name: str) -> bool:
    """判定函数自身语句是否以 with/async with 的任一上下文项进入指定名字的作用域。"""
    return any(
        isinstance(item.context_expr, ast.Call) and _call_tail_name(item.context_expr) == scope_name
        for node in _own_scope_nodes(func.body)
        if isinstance(node, (ast.With, ast.AsyncWith))
        for item in node.items
    )


def _opens_call_id_scope(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """判定函数自身语句是否开启 call_id_scope 调用关联作用域。"""
    return _enters_scope_via_with(func, "call_id_scope")


def _enters_entry_call_scopes(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """判定函数自身语句是否进入 _entry_call_scopes 入口作用域。"""
    return _enters_scope_via_with(func, "_entry_call_scopes")


def _delegates_generation_tool(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """判定函数自身语句是否经 _run_generation_tool 委托。"""
    return any(
        _call_tail_name(node) == "_run_generation_tool"
        for node in _own_scope_nodes(func.body)
        if isinstance(node, ast.Call)
    )


def test_run_tool_entries_open_call_id_scope() -> None:
    """runners 的每个 run_* 公开入口直接或经共享入口作用域进入调用关联作用域。

    名单由 AST 直接发现，新增 run_* 忘开作用域即红。
    委托形态以 _run_generation_tool 自身经 _entry_call_scopes 包裹为前提；
    _entry_call_scopes 的定义须真的开启 call_id_scope，间接形态不空心化。
    """
    tree = _cached_parse(_SRC_ROOT / "tools" / "runners.py")
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    entry = functions.get("_entry_call_scopes")
    assert entry is not None and _opens_call_id_scope(
        entry
    ), "_entry_call_scopes 未开启调用关联作用域，共享入口随之失守"

    delegate = functions.get("_run_generation_tool")
    assert delegate is not None and _enters_entry_call_scopes(
        delegate
    ), "_run_generation_tool 未进入入口作用域，委托形态入口随之失守"

    offenders = sorted(
        name
        for name, node in functions.items()
        if name.startswith("run_")
        and not _opens_call_id_scope(node)
        and not _enters_entry_call_scopes(node)
        and not _delegates_generation_tool(node)
    )
    assert offenders == [], f"run_* 入口未进入调用关联作用域: {offenders}"


def _parse_function(source: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    """解析源码片段并取其唯一的顶层函数定义。"""
    (node,) = ast.parse(source).body
    assert isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    return node


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "async def run():\n    with call_id_scope():\n        return await h()",
            (True, False, False),
        ),
        (
            "async def run():\n    async with _entry_call_scopes(None):\n        return await h()",
            (False, True, False),
        ),
        ("async def run():\n    return await _run_generation_tool(None)", (False, False, True)),
        (
            "async def run():\n"
            "    try:\n"
            "        with call_id_scope():\n"
            "            return await h()\n"
            "    finally:\n"
            "        pass",
            (True, False, False),
        ),
        (
            "async def run():\n"
            "    if flag:\n"
            "        async with _entry_call_scopes(None):\n"
            "            return await h()\n"
            "    return None",
            (False, True, False),
        ),
        (
            "async def run():\n"
            "    try:\n"
            "        return await _run_generation_tool(None)\n"
            "    finally:\n"
            "        pass",
            (False, False, True),
        ),
        (
            "async def run():\n"
            "    with call_id_scope():\n"
            "        return await _run_generation_tool(None)",
            (True, False, True),
        ),
        (
            "async def run():\n"
            "    async with locking():\n"
            "        with call_id_scope():\n"
            "            return await h()",
            (True, False, False),
        ),
        (
            "async def run():\n"
            "    async def helper():\n"
            "        with call_id_scope():\n"
            "            async with _entry_call_scopes(None):\n"
            "                return await _run_generation_tool(None)\n"
            "    return helper\n",
            (False, False, False),
        ),
        (
            "async def run():\n"
            "    def helper():\n"
            "        with call_id_scope():\n"
            "            return _run_generation_tool(None)\n"
            "    return helper\n",
            (False, False, False),
        ),
        ("async def run():\n    return lambda: _run_generation_tool(None)", (False, False, False)),
        (
            "@_run_generation_tool()\nasync def run(p=_run_generation_tool(None)):\n    return await h()",
            (False, False, False),
        ),
        (
            "async def run():\n"
            "    @_run_generation_tool()\n"
            "    def helper(p=_run_generation_tool(None)):\n"
            "        return helper\n",
            (False, False, False),
        ),
        (
            "async def run():\n    return lambda p=_run_generation_tool(None): p",
            (False, False, False),
        ),
        (
            "async def run():\n"
            "    result = await _run_generation_tool(None)\n"
            "    return sorted(result, key=lambda item: item)\n",
            (False, False, True),
        ),
        (
            "async def run():\n"
            "    async with _entry_call_scopes(None):\n"
            "        data = await h()\n"
            "    async def helper():\n"
            "        with call_id_scope():\n"
            "            return data\n"
            "    return helper\n",
            (False, True, False),
        ),
    ],
)
def test_run_tool_entry_detectors_count_own_statements_only(
    source: str, expected: tuple[bool, bool, bool]
) -> None:
    """检测器只计入口自身语句：控制流块内的作用域进入与委托照常计入，嵌套函数、lambda 体与定义期表达式不计。"""
    func = _parse_function(source)

    assert (
        _opens_call_id_scope(func),
        _enters_entry_call_scopes(func),
        _delegates_generation_tool(func),
    ) == expected


# ==================== 零覆盖小面 ====================


def test_suggest_similar_paths_finds_close_names(tmp_path: Path) -> None:
    """相似路径建议按目标文件名子串匹配，无参调用返回空列表不扫描 CWD。"""
    from seedream_mcp.utils.io.scan import suggest_similar_paths

    (tmp_path / "portrait.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (tmp_path / "other.jpg").write_bytes(b"\x89PNG\r\n\x1a\n")

    # 匹配方向为目标名是候选文件名的子串，覆盖「缺扩展名/少打字母」的手误形态
    suggestions = suggest_similar_paths("portrait", search_dirs=[str(tmp_path)])

    assert suggestions == [str(tmp_path / "portrait.png")]
    # 未提供搜索目录时不扫描任何目录，强制调用方显式给出边界
    assert suggest_similar_paths("portrait") == []


def test_cli_port_type_rejects_invalid_port() -> None:
    """CLI 端口解析拒绝非数字与超范围端口，接受合法端口。"""
    from seedream_mcp.server.cli import _port_type

    assert _port_type("8000") == 8000
    with pytest.raises(argparse.ArgumentTypeError):
        _port_type("not-a-port")
    with pytest.raises(argparse.ArgumentTypeError):
        _port_type("70000")


# ==================== 仓库结构守护（repo-layout.md D4） ====================

_SRC_ROOT = Path(seedream_mcp.__file__).resolve().parent

# S1 包根准入的封闭集合：身份文件＋七域包＋skills 数据目录。
_ALLOWED_ROOT_FILES = frozenset({"__init__.py", "__main__.py", "version.py", "py.typed"})
_ALLOWED_ROOT_DIRS = frozenset(
    {"client", "config", "definitions", "server", "tools", "utils", "webapp", "skills"}
)

# D1 跨包边白名单：源组 -> 允许目标组集合（version 与 definitions 作目标全局豁免）。
_ALLOWED_MODULE_DEPS: dict[str, frozenset[str]] = {
    "definitions": frozenset(),
    "utils.model": frozenset(),
    "utils.core": frozenset({"utils.model"}),
    "utils.io": frozenset({"utils.core"}),
    "utils.images": frozenset({"utils.core", "utils.io"}),
    "config": frozenset({"utils"}),
    "client": frozenset({"config", "utils"}),
    "tools.schemas": frozenset({"utils"}),
    "tools.outputs": frozenset({"utils"}),
    "tools.pipeline": frozenset({"client", "config", "tools.schemas", "tools.outputs", "utils"}),
    "tools.handlers": frozenset(
        {"tools.pipeline", "tools.schemas", "tools.outputs", "config", "utils"}
    ),
    "tools.runners": frozenset(
        {"tools.handlers", "tools.schemas", "config", "utils.core", "utils.io"}
    ),
    "server": frozenset({"tools", "config", "utils"}),
    "webapp": frozenset({"tools", "config", "utils"}),
    "seedream_mcp": frozenset({"client", "config", "server"}),
    "tools": frozenset({"tools.schemas", "tools.runners"}),
}

# 仅 TYPE_CHECKING 形态放行的边（模块级运行时导入仍禁止）。
_ALLOWED_TYPE_CHECKING_ONLY = frozenset({("server", "client"), ("tools.handlers", "client")})

# D3 函数级导入白名单（精确目标模块），新增须先在 repo-layout.md 登记再使用。
_ALLOWED_FUNCTION_IMPORTS = frozenset(
    {
        ("seedream_mcp.config._model", "seedream_mcp.config._builder"),
        ("seedream_mcp.server.runtime", "seedream_mcp.client"),
        ("seedream_mcp.server.runtime", "seedream_mcp.config"),
        ("seedream_mcp.server.runtime", "seedream_mcp.config.sources"),
        ("seedream_mcp.server.runtime", "seedream_mcp.utils.images.thumbnail"),
        ("seedream_mcp.server.runtime", "seedream_mcp.utils.io.download"),
        ("seedream_mcp.server.runtime", "seedream_mcp.utils.io.files"),
        ("seedream_mcp.server.runtime", "seedream_mcp.utils.io.path"),
        ("seedream_mcp.server.runtime", "seedream_mcp.utils.io.save"),
        ("seedream_mcp.server.runtime", "seedream_mcp.utils.io.scan"),
        ("seedream_mcp.server.runtime", "seedream_mcp.utils.io.storage"),
        ("seedream_mcp.server.transport", "seedream_mcp.server.runtime"),
        ("seedream_mcp.server.transport", "seedream_mcp.webapp"),
        ("seedream_mcp.server.transport", "seedream_mcp.webapp.constants"),
        ("seedream_mcp.utils.images.thumbnail", "seedream_mcp.utils.core.formats"),
        ("seedream_mcp.utils.io.files", "seedream_mcp.utils.core.logs"),
        ("seedream_mcp.webapp.context", "seedream_mcp.server"),
        ("seedream_mcp.webapp.routes", "seedream_mcp.server.runtime"),
        ("seedream_mcp.webapp.routes", "seedream_mcp.webapp.files"),
        ("seedream_mcp.webapp.routes", "seedream_mcp.webapp.gallery"),
        ("seedream_mcp.webapp.routes", "seedream_mcp.webapp.generate"),
        ("seedream_mcp.webapp.routes", "seedream_mcp.webapp.meta"),
    }
)

# S3 执行面三件套封闭集与装配支撑面白名单。
_TOOLS_EXEC_FACE = frozenset(
    {"tools.runners", "tools.schemas", "tools.outputs", "tools.outputs.channels"}
)
_SERVER_TOOLS_EXTRA = frozenset({"tools.pipeline", "tools.handlers.get_model_info"})

# S2 冻结面五门面 __all__ 快照，与实现逐字一致。
_FACADE_ALL_SNAPSHOTS = {
    "seedream_mcp": [
        "__version__",
        "SeedreamClient",
        "SeedreamConfig",
        "get_active_config",
        "get_global_config",
        "set_active_config",
        "mcp",
        "cli_main",
    ],
    "seedream_mcp.tools": [
        "run_browse_images",
        "run_get_model_info",
        "run_image_to_image",
        "run_layer_decompose",
        "run_multi_image_fusion",
        "run_sequential_generation",
        "run_text_to_image",
        "BrowseImagesInput",
        "ImageToImageInput",
        "LayerDecomposeInput",
        "MultiImageFusionInput",
        "SequentialGenerationInput",
        "TextToImageInput",
    ],
    "seedream_mcp.client": ["SeedreamClient"],
    "seedream_mcp.config": [
        "DEFAULT_HTTP_HOST",
        "DEFAULT_HTTP_PORT",
        "ENV_FAMILY_PREFIXES",
        "HTTP_AUTH_TOKEN_MIN_LENGTH",
        "LIFESPAN_KEY_CLIENT",
        "LIFESPAN_KEY_CONFIG",
        "LIFESPAN_KEY_DOWNLOAD_MANAGER",
        "PROJECT_ROOT",
        "SeedreamConfig",
        "active_request_state_keys",
        "build_config_from_sources",
        "drain_pending_build_warnings",
        "get_active_config",
        "get_global_config",
        "set_active_config",
    ],
    "seedream_mcp.server": [
        "SERVER_NAME",
        "SERVER_VERSION",
        "app_lifespan",
        "cli_main",
        "mcp",
        "models_info_resource",
        "server_info_resource",
        "workspace_roots_resource",
    ],
}


def _dep_group(module: str) -> str:
    """模块路径归并为 D1 判定组；入口垫片 __main__ 归并父包。"""
    if module == "seedream_mcp":
        return "seedream_mcp"
    rest = module[len("seedream_mcp.") :]
    if rest.endswith(".__main__") or rest == "__main__":
        rest = rest.rpartition(".__main__")[0] if "." in rest else ""
        if not rest:
            return "seedream_mcp"
    head, _, tail = rest.partition(".")
    if head in ("tools", "utils"):
        sub = tail.partition(".")[0]
        return f"{head}.{sub}" if sub else head
    return head


def _dep_allows(src_group: str, dst_group: str) -> bool:
    """D1 判定：细粒度直配，整包条目（utils/tools）展开覆盖全部子组。"""
    allowed = _ALLOWED_MODULE_DEPS.get(src_group, frozenset())
    if dst_group in allowed:
        return True
    if "utils" in allowed and dst_group.startswith("utils"):
        return True
    if "tools" in allowed and dst_group.startswith("tools"):
        return True
    return False


def _submodule_exists(prefix: str, name: str) -> bool:
    """判定 prefix.name 是否为源码树内真实子模块（from X import 名的歧义消解）。"""
    parts = prefix.split(".") + [name]
    candidate = _SRC_ROOT.joinpath(*parts[len("seedream_mcp".split(".")) :])
    return (candidate.with_suffix(".py")).exists() or (candidate / "__init__.py").exists()


def _resolve_relative(current: str, level: int, target: str | None, is_package: bool) -> str:
    parts = current.split(".")
    if not is_package:
        parts = parts[:-1]
    for _ in range(level - 1):
        parts = parts[:-1]
    prefix = ".".join(parts)
    return f"{prefix}.{target}" if target else prefix


@functools.cache
def _scan_module_edges() -> dict[str, dict[str, set[str]]]:
    """AST 扫描源码树，按模块产出三类导入边（runtime/type_checking/function）。

    会话内源码树静态，多处断言共用一份扫描结果。
    """
    edges: dict[str, dict[str, set[str]]] = {}
    for path in sorted(_SRC_ROOT.rglob("*.py")):
        if "webapp" in path.parts and "static" in path.parts:
            continue
        rel = path.relative_to(_SRC_ROOT.parent).with_suffix("")
        parts = list(rel.parts)
        is_package = parts[-1] == "__init__"
        if is_package:
            parts = parts[:-1]
        name = ".".join(parts)
        tree = _cached_parse(path)
        buckets: dict[str, set[str]] = {"runtime": set(), "type_checking": set(), "function": set()}

        def record(node: ast.Import | ast.ImportFrom, kind: str) -> None:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    buckets[kind].add(alias.name)
                return
            if node.level:
                prefix = _resolve_relative(name, node.level, None, is_package)
                if node.module:
                    target = f"{prefix}.{node.module}"
                    buckets[kind].add(target)
                elif _submodule_exists(prefix, node.names[0].name):
                    # from X import 名 的名恰为子模块时按子模块边，否则按包（符号）边。
                    for alias in node.names:
                        buckets[kind].add(f"{prefix}.{alias.name}")
                else:
                    buckets[kind].add(prefix)
                return
            target = node.module or name
            buckets[kind].add(target)

        def walk(nodes: list[ast.stmt], in_function: bool, in_tc: bool) -> None:
            for node in nodes:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    if in_function:
                        record(node, "function")
                    else:
                        record(node, "type_checking" if in_tc else "runtime")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for stmt in ast.walk(node):
                        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                            record(stmt, "function")
                elif isinstance(node, ast.If) and not in_function:
                    is_tc = isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING"
                    walk(node.body, False, is_tc or in_tc)
                    walk(node.orelse, False, in_tc)
                elif isinstance(node, ast.Try):
                    walk(node.body, in_function, in_tc)
                    for handler in node.handlers:
                        walk(handler.body, in_function, in_tc)
                    walk(node.orelse, in_function, in_tc)
                    walk(node.finalbody, in_function, in_tc)
                else:
                    for field in ("body", "orelse", "finalbody"):
                        if hasattr(node, field) and isinstance(getattr(node, field), list):
                            walk(getattr(node, field), in_function, in_tc)

        walk(tree.body, False, False)
        edges[name] = buckets
    return edges


def _lazy_export_edges() -> set[tuple[str, str]]:
    """两个门面的 _LAZY_EXPORTS 字符串表解析入依赖图（D4-2）。

    门面对该表可能采用裸赋值或带注解赋值（ast.Assign / ast.AnnAssign）两种形态。
    """
    result: set[tuple[str, str]] = set()
    for facade, rel_path in (
        ("seedream_mcp", "__init__.py"),
        ("seedream_mcp.tools", "tools/__init__.py"),
    ):
        path = _SRC_ROOT / rel_path
        tree = _cached_parse(path)
        for node in tree.body:
            if isinstance(node, ast.AnnAssign):
                if not (
                    isinstance(node.target, ast.Name)
                    and node.target.id == "_LAZY_EXPORTS"
                    and node.value is not None
                ):
                    continue
                values = [node.value]
            elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_LAZY_EXPORTS" for t in node.targets
            ):
                values = [node.value]
            else:
                continue
            for value in values:
                table = ast.literal_eval(value)
                for _, (rel, _) in table.items():
                    result.add((facade, f"{facade}{rel}"))
    return result


def test_package_root_admission() -> None:
    """包根仅允许身份文件、七域包与 skills 数据目录驻留（S1）。"""
    for entry in sorted(_SRC_ROOT.iterdir()):
        if entry.name == "__pycache__":
            continue
        if entry.is_file():
            assert entry.name in _ALLOWED_ROOT_FILES, f"包根禁驻文件: {entry.name}"
        else:
            assert entry.name in _ALLOWED_ROOT_DIRS, f"包根禁驻目录: {entry.name}"


def test_module_dependency_edges_follow_d1() -> None:
    """模块级与 TYPE_CHECKING 跨包导入按 D1 白名单判定，version 与 definitions 作目标全局豁免。"""
    violations: list[str] = []
    for src, buckets in _scan_module_edges().items():
        src_group = _dep_group(src)
        for dst in buckets["runtime"] | buckets["type_checking"]:
            if (
                not dst.startswith("seedream_mcp")
                or dst == "seedream_mcp.version"
                or dst.startswith("seedream_mcp.definitions")
            ):
                continue
            dst_group = _dep_group(dst)
            if dst_group == src_group:
                continue
            pair = (src_group, dst_group)
            if dst in buckets["type_checking"] and dst not in buckets["runtime"]:
                if pair in _ALLOWED_TYPE_CHECKING_ONLY:
                    continue
            if not _dep_allows(src_group, dst_group):
                violations.append(f"{src} -> {dst}（{src_group} -> {dst_group}）")
    assert not violations, "D1 跨包边违规:\n" + "\n".join(sorted(violations))


def test_lazy_export_edges_follow_d1() -> None:
    """门面 _LAZY_EXPORTS 表解析出的边同样受 D1 约束。"""
    violations = []
    for src, dst in _lazy_export_edges():
        src_group = _dep_group(src)
        dst_group = _dep_group(dst)
        if dst_group == src_group:
            continue
        if not _dep_allows(src_group, dst_group):
            violations.append(f"{src} -> {dst}")
    assert not violations, f"门面延迟导出边违规: {sorted(violations)}"


def test_module_import_graph_acyclic() -> None:
    """模块级导入图（runtime＋TYPE_CHECKING＋门面延迟导出）无环（D2）。"""
    graph: dict[str, set[str]] = {}
    for src, buckets in _scan_module_edges().items():
        graph.setdefault(src, set()).update(
            d for d in buckets["runtime"] | buckets["type_checking"] if d.startswith("seedream_mcp")
        )
    for src, dst in _lazy_export_edges():
        graph.setdefault(src, set()).add(dst)

    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> None:
        if state.get(node) == 1:
            cycle = stack[stack.index(node) :] + [node]
            raise AssertionError(f"模块级导入环: {' -> '.join(cycle)}")
        if state.get(node) == 2:
            return
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            visit(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        visit(node)


def test_function_level_imports_within_whitelist() -> None:
    """函数级导入仅允许 D3 白名单登记的二元组（标准库与第三方不入判定）。"""
    actual: set[tuple[str, str]] = set()
    for src, buckets in _scan_module_edges().items():
        for dst in buckets["function"]:
            if dst.startswith("seedream_mcp"):
                actual.add((src, dst))
    unregistered = actual - _ALLOWED_FUNCTION_IMPORTS
    stale = _ALLOWED_FUNCTION_IMPORTS - actual
    assert not unregistered, f"未登记的函数级导入: {sorted(unregistered)}"
    assert not stale, f"白名单 stale 条目: {sorted(stale)}"


def test_import_module_confined_to_facades() -> None:
    """import_module 调用仅允许出现在根与 tools 两个门面（D4-2）。"""
    facades = {"__init__.py", "tools/__init__.py"}
    offenders = set()
    for path in sorted(_SRC_ROOT.rglob("*.py")):
        if "webapp" in path.parts and "static" in path.parts:
            continue
        tree = _cached_parse(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            is_bare = isinstance(node.func, ast.Name) and node.func.id == "import_module"
            is_qualified = (
                isinstance(node.func, ast.Attribute) and node.func.attr == "import_module"
            )
            if is_bare or is_qualified:
                offenders.add(path.relative_to(_SRC_ROOT).as_posix())
    assert offenders <= facades, f"import_module 仅限门面使用: {sorted(offenders - facades)}"


def _tools_face(domain: str) -> set[str]:
    """收集域内全部模块对 tools 的导入目标，门面导入经 _LAZY_EXPORTS 展开。"""
    import seedream_mcp.tools as tools_facade

    face: set[str] = set()
    for src, buckets in _scan_module_edges().items():
        if not src.startswith(f"seedream_mcp.{domain}"):
            continue
        for dst in buckets["runtime"] | buckets["type_checking"] | buckets["function"]:
            if dst == "seedream_mcp.tools":
                for alias in tools_facade._LAZY_EXPORTS:
                    face.add("tools" + tools_facade._LAZY_EXPORTS[alias][0])
            elif dst.startswith("seedream_mcp.tools"):
                face.add("tools." + dst[len("seedream_mcp.tools.") :])
    return face


def test_webapp_tools_import_face_follows_s3() -> None:
    """webapp 对 tools 的导入集 ⊆ 执行面三件套封闭集（S3）。"""
    offenders = _tools_face("webapp") - _TOOLS_EXEC_FACE
    assert not offenders, f"webapp 越出执行面三件套: {sorted(offenders)}"


def test_server_tools_import_face_follows_s3() -> None:
    """server 对 tools 的导入集 ⊆ 执行面三件套 ∪ 装配支撑面白名单（S3）。"""
    offenders = _tools_face("server") - _TOOLS_EXEC_FACE - _SERVER_TOOLS_EXTRA
    assert not offenders, f"server 越出装配支撑面: {sorted(offenders)}"


def test_frozen_facade_paths_importable() -> None:
    """S2 冻结面五路径可导入（模块转包后路径保持）。"""
    import importlib

    for path in (
        "seedream_mcp",
        "seedream_mcp.client",
        "seedream_mcp.config",
        "seedream_mcp.server",
        "seedream_mcp.tools",
    ):
        assert importlib.import_module(path) is not None, path


def test_facade_all_matches_frozen_snapshots() -> None:
    """五门面 __all__ 与冻结面快照逐字一致（D4-4）。"""
    import seedream_mcp.client
    import seedream_mcp.config
    import seedream_mcp.server
    import seedream_mcp.tools

    modules = {
        "seedream_mcp": seedream_mcp,
        "seedream_mcp.tools": seedream_mcp.tools,
        "seedream_mcp.client": seedream_mcp.client,
        "seedream_mcp.config": seedream_mcp.config,
        "seedream_mcp.server": seedream_mcp.server,
    }
    for name, module in modules.items():
        assert (
            module.__all__ == _FACADE_ALL_SNAPSHOTS[name]
        ), f"{name}.__all__ 与快照漂移:\n  实际: {module.__all__}\n  快照: {_FACADE_ALL_SNAPSHOTS[name]}"


# ==================== tests 结构守护（repo-layout.md D4-5，随阶段 5 启用） ====================

_TESTS_ROOT = _SRC_ROOT.parents[1] / "tests"


def test_test_files_basename_unique() -> None:
    """test 文件全树 basename 唯一（N8，pytest prepend 模式的硬前提）。"""
    seen: dict[str, str] = {}
    for path in sorted(_TESTS_ROOT.rglob("test_*.py")):
        rel = path.relative_to(_TESTS_ROOT).as_posix()
        assert path.name not in seen, f"basename 重复: {path.name}（{seen[path.name]} 与 {rel}）"
        seen[path.name] = rel


def test_conftest_only_at_tests_root() -> None:
    """conftest.py 仅存在于 tests 根，子目录不得再挂局部夹具层。"""
    offenders = [
        p.relative_to(_TESTS_ROOT).as_posix()
        for p in _TESTS_ROOT.rglob("conftest.py")
        if p.parent != _TESTS_ROOT
    ]
    assert not offenders, f"子目录 conftest 违规: {offenders}"


def test_tests_directory_structure() -> None:
    """六域与 contracts/e2e 子目录无 __init__.py，_lib 以包形态存在。"""
    for domain in ("client", "config", "server", "tools", "utils", "webapp", "contracts", "e2e"):
        assert not (_TESTS_ROOT / domain / "__init__.py").exists(), domain
    assert (_TESTS_ROOT / "_lib" / "__init__.py").exists()
