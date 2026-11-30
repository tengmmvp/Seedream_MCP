"""SSE 流式解析的缓冲区上限保护与事件聚合测试，含关池窗口的大事件解析取消归因。"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest

import seedream_mcp.utils.io.sse as sse_parser_module
import seedream_mcp.utils.io.stream as stream_module
from seedream_mcp.utils.core.errors import SeedreamAPIError
from seedream_mcp.utils.core.executors import (
    CPU_OFFLOAD_SIZE_THRESHOLD,
    CpuOffloadPoolClosedError,
    shutdown_cpu_offload_executor,
)
from seedream_mcp.utils.io.sse import (
    _parse_sse_segment_payload,
    is_sse_response,
    items_limit_for,
    parse_sse_response,
)
from seedream_mcp.utils.model.capabilities import max_per_request_image_count

from _lib.client_fakes import _FakeLog, _FakeSSEResponse, _parse_sse, _partial_image_event
from _lib.cpu_offload_spy import CpuOffloadSpy, saturate_cpu_offload_pool
from _lib.stream_fakes import _ReadyChunks

if TYPE_CHECKING:
    from loguru import Logger


class _CapturingLog(_FakeLog):
    """捕获 debug 与 warning 调用参数的日志替身，供进度与事件丢弃日志断言使用。"""

    def __init__(self) -> None:
        self.debug_calls: list[tuple[object, ...]] = []
        self.warning_calls: list[tuple[object, ...]] = []

    def debug(self, *a: Any, **k: Any) -> None:
        self.debug_calls.append(a)

    def warning(self, *a: Any, **k: Any) -> None:
        self.warning_calls.append(a)


def _sse_response(chunks: list[bytes]) -> httpx.Response:
    """构造伪流式响应，以 httpx.Response 类型供解析器调用。"""
    return cast(httpx.Response, _FakeSSEResponse(chunks))


def _log() -> Logger:
    """构造吞日志替身，以 Logger 类型供解析器调用。"""
    return cast("Logger", _FakeLog())


async def test_parse_sse_response_collects_events_and_completed() -> None:
    """完整流解析出 data 事件、completed 状态与 usage。"""
    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(chunks)
    assert result["success"] is True
    assert len(result["data"]) == 1
    assert result["data"][0]["url"] == "http://x/1.png"
    assert result["status"] == "completed"
    assert result["usage"]["generated_images"] == 1


async def test_parse_sse_response_preserves_complete_events_before_truncation() -> None:
    """缓冲区超限截断不完整尾部时，已就绪的完整事件不得丢失。"""
    complete = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
    oversized_tail = b"y" * 2000  # 不完整尾部，超过 event_truncate_threshold。
    result = await _parse_sse(
        [complete + oversized_tail],
        buffer_max_size=512,
        event_truncate_threshold=512,
    )
    assert len(result["data"]) == 1
    assert result["data"][0]["url"] == "http://x/1.png"
    # 截断导致数据丢失时 status 标记为 partial，通知调用方结果不完整。
    assert result["status"] == "partial"


async def test_parse_sse_response_raises_on_request_level_error() -> None:
    """零产出时请求级错误事件抛 SeedreamAPIError，携带上游 message。"""
    chunks = [b'data: {"error":{"message":"bad request","code":"x"}}\n\n']
    with pytest.raises(SeedreamAPIError, match="bad request"):
        await _parse_sse(chunks)


async def test_parse_sse_request_level_error_keeps_collected_items() -> None:
    """已有产出后到达的请求级错误保留部分结果，与非流式部分成功口径一致。"""
    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        b'data: {"error":{"message":"late failure","code":"x"}}\n\n',
    ]
    result = await _parse_sse(chunks)
    urls = [item["url"] for item in result["data"] if "url" in item]
    assert urls == ["http://x/1.png"]
    assert any("error" in item for item in result["data"])
    assert result["status"] == "partial"


async def test_parse_sse_request_level_error_code_narrowed_to_string() -> None:
    """请求级错误事件的 code 仅非空字符串被保留，数字与空串均置 None。

    与 errors.handle_api_error 的收窄口径一致。
    """
    for code_json, expected in [
        (b'"code":40012', None),
        (b'"code":""', None),
        (b'"code":"InvalidParameter"', "InvalidParameter"),
    ]:
        chunks = [b'data: {"error":{"message":"bad request",' + code_json + b"}}\n\n"]
        with pytest.raises(SeedreamAPIError, match="bad request") as exc_info:
            await _parse_sse(chunks)
        assert exc_info.value.error_code == expected


async def test_parse_sse_request_level_error_message_truncated_to_8kb() -> None:
    """请求级错误事件的超长 message 拼入异常前经 8KB 截断，与 handle_api_error 同口径。"""
    long_message = "x" * 20000
    chunks = [b'data: {"error":{"message":"' + long_message.encode() + b'","code":"e"}}\n\n']
    with pytest.raises(SeedreamAPIError) as exc_info:
        await _parse_sse(
            chunks,
            buffer_max_size=64 * 1024,
            event_truncate_threshold=64 * 1024,
            retained_bytes_limit=256 * 1024,
        )
    message = exc_info.value.message
    assert message.startswith("<truncated:20000 chars>")
    # 截断后总长为标注前缀 + 8KB 片段 + 省略号，远小于原始 20000 字符。
    assert len(message) < 8 * 1024 + 100


@pytest.mark.parametrize(
    ("message_literal", "expected_fragment"),
    [
        (b"0", "0"),
        (b"false", "False"),
        (b"[]", "[]"),
        (b"{}", "{}"),
    ],
)
async def test_parse_sse_request_level_error_falsy_message_kept(
    message_literal: bytes, expected_fragment: str
) -> None:
    """None 与空串外的 falsy message 归一化后携带，缺失判定与 handle_api_error 同口径。"""
    chunks = [b'data: {"error":{"message":' + message_literal + b',"code":"x"}}\n\n']
    with pytest.raises(SeedreamAPIError) as exc_info:
        await _parse_sse(chunks)
    assert expected_fragment in str(exc_info.value)
    assert "流式请求失败" not in str(exc_info.value)


@pytest.mark.parametrize("message_literal", [b'""', b"null"])
async def test_parse_sse_request_level_error_missing_message_falls_back(
    message_literal: bytes,
) -> None:
    """message 为 None、空串或纯空白串时回退占位文案。"""
    chunks = [b'data: {"error":{"message":' + message_literal + b',"code":"x"}}\n\n']
    with pytest.raises(SeedreamAPIError, match="流式请求失败"):
        await _parse_sse(chunks)


async def test_parse_sse_response_logs_unknown_event_type_with_segment_size() -> None:
    """未知类型事件被丢弃并记录 debug 日志，携带事件 type 与段字节规模。"""
    log = _CapturingLog()
    unknown = b'data: {"type":"image_generation.unknown_future","payload":"x"}\n\n'
    chunks = [unknown, b'data: {"type":"image_generation.completed","usage":{}}\n\n']
    result = await _parse_sse(chunks, log=cast("Logger", log))
    assert result["data"] == []
    assert result["status"] == "completed"
    unknown_logs = [
        call for call in log.debug_calls if "image_generation.unknown_future" in str(call)
    ]
    assert unknown_logs, "未知类型事件须记录 debug 日志"
    # 日志参数含事件段字节规模；段长不含事件分隔符 \n\n。
    assert str(len(unknown) - 2) in str(unknown_logs[0])


async def test_parse_sse_response_progress_log_by_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """进度日志按字节增量阈值记录，不依赖 processed_bytes 恰好命中整 MB 取模。"""
    monkeypatch.setattr(sse_parser_module, "_SSE_PROGRESS_LOG_INTERVAL_BYTES", 100)
    log = _CapturingLog()
    # 无事件分隔符的不完整流仅累计字节，驱动进度分支。
    chunk = b"z" * 60
    await _parse_sse([chunk, chunk, chunk, chunk], log=cast("Logger", log))
    progress_logs = [call for call in log.debug_calls if "已处理" in str(call)]
    # 240 字节按 100 字节间隔至少记录两次；取模判定下 240 % 1MB 永不为 0。
    assert len(progress_logs) >= 2


def test_parse_sse_segment_payload_joins_multiline_data_into_single_json() -> None:
    """SSE 单事件跨多行 data: 时以 \\n 拼接为完整 JSON，客户端拆行发送仍可还原。"""
    segment = (
        b'data: {"type": "image_generation.completed",\n' b'data: "usage": {"generated_images": 2}}'
    )
    event, _error, _lost = _parse_sse_segment_payload(segment)
    assert event is not None
    assert event["type"] == "image_generation.completed"
    assert event["usage"]["generated_images"] == 2


def test_parse_sse_segment_payload_strips_single_leading_space_only() -> None:
    """data: 字段仅剥离首个前导空格，多余空白属负载并使 [DONE] 哨兵失配。"""
    completed = b'{"type":"image_generation.completed","usage":{}}'
    expected = {"type": "image_generation.completed", "usage": {}}
    for segment in (
        b"data:" + completed,
        b"data: " + completed,
        b"data:  " + completed,
        b"data: " + completed + b"  ",
    ):
        event, _error, _lost = _parse_sse_segment_payload(segment)
        assert event == expected, f"形态 {segment!r} 应解析出完整完成事件"

    # 第二个前导空格保留在负载中，哨兵失配并按解析失败处理。
    event, error, lost = _parse_sse_segment_payload(b"data:  [DONE]")
    assert event is None and error is not None, "第二个前导空格须保留，哨兵不得匹配"
    assert lost is False


def test_parse_sse_segment_payload_done_marker_without_space_still_recognized() -> None:
    """data:[DONE] 无空格形态同样识别为流结束哨兵，不进入 JSON 解析。"""
    assert _parse_sse_segment_payload(b"data: [DONE]") == (None, None, False)
    assert _parse_sse_segment_payload(b"data:[DONE]") == (None, None, False)


def test_parse_sse_segment_payload_skips_non_data_lines() -> None:
    """event: / id: 等非 data 行被忽略，仅合并 data 行。"""
    segment = b"event: image_generation.completed\n" b'data: {"type":"image_generation.completed"}'
    event, _error, _lost = _parse_sse_segment_payload(segment)
    assert event is not None
    assert event["type"] == "image_generation.completed"


def test_parse_sse_segment_payload_deeply_nested_payload_dropped_without_raising() -> None:
    """约 100KB 纯嵌套括号负载在 json.loads 内抛 RecursionError，按解析失败丢弃。

    RecursionError 是 RuntimeError 子类而非 ValueError，未显式列入 except 元组时
    会作为未分类异常逃出解析器，使流式请求整体失败且重试同样命中。
    """
    segment = b"data: " + b"[" * 50000 + b"]" * 50000
    event, _error, _lost = _parse_sse_segment_payload(segment)
    assert event is None


def test_parse_sse_segment_payload_indented_leading_data_line_not_lost() -> None:
    """段首缩进的 data: 行仅在 trim 后参与解析，按未 trim 行匹配口径不构成丢失负载。

    trim 停在行首时该行在原段本就可见，仍计丢失。
    """
    hidden = [
        b"  data: broken",
        b"\t data: broken",
        b"\n  data: broken",
        b"\rdata: broken",
        b" \n  data: broken",
    ]
    for segment in hidden:
        event, error, lost = _parse_sse_segment_payload(segment)
        assert event is None and error is not None, f"形态 {segment!r} 应解析失败"
        assert lost is False, f"形态 {segment!r} 段首缩进行不构成可见丢失负载"

    visible = [
        b"data: broken",
        b"\ndata: broken",
        b" \ndata: broken",
        b"\r\ndata: broken",
        b"  data: broken\ndata: broken2",
    ]
    for segment in visible:
        event, error, lost = _parse_sse_segment_payload(segment)
        assert event is None and error is not None, f"形态 {segment!r} 应解析失败"
        assert lost is True, f"形态 {segment!r} 含可见非哨兵负载须计丢失"


async def test_parse_sse_response_classifies_partial_failed_event() -> None:
    """partial_failed 事件归入 data 项并标记 status=partial。"""
    chunks = [
        b'data: {"type":"image_generation.partial_failed",'
        b'"error":{"code":"content_filter","message":"blocked"}}\n\n',
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(chunks)
    assert result["success"] is True
    # 含 error 项使 status 从 completed 降级为 partial。
    assert result["status"] == "partial"
    assert len(result["data"]) == 1
    assert result["data"][0]["type"] == "image_generation.partial_failed"
    assert result["data"][0]["error"]["code"] == "content_filter"
    assert result["data"][0]["error"]["message"] == "blocked"


async def test_parse_sse_response_strips_leading_bom() -> None:
    """流首 UTF-8 BOM 紧贴首个 data: 行时被一次性剥离，首事件完整解析不丢失。"""
    chunks = [
        b'\xef\xbb\xbfdata: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(chunks)
    assert len(result["data"]) == 1
    assert result["data"][0]["url"] == "http://x/1.png"
    assert result["status"] == "completed"
    assert result["truncated_events"] == 0


async def test_parse_sse_response_strips_bom_split_across_chunks() -> None:
    """流首 UTF-8 BOM 分块到达（网络交付粒度）仍被缓冲拼接剥离，首事件不丢失。"""
    event = (
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n'
    )
    # BOM 的三种切分形态：2+1、1+2 与 BOM 独立成块，覆盖跨块判定的全部边界。
    for bom_head, tail in (
        (b"\xef\xbb", b"\xbf" + event),
        (b"\xef", b"\xbb\xbf" + event),
        (b"\xef\xbb\xbf", event),
    ):
        result = await _parse_sse([bom_head, tail])
        assert len(result["data"]) == 1, f"BOM 切分 {bom_head!r} 首事件丢失"
        assert result["data"][0]["url"] == "http://x/1.png"
        assert result["status"] == "completed"


async def test_parse_sse_response_normalizes_crlf_line_endings() -> None:
    """CRLF 行尾被归一化为 \\n，事件分隔 \\n\\n 仍正确切分。"""
    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\r\n\r\n',
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\r\n\r\n',
    ]
    result = await _parse_sse(chunks)
    assert len(result["data"]) == 1
    assert result["data"][0]["url"] == "http://x/1.png"
    assert result["status"] == "completed"


async def test_parse_sse_response_normalizes_cr_line_endings() -> None:
    """纯 CR 行尾被归一化为 \\n，事件仍可正确切分。"""
    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/2.png"}\r\r',
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\r\r',
    ]
    result = await _parse_sse(chunks)
    assert len(result["data"]) == 1
    assert result["data"][0]["url"] == "http://x/2.png"
    assert result["status"] == "completed"


async def test_parse_sse_response_crlf_multiline_event_survives_arbitrary_split() -> None:
    """CRLF 多行 data 事件在任意分块点下完整解析，不产生假事件分隔符。

    逐字节分块穷尽全部切分点；块尾孤立 \r 与次块首 \n 拼出假分隔符曾拆丢多行
    事件。4 字节分块另覆盖常规分片形态。
    """
    line1 = b'data: {"type": "image_generation.partial_succeeded",'
    line2 = b'data:  "url":"http://x/1.png"}'
    completed = b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}'
    stream = line1 + b"\r\n" + line2 + b"\r\n\r\n" + completed + b"\r\n\r\n"
    for size in (1, 4):
        chunks = [stream[i : i + size] for i in range(0, len(stream), size)]
        result = await _parse_sse(chunks)
        assert len(result["data"]) == 1, f"分块大小 {size} 下事件不得丢失"
        assert result["data"][0]["url"] == "http://x/1.png"
        assert result["status"] == "completed"
        assert result["truncated_events"] == 0


async def test_parse_sse_response_reassembles_event_across_chunks() -> None:
    """单个事件跨多 chunk 到达时，缓冲区累积后仍能完整解析。"""
    full_event = (
        b'data: {"type": "image_generation.completed",' b'"usage":{"generated_images":2}}\n\n'
    )
    # 拆成 4 字节一块，模拟分片到达。
    chunks = [full_event[i : i + 4] for i in range(0, len(full_event), 4)]
    result = await _parse_sse(chunks)
    assert result["status"] == "completed"
    assert result["usage"]["generated_images"] == 2


async def test_parse_sse_response_offloads_large_segment_to_cpu_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """超卸载阈值的大事件把切片与 json.loads 卸载到专用 CPU 池，小事件保持同步。

    卸载任务为 _slice_parse_segment(buffer, start, end)，段体积即 end - start；
    以执行线程名锁定卸载走专用池而非默认执行器，与请求体解析路径同池。
    """
    spy = CpuOffloadSpy(sse_parser_module._slice_parse_segment)

    monkeypatch.setattr(sse_parser_module, "_slice_parse_segment", spy)

    big_event = json.dumps({"type": "image_generation.partial_succeeded", "b64_json": "A" * 70000})
    chunks = [
        ("data: " + big_event + "\n\n").encode(),
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(
        chunks,
        buffer_max_size=256 * 1024,
        event_truncate_threshold=256 * 1024,
        retained_bytes_limit=256 * 1024,
    )
    assert len(result["data"]) == 1
    assert len(spy.calls) == 1
    _buffer, segment_start, segment_end = spy.calls[0]
    assert segment_end - segment_start > CPU_OFFLOAD_SIZE_THRESHOLD
    spy.assert_ran_in_cpu_pool()


async def test_parse_sse_response_offloads_large_tail_lost_payload_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """超阈值流末尾的丢失负载判定随解析一并卸载工作线程，不在事件循环上执行。

    丢失判定在解析内基于已提取的 data 负载值计算，留在事件循环上会与大尾部
    解析的卸载目的相悖；以判定所在线程 id 断言其已离开主线程。
    """
    main_thread = threading.get_ident()
    check_thread_ids: list[int] = []
    real_has_lost = sse_parser_module._has_lost_data_values

    def _tracking_has_lost(values: Any) -> bool:
        check_thread_ids.append(threading.get_ident())
        return real_has_lost(values)

    monkeypatch.setattr(sse_parser_module, "_has_lost_data_values", _tracking_has_lost)

    big_tail = b"data: " + b"x" * 70000
    result = await _parse_sse(
        [big_tail],
        buffer_max_size=256 * 1024,
        event_truncate_threshold=256 * 1024,
        retained_bytes_limit=256 * 1024,
    )

    assert result["truncated_events"] == 1
    assert check_thread_ids, "丢失负载判定须被执行"
    assert all(tid != main_thread for tid in check_thread_ids), "判定不得留在事件循环线程"


async def test_parse_sse_response_offloads_large_tail_slicing_to_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """超阈值流末尾的尾部切片随解析与丢失判定一并卸载工作线程。

    尾部切片是一次整段 memcpy，留在事件循环与大事件卸载目的相悖；以切片调用
    所在线程 id 断言其已离开主线程。
    """
    main_thread = threading.get_ident()
    slice_thread_ids: list[int] = []
    real_slice = sse_parser_module._slice_parse_tail

    def _tracking_slice(buffer: Any, start: int, log: Any) -> Any:
        slice_thread_ids.append(threading.get_ident())
        return real_slice(buffer, start, log)

    monkeypatch.setattr(sse_parser_module, "_slice_parse_tail", _tracking_slice)

    big_tail = b"data: " + b"x" * 70000
    result = await _parse_sse(
        [big_tail],
        buffer_max_size=256 * 1024,
        event_truncate_threshold=256 * 1024,
        retained_bytes_limit=256 * 1024,
    )

    assert result["truncated_events"] == 1
    assert slice_thread_ids, "大尾部切片须卸载线程"
    assert all(tid != main_thread for tid in slice_thread_ids), "尾部切片不得留在事件循环线程"


async def test_parse_sse_response_small_tail_stays_synchronous(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """小尾部保持同步快路径，不为小切片付线程调度开销。"""
    offloaded: list[object] = []
    real_slice_tail = sse_parser_module._slice_parse_tail

    def _tracking_tail(buffer: Any, start: int, log: Any) -> Any:
        offloaded.append(buffer)
        return real_slice_tail(buffer, start, log)

    monkeypatch.setattr(sse_parser_module, "_slice_parse_tail", _tracking_tail)

    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        # 小残留段：含 data 负载但解析失败，计入截断。
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/2',
    ]
    result = await _parse_sse(chunks)

    assert result["truncated_events"] == 1
    assert not offloaded, "小尾部不得卸载线程"


async def test_frame_buffer_parse_tail_returns_length_of_sliced_tail() -> None:
    """parse_tail 返回的尾部长度由切出的尾部本体推导，与解析共用同一份字节。"""
    frames = sse_parser_module._SSEFrameBuffer()
    complete = b'data: {"type":"image_generation.completed"}\n\n'
    trailing = b'data: {"type":"image_generation.partial_succeeded"'
    frames.extend(complete + trailing)
    for _start, _end, _dropped_remainder in frames.drain():
        pass

    event, _lost, tail_length = await frames.parse_tail(_log())

    assert event is None
    assert tail_length == len(trailing)


async def test_parse_sse_response_empty_stream_returns_none_status() -> None:
    """空流无任何事件：返回 success=True、空 data、status=None、tools=None。"""
    result = await _parse_sse([])
    assert result["success"] is True
    assert result["data"] == []
    assert result["status"] is None
    assert result["tools"] is None


async def test_parse_sse_response_propagates_tools_from_completed_event() -> None:
    """completed 事件携带的 tools 字段须透传到结果，与官方响应字段对齐。

    响应侧 tools 当前无下游消费者，保留透传仅为字段完整性。
    """
    chunks = [
        b'data: {"type":"image_generation.completed",'
        b'"usage":{"generated_images":1},'
        b'"tools":[{"type":"web_search"}]}\n\n',
    ]
    result = await _parse_sse(chunks)
    assert result["tools"] == [{"type": "web_search"}]


async def test_parse_sse_response_counts_truncated_events() -> None:
    """超限丢弃的 SSE 事件以 truncated_events 计数，正常流为 0，丢弃时标记 partial。"""
    # 正常流：无事件丢弃。
    normal_chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    normal_result = await _parse_sse(normal_chunks)
    assert normal_result["truncated_events"] == 0

    # 超限流：单个不完整事件超过截断阈值被丢弃。
    complete = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
    oversized_tail = b"y" * 2000  # 不完整尾部，超过 event_truncate_threshold。
    truncated_result = await _parse_sse(
        [complete + oversized_tail],
        buffer_max_size=512,
        event_truncate_threshold=512,
    )
    assert truncated_result["truncated_events"] == 1
    assert truncated_result["status"] == "partial"


async def test_parse_sse_response_counts_logical_events_not_chunks() -> None:
    """同一超大未终结事件分多 chunk 送达按逻辑事件计 1，计数不随 chunk 数膨胀。

    修复前阈值丢弃按 chunk 计数：1800 字节事件单 chunk 送达计 1、三等分送达
    每块都触发尾部截断被计 3。
    """
    oversized = b"y" * 1800  # 无事件分隔符的未终结事件，单块即超阈值。
    threshold = 512

    single_chunk = await _parse_sse([oversized], event_truncate_threshold=threshold)
    assert single_chunk["truncated_events"] == 1
    assert single_chunk["status"] == "partial"

    split = [oversized[i : i + 600] for i in range(0, len(oversized), 600)]
    assert len(split) == 3
    multi_chunk = await _parse_sse(split, event_truncate_threshold=threshold)
    assert multi_chunk["truncated_events"] == 1
    assert multi_chunk["status"] == "partial"


async def test_parse_sse_response_oversized_drop_episode_ends_at_complete_event() -> None:
    """丢弃事件被完整事件终结后，后续超阈值尾部按新逻辑事件计数，完整事件正常解析。"""
    complete = b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n'
    chunks = [
        b"y" * 600,  # 首个超阈值事件开启丢弃。
        complete,  # 完整事件终结丢弃事件，正常解析。
        b"z" * 600,  # 第二个超阈值事件按新事件计数。
        b"z" * 600,  # 同一事件续块，不重复计数。
    ]
    result = await _parse_sse(chunks, event_truncate_threshold=512)

    assert result["truncated_events"] == 2
    assert result["usage"]["generated_images"] == 1
    assert result["status"] == "partial"


async def test_parse_sse_response_oversized_drop_leftover_tail_not_recounted() -> None:
    """丢弃事件流末尾的不足阈值残留与已计数事件同属一个逻辑事件，不重复计数。"""
    chunks = [
        b"y" * 600,  # 超阈值被丢弃并计数。
        b"data: partial",  # 同一未终结事件的尾部残留，不足阈值留存至流末尾。
    ]
    result = await _parse_sse(chunks, event_truncate_threshold=512)

    assert result["truncated_events"] == 1
    assert result["status"] == "partial"


async def test_parse_sse_response_oversized_drop_midstream_remainder_not_recounted() -> None:
    """丢弃事件的截断残余在中流成段解析失败时与截断计数同事件，不重复计。

    超阈值截断只丢已到字节，后继字节仍延续同一未终结事件：残余随首个空行分隔符
    在中流路径成段，与流末尾残留同样受逻辑事件守卫；修复前 drain 在产出残余段
    前即重置丢弃标记，残余段的解析失败被再计一次（实测 truncated_events=2）。
    """
    log = _CapturingLog()
    chunks = [
        b"data: " + b"y" * 600,  # 同一 SSE 事件的超大首行，超阈值截断并计数。
        b"\ndata: bad\n\n",  # 该事件的第二行 data 与终止空行：残余在中流成段。
    ]
    result = await _parse_sse(chunks, log=cast("Logger", log), event_truncate_threshold=512)

    assert result["truncated_events"] == 1
    assert result["status"] == "partial"
    # 丢弃计数告警不因残余段再次出现；残余段的解析失败告警与流末尾残留同口径保留。
    assert not any("流中段" in str(call) for call in log.warning_calls)
    assert any("SSE事件解析失败" in str(call) for call in log.warning_calls)


async def test_parse_sse_response_oversized_drop_remainder_guard_scopes_to_first_segment() -> None:
    """逻辑事件守卫仅覆盖终结丢弃事件的首段，同轮后续新坏事件照常计数。"""
    chunks = [
        b"data: " + b"y" * 600,  # 超阈值截断计数 1。
        b"\ndata: bad\n\n" + b'data: {"broken}\n\n',  # 首段为丢弃残余不计，次段为新坏事件计 1。
    ]
    result = await _parse_sse(chunks, event_truncate_threshold=512)

    assert result["truncated_events"] == 2
    assert result["status"] == "partial"


async def test_parse_sse_response_counts_unparseable_trailing_event() -> None:
    """流末尾不完整事件解析失败时计入 truncated_events，不再静默丢失。

    与超阈值丢弃同口径标记 partial 并记录 warning 日志，残留段之前的完整事件不受影响。
    """
    log = _CapturingLog()
    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        # 不完整 JSON 且无结尾空行：残留段含 data 负载但解析失败。
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/2',
    ]
    result = await _parse_sse(chunks, log=cast("Logger", log))
    assert len(result["data"]) == 1
    assert result["truncated_events"] == 1
    assert result["status"] == "partial"
    drop_logs = [call for call in log.warning_calls if "流末尾" in str(call)]
    assert drop_logs, "流末尾丢弃事件须记录 warning 日志"
    # 丢弃字节数取残留段本体长度，非另路推导的缓冲差值。
    assert str(len(chunks[1])) in str(drop_logs[0])
    # 流末尾残留路径保持解析失败告警与丢弃计数告警各一条。
    assert len(log.warning_calls) == 2


async def test_parse_sse_response_counts_deeply_nested_trailing_event() -> None:
    """深嵌套括号的流末尾残留段按解析失败丢弃并计入截断计数，不作为异常逃出。"""
    deep = b"data: " + b"[" * 50000 + b"]" * 50000
    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        deep,
    ]
    result = await _parse_sse(
        chunks,
        buffer_max_size=256 * 1024,
        event_truncate_threshold=256 * 1024,
        retained_bytes_limit=256 * 1024,
    )
    assert len(result["data"]) == 1
    assert result["truncated_events"] == 1
    assert result["status"] == "partial"


async def test_parse_sse_response_counts_corrupt_midstream_event() -> None:
    """流中段携带 data 负载但解析失败的完整事件计入截断计数，其后到达 completed 仍标记 partial。

    与流末尾残留同口径判定丢失，缺图对调用方可见。
    """
    log = _CapturingLog()
    corrupt = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/BROKEN}\n\n'
    chunks = [
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n',
        corrupt,
        b'data: {"type":"image_generation.completed","usage":{"generated_images":2}}\n\n',
    ]
    result = await _parse_sse(chunks, log=cast("Logger", log))
    assert [item["url"] for item in result["data"]] == ["http://x/1.png"]
    assert result["truncated_events"] == 1
    assert result["status"] == "partial"
    drop_logs = [call for call in log.warning_calls if "流中段" in str(call)]
    assert drop_logs, "流中段坏事件计数须记录 warning 日志"
    # 丢弃字节数取事件段本体长度，段长不含事件分隔符 \n\n。
    assert str(len(corrupt) - 2) in str(drop_logs[0])
    # 单个损坏事件只产生一条 warning，解析失败原因与丢弃字节数合并在同条。
    assert len(log.warning_calls) == 1
    assert drop_logs[0][2], "合并告警须携带解析失败原因"


async def test_parse_sse_response_corrupt_midstream_events_log_one_warning_each() -> None:
    """多个流中段损坏事件各记恰好一条 warning，不与解析失败内层告警叠加刷屏。"""
    log = _CapturingLog()
    corrupt = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/BROKEN}\n\n'
    chunks = [
        corrupt,
        corrupt,
        corrupt,
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(chunks, log=cast("Logger", log))
    assert result["truncated_events"] == 3
    assert result["status"] == "partial"
    # 三个损坏事件恰好三条 warning，每条都携带丢弃字节数。
    assert len(log.warning_calls) == 3
    assert all(
        "流中段" in str(call) and str(len(corrupt) - 2) in str(call) for call in log.warning_calls
    )


async def test_parse_sse_response_parse_failure_without_payload_logs_single_warning() -> None:
    """解析失败但无实际负载丢失的中段事件记恰好一条解析失败告警，不并入截断计数。

    负载取多行空值拼接形态：单行空白会被段级剥离归空而静默丢弃，达不到本分支。
    """
    log = _CapturingLog()
    chunks = [
        b"data:\ndata:\n\n",
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(chunks, log=cast("Logger", log))
    assert result["status"] == "completed"
    assert result["truncated_events"] == 0
    assert len(log.warning_calls) == 1
    assert "SSE事件解析失败" in str(log.warning_calls[0])


async def test_parse_sse_response_counts_large_corrupt_midstream_event_offloaded() -> None:
    """超卸载阈值的中段坏事件经专用 CPU 池解析，丢失判定与同步路径同口径计数。"""
    chunks = [
        b"data: " + b"x" * 70000 + b"\n\n",
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(
        chunks,
        buffer_max_size=256 * 1024,
        event_truncate_threshold=256 * 1024,
        retained_bytes_limit=256 * 1024,
    )
    assert result["truncated_events"] == 1
    assert result["status"] == "partial"


async def test_parse_sse_response_midstream_sentinel_and_blank_not_counted() -> None:
    """流中段 [DONE] 哨兵与纯空白段解析返回 None 但不构成数据丢失，不计截断。

    误计会把其后到达 completed 的完整结果谎报为 partial。
    """
    chunks = [
        b"data: [DONE]\n\n",
        b"\n\n",
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(chunks)
    assert result["truncated_events"] == 0
    assert result["status"] == "completed"


async def test_parse_sse_response_done_sentinel_tail_not_counted_truncated() -> None:
    """无结尾空行的 [DONE] 哨兵与纯空白尾部不计为丢失事件。

    哨兵与空白行解析返回 None 但不构成数据丢失，误计会把 completed 谎报为 partial。
    """
    sentinel_chunks = [
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
        b"data: [DONE]",
    ]
    sentinel_result = await _parse_sse(sentinel_chunks)
    assert sentinel_result["truncated_events"] == 0
    assert sentinel_result["status"] == "completed"

    whitespace_chunks = [
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
        b"\n  \n",
    ]
    whitespace_result = await _parse_sse(whitespace_chunks)
    assert whitespace_result["truncated_events"] == 0
    assert whitespace_result["status"] == "completed"


async def test_parse_sse_response_large_event_not_truncated_below_truncate_threshold() -> None:
    """单事件体积介于前缀回收阈值与截断阈值之间时须完整解析，不被误丢。

    模拟 stream + b64_json 场景，守护截断阈值与回收阈值解耦不被回归。
    """
    # 事件体积 8KB，大于 buffer_max_size 2KB 但小于 event_truncate_threshold 32KB。
    big_payload = "B" * 8000
    big_event = json.dumps(
        {
            "type": "image_generation.partial_succeeded",
            "url": "http://x/big.png",
            "b64_json": big_payload,
        }
    )
    chunks = [
        ("data: " + big_event + "\n\n").encode(),
        b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
    ]
    result = await _parse_sse(
        chunks,
        buffer_max_size=2048,
        event_truncate_threshold=32 * 1024,
    )
    assert result["truncated_events"] == 0
    assert len(result["data"]) == 1
    assert result["data"][0]["url"] == "http://x/big.png"


async def test_parse_sse_response_terminates_on_retained_bytes_limit() -> None:
    """保留事件滴流累计超过上限时终止解析、停止读取并抛无状态码的 SeedreamAPIError。"""
    event = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
    # 每块 4 个完整事件、共 8 块持续滴流，单事件体积均低于单事件阈值。
    chunk = event * 4
    total_chunks = 8
    consumed = 0

    class _CountingResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            for c in self._chunks:
                consumed += 1
                yield c

    response = _CountingResponse([chunk] * total_chunks)
    with pytest.raises(SeedreamAPIError, match="SSE 响应流保留事件字节超限") as exc_info:
        await parse_sse_response(
            cast(httpx.Response, response),
            model_id="m",
            buffer_max_size=4096,
            event_truncate_threshold=4096,
            # 上限设为两块体积，第三块接收后累计即超限。
            retained_bytes_limit=len(chunk) * 2,
            min_items=max_per_request_image_count(),
            log=_log(),
        )

    # 无状态码即不可重试，已计费的生成请求不因读体超限重复发送。
    assert exc_info.value.status_code is None
    # 超限后停止读取：实际消费块数远小于上游供给。
    assert consumed < total_chunks


async def test_parse_sse_response_ignored_events_exempt_from_limits() -> None:
    """仅由渐进帧与未知类型事件构成的流不受保留字节上限与条目上限约束。

    忽略事件的字节合计远超 32KiB 上限，事件数也超过按该上限派生的 100 条条目上限。
    按线路字节计账或让忽略事件消耗条目上限时，该流会被终止。
    """
    frame = _partial_image_event(3 * 512 * 1024)
    unknown = b'data: {"type":"image_generation.unknown_future","payload":"x"}\n\n'
    unknown_count = 150
    consumed = 0

    class _CountingResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            for c in self._chunks:
                consumed += 1
                yield c

    chunks = [frame] * 3 + [unknown * unknown_count]
    assert sum(map(len, chunks)) > 32 * 1024
    assert unknown_count > items_limit_for(32 * 1024, max_per_request_image_count())
    result = await parse_sse_response(
        cast(httpx.Response, _CountingResponse(chunks)),
        model_id="m",
        buffer_max_size=64 * 1024,
        event_truncate_threshold=4 * 1024 * 1024,
        retained_bytes_limit=32 * 1024,
        min_items=max_per_request_image_count(),
        log=_log(),
    )

    assert consumed == len(chunks)
    assert result["data"] == []
    assert result["truncated_events"] == 0
    assert result["status"] is None


_SUCCEEDED_EVENT = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'


@pytest.mark.parametrize(
    ("retained", "setup"),
    [
        pytest.param(
            _SUCCEEDED_EVENT,
            [],
            id="partial-succeeded",
        ),
        pytest.param(
            b'data: {"type":"image_generation.partial_failed","error":{"code":"x","message":"m"}}\n\n',
            [],
            id="partial-failed",
        ),
        pytest.param(
            b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n',
            [],
            id="completed",
        ),
        pytest.param(
            b'data: {"error":{"message":"late failure","code":"x"}}\n\n',
            [_SUCCEEDED_EVENT],
            id="request-error-after-output",
        ),
    ],
)
async def test_parse_sse_response_retained_bytes_limit_counts_only_retained_events(
    retained: bytes, setup: list[bytes]
) -> None:
    """四类保留事件各自把段长计入保留字节，此前到达的忽略事件字节不推进超限判定。

    请求级错误在零产出时抛 400 而非保留，该参数档先送一个产出项。
    """
    # 段长不含事件分隔符 \n\n，保留字节按段长累计。
    segment_len = len(retained) - 2
    setup_len = sum(len(event) - 2 for event in setup)
    unknown = b'data: {"type":"image_generation.unknown_future","payload":"x"}\n\n'
    consumed = 0

    class _CountingResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            for c in self._chunks:
                consumed += 1
                yield c

    # 忽略事件字节合计远超上限，其后第 3 个保留事件才使累计越限。
    chunks = [_partial_image_event(4096), unknown * 20] + setup + [retained] * 6
    retained_bytes_limit = setup_len + segment_len * 2
    assert len(chunks[0]) + len(chunks[1]) > retained_bytes_limit
    with pytest.raises(SeedreamAPIError, match="SSE 响应流保留事件字节超限") as exc_info:
        await parse_sse_response(
            cast(httpx.Response, _CountingResponse(chunks)),
            model_id="m",
            buffer_max_size=4096,
            event_truncate_threshold=4096,
            retained_bytes_limit=retained_bytes_limit,
            min_items=max_per_request_image_count(),
            log=_log(),
        )

    # 累计值恰为前置产出项加 3 个保留事件，忽略事件的数 KiB 字节不在内。
    assert exc_info.value.status_code is None
    assert str(setup_len + segment_len * 3) in exc_info.value.message
    assert consumed < len(chunks)


async def test_parse_sse_response_trailing_event_counts_toward_retained_bytes_limit() -> None:
    """流末尾未终结的残留事件解析为保留事件时同样计入保留字节，越限即抛无状态码的 SeedreamAPIError。"""
    retained = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}'
    with pytest.raises(SeedreamAPIError, match="SSE 响应流保留事件字节超限") as exc_info:
        await parse_sse_response(
            _sse_response([retained + b"\n\n", retained]),
            model_id="m",
            buffer_max_size=4096,
            event_truncate_threshold=4096,
            # 单个事件不越限，残留事件计入后两个事件的累计越限。
            retained_bytes_limit=len(retained) * 2 - 1,
            min_items=max_per_request_image_count(),
            log=_log(),
        )

    assert exc_info.value.status_code is None
    assert str(len(retained) * 2) in exc_info.value.message


# 接收总量安全阀用例的缩比参数：保留字节上限 32KiB 加忽略事件额度 64KiB 构成 96KiB 安全阀，
# 渐进帧单帧 16KiB 出头，5 帧未超过安全阀、6 帧超过安全阀。
_WIRE_FRAME = _partial_image_event(16 * 1024)
_WIRE_RETAINED_BYTES_LIMIT = 32 * 1024
_WIRE_ALLOWANCE = 64 * 1024
_WIRE_COMPLETED_EVENT = (
    b'data: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n'
)


class _ClosableCountingResponse(_FakeSSEResponse):
    """记录消费块数与关闭次数的伪流式响应，供安全阀终止路径断言。"""

    def __init__(self, chunks: list[bytes]) -> None:
        super().__init__(chunks)
        self.consumed = 0
        self.closed = 0

    async def aiter_bytes(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            self.consumed += 1
            yield chunk

    async def aclose(self) -> None:
        self.closed += 1


async def _parse_sse_under_wire_valve(
    response: httpx.Response, log: Logger | None = None
) -> dict[str, Any]:
    """以缩比的保留字节上限解析响应，单事件阈值放宽使渐进帧不受单事件截断干扰。"""
    return await parse_sse_response(
        response,
        model_id="m",
        buffer_max_size=64 * 1024,
        event_truncate_threshold=4 * 1024 * 1024,
        retained_bytes_limit=_WIRE_RETAINED_BYTES_LIMIT,
        min_items=max_per_request_image_count(),
        log=log if log is not None else _log(),
    )


async def test_parse_sse_response_terminates_on_wire_bytes_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """纯渐进帧流的接收总量超过安全阀时关闭响应并抛无状态码的 SeedreamAPIError。

    渐进帧不计保留字节，无安全阀时纯渐进帧流只受总时长预算约束。
    无状态码即不可重试，已计费的生成请求不因接收超限重复发送。
    """
    monkeypatch.setattr(sse_parser_module, "_SSE_IGNORED_BYTES_ALLOWANCE", _WIRE_ALLOWANCE)
    total_chunks = 1000
    response = _ClosableCountingResponse([_WIRE_FRAME] * total_chunks)

    with pytest.raises(SeedreamAPIError, match="SSE 响应流接收字节超限: 已接收") as exc_info:
        await _parse_sse_under_wire_valve(cast(httpx.Response, response))

    assert exc_info.value.status_code is None
    # 文案携带安全阀数值便于现场诊断。
    # 不提示调整环境变量：额度不可经配置调高。
    assert str(_WIRE_RETAINED_BYTES_LIMIT + _WIRE_ALLOWANCE) in exc_info.value.message
    assert "SEEDREAM_RESPONSE_BODY_LIMIT" not in exc_info.value.message
    assert response.closed == 1
    assert response.consumed < total_chunks


async def test_parse_sse_response_wire_bytes_limit_keeps_collected_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """已有产出后接收总量超过安全阀时保留已收条目，以截断计数标记 partial 且不抛错。

    与条目上限同口径：关闭响应后残留段不再解析，
    超过安全阀的块，其尾部未终结的产出事件与其后的 completed 均不入结果。
    """
    monkeypatch.setattr(sse_parser_module, "_SSE_IGNORED_BYTES_ALLOWANCE", _WIRE_ALLOWANCE)
    wire_bytes_limit = _WIRE_RETAINED_BYTES_LIMIT + _WIRE_ALLOWANCE
    # 第二块累计仍未超过安全阀，第三块超过安全阀。
    assert len(_SUCCEEDED_EVENT) + 3 * len(_WIRE_FRAME) < wire_bytes_limit
    assert len(_SUCCEEDED_EVENT) + 6 * len(_WIRE_FRAME) > wire_bytes_limit
    unterminated_event = (
        b'data: {"type":"image_generation.partial_succeeded","url":"http://x/2.png"}'
    )
    response = _ClosableCountingResponse(
        [
            _SUCCEEDED_EVENT,
            _WIRE_FRAME * 3,
            _WIRE_FRAME * 3 + unterminated_event,
            _WIRE_COMPLETED_EVENT,
        ]
    )
    log = _CapturingLog()

    result = await _parse_sse_under_wire_valve(cast(httpx.Response, response), cast("Logger", log))

    assert [item["url"] for item in result["data"]] == ["http://x/1.png"]
    assert result["status"] == "partial"
    assert result["truncated_events"] == 1
    assert result["deadline_exceeded"] is False
    assert result["usage"] == {}
    assert response.closed == 1
    # 终止出自安全阀：该路径唯一的告警恰一条。
    wire_warnings = [call for call in log.warning_calls if "SSE 响应流接收字节超限" in str(call)]
    assert len(wire_warnings) == 1


@pytest.mark.parametrize(
    "chunks",
    [
        pytest.param(
            [_SUCCEEDED_EVENT, _WIRE_FRAME * 6 + _WIRE_COMPLETED_EVENT],
            id="completed-in-crossing-chunk",
        ),
        pytest.param(
            [_SUCCEEDED_EVENT, _WIRE_COMPLETED_EVENT, _WIRE_FRAME * 6],
            id="completed-before-crossing-chunk",
        ),
    ],
)
async def test_parse_sse_response_wire_bytes_limit_not_triggered_after_completed(
    monkeypatch: pytest.MonkeyPatch, chunks: list[bytes]
) -> None:
    """completed 已到后接收总量超过安全阀不终止读取，完整结果保留。

    completed 落在超过安全阀的分块内同样不终止读取：安全阀检查在抽干分块内全部完整事件之后。
    """
    monkeypatch.setattr(sse_parser_module, "_SSE_IGNORED_BYTES_ALLOWANCE", _WIRE_ALLOWANCE)
    response = _ClosableCountingResponse(chunks)

    result = await _parse_sse_under_wire_valve(cast(httpx.Response, response))

    assert response.consumed == len(chunks)
    assert response.closed == 0
    assert [item["url"] for item in result["data"]] == ["http://x/1.png"]
    assert result["status"] == "completed"
    assert result["usage"] == {"generated_images": 1}
    assert result["truncated_events"] == 0


async def test_parse_sse_response_wire_bytes_limit_not_triggered_under_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """接收总量未超过安全阀的流完整消费，不关闭响应、不计数截断。"""
    monkeypatch.setattr(sse_parser_module, "_SSE_IGNORED_BYTES_ALLOWANCE", _WIRE_ALLOWANCE)
    wire_bytes_limit = _WIRE_RETAINED_BYTES_LIMIT + _WIRE_ALLOWANCE
    # 5 帧是安全阀容纳的最大整帧数，连同保留事件仍未超过安全阀。
    assert wire_bytes_limit // len(_WIRE_FRAME) == 5
    chunks = [_SUCCEEDED_EVENT, _WIRE_FRAME * 5, _WIRE_COMPLETED_EVENT]
    response = _ClosableCountingResponse(chunks)

    result = await _parse_sse_under_wire_valve(cast(httpx.Response, response))

    assert response.consumed == len(chunks)
    assert response.closed == 0
    assert [item["url"] for item in result["data"]] == ["http://x/1.png"]
    assert result["status"] == "completed"
    assert result["truncated_events"] == 0


async def test_parse_sse_response_ignored_events_leave_result_unchanged() -> None:
    """渐进帧与未知类型事件不进入条目收集，插入忽略事件后的解析结果与原流完全一致。"""
    succeeded = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png","created":1}\n\n'
    failed = (
        b'data: {"type":"image_generation.partial_failed","created":1,'
        b'"error":{"code":"content_filter","message":"blocked"}}\n\n'
    )
    completed = b'data: {"type":"image_generation.completed","usage":{"generated_images":2}}\n\n'
    baseline = await _parse_sse([succeeded, failed, completed])

    unknown = b'data: {"type":"image_generation.unknown_future","payload":"x"}\n\n'
    interleaved = await _parse_sse(
        [
            _partial_image_event(100 * 1024),
            unknown,
            succeeded,
            _partial_image_event(100 * 1024),
            failed,
            unknown,
            completed,
        ],
        event_truncate_threshold=256 * 1024,
    )

    assert interleaved == baseline
    assert baseline["truncated_events"] == 0


async def test_parse_sse_response_terminates_on_item_count_limit() -> None:
    """大量小事件字节未超限仍以条目上限终止解析并标记 partial。

    512KB 限额按单条解析产物内存开销 448 字节派生 1170 条上限；供给 12000 个
    53 字节事件共 636KB 线路字节，条目数在字节上限前先行超上限。
    """
    event = b'data: {"type":"image_generation.partial_succeeded"}\n\n'
    assert len(event) == 53
    events_per_chunk = 100
    total_chunks = 120
    consumed = 0

    class _CountingResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            for c in self._chunks:
                consumed += 1
                yield c

    response = _CountingResponse([event * events_per_chunk] * total_chunks)
    result = await parse_sse_response(
        cast(httpx.Response, response),
        model_id="m",
        buffer_max_size=4096,
        event_truncate_threshold=4096,
        # 条目数在约 12 块处先行超上限，字节上限不触发。
        retained_bytes_limit=512 * 1024,
        min_items=max_per_request_image_count(),
        log=_log(),
    )

    # 条目数超上限：判定以事件为粒度即时生效，首个超额条目入列后终止。
    assert len(result["data"]) == items_limit_for(512 * 1024, max_per_request_image_count()) + 1
    # 终止解析后停止读取：实际消费块数远小于供给。
    assert consumed < total_chunks
    # 与单事件截断同口径计数并标记 partial。
    assert result["truncated_events"] == 1
    assert result["status"] == "partial"


async def test_parse_sse_response_item_limit_floor_keeps_legal_batches() -> None:
    """极小保留字节限额下条目上限取注入的合法满额下限兜底，未达满额的合法批次不被误伤。

    32768 字节限额按单条产物内存开销推导仅得 73 条上限，低于随能力表派生的
    合法满额。兜底后 80 个事件的批次完整解析，不产生截断计数。
    """
    event = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
    event_count = 80
    retained_bytes_limit = 32768
    # 批次保留字节未超上限，且规模超过按字节推导的条目上限，仅下限兜底可容纳。
    assert event_count * len(event) < retained_bytes_limit
    assert event_count > retained_bytes_limit // sse_parser_module._SSE_ITEM_OVERHEAD_BYTES
    result = await parse_sse_response(
        _sse_response([event * event_count]),
        model_id="m",
        buffer_max_size=4096,
        event_truncate_threshold=4096,
        retained_bytes_limit=retained_bytes_limit,
        min_items=max_per_request_image_count(),
        log=_log(),
    )
    assert len(result["data"]) == event_count
    assert result["truncated_events"] == 0


async def test_parse_sse_response_legal_full_batch_not_capped() -> None:
    """条目上限恰为合法满额（零裕量）时，满额批次连同尾部完成事件完整解析。

    44800 字节限额按单条产物开销 448 字节推导恰得 100 条上限：满额 100 条
    本身不触发，其后的 completed 事件仍被解析，不产生截断计数。
    """
    event = b'data: {"type":"image_generation.partial_succeeded"}\n\n'
    completed = b'data: {"type":"image_generation.completed","usage":{"generated_images":100}}\n\n'
    full_count = max_per_request_image_count()
    # 零裕量边界：按字节推导的上限与下限兜底均恰为合法满额。
    retained_bytes_limit = sse_parser_module._SSE_ITEM_OVERHEAD_BYTES * full_count
    assert items_limit_for(retained_bytes_limit, full_count) == full_count
    result = await parse_sse_response(
        _sse_response([event * full_count, completed]),
        model_id="m",
        buffer_max_size=4096,
        event_truncate_threshold=4096,
        retained_bytes_limit=retained_bytes_limit,
        min_items=full_count,
        log=_log(),
    )
    assert len(result["data"]) == full_count
    assert result["truncated_events"] == 0
    assert result["status"] == "completed"
    assert result["usage"]["generated_images"] == 100


async def test_parse_sse_response_first_item_beyond_legal_full_caps() -> None:
    """合法满额后的首个超额条目触发终止：超额条目已入列、标记 partial 并停止读取。

    上限同为合法满额 100（零裕量），第 101 条入列即终止解析，其后块的完成
    事件不再消费。
    """
    event = b'data: {"type":"image_generation.partial_succeeded"}\n\n'
    completed = b'data: {"type":"image_generation.completed","usage":{"generated_images":101}}\n\n'
    full_count = max_per_request_image_count()
    consumed = 0

    class _CountingResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            for c in self._chunks:
                consumed += 1
                yield c

    response = _CountingResponse([event * 50, event * 50, event, completed, event * 10])
    result = await parse_sse_response(
        cast(httpx.Response, response),
        model_id="m",
        buffer_max_size=4096,
        event_truncate_threshold=4096,
        retained_bytes_limit=sse_parser_module._SSE_ITEM_OVERHEAD_BYTES * full_count,
        min_items=full_count,
        log=_log(),
    )
    # 首个超额条目已入列；完成事件未解析（usage 保持空），供给未读完即停止。
    assert len(result["data"]) == full_count + 1
    assert result["truncated_events"] == 1
    assert result["status"] == "partial"
    assert result["usage"] == {}
    assert consumed < 5


async def test_parse_sse_response_terminates_on_deadline() -> None:
    """截止到达时等块超时路径终止：关闭响应、停止读取并抛 asyncio.TimeoutError。"""
    event = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
    consumed = 0
    closed = 0

    class _DeadlineResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            for c in self._chunks:
                consumed += 1
                await asyncio.sleep(0.05)
                yield c

        async def aclose(self) -> None:
            nonlocal closed
            closed += 1

    with pytest.raises(asyncio.TimeoutError, match="总时长预算"):
        await parse_sse_response(
            cast(httpx.Response, _DeadlineResponse([event] * 200)),
            model_id="m",
            buffer_max_size=4096,
            event_truncate_threshold=4096,
            retained_bytes_limit=64 * 1024,
            min_items=max_per_request_image_count(),
            log=_log(),
            # 截止时间已过，首次等块挂起即超时终止。
            deadline=time.monotonic() - 1.0,
        )

    # 预算耗尽后关闭响应并停止读取。
    assert closed == 1
    assert consumed < 200


async def test_parse_sse_response_deadline_keeps_collected_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """预算耗尽时已收完整事件是确定性产出，保留为部分结果且不再抛超时。"""
    consumed = 0

    def _advancing_monotonic() -> float:
        # 首块拉取时时间在预算内，次块拉取后越界，下一取块的入口墙钟复查直接中止。
        return 0.0 if consumed <= 1 else 100.0

    monkeypatch.setattr(time, "monotonic", _advancing_monotonic)
    first = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
    second = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/2.png"}\n\n'

    class _CountingResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            for index, chunk in enumerate(self._chunks):
                consumed += 1
                if index:
                    # 次块前置真实延迟：到点取消先于次块入队落地，次块不落入同批打捞；
                    # 仅让出事件循环轮次会被生产者流水线抢先入队而按已就绪数据打捞。
                    await asyncio.sleep(0.05)
                yield chunk

    result = await parse_sse_response(
        cast(httpx.Response, _CountingResponse([first, second])),
        model_id="m",
        buffer_max_size=4096,
        event_truncate_threshold=4096,
        retained_bytes_limit=64 * 1024,
        min_items=max_per_request_image_count(),
        log=_log(),
        # 截止值须落在假时钟两档（0.0 与 100.0）之间。
        deadline=time.monotonic() + 0.02,
    )

    assert result["deadline_exceeded"] is True
    assert result["status"] == "partial"
    # 次块等待截止终止，产出为首块的确定性事件。
    assert [item["url"] for item in result["data"]] == ["http://x/1.png"]
    assert consumed == 2


async def test_parse_sse_response_straddling_deadline_chunk_still_parsed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """块在截止前就绪、任务恢复落在截止后：照常解析入列，不抛超时也不触发重试。"""
    delivered = 0

    def _straddling_monotonic() -> float:
        # 等块期间时钟在预算内，超时不触发；块交付后的恢复侧时钟已越界。
        return 0.0 if delivered == 0 else 100.0

    monkeypatch.setattr(time, "monotonic", _straddling_monotonic)
    event = b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'

    class _StraddlingResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal delivered
            for chunk in self._chunks:
                await asyncio.sleep(0)
                delivered += 1
                yield chunk

    result = await parse_sse_response(
        cast(httpx.Response, _StraddlingResponse([event])),
        model_id="m",
        buffer_max_size=4096,
        event_truncate_threshold=4096,
        retained_bytes_limit=64 * 1024,
        min_items=max_per_request_image_count(),
        log=_log(),
        deadline=time.monotonic() + 0.02,
    )

    # 恢复侧时钟越界不得丢弃就绪数据或以零产出抛超时引发对已计费请求的重试。
    assert [item["url"] for item in result["data"]] == ["http://x/1.png"]
    assert result["deadline_exceeded"] is False


async def test_parse_sse_response_ready_stream_stops_after_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """持续就绪的流等块可不挂起：取块入口的墙钟复查越过截止后中止读取并保留结果。"""
    consumed = 0

    def _monotonic() -> float:
        # 前 40 块时钟在预算内，此后越界；首个越界的取块入口即命中中止。
        return 0.0 if consumed < 40 else 100.0

    monkeypatch.setattr(time, "monotonic", _monotonic)

    class _ReadyForeverResponse(_FakeSSEResponse):
        async def aiter_bytes(self) -> AsyncIterator[bytes]:
            nonlocal consumed
            event = (
                b'data: {"type":"image_generation.partial_succeeded","url":"http://x/1.png"}\n\n'
            )
            while True:
                consumed += 1
                yield event

    result = await parse_sse_response(
        cast(httpx.Response, _ReadyForeverResponse([])),
        model_id="m",
        buffer_max_size=4096,
        event_truncate_threshold=4096,
        retained_bytes_limit=64 * 1024,
        min_items=max_per_request_image_count(),
        log=_log(),
        deadline=time.monotonic() + 0.02,
    )

    # 无墙钟复查时该流一路读到字节/条目上限；入口复查命中后有限收场。
    assert result["deadline_exceeded"] is True
    assert result["status"] == "partial"
    assert result["data"]
    assert consumed < 100


def _resp_with_content_type(content_type: str) -> httpx.Response:
    """构造仅含 content-type 头的伪响应对象。"""
    return cast(httpx.Response, SimpleNamespace(headers={"content-type": content_type}))


def test_is_sse_response_matches_plain_media_type() -> None:
    """纯净 text/event-stream 判定为 SSE。"""
    assert is_sse_response(_resp_with_content_type("text/event-stream")) is True


def test_is_sse_response_strips_charset_parameter() -> None:
    """带 charset 参数的 Content-Type 经分号剥离后仍判定为 SSE。"""
    assert is_sse_response(_resp_with_content_type("text/event-stream; charset=utf-8")) is True


def test_is_sse_response_strips_leading_whitespace() -> None:
    """含前导空白的非法 Content-Type 经 strip 后仍判定为 SSE，避免误判降级。"""
    assert is_sse_response(_resp_with_content_type(" text/event-stream")) is True


def test_is_sse_response_rejects_non_sse_media_type() -> None:
    """非 SSE media type 判定为非流式响应。"""
    assert is_sse_response(_resp_with_content_type("application/json")) is False


def test_is_sse_response_rejects_prefixed_lookalike_media_type() -> None:
    """text/event-stream-evil 等前缀仿冒 media type 经严格等值判定拒绝。"""
    assert is_sse_response(_resp_with_content_type("text/event-stream-evil")) is False


def test_is_sse_response_rejects_missing_content_type() -> None:
    """缺省 content-type 头时返回 False，交由调用方走非流式解析。"""
    assert is_sse_response(cast(httpx.Response, SimpleNamespace(headers={}))) is False


async def test_next_data_chunk_prefers_ready_eof_over_expired_deadline() -> None:
    """已就绪的流结束优先于超时判定，防止已完成的响应被误判超时触发重试。"""

    async def _single_chunk() -> AsyncIterator[bytes]:
        yield b"data"

    iterator = _single_chunk().__aiter__()
    await anext(iterator)

    session = stream_module.StreamSession(iterator)
    assert await session.next_data_chunk(time.monotonic() - 1) is None
    # 流结束后续取块直接返回 None，不再触队。
    assert await session.next_data_chunk(time.monotonic() - 1) is None


async def test_next_data_chunk_reports_deadline_on_pending_wait() -> None:
    """无就绪数据且截止已过时如实报超时。"""

    async def _slow() -> AsyncIterator[bytes]:
        await asyncio.sleep(0.3)
        yield b"late"

    session = stream_module.StreamSession(_slow().__aiter__())
    with pytest.raises(stream_module.StreamDeadlineExceeded):
        await session.next_data_chunk(time.monotonic() - 0.1)


async def test_next_data_chunk_salvages_chunk_ready_in_deadline_batch() -> None:
    """首块交付回调与到点 timer 落同一事件循环批次且交付在前：返回首块而非误判超时。"""
    loop = asyncio.get_running_loop()
    first = loop.create_future()

    async def _delivered() -> AsyncIterator[bytes]:
        await first
        yield b"first"

    def _deliver() -> None:
        first.set_result(None)

    # 交付回调先于生产者首步入队，使块先于入口越界打捞就绪，复现真实时钟竞态。
    loop.call_soon(_deliver)
    session = stream_module.StreamSession(_delivered().__aiter__())
    assert await session.next_data_chunk(time.monotonic() - 1.0) == b"first"
    # 该块即末块且迭代器已拉尽：结束标记随取消丢弃后仍按流结束收场，不误判超时。
    assert await session.next_data_chunk(time.monotonic() - 1.0) is None


async def test_next_data_chunk_salvage_converges_over_ready_stream() -> None:
    """持续就绪的上游到点打捞仅发生一次：首块打捞返回，次块立即按截止命中收场。"""
    iterator = _ReadyChunks()
    session = stream_module.StreamSession(iterator)
    # 截止已过仍打捞首块：已计费数据不丢；流水线预取至多一块。
    assert await session.next_data_chunk(time.monotonic() - 1) == b"chunk"
    assert iterator.anext_calls == 2
    # 次块不再打捞也不再次拉取，立即按截止命中收场。
    with pytest.raises(stream_module.StreamDeadlineExceeded):
        await session.next_data_chunk(time.monotonic() - 1)
    assert iterator.anext_calls == 2


async def test_next_data_chunk_immediate_empty_stream_hits_deadline() -> None:
    """从不挂起、每次立即交付空块的无终止流在截止到达后抛截止异常，不自旋。"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 0.05

    async def _drain() -> None:
        session = stream_module.StreamSession(_ReadyChunks(payload=b""))
        while True:
            await session.next_data_chunk(deadline)

    # wait_for 仅作防挂死保险：打捞空块的实现在此超时失败。
    with pytest.raises(stream_module.StreamDeadlineExceeded):
        await asyncio.wait_for(_drain(), timeout=5.0)


