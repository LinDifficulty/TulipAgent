"""文件名清洗工具 — 不依赖 agent，供附件上传与文件编辑共用。"""
import unicodedata

# Windows 文件名非法字符；: 还会被 NTFS 解释为备用数据流（ADS）
_WINDOWS_ILLEGAL = '<>:"|?*'


def sanitize_filename(name: str) -> str:
    """去掉路径、控制字符和 Windows 非法字符，最长 200 字符，空则返回 file"""
    raw = (name or "").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]
    cleaned = "".join(
        "_" if ch in _WINDOWS_ILLEGAL else ch
        for ch in base
        if unicodedata.category(ch)[0] != "C"
    ).strip()
    if len(cleaned) > 200:
        cleaned = cleaned[:200]
    return cleaned or "file"
