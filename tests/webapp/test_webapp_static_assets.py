"""Web 操作台静态资源与前端契约守护：打包漏文件与口径漂移在测试期即暴露。

wheel 与 sdist 的打包清单由 CI 侧断言另行锁定，本文件守护源码树形态：
入口页、404 页、五个前端 JS 模块齐备，且入口页引用的静态相对路径全部可解析。
前端 JS 的解析、消费骨架、分页、超时与善后口径以结构锚点契约逐域守护；前端
回退常量、toolConfig 参考图规则与 accept 列表同服务端推导对账；静态直出响应头
的缓存口径亦在此守护。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import get_args

import pytest

from _lib.web_fixtures import (
    _assert_imported_from,
    build_web_app,
    function_body,
    prepare_static_dir,
    read_js_module_source,
    web_get,
    write_workspace_config,
)
from seedream_mcp.config import SeedreamConfig
from seedream_mcp.tools.outputs.sanitize import _REQUEST_FAILED_TYPE
from seedream_mcp.tools.schemas import (
    MULTI_IMAGE_MIN_ITEMS,
    ImageToImageInput,
    LayerDecomposeInput,
    MultiImageFusionInput,
    SequentialGenerationInput,
    _SingleImageInput,
)
from seedream_mcp.definitions.conventions import (
    LAYER_DECOMPOSITION_MAX_IMAGES,
    LAYER_DECOMPOSITION_MIN_IMAGES,
)
from seedream_mcp.utils.core.formats import MIME_BY_EXTENSION, SUPPORTED_IMAGE_EXTENSIONS_ORDERED
from seedream_mcp.utils.core.validators import classify_background_form
from seedream_mcp.utils.model.capabilities import SEEDREAM_DEFAULT_MAX_REFERENCE_IMAGES
from seedream_mcp.webapp.constants import (
    STATIC_DIR,
    WEB_API_BROWSE,
    WEB_API_CONFIG_INFO,
    WEB_API_GENERATE_IMAGE_TO_IMAGE,
    WEB_API_GENERATE_LAYER_DECOMPOSE,
    WEB_API_GENERATE_MULTI_IMAGE_FUSION,
    WEB_API_GENERATE_SEQUENTIAL_GENERATION,
    WEB_API_GENERATE_TEXT_TO_IMAGE,
    WEB_API_IMAGE,
    WEB_API_PREFIX,
    WEB_API_THUMBNAIL,
)
from seedream_mcp.webapp.meta import _upload_budget_chars

_JS_DIR = "js"
_JS_MODULES = ("api.js", "generate.js", "gallery.js", "main.js", "refs.js")


def _assert_imported_from_api(source: str, *names: str) -> None:
    """断言指定符号经统一导入块引自 api.js，不私有复制。"""
    _assert_imported_from(source, "api.js", *names)


# 字符串字面量优先整体归组，注释（// 与块注释）命中后剔除，见 _js_code_without_comments。
_JS_COMMENT_OR_STRING = re.compile(
    r"""("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)|//[^\n]*|/\*.*?\*/""",
    re.DOTALL,
)


def _js_code_without_comments(source: str) -> str:
    """剔除 JS 注释（换行保留、其余等长空白占位），结构锚定位不被注释文本欺骗。"""

    def blank(match: re.Match[str]) -> str:
        if match.group(1) is not None:
            return match.group(1)
        return re.sub(r"[^\n]", " ", match.group(0))

    return _JS_COMMENT_OR_STRING.sub(blank, source)


def _balanced_brace_block(code: str, open_idx: int) -> tuple[str, int]:
    """自 open_idx 的“{”起按花括号配平提取块，返回块文本与收尾“}”索引。"""
    depth = 0
    for idx in range(open_idx, len(code)):
        if code[idx] == "{":
            depth += 1
        elif code[idx] == "}":
            depth -= 1
            if depth == 0:
                return code[open_idx : idx + 1], idx
    raise AssertionError("花括号不配平，结构锚提取失配")


def _lightbox_use_body(gallery_js: str) -> tuple[str, int]:
    """灯箱回填函数的去注释函数体与读取窗口锚点（await blobToDataUri 位）。"""
    use = _js_code_without_comments(
        function_body(gallery_js, r"export async function useLightboxAsReference\(.*?^}")
    )
    return use, use.index("await blobToDataUri")


def test_static_pages_exist() -> None:
    """入口页与 404 页随包存在于静态资源目录。"""
    assert (STATIC_DIR / "index.html").is_file()
    assert (STATIC_DIR / "404.html").is_file()


def test_index_referenced_static_assets_exist() -> None:
    """入口页引用的全部 /web/static 相对路径均落在静态资源目录内。"""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    referenced = set(re.findall(r'(?:src|href)="/web/static/([^"]+)"', html))

    assert referenced, "入口页未解析到任何静态资源引用，匹配规则可能已失配"
    for rel in referenced:
        assert (STATIC_DIR / rel).is_file(), f"静态资源缺失: {rel}"


def test_frontend_api_literals_stay_within_registered_routes() -> None:
    """前端 JS/HTML 的 /web/api 字面量与 data-tool 值落在后端注册路径集合内。

    后端改路由常量而前端字面量未同步时，拼写漂移在此失败而非运行期 404。
    """
    registered = {
        WEB_API_CONFIG_INFO,
        WEB_API_BROWSE,
        WEB_API_THUMBNAIL,
        WEB_API_IMAGE,
        WEB_API_GENERATE_TEXT_TO_IMAGE,
        WEB_API_GENERATE_IMAGE_TO_IMAGE,
        WEB_API_GENERATE_MULTI_IMAGE_FUSION,
        WEB_API_GENERATE_SEQUENTIAL_GENERATION,
        WEB_API_GENERATE_LAYER_DECOMPOSE,
    }
    api_pattern = re.compile(r"/web/api/[a-z-]+")
    sources = [STATIC_DIR / "index.html", *(STATIC_DIR / _JS_DIR / name for name in _JS_MODULES)]
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for literal in set(api_pattern.findall(text)):
            if literal == f"{WEB_API_PREFIX}/generate":
                # 生成端点前缀与 data-tool 值拼接，具体 slug 由下方另行校验。
                continue
            assert literal in registered, f"{path.name} 引用未注册路径: {literal}"
        for slug in set(re.findall(r'data-tool="([a-z-]+)"', text)):
            assert (
                f"{WEB_API_PREFIX}/generate/{slug}" in registered
            ), f"{path.name} 的 data-tool 值无对应生成端点: {slug}"


def test_tool_slug_literals_confined_to_api_js() -> None:
    """带引号工具 slug 字面量仅存于 api.js 常量定义处。"""
    slugs = ("text-to-image", "image-to-image", "multi-image-fusion", "sequential-generation")
    for name in ("generate.js", "gallery.js", "main.js", "refs.js"):
        source = read_js_module_source(name)
        for slug in slugs:
            assert f'"{slug}"' not in source, f"{name} 出现脱离常量定义的 slug 字面量: {slug}"


def test_frontend_js_modules_exist() -> None:
    """五个前端 JS 模块齐备，缺任一即破坏入口模块导入图。"""
    for name in _JS_MODULES:
        assert (STATIC_DIR / _JS_DIR / name).is_file(), f"前端模块缺失: {name}"


def test_bearer_token_uses_session_storage_only() -> None:
    """Bearer 令牌只经 sessionStorage 会话内暂存，不得回退 localStorage。"""
    for name in ("api.js", "main.js"):
        assert "localStorage" not in read_js_module_source(name), f"{name} 出现 localStorage 持久化"
    assert "sessionStorage" in read_js_module_source("api.js")


def test_url_reference_goes_through_add_reference() -> None:
    """URL 手输参考图经 addReference 汇聚，不得绕过其上限与容量防护。

    本用例以稳定结构锚点为契约：消费侧调用形态存在、消费侧无直写 state.refs 的绕过、
    refs.js 保有汇聚实现。
    """
    main_js = read_js_module_source("main.js")
    refs_js = read_js_module_source("refs.js")
    assert 'addReference("url", url)' in main_js
    assert "state.refs.push" not in main_js
    assert "addReference" in refs_js


def test_generate_and_gallery_consume_web_path_contract() -> None:
    """generate.js 与 gallery.js 消费 web_path 字段并经图片端点取图。

    卡片网格走 /web/api/thumbnail 缩略图，原图经灯箱的 /web/api/image 按需
    加载；服务端改字段名或前端重构错位使任一字面量消失时在此失败，防止静默
    退化为仅展示远端 url。
    """
    for name in ("generate.js", "gallery.js"):
        source = read_js_module_source(name)
        assert "web_path" in source, f"{name} 不再消费 web_path 字段"
        assert "/web/api/thumbnail" in source, f"{name} 不再请求 /web/api/thumbnail 端点"
    gallery_js = read_js_module_source("gallery.js")
    assert "/web/api/image" in gallery_js, "gallery.js 灯箱不再请求 /web/api/image 端点"


def test_api_js_parse_contract() -> None:
    """api.js 解析契约：JSON 解析出口唯一，类型化错误与关键文案俱在。

    宽松解析以裸 response.json() 为出口，且以 SyntaxError 区分非法
    JSON（undefined 哨兵）与体读取失败（原样上抛）；严格解析拒绝非对象载荷
    （数组/标量）并归 bad_response 档；错误体尽力读取助手吞非中止类异常、
    中止类上抛交调用方分档，非 ok 分支的消费契约由 postJson 共享骨架守护。
    """
    source = read_js_module_source("api.js")
    assert source.count("await response.json()") == 1, "裸 response.json() 须仅存于宽松解析"
    assert "instanceof SyntaxError" in source, "宽松解析未区分非法 JSON 与体读取失败"
    assert "export class PayloadError" in source, "缺载荷哨兵类型化错误导出"
    assert "export async function parseJsonRequired" in source, "缺严格解析导出"
    assert "export function isAbortError" in source, "缺中止类判定导出"
    for literal in ('error.name === "TimeoutError"', 'error.name === "AbortError"'):
        assert literal in source, "中止类判定缺名称档位"
    for literal in ("bad_response", "empty_response"):
        assert literal in source, f"缺 {literal} 载荷档位"
    assert "响应不是有效的 JSON，服务可能异常，请稍后重试。" in source
    assert "服务返回了空响应，请稍后重试。" in source
    for literal in ('typeof payload !== "object"', "Array.isArray(payload)"):
        assert literal in source, f"严格解析缺对象判定: {literal}"
    assert "响应不是预期的 JSON 对象，服务可能异常，请稍后重试。" in source
    guard = function_body(source, r"export async function readErrorPayload.*?^}")
    assert "await parseJsonLoose(response)" in guard, "错误体助手未复用宽松解析"


def test_api_js_post_json_skeleton_contract() -> None:
    """api.js 的 JSON-POST 共享消费骨架：请求、401 吞、错误归一与严格解析单点收敛。

    gallery 与 generate 的 JSON-POST 消费骨架收敛于此，任一要素缺失或回流
    调用方都会使两域的失败分流口径漂移。
    """
    source = read_js_module_source("api.js")
    body = function_body(source, r"export async function postJson\(.*?^}")
    for literal in (
        "await apiFetch(path,",
        "isUnauthorizedError(error)",
        "rethrowIfAbort(error)",
        "await readErrorPayload(response)",
        "normalizePayloadError(",
        "await parseJsonRequired(response)",
        "error instanceof PayloadError",
        "if (!(error instanceof PayloadError)) throw error;",
    ):
        assert literal in body, f"消费骨架缺要素: {literal}"


