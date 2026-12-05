# 公开前发布清单

> 当前状态：**本地可审核版本，尚未 public，也没有推送远程。**
> 每次勾选前请由项目负责人确认；律师复核是可选项，不阻塞 AGPL 公开。

## A. 法律与授权

- [x] 根目录加入 `LICENSE`（AGPL-3.0 全文）
- [x] 加入 `PRIVATE-ADDON.md`（核心免费、私有部分 contact-only）
- [x] 加入 `LICENSE-COMMERCIAL.md`、`NOTICE`
- [x] 加入 `OPEN-CORE.md`，明确核心/私有附加内容边界
- [x] 加入 `CLA.md`，外部贡献先签 CLA
- [x] 明确当前是个人项目：作者自己的代码不需要 CLA；仅未来外部贡献需要
- [x] 加入 `TRADEMARK.md`，明确代码许可不授予品牌
- [x] 加入 `THIRD_PARTY_NOTICES.md`，保留 Nayuki QR 的 MIT 声明
- [x] 加入 `CONTACT.md`：商业/安全/行为准则使用三个独立邮箱
- [x] 填写 `CONTACT.md`：商业 `3656384771@qq.com`、安全 `2847789219@qq.com`、行为准则 `cjq18906979042@qq.com`
- [x] 填写 `NOTICE`：陈竞棋（chenjingqi-cjq）
- [x] 填写 `SECURITY.md`、`CODE_OF_CONDUCT.md` 的联系方式
- [ ] 可选：在首份付费合同/商标申请前请律师复核（不阻塞 AGPL 公开）
- [x] 确认 `web/public/hero-illustration.png`：作者用 DeepSeek 生成，未使用第三方图库

## B. 安全

- [x] 移除源码内置的 `local123` 默认口令
- [x] 未设置 `DEFAULT_ADMIN_PASSWORD` 时生成一次性随机口令
- [ ] 本地已有 `local` 账号若仍使用旧弱口令，登录后立即修改
- [x] `.env`、`backend/.env` 被 `.gitignore` 忽略
- [x] 当前 Git 历史未扫到明显密钥
- [ ] 在 GitHub 开启 Secret Scanning / Push Protection
- [ ] 在 GitHub 开启 Dependabot alerts 与 security updates
- [ ] 用 gitleaks / trufflehog 对完整历史再扫一遍
- [ ] 生产部署强制 HTTPS，修改 `APP_BASE_URL`

## C. 仓库与文档

- [x] README 增加许可证、open-core、安全、隐私说明
- [x] `SECURITY.md` / `CONTRIBUTING.md` / `CODE_OF_CONDUCT.md`
- [x] Issue / PR 模板、Dependabot 配置
- [x] `web/.env.example` 提供 `VITE_SOURCE_CODE_URL`
- [ ] README 改为真实仓库地址、补截图/GIF、架构图
- [ ] 补 CHANGELOG 的 `v0.1.0` 条目
- [ ] 确认 README 里不再出现内网地址、真实账号、个人路径
- [ ] 决定是否保留 `frontend/`、`archive/` 与历史大文件

## D. AGPL §13 源码提供

- [x] 页脚支持 `VITE_SOURCE_CODE_URL` 的“源码”入口
- [x] Dockerfile / docker-compose 支持构建参数
- [ ] 部署时设置真实的公开源码地址
- [ ] 验证未设置时页面不出现空链接
- [ ] 验证设置后“源码”链接可访问

## E. 发布流程

- [ ] 先在 GitHub 建 **private** 仓库，推送 `main`
- [ ] 在 private 仓库跑通 CI（backend/frontend/smoke）
- [ ] 用 `git archive` 或 clean clone 验证无 `.env`、无 `dist`、无 `data`
- [ ] 建 `v0.1.0` tag 与 Release Notes
- [ ] 确认商业授权联系方式可用
- [ ] 最后才切 Public；开启 branch protection
- [ ] 公开后监控 issue/security 报告

## F. 保留的未决项

以下不是代码错误，但公开前必须由人确认：

1. 版权方全称、商业授权邮箱、安全邮箱、行为准则邮箱。
2. 产品插画、截图、字体、公司包的素材/数据权利。
3. 是否把 `archive/sqlite-20261123/`、旧 `frontend/` 一并公开。
4. 学校多租户/SSO/私有题库是否进入企业版独立仓库。
