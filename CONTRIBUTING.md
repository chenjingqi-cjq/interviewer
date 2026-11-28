# 参与贡献

感谢你愿意改进 teae。提交 PR 前请先读：

- [`OPEN-CORE.md`](OPEN-CORE.md)：核心 AGPL、企业版边界
- [`CLA.md`](CLA.md)：核心贡献需要签署 CLA
- [`SECURITY.md`](SECURITY.md)：安全问题不要走私开 Issue

## 开发环境

```powershell
python -m pip install -r backend/requirements.txt
cd web
npm.cmd install
npm.cmd run build
```

后端需要 MySQL 8.4，配置见 `backend/.env.example`。首次启动若未设置 `DEFAULT_ADMIN_PASSWORD`，会打印一次性随机口令。

## 提交前

```powershell
python -m compileall -q backend/app backend/scripts
cd web
npm.cmd run build
```

如能跑冒烟：

```powershell
$env:SMOKE_ADMIN_PASSWORD = "<你的本地管理员密码>"
cd backend
python tests/smoke_api.py
```

期望 `FAILURES= 0`。

## 代码规则

- 不要提交 `.env`、证书、数据库、录像、真实简历或用户数据。
- 新依赖要确认许可证与 AGPL-3.0 兼容；更新 `THIRD_PARTY_NOTICES.md`（如适用）。
- 涉及学校多租户、SSO、私有题库等企业能力，请先开 Issue 讨论边界，不要直接塞进核心。
- 前端变更请保留 `prefers-reduced-motion` 降级。
- 数据库变更必须同时更新 `backend/app/schema_mysql.sql` 和兼容迁移逻辑。

## PR

- 一个 PR 只做一件事。
- 说明变更动机、影响范围、验证方式。
- 首次贡献请在 PR 中确认已签署 CLA。
- 不要在 PR 中粘贴生产日志、密钥或真实用户数据。