def test_api_js_post_json_raw_contract() -> None:
    """api.js 原始 JSON-POST 助手：无信封语义端点（生成 preflight）的请求出口。

    与共享消费骨架的差别在不套消费语义：失败不逐档展示、载荷不套工具信封，
    网络、非 2xx 与载荷异常一律上抛交调用方 catch 分档；401 仍经请求层弹令牌门。
    body 缺省时发无体请求，预检投影只携带查询参数；调用方取消信号与内部超时
    经 mergeAbortSignals 单源汇流（与 postJson 共用），取消在预检窗口即时生效；
    非 ok 弃体与严格解析收敛于 consumeJsonOrThrow 共享响应尾。
    """
    source = read_js_module_source("api.js")
    body = function_body(source, r"export async function postJsonRaw\(.*?^}")
    assert "postJsonRaw(path, timeoutMs, body, signal)" in body, "body 与 signal 须为可缺省尾参"
    for literal in (
        "withTimeoutSignal(timeoutMs,",
        "mergeAbortSignals(signal, timeoutSignal)",
        "await apiFetch(path,",
        "if (body !== undefined)",
        "options.body = JSON.stringify(body);",
        "return consumeJsonOrThrow(response);",
    ):
        assert literal in body, f"原始 JSON-POST 缺要素: {literal}"
    # 汇流原语单源：AbortSignal.any 只在 helper，请求骨架不各自内联。
    merger = function_body(source, r"function mergeAbortSignals\(.*?^}")
    assert "AbortSignal.any([signal, timeoutSignal])" in merger, "汇流助手缺 AbortSignal.any"
    tail = function_body(source, r"async function consumeJsonOrThrow\(.*?^}")
    for literal in (
        "await discardBodyQuietly(response);",
        "return parseJsonRequired(response);",
    ):
        assert literal in tail, f"共享响应尾缺要素: {literal}"


def test_error_branch_discard_absorbed() -> None:
    """错误分支的弃体异常统一经 discardBodyQuietly 吸收，坏体流不得劫持 401 门禁与失败分流。"""
    api_js = read_js_module_source("api.js")
    helper = function_body(api_js, r"export async function discardBodyQuietly\(.*?^}")
    for name in ("apiFetch", "fetchBlobUrl"):
        anchor = function_body(api_js, rf"async function {name}\(.*?^}}")
        assert "await discardBodyQuietly(response);" in anchor, f"{name} 错误分支弃体未吸收异常"
    # 原始 JSON 端点的弃体收敛于共享响应尾，两个包装器不再各自手写。
    tail = function_body(api_js, r"async function consumeJsonOrThrow\(.*?^}")
    assert "await discardBodyQuietly(response);" in tail, "共享响应尾弃体未吸收异常"
    for name in ("getJsonRaw", "postJsonRaw"):
        anchor = function_body(api_js, rf"async function {name}\(.*?^}}")
        assert "consumeJsonOrThrow(response" in anchor, f"{name} 未复用共享响应尾"
    # config-info 拉取的弃体收敛于 api.js 的 getJsonRaw 骨架，仅图库灯箱仍手写。
    gallery_js = read_js_module_source("gallery.js")
    _assert_imported_from_api(gallery_js, "discardBodyQuietly")
    anchor = function_body(gallery_js, r"async function fetchLightboxOriginal\(.*?^}")
    assert (
        "await discardBodyQuietly(response);" in anchor
    ), "fetchLightboxOriginal 错误分支弃体未吸收异常"
    # 手抄惯用形在助手本体之外零残留，助手自身的 try/catch 是唯一合法形态。
    assert not re.search(
        r"try \{\s*await response\.body\?\.cancel\(\);\s*\} catch",
        api_js.replace(helper, ""),
    ), "api.js 残留手抄的弃体吞异常惯用形"
    for module in ("gallery.js", "generate.js"):
        assert not re.search(
            r"try \{\s*await response\.body\?\.cancel\(\);\s*\} catch",
            read_js_module_source(module),
        ), f"{module} 残留手抄的弃体吞异常惯用形"
    skeleton = function_body(api_js, r"export async function postJson\(.*?^}")
    assert re.search(
        r"try \{\s*errorPayload = await readErrorPayload\(response\);\s*\} catch",
        skeleton,
    ), "postJson 非 ok 失败体读取未吸收中止类"


def test_generate_js_parse_contract() -> None:
    """generate.js 解析契约：JSON-POST 消费经 api.js 共享骨架，四档失败文案俱在。

    解析与中止判定统一引自 api.js；非 ok 失败体与 ok 载荷解析收敛于 postJson
    骨架，非 ok 失败体读取异常（含中止）骨架内吸收、ok 载荷体读取失败上抛走
    网络档；失败分流（令牌、超时、网络、生成失败）的用户文案不因重构丢失。
    """
    source = read_js_module_source("generate.js")
    _assert_imported_from_api(source, "isAbortError", "getJsonRaw", "postJson")
    assert "`/web/api/generate/${tool}`" in source, "生成请求未经共享消费骨架"
    # config-info 为 GET 拉取，请求、非 2xx 弃体与严格解析收敛于 api.js 的
    # getJsonRaw 骨架，本地仅留失败文案；POST 端点的解析收敛于共享消费骨架。
    fetch = function_body(source, r"async function fetchConfigInfo\(.*?^}")
    assert "await getJsonRaw(" in fetch, "config-info 拉取未复用原始 GET-JSON 骨架"
    assert '"config-info 请求失败"' in fetch, "config-info 失败文案丢失"
    # 解析与弃体助手已内聚于 api.js 骨架，调用方不得绕过骨架直接消费。
    for name in ("parseJsonRequired", "discardBodyQuietly"):
        assert name not in source, f"{name} 已内聚于 api.js 骨架，generate.js 不得直接引用"
    for message in ("需要重新输入令牌。", "生成耗时异常。", "请求失败。", "生成失败。"):
        assert message in source, f"失败分流文案丢失: {message}"


def test_generate_max_images_explicit_zero_survives_assembly() -> None:
    """组图 max_images 显式 0 原样透传：空串与非有限值（NaN/±Infinity）省略键。

    Number 结果为 ±Infinity（如输入 1e999）时键照传会被 JSON.stringify 折成
    null，后端 int|None 把 null 当未传按参考数派生批次，垃圾值被静默接受
    （显式 0 与 16 会被拒，Infinity 不会）；Number(...) || undefined 的真值
    兜底则把用户显式输入的 0 折成缺省，交后端 ge=1 拒绝的通道消失。判别
    收敛于 parseOptionalNumber 助手，组图与拆分两分支共用。
    """
    generate_js = read_js_module_source("generate.js")
    helper = _js_code_without_comments(
        function_body(generate_js, r"function parseOptionalNumber\(.*?^}")
    )
    assert '=== ""' in helper, "可选数量缺空串判别，留空不再省略键"
    assert "Number.isFinite(" in helper, "可选数量缺非有限判别，±Infinity 漏拦"
    assert "Number.isNaN(" not in helper, "可选数量回退 NaN-only 判别，±Infinity 漏拦"
    assert not re.search(r"\|\|\s*undefined", helper), "可选数量真值兜底回归，显式 0 被折成缺省"
    build = _js_code_without_comments(
        function_body(generate_js, r"function buildRequestBody\(.*?^}")
    )
    branch_at = build.index("if (state.tool === TOOL_SEQUENTIAL_GENERATION) {")
    branch, _ = _balanced_brace_block(
        build, branch_at + len("if (state.tool === TOOL_SEQUENTIAL_GENERATION) ")
    )
    assert 'parseOptionalNumber("max-images")' in branch, "组图分支未复用可选数量判别"
    assert "maxImages === undefined" in branch, "组图分支缺省判定漂移，留空不再省略键"
    assert "body.sequential_image_generation_options" in branch, "组图分支未装配组图配置"
    assert "{ max_images: maxImages }" in branch, "组图配置未嵌套装配 max_images"
    layer_at = build.index("if (layerDecompositionActive() && layerOptionsAllowed()) {")
    layer_branch, _ = _balanced_brace_block(
        build, layer_at + len("if (layerDecompositionActive() && layerOptionsAllowed()) ")
    )
    assert 'parseOptionalNumber("layer-max-images")' in layer_branch, "拆分分支未复用可选数量判别"


def test_layer_options_submission_shares_display_gate() -> None:
    """拆分配置提交读值与展示折叠同判定：折叠残留旧值不随请求携带。

    原地配置重载（令牌轮换重入）切到不支持拆分配置的模型时字段折叠而旧值
    仍在表单，提交照读会携带用户不可见也无法清除的 layer_decomposition_options
    遭能力门控拒绝。判定收敛于 layerOptionsAllowed 单一助手，展示折叠与提交
    读值共用；模型信息缺失（unknown 家族）默认放行，与后端放行同源。
    """
    generate_js = read_js_module_source("generate.js")
    helper = _js_code_without_comments(
        function_body(generate_js, r"function layerOptionsAllowed\(.*?^}")
    )
    assert "currentModel()" in helper, "拆分配置判定未取当前模型"
    assert "supports_layer_decomposition_options" in helper, "拆分配置能力键漂移"
    assert ": true;" in helper, "模型信息缺失未默认放行（unknown 家族）"
    apply = function_body(generate_js, r"export function applyToolUI\(.*?^}")
    assert re.search(
        r"state\.tool !== TOOL_LAYER_DECOMPOSE \|\| !layerOptionsAllowed\(\)", apply
    ), "展示折叠未消费共享判定"
    build = _js_code_without_comments(
        function_body(generate_js, r"function buildRequestBody\(.*?^}")
    )
    assert re.search(
        r"layerDecompositionActive\(\) && layerOptionsAllowed\(\)", build
    ), "提交读值未与展示折叠同判定，折叠旧值仍随请求携带"


def test_generate_config_rerender_resets_paging_via_gallery_domain() -> None:
    """配置重渲染的格式恢复失败路径经 resetGalleryPaging 复位分页。

    裸置偏移不清回退栈，分页状态回不到首页初始态；分页状态操作
    收敛 gallery 域。
    """
    source = read_js_module_source("generate.js")
    _assert_imported_from(source, "gallery.js", "resetGalleryPaging")
    render = function_body(source, r"function renderConfigInfo\(.*?^}")
    assert "resetGalleryPaging()" in render, "配置渲染路径未复位分页（清回退栈）"


def test_size_select_restores_pre_layer_choice_on_exit() -> None:
    """尺寸下拉离开拆分工具恢复进入前记忆：非拆分分支消费 preferred。

    本用例以稳定结构锚点为契约（局限：锁源码形态不执行行为）。
    离开拆分时 preferred 接管记忆值，非拆分分支的条件与赋值若回退消费 previous，
    拆分期被替换为 auto 的选择丢失，默认档覆写用户选择。
    """
    render = function_body(
        read_js_module_source("generate.js"), r"function renderSizeOptions\(.*?^}"
    )
    code = _js_code_without_comments(render)
    assert "state.sizePreLayer = previous;" in code, "进入拆分未记忆进入前选择"
    assert re.search(
        r"preferred = state\.sizePreLayer;\s*state\.sizePreLayer = null;", code
    ), "离开拆分未恢复并清空记忆选择"
    layer_block, layer_end = _balanced_brace_block(
        code, code.index("if (layerMode) {") + len("if (layerMode) ")
    )
    assert (
        'sizeSelect.value = presets.includes(previous) ? previous : "auto";' in layer_block
    ), "拆分分支形态漂移，进入时的保持语义需同步守护"
    else_head = re.compile(r"\s*else\s*\{").match(code, layer_end + 1)
    assert else_head is not None, "缺非拆分分支"
    else_block, _ = _balanced_brace_block(code, else_head.end() - 1)
    assert (
        'if (preferred === "custom" || presets.includes(preferred))' in else_block
    ), "非拆分分支条件回退 previous，拆分前选择恢复失效"
    assert "sizeSelect.value = preferred;" in else_block, "非拆分分支赋值回退 previous"
    assert "sizeSelect.value = previous;" not in else_block, "非拆分分支残留 previous 赋值"


