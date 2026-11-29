"""消息内容工具"""
from langchain_core.messages import BaseMessage, HumanMessage

IMAGE_BLOCK_TYPES = {"image_url", "image"}
IMAGE_PLACEHOLDER = "【图片附件：历史图片已省略，避免重复传输】"


def content_to_text(content) -> str:
    """把 str 或 OpenAI 多模态 content blocks 转成纯文本。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                if block:
                    parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str) and text:
                    parts.append(text)
        return "\n".join(parts)
    return str(content or "")


def has_image_blocks(content) -> bool:
    """判断 content 是否包含图片块（兼容 dict 与 LangChain content block）"""
    if not isinstance(content, (list, tuple)):
        return False
    return any(
        isinstance(block, dict) and block.get("type") in IMAGE_BLOCK_TYPES
        for block in content
    )


def replace_image_blocks(content, placeholder: str = IMAGE_PLACEHOLDER):
    """把图片块替换为文本占位，返回新的 content；没有图片块时原样返回"""
    if not isinstance(content, (list, tuple)):
        return content
    replaced = False
    blocks = []
    for block in content:
        if isinstance(block, dict) and block.get("type") in IMAGE_BLOCK_TYPES:
            blocks.append({"type": "text", "text": placeholder})
            replaced = True
        else:
            blocks.append(block)
    return blocks if replaced else content


def prune_image_blocks(messages: list[BaseMessage]) -> list[BaseMessage]:
    """只保留最近一条含图片的用户消息的原图，其余历史图片改成文本占位。

    多模态图片以 base64 存在内存会话里，若不清理会随每轮对话反复发送并
    无限累积。保留最近一轮的图片，保证用户能就刚发的图片继续追问；更早的
    图片只留占位，避免会话内存和请求体膨胀。
    """
    last_image_index = -1
    for index, message in enumerate(messages):
        if isinstance(message, HumanMessage) and has_image_blocks(message.content):
            last_image_index = index

    for index, message in enumerate(messages):
        if index == last_image_index:
            continue
        if has_image_blocks(message.content):
            message.content = replace_image_blocks(message.content)
    return messages
