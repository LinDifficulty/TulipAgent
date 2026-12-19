"""LLM 工厂模块 - 支持多种 LLM 提供商"""
from typing import Protocol, Any
from langchain_core.language_models import BaseChatModel
from ..config import get_settings


_reasoning_chat_openai_cls = None


def _get_chat_openai_cls():
    """返回保留 reasoning_content 的 ChatOpenAI 子类（懒加载）。

    langchain-openai 1.x 明确声明不会提取第三方兼容接口的非标准字段
    `reasoning_content`。DeepSeek 推理模型会用它返回思维链；这里在流式
    chunk 转换阶段把它塞回 additional_kwargs，供聊天界面的灰色思考面板展示。
    """
    global _reasoning_chat_openai_cls
    if _reasoning_chat_openai_cls is not None:
        return _reasoning_chat_openai_cls

    from langchain_openai import ChatOpenAI

    class ReasoningChatOpenAI(ChatOpenAI):
        def _convert_chunk_to_generation_chunk(
            self,
            chunk,
            default_chunk_class,
            base_generation_info,
        ):
            generation = super()._convert_chunk_to_generation_chunk(
                chunk, default_chunk_class, base_generation_info
            )
            if generation is None:
                return None

            choices = chunk.get("choices") or []
            if not choices and isinstance(chunk.get("chunk"), dict):
                choices = chunk["chunk"].get("choices") or []
            if not choices:
                return generation

            delta = choices[0].get("delta") or {}
            reasoning = delta.get("reasoning_content")
            if isinstance(reasoning, str) and reasoning:
                generation.message.additional_kwargs["reasoning_content"] = reasoning
            return generation

        def _create_chat_result(self, response, generation_info=None):
            """非流式调用同样保留 reasoning_content（DeepSeek 只在 message 里返回一次）"""
            result = super()._create_chat_result(response, generation_info)
            if isinstance(response, dict):
                choices = response.get("choices") or []
            else:
                choices = getattr(response, "choices", None) or []

            for index, choice in enumerate(choices):
                if index >= len(result.generations):
                    break
                if isinstance(choice, dict):
                    message = choice.get("message") or {}
                else:
                    message = getattr(choice, "message", None)
                    if hasattr(message, "model_dump"):
                        message = message.model_dump()
                if not isinstance(message, dict):
                    continue
                reasoning = message.get("reasoning_content")
                if isinstance(reasoning, str) and reasoning:
                    result.generations[index].message.additional_kwargs[
                        "reasoning_content"
                    ] = reasoning
            return result

    ReasoningChatOpenAI.__name__ = "ReasoningChatOpenAI"
    _reasoning_chat_openai_cls = ReasoningChatOpenAI
    return _reasoning_chat_openai_cls


class LLMFactory:
    """LLM 工厂类，根据配置创建不同的 LLM 实例"""

    _providers: dict[str, callable] = {}

    @classmethod
    def register(cls, provider: str):
        """注册 LLM 提供商的装饰器"""
        def decorator(factory_func):
            cls._providers[provider] = factory_func
            return factory_func
        return decorator

    @classmethod
    def create(cls, provider: str = None, **kwargs) -> BaseChatModel:
        """创建 LLM 实例

        Args:
            provider: 提供商名称，如果为 None 则使用配置中的默认值
            **kwargs: 额外参数，会覆盖配置中的默认值

        Returns:
            BaseChatModel: LLM 实例
        """
        settings = get_settings()
        provider = provider or settings.LLM_PROVIDER

        if provider not in cls._providers:
            raise ValueError(
                f"不支持的 LLM 提供商: {provider}，"
                f"可用的提供商: {list(cls._providers.keys())}"
            )

        return cls._providers[provider](settings, **kwargs)

    @classmethod
    def get_available_providers(cls) -> list[str]:
        """获取所有可用的提供商列表"""
        return list(cls._providers.keys())


