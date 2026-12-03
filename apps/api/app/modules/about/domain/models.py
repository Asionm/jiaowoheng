from pydantic import BaseModel


class AboutFeatureItem(BaseModel):
    """「关于」页功能介绍里的一条功能说明。"""

    title: str
    description: str


class AboutChangelogItem(BaseModel):
    """「关于」页更新日志里的一次版本记录。"""

    version: str
    released_at: str
    notes: list[str]


class AboutAppInfo(BaseModel):
    """应用介绍与更新信息，内容来自服务端可热更的发布清单。"""

    app_name: str
    latest_version: str
    min_supported_version: str
    download_url: str
    features: list[AboutFeatureItem]
    changelog: list[AboutChangelogItem]