def test_background_control_mirrors_backend_capability_gates() -> None:
    """背景控件镜像后端 background 门控：取值白名单与各取值形态白名单的双重过滤。

    本用例以稳定结构锚点为契约。
    取值项按 config-info 当前模型声明的 allowed_background_modes 与 background_forms_by_mode 过滤，
    当前调用形态由 classifyBackgroundForm 判定，过滤与后端 validate_background 同口径，
    形态三分支与后端 classify_background_form 成对锁定。
    每个取值同一判定。先前选择不在重建后的选项集时回落空值，
    空值整体省略 body.background 键。图层拆分无该参数，字段随工具与模型能力折叠，
    不可用时选项不重建，提交读值与展示折叠共用可用性判定，折叠旧值不随请求。
    参考图增删与工具切换经 refs 域渲染咽喉的唯一回调槽触发选项复核。
    未知模型回退白名单经 config-info 下发，与后端 unknown 家族同源，前端无私有镜像，
    平铺投影键不进前端。静态直出项与标签表等值。
    """
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    select = re.search(r'<select id="background">(.*?)</select>', html, re.DOTALL)
    assert select, "入口页缺失背景下拉"
    assert '<option value="">跟随服务器</option>' in select.group(1)

    generate_js = read_js_module_source("generate.js")
    build = _js_code_without_comments(
        function_body(generate_js, r"function buildRequestBody\(.*?^}")
    )
    assert 'const backgroundMode = $("background").value;' in build, "请求组装未读背景下拉"
    assert (
        "if (backgroundMode) body.background = backgroundMode;" in build
    ), "空值未整体省略 background 键"
    # 提交读值与展示折叠同判定：图层拆分折叠残留旧值不随请求携带，免遭门控拒绝。
    gate = "if (backgroundFieldAvailable()) {"
    assert gate in build, "提交读值未与展示折叠共用可用性判定"
    assert build.index(gate) < build.index(
        'const backgroundMode = $("background").value;'
    ), "可用性判定未罩住背景下拉读值"

    # 形态判定纯按参考图数量，前端不引用形态界限表。
    assert "background_form_image_limits" not in generate_js, "前端残留形态界限表引用"

    classify = _js_code_without_comments(
        function_body(generate_js, r"function classifyBackgroundForm\(.*?^}")
    )
    for statement in (
        'if (imageCount <= 0) return "text";',
        'if (imageCount === 1) return "single";',
        'return "multi";',
    ):
        assert statement in classify, f"形态三分支与服务端语义不一致: {statement}"
    # 三分支与服务端分类器逐输入配对：后端边界漂移时此处红灯，JS 不静默过期。
    for image_count, form in ((0, "text"), (1, "single"), (2, "multi")):
        assert (
            classify_background_form(image_count) == form
        ), f"{image_count} 张参考图的服务端形态非 {form}，JS 三分支须同步"

    render = _js_code_without_comments(
        function_body(generate_js, r"function renderBackgroundOptions\(.*?^}")
    )
    for literal in (
        "if (!backgroundFieldAvailable()) return;",
        "const form = classifyBackgroundForm(state.refs.length);",
        "if (!modes.includes(mode)) continue;",
        "if (!Array.isArray(allowedForms) || !allowedForms.includes(form)) continue;",
        'empty.textContent = "跟随服务器";',
        "if (available.includes(previous)) select.value = previous;",
    ):
        assert literal in render, f"背景下拉重建缺要素: {literal}"
    # 门控次序同后端：先取值白名单，再该取值的形态白名单。
    assert render.index("if (!modes.includes(mode)) continue;") < render.index(
        "!allowedForms.includes(form)"
    ), "形态判定未在取值白名单之后"
    assert 'mode === "transparent"' not in render, "transparent 残留专属门控分支"
    assert render.index("available.push(mode);") < render.index(
        "if (available.includes(previous))"
    ), "保留判定未以重建后的选项集为准"

    availability = _js_code_without_comments(
        function_body(generate_js, r"function backgroundFieldAvailable\(.*?^}")
    )
    assert (
        "if (layerDecompositionActive()) return false;" in availability
    ), "图层拆分未判背景字段不可用"
    assert "modes.length > 0" in availability, "模型不支持未判背景字段不可用"
    visibility = _js_code_without_comments(
        function_body(generate_js, r"function syncBackgroundFieldVisibility\(.*?^}")
    )
    assert re.search(
        r'setRegionCollapsed\(\s*\$\("background"\)\.closest\("\.field"\),\s*'
        r"!backgroundFieldAvailable\(\),?\s*\)",
        visibility,
    ), "展示折叠未消费共享可用性判定"

    # 工具切换的选项重建经 convergeRefsToTool 的渲染咽喉回调触发，不直呼。
    for pattern, meaning, anchors in (
        (
            r"export function applyToolUI\(.*?^}",
            "工具切换未联动背景字段",
            ("syncBackgroundFieldVisibility();", "convergeRefsToTool();"),
        ),
        (
            r"function renderConfigInfo\(.*?^}",
            "模型刷新未联动背景字段",
            ("syncBackgroundFieldVisibility();", "renderBackgroundOptions();"),
        ),
    ):
        context = function_body(generate_js, pattern)
        for anchor in anchors:
            assert anchor in context, f"{meaning}: {anchor}"
    assert (
        "setOnRefsChanged(renderBackgroundOptions);" in generate_js
    ), "参考图增删未登记背景选项复核回调"
    refs_js = read_js_module_source("refs.js")
    render_refs = function_body(refs_js, r"function renderReferences\(.*?^}")
    assert "refsChangedCallback();" in render_refs, "参考图渲染咽喉未触发回调槽"
    assert "onRefsChanged" not in refs_js, "参考图变更回归多订阅 pub-sub"

    # 回退白名单经 config-info 单点下发：前端无私有镜像，消费锚定 info.fallback_*。
    # 形态白名单按取值消费绑定表，平铺投影键不进前端。
    assert "FALLBACK_BACKGROUND_MODES" not in generate_js, "背景回退取值回归 JS 私有镜像"
    assert "FALLBACK_BACKGROUND_FORMS" not in generate_js, "背景回退形态回归 JS 私有镜像"
    _assert_imported_from_api(generate_js, "capabilityList", "capabilityMapping")
    capabilities_body = _js_code_without_comments(
        function_body(generate_js, r"function backgroundCapabilities\(.*?^}")
    )
    for helper, allowed_key, fallback_key in (
        ("capabilityList", "allowed_background_modes", "fallback_background_modes"),
        (
            "capabilityMapping",
            "background_forms_by_mode",
            "fallback_background_forms_by_mode",
        ),
    ):
        assert re.search(
            rf'{helper}\(\s*"{allowed_key}",\s*"{fallback_key}",?\s*\)',
            capabilities_body,
        ), f"背景回退白名单未消费 {allowed_key}"
    for retired_key in ("allowed_background_forms", "fallback_background_forms"):
        assert f'"{retired_key}"' not in generate_js, f"平铺形态投影键残留: {retired_key}"

    # 静态直出项与标签表等值：config-info 未就绪时静态项即生效选项集。
    static_entries = dict(re.findall(r'<option value="([a-z]+)">([^<]*)</option>', select.group(1)))
    labels = re.search(r"BACKGROUND_MODE_LABELS = new Map\(\[(.*?)\]\);", generate_js, re.DOTALL)
    assert labels, "标签表常量形态改变，守护需同步"
    label_entries = dict(re.findall(r'\["([a-z]+)", "([^"]*)"\]', labels.group(1)))
    assert static_entries == label_entries, "静态直出项与重建标签表分叉"


def test_capability_helpers_share_unknown_fallback_chain() -> None:
    """能力取值助手的回退链单源：清单与映射两形态共用 capabilityValue。

    尺寸档位与 background 取值走清单，background 各取值的形态白名单走映射，
    两者仅形态归一边界不同。各持一份回退链会使「当前模型声明优先、未知模型回退」的规则漂移成两套。
    """
    api_js = read_js_module_source("api.js")
    chain = _js_code_without_comments(function_body(api_js, r"function capabilityValue\(.*?^}"))
    assert "currentModel()" in chain, "回退链未取当前模型声明"
    assert "state.configInfo?.[fallbackKey]" in chain, "回退链未取 config-info 的 unknown 声明"
    for helper, shape_guard, empty_value in (
        ("capabilityList", "Array.isArray(value)", "[]"),
        ("capabilityMapping", "!Array.isArray(value)", "{}"),
    ):
        body = _js_code_without_comments(
            function_body(api_js, rf"export function {helper}\(.*?^}}")
        )
        assert "capabilityValue(modelField, fallbackKey)" in body, f"{helper} 绕开共享回退链"
        assert shape_guard in body, f"{helper} 缺形态归一守卫"
        assert f": {empty_value};" in body, f"{helper} 形态不符未归 {empty_value}"


def test_collapse_regions_route_through_shared_helper() -> None:
    """折叠区收展统一经 setRegionCollapsed：折叠时禁用其中表单控件，展开只恢复自己禁用的控件。

    仅隐藏不禁用时，折叠区内残留的越界值仍参与表单约束校验，
    浏览器因控件不可聚焦而静默拦截 submit，生成按钮无提示失效。
    散落的 collapsed 切换一旦回流，该区即逃过禁用。
    """
    generate_js = read_js_module_source("generate.js")
    helper = _js_code_without_comments(
        function_body(generate_js, r"function setRegionCollapsed\(.*?^}")
    )
    assert 'region.classList.toggle("collapsed", collapsed);' in helper
    assert 'region.querySelectorAll("input, select, textarea")' in helper
    # 展开不误启用因其他原因禁用的控件。
    assert "collapseDisabledControls = new WeakSet();" in generate_js
    branches = re.search(
        r"if \(collapsed && !control\.disabled\) \{(?P<disable>[^}]*)\}\s*"
        r"else if \(!collapsed && collapseDisabledControls\.has\(control\)\) \{(?P<restore>[^}]*)\}",
        helper,
    )
    assert branches is not None, "setRegionCollapsed 的禁用与恢复分支结构改变，守护需同步"
    assert "control.disabled = true;" in branches["disable"]
    assert "collapseDisabledControls.add(control);" in branches["disable"]
    assert "control.disabled = false;" in branches["restore"]
    assert "collapseDisabledControls.delete(control);" in branches["restore"]
    # collapsed 类仅经助手切换：全部模块的 toggle、add、remove 合计恰一处。
    switches = [
        (path.name, match.group(0))
        for path in sorted((STATIC_DIR / _JS_DIR).glob("*.js"))
        for match in re.finditer(
            r'classList\.(?:toggle|add|remove)\(\s*"collapsed"',
            _js_code_without_comments(read_js_module_source(path.name)),
        )
    ]
    assert [name for name, _ in switches] == ["generate.js"], switches
    # 折叠区均经助手收展。
    for region_id in (
        "reference-section",
        "max-images-field",
        "layer-options-field",
        "custom-size-field",
    ):
        assert re.search(
            rf'setRegionCollapsed\(\s*\$\("{region_id}"\)', generate_js
        ), f"折叠区未经助手收展: {region_id}"
    for control_id in ("output-format", "background"):
        assert re.search(
            rf'setRegionCollapsed\(\s*\$\("{control_id}"\)\.closest\("\.field"\),',
            generate_js,
        ), f"折叠区未经助手收展: {control_id}"


