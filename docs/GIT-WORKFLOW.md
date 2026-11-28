# Git 工作流

## 分支

- `main`：可交付分支，只接受通过 CI 的合并。
- `feature/<name>`：一个功能一个分支，例如 `feature/wrong-book`。
- `fix/<name>`：线上问题修复，合并后打 patch tag。

## 提交

一个提交只做一件事，消息用：

```
feat: add wrong question book
fix: seed default scoring rule
docs: update p1 optimization notes
chore: ignore runtime recordings
```

不要提交：

- `.env`、`backend/.env`、证书、`certs/`
- `backend/data/`（数据库备份、录像）
- `web/node_modules/`、`web/dist/`
- 大 PDF / 视频 / PPT（放 release assets 或 Git LFS）

## 发版

```bash
git checkout main
git pull --ff-only
git tag -a v0.2.0 -m "P1: evidence, wrong book, weekly report"
git push origin main v0.2.0
```

## 远程仓库（首次）

本地已初始化并提交 baseline；远程需要你自己建空仓库，然后：

```bash
git remote add origin <your-private-repo-url>
git push -u origin main
git push origin p0-p1-2026-11-28
```

推荐私有仓库；不要用公开仓库托管包含真实简历/录像/数据库的版本。

## CI

- `.github/workflows/ci.yml`：后端 compile + 前端 build + 后端全链路 smoke（MySQL service）。
- `.github/workflows/quality.yml`：MySQL 服务 + 金标准质量门禁（岗位相关性/参考命中/重复率/一致性/延迟）。

本地等价命令：

```bash
cd backend
python -m compileall -q app
python scripts/eval_quality.py

cd ../web
npm ci
npm run build

cd ../backend
python tests/smoke_api.py   # 需要后端已启动
```

## 数据库变更

代码进 Git，数据不进 Git。评分规则、模板、题库种子等变更必须同时提交：

- `backend/app/schema_mysql.sql`（新库）
- 可重复执行的修复/迁移脚本（旧库），例如 `backend/scripts/repair_p0_config.py`

不要手工改生产库后只留在机器上。
