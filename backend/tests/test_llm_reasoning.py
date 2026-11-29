"""DeepSeek reasoning_content 保留逻辑的回归测试"""
import pytest
from langchain_core.messages import AIMessageChunk

from backend.app.agent.llm_factory import _get_chat_openai_cls


@pytest.fixture(scope="module")
def reasoning_llm():
    """构造一个不会发起网络请求的 ChatOpenAI 子类实例"""
    return _get_chat_openai_cls()(
        model="deepseek-reasoner",
        api_key="test-key",
        base_url="https://example.invalid",
    )


def _raw_chunk(delta: dict) -> dict:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "deepseek-reasoner",
        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
    }


def test_streaming_chunk_keeps_reasoning_content(reasoning_llm):
    generation = reasoning_llm._convert_chunk_to_generation_chunk(
        _raw_chunk({"content": "", "reasoning_content": "先查一下日程"}),
        AIMessageChunk,
        None,
    )
    assert generation is not None
    assert (
        generation.message.additional_kwargs.get("reasoning_content")
        == "先查一下日程"
    )


def test_streaming_content_chunk_has_no_reasoning(reasoning_llm):
    generation = reasoning_llm._convert_chunk_to_generation_chunk(
        _raw_chunk({"content": "答案是 42"}),
        AIMessageChunk,
        None,
    )
    assert generation is not None
    assert "reasoning_content" not in generation.message.additional_kwargs
    assert generation.message.content == "答案是 42"


def test_null_reasoning_content_is_ignored(reasoning_llm):
    """DeepSeek 在普通内容 chunk 里可能返回 reasoning_content: null"""
    generation = reasoning_llm._convert_chunk_to_generation_chunk(
        _raw_chunk({"content": "你好", "reasoning_content": None}),
        AIMessageChunk,
        None,
    )
    assert generation is not None
    assert "reasoning_content" not in generation.message.additional_kwargs
    assert generation.message.content == "你好"


def test_reasoning_chunks_aggregate(reasoning_llm):
    first = reasoning_llm._convert_chunk_to_generation_chunk(
        _raw_chunk({"content": "", "reasoning_content": "先想"}),
        AIMessageChunk,
        None,
    )
    second = reasoning_llm._convert_chunk_to_generation_chunk(
        _raw_chunk({"content": "", "reasoning_content": "一想"}),
        AIMessageChunk,
        None,
    )
    merged = first.message + second.message
    assert merged.additional_kwargs.get("reasoning_content") == "先想一想"


def test_non_streaming_result_keeps_reasoning_content(reasoning_llm):
    response = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "deepseek-reasoner",
        "choices": [{
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "明天没有安排",
                "reasoning_content": "查过日程了",
            },
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }
    result = reasoning_llm._create_chat_result(response)
    assert (
        result.generations[0].message.additional_kwargs.get("reasoning_content")
        == "查过日程了"
    )
