# 开发数据库备份与恢复

在仓库根目录运行。备份只在本地保存且已被 .gitignore 排除。
以下 jiawoheng 为默认库和用户，修改 .env 后相应调整。

```powershell
New-Item -ItemType Directory -Force backups
docker compose exec -T db pg_dump -U jiawoheng -d jiawoheng -Fc -f /tmp/jiawoheng.dump
docker compose cp db:/tmp/jiawoheng.dump ./backups/jiawoheng.dump
```

使用容器文件中转，避免 Windows PowerShell 的二进制重定向损坏 dump。
验证备份：

```powershell
docker compose exec -T db pg_restore -l /tmp/jiawoheng.dump
```

恢复到**全新验证库**，不覆盖当前数据库：

```powershell
docker compose cp ./backups/jiawoheng.dump db:/tmp/restore.dump
docker compose exec -T db createdb -U jiawoheng jiawoheng_restore
docker compose exec -T db pg_restore -U jiawoheng -d jiawoheng_restore --no-owner --exit-on-error /tmp/restore.dump
docker compose exec -T db psql -U jiawoheng -d jiawoheng_restore -c "SELECT count(*) FROM platform.schema_migrations;"
```

验证行数、约束和关键业务查询后，再制定正式切库窗口。生产另需定时备份、加密、异地副本、
保留周期、恢复演练和 RPO/RTO；当前代码未自动提供这些能力。
