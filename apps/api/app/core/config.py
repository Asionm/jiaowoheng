import os
from dataclasses import dataclass

# openjiuwen 等第三方库在运行期会把 .env 注入进程环境（dotenv），
# 配置解析只认导入时拍下的快照，保证行为稳定且测试可隔离。
_ENV_SNAPSHOT = dict(os.environ)


def _env(name: str) -> str | None:
    return _ENV_SNAPSHOT.get(name)


@dataclass(frozen=True)
class ModelTier:
    """一层模型的完整配置（分层模型：强模型 / 一般模型 / 多模态模型）。"""

    role: str
    label: str
    provider: str
    api_key: str
    base_url: str
    model: str

    @property
    def enabled(self) -> bool:
        """三项齐全才算接通；缺任一项保持该层不可用，不静默降级。"""
        return bool(self.api_key and self.base_url and self.model)


def _tier_from_settings(settings: "Settings", role: str, label: str, prefix: str) -> ModelTier:
    """层级专用环境变量优先，未配置的项回退到实例上的通用 LLM_* 配置。"""
    return ModelTier(
        role=role,
        label=label,
        provider=_env(f"{prefix}_PROVIDER") or settings.llm_provider,
        api_key=_env(f"{prefix}_API_KEY") or settings.llm_api_key,
        base_url=_env(f"{prefix}_BASE_URL") or settings.llm_base_url,
        model=_env(f"{prefix}_MODEL") or settings.llm_model,
    )


@dataclass(frozen=True)
class Settings:
    demo_mode: bool = os.getenv("DEMO_MODE", "false") == "true"
    database_url: str = os.getenv(
        "DATABASE_URL", "postgresql://jiawoheng:local-development-only@localhost:55432/jiawoheng"
    )
    app_env: str = os.getenv("APP_ENV", "development")
    cookie_secure: bool = os.getenv("COOKIE_SECURE", "false") == "true"
    session_hours: int = 24 * 7
    # 通用 LLM 配置：既是未分层时的唯一模型，也是各层的回退默认值。
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "")
    llm_model: str = os.getenv("LLM_MODEL", "")
    llm_provider: str = os.getenv("LLM_PROVIDER", "OpenAI")
    llm_max_iterations: int = int(os.getenv("LLM_MAX_ITERATIONS", "3"))
    llm_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "25"))
    # 照片等媒体资产的本地存储目录（storage_key 相对该目录落盘）。
    media_dir: str = os.getenv("MEDIA_DIR", os.path.join("data", "media"))
    # Explicitly approved audio clips use an administrator-configured self-hosted ASR.
    asr_base_url: str = os.getenv("ASR_BASE_URL", "")
    asr_api_key: str = os.getenv("ASR_API_KEY", "")
    asr_model: str = os.getenv("ASR_MODEL", "")
    # 「关于」页发布清单的外部路径：设置了就优先于镜像内打包的那份，改文件即热更新内容。
    about_release_path: str = os.getenv("ABOUT_RELEASE_PATH", "")
    allowed_origins: tuple[str, ...] = tuple(
        os.getenv(
            "ALLOWED_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000",
        ).split(",")
    )

    @property
    def strong_model(self) -> ModelTier:
        """强模型层：深度规划与复杂推理。"""
        return _tier_from_settings(self, "strong", "强模型", "LLM_STRONG")

    @property
    def standard_model(self) -> ModelTier:
        """一般模型层：日常对话与回顾。"""
        return _tier_from_settings(self, "standard", "一般模型", "LLM_STANDARD")

    @property
    def multimodal_model(self) -> ModelTier:
        """多模态模型层：图片理解（能力接入前仅在状态中如实展示）。"""
        return _tier_from_settings(self, "multimodal", "多模态模型", "LLM_MULTIMODAL")

    @property
    def chat_model(self) -> ModelTier | None:
        """对话当前使用的层：一般模型优先，未配置则回退强模型。"""
        standard = self.standard_model
        if standard.enabled:
            return standard
        strong = self.strong_model
        if strong.enabled:
            return strong
        return None

    @property
    def all_models(self) -> tuple[ModelTier, ...]:
        return (self.strong_model, self.standard_model, self.multimodal_model)

    def model_tier(self, role: str) -> ModelTier | None:
        """按角色取分层模型；未知角色返回 None。"""
        mapping = {
            "strong": self.strong_model,
            "standard": self.standard_model,
            "multimodal": self.multimodal_model,
        }
        return mapping.get(role)

    @property
    def llm_enabled(self) -> bool:
        """任一层配置齐全即视为接入大模型；否则保持规则模式。"""
        return any(tier.enabled for tier in self.all_models)


settings = Settings()