def test_collapse_collapsed_leaves_layout_via_discrete_display_transition() -> None:
    """折叠态脱离布局且收展动画保留：display: none 配离散过渡与起步样式。

    仅以 grid-template-rows: 0fr 收起时折叠字段仍是弹性项，默认视图的参数区留下空白行距。
    display 的离散过渡撑住动画全程，@starting-style 为首次渲染与展开补足起步值，
    不支持的环境丢弃该过渡声明，退化为直接显隐。
    """
    css = (STATIC_DIR / "css" / "style.css").read_text(encoding="utf-8")
    collapsed = re.search(r"\.collapse\.collapsed \{([^}]*)\}", css)
    assert collapsed, "缺折叠态规则"
    assert "display: none;" in collapsed.group(1), "折叠态未脱离布局"
    assert "grid-template-rows: 0fr;" in collapsed.group(1), "收起过渡缺终值"
    # 脱离布局不依赖动效偏好：reduce 下无过渡也得立即收起。
    motion_open = css.index("{", css.index("@media (prefers-reduced-motion: no-preference)"))
    assert css.index(".collapse.collapsed {") < motion_open
    transition = re.search(r"\.collapse \{[^}]*transition:([^;]*);", css)
    assert transition, "折叠区缺过渡声明"
    assert "display" in transition.group(1) and "allow-discrete" in transition.group(1)
    _, motion_end = _balanced_brace_block(css, motion_open)
    starting_at = css.index("@starting-style {")
    assert starting_at < motion_end, "起步样式须与过渡同处动效偏好分支"
    starting, _ = _balanced_brace_block(css, css.index("{", starting_at))
    assert re.search(
        r"\.collapse:not\(\.collapsed\)\s*\{[^}]*grid-template-rows: 0fr;", starting
    ), "首次渲染与展开缺行高起步值"
    assert re.search(
        r"\.collapse:not\(\.collapsed\) \.collapse-inner\s*\{[^}]*opacity: 0;", starting
    ), "首次渲染与展开缺内容透明度起步值"


def test_param_grid_lone_fields_fill_row_via_wrapping_flex() -> None:
    """参数区为可换行弹性布局，独占一行的字段撑满整行。

    回退成网格并让复选框占整行时，其后的字段独占半行，右侧留空。
    各选择器的规则须恰一条：级联后置的同选择器覆盖同样使独占行的字段留空。
    """
    css = (STATIC_DIR / "css" / "style.css").read_text(encoding="utf-8")
    for selector, declarations in (
        (".param-grid", ("display: flex;", "flex-wrap: wrap;")),
        (".param-grid > .field", ("flex: 1 1 40%;", "min-width: 0;")),
        (".param-grid > .field.field-wide", ("flex: 1 1 100%;",)),
        (".field-checkbox", ("align-self: end;",)),
    ):
        rules = re.findall(rf"{re.escape(selector)} \{{([^}}]*)\}}", css)
        assert len(rules) == 1, f"{selector} 规则须恰一条: {len(rules)}"
        for declaration in declarations:
            assert declaration in rules[0], f"{selector} 缺声明: {declaration}"
    spanning = re.search(r"[^{}]*\.field-checkbox[^{}]*\{[^}]*(?:grid-column|flex)", css)
    assert spanning is None, "复选框残留整行占位规则"


def test_gallery_js_parse_contract() -> None:
    """gallery.js 解析契约：JSON-POST 消费经 api.js 共享骨架，四档图库文案俱在。

    非 ok 失败体读取异常（含中止）骨架内吸收；ok 载荷读取中止类上抛走外层
    超时档、其余体读取失败走网络档。
    """
    source = read_js_module_source("gallery.js")
    _assert_imported_from_api(source, "isAbortError", "postJson")
    for message in (
        "图库加载失败，请稍后重试。",
        "图库加载超时，请稍后重试。",
        "图库响应异常，请稍后重试。",
        "图库渲染失败，请稍后重试。",
    ):
        assert message in source, f"图库分流文案丢失: {message}"


def test_gallery_browse_binds_timeout_signal() -> None:
    """图库 browse 请求绑定共享超时档，停滞请求最终走中止分流并释放忙碌态。"""
    source = read_js_module_source("gallery.js")
    _assert_imported_from_api(source, "IMAGE_FETCH_TIMEOUT_MS")
    assert re.search(
        r'postJson\("/web/api/browse", body, IMAGE_FETCH_TIMEOUT_MS,', source
    ), "browse 超时档未随共享消费骨架绑定"


def test_gallery_has_more_tri_state_contract() -> None:
    """图库 has_more 三态透传：null 不拍平，翻页与计数按三态分流。

    后端 null 表示扫描截断或停滞、更多未知，拍平成 false 会使下一页被禁用、
    翻页成死路；has_more 键缺失按无更多保守处理。停滞页续扫偏移由后端随
    next_offset 下发（跳过本页已取得条目，空停滞页等于原偏移原地重试，服务端
    按上次停滞窗口倍增扩窗），前端不自算步进；空页文案须如实改述扫描未完成
    （可续扫导引重试、终态改述原因），不得以「没有图片」误称扫尽。推进资格经
    canAdvanceGallery 单一谓词判定（按钮禁用与点击 handler 同点），
    advanceGalleryOffset 为纯变更器不重复持守卫；next_offset 并入
    state.gallery 单一状态持有，prev 经回退栈回跳。
    """
    gallery_js = read_js_module_source("gallery.js")
    main_js = read_js_module_source("main.js")
    # 严格等三态投影：显式 null 归未知态，键缺失按无更多保守（不可推进）。
    assert (
        "payload.has_more === null ? null : payload.has_more === true" in gallery_js
    ), "null 态被拍平，翻页死路回归"
    for literal in ("（可能还有更多）", "（还有更多）", "（扫描未完成）"):
        assert literal in gallery_js, f"三态计数文案缺失: {literal}"
    assert (
        "扫描未完成，本页暂无图片；点击「下一页」重试扫描。" in gallery_js
    ), "空停滞页缺如实状态与重试导引文案"
    empty_text = function_body(gallery_js, r"function galleryEmptyText\(.*?^}")
    assert (
        "gallery.hasMore === null && gallery.items.length === 0" in empty_text
    ), "空停滞页文案未限定空列表"
    advance = function_body(gallery_js, r"export function advanceGalleryOffset.*?^}")
    assert "canAdvanceGallery" not in advance, "推进变更器重复持有翻页谓词"
    assert (
        "state.gallery.offset = state.gallery.nextOffset" in advance
    ), "推进未消费后端 next_offset"
    assert "export function canAdvanceGallery" in gallery_js, "缺三态谓词单一属主导出"
    _assert_imported_from(main_js, "gallery.js", "canAdvanceGallery")
    assert re.search(
        r"if \(canAdvanceGallery\(\)\) \{\s*advanceGalleryOffset\(\);\s*refreshGallery\(\);\s*\}",
        main_js,
    ), "点击未按翻页谓词判定后推进并刷新"
    assert "payload.next_offset" in gallery_js, "推进未持久化后端 next_offset"
    assert "payload.stall_permanent" in gallery_js, "永久停滞态未从载荷显式消费"
    assert "payload.rescan_futile" in gallery_js, "截断徒劳态未从载荷显式消费"
    assert "state.gallery.nextOffset" in gallery_js, "next_offset 未并入分页状态"
    assert "state.gallery.backStack.push(state.gallery.offset)" in gallery_js, "推进前未压回退栈"
    assert "state.gallery.backStack.pop()" in gallery_js, "prev 未弹回退栈回跳"
    # 初始态单源于 api.js 工厂，state 初始化与 gallery 域整体复位共用。
    api_js = read_js_module_source("api.js")
    assert "gallery: initialGalleryState()," in api_js, "state 初始化未消费初始态工厂"
    factory = function_body(api_js, r"export function initialGalleryState\(.*?^}")
    for field in (
        "offset",
        "backStack",
        "hasMore",
        "nextOffset",
        "stallPermanent",
        "rescanFutile",
        "items",
    ):
        assert f"{field}:" in factory, f"初始态工厂缺字段: {field}"
    _assert_imported_from_api(gallery_js, "initialGalleryState")
    reset = function_body(gallery_js, r"export function resetGalleryPaging.*?^}")
    assert "state.gallery = initialGalleryState();" in reset, "分页复位未整体置换初始态"
    assert "resetGalleryPaging()" in main_js, "复位路径未委托图库域清栈"


def test_gallery_permanent_stall_disables_advance() -> None:
    """永久停滞态（stall_permanent 显式下发）禁用下一页并改述空页文案。

    永久停滞是后端对目录持续无法访问的有意终态，后端对置位且更多未知的页
    撤下 next_offset，推进闸以其非空为主臂，保留下一页入口只会引导无效重试；
    hasMore 臂仅拦 has_more 键缺失的契约漂移保守面。空页文案如实改述目录
    不可访问，不与续扫导引混用。冻结窗回放可使永久停滞与 has_more 真共存
    （next_offset 照常下发），满页的已知条目仍可推进。
    """
    gallery_js = read_js_module_source("gallery.js")
    guard = function_body(gallery_js, r"function canAdvanceGallery\(.*?^}")
    assert re.search(
        r"state\.gallery\.nextOffset !== null\s*&&\s*state\.gallery\.hasMore !== false",
        guard,
    ), "推进闸形态漂移：主臂拦终态撤下的 next_offset，次臂拦 has_more 键缺失"
    assert "目录持续无法访问，请稍后重试。" in gallery_js, "永久停滞空页文案缺失"


def test_gallery_rescan_futile_disables_advance() -> None:
    """空截断徒劳页（rescan_futile 显式下发，非空窗口耗尽页亦可置位）禁用下一页并改述空页文案。

    截断预算与偏移无关，空截断页同偏移重扫必复现同一空窗，后端对此与永久
    停滞同撤 next_offset 并置 rescan_futile；推进闸保住 next_offset 非空主臂
    即封死空截断页的全预算重扫循环。空页文案如实改述目录条目过多已截断，
    不与续扫导引混用。
    """
    gallery_js = read_js_module_source("gallery.js")
    guard = function_body(gallery_js, r"function canAdvanceGallery\(.*?^}")
    assert (
        "state.gallery.nextOffset !== null" in guard
    ), "推进闸缺 next_offset 主臂，空截断页可回退全预算重扫循环"
    assert "扫描未完成，本页暂无图片；目录条目过多已截断。" in gallery_js, "空截断页文案缺失"


