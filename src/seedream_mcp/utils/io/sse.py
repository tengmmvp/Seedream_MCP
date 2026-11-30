"""SSE 流式响应解析。

将 Seedream API 的 Server-Sent Events 流式响应增量解析为统一的图片项列表与完成
元信息，供 client 的流式请求路径调用。
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any, NoReturn, cast

from ..core.errors import (
    SeedreamAPIError,
    as_plain,
    detail_error_text,
    error_text,
    normalized_upstream_error_code,
    upstream_message_fragment,
)
from ..core.executors import run_in_cpu_pool, should_offload_size
from .stream import (
    RESPONSE_BODY_LIMIT_HINT,
    StreamDeadlineExceeded,
    StreamSession,
    escalate_partial_status,
)

if TYPE_CHECKING:
    # 注解经 __future__ 字符串化不在运行时求值，httpx 与 Logger 仅类型检查期导入。
    import httpx
    from loguru import Logger


def is_sse_response(response: httpx.Response) -> bool:
    """判断响应是否为 SSE 事件流。

    先剥离 ``;`` 参数与首尾空白再判定 media type，兼容含前导空白的
    `` text/event-stream`` 与带 charset 参数的 ``text/event-stream; charset=utf-8``。

    Args:
        response: httpx 响应对象。

    Returns:
        Content-Type 为 text/event-stream 返回 True，否则返回 False。
    """
    content_type = str(response.headers.get("content-type", ""))
    media_type = content_type.split(";")[0].strip().lower()
    return media_type == "text/event-stream"


def format_sse_success_event(event: dict[str, Any], model_id: str) -> dict[str, Any]:
    """将 SSE 成功事件转换为统一图片项结构。

    Args:
        event: SSE 成功事件的 JSON 对象。
        model_id: 模型标识，事件缺失 model 字段时填充缺省值。

    Returns:
        统一图片项结构的字典。
    """
    return {
        "url": event.get("url"),
        "b64_json": event.get("b64_json"),
        "size": event.get("size"),
        "image_index": event.get("image_index"),
        "model": event.get("model", model_id),
        "created": event.get("created", int(time.time())),
        "type": event.get("type", "image_generation.partial_succeeded"),
    }


def format_sse_failed_event(event: dict[str, Any], model_id: str) -> dict[str, Any]:
    """将 SSE 失败事件转换为统一图片项结构。

    error.message 原样保留，净化由 results 出口的单一净化步骤统一执行——
    此处先净化会使超长消息在出口被二次截断，叠加截断标记。

    Args:
        event: SSE 失败事件的 JSON 对象。
        model_id: 模型标识，事件缺失 model 字段时填充缺省值。

    Returns:
        统一图片项结构的字典。
    """
    raw_error = event.get("error")
    error = raw_error if isinstance(raw_error, dict) else {}
    return {
        "error": {
            "code": error.get("code"),
            "message": error.get("message"),
        },
        "image_index": event.get("image_index"),
        "model": event.get("model", model_id),
        "created": event.get("created", int(time.time())),
        "type": event.get("type", "image_generation.partial_failed"),
    }


def _data_value_bounds(segment: bytes | bytearray, start: int, end: int) -> list[tuple[int, int]]:
    """按 SSE 规范计算段 [start, end) 内全部 data: 字段值的闭开区间。

    每行仅剥离字段名后的首个前导空格，其余空白属于负载本身；json.loads 对 JSON
    负载的前后空白天然容忍，单空格剥离已使 ``data: x`` 与 ``data:x`` 语义一致。
    """
    bounds: list[tuple[int, int]] = []
    line_start = start
    while line_start < end:
        line_end = segment.find(b"\n", line_start, end)
        if line_end < 0:
            line_end = end
        if segment[line_start : line_start + 5] == b"data:":
            value_start = line_start + 5
            if value_start < line_end and segment[value_start] == 0x20:
                value_start += 1
            bounds.append((value_start, line_end))
        line_start = line_end + 1
    return bounds


def _has_lost_data_values(values: list[bytes | bytearray]) -> bool:
    """判断候选 data 负载值中是否含非空且非 [DONE] 哨兵的实际负载。

    空白行、注释行与 ``[DONE]`` 哨兵解析时同样返回 None，但均不构成数据丢失；
    仅当存在非空且非哨兵的负载值时，解析失败才计为丢失事件。
    """
    for value in values:
        stripped = value.strip()
        if stripped and stripped != b"[DONE]":
            return True
    return False


def _parse_sse_segment_payload(
    segment: bytes | bytearray,
) -> tuple[dict[str, Any] | None, str | None, bool]:
    """解析单个事件段，返回事件对象、解析失败原因与丢失负载标记。

    失败原因为 None 表示无 data 负载、[DONE] 哨兵或解析成功；丢失负载标记仅在
    解析失败且存在非空非哨兵的 data 负载时为真，按未 trim 原段的行匹配口径计算。
    负载以区间定位、单份切片直接交给 json.loads，避免 trim、逐行 split 与拼接对
    同一大事件的多次全量拷贝。
    """
    start = 0
    end = len(segment)
    while start < end and segment[start] in b" \t\r\n":
        start += 1
    while end > start and segment[end - 1] in b" \t\r\n":
        end -= 1
    if start >= end:
        return None, None, False

    # 丢失判定对齐未 trim 原段的行匹配：段首缩进的 data: 行仅在 trim 后可见，
    # 其值不计入丢失；trim 停在行首时该行本就可见，仍计入。
    first_value_hidden = (
        start > 0 and segment[start - 1] != 0x0A and segment[start : start + 5] == b"data:"
    )
    data_bounds: list[tuple[int, int]] = []
    try:
        # Seedream SSE 事件将 JSON 负载承载在 data: 字段中；按 SSE 规范多行 data: 以换行拼接为完整负载，event:/id: 字段本接口未使用。
        data_bounds = _data_value_bounds(segment, start, end)
        if not data_bounds:
            return None, None, False
        payload: bytes | bytearray
        if len(data_bounds) == 1:
            value_start, value_end = data_bounds[0]
            payload = segment[value_start:value_end]
        else:
            payload = b"\n".join(segment[a:b] for a, b in data_bounds)
        # [DONE] 为流结束哨兵而非图片事件，直接丢弃。
        if not payload or payload == b"[DONE]":
            return None, None, False
        parsed_payload = json.loads(payload)
        if not isinstance(parsed_payload, dict):
            raise ValueError("SSE 事件数据必须是对象")
        return cast(dict[str, Any], parsed_payload), None, False
    # 深嵌套负载在 json.loads 内抛 RecursionError，它是 RuntimeError 子类而非
    # ValueError，须显式列入才能按解析失败丢弃。
    except (
        json.JSONDecodeError,
        UnicodeDecodeError,
        ValueError,
        IndexError,
        RecursionError,
    ) as exc:
        lost_bounds = data_bounds[1:] if first_value_hidden else data_bounds
        return None, str(exc), _has_lost_data_values([segment[a:b] for a, b in lost_bounds])


def _log_segment_parse_failure(log: Logger, error: str, segment_len: int) -> None:
    """以统一口径记录事件段解析失败告警与段长度 debug 日志。"""
    log.warning("SSE事件解析失败: {}", error)
    log.debug("SSE事件原始段长度: {} bytes", segment_len)


# 处理进度 debug 日志的最小字节间隔：累计接收字节每跨过该值输出一次，记录频次
# 不随网络交付块粒度漂移。
_SSE_PROGRESS_LOG_INTERVAL_BYTES = 16 * 1024 * 1024

# 单条解析产物的内存开销估计：事件 dict 本体、键字符串与内层 dict 等解析产物实测
# 约 350-450 字节，取 448 字节为保守常量。条目上限按「该值 × 条数 ≤ 保留字节上限」
# 从同一上限派生，口径对准解析产物内存：对抗性 64 字节量级的最小合法事件滴流撑满
# 保留字节上限时产物被封在与上限同量级，而非按线路字节推导时放大一个数量级以上。
# 合法满额随能力表派生且单事件常在 KB 以上，远达不到该上限。
_SSE_ITEM_OVERHEAD_BYTES = 448

# 忽略事件的线路字节额度：叠加在保留字节上限上构成接收总量安全阀。
# 忽略事件即渐进帧与未知类型事件，不计保留字节，
# 无此额度时纯渐进帧流只受总时长预算约束。
# 官方流式事件文档未定义渐进帧，额度无请求规模可依，取固定值。
_SSE_IGNORED_BYTES_ALLOWANCE = 1024 * 1024 * 1024


# 条目下限经参数注入：utils.io 不依赖 utils.model，合法满额由调用方自能力表派生。
# 极小保留字节上限的推导值低于合法满额时以其兜底，防误伤合法批次。
def items_limit_for(retained_bytes_limit: int, min_items: int) -> int:
    """从保留字节上限派生解析条目上限，取值不低于注入的条目下限。"""
    return max(retained_bytes_limit // _SSE_ITEM_OVERHEAD_BYTES, min_items)


# CRLF/CR 行尾的单遍归一化模式：一次扫描同时匹配两种行尾，避免两次 replace 全块扫描。
_CR_LINE_ENDING_RE = re.compile(b"\r\n|\r")

# 流首 UTF-8 BOM：部分服务在 SSE 流头部附带 BOM，紧贴首个 data: 行时须剥离。
_UTF8_BOM = b"\xef\xbb\xbf"


def _slice_parse_segment(
    buffer: bytearray, start: int, end: int
) -> tuple[dict[str, Any] | None, str | None, bool]:
    """在 CPU 卸载池线程内切出 buffer[start:end] 事件段并解析、判定丢失负载。

    bytearray 切片是一次 memcpy，单事件上限约 event_truncate_threshold 量级，
    与 json.loads 及丢失判定一并下沉线程，避免在事件循环上叠加阻塞。
    """
    return _parse_sse_segment_payload(buffer[start:end])


class _SSEFrameBuffer:
    """SSE 分帧缓冲：在增量到达的字节流上切分空行分隔的完整事件段。

    集中持有缓冲、消费偏移、续扫提示、悬置 CR、流首 BOM 剥离标记与超限丢弃中的
    逻辑事件标记六个分帧状态；行尾统一归一为换行符以兼容 CRLF/CR，防止上游或
    中间代理改用 CRLF 时事件无法切分致整流丢失。
    """

    def __init__(self) -> None:
        # bytearray 累积流式数据：bytes 拼接为 O(n²) 拷贝，bytearray.extend 均摊 O(1)。
        self._buffer = bytearray()
        # 已消费前缀偏移：用偏移指针替代逐次 del buffer[:n] 的 O(n) 前缀删除，定期
        # 批量回收均摊为 O(1)。
        self._offset = 0
        # b"\n\n" 续扫提示：记录上次未命中时的 buffer 长度，跨块续扫时跳过已确认
        # 无分隔符的前缀。
        self._search_hint = 0
        # 块尾孤立 \r 无法独立判定是 CRLF 前半还是单独 CR 行尾，悬置至与次块首字节
        # 拼接后判定，防止提前归一化拼出假 \n\n 分隔符拆丢多行 data 事件。
        self._pending_cr = False
        # 流首 UTF-8 BOM 剥离标记：块粒度为网络交付，BOM 可能分块到达，判定在
        # 缓冲拼接后跨块进行。
        self._stripped_bom = False
        # 超阈值丢弃中的逻辑事件标记：同一未终结事件分多 chunk 送达时每块都可能触发
        # 尾部截断，仅首个 chunk 计新事件，drain 产出完整段即终结当前丢弃事件。
        self._dropping_event = False

    def extend(self, chunk: bytes) -> int:
        """归一化行尾后追加块到缓冲，返回追加前的原始块长度供进度日志计账。

        悬置 \r 前置拼回本块头部一并归一化，块尾新出现的孤立 \r 撤出继续悬置；
        仅在含 \r 时才分配替换副本，LF-only 常态下退化为一次包含扫描，避免每块
        无条件分配全块临时对象。
        """
        raw_len = len(chunk)
        if self._pending_cr:
            chunk = b"\r" + chunk
            self._pending_cr = False
        if b"\r" in chunk:
            normalized = _CR_LINE_ENDING_RE.sub(b"\n", chunk)
            if chunk.endswith(b"\r"):
                normalized = normalized[:-1]
                self._pending_cr = True
            chunk = normalized
        self._buffer += chunk
        if not self._stripped_bom and len(self._buffer) >= len(_UTF8_BOM):
            # 流首 BOM 紧贴首个 data: 行时会使该行无法匹配字段名，整个首事件丢失；
            # 追加后在缓冲头部判定并剥离；BOM 不含换行，命中剥离时必无已消费前缀。
            self._stripped_bom = True
            if self._buffer.startswith(_UTF8_BOM):
                del self._buffer[: len(_UTF8_BOM)]
                # 剥离使缓冲整体左移，续扫提示同步回退，跨块补全 BOM 时不残留旧起点。
                self._search_hint = max(self._search_hint - len(_UTF8_BOM), 0)
        return raw_len

    def drain(self) -> Iterator[tuple[int, int, bool]]:
        """按序产出缓冲内全部完整事件段的闭开区间与丢弃残余标记，直到无空行分隔符。

        每产出一段即推进消费偏移；调用方中途停止迭代时，状态停留在最后产出的
        段之后，剩余字节保留为未完成尾部。截断只发生在无分隔符的未终结尾部，
        其后继字节延续同一事件，故丢弃进行中到达的首段即该丢弃事件的残余，
        标记 True 交计数侧按逻辑事件守卫；该段到达即终结丢弃事件，其后属新事件。
        """
        while True:
            # 从 max(offset, search_hint - 1) 续扫 b"\n\n"，回退一字节覆盖跨块分隔符
            # 边界，避免单个大事件分多次送达时每块从 offset 重扫，将扫描由平方
            # 复杂度降为线性。
            sep = self._buffer.find(b"\n\n", max(self._offset, self._search_hint - 1))
            if sep == -1:
                self._search_hint = len(self._buffer)
                return
            seg_start = self._offset
            self._offset = sep + 2
            # offset 已推进至旧 search_hint 之后，重置使下次从新 offset 起扫，避免
            # 滞后提示误跳过新区间。
            self._search_hint = 0
            dropped_remainder = self._dropping_event
            self._dropping_event = False
            yield seg_start, sep, dropped_remainder

    async def parse_segment(
        self, start: int, end: int
    ) -> tuple[dict[str, Any] | None, str | None, bool]:
        """切出闭开区间内的事件段并解析、带回失败原因与丢失负载标记，大段下沉 CPU 卸载池。

        stream + b64_json 的多 MB 事件在事件循环上产生 memcpy 与解析阻塞，达到
        卸载阈值即下沉；小段保持同步处理省线程调度开销。解析失败不在段内记日志，
        由调用方按所处流位置记单条告警。
        """
        if should_offload_size(end - start):
            return await run_in_cpu_pool(_slice_parse_segment, self._buffer, start, end)
        return _parse_sse_segment_payload(self._buffer[start:end])

    def recycle(self, threshold: int) -> None:
        """已消费前缀达到 threshold 时批量回收，O(n) 回收均摊到至少 threshold 字节。"""
        if self._offset > 0 and self._offset >= threshold:
            del self._buffer[: self._offset]
            self._offset = 0
            # 内容前移致旧索引失效；剩余部分已由 drain 确认无分隔符，按当前长度刷新。
            self._search_hint = len(self._buffer)

    def truncate_oversized_tail(self, threshold: int) -> tuple[int, bool]:
        """丢弃超过 threshold 的未完成尾部事件，返回 (被丢弃字节数, 是否新逻辑事件的丢弃)。

        同一未终结事件分多 chunk 送达时每块超限都丢弃字节，但仅首个 chunk 开启
        新的丢弃事件，截断计数按逻辑事件而非 chunk 粒度；未超限返回 (0, False)。
        """
        live_len = len(self._buffer) - self._offset
        if live_len <= threshold:
            return 0, False
        del self._buffer[self._offset :]
        # buffer 缩短至已消费前缀，刷新为当前长度；下次从 max(offset, len-1) 即
        # offset 起扫。
        self._search_hint = len(self._buffer)
        if self._dropping_event:
            return live_len, False
        self._dropping_event = True
        return live_len, True

    @property
    def dropping_event(self) -> bool:
        """超限丢弃中的逻辑事件尚未终结：流末尾残留与之同事件，不重复计数。"""
        return self._dropping_event

    def close_pending_cr(self) -> None:
        """流结束时悬置的孤立 CR 字节补作换行行尾，保持行尾归一语义。"""
        if self._pending_cr:
            self._buffer += b"\n"
            self._pending_cr = False

    async def parse_tail(self, log: Logger) -> tuple[dict[str, Any] | None, bool, int]:
        """切出未消费尾部并解析、判定丢失与返回尾部字节长度，达阈值卸载 CPU 卸载池。"""
        if should_offload_size(len(self._buffer) - self._offset):
            return await run_in_cpu_pool(_slice_parse_tail, self._buffer, self._offset, log)
        return _parse_tail_with_lost_flag(self._buffer[self._offset :], log)


class _SSECollector:
    """SSE 保留内容累计器：维护保留事件字节数、条目列表、条目上限与完成标记。

    条目上限按单条解析产物的内存开销估计从保留字节上限派生，
    防大量小事件在字节未超限时放大解析产物内存。
    条目数或接收总量超限后终止读取，流末尾残留段不再解析。
    """

    def __init__(self, retained_bytes_limit: int, min_items: int) -> None:
        self.items: list[dict[str, Any]] = []
        self.retained_bytes = 0
        self.max_items = items_limit_for(retained_bytes_limit, min_items)
        self.capped = False
        # completed 已到：接收总量安全阀对完成后的数据不触发。
        self.completed = False

    def reached_cap(self) -> bool:
        """条目数超过允许的最大条目数，调用方应终止解析。

        第 max_items 条本身合法：等于上限不触发，合法满额批次的尾部完成事件
        仍可解析，条目下限取合法满额即足；判定在条目入列之后，触发时首个
        超额条目已在列表中。
        """
        return len(self.items) > self.max_items


async def _close_stream_response(response: httpx.Response) -> None:
    """尽力关闭流式响应，停止继续从上游读取。

    仅持有 aclose 的 httpx 响应需要显式关闭；伪响应对象（测试替身）无此方法则跳过。
    关闭失败不掩盖待抛出的超限错误。
    """
    aclose = getattr(response, "aclose", None)
    if aclose is None:
        return
    try:
        await aclose()
    except Exception:
        pass


async def _terminate_sse_stream_on_deadline(
    response: httpx.Response,
    items: list[dict[str, Any]],
    log: Logger,
) -> None:
    """截止时间到达时关闭响应终止读取：已收完整事件是确定性产出、保留为部分结果，零产出抛超时并入重试。"""
    if items:
        log.warning(
            "SSE 响应流超过总时长预算，保留已收 {} 条结果提前终止",
            len(items),
        )
        await _close_stream_response(response)
        return
    log.warning("SSE 响应流超过总时长预算，终止解析")
    await _close_stream_response(response)
    raise asyncio.TimeoutError("SSE 响应流读取超过总时长预算")


async def _terminate_sse_stream_on_retained_bytes_limit(
    response: httpx.Response,
    collector: _SSECollector,
    *,
    retained_bytes_limit: int,
    log: Logger,
) -> NoReturn:
    """保留事件字节超过上限时关闭响应并抛无状态码的 SeedreamAPIError，已收集条目随之丢弃。"""
    log.warning(
        "SSE 响应流保留事件字节超限: 已累计 {} 字节，上限 {} 字节",
        collector.retained_bytes,
        retained_bytes_limit,
    )
    await _close_stream_response(response)
    raise SeedreamAPIError(
        error_text(
            "SSE 响应流保留事件字节超限: 已累计 {retained} 字节，超过上限 {limit} 字节{hint}",
            retained=as_plain(collector.retained_bytes),
            limit=as_plain(retained_bytes_limit),
            hint=as_plain(RESPONSE_BODY_LIMIT_HINT),
        )
    )


async def _terminate_sse_stream_on_wire_bytes_limit(
    response: httpx.Response,
    collector: _SSECollector,
    *,
    received_bytes: int,
    wire_bytes_limit: int,
    log: Logger,
) -> None:
    """接收总量超过安全阀时关闭响应终止读取：零产出抛无状态码的 SeedreamAPIError 不重试，已有产出保留为部分结果。"""
    log.warning(
        "SSE 响应流接收字节超限: 已接收 {} 字节，上限 {} 字节",
        received_bytes,
        wire_bytes_limit,
    )
    await _close_stream_response(response)
    if collector.items:
        return
    raise SeedreamAPIError(
        error_text(
            "SSE 响应流接收字节超限: 已接收 {received} 字节，超过上限 {limit} 字节",
            received=as_plain(received_bytes),
            limit=as_plain(wire_bytes_limit),
        )
    )


def _classify_sse_event(
    event: dict[str, Any],
    model_id: str,
    collector: _SSECollector,
    log: Logger,
    segment_len: int,
) -> tuple[bool, dict[str, Any] | None, list[dict[str, Any]] | None]:
    """分类单个 SSE 事件并累计保留字节：产出图片项或完成元信息，请求级错误抛 SeedreamAPIError。

    主循环与流末尾残留处理共用此函数，避免事件分支逻辑重复。
    产出图片项、完成元信息或请求级错误的事件为保留事件，段长计入保留字节。
    渐进帧与未知类型事件丢弃且字节不计。
    未知类型事件记录携带事件 type 与事件段字节规模的 debug 日志，
    便于排查上游新增事件形态。

    Args:
        event: 已解析的 SSE 事件对象。
        model_id: 模型标识，用于图片项缺省值。
        collector: 保留内容累计器，成功与失败事件直接追加至其条目列表，完成事件置位其完成标记。
        log: loguru logger 实例。
        segment_len: 事件段字节规模，保留事件计入保留字节，忽略事件仅用于排查日志。

    Returns:
        (completed, usage, tools) — completed 为 True 时 usage/tools 有效。

    Raises:
        SeedreamAPIError: 事件为请求级错误且尚无任何产出条目时抛出，status_code
            固定为 400。已有产出条目时保留部分结果，不抛出。
    """
    event_type = event.get("type")
    # 请求级错误事件：无 type 且顶层含 error 键。本质为 4xx，标记 status_code=400 使上层判定不可重试。
    if event_type is None and isinstance(event.get("error"), dict):
        err = event["error"]
        if collector.items:
            # 已有产出时保留已计费的部分结果，与非流式部分成功口径一致；错误经
            # format_sse_failed_event 构造失败项，不覆盖先到的 usage 与 status。
            collector.retained_bytes += segment_len
            collector.items.append(format_sse_failed_event({"error": err}, model_id))
            return False, None, None
        message_fragment = upstream_message_fragment(err.get("message"))
        raise SeedreamAPIError(
            # 错误码收窄与 message 缺失判定及截断归一，流式与非流式对同一上游载荷的诊断同口径。
            # 上游片段经 detail 参数进入结构化载荷，与 handle_api_error 同分类。
            message=(
                detail_error_text(message_fragment)
                if message_fragment is not None
                else "流式请求失败"
            ),
            status_code=400,
            error_code=normalized_upstream_error_code(err.get("code")),
        )
    if event_type == "image_generation.partial_succeeded":
        collector.retained_bytes += segment_len
        collector.items.append(format_sse_success_event(event, model_id))
    elif event_type == "image_generation.partial_failed":
        collector.retained_bytes += segment_len
        collector.items.append(format_sse_failed_event(event, model_id))
    elif event_type == "image_generation.completed":
        collector.retained_bytes += segment_len
        collector.completed = True
        return True, event.get("usage", {}) or {}, event.get("tools")
    elif event_type == "image_generation.partial_image":
        # 渐进帧事件：中间帧不产出结果项，最终图仍由后续事件给出。
        log.debug("忽略 SSE 渐进帧事件: 段长 {} 字节", segment_len)
    else:
        log.debug(
            "忽略未知类型的 SSE 事件: type={!r}, 段长 {} 字节",
            event_type,
            segment_len,
        )
    return False, None, None


async def _drain_sse_complete_events(
    frames: _SSEFrameBuffer,
    collector: _SSECollector,
    *,
    model_id: str,
    log: Logger,
    apply_completed: Callable[[bool, Any, list[dict[str, Any]] | None], None],
) -> int:
    """事件解析阶段：抽干缓冲内完整事件段并分类处理，条目超限即停，返回丢失 data 负载的事件数。"""
    # 先抽干所有完整事件，避免后续缓冲截断时丢失已就绪事件；条目超限即时停止
    # 解析本 chunk 剩余事件，上限以事件为粒度精确生效，关闭响应与截断计数由
    # 下方超限块统一承担。
    lost_events = 0
    for seg_start, seg_end, dropped_remainder in frames.drain():
        event, error, lost_payload = await frames.parse_segment(seg_start, seg_end)
        if event is None:
            segment_len = seg_end - seg_start
            # 丢弃事件的残余段与截断计数同属一个逻辑事件，不计丢失，仅记解析失败
            # 告警，与流末尾残留的 dropping_event 守卫同口径。
            if lost_payload and not dropped_remainder:
                # 单条告警合并失败原因与丢弃字节数，与流末尾残留同口径计数，缺图对调用方可见。
                log.warning(
                    "流中段事件解析失败且携带数据负载，丢弃 {} 字节: {}",
                    segment_len,
                    error,
                )
                lost_events += 1
            elif error is not None:
                _log_segment_parse_failure(log, error, segment_len)
            continue
        apply_completed(*_classify_sse_event(event, model_id, collector, log, seg_end - seg_start))
        if collector.reached_cap():
            break
    return lost_events


async def _consume_sse_chunks(
    response: httpx.Response,
    *,
    model_id: str,
    buffer_max_size: int,
    event_truncate_threshold: int,
    retained_bytes_limit: int,
    log: Logger,
    deadline: float | None,
    frames: _SSEFrameBuffer,
    collector: _SSECollector,
    apply_completed: Callable[[bool, Any, list[dict[str, Any]] | None], None],
) -> tuple[int, bool]:
    """分帧消费阶段：逐块读取响应流，执行事件解析与接收总量、保留字节、条目、单事件上限截断。

    Returns:
        (超限或解析失败丢弃的事件数, 是否因总时长预算超限提前终止)。
    """
    # 接收字节驱动进度日志与接收总量安全阀，保留字节上限只计 collector.retained_bytes。
    processed_bytes = 0
    wire_bytes_limit = retained_bytes_limit + _SSE_IGNORED_BYTES_ALLOWANCE
    last_progress_log_bytes = 0
    # 超限或解析失败丢弃的 SSE 事件计数，用于区分「图片部分失败」与「事件被丢弃」。
    truncated_events = 0
    deadline_exceeded = False

    # aiter_bytes 必须按网络交付的原始块产出：显式 chunk_size 会按该值重新分块，
    # 凑不满一块的字节被扣留到 EOF，小流量 SSE 流因此失去增量性，且 deadline 分支
    # 看不到滞留字节内的已交付事件而误判零产出并重试已计费的生成请求。分帧缓冲
    # 本就处理任意块边界，内存由保留字节上限、条目上限与单事件阈值约束。
    async with StreamSession(response.aiter_bytes()) as session:
        while True:
            try:
                chunk = await session.next_data_chunk(deadline)
            except StreamDeadlineExceeded:
                await _terminate_sse_stream_on_deadline(response, collector.items, log)
                deadline_exceeded = True
                break
            if chunk is None:
                break

            processed_bytes += frames.extend(chunk)
            if processed_bytes - last_progress_log_bytes >= _SSE_PROGRESS_LOG_INTERVAL_BYTES:
                last_progress_log_bytes = processed_bytes
                log.debug("已处理 {} 字节数据", processed_bytes)

            truncated_events += await _drain_sse_complete_events(
                frames, collector, model_id=model_id, log=log, apply_completed=apply_completed
            )

            # 保留事件字节超限即终止解析并关闭响应：保留内容全量驻留内存，须封顶。
            if collector.retained_bytes > retained_bytes_limit:
                await _terminate_sse_stream_on_retained_bytes_limit(
                    response, collector, retained_bytes_limit=retained_bytes_limit, log=log
                )

            # 接收总量超过安全阀即终止解析，completed 已到则结果完整不触发。
            if processed_bytes > wire_bytes_limit and not collector.completed:
                await _terminate_sse_stream_on_wire_bytes_limit(
                    response,
                    collector,
                    received_bytes=processed_bytes,
                    wire_bytes_limit=wire_bytes_limit,
                    log=log,
                )
                truncated_events += 1
                collector.capped = True
                break

            # 条目数超限：与单事件截断同口径终止解析并计数标记 partial，关闭响应停止读取。
            if collector.reached_cap():
                log.warning(
                    "SSE 事件条目数超过上限 {}: 已累计 {} 条，终止解析",
                    collector.max_items,
                    len(collector.items),
                )
                await _close_stream_response(response)
                truncated_events += 1
                collector.capped = True
                break

            # 周期性回收已消费前缀；阈值取 buffer_max_size，使每次 O(n) 回收均摊到至少
            # buffer_max_size 字节。
            frames.recycle(buffer_max_size)

            # drain 已抽干全部完整事件，未消费尾部必为单个未完成事件；超阈值丢弃该
            # 尾部以免内存无限增长，已处理事件不会跨界错位，计数与告警按逻辑事件
            # 而非 chunk（首块计新事件的口径见 _dropping_event 定义）。
            dropped_bytes, new_dropped_event = frames.truncate_oversized_tail(
                event_truncate_threshold
            )
            if new_dropped_event:
                log.warning(
                    "单个 SSE 事件超过截断阈值 ({} > {})，丢弃该不完整事件",
                    dropped_bytes,
                    event_truncate_threshold,
                )
                truncated_events += 1

    return truncated_events, deadline_exceeded


def _parse_tail_with_lost_flag(
    tail: bytes | bytearray, log: Logger
) -> tuple[dict[str, Any] | None, bool, int]:
    """解析流末尾残留段、判定 data 负载是否丢失并返回尾部字节长度。

    残留段可解析为完整事件时短路，不再做丢失负载扫描；长度由切出的尾部本体
    推导，调用方与解析共用同一份字节；失败日志的长度与流中段同口径取未裁剪
    的原段长度。
    """
    event, error, lost_payload = _parse_sse_segment_payload(tail)
    if error is not None:
        _log_segment_parse_failure(log, error, len(tail))
    return event, lost_payload, len(tail)


def _slice_parse_tail(
    buffer: bytearray, start: int, log: Logger
) -> tuple[dict[str, Any] | None, bool, int]:
    """在 CPU 卸载池线程内切出未消费尾部并解析、判定丢失与返回长度。

    尾部切片是一次整段 memcpy，量级可达单事件截断阈值，与解析、丢失判定一并
    下沉线程，与 drain 路径的大事件卸载同口径。
    """
    return _parse_tail_with_lost_flag(buffer[start:], log)


async def _resolve_sse_trailing_segment(
    frames: _SSEFrameBuffer,
    collector: _SSECollector,
    *,
    model_id: str,
    log: Logger,
    apply_completed: Callable[[bool, Any, list[dict[str, Any]] | None], None],
) -> int:
    """流末尾残留处理阶段：解析残留事件，数据负载丢失时计入截断计数。

    尾部只切出一份副本，解析与丢失判定共用同一字节；尾部可接近单事件截断阈值
    量级，多轮全量拷贝会叠加瞬时内存峰值。
    """
    frames.close_pending_cr()
    trailing_event, lost_payload, trailing_len = await frames.parse_tail(log)
    if trailing_event is not None:
        apply_completed(
            *_classify_sse_event(trailing_event, model_id, collector, log, trailing_len)
        )
        return 0
    if trailing_len > 0 and lost_payload:
        # 残留段属超阈值丢弃中的同一逻辑事件时已计数，不重复计；否则与超阈值丢弃
        # 事件同口径计数，使 status 标记 partial。
        if frames.dropping_event:
            return 0
        log.warning("流末尾不完整事件解析失败，丢弃 {} 字节", trailing_len)
        return 1
    return 0


def _finalize_sse_status(
    status: str | None,
    items: list[dict[str, Any]],
    truncated_events: int,
    deadline_exceeded: bool = False,
) -> str | None:
    """状态汇总阶段：按部分失败与事件截断把完成状态收敛为 partial。"""
    status = escalate_partial_status(status, items)

    # 单个事件超限被丢弃或超时提前终止时结果不完整，标记 partial 通知调用方。
    if (truncated_events > 0 or deadline_exceeded) and status in (None, "completed"):
        status = "partial"
    return status


async def parse_sse_response(
    response: httpx.Response,
    *,
    model_id: str,
    buffer_max_size: int,
    event_truncate_threshold: int,
    retained_bytes_limit: int,
    min_items: int,
    log: Logger,
    deadline: float | None = None,
) -> dict[str, Any]:
    """增量解析 SSE 响应为统一的图片项列表与完成元信息。

    Args:
        response: httpx 流式响应对象，按网络交付的原始块读取。
        model_id: 模型标识，用于填充图片项 model 字段的缺省值。
        buffer_max_size: 已消费前缀的回收阈值，buffer 偏移达到此值时批量回收前缀以
            控制常驻内存。
        event_truncate_threshold: 单个未完成 SSE 事件的截断阈值，仅作防异常流无限
            增长撑爆内存的安全阀。须大于单张合法图片 base64 负载上限，避免大图事件
            被误截断而永久丢失。与 buffer_max_size 解耦，前者管单事件体积上限，
            后者管前缀回收频率。
        retained_bytes_limit: 保留事件的累计字节上限，超限时终止解析并关闭响应。
            产出图片项、完成元信息或请求级错误的事件段计入，渐进帧与未知类型事件不计。
            单事件阈值拦不住大量小事件滴流的超限流。解析产物条目数另按该上限除以
            单条解析产物的内存开销估计派生独立硬上限，防止产物内存放大。
        min_items: 条目数下限兜底，取单请求合法满额产图数（随能力表派生），
            极小保留字节上限的推导上限不得误伤合法满额批次。
        log: loguru logger 实例，用于记录进度与告警。
        deadline: 解析全程的 time.monotonic 截止时间，None 表示不施加。
            读取超时按单次读操作计时，持续滴流时永不触发，截止时间封顶每次等块，
            到点经等块超时路径终止解析，持续就绪的流等块从不挂起，另经周期性
            墙钟复查终止。同批已入队的块经打捞交付、不因取消丢弃。超时时关闭
            响应：尚无已解析条目则抛 asyncio.TimeoutError 交由 client 并入超时
            重试，已有条目则保留部分结果返回。

    Returns:
        恒含 success/data/usage/status/tools/truncated_events/deadline_exceeded
        七键的统一结果字典。truncated_events=0、deadline_exceeded=False 为干净流
        编码，事件被丢弃或超时提前终止时 status 收敛为 partial。

    Raises:
        SeedreamAPIError: 保留事件累计字节超过 retained_bytes_limit，
            或上游返回请求级错误事件且尚无条目。
            completed 到达前接收总量超过 retained_bytes_limit 加 _SSE_IGNORED_BYTES_ALLOWANCE
            且尚无条目时同样抛出。
        asyncio.TimeoutError: 提供 deadline 且超过截止时间时流中尚无已解析条目。
    """
    usage: dict[str, Any] = {}
    status: str | None = None
    tools: list[dict[str, Any]] | None = None

    def apply_completed(
        completed: bool,
        evt_usage: Any,
        evt_tools: list[dict[str, Any]] | None,
    ) -> None:
        """记录完成事件的元信息。

        上游 completed 事件的 usage 为字符串或数字等异形时收敛为空 dict，
        与非流式 client._build_api_result 的守卫同口径，保证结果结构 usage 恒为 dict。
        """
        nonlocal usage, status, tools
        if completed:
            if isinstance(evt_usage, dict):
                usage = evt_usage
            else:
                log.debug(
                    "SSE completed 事件 usage 非 dict（{}），已收敛为空 dict",
                    type(evt_usage).__name__,
                )
                usage = {}
            status = "completed"
            tools = evt_tools

    frames = _SSEFrameBuffer()
    collector = _SSECollector(retained_bytes_limit, min_items)

    truncated_events, deadline_exceeded = await _consume_sse_chunks(
        response,
        model_id=model_id,
        buffer_max_size=buffer_max_size,
        event_truncate_threshold=event_truncate_threshold,
        retained_bytes_limit=retained_bytes_limit,
        log=log,
        deadline=deadline,
        frames=frames,
        collector=collector,
        apply_completed=apply_completed,
    )

    # 条目数或接收总量超限时流已被终止，残留段不再解析。
    if not collector.capped:
        truncated_events += await _resolve_sse_trailing_segment(
            frames,
            collector,
            model_id=model_id,
            log=log,
            apply_completed=apply_completed,
        )
        if collector.retained_bytes > retained_bytes_limit:
            await _terminate_sse_stream_on_retained_bytes_limit(
                response, collector, retained_bytes_limit=retained_bytes_limit, log=log
            )

    # completed 已到即结果完整，超时仅终止了尾部连接保持，不标记部分结果。
    if deadline_exceeded and status == "completed":
        deadline_exceeded = False
    status = _finalize_sse_status(status, collector.items, truncated_events, deadline_exceeded)

    return {
        "success": True,
        "data": collector.items,
        "usage": usage,
        "status": status,
        "tools": tools,
        "truncated_events": truncated_events,
        "deadline_exceeded": deadline_exceeded,
    }
