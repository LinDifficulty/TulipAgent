"""聊天附件模型"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class ChatAttachment(Base):
    """聊天附件表 — 记录用户上传的图片/文件、提取文本与图片描述"""
    __tablename__ = "chat_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 上传者账号 ID
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("accounts.id"), index=True, nullable=False
    )
    # 清洗后的原始文件名（用于展示和下载）
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # 相对 FILES_DIR 的存储路径，如 chat/<uuid>.jpg
    stored_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # 对外访问地址，如 /files/chat/<uuid>.jpg
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    # 文件大小（字节）
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    # 附件类型：image / file
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # 文件提取文本（图片为 None）
    extracted_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 无法提取/截断原因
    extraction_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # 视觉模型生成的中文描述（图片）
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<ChatAttachment {self.id}: {self.filename} ({self.kind})>"