def test_gallery_fetch_page_rechecks_seq_before_failure_display() -> None:
    """取数失败的展示回调复查请求序号：被取代请求的失败不覆盖新请求的界面状态。"""
    gallery_js = read_js_module_source("gallery.js")
    fetcher = function_body(gallery_js, r"async function fetchGalleryPage\(.*?^}")
    assert "if (seq === requestSeq) showGalleryError(message);" in fetcher, "失败展示缺请求序号复查"


def test_gallery_error_path_clears_pager_dom() -> None:
    """失败路径经 clearPagerDom 清空翻页器并维持禁用，旧可用态不把用户引向空页。"""
    gallery_js = read_js_module_source("gallery.js")
    shower = function_body(gallery_js, r"function showGalleryError\(.*?^}")
    assert "clearPagerDom();" in shower, "失败路径未复位翻页器"


def test_gallery_count_line_gates_unknown_hint_on_terminal_states() -> None:
    """计数行 null 态分流：永久停滞与截断徒劳是终态，不再追加「可能还有更多」。

    截断徒劳与永久停滞同撤续扫偏移（下一页已禁用），非空页的未知提示须改述
    截断原因，口径对齐服务端未完成标记「目录条目过多，结果可能不完整」。
    """
    gallery_js = read_js_module_source("gallery.js")
    counter = function_body(gallery_js, r"function galleryCountText\(.*?^}")
    assert "!shownCount || stallPermanent" in counter, "计数行未按永久停滞收敛未知提示"
    assert (
        'if (rescanFutile) return "（目录条目过多，结果可能不完整）";' in counter
    ), "截断徒劳终态未改述服务端截断口径"
    render = function_body(gallery_js, r"async function refreshGalleryForSeq\(.*?^}")
    assert re.search(
        r"galleryCountText\(\s*state\.gallery\.hasMore,\s*payload\.total_count,\s*count,\s*"
        r"state\.gallery\.stallPermanent,\s*state\.gallery\.rescanFutile,?\s*\)",
        render,
    ), "计数行未消费截断徒劳态"


def test_gallery_empty_window_reports_skipped_entries() -> None:
    """SKIPPED 收尾的空窗如实改述部分图片无法访问并带跳过数，不误称目录无图。

    永久停滞的跳过不是瞬时故障，口径随 stall_permanent 取「持续」，与目录
    持续无法访问的空页终态改述同轴，避免同一终态在两处口径矛盾。
    """
    gallery_js = read_js_module_source("gallery.js")
    empty_text = function_body(gallery_js, r"function galleryEmptyText\(.*?^}")
    assert "skippedCount" in empty_text, "空窗文案未消费 skipped_count"
    assert 'gallery.stallPermanent ? "持续" : "暂时"' in empty_text, "跳过文案未按永久停滞区分口径"
    assert "无法访问（跳过 ${skippedCount} 张）。`" in empty_text, "SKIPPED 空窗缺如实改述文案"
    render = function_body(gallery_js, r"async function refreshGalleryForSeq\(.*?^}")
    assert re.search(
        r"galleryEmptyText\(\s*state\.gallery,\s*payload\.skipped_count,\s*format,?\s*\)",
        render,
    ), "空页文案未单点收敛到 galleryEmptyText"


def test_gallery_pool_stop_aftercare_by_stop_reason() -> None:
    """缩略图池停止消费的善后按停止原因分流：401 落过期终态，序号取代不盖终态。

    401 停止时当前条目与未认领条目统一落令牌过期终态，不留永久未决占位；被新
    请求取代（序号过期）的停止不做善后，仍可见旧页的未决占位留待新请求重渲染
    定夺，失败的新请求保留未决占位比假终态诚实。
    """
    gallery_js = read_js_module_source("gallery.js")
    assert "const unconsumed = await runBoundedPool(" in gallery_js, "图库未接住未消费回传"
    assert "令牌已过期，重新输入后请刷新图库" in gallery_js, "401 过期终态文案丢失"
    assert "markAuthExpired" in gallery_js, "缺过期终态标注"


def test_gallery_thumbnail_timeout_marks_transient_state() -> None:
    """缩略图取图超时落瞬时段位：只述超时不误称不可用，下次刷新自动重取。

    fetchBlobUrl 内建 60 秒超时档以 TimeoutError 中止，通用 catch 曾把超时并入
    markUnavailable 的「缩略图不可用」终态；中止类分流为超时占位文案后，
    真实不可用（响应非 2xx 的 null 哨兵路径）才落原终态。占位标记机制单点
    收敛到 markThumbError，三处文案分流逐一钉死，漂移即守护捕获。
    """
    gallery_js = read_js_module_source("gallery.js")
    helper = re.search(r"const markThumbError = \(entry, message\) => \{[^}]*\};", gallery_js)
    assert helper, "缺共享缩略图占位机制，守护需同步"
    assert '"thumb-error"' in helper.group(0), "占位机制未挂失败占位形态"
    assert "entry.img.alt = message" in helper.group(0), "占位机制未透传文案"
    assert gallery_js.count('classList.add("thumb-error")') == 1, "占位机制未单点收敛"
    for name, message in (
        ("markUnavailable", '"缩略图不可用"'),
        ("markAuthExpired", "TOKEN_EXPIRED_THUMB_MESSAGE"),
        ("markThumbTimeout", '"缩略图加载超时，请稍后重试。"'),
    ):
        assert re.search(
            rf"const {name} = \(entry\) =>\s*markThumbError\(entry, {re.escape(message)}\);",
            gallery_js,
        ), f"{name} 未走共享占位机制或文案漂移"
    render = function_body(gallery_js, r"async function refreshGalleryForSeq\(.*?^}")
    code = _js_code_without_comments(render)
    catch_block, _ = _balanced_brace_block(
        code, code.index("} catch (error) {") + len("} catch (error) ")
    )
    assert re.search(
        r"if \(isAbortError\(error\)\) \{\s*"
        r"if \(seq === requestSeq\) markThumbTimeout\(entry\);\s*"
        r"return;\s*\}",
        catch_block,
    ), "缩略图取图超时未分流为瞬态占位，被并入不可用终态"
    assert "markUnavailable(entry);" in catch_block, "真实不可用的终态兜底丢失"


def test_gallery_unavailable_root_releases_thumbnail_pool() -> None:
    """图片目录不可用分支回收图库缩略图池，已渲染页不泄漏对象 URL。

    目录不可用分支漏回收会使已渲染页的缩略图 blob URL 悬置到目录恢复并
    成功刷新才释放。
    """
    gallery_js = read_js_module_source("gallery.js")
    assert 'revokeObjectUrls("gallery");' in gallery_js, "图库域缺缩略图池回收"


def test_gallery_lightbox_budget_scales_with_content_length() -> None:
    """灯箱两段超时共用单控制器，体读取预算按 Content-Length 或条目 size_mb 放大封顶。"""
    gallery_js = read_js_module_source("gallery.js")
    budget = function_body(gallery_js, r"function lightboxBodyBudgetMs\(.*?^}")
    scaled = function_body(gallery_js, r"function scaledBodyBudgetMs\(.*?^}")
    for literal in (
        "Content-Length",
        "sizeMb",
        "LIGHTBOX_MIN_BYTES_PER_SEC",
        "LIGHTBOX_MAX_TIMEOUT_MS",
        "IMAGE_FETCH_TIMEOUT_MS",
        "Math.ceil",
    ):
        assert literal in budget + scaled, f"预算推导缺要素: {literal}"
    assert re.search(
        r"fetchLightboxOriginal\(\s*item\.web_path,\s*seq,\s*errorEl,\s*item\.size_mb,?\s*\)",
        gallery_js,
    ), "灯箱装载未携带条目 size_mb，缺长度响应退共享档"
    assert re.search(
        r"openLightbox\(\{\s*web_path: item\.path,\s*size_mb: item\.size_mb\s*\}\)",
        gallery_js,
    ), "图库条目开灯箱丢弃 size_mb，size_mb 回退级在唯一携带路径不可达"
    body = function_body(gallery_js, r"async function fetchLightboxOriginal\(.*?^}")
    # 超时武装与中止理由构造单源于 api.js 的 armTimeout，fetch 前按共享档武装，
    # 头部就位后按预算重臂，finally 一次撤销。
    _assert_imported_from_api(gallery_js, "armTimeout")
    assert re.search(
        r"disarm = armTimeout\(controller,\s*IMAGE_FETCH_TIMEOUT_MS\);", body
    ), "fetch 前未按共享档武装"
    assert re.search(r"finally\s*\{\s*disarm\(\);\s*\}", body), "计时器未在 finally 撤销"


def test_gallery_caption_keeps_zero_byte_size() -> None:
    """图库 caption 的尺寸判定按 Number.isFinite：零字节文件的 0.0 照常渲染。

    真值判定把合法 0.0（扫描对支持扩展名文件无大小下限）当 falsy 丢弃，与
    stat 失败的 null 不可区分；灯箱体读取预算语义不同（零字节无需放大预算），
    保持 sizeMb > 0 判定。
    """
    gallery_js = read_js_module_source("gallery.js")
    render = function_body(gallery_js, r"async function refreshGalleryForSeq\(.*?^}")
    assert (
        'Number.isFinite(item.size_mb) ? `${item.size_mb.toFixed(2)}MB` : ""' in render
    ), "caption 尺寸判定回退真值形态，零字节 0.0 被误隐"
    budget = function_body(gallery_js, r"function lightboxBodyBudgetMs\(.*?^}")
    assert "sizeMb > 0" in budget, "灯箱预算的有效尺寸语义漂移"


def test_lightbox_reference_eviction_is_unconditional() -> None:
    """灯箱回填的满档让位无条件执行，让位与入列内聚于同步收编原语。

    让位仅存在于文生图切换分支时，图生图唯一槽位已占（含切工具自动恢复的
    占位）与多图融合满档下同一动作被数量上限拒绝，成败取决于先前所在工具；
    让位项回暂存不丢。收编原语 admitReference 单点组装让位与入列：满档先
    parkRefsBeyond(max - 1)（addReference 随后入列并在 >= max 再拒，
    须留一席），再经 addReference 校验入列，被拒时让位项自暂存栈尾
    弹回参考图列表；工具切换收敛传 max（让位到数量上限本身），双副本手工循环不存在；
    generate.js 只委托收敛原语，不直接操控暂存栈。
    """
    gallery_js = read_js_module_source("gallery.js")
    refs_js = read_js_module_source("refs.js")
    generate_js = read_js_module_source("generate.js")
    code, _ = _lightbox_use_body(gallery_js)
    switch_block, _ = _balanced_brace_block(
        code, code.index("{", code.index("state.tool === TOOL_TEXT_TO_IMAGE"))
    )
    assert ".click();" in switch_block, "文生图分支缺切图生图动作"
    admit = _js_code_without_comments(
        function_body(refs_js, r"export function admitReference\(.*?^}")
    )
    assert "parkRefsBeyond(config.max - 1)" in admit, "让位未为随后入列留一席"
    assert admit.index("parkRefsBeyond(") < admit.index("addReference("), "让位晚于入列"
    assert "state.parkedRefs.pop()" in admit, "被拒不弹回暂存栈尾，让位项搁浅"
    assert "state.refs.push(" in admit, "弹回未归还参考图列表"
    assert "renderReferences();" in admit, "回滚后未重渲染参考图列表"
    parker = function_body(refs_js, r"^function parkRefsBeyond\(.*?^}")
    assert "state.parkedRefs.push(ref);" in parker, "让位项未回暂存不丢"
    assert "parked.push(ref);" in parker, "让位未捕获让位项，回滚失去计数"
    assert re.search(
        r"state\.refs\.length > 0\s*&&\s*state\.refs\.length > limit", parker
    ), "让位循环缺终止防御或越限判定"
    converge_body = function_body(refs_js, r"export function convergeRefsToTool\(.*?^}")
    assert "parkRefsBeyond(config.max);" in converge_body, "工具切换收敛未先让位到上限"
    assert "withinUploadBudget(next.value.length)" in converge_body, "恢复不受 data URI 预算约束"
    assert "renderReferences();" in converge_body, "收敛后未重渲染参考图列表"
    _assert_imported_from(generate_js, "refs.js", "convergeRefsToTool")
    apply = function_body(generate_js, r"export function applyToolUI\(.*?^}")
    assert "convergeRefsToTool();" in apply, "工具切换收敛未委托 refs.js 原语"
    assert "state.parkedRefs" not in generate_js, "generate.js 直接操控暂存栈"


