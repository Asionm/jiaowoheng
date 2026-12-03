from fastapi import APIRouter

from app.modules.about.application.service import load_release
from app.modules.about.domain.models import AboutAppInfo

router = APIRouter(tags=["about"])


@router.get("/about/app", response_model=AboutAppInfo, operation_id="getAboutApp")
def about_app() -> AboutAppInfo:
    """应用介绍与版本信息；只读发布清单，无需登录，内容随服务端文件热更新。"""
    return load_release()
