from pydantic import BaseModel

CONSENT_SCOPES = {
    "portrait:chat": "聊天记录用于画像",
    "portrait:planning": "计划记录用于画像",
    "portrait:health": "健康记录用于本人画像",
    "portrait:external": "外部记录用于本人画像",
    "recommendations:personalize": "个性化清单推荐",
    "recommendations:contribute": "参与清单共性提炼",
}


class ConsentState(BaseModel):
    scope: str
    label: str
    enabled: bool
    version: int


class ConsentChange(BaseModel):
    enabled: bool
    version: int = 0