def test_lightbox_reference_admission_is_synchronous_after_read() -> None:
    """灯箱回填先读取后收编：让位不跨越 await，撤销装置整体删除。

    让位先于 blob 读取的旧时序在读取窗口内留下交错面：Escape 关灯箱后切换
    工具会交错让位与归还，归还按栈尾回暂存置换暂存序，切回原工具恢复出错序
    的参考图列表。现读取窗口内零状态变更（仅禁用回填按钮防连点），读取完成后
    在同步收编原语内一次完成让位、校验与入列：同步块内 JS 单线程无交错，
    复原按构造精确，按身份归还与容量重申的撤销装置不再需要。拒绝原因
    已由 addReference 落参考图区不重复（可见落位由灯箱回填提示落位用例
    另行守护）；收编按读取完成时的当前工具规则判定。
    """
    gallery_js = read_js_module_source("gallery.js")
    refs_js = read_js_module_source("refs.js")
    assert "state.parkedRefs" not in gallery_js, "gallery.js 直接操控暂存栈"
    assert "state.refs" not in gallery_js, "gallery.js 直接操控参考图栈"
    assert "renderReferences" not in gallery_js, "参考图渲染未收敛 refs.js"
    _assert_imported_from(gallery_js, "refs.js", "admitReference")
    # 撤销装置整体删除：让位句柄与按身份归还不得回流。
    for symbol in ("ensureRefCapacity", "restoreParkedRefs"):
        assert symbol not in refs_js, f"撤销装置未删除: {symbol}"
        assert symbol not in gallery_js, f"gallery.js 仍引用撤销装置: {symbol}"
    code, read_at = _lightbox_use_body(gallery_js)
    # 读取前的函数体片段零让位/收编调用，await 窗口内无让位可交错。
    before_read = code[:read_at]
    for name in ("parkRefsBeyond", "admitReference", "convergeRefsToTool"):
        assert name not in before_read, f"读取前出现让位/收编调用: {name}"
    assert code.index("button.disabled = true;") < read_at, "读取窗口内回填按钮未禁用"
    finally_block, _ = _balanced_brace_block(code, code.index("} finally {") + len("} finally "))
    assert "button.disabled = false;" in finally_block, "读取收尾未在 finally 恢复回填按钮"
    admit = _js_code_without_comments(
        function_body(refs_js, r"export function admitReference\(.*?^}")
    )
    assert "await" not in admit, "收编原语内出现 await，让位与入列之间可交错"


def test_lightbox_backfill_error_lands_on_lightbox_node() -> None:
    """灯箱回填的提示直落灯箱栏。

    三处提示（取消告知、拒绝指引、读取失败）都经 seq 守卫到达：读取窗口内
    灯箱关闭或换图使 lightboxSeq 前移，守卫静默拦下不到提示，故落提示时
    灯箱恒开，无需视图感知兜底（图库栏/参考区分流为不可达死分支，已删），
    gallery.js 不再引用 currentView。
    """
    gallery_js = read_js_module_source("gallery.js")
    assert "currentView" not in gallery_js, "视图感知落位回流 gallery"
    assert "suppressRefFallback" not in gallery_js, "死分支抑制参量回流"
    fallback = function_body(gallery_js, r"function showBackfillError\(.*?^}")
    assert fallback.count("showInlineError(") == 1, "落位未单点收敛灯箱栏"
    assert 'showInlineError($("lightbox-error"), message);' in fallback, "回填提示未直落灯箱栏"
    for literal in ('"gallery-error"', '"ref-error"'):
        assert literal not in fallback, f"视图兜底分支残留: {literal}"
    use, _ = _lightbox_use_body(gallery_js)
    assert "showInlineError" not in use, "回填流程绕过共享落位直写错误节点"
    assert use.count("showBackfillError(") == 3, "回填提示落位点增减，守护需同步"
    reject_at = use.index('admitReference("data_uri"')
    reject_block, _ = _balanced_brace_block(use, use.index("{", use.index("!== null)", reject_at)))
    assert (
        'showBackfillError("参考图未添加，详情见生成台提示。");' in reject_block
    ), "拒绝指引未走共享落位"
    catch_block, _ = _balanced_brace_block(use, use.index("} catch {") + len("} catch "))
    assert (
        'showBackfillError("回填参考图失败，请改用上传方式。");' in catch_block
    ), "读取失败分支未走共享落位"


def test_lightbox_backfill_staleness_guard_covers_completion_paths() -> None:
    """灯箱回填的过期守卫：序号或工具身份失配的完成三路不再收场灯箱、hash 跳转或落隐藏节点提示。

    读取窗口内换图或关闭（Escape 等使 lightboxSeq 前进）后，旧完成仍无条件
    收场灯箱并 hash 跳转，砸掉用户新开的灯箱/视图；用户切回不支持参考图的
    工具后，收编按新工具规则拒绝、原因落已折叠区段的隐藏节点。守卫以窗口前快照判定放弃：
    成功与拒绝共用读取后、收编前的一道守卫
    （不入列即无拒绝原因可落隐藏节点，守卫后全程同步使一次判定贯到底），
    序号守卫先行、工具守卫继后，各情形只陈述一次；工具已切而灯箱仍开（seq 匹配）的放弃
    在灯箱栏补取消告知，seq 失配（换图或关闭）与失败路的放弃静默。
    """
    gallery_js = read_js_module_source("gallery.js")
    use, read_at = _lightbox_use_body(gallery_js)
    # 快照先于读取窗口落定，且晚于流程起点的自动切图生图。
    for snapshot in ("const seq = lightboxSeq;", "const tool = state.tool;"):
        assert use.index(snapshot) < read_at, f"快照未先于读取窗口: {snapshot}"
    assert use.index(".click();") < use.index("const tool = state.tool;")
    # 成功与拒绝共用的过期守卫：读取返回后、收编之前，序号失配先行静默放弃。
    seq_guard_at = use.index("if (seq !== lightboxSeq) return;")
    admit_at = use.index('admitReference("data_uri"')
    assert read_at < seq_guard_at < admit_at, "过期闸未设在读取后、收编前"
    # 守卫后无 await，一次判定贯穿收场灯箱、hash 跳转与提示的全部收尾。
    assert "await" not in use[seq_guard_at:], "闸后出现 await，过期判定不再贯穿收尾"
    for settle in ("closeLightbox();", 'location.hash = "#/generate";'):
        assert seq_guard_at < use.index(settle), f"收场动作逸出过期闸: {settle}"
    # 取消告知嵌在工具守卫内、工具守卫随序号守卫之后：到告知必先过序号守卫，
    # 仅工具已切而灯箱未动（seq 匹配）的子场景可见。
    tool_guard_at = use.index("if (state.tool !== tool) {")
    assert seq_guard_at < tool_guard_at < admit_at, "工具闸未随序号闸之后、收编之前"
    tool_block, _ = _balanced_brace_block(use, use.index("{", tool_guard_at))
    assert (
        "已切换生成工具，回填已取消。" in tool_block
    ), "取消告知逸出工具闸，未限定 seq 匹配的工具切换子场景"
    # catch 路两守卫同向设防：失配的读取失败不落任何提示。
    catch_block, _ = _balanced_brace_block(use, use.index("} catch {") + len("} catch "))
    failure_at = catch_block.index("showBackfillError(")
    for guard in ("if (seq !== lightboxSeq) return;", "if (state.tool !== tool) return;"):
        assert catch_block.index(guard) < failure_at, "catch 路过期失败仍落提示"
    assert "已切换生成工具" not in catch_block, "取消告知扩大到读取失败路"


def test_lightbox_backfill_blob_cleared_at_close_start() -> None:
    """灯箱关闭起点即置空回填 blob：淡出窗口内的二次回填在入口短路。

    blob 原先延迟到收尾计时器（260ms）才置空，而回填按钮在收尾前已
    恢复可点，过期守卫按关闭后的新序号快照合法放行，同一 blob 再次入列
    成重复参考图（图生图首份经暂存浮出、多图融合直接可见）。置空收敛到
    closeLightbox 起点且先于淡出计时器武装，二次点击在
    useLightboxAsReference 入口的空 blob 判定即返回；显示走对象 URL 不随
    blob 提前回收，收尾不再重复置空，自身收场关灯箱晚于本地捕获、淡出中
    重开经 openLightbox 重新赋值 blob，合法回填均不受波及。
    """
    gallery_js = read_js_module_source("gallery.js")
    close = _js_code_without_comments(
        function_body(gallery_js, r"export function closeLightbox\(.*?^}")
    )
    clear_at = close.index("currentLightboxBlob = null;")
    assert clear_at < close.index("finishLightboxClose();"), "置空晚于 reduced-motion 同步收尾"
    assert clear_at < close.index("setTimeout("), "置空晚于淡出计时器武装，260ms 窗口放行重复回填"
    finish = _js_code_without_comments(
        function_body(gallery_js, r"function finishLightboxClose\(.*?^}")
    )
    assert "currentLightboxBlob" not in finish, "置空未收敛到关闭起点，收尾残留重复防线"
    open_fn = _js_code_without_comments(
        function_body(gallery_js, r"export async function openLightbox\(.*?^}")
    )
    assert (
        "currentLightboxBlob = blob;" in open_fn
    ), "淡出中重开未重新赋值 blob，后续回填被起点置空误伤"
    use, read_at = _lightbox_use_body(gallery_js)
    assert use.index("if (!blob") < read_at, "入口空 blob 短路未先于读取窗口"
    assert use.index("const blob = currentLightboxBlob;") < use.index(
        "closeLightbox();"
    ), "本地捕获晚于自身收场关灯箱，合法回填被起点置空误伤"


