/**
 * 全局配置：后端地址与本地缓存键。
 * 正式发布：将 baseUrl 改为下面的 PROD_BASE_URL（真实 HTTPS 域名），并在微信公众平台
 * 配置该域名为 request 合法域名。
 * 本地联调：使用 LOCAL_BASE_URL，并在微信开发者工具「详情 → 本地设置」勾选
 * 「不校验合法域名、web-view（业务域名）、TLS 版本以及 HTTPS 证书」。
 * 注意：真机无法访问 127.0.0.1，真机联调请改用局域网 IP 或测试域名。
 */
const PROD_BASE_URL = 'https://your-host/';
const LOCAL_BASE_URL = 'http://192.168.x.x:8010/';

module.exports = {
  baseUrl: LOCAL_BASE_URL,
  prodBaseUrl: PROD_BASE_URL,
  tokenKey: 'teae.auth.token',
  userKey: 'teae.auth.user',
  pageSize: 10,
  version: '1.0.0'
};