async def test_next_data_chunk_propagates_iterator_exception() -> None:
    """迭代器异常经取块原样上抛，作为流终态交由调用方处置。"""

    class _FailingIterator:
        """__anext__ 抛 RuntimeError 的迭代器。"""

        def __aiter__(self) -> AsyncIterator[bytes]:
            return self

        async def __anext__(self) -> bytes:
            raise RuntimeError("upstream read failed")

    session = stream_module.StreamSession(_FailingIterator())
    with pytest.raises(RuntimeError, match="upstream read failed"):
        await session.next_data_chunk(None)


async def test_next_data_chunk_propagates_iterator_cancelled_error() -> None:
    """迭代器自发抛 CancelledError 时原样上抛，消费侧收到取消而非挂起。"""

    class _CancellingIterator:
        """__anext__ 自发抛 CancelledError 的迭代器。"""

        def __aiter__(self) -> AsyncIterator[bytes]:
            return self

        async def __anext__(self) -> bytes:
            raise asyncio.CancelledError

    session = stream_module.StreamSession(_CancellingIterator())
    # wait_for 仅作防挂死保险：吞掉该异常的实现在此超时失败。
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(session.next_data_chunk(None), timeout=5.0)


async def test_session_exit_cancels_producer_on_early_leave() -> None:
    """消费方提前离开经 async with 收尾：常驻生产者取消，在途迭代器拉取收到取消。"""
    cancelled = asyncio.Event()

    async def _gated() -> AsyncIterator[bytes]:
        try:
            yield b"first"
            await asyncio.sleep(3600)
            yield b"never"
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async with stream_module.StreamSession(_gated().__aiter__()) as session:
        assert await session.next_data_chunk(None) == b"first"

    assert cancelled.is_set()


