"""Seedream MCP 服务器注册主体。

注册文生图、图文生图、多图融合、组图输出、图层拆分、图片浏览、模型信息查询七种 MCP 工具，
风格预设 Prompt 与工作区、服务器信息、模型信息、Agent Skills 资源。
MCPServer 实例与共享资源生命周期由 runtime 模块持有，skill 常量与读取函数位于 skills 模块，
门面再导出见包 __init__。

outputSchema 声明契约：七个工具函数的返回类型注解为 ``Annotated[CallToolResult, ...StructuredOutput]``，
SDK 据注解元数据生成 outputSchema 并校验 structuredContent，运行时返回的 CallToolResult 原样透传，
两侧由 test_output_schema 与 test_output_schema_consistency 守护不漂移。

inputSchema 平铺契约：六个带参工具以逐字段平铺参数声明而非单一 params 嵌套模型，
FuncMetadata 不支持单参数 BaseModel 自动展开，嵌套声明会把 inputSchema 收敛为一个对象字段。
平铺字段的名称、类型、默认值、约束与描述镜像 tools.schemas 的输入模型，
描述与约束字面量经该模块的共享常量引用。
非空语义经签名层 ``_NON_BLANK_PATTERN`` 等价镜像，纯空白输入在协议层即被拒绝。
浏览 directory 缺省与空串均指图片目录根，不镜像非空 pattern。
工具体以 locals() 推导参数字典，排除集为签名中不属于输入模型的参数名，
签名是参数字典的单一来源。
_run_tool_pipeline 过滤 None 字段组装输入模型并委托既有 run_* 处理器，未知键立即抛 TypeError，
守护排除集配置错误。两侧等价性由 test_tool_parameter_order 断言锁定。
inputSchema 的 additionalProperties 收紧覆盖含无参 get_model_info 在内的全部注册工具，
防未知参数被静默忽略。

可选字符串字段 JSON 预解析跳过契约：这些字段（str | None）不经 SDK 预解析，
JSON 形态与 "null" 字面量原文进入输入模型，与 Web 入口一致。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import UnionType
from typing import Annotated, Any, Union, cast, get_args, get_origin

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.resolve import ListRoots, Resolve
from mcp.server.mcpserver.utilities.func_metadata import FuncMetadata
from mcp.types import (
    CallToolResult,
    Icon,
    InputRequiredResult,
    ListRootsRequest,
    ListRootsResult,
    ToolAnnotations,
)
from pydantic import BaseModel, Field, ValidationError

from ._icons import TOOL_PNG_SIZE, tool_icon_png_src, tool_icon_src
from .runtime import SERVER_NAME, SERVER_VERSION, mcp
from .skills import (  # noqa: F401
    _SKILL_DESCRIPTION as _SKILL_DESCRIPTION,
    _SKILL_NAME as _SKILL_NAME,
    _read_skill_manifest as _read_skill_manifest,
    _read_skill_reference as _read_skill_reference,
)
from ..config import (
    LIFESPAN_KEY_CONFIG,
    SeedreamConfig,
    get_active_config,
)
from ..definitions.conventions import (
    BROWSE_IMAGES_TOOL_NAME,
    GET_MODEL_INFO_TOOL_NAME,
    IMAGE_TO_IMAGE_TOOL_NAME,
    LAYER_DECOMPOSE_TOOL_NAME,
    MAX_PARALLEL_REQUEST_COUNT,
    MULTI_IMAGE_FUSION_TOOL_NAME,
    SEQUENTIAL_GENERATION_TOOL_NAME,
    TEXT_TO_IMAGE_TOOL_NAME,
)
from ..tools import (
    BrowseImagesInput,
    ImageToImageInput,
    LayerDecomposeInput,
    MultiImageFusionInput,
    SequentialGenerationInput,
    TextToImageInput,
    run_browse_images,
    run_get_model_info,
    run_image_to_image,
    run_layer_decompose,
    run_multi_image_fusion,
    run_sequential_generation,
    run_text_to_image,
)
from ..tools.pipeline import get_lifespan_resource
from ..tools.handlers.get_model_info import build_model_info_description
from ..tools.schemas import (
    AUTO_SAVE_DESCRIPTION,
    BACKGROUND_DESCRIPTION,
    BackgroundMode,
    CUSTOM_NAME_DESCRIPTION,
    CUSTOM_NAME_MAX_LENGTH,
    DIRECTORY_DESCRIPTION,
    DIRECTORY_MAX_LENGTH,
    FORMAT_FILTER_DESCRIPTION,
    FORMAT_FILTER_ITEM_MAX_LENGTH,
    FORMAT_FILTER_MAX_ITEMS,
    GenerationTool,
    IMAGE_TO_IMAGE_PROMPT_DESCRIPTION,
    IntegerType,
    LAYER_DECOMPOSE_IMAGE_DESCRIPTION,
    LAYER_DECOMPOSE_PROMPT_DESCRIPTION,
    LAYER_DECOMPOSITION_OPTIONS_DESCRIPTION,
    LayerDecompositionOptions,
    LIMIT_DESCRIPTION,
    LIMIT_MAX,
    LIMIT_MIN,
    MAX_DEPTH_DESCRIPTION,
    MAX_DEPTH_MAX,
    MAX_DEPTH_MIN,
    MULTI_IMAGE_DESCRIPTION,
    MULTI_IMAGE_FUSION_PROMPT_DESCRIPTION,
    MultiImageType,
    NON_BLANK_PATTERN as _NON_BLANK_PATTERN,
    NullableIntegerType,
    OFFSET_DESCRIPTION,
    OFFSET_MAX,
    OFFSET_MIN,
    OPTIMIZE_PROMPT_OPTIONS_DESCRIPTION,
    OptimizePromptOptions,
    OUTPUT_FORMAT_DESCRIPTION,
    OutputFormat,
    PARALLELISM_DESCRIPTION,
    PARALLELISM_MIN,
    PROMPT_MAX_LENGTH,
    PROMPT_MIN_LENGTH,
    RECURSIVE_DESCRIPTION,
    REQUEST_COUNT_DESCRIPTION,
    REQUEST_COUNT_LAYER_DESCRIPTION,
    REQUEST_COUNT_MIN,
    REQUEST_COUNT_SEQUENTIAL_DESCRIPTION,
    RESPONSE_FORMAT_DESCRIPTION,
    ResponseFormat,
    SAVE_PATH_DESCRIPTION,
    SAVE_PATH_MAX_LENGTH,
    SEQUENTIAL_IMAGE_DESCRIPTION,
    SEQUENTIAL_IMAGE_GENERATION_OPTIONS_DESCRIPTION,
    SEQUENTIAL_PROMPT_DESCRIPTION,
    SequentialImageGenerationOptions,
    SequentialImageType,
    SHOW_DETAILS_DESCRIPTION,
    SINGLE_IMAGE_DESCRIPTION,
    SIZE_DESCRIPTION,
    SIZE_WITH_AUTO_DESCRIPTION,
    STREAM_DESCRIPTION,
    TEXT_TO_IMAGE_PROMPT_DESCRIPTION,
    TOOLS_DESCRIPTION,
    TOOLS_MAX_ITEMS,
    WATERMARK_DESCRIPTION,
)
from ..tools.outputs import (
    BrowseImagesStructuredOutput,
    GenerationStructuredOutput,
    GetModelInfoStructuredOutput,
    build_error_structured,
    build_error_tool_result,
)
from ..utils.core.errors import (
    ErrorText,
    SeedreamConfigError,
    as_plain,
    as_text,
    assemble_error_segments,
    base_detail_error_text,
    raw_error_text,
)
from ..utils.core.logs import get_logger
from ..utils.io.path import get_workspace_roots
from ..utils.io.roots import (
    modern_revision_negotiated,
    read_session_roots_or_raise,
    read_session_roots_result,
    resource_roots_via_input_required,
    roots_back_channel_available,
    roots_degraded,
    session_declares_roots_capability,
    session_or_none,
    workspace_roots_scope_from_result,
)
from ..utils.model.capabilities import model_payloads

# ==================== 工具注解常量 ====================

GENERATION_TOOL_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)

# destructive_hint 与 idempotent_hint 仅对非只读工具构成有效声明，浏览与模型
# 信息工具只读故省略。
READ_ONLY_TOOL_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    open_world_hint=False,
)


def _tool_icons(tool_name: str) -> list[Icon]:
    # PNG 为客户端 MUST 支持集，SVG 为 SHOULD 集，双格式覆盖全部客户端。
    return [
        Icon(src=tool_icon_png_src(tool_name), mime_type="image/png", sizes=[TOOL_PNG_SIZE]),
        Icon(src=tool_icon_src(tool_name), mime_type="image/svg+xml", sizes=["any"]),
    ]


logger = get_logger()

# ==================== 生成工具共享 Field 常量 ====================

# pydantic 构建 arg_model 时对默认值 FieldInfo 深拷贝合并，共享实例不被改写，
# 等价性由 test_tool_parameter_order 锁定。layer_decompose 的 size 与 request_count、
# sequential_generation 的 request_count 描述不同，保留内联。
_OPTIMIZE_PROMPT_OPTIONS_FIELD: OptimizePromptOptions | None = Field(
    default=None, description=OPTIMIZE_PROMPT_OPTIONS_DESCRIPTION
)
_SEQUENTIAL_OPTIONS_FIELD: SequentialImageGenerationOptions | None = Field(
    default=None, description=SEQUENTIAL_IMAGE_GENERATION_OPTIONS_DESCRIPTION
)
_SIZE_FIELD: str | None = Field(default=None, description=SIZE_DESCRIPTION)
_BACKGROUND_FIELD: BackgroundMode | None = Field(default=None, description=BACKGROUND_DESCRIPTION)
_WATERMARK_FIELD: bool | None = Field(default=None, description=WATERMARK_DESCRIPTION)
_TOOLS_FIELD: list[GenerationTool] | None = Field(
    default=None, max_length=TOOLS_MAX_ITEMS, description=TOOLS_DESCRIPTION
)
_OUTPUT_FORMAT_FIELD: OutputFormat | None = Field(
    default=None, description=OUTPUT_FORMAT_DESCRIPTION
)
_RESPONSE_FORMAT_FIELD: ResponseFormat = Field(
    default=ResponseFormat.URL, description=RESPONSE_FORMAT_DESCRIPTION
)
_STREAM_FIELD: bool = Field(default=False, description=STREAM_DESCRIPTION)
_REQUEST_COUNT_FIELD: IntegerType = Field(
    default=1,
    ge=REQUEST_COUNT_MIN,
    le=MAX_PARALLEL_REQUEST_COUNT,
    description=REQUEST_COUNT_DESCRIPTION,
)
_PARALLELISM_FIELD: NullableIntegerType = Field(
    default=None,
    ge=PARALLELISM_MIN,
    le=MAX_PARALLEL_REQUEST_COUNT,
    description=PARALLELISM_DESCRIPTION,
)
_AUTO_SAVE_FIELD: bool | None = Field(default=None, description=AUTO_SAVE_DESCRIPTION)
_SAVE_PATH_FIELD: str | None = Field(
    default=None,
    max_length=SAVE_PATH_MAX_LENGTH,
    pattern=_NON_BLANK_PATTERN,
    description=SAVE_PATH_DESCRIPTION,
)
_CUSTOM_NAME_FIELD: str | None = Field(
    default=None,
    max_length=CUSTOM_NAME_MAX_LENGTH,
    pattern=_NON_BLANK_PATTERN,
    description=CUSTOM_NAME_DESCRIPTION,
)

# 平铺侧条目叠加非空 pattern，族类型按条目类型订阅 schemas 的单点组合形状。
_FLAT_IMAGE_ITEM = Annotated[str, Field(pattern=_NON_BLANK_PATTERN)]
_MULTI_IMAGE_FLAT_TYPE = MultiImageType[_FLAT_IMAGE_ITEM]
_SEQUENTIAL_IMAGE_FLAT_TYPE = SequentialImageType[_FLAT_IMAGE_ITEM]


_PIPELINE_EXCLUDED_LOCALS = frozenset({"workspace_roots", "ctx"})


def _pipeline_kwargs(frame_locals: dict[str, Any]) -> dict[str, Any]:
    """从工具函数帧局部变量导出输入模型参数字典，排除集为唯一过滤来源。"""
    return {
        key: value for key, value in frame_locals.items() if key not in _PIPELINE_EXCLUDED_LOCALS
    }


def _config_from_context(ctx: Context[Any, Any] | None) -> SeedreamConfig:
    """从 MCP 请求上下文获取 lifespan 注入的配置，无法获取时回退全局配置并记录告警。"""
    config = get_lifespan_resource(ctx, LIFESPAN_KEY_CONFIG, SeedreamConfig)
    if config is not None:
        return config
    logger.warning("lifespan 上下文未注入配置，回退全局活动配置")
    return get_active_config()


def _filter_unset_params(kwargs: dict[str, Any]) -> dict[str, Any]:
    """过滤值为 None 的函数签名默认值，仅保留显式提供的字段。

    剔除后组装输入模型使 model_fields_set 仅含显式提供的字段；
    组图配置的缺省按 None 判定。
    response_format/stream/request_count 等带非 None 签名默认值的字段恒进入 fields_set，
    新逻辑不得依赖其判定显式传入。
    此处剥离 MCP 入口的签名默认 None，Web 入口显式 null 直接进模型校验，
    两入口 null 语义同构由 test_tool_parameter_order 锁定。
    """
    return {key: value for key, value in kwargs.items() if value is not None}


def _validation_error_message(exc: ValidationError) -> str:
    """把输入模型构造期的校验失败展开为可读文本，逐条呈现字段路径与消息。"""
    parts: list[str | ErrorText] = []
    for error in exc.errors():
        location = ".".join(str(item) for item in error["loc"])
        message = str(error["msg"])
        if location:
            parts.append(base_detail_error_text(location, message))
        else:
            parts.append(message)
    return assemble_error_segments(*parts)


async def _validation_error_result(tool_name: str, exc: ValidationError) -> CallToolResult:
    """输入模型构造失败的统一错误出口，返回携带 structuredContent 的 is_error 结果。

    跨字段校验不进入 SDK 参数模型，构造期 ValidationError 直接冒泡会得到无
    structuredContent 的错误结果，与流水线错误形态并存使按 structuredContent 消费
    的客户端须处理缺席分支。此处统一为流水线同款错误结果，error.type 固定
    validation_error，structuredContent 经输出族映射按各工具声明的 outputSchema
    组装；SDK 对 is_error 结果跳过输出校验，组装仅保证与流水线错误形态一致。
    单字段约束失败经 SDK 参数模型先行拒绝、错误结果不带 structuredContent，
    两形态并存为既定契约。
    """
    structured = build_error_structured(
        tool_name, "validation_error", _validation_error_message(exc)
    )
    return await build_error_tool_result(structured)


async def _run_tool_pipeline(
    tool_name: str,
    model_cls: type[BaseModel],
    kwargs: dict[str, Any],
    runner: Callable[..., Awaitable[CallToolResult]],
    *,
    config: SeedreamConfig | None,
    ctx: Context[Any, Any] | None,
    workspace_roots: ListRootsResult | None,
) -> CallToolResult:
    """从平铺实参组装输入模型并委托 runner，构造期校验失败经输出族映射返回错误结果。

    参数字典含输入模型未声明的键时抛 TypeError，排除集配置错误在开发期即暴露，
    不下沉为运行时校验错误或被 None 过滤吞掉。config 为 None 时 runner 不接收
    配置形参，浏览工具走该分支；config 起的尾部形参均为 keyword-only，可空调用
    点按名传递避免转置。
    """
    unknown_keys = kwargs.keys() - model_cls.model_fields.keys()
    if unknown_keys:
        raise TypeError(
            raw_error_text(
                "工具 {tool} 参数字典含输入模型未知字段: {keys}",
                tool=as_plain(tool_name),
                keys=as_text(", ".join(sorted(unknown_keys))),
            )
        )
    try:
        params = model_cls(**_filter_unset_params(kwargs))
    except ValidationError as exc:
        # include_input=False：被拒的输入值可能是一段超长图片串，原文不进日志
        logger.warning(
            "工具 {} 参数校验失败: {}",
            tool_name,
            exc.errors(include_url=False, include_input=False),
        )
        return await _validation_error_result(tool_name, exc)
    if config is None:
        return await runner(params, ctx=ctx, workspace_roots=workspace_roots)
    return await runner(params, config=config, ctx=ctx, workspace_roots=workspace_roots)


async def _workspace_roots_dependency(
    ctx: Context[Any, Any] | None = None,
) -> ListRootsResult | ListRoots | None:
    """roots 依赖解析器。

    Roots 特性整体已弃用（2026-07-28 规范 SEP-2577，移除资格不早于 2027-07-28）；
    本 resolver 形态仅免旧直连形态（ctx.session.list_roots）的弃用告警。
    现代修订（2026-07-28 及以后）返回 ListRoots()，SDK 在工具调用前经
    InputRequiredResult 多轮取回客户端 roots 并注入工具参数；旧修订由 resolver
    以短超时直连取回，超时或失败经 ToolError 报错不降级。未声明能力，或旧修订
    反向通道不可用时返回 None 不发起取回；无状态传输等形态下取回必失败。工具链
    经 workspace_roots_scope_from_result 回退到环境回退根。resolver 参数对模型
    不可见，不进入 inputSchema。
    """
    session = session_or_none(ctx)
    if session is None or not session_declares_roots_capability(session):
        return None
    if modern_revision_negotiated(ctx):
        return ListRoots()
    if not roots_back_channel_available(session):
        return None
    return await read_session_roots_or_raise(ctx, session)


# roots 解析注解，漏写一处即静默回退到环境回退根。
_ROOTS_DEPENDENCY = Annotated[ListRootsResult | None, Resolve(_workspace_roots_dependency)]


# ==================== MCP 工具函数定义 ====================


@mcp.tool(
    name=TEXT_TO_IMAGE_TOOL_NAME,
    title="Seedream 文生图",
    annotations=GENERATION_TOOL_ANNOTATIONS,
    icons=_tool_icons(TEXT_TO_IMAGE_TOOL_NAME),
)
async def text_to_image(
    prompt: str = Field(
        min_length=PROMPT_MIN_LENGTH,
        max_length=PROMPT_MAX_LENGTH,
        pattern=_NON_BLANK_PATTERN,
        description=TEXT_TO_IMAGE_PROMPT_DESCRIPTION,
    ),
    optimize_prompt_options: OptimizePromptOptions | None = _OPTIMIZE_PROMPT_OPTIONS_FIELD,
    size: str | None = _SIZE_FIELD,
    background: BackgroundMode | None = _BACKGROUND_FIELD,
    watermark: bool | None = _WATERMARK_FIELD,
    tools: list[GenerationTool] | None = _TOOLS_FIELD,
    output_format: OutputFormat | None = _OUTPUT_FORMAT_FIELD,
    response_format: ResponseFormat = _RESPONSE_FORMAT_FIELD,
    stream: bool = _STREAM_FIELD,
    request_count: IntegerType = _REQUEST_COUNT_FIELD,
    parallelism: NullableIntegerType = _PARALLELISM_FIELD,
    auto_save: bool | None = _AUTO_SAVE_FIELD,
    save_path: str | None = _SAVE_PATH_FIELD,
    custom_name: str | None = _CUSTOM_NAME_FIELD,
    workspace_roots: _ROOTS_DEPENDENCY = None,
    ctx: Context[Any, Any] | None = None,
) -> Annotated[CallToolResult, GenerationStructuredOutput]:
    """文生图：根据文字指令生成单张图片。

    适用：从零开始按文字描述创建图片。示例：生成「赛博朋克风格的城市夜景」。
    不适用：需要基于已有图片修改时改用 image_to_image；需要一次生成多张风格一致的图片时改用 sequential_generation。
    """
    return await _run_tool_pipeline(
        TEXT_TO_IMAGE_TOOL_NAME,
        TextToImageInput,
        _pipeline_kwargs(locals()),
        run_text_to_image,
        config=_config_from_context(ctx),
        ctx=ctx,
        workspace_roots=workspace_roots,
    )


@mcp.tool(
    name=IMAGE_TO_IMAGE_TOOL_NAME,
    title="Seedream 图文生图",
    annotations=GENERATION_TOOL_ANNOTATIONS,
    icons=_tool_icons(IMAGE_TO_IMAGE_TOOL_NAME),
)
async def image_to_image(
    prompt: str = Field(
        min_length=PROMPT_MIN_LENGTH,
        max_length=PROMPT_MAX_LENGTH,
        pattern=_NON_BLANK_PATTERN,
        description=IMAGE_TO_IMAGE_PROMPT_DESCRIPTION,
    ),
    optimize_prompt_options: OptimizePromptOptions | None = _OPTIMIZE_PROMPT_OPTIONS_FIELD,
    image: str = Field(
        pattern=_NON_BLANK_PATTERN,
        description=SINGLE_IMAGE_DESCRIPTION,
    ),
    size: str | None = _SIZE_FIELD,
    background: BackgroundMode | None = _BACKGROUND_FIELD,
    watermark: bool | None = _WATERMARK_FIELD,
    tools: list[GenerationTool] | None = _TOOLS_FIELD,
    output_format: OutputFormat | None = _OUTPUT_FORMAT_FIELD,
    response_format: ResponseFormat = _RESPONSE_FORMAT_FIELD,
    stream: bool = _STREAM_FIELD,
    request_count: IntegerType = _REQUEST_COUNT_FIELD,
    parallelism: NullableIntegerType = _PARALLELISM_FIELD,
    auto_save: bool | None = _AUTO_SAVE_FIELD,
    save_path: str | None = _SAVE_PATH_FIELD,
    custom_name: str | None = _CUSTOM_NAME_FIELD,
    workspace_roots: _ROOTS_DEPENDENCY = None,
    ctx: Context[Any, Any] | None = None,
) -> Annotated[CallToolResult, GenerationStructuredOutput]:
    """图文生图：基于已有图片进行编辑。

    适用：在保留输入图片主体或构图的前提下做元素增删、风格转化、材质替换、色调迁移、改变背景或视角尺寸等。示例：「把人物背景换成海滩」。
    不适用：纯文字生图改用 text_to_image；融合多张图片特征改用 multi_image_fusion；拆分图层改用 layer_decompose。
    """
    return await _run_tool_pipeline(
        IMAGE_TO_IMAGE_TOOL_NAME,
        ImageToImageInput,
        _pipeline_kwargs(locals()),
        run_image_to_image,
        config=_config_from_context(ctx),
        ctx=ctx,
        workspace_roots=workspace_roots,
    )


@mcp.tool(
    name=MULTI_IMAGE_FUSION_TOOL_NAME,
    title="Seedream 多图融合",
    annotations=GENERATION_TOOL_ANNOTATIONS,
    icons=_tool_icons(MULTI_IMAGE_FUSION_TOOL_NAME),
)
async def multi_image_fusion(
    prompt: str = Field(
        min_length=PROMPT_MIN_LENGTH,
        max_length=PROMPT_MAX_LENGTH,
        pattern=_NON_BLANK_PATTERN,
        description=MULTI_IMAGE_FUSION_PROMPT_DESCRIPTION,
    ),
    optimize_prompt_options: OptimizePromptOptions | None = _OPTIMIZE_PROMPT_OPTIONS_FIELD,
    image: _MULTI_IMAGE_FLAT_TYPE = Field(
        description=MULTI_IMAGE_DESCRIPTION,
    ),
    size: str | None = _SIZE_FIELD,
    background: BackgroundMode | None = _BACKGROUND_FIELD,
    watermark: bool | None = _WATERMARK_FIELD,
    tools: list[GenerationTool] | None = _TOOLS_FIELD,
    output_format: OutputFormat | None = _OUTPUT_FORMAT_FIELD,
    response_format: ResponseFormat = _RESPONSE_FORMAT_FIELD,
    stream: bool = _STREAM_FIELD,
    request_count: IntegerType = _REQUEST_COUNT_FIELD,
    parallelism: NullableIntegerType = _PARALLELISM_FIELD,
    auto_save: bool | None = _AUTO_SAVE_FIELD,
    save_path: str | None = _SAVE_PATH_FIELD,
    custom_name: str | None = _CUSTOM_NAME_FIELD,
    workspace_roots: _ROOTS_DEPENDENCY = None,
    ctx: Context[Any, Any] | None = None,
) -> Annotated[CallToolResult, GenerationStructuredOutput]:
    """多图融合：融合多张参考图片的特征生成新图片。

    适用：把多张图片的风格或元素合并到一张新图。示例：「将图1的服装换到图2的模特身上」，需用「图1/图2」指代输入图片顺序。
    不适用：仅编辑单张图片改用 image_to_image；生成一组连贯分镜改用 sequential_generation。
    """
    return await _run_tool_pipeline(
        MULTI_IMAGE_FUSION_TOOL_NAME,
        MultiImageFusionInput,
        _pipeline_kwargs(locals()),
        run_multi_image_fusion,
        config=_config_from_context(ctx),
        ctx=ctx,
        workspace_roots=workspace_roots,
    )


@mcp.tool(
    name=SEQUENTIAL_GENERATION_TOOL_NAME,
    title="Seedream 组图输出",
    annotations=GENERATION_TOOL_ANNOTATIONS,
    icons=_tool_icons(SEQUENTIAL_GENERATION_TOOL_NAME),
)
async def sequential_generation(
    prompt: str = Field(
        min_length=PROMPT_MIN_LENGTH,
        max_length=PROMPT_MAX_LENGTH,
        pattern=_NON_BLANK_PATTERN,
        description=SEQUENTIAL_PROMPT_DESCRIPTION,
    ),
    optimize_prompt_options: OptimizePromptOptions | None = _OPTIMIZE_PROMPT_OPTIONS_FIELD,
    image: _SEQUENTIAL_IMAGE_FLAT_TYPE = Field(
        default=None,
        description=SEQUENTIAL_IMAGE_DESCRIPTION,
    ),
    sequential_image_generation_options: SequentialImageGenerationOptions | None = (
        _SEQUENTIAL_OPTIONS_FIELD
    ),
    size: str | None = _SIZE_FIELD,
    background: BackgroundMode | None = _BACKGROUND_FIELD,
    watermark: bool | None = _WATERMARK_FIELD,
    tools: list[GenerationTool] | None = _TOOLS_FIELD,
    output_format: OutputFormat | None = _OUTPUT_FORMAT_FIELD,
    response_format: ResponseFormat = _RESPONSE_FORMAT_FIELD,
    stream: bool = _STREAM_FIELD,
    request_count: IntegerType = Field(
        default=1,
        ge=REQUEST_COUNT_MIN,
        le=MAX_PARALLEL_REQUEST_COUNT,
        description=REQUEST_COUNT_SEQUENTIAL_DESCRIPTION,
    ),
    parallelism: NullableIntegerType = _PARALLELISM_FIELD,
    auto_save: bool | None = _AUTO_SAVE_FIELD,
    save_path: str | None = _SAVE_PATH_FIELD,
    custom_name: str | None = _CUSTOM_NAME_FIELD,
    workspace_roots: _ROOTS_DEPENDENCY = None,
    ctx: Context[Any, Any] | None = None,
) -> Annotated[CallToolResult, GenerationStructuredOutput]:
    """组图输出：一次生成多张内容关联的图片。

    适用：漫画分镜、品牌视觉套图等需要一组风格一致、内容连贯图片的场景。示例：「生成4格漫画，主角依次出现在4个场景」。
    组图生成需当前模型支持。
    不适用：融合多张参考图特征改用 multi_image_fusion。
    """
    return await _run_tool_pipeline(
        SEQUENTIAL_GENERATION_TOOL_NAME,
        SequentialGenerationInput,
        _pipeline_kwargs(locals()),
        run_sequential_generation,
        config=_config_from_context(ctx),
        ctx=ctx,
        workspace_roots=workspace_roots,
    )


@mcp.tool(
    name=LAYER_DECOMPOSE_TOOL_NAME,
    title="Seedream 图层拆分",
    annotations=GENERATION_TOOL_ANNOTATIONS,
    icons=_tool_icons(LAYER_DECOMPOSE_TOOL_NAME),
)
async def layer_decompose(
    prompt: str | None = Field(
        default=None,
        min_length=PROMPT_MIN_LENGTH,
        max_length=PROMPT_MAX_LENGTH,
        pattern=_NON_BLANK_PATTERN,
        description=LAYER_DECOMPOSE_PROMPT_DESCRIPTION,
    ),
    optimize_prompt_options: OptimizePromptOptions | None = _OPTIMIZE_PROMPT_OPTIONS_FIELD,
    image: str = Field(
        pattern=_NON_BLANK_PATTERN,
        description=LAYER_DECOMPOSE_IMAGE_DESCRIPTION,
    ),
    layer_decomposition_options: LayerDecompositionOptions | None = Field(
        default=None,
        description=LAYER_DECOMPOSITION_OPTIONS_DESCRIPTION,
    ),
    size: str | None = Field(
        default=None,
        description=SIZE_WITH_AUTO_DESCRIPTION,
    ),
    watermark: bool | None = _WATERMARK_FIELD,
    tools: list[GenerationTool] | None = _TOOLS_FIELD,
    output_format: OutputFormat | None = _OUTPUT_FORMAT_FIELD,
    response_format: ResponseFormat = _RESPONSE_FORMAT_FIELD,
    stream: bool = _STREAM_FIELD,
    request_count: IntegerType = Field(
        default=1,
        ge=REQUEST_COUNT_MIN,
        le=MAX_PARALLEL_REQUEST_COUNT,
        description=REQUEST_COUNT_LAYER_DESCRIPTION,
    ),
    parallelism: NullableIntegerType = _PARALLELISM_FIELD,
    auto_save: bool | None = _AUTO_SAVE_FIELD,
    save_path: str | None = _SAVE_PATH_FIELD,
    custom_name: str | None = _CUSTOM_NAME_FIELD,
    workspace_roots: _ROOTS_DEPENDENCY = None,
    ctx: Context[Any, Any] | None = None,
) -> Annotated[CallToolResult, GenerationStructuredOutput]:
    """图层拆分：将单张图片拆解为 1 张底图与多个带透明通道的 PNG 图层。

    适用：提取可独立编辑的图层素材、规整文字的富文本 OCR 识别、按 bbox 坐标指定拆分元素。示例：「提取图中所有文字为独立透明图层」。
    拆分意图可缺省，由模型自动识别主要元素。
    图层拆分需当前模型支持。
    不适用：编辑或改写图片内容改用 image_to_image。
    """
    return await _run_tool_pipeline(
        LAYER_DECOMPOSE_TOOL_NAME,
        LayerDecomposeInput,
        _pipeline_kwargs(locals()),
        run_layer_decompose,
        config=_config_from_context(ctx),
        ctx=ctx,
        workspace_roots=workspace_roots,
    )


@mcp.tool(
    name=BROWSE_IMAGES_TOOL_NAME,
    title="Seedream 图片浏览",
    annotations=READ_ONLY_TOOL_ANNOTATIONS,
    icons=_tool_icons(BROWSE_IMAGES_TOOL_NAME),
)
async def browse_images(
    # 浏览 directory 不镜像非空 pattern，语义归一点在 BrowseImagesInput.effective_directory。
    directory: str | None = Field(
        default=None,
        max_length=DIRECTORY_MAX_LENGTH,
        description=DIRECTORY_DESCRIPTION,
    ),
    recursive: bool = Field(
        default=BrowseImagesInput.DEFAULT_RECURSIVE,
        description=RECURSIVE_DESCRIPTION,
    ),
    max_depth: IntegerType = Field(
        default=BrowseImagesInput.DEFAULT_MAX_DEPTH,
        ge=MAX_DEPTH_MIN,
        le=MAX_DEPTH_MAX,
        description=MAX_DEPTH_DESCRIPTION,
    ),
    limit: IntegerType = Field(
        default=BrowseImagesInput.DEFAULT_LIMIT,
        ge=LIMIT_MIN,
        le=LIMIT_MAX,
        description=LIMIT_DESCRIPTION,
    ),
    offset: IntegerType = Field(
        default=BrowseImagesInput.DEFAULT_OFFSET,
        ge=OFFSET_MIN,
        le=OFFSET_MAX,
        description=OFFSET_DESCRIPTION,
    ),
    format_filter: (
        list[Annotated[str, Field(max_length=FORMAT_FILTER_ITEM_MAX_LENGTH)]] | None
    ) = Field(
        default=None,
        max_length=FORMAT_FILTER_MAX_ITEMS,
        description=FORMAT_FILTER_DESCRIPTION,
    ),
    show_details: bool = Field(
        default=BrowseImagesInput.DEFAULT_SHOW_DETAILS,
        description=SHOW_DETAILS_DESCRIPTION,
    ),
    workspace_roots: _ROOTS_DEPENDENCY = None,
    ctx: Context[Any, Any] | None = None,
) -> Annotated[CallToolResult, BrowseImagesStructuredOutput]:
    """本地图片浏览：列出读权限（工作区 ∪ 图片目录）内的图片文件。

    适用：在调用生成工具前查看可用的参考图片，或确认已生成图片的保存情况。支持递归、分页、按格式过滤。
    默认浏览图片目录；返回的条目为绝对路径，可直接填入参考图参数。
    """
    return await _run_tool_pipeline(
        BROWSE_IMAGES_TOOL_NAME,
        BrowseImagesInput,
        _pipeline_kwargs(locals()),
        run_browse_images,
        config=None,
        ctx=ctx,
        workspace_roots=workspace_roots,
    )


@mcp.tool(
    name=GET_MODEL_INFO_TOOL_NAME,
    title="Seedream 模型信息",
    annotations=READ_ONLY_TOOL_ANNOTATIONS,
    icons=_tool_icons(GET_MODEL_INFO_TOOL_NAME),
    description=build_model_info_description(),
)
async def get_model_info(
    ctx: Context[Any, Any] | None = None,
) -> Annotated[CallToolResult, GetModelInfoStructuredOutput]:
    """查询当前配置模型的能力快照。

    返回当前模型 ID、别名与能力字段：提示词优化档位、参考图上限、透明通道取值、尺寸档位与像素区间，
    以及图层拆分、图层拆分配置与富文本 OCR、透明背景、透明通道全形态、输出格式、流式输出、联网搜索、组图生成与终端用户标识的支持情况。
    生成工具的模型相关参数是否可用以本工具结果为准。不支持时生成工具会报错并附支持该能力的模型清单。终端用户标识由服务器自动附加，不支持时不附加。
    模型由服务器配置决定，更换模型请告知用户调整服务器配置。
    """
    # 工具描述唯一来源是注册处的 description= 派生文本，显式传入时 SDK 不读 docstring。
    return await run_get_model_info(_config_from_context(ctx))


# ==================== inputSchema 收紧 ====================


def _tighten_flat_tool_schemas() -> None:
    """对全部注册工具的 inputSchema 顶层补 additionalProperties: false，含无参工具。

    签名参数模型默认忽略未知键，拼错的参数名会被静默丢弃；本函数在注册后遍历
    工具注册表集中修补 inputSchema 顶层声明与参数模型两处，使客户端本地校验与
    服务端运行时都拒绝未知键，新注册工具自动覆盖，无需维护名单。于 import 期
    执行，先于任何 tools/list 与 tools/call 生效。依赖 SDK 私有路径
    ``mcp._tool_manager`` 与 ``tool.fn_metadata.arg_model``，先只读探测全部工具，
    任一缺失即记录错误并整体不落地，不抛异常不阻断启动；
    失效由 test_flat_input_schema_forbids_additional_properties 兜底报警。
    SDK 升级 2.x minor 版本时需复核这两个私有路径仍存在，行为由守护测试锁定。
    """
    tool_manager = getattr(mcp, "_tool_manager", None)
    list_tools = getattr(tool_manager, "list_tools", None)
    if tool_manager is None or list_tools is None:
        logger.error(
            "SDK 私有路径 mcp._tool_manager.list_tools 已变更，inputSchema 收紧被跳过，"
            "additionalProperties 契约守护测试将失败，请适配新版 MCP SDK。"
        )
        return
    tools = list_tools()
    if any(
        getattr(getattr(tool, "fn_metadata", None), "arg_model", None) is None for tool in tools
    ):
        logger.error(
            "SDK 私有路径 tool.fn_metadata.arg_model 已变更，inputSchema 收紧被跳过，"
            "additionalProperties 契约守护测试将失败，请适配新版 MCP SDK。"
        )
        return
    for tool in tools:
        tool.parameters["additionalProperties"] = False
        arg_model = tool.fn_metadata.arg_model
        tool.fn_metadata.arg_model = type(
            arg_model.__name__,
            (arg_model,),
            {"model_config": {**arg_model.model_config, "extra": "forbid"}},
        )


_tighten_flat_tool_schemas()


# ==================== 可选字符串字段 JSON 预解析跳过 ====================


def _is_optional_str(annotation: Any) -> bool:
    """判定注解是否为 str | None，剥 Annotated 后比较。"""
    if get_origin(annotation) not in (Union, UnionType):
        return False
    non_none_args = [
        get_args(arg)[0] if get_origin(arg) is Annotated else arg
        for arg in get_args(annotation)
        if arg is not type(None)
    ]
    return non_none_args == [str]


class _OptionalStrSafeFuncMetadata(FuncMetadata):
    """跳过可选字符串字段 JSON 预解析的参数元数据。"""

    def pre_parse_json(self, data: dict[str, Any]) -> dict[str, Any]:
        optional_str_keys: set[str] = set()
        for name, info in self.arg_model.model_fields.items():
            if _is_optional_str(info.annotation):
                optional_str_keys.add(name)
                if info.alias:
                    optional_str_keys.add(info.alias)
        delegated = super().pre_parse_json(
            {key: value for key, value in data.items() if key not in optional_str_keys}
        )
        # 委托结果只含未摘除的键，合并后键序随入参保持。
        return {**data, **delegated}


def _skip_json_pre_parse_for_optional_str() -> None:
    """把全部注册工具的参数元数据置换为跳过可选字符串字段 JSON 预解析的子类。

    SDK pre_parse_json 仅对恰为 str 的注解跳过预解析，
    str | None 字段的 JSON 对象与数组字符串因此被解码后校验失败，字面量 "null" 静默变成 None。
    上游 MCP python-sdk 修复 PR #3056 合并升级后删除。
    """
    tool_manager = getattr(mcp, "_tool_manager", None)
    list_tools = getattr(tool_manager, "list_tools", None)
    if tool_manager is None or list_tools is None:
        logger.error(
            "SDK 私有路径 mcp._tool_manager.list_tools 已变更，"
            "可选字符串字段的 JSON 预解析补偿未落地，对应守护测试将失败，请适配新版 MCP SDK。"
        )
        return
    tools = list_tools()
    if any(not isinstance(getattr(tool, "fn_metadata", None), FuncMetadata) for tool in tools):
        logger.error(
            "SDK 私有路径 tool.fn_metadata 已变更，"
            "可选字符串字段的 JSON 预解析补偿未落地，对应守护测试将失败，请适配新版 MCP SDK。"
        )
        return
    for tool in tools:
        metadata = tool.fn_metadata
        tool.fn_metadata = _OptionalStrSafeFuncMetadata(
            arg_model=metadata.arg_model,
            output_schema=metadata.output_schema,
            output_model=metadata.output_model,
            wrap_output=metadata.wrap_output,
        )


_skip_json_pre_parse_for_optional_str()


# ==================== MCP 资源定义 ====================


# 资源侧 roots 多轮请求的 input_requests 键名：客户端应答后重试，结果经
# ctx.input_responses 以同键取回。
_ROOTS_INPUT_REQUEST_KEY = "roots"


def _workspace_roots_or_empty() -> list[Path]:
    """读取当前生效的工作区根，回退链不可解析时降级空列表并记录日志。

    含 resolve 等同步文件系统调用，调用方须经工作线程执行。
    """
    try:
        return get_workspace_roots()
    except SeedreamConfigError as exc:
        logger.warning("工作区根不可解析，roots 资源返回空列表: {}", exc.message)
        return []


async def _rendered_workspace_roots(verbose: bool, *, fallback: bool = False) -> str:
    """取当前生效工作区根并渲染 JSON 输出。

    roots 元素经 _file_uri_to_path 或 resolve_env_workspace_root 产出，均为已
    resolve 的物理路径，verbose 的 resolved 字段直接复用；fallback 为真时附
    降级标记，向客户端声明本输出为环境回退而非客户端声明的工作区。
    """
    roots = await asyncio.to_thread(_workspace_roots_or_empty)
    payload: dict[str, Any] = {"roots": [root.as_posix() for root in roots]}
    if verbose:
        payload["resolved"] = [str(root) for root in roots]
    if fallback:
        payload["fallback"] = True
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource(
    "seedream://workspace/roots{?verbose}",
    name="workspace_roots",
    title="工作区根目录",
    mime_type="application/json",
)
async def workspace_roots_resource(
    ctx: Context, verbose: bool = False
) -> str | InputRequiredResult:
    """工作区根目录。

    展示当前生效的工作区根：会话声明 MCP Roots 时为其声明值，否则为环境回退根。
    verbose 附各根的 resolve 后物理路径。客户端按原 URI seedream://workspace/roots
    读取仍匹配，query 参数可省略。
    """
    if resource_roots_via_input_required(ctx):
        responses = ctx.input_responses or {}
        if _ROOTS_INPUT_REQUEST_KEY not in responses:
            return InputRequiredResult(
                input_requests={_ROOTS_INPUT_REQUEST_KEY: ListRootsRequest()}
            )
        roots_result = responses.get(_ROOTS_INPUT_REQUEST_KEY)
        if isinstance(roots_result, ListRootsResult):
            async with workspace_roots_scope_from_result(roots_result) as applied_roots:
                return await _rendered_workspace_roots(
                    verbose, fallback=roots_degraded(roots_result, applied_roots)
                )
        # 应答形态不符即丢弃并回退到环境回退根，不重发请求空转到回合上限；边界收窄
        # 属完整性事件，按 error 记录。
        logger.error(
            "roots 多轮应答形态不符（收到 {}），丢弃后回退环境变量边界",
            type(roots_result).__name__,
        )
        return await _rendered_workspace_roots(verbose, fallback=True)
    roots_result = await read_session_roots_result(ctx)
    async with workspace_roots_scope_from_result(roots_result) as applied_roots:
        return await _rendered_workspace_roots(
            verbose, fallback=roots_degraded(roots_result, applied_roots)
        )


@mcp.resource(
    "seedream://server/info",
    name="server_info",
    title="服务器信息",
    mime_type="application/json",
)
async def server_info_resource() -> str:
    """服务器版本与当前生效配置摘要。"""
    config = get_active_config()
    return json.dumps(
        {
            "name": SERVER_NAME,
            "version": SERVER_VERSION,
            "model_id": config.model_id,
            "default_size": config.default_size,
            "auto_save_enabled": config.auto_save_enabled,
        },
        ensure_ascii=False,
        indent=2,
    )


def _models_info_entries() -> list[dict[str, object]]:
    """能力清单投影为资源的线上形状。

    background_forms_by_mode 换出为 transparent 形态白名单的平铺投影键 allowed_background_forms。
    """
    entries: list[dict[str, object]] = []
    for entry in model_payloads():
        payload = dict(entry)
        forms_by_mode = cast("dict[str, list[str]]", payload.pop("background_forms_by_mode"))
        payload["allowed_background_forms"] = forms_by_mode.get("transparent", [])
        entries.append(payload)
    return entries


# models/info 资源的静态载荷缓存：MODEL_ALIASES 与能力表均为进程级静态数据，
# 首次读取时构建 JSON 后缓存，重复 resources/read 不再重复载荷派生与序列化。
_models_info_payload: str | None = None


@mcp.resource(
    "seedream://models/info",
    name="models_info",
    title="模型能力清单",
    mime_type="application/json",
)
async def models_info_resource() -> str:
    """各模型别名与能力声明，供客户端按尺寸档位、工具、流式等选择合适模型。"""
    global _models_info_payload
    if _models_info_payload is None:
        # 载荷派生收敛到 capabilities 的公共 builder，与 Web 模型清单同源。
        # ModelCapabilities 新增字段自动出现在本资源，无需手工同步。
        _models_info_payload = json.dumps(
            {"models": _models_info_entries()}, ensure_ascii=False, indent=2
        )
    return _models_info_payload


# ==================== MCP Agent Skills 资源 ====================

# SKILL.md 载荷缓存：随包分发的静态文件进程内不变，首次读取后缓存。
_skill_manifest_payload: str | None = None


@mcp.resource(
    f"skill://{_SKILL_NAME}/SKILL.md",
    name="skill_manifest",
    title="Seedream 图像生成技能主文件",
    mime_type="text/markdown",
    description=_SKILL_DESCRIPTION,
)
async def skill_manifest_resource() -> str:
    """Agent Skill 主文件，图像生成指南入口，正文即渐进式披露的第二层。"""
    global _skill_manifest_payload
    if _skill_manifest_payload is None:
        _skill_manifest_payload = await asyncio.to_thread(_read_skill_manifest)
    return _skill_manifest_payload


@mcp.resource(
    f"skill://{_SKILL_NAME}/references/{{+path}}",
    name="skill_reference",
    title="Seedream 图像生成技能参考文件",
    mime_type="text/markdown",
    description="Agent Skill 参考文件：多步工作流与故障排查，按需读取。",
)
async def skill_reference_resource(path: str) -> str:
    """读取 skill 目录 references 内的参考文档，渐进式披露第三层。"""
    return await asyncio.to_thread(_read_skill_reference, path)


# ==================== MCP 风格预设 Prompt 定义 ====================


# 风格预设固定前缀，指引模型调用文生图工具并指明 prompt 参数来源。
_STYLE_PROMPT_PREFIX = "请使用 text_to_image 工具生成图片，将以下内容作为 prompt 参数：\n"

# 长度与非空口径和工具参数侧的 prompt 约束一致。
_STYLE_SUBJECT_ANNOTATION = Annotated[
    str,
    Field(
        min_length=PROMPT_MIN_LENGTH,
        max_length=PROMPT_MAX_LENGTH,
        pattern=_NON_BLANK_PATTERN,
        description="生成图片的主题描述",
    ),
]


def _build_style_prompt(subject: str, style_suffix: str) -> str:
    """组装风格预设提示词：固定前缀后接主题与风格描述后缀。"""
    return f"{_STYLE_PROMPT_PREFIX}{subject}，{style_suffix}"


@mcp.prompt(name="seedream_style_anime", title="动漫风格生图", description="动漫风格生图提示词模板")
def style_anime_prompt(
    subject: _STYLE_SUBJECT_ANNOTATION = "一个女孩站在樱花树下",
) -> str:
    """生成日系动漫风格图片的提示词模板，可作为文生图 prompt 使用。"""
    return _build_style_prompt(
        subject, "日系动漫风格，赛璐珞上色，鲜艳饱和的色彩，精细流畅的线条，柔和光影，高细节"
    )


@mcp.prompt(
    name="seedream_style_realistic",
    title="写实摄影风格生图",
    description="写实摄影风格生图提示词模板",
)
def style_realistic_prompt(
    subject: _STYLE_SUBJECT_ANNOTATION = "城市夜景",
) -> str:
    """生成写实摄影风格图片的提示词模板，可作为文生图 prompt 使用。"""
    return _build_style_prompt(subject, "写实摄影风格，高清细节，自然光影，景深效果，专业摄影质感")


@mcp.prompt(
    name="seedream_style_watercolor", title="水彩画风格生图", description="水彩画风格生图提示词模板"
)
def style_watercolor_prompt(
    subject: _STYLE_SUBJECT_ANNOTATION = "山间小屋",
) -> str:
    """生成水彩画风格图片的提示词模板，可作为文生图 prompt 使用。"""
    return _build_style_prompt(subject, "水彩画风格，柔和晕染，通透色彩，手绘质感，留白")


@mcp.prompt(
    name="seedream_style_oil_painting", title="油画风格生图", description="油画风格生图提示词模板"
)
def style_oil_painting_prompt(
    subject: _STYLE_SUBJECT_ANNOTATION = "海边夕阳",
) -> str:
    """生成油画风格图片的提示词模板，可作为文生图 prompt 使用。"""
    return _build_style_prompt(subject, "油画风格，厚重笔触，丰富层次，经典光影，艺术质感")