def test_lightbox_backfill_button_state_scoped_to_instance() -> None:
    """灯箱回填按钮的禁用态按实例收敛：新开复位、过期读取不越权恢复。

    禁用只在读取窗口内防连点，恢复原先无条件执行且无人复位：
    Escape 放弃读取后重开灯箱，过期读取的 finally 未到前按钮呈死禁用态；
    反向地，先开实例的过期 finally 又会在新实例读取进行中提前复活按钮，连点防线失效。
    复位收敛到 openLightbox 序号守卫之后（新实例落成才复位），恢复收敛到
    finally 的当前实例判定（seq 失配即放弃恢复权）。
    """
    gallery_js = read_js_module_source("gallery.js")
    open_fn = _js_code_without_comments(
        function_body(gallery_js, r"export async function openLightbox\(.*?^}")
    )
    reset = '$("lightbox-use").disabled = false;'
    assert reset in open_fn, "新开灯箱不复位回填按钮，被放弃读取遗留死禁用态"
    guard_at = open_fn.index("if (seq !== lightboxSeq) return;")
    assert guard_at < open_fn.index(reset), "复位逸出序号守卫，未落成的开箱同样触碰按钮"
    use, _ = _lightbox_use_body(gallery_js)
    finally_block, _ = _balanced_brace_block(use, use.index("} finally {") + len("} finally "))
    assert re.search(
        r"if \(seq === lightboxSeq\) button\.disabled = false;", finally_block
    ), "读取收尾未按当前实例判定，过期读取复活新实例读取中的按钮"
    assert use.count("button.disabled = false;") == 1, "恢复点未单点收敛到键控 finally"
    assert gallery_js.count('$("lightbox-use")') == 2, "回填按钮出现第三处触碰点，守护需同步"


def test_gallery_advance_guards_missing_next_offset() -> None:
    """next_offset 缺失的契约破坏不改状态；空停滞页原偏移原地重扫不污染回退栈。"""
    advance = function_body(
        read_js_module_source("gallery.js"), r"export function advanceGalleryOffset.*?^}"
    )
    assert "state.gallery.nextOffset == null" in advance, "缺 next_offset 空值防御"
    assert re.search(
        r"if \(state\.gallery\.nextOffset !== state\.gallery\.offset\) \{\s*"
        r"state\.gallery\.backStack\.push\(state\.gallery\.offset\);\s*\}",
        advance,
    ), "压栈未限定目标偏移不同，原地重扫污染回退栈"
    assert (
        "state.gallery.offset = state.gallery.nextOffset" in advance
    ), "推进未无条件消费后端 next_offset"


def test_local_image_fetches_bind_timeout_signal() -> None:
    """本服务取图超时单源于共享档：fetchBlobUrl 内建 60 秒武装，两域调用侧
    直投不包装，停滞请求不挂起 worker。"""
    api_js = read_js_module_source("api.js")
    assert "export const IMAGE_FETCH_TIMEOUT_MS = 60000;" in api_js
    helper = function_body(api_js, r"export async function fetchBlobUrl\(.*?^}")
    assert re.search(
        r"armTimeout\(controller, IMAGE_FETCH_TIMEOUT_MS\)", helper
    ), "helper 未内建共享档超时武装"
    assert re.search(r"finally\s*\{\s*disarm\(\);", helper), "helper 计时器未在 finally 撤销"
    # 灯箱原图自持计时器按同档起臂，形态由灯箱预算守护另行钉住；两域缩略图
    # 调用侧不再包装，超时随 helper 内建档生效。
    for module in ("gallery.js", "generate.js"):
        assert not re.search(
            r"withTimeoutSignal\(\s*IMAGE_FETCH_TIMEOUT_MS\b",
            read_js_module_source(module),
        ), f"{module} 取图调用侧残留超时包装"
    assert "IMAGE_FETCH_TIMEOUT_MS" not in read_js_module_source("generate.js")


def test_bounded_pool_shared_without_private_scaffolding() -> None:
    """并发取图池单源于 api.js 的 runBoundedPool，两域消费共享实现。"""
    assert "export async function runBoundedPool" in read_js_module_source("api.js")
    assert "return entries.slice(cursor);" in read_js_module_source(
        "api.js"
    ), "并发池未回传未消费条目"
    for name in ("gallery.js", "generate.js"):
        assert "runBoundedPool(" in read_js_module_source(name), f"{name} 未消费共享并发池"


def test_generate_submit_full_path_wrapped_by_restore_finally() -> None:
    """提交处理器全程 try/finally：状态复位、快照、预检、发送到渲染都在恢复块内。

    装配期意外异常（如 DOM 结构漂移使取值抛错）曾逸出恢复范围，按钮永久停留
    等待文案直到刷新；任何异常路径现在都收场失败态并由 finally 清提交占用、
    恢复按钮。
    """
    source = read_js_module_source("generate.js")
    text = function_body(source, r"export async function submitGenerate\(.*?^}")
    # 剔除注释后按花括号配平提取 try/catch/finally 子句，锚点先现于注释不再能假通过。
    code = _js_code_without_comments(text)
    try_block, try_end = _balanced_brace_block(code, code.index("try {") + len("try "))
    for anchor in (
        'setStatus("running", "生成中，请稍候");',
        "const body = buildRequestBody();",
        "await postJson(",
        "await renderResults(payload);",
    ):
        assert anchor in try_block, f"提交主路径步骤逸出恢复块: {anchor}"
    assert re.search(
        r"await preflightTimeoutMs\(\s*tool,\s*body,\s*cancelController\.signal,?\s*\);",
        try_block,
    ), "提交主路径步骤逸出恢复块: preflightTimeoutMs(tool, body, cancelController.signal)"
    catch_head = re.compile(r"\s*catch\s*\(\w+\)\s*\{").match(code, try_end + 1)
    assert catch_head is not None, "全程 try 未直接挂 catch 收场"
    catch_block, catch_end = _balanced_brace_block(code, catch_head.end() - 1)
    assert "showNetworkFailure(error);" in catch_block, "装配期异常未收场失败提示"
    finally_head = re.compile(r"\s*finally\s*\{").match(code, catch_end + 1)
    assert finally_head is not None, "全程 try 未直接挂 finally 恢复"
    finally_block, _ = _balanced_brace_block(code, finally_head.end() - 1)
    for anchor in ("activeSubmitAbort = null;", 'button.textContent = "生成图片";'):
        assert anchor in finally_block, f"按钮恢复逸出 finally: {anchor}"


def test_generate_submit_inflight_button_cancels_request() -> None:
    """生成等待期主按钮转「取消」：再次提交即中止在途请求并收场已取消提示。

    取消只中止客户端等待，服务端是否继续执行不受影响；取消分流以取消信号
    区分于超时兜底，超时文案路径保持原状。取消信号同样透传预检——预检窗口
    内的取消即时中止连接，不再等预检自身的超时档。
    """
    generate_js = read_js_module_source("generate.js")
    api_js = read_js_module_source("api.js")
    submit = function_body(generate_js, r"export async function submitGenerate\(.*?^}")
    assert "let activeSubmitAbort = null;" in generate_js, "缺在途提交占用标记"
    assert re.search(
        r"if \(activeSubmitAbort\) \{\s*activeSubmitAbort\.abort\(\);\s*return;\s*\}",
        submit,
    ), "等待期再次提交未解释为取消"
    assert 'button.textContent = "取消";' in submit, "等待期主按钮未转为取消"
    assert '"已取消。"' in submit, "取消收场文案丢失"
    assert re.search(
        r"isAbortError\(error\) && cancelController\.signal\.aborted", submit
    ), "取消与超时未按取消信号分流"
    assert "cancelController.signal," in submit, "生成请求未携带取消信号"
    assert re.search(
        r"preflightTimeoutMs\(\s*tool,\s*body,\s*cancelController\.signal", submit
    ), "取消信号未透传预检，取消在预检窗口无效"
    skeleton = function_body(api_js, r"export async function postJson\(.*?^}")
    assert "mergeAbortSignals(" in skeleton, "postJson 未汇流调用方取消与内部超时"


def test_generate_submit_binding_has_fallback_catch() -> None:
    """main.js 提交绑定带兜底 catch：处理器外溢的残余异常不落未处理拒绝。"""
    main_js = read_js_module_source("main.js")
    assert re.search(
        r'\$\("generate-form"\)\.addEventListener\(\s*"submit",\s*\(event\) => \{\s*'
        r"submitGenerate\(event\)\.catch\(",
        main_js,
    ), "提交绑定缺兜底 catch"


def test_generate_network_failure_closure_pairs_status_and_card() -> None:
    """网络失败收口单源闭包：状态行失败态与卡片网络档标注成对渲染。

    请求期 catch、装配期兜底 catch 与 postJson 的 onNetworkError 回调共用
    该闭包，拆散会使任一消费点的失败分流口径漂移。
    """
    source = read_js_module_source("generate.js")
    closure = function_body(source, r"function showNetworkFailure\(.*?^}")
    assert 'setStatus("failed", "请求失败。");' in closure, "网络失败闭包缺失败态收场"
    assert 'type: "network"' in closure, "网络失败闭包缺网络档标注"


def test_generate_render_failure_settles_as_saved() -> None:
    """2xx 后渲染期异常按已成功收场：不伪装请求失败诱导重复提交，中止类交回外层超时档。"""
    source = read_js_module_source("generate.js")
    submit = function_body(source, r"export async function submitGenerate\(.*?^}")
    code = _js_code_without_comments(submit)
    render_at = code.index("await renderResults(payload);")
    settled_at = code.index("生成已成功，结果已保存到图库；展示部分失败。")
    assert render_at < settled_at, "已成功收场文案逸出渲染异常分支"
    assert "rethrowIfAbort(error);" in submit, "渲染期异常未交回中止类"
    assert 'console.error("结果渲染失败:", error);' in submit, "渲染期异常缺排障日志"


def test_generate_bootstrap_reload_rerenders_config_ui() -> None:
    """配置拉取链为纯数据拉取加显式渲染，后台重载补渲染配置 UI 且在途不叠加。

    纯数据拉取只落 state.configInfo 不重跑渲染，
    瞬时失败会使尺寸档位与工具形态永久空白、请求体静默缺 size；
    启动装载保持拉取加渲染的两步组合，
    后台重载复用可中止的同一拉取再补渲染与工具形态
    （渲染后于拉取落定，失败不半渲染），
    server-meta 由渲染路径改写即清除失败提示，在途重载不叠加第二次、落定清空在途 Promise。
    """
    source = read_js_module_source("generate.js")
    main_js = read_js_module_source("main.js")
    fetch = function_body(source, r"async function fetchConfigInfo\(.*?^}")
    assert re.search(
        r'getJsonRaw\(\s*"/web/api/config-info",\s*signal', fetch
    ), "中止信号未透传配置拉取骨架"
    load = function_body(source, r"export async function loadConfigInfo\(.*?^}")
    for anchor, meaning in (
        ("await fetchConfigInfo();", "启动路径未复用纯数据拉取"),
        ("renderConfigInfo();", "启动路径拉取后未渲染配置"),
    ):
        assert anchor in load, meaning
    assert re.search(r"let bootstrapReloadInFlight\b", source), "缺启动重载在途 Promise 声明"
    body = function_body(source, r"export function prefetchConfigInfo\(.*?^}")
    assert re.search(
        r"withTimeoutSignal\(\s*CONFIG_REFETCH_TIMEOUT_MS", body
    ), "启动重载未按后台总上限限时，停滞请求锁死在途 Promise"
    for anchor, meaning in (
        ("fetchConfigInfo(signal);", "重载未复用可中止的配置拉取"),
        ("renderConfigInfo();", "重载成功未重跑配置渲染"),
        ("applyToolUI();", "重载成功未重套工具形态"),
    ):
        assert anchor in body, meaning
    assert "return bootstrapReloadInFlight;" in body, "重载在途未防重入叠加"
    assert "bootstrapReloadInFlight = null;" in body, "重载落定未清在途 Promise，后续重载被永久锁死"
    assert "prefetchConfigInfo()" in main_js, "启动失败后台重载未触发"


