ARG PYTHON_IMAGE=m.daocloud.io/docker.io/library/python:3.13-slim
FROM ${PYTHON_IMAGE}
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY apps/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" -r requirements.txt
COPY apps/api/app ./app
COPY database ./database
RUN useradd --create-home app \
    && mkdir -p /srv/logs /srv/media \
    && chown app:app /srv/logs /srv/media
# openjiuwen 框架启动时按默认 log_path("./logs/") 在工作目录下建日志文件，
# 目录不可写会导致框架初始化失败、Agent 回退规则模式。
# /srv/media 是 MEDIA_DIR 默认落点（compose 挂同名卷持久化媒体文件），
# 不预建并授权的话，发图片会在 mkdir 时 500（/srv 属 root，app 用户无写权限）。
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
