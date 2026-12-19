"""应用配置"""
from pathlib import Path
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """应用设置"""

    # 应用基础配置
    APP_NAME: str = "TulipAgent"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = True

    # CORS 配置（多个来源用逗号分隔）
    CORS_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # 数据库配置
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/sqlite/tulipagent.db"
    CHROMA_PERSIST_DIR: str = "./data/chroma"
    FILES_DIR: str = "./data/files"

    # LLM 提供商配置 (openai / deepseek / ollama)
    LLM_PROVIDER: str = "deepseek"

    # OpenAI 兼容 API 配置 (适用于 OpenAI / DeepSeek / 其他兼容 API)
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    LLM_MODEL: str = "gpt-4o-mini"    # 仅在 LLM_PROVIDER="openai" 时生效；DeepSeek/Ollama 使用各自的 MODEL 配置

    # DeepSeek API 配置
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_MODEL: str = "deepseek-flash"
    # 电话模式专用模型：强制非思考模式（thinking disabled），默认使用最快的 deepseek-flash
    DEEPSEEK_CALL_MODEL: str = "deepseek-flash"

    # 联网搜索（DeepSeek 官方 Search / Fetch API，与模型共用 API Key）
    # 文档：https://api-docs.deepseek.com/zh-cn/guides/search/
    WEB_SEARCH_ENABLED: bool = True
    # 留空沿用 DEEPSEEK_BASE_URL；使用代理且代理不支持 /v1/tools/* 时单独配置
    DEEPSEEK_SEARCH_BASE_URL: str = ""
    WEB_SEARCH_DEFAULT_COUNT: int = 8      # 未指定时的返回条数
    WEB_SEARCH_MAX_COUNT: int = 20         # 单次返回上限（官方上限 50）
    WEB_SEARCH_TIMEOUT: int = 25           # 单次请求超时（秒）
    WEB_SEARCH_CONTENT_CHARS: int = 2500   # 单条结果正文截断（字符）
    WEB_SEARCH_TOTAL_CHARS: int = 14000    # 注入模型的结果总字符上限

    # 语音（DeepSeek 官方 ASR / TTS API，与模型共用 API Key）
    # 文档：https://api-docs.deepseek.com/zh-cn/guides/asr/ 与 /tts/
    VOICE_ENABLED: bool = True
    # 留空沿用 DEEPSEEK_BASE_URL；代理不支持 /v1/tools/* 时单独指向官方地址
    DEEPSEEK_VOICE_BASE_URL: str = ""
    VOICE_TIMEOUT: int = 60                # 单次请求超时（秒）
    VOICE_TTS_MAX_CHARS: int = 1000        # 单次播报清洗后的最大字符数（官方计费上限 10000，中文算 2）
    DEEPSEEK_TTS_VOICE: str = "stella"     # 默认音色：stella（女声）/ tide（男声）

    # 本地模型配置 (Ollama)
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"

    # LLM 通用配置
    LLM_TEMPERATURE: float = 0.7
    LLM_MAX_TOKENS: int = 2000

    # 聊天附件
    CHAT_UPLOAD_MAX_MB: int = 20                 # 单个附件上限（MB）
    CHAT_MAX_EXTRACT_CHARS: int = 20000          # 单个文件提取文本上限（字符）
    CHAT_MAX_TOTAL_EXTRACT_CHARS: int = 40000    # 单条消息注入附件文本总上限（字符）

    # 视觉/识图
    # 主聊天模型是否直接接收图片: auto / true / false
    LLM_VISION_ENABLED: str = "auto"
    # 独立视觉模型（主模型不支持识图时，用它把图片转成文字描述）
    # 留空且 provider=deepseek 时自动使用 DEEPSEEK_VISION_MODEL
    VISION_PROVIDER: str = ""      # 留空沿用 LLM_PROVIDER
    VISION_MODEL: str = ""
    VISION_API_KEY: str = ""       # 留空沿用当前 provider 的 key
    VISION_BASE_URL: str = ""      # 留空沿用当前 provider 的 base_url
    DEEPSEEK_VISION_MODEL: str = "deepseek-flash"

    # 向量数据库配置
    CHROMA_COLLECTION_NAME: str = "tulipagent_memory"

    # 定时任务配置
    SCHEDULER_TIMEZONE: str = "Asia/Shanghai"
    # 到期提醒扫描（日程 / 待办 / 纪念日 / 工作任务 → 站内通知）
    NOTIFICATION_SCAN_INTERVAL_SECONDS: int = 60

    # 快递100 API 配置（快递功能已停用，配置保留以便日后恢复）
    KUAIDI100_CUSTOMER: str = ""
    KUAIDI100_KEY: str = ""

    # 租房水电单价配置
    ELECTRICITY_PRICE: float = 1.0    # 电费（元/度）
    COLD_WATER_PRICE: float = 10.0    # 凉水费（元/吨）
    HOT_WATER_PRICE: float = 15.0     # 热水费（元/吨）

    # 用户配置
    USERS: dict = {
        "user1": {"name": "主人"},
        "user2": {"name": "宝贝"},
    }

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache()
def get_settings() -> Settings:
    """获取配置单例"""
    return Settings()


# 确保数据目录存在
def ensure_data_dirs():
    """创建必要的数据目录"""
    settings = get_settings()
    Path(settings.CHROMA_PERSIST_DIR).mkdir(parents=True, exist_ok=True)
    Path(settings.FILES_DIR).mkdir(parents=True, exist_ok=True)
    Path("./data/sqlite").mkdir(parents=True, exist_ok=True)