@LLMFactory.register("openai")
def create_openai_llm(settings, **kwargs) -> BaseChatModel:
    """创建 OpenAI LLM 实例"""
    chat_openai_cls = _get_chat_openai_cls()

    extra_kwargs: dict[str, Any] = {}
    if kwargs.get("extra_body"):
        extra_kwargs["extra_body"] = kwargs["extra_body"]
    if kwargs.get("reasoning_effort"):
        extra_kwargs["reasoning_effort"] = kwargs["reasoning_effort"]

    return chat_openai_cls(
        model=kwargs.get("model", settings.LLM_MODEL),
        temperature=kwargs.get("temperature", settings.LLM_TEMPERATURE),
        max_tokens=kwargs.get("max_tokens", settings.LLM_MAX_TOKENS),
        openai_api_key=kwargs.get("api_key", settings.OPENAI_API_KEY),
        openai_api_base=kwargs.get("base_url", settings.OPENAI_BASE_URL),
        timeout=kwargs.get("timeout", 60),
        max_retries=kwargs.get("max_retries", 2),
        **extra_kwargs,
    )


@LLMFactory.register("deepseek")
def create_deepseek_llm(settings, **kwargs) -> BaseChatModel:
    """创建 DeepSeek LLM 实例

    DeepSeek 使用 OpenAI 兼容的 API 格式。
    思考模式默认开启且 effort=high；可通过 extra_body={"thinking": {"type": "disabled"}}
    关闭（电话模式走这条路径，保证最低延迟）。
    """
    chat_openai_cls = _get_chat_openai_cls()

    api_key = kwargs.get("api_key", settings.DEEPSEEK_API_KEY)
    base_url = kwargs.get("base_url", settings.DEEPSEEK_BASE_URL)
    model = kwargs.get("model", settings.DEEPSEEK_MODEL)

    if not api_key:
        raise ValueError(
            "DeepSeek API Key 未配置，请在 .env 文件中设置 DEEPSEEK_API_KEY"
        )

    extra_kwargs: dict[str, Any] = {}
    if kwargs.get("extra_body"):
        extra_kwargs["extra_body"] = kwargs["extra_body"]
    if kwargs.get("reasoning_effort"):
        extra_kwargs["reasoning_effort"] = kwargs["reasoning_effort"]

    return chat_openai_cls(
        model=model,
        temperature=kwargs.get("temperature", settings.LLM_TEMPERATURE),
        max_tokens=kwargs.get("max_tokens", settings.LLM_MAX_TOKENS),
        openai_api_key=api_key,
        openai_api_base=base_url,
        timeout=kwargs.get("timeout", 60),
        max_retries=kwargs.get("max_retries", 2),
        **extra_kwargs,
    )


@LLMFactory.register("ollama")
def create_ollama_llm(settings, **kwargs) -> BaseChatModel:
    """创建 Ollama 本地 LLM 实例"""
    from langchain_community.chat_models import ChatOllama

    return ChatOllama(
        model=kwargs.get("model", settings.OLLAMA_MODEL),
        base_url=kwargs.get("base_url", settings.OLLAMA_BASE_URL),
        temperature=kwargs.get("temperature", settings.LLM_TEMPERATURE),
    )


# 便捷函数
def get_llm(provider: str = None, **kwargs) -> BaseChatModel:
    """获取 LLM 实例的便捷函数

    Args:
        provider: 提供商名称 (openai / deepseek / ollama)
        **kwargs: 额外参数

    Returns:
        BaseChatModel: LLM 实例
    """
    return LLMFactory.create(provider, **kwargs)


def get_llm_info() -> dict:
    """获取当前 LLM 配置信息"""
    settings = get_settings()
    provider = settings.LLM_PROVIDER

    info = {
        "provider": provider,
        "available_providers": LLMFactory.get_available_providers(),
    }

    if provider == "openai":
        info.update({
            "model": settings.LLM_MODEL,
            "base_url": settings.OPENAI_BASE_URL,
        })
    elif provider == "deepseek":
        info.update({
            "model": settings.DEEPSEEK_MODEL,
            "base_url": settings.DEEPSEEK_BASE_URL,
        })
    elif provider == "ollama":
        info.update({
            "model": settings.OLLAMA_MODEL,
            "base_url": settings.OLLAMA_BASE_URL,
        })

    return info


def _current_model_name(settings) -> str:
    """取当前 LLM_PROVIDER 对应的模型名"""
    provider = (settings.LLM_PROVIDER or "").strip().lower()
    if provider == "openai":
        return settings.LLM_MODEL or ""
    if provider == "deepseek":
        return settings.DEEPSEEK_MODEL or ""
    if provider == "ollama":
        return settings.OLLAMA_MODEL or ""
    return ""