@pytest.mark.parametrize("status", [None, "completed"])
def test_escalate_partial_status_dict_form_error_entry_escalates(status: str | None) -> None:
    """dict 形态 data 含 error 键时计为单条目升格 partial，不静默谎报完成。

    dict 迭代产键，未归一形态下 any 判定恒假，含错响应会被吞成完成态。
    """
    assert (
        stream_module.escalate_partial_status(status, {"url": "u", "error": {"code": "x"}})
        == "partial"
    )


def test_escalate_partial_status_dict_form_without_error_keeps_status() -> None:
    """dict 形态 data 无 error 键时不升格，完成态与缺省态维持原状。"""
    assert stream_module.escalate_partial_status("completed", {"url": "u"}) == "completed"
    assert stream_module.escalate_partial_status(None, {}) is None


@pytest.mark.parametrize("data", ["oops", 5, True, 0.5, None])
def test_escalate_partial_status_scalar_and_none_have_no_entry(data: Any) -> None:
    """标量与 None 无条目语义，真值标量不升格。"""
    assert stream_module.escalate_partial_status("completed", data) == "completed"


def test_escalate_partial_status_list_form_and_non_final_status_passthrough() -> None:
    """list 形态含 error 条目时升格，非完成态状态原样透传不参与改写。"""
    assert stream_module.escalate_partial_status(None, [{"url": "u"}, {"error": {}}]) == "partial"
    assert stream_module.escalate_partial_status("failed", [{"error": {}}]) == "failed"
    assert stream_module.escalate_partial_status("partial", None) == "partial"
    assert stream_module.escalate_partial_status("completed", []) == "completed"


async def test_parse_sse_response_pool_closed_propagates_raw_pool_error() -> None:
    """关池窗口取消大事件解析时，解析器原样抛池关闭专用异常，不包装为解析失败。"""
    big_event = json.dumps({"type": "image_generation.partial_succeeded", "b64_json": "A" * 70000})
    chunks = [("data: " + big_event + "\n\n").encode()]

    async with saturate_cpu_offload_pool() as saturated:
        task = asyncio.ensure_future(
            parse_sse_response(
                _sse_response(chunks),
                model_id="m",
                buffer_max_size=256 * 1024,
                event_truncate_threshold=256 * 1024,
                retained_bytes_limit=256 * 1024,
                min_items=max_per_request_image_count(),
                log=_log(),
            )
        )
        await saturated.wait_queued()
        shutdown_cpu_offload_executor()

        caught: BaseException | None = None
        try:
            await task
        except BaseException as exc:
            caught = exc

    assert isinstance(caught, CpuOffloadPoolClosedError)
    await asyncio.wait_for(asyncio.gather(*saturated.tasks), timeout=5)