def test_generate_unauthorized_stop_annotates_remaining_cards() -> None:
    """结果卡 401 停止消费：命中卡标注过期重试，未装载卡落中性终态不断言过期。

    未消费只代表停止取图，不等于令牌过期；持续 401 突发下统一标过期会诱导
    整批误判并重复计费生成，故善后循环用中性收场文案，图库可用时附找回指引。
    """
    generate_js = read_js_module_source("generate.js")
    assert "令牌已过期，重新输入后请再次生成" in generate_js, "过期标注文案丢失"
    assert "for (const entry of unconsumed)" in generate_js, "未消费条目无统一善后"
    loop = re.search(
        r"for \(const entry of unconsumed\)\s*\{[^{}]*\}",
        generate_js,
    )
    assert loop is not None, "未消费善后循环缺函数体锚"
    body = loop.group(0)
    assert "结果图加载中断，可从图库找回" in body, "未消费卡片缺图库可用时的找回指引"
    assert "images_root_available" in generate_js, "图库可用性状态源未接入未消费卡片的找回指引"


def test_timeout_signal_timer_disarmed_after_use() -> None:
    """超时计时自含于 withTimeoutSignal：武装经 armTimeout 单源，finally 撤销同函数。"""
    api_js = read_js_module_source("api.js")
    helper = function_body(api_js, r"export async function withTimeoutSignal.*?^}")
    assert "export function armTimeout" in api_js, "缺可复用超时武装原语"
    assert "armTimeout(controller, ms)" in helper, "未复用 armTimeout 武装计时器"
    assert re.search(r"finally\s*\{\s*disarm\(\);\s*\}", helper), "计时器未在 finally 撤销"
    _assert_imported_from_api(read_js_module_source("generate.js"), "withTimeoutSignal")


def test_refs_fallback_budget_conservative_and_server_sourced() -> None:
    """refs.js 预算取值与来源三态同出单一访问器，回退值保守不超最小合法部署。

    回退若按默认请求体上限复算，调参部署（低请求体上限）下放行的组装会被服务端 413
    整拒；回退改按最小可配置请求体上限推导（得 0，宁拒勿超）。预算数值与拒绝
    文案同源消费 uploadBudget：来源值经共用常量进 ZERO_BUDGET_REASONS 表
    登记文案，未登记来源回落配置异常口径，不误报成部署上限事实。
    """
    refs_js = read_js_module_source("refs.js")
    match = re.search(r"DEFAULT_UPLOAD_BUDGET_CHARS = (\d+);", refs_js)
    assert match, "refs.js 回退预算常量形态改变，守护需同步"
    floor_config = SeedreamConfig(api_key="guard-key", http_max_body_size=1024 * 1024)
    assert int(match.group(1)) <= _upload_budget_chars(floor_config.http_max_body_size)
    budget_access = function_body(refs_js, r"function uploadBudget\(.*?^}")
    assert (
        "state.configInfo.upload_budget_chars" in budget_access
    ), "预算未收敛到消费服务端下发值的单一访问器"
    reasons_table = re.search(r"ZERO_BUDGET_REASONS = new Map\(\[(.*?)\]\);", refs_js, re.DOTALL)
    assert reasons_table, "零预算文案表形态改变，守护需同步"
    # uploadBudget 新增来源漏登记文案在此拦截。
    produced = set(re.findall(r"source: (BUDGET_SOURCE_\w+)", budget_access))
    registered = set(re.findall(r"\[\s*(BUDGET_SOURCE_\w+),", reasons_table.group(1)))
    assert produced, "uploadBudget 不再经 BUDGET_SOURCE 常量产出来源，守护需同步"
    assert (
        produced <= registered
    ), f"uploadBudget 产出的来源常量未登记零预算文案: {sorted(produced - registered)}"
    assert re.search(
        r'BUDGET_SOURCE_INVALID,\s*"服务配置数据异常', reasons_table.group(1)
    ), "字段非法未归因配置异常"
    zero_reason = function_body(refs_js, r"function zeroBudgetReason\(.*?^}")
    assert "state.configInfo" not in zero_reason, "拒绝文案绕过来源分流自行判配置态"
    assert re.search(r"\?\?[^;]*BUDGET_SOURCE_INVALID", zero_reason), "未登记来源未回落配置异常口径"
    add_reference = function_body(refs_js, r"export function addReference\(.*?^}")
    assert (
        "Math.ceil" in add_reference
    ), "超预算文案的上限数值须向上取整，亚 KiB 预算取整到 0 会渲染 0KB 上限"


def test_refs_fallback_ref_limit_matches_server_default() -> None:
    """refs.js 回退参考图上限与服务端 unknown 家族默认上限常量一致。"""
    refs_js = read_js_module_source("refs.js")
    match = re.search(r"DEFAULT_UNKNOWN_REF_LIMIT = (\d+);", refs_js)
    assert match, "refs.js 回退参考图上限常量形态改变，守护需同步"
    assert int(match.group(1)) == SEEDREAM_DEFAULT_MAX_REFERENCE_IMAGES


def test_refs_tool_config_mirrors_backend_generation_rules() -> None:
    """refs.js toolConfig 手抄的参考图与提示词规则同后端输入模型一致。

    单图基数、融合最少张数与各工具提示词可缺省性手抄自 tools/schemas.py，
    漂移使前端放行后端必拒的组合或反向拦下合法提交；从后端导入实际约束对
    refs.js 字面量断言，人为改任一端应红。
    """
    refs_js = read_js_module_source("refs.js")
    config = function_body(refs_js, r"export function toolConfig\(.*?^}")

    single = re.search(r"const SINGLE_REF_LIMIT = (\d+);", refs_js)
    assert single, "refs.js 单图基数常量形态改变，守护需同步"
    # 后端单图基数无具名常量，以 _SingleImageInput.image 的标量形态锁两端。
    assert (
        _SingleImageInput.model_fields["image"].annotation is str
    ), "后端图生图参考图不再是单标量形态，单图基数守护需同步"
    assert int(single.group(1)) == 1, "前端单图基数与后端 _SingleImageInput 基数失配"
    assert (
        "min: SINGLE_REF_LIMIT," in config and "max: SINGLE_REF_LIMIT," in config
    ), "单参考图分支未以单图基数常量约束参考图区间"

    fusion = re.search(r"const FUSION_REF_MIN = (\d+);", refs_js)
    assert fusion, "refs.js 融合最少张数常量形态改变，守护需同步"
    assert (
        int(fusion.group(1)) == MULTI_IMAGE_MIN_ITEMS
    ), "前端融合最少张数与后端 MULTI_IMAGE_MIN_ITEMS 失配"
    assert "min: FUSION_REF_MIN," in config, "融合分支未消费融合下限常量"

    # promptOptional 与后端 prompt 可缺省性同向：图层拆分工具可缺省，其余必填。
    for tool_const, model in (
        ("TOOL_MULTI_IMAGE_FUSION", MultiImageFusionInput),
        ("TOOL_SEQUENTIAL_GENERATION", SequentialGenerationInput),
    ):
        branch = re.search(rf"tool === {tool_const}\)\s*return \{{.*?\}};", config, re.DOTALL)
        assert branch is not None, f"toolConfig 缺 {tool_const} 分支锚"
        flag = re.search(r"promptOptional: (true|false)", branch.group(0))
        assert flag is not None, f"{tool_const} 分支缺 promptOptional 声明"
        backend_optional = type(None) in get_args(model.model_fields["prompt"].annotation)
        assert (
            flag.group(1) == "true"
        ) == backend_optional, f"{tool_const} 的 promptOptional 与后端 prompt 可缺省性失配"

    # 图生图与图层拆分合为单参考图单分支：promptOptional 按
    # tool === TOOL_LAYER_DECOMPOSE 取值，与后端仅拆分可缺省同向。
    single_ref_branch = re.search(
        r"tool === TOOL_IMAGE_TO_IMAGE \|\| tool === TOOL_LAYER_DECOMPOSE\)\s*"
        r"return \{(.*?)\};",
        config,
        re.DOTALL,
    )
    assert single_ref_branch is not None, "toolConfig 单参考图分支形态改变，守护需同步"
    assert "promptOptional: tool === TOOL_LAYER_DECOMPOSE" in single_ref_branch.group(
        1
    ), "单参考图分支的 promptOptional 未按拆分工具取值"
    single_ref_optional = {
        type(None) in get_args(model.model_fields["prompt"].annotation)
        for model in (ImageToImageInput, LayerDecomposeInput)
    }
    assert single_ref_optional == {
        False,
        True,
    }, "后端单参考图两工具的可缺省性不再是仅拆分可选，守护需同步"

    # 镜像值经提交前强制消费才生效，锁定两个消费点。
    submit = function_body(
        read_js_module_source("generate.js"), r"export async function submitGenerate\(.*?^}"
    )
    assert "!prompt && !config.promptOptional" in submit, "提示词前置校验未消费 promptOptional"
    assert "state.refs.length < config.min" in submit, "提交校验未消费参考图下限"


def test_layer_options_bounds_match_backend_constants() -> None:
    """拆分数量输入的 HTML 值域与后端官方值域常量一致，双侧任一漂移即红。"""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    tag = re.search(r'<input[^>]*id="layer-max-images"[^>]*>', html)
    assert tag, "入口页缺失 layer-max-images 输入"
    lower = re.search(r'min="(\d+)"', tag.group(0))
    upper = re.search(r'max="(\d+)"', tag.group(0))
    assert lower and upper, "拆分数量输入缺失 min/max 声明"
    assert int(lower.group(1)) == LAYER_DECOMPOSITION_MIN_IMAGES, "HTML 值域下限与常量漂移"
    assert int(upper.group(1)) == LAYER_DECOMPOSITION_MAX_IMAGES, "HTML 值域上限与常量漂移"


def test_request_failed_sentinel_matches_backend_constant() -> None:
    """generate.js 批次内失败占位哨兵与后端 _REQUEST_FAILED_TYPE 一致。

    哨兵失配时失败请求卡静默丢失失败原因，失败计数与状态行文案失真。
    """
    generate_js = read_js_module_source("generate.js")
    match = re.search(r'const REQUEST_FAILED_TYPE = "([^"]+)";', generate_js)
    assert match, "generate.js 失败占位哨兵常量形态改变，守护需同步"
    assert match.group(1) == _REQUEST_FAILED_TYPE, "跨语言失败占位哨兵失配"
    assert "item.type === REQUEST_FAILED_TYPE" in generate_js, "哨兵常量未消费"


def test_upload_accept_matches_supported_mimes() -> None:
    """上传 accept 类型列表与服务端支持格式的 MIME 集合一致。"""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    tag = re.search(r'<input[^>]*id="ref-file"[^>]*>', html)
    assert tag, "入口页缺失 ref-file 上传输入"
    accepted = re.search(r'accept="([^"]+)"', tag.group(0))
    assert accepted, "上传输入缺失 accept 类型列表"
    expected = {MIME_BY_EXTENSION[ext] for ext in SUPPORTED_IMAGE_EXTENSIONS_ORDERED}
    assert set(accepted.group(1).split(",")) == expected


async def test_static_direct_output_requires_revalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clean_web_routes: None,
    reset_http_app_state: None,
) -> None:
    """静态直出携带 no-cache 逐次回源验证，包升级后不服务陈旧 JS。"""
    prepare_static_dir(monkeypatch, tmp_path)
    write_workspace_config(tmp_path)
    app = build_web_app()

    response = await web_get(app, "/web/static/app.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