def main_model_supports_vision() -> bool:
    """判断主聊天模型是否支持视觉输入（可被 LLM_VISION_ENABLED 强制覆盖）"""
    settings = get_settings()
    flag = (settings.LLM_VISION_ENABLED or "").strip().lower()
    if flag in ("true", "1", "yes", "on"):
        return True
    if flag in ("false", "0", "no", "off"):
        return False

    # auto：按提供商 + 模型名启发式判断
    provider = (settings.LLM_PROVIDER or "").strip().lower()
    model = _current_model_name(settings).strip().lower()

    if provider == "openai":
        return any(
            keyword in model
            for keyword in ("gpt-4o", "gpt-4.1", "gpt-4-turbo", "gpt-5", "o3", "o4", "vision")
        )
    if provider == "deepseek":
        # deepseek-v4-flash 是纯文本模型；当前官方 deepseek-flash（含 -latest 等别名）
        # 支持图片输入，v4.1 / vision / vl 命名的模型也按视觉模型处理
        return (
            "vision" in model
            or "vl" in model
            or "v4.1" in model
            or model == "deepseek-flash"
            or model.startswith("deepseek-flash-")
        )
    if provider == "ollama":
        return any(
            keyword in model
            for keyword in ("llava", "vision", "vl", "gemma3", "minicpm-v", "moondream")
        )
    return False


def get_call_llm() -> BaseChatModel:
    """创建电话模式专用 LLM 实例：不使用深度思考，优先最快模型。

    - DeepSeek：使用 DEEPSEEK_CALL_MODEL（默认 deepseek-flash）并显式关闭思考模式
      （OpenAI 兼容参数 thinking: {"type": "disabled"}），降低首字延迟；
    - 其他提供商：沿用默认模型（OpenAI 兼容调用同样附带关闭思考参数，
      不支持的接口会忽略未知字段）。
    """
    settings = get_settings()
    provider = (settings.LLM_PROVIDER or "deepseek").strip().lower()
    disabled_thinking = {"thinking": {"type": "disabled"}}

    if provider == "deepseek":
        model = (settings.DEEPSEEK_CALL_MODEL or "").strip() or "deepseek-flash"
        return LLMFactory.create(
            "deepseek",
            model=model,
            extra_body=disabled_thinking,
        )

    if provider == "openai":
        return LLMFactory.create("openai", extra_body=disabled_thinking)

    # Ollama 等本地模型不支持 thinking 参数：直接复用默认模型
    return get_llm()


def get_vision_llm() -> BaseChatModel | None:
    """创建独立视觉模型实例；未配置或不可用时返回 None"""
    settings = get_settings()
    provider = (settings.VISION_PROVIDER or settings.LLM_PROVIDER or "").strip().lower()

    model = (settings.VISION_MODEL or "").strip()
    if not model and provider == "deepseek":
        model = (settings.DEEPSEEK_VISION_MODEL or "").strip()
    if not model:
        return None

    if provider == "deepseek":
        api_key = (settings.VISION_API_KEY or settings.DEEPSEEK_API_KEY or "").strip()
        base_url = (settings.VISION_BASE_URL or settings.DEEPSEEK_BASE_URL or "").strip()
        if not api_key:
            return None
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model,
            temperature=0.2,
            max_tokens=1200,
            openai_api_key=api_key,
            openai_api_base=base_url,
            timeout=45,
            max_retries=1,
        )

    if provider == "openai":
        api_key = (settings.VISION_API_KEY or settings.OPENAI_API_KEY or "").strip()
        base_url = (settings.VISION_BASE_URL or settings.OPENAI_BASE_URL or "").strip()
        if not api_key:
            return None
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model,
            temperature=0.2,
            max_tokens=1200,
            openai_api_key=api_key,
            openai_api_base=base_url,
            timeout=45,
            max_retries=1,
        )

    if provider == "ollama":
        from langchain_community.chat_models import ChatOllama

        return ChatOllama(
            model=model,
            base_url=settings.VISION_BASE_URL or settings.OLLAMA_BASE_URL,
            temperature=0.2,
        )

    return None
