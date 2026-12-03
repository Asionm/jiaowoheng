import json
from pathlib import Path

from app.core.config import settings
from app.modules.about.domain.models import AboutAppInfo

# 随应用打包的发布清单；接口按文件 mtime 缓存，改动文件即对所有客户端生效，无需重启服务。
# 这就是「关于」页内容的动态热更新机制：功能介绍、更新日志、最新版本与下载地址都随这份文件走。
PACKAGED_PATH = Path(__file__).resolve().parents[1] / "content" / "app_release.json"

_cache: dict[str, object] = {"mtime": None, "info": None}


def _content_path() -> Path:
    override = settings.about_release_path
    if override and Path(override).is_file():
        return Path(override)
    return PACKAGED_PATH


def load_release() -> AboutAppInfo:
    path = _content_path()
    mtime = path.stat().st_mtime_ns
    if _cache["mtime"] != mtime or not isinstance(_cache["info"], AboutAppInfo):
        info = AboutAppInfo.model_validate(json.loads(path.read_text("utf-8")))
        _cache["mtime"] = mtime
        _cache["info"] = info
        return info
    return _cache["info"]
