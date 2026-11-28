# AI 求职面试官

本地可运行的单用户 Web 应用：简历上传与解析、JD 驱动的筛选报告、一对一模拟面试、单题反馈与追问、总结报告与历史回看。

## 环境要求

- Python 3.12+
- MySQL 8.4
- Node.js 18+（仅构建 Vue 前端需要）

## 安装依赖

在项目根目录执行：

```powershell
python -m pip install -r backend/requirements.txt
cd web
npm.cmd install
npm.cmd run build
```

## 启动

先启动 MySQL，并在 `backend/.env` 配置 `MYSQL_*` 与 `MYSQLDUMP_PATH`，然后执行：

```powershell
cd backend
python -m uvicorn app.main:app --host 0.0.0.0 --port 8010
```

启动后本机访问 <http://127.0.0.1:8010>；同一局域网内的手机访问 `http://<电脑局域网 IP>:8010`（需允许 Windows 防火墙放行该端口）。`/` 与 `/v2/` 均为 Vue 前端，后者是兼容别名。首次启动会在 MySQL 中自动建表并写入基础数据，不再创建或读写 SQLite 数据库。

首次建库（`users` 表为空）时，默认管理员账号为 `local`。**源码不再内置可用口令**：不设置 `DEFAULT_ADMIN_PASSWORD` 时会生成一次性随机口令并写入启动日志；生产环境请显式设置强口令并登录后修改。

运营后台需要登录并具备后台权限，未授权账号不能查看后台数据或调用管理接口。

## LLM 配置（可选）

通过环境变量接入 OpenAI 兼容接口：

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `LLM_API_KEY` | API Key；不配置则全程使用规则引擎 | 无 |
| `LLM_BASE_URL` | OpenAI 兼容接口地址 | `https://api.openai.com/v1` |
| `LLM_MODEL` | 模型名称 | `gpt-4o-mini` |
| `LLM_TIMEOUT_SECONDS` | 单次调用超时（秒） | `30` |

PowerShell 示例：

```powershell
$env:LLM_API_KEY = "sk-xxx"
$env:LLM_BASE_URL = "https://api.openai.com/v1"
$env:LLM_MODEL = "gpt-4o-mini"
```

## 自动降级

未配置 `LLM_API_KEY`，或调用出现非 2xx、超时、返回内容无法解析为约定 JSON 时，系统自动回退到本地规则引擎，不重试、不阻塞请求。筛选、出题改写、单题评分、总结各环节独立降级，所有响应通过 `engine` 字段标记来源（`llm` 或 `fallback`）；`GET /api/health` 同样返回当前引擎状态。

## 目录结构

```
backend/
  app/
    api/              # resumes / screenings / interviews 等路由
    services/         # 简历解析、筛选、题库、面试评分、LLM 适配
    db.py             # MySQL 初始化、连接与种子数据
    schema_mysql.sql  # MySQL 表结构
    models.py         # Pydantic 模型与统一错误结构
    main.py           # FastAPI 入口与 Vue 静态资源托管
  tests/smoke_api.py  # 全链路 API 冒烟
  data/backups/       # mysqldump 备份
web/                  # Vue 3 源码；dist 由 FastAPI 托管到 / 与 /v2
frontend/             # 原生版源码，仅保留作行为对照与回滚基准
archive/sqlite-20261123/  # 已归档的 SQLite 数据库与历史备份
```

## 冒烟验证

后端运行在 `127.0.0.1:8010` 时执行：

```powershell
$env:SMOKE_ADMIN_PASSWORD = "<你的本地管理员密码>"
cd backend
python tests/smoke_api.py
```

脚本覆盖简历、面试、作答、报告、PDF、分享及管理端读写，结束时清理测试数据；最后应输出 `FAILURES= 0`。

## Docker 部署

Compose 包含 MySQL 8.4、FastAPI 和 nginx：镜像内构建 Vue，FastAPI 同时托管 `web/dist` 与 API，nginx 将全站请求反代到 FastAPI。MySQL 仅监听容器内部网络，不映射宿主机 `3306`。

1. 复制 `backend/.env.example` 为 `backend/.env`，填入 `MYSQL_USER`、`MYSQL_PASSWORD`、`MYSQL_DATABASE` 以及需要启用的微信 / LLM 配置。Compose 直接复用该文件中的数据库账号与库名，不再需要项目根 `.env`：

```powershell
Copy-Item backend/.env.example backend/.env
```

MySQL root 口令由镜像随机生成，只保留在容器内部；应用容器只拿到上面的业务账号。`MYSQL_HOST` / `MYSQL_PORT` 会被 Compose 强制覆盖为 `mysql:3306`，`MYSQLDUMP_PATH` 覆盖为容器内 `/usr/bin/mysqldump`，因此 `backend/.env` 里写本机地址和 Windows 路径也不影响容器。

2. 如需微信、LLM 或自定义对外地址，继续在同一份 `backend/.env` 中配置。使用 `env_file` 时该文件必须存在。

3. 构建并启动（如以网络服务方式提供，先设置 AGPL 源码入口）：

```powershell
$env:VITE_SOURCE_CODE_URL = "https://github.com/<your-org>/<your-repo>"
docker compose up -d --build
docker compose ps
```

访问 <http://127.0.0.1>。可选 HTTPS 需先准备 `certs/server.crt` 与 `certs/server.key`，再取消 `nginx.conf` 中 443 server 的注释。浏览器语音作答（`SpeechRecognition`）只在 HTTPS 或 localhost 下可用，因此非本机部署必须启用 HTTPS；语音识别由浏览器提供，可能调用浏览器厂商的在线服务。

`mysql_data` 保存容器 MySQL 数据，`app_data` 保存录像、上传文件与 SQL 备份。它们与本机数据库及 `./data` 完全隔离；首次启动只创建空库、表结构与基础数据，不会自动导入或覆盖本机 MySQL，也不会读取 SQLite。普通 `docker compose down` 保留命名卷，不要使用 `down -v`，除非确认要删除 Docker 内的数据。SQLite 迁移脚本只用于显式迁移历史数据，不参与应用启动。

## 许可证与 open-core

**核心项目免费开源，采用 AGPL-3.0。** 另一部分私有附加内容不公开，需要的人联系作者后单独提供，默认免费，见：

- [`LICENSE`](LICENSE)
- [`PRIVATE-ADDON.md`](PRIVATE-ADDON.md)
- [`OPEN-CORE.md`](OPEN-CORE.md)
- [`LICENSE-COMMERCIAL.md`](LICENSE-COMMERCIAL.md)（仅在未来需要闭源再分发/商业托管时可选）
- [`CLA.md`](CLA.md)
- [`CONTACT.md`](CONTACT.md)
- [`TRADEMARK.md`](TRADEMARK.md)

核心代码（`backend/`、`web/`、`frontend/`、`miniprogram/`、`skills/`）以 AGPL-3.0 发布。学校多租户、企业 SSO、私有题库/公司包、高级运营分析等放在独立私有仓库/独立服务中，通过 API 与核心通信；不要把 AGPL 核心复制进私有部分后闭源分发。外部贡献需先接受 CLA，否则不能进入可商业再授权的核心。

## 源码获取（AGPL §13）

如果以网络服务方式提供修改后的核心版本，必须向用户提供对应源码。构建前端时可设置：

```powershell
$env:VITE_SOURCE_CODE_URL = "https://github.com/<your-org>/<your-repo>"
cd web
npm.cmd run build
```

页面底部会出现“源码”入口；未设置时不会输出该入口，部署方需自行在显著位置提供源码获取方式。

## 安全与隐私

- 不要提交 `.env`、`backend/.env`、证书、数据库、录像或真实简历。
- 默认管理员口令必须通过 `DEFAULT_ADMIN_PASSWORD` 设置，或使用首次启动生成的随机口令并立即修改。
- 漏洞报告方式见 [`SECURITY.md`](SECURITY.md)；不要在公开 Issue 里贴密钥或用户数据。
- 公司包中的公司名仅作面试练习参考，不代表合作、授权或官方标准，详见 [`TRADEMARK.md`](TRADEMARK.md)。
- 第三方代码/字体/素材声明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 数据与演示

仓库只包含示例/生成数据，不包含真实用户简历、联系方式、录像或生产数据库。`web/src/fixtures/sampleReport.js` 中的人物信息为虚构；`backend/data/`、`web/dist/`、`node_modules/` 均不纳入 Git。
