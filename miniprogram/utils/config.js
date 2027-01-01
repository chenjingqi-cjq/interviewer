/**
 * 全局配置：后端地址与本地缓存键。
 * 默认连本机后端，微信开发者工具模拟器可直接联调（详情 → 本地设置勾选
 * 「不校验合法域名、web-view、TLS 版本以及 HTTPS 证书」）。
 * 发版前把 DEFAULT_BASE_URL 改为实际可访问的 HTTPS 域名，并在微信公众平台
 * 配置 request 合法域名；真机无法访问 127.0.0.1。
 */
const DEFAULT_BASE_URL = 'http://127.0.0.1:8010/';
const BASE_URL_OVERRIDE_KEY = 'teae.dev.baseUrl';

function resolveBaseUrl() {
  try {
    const override = wx.getStorageSync(BASE_URL_OVERRIDE_KEY);
    if (override) {
      return String(override).replace(/\/+$/, '') + '/';
    }
  } catch (_error) {
    // Node 语法检查等没有 wx 的环境直接使用默认值。
  }
  return DEFAULT_BASE_URL;
}

module.exports = {
  baseUrl: resolveBaseUrl(),
  baseUrlOverrideKey: BASE_URL_OVERRIDE_KEY,
  tokenKey: 'teae.auth.token',
  userKey: 'teae.auth.user',
  pageSize: 10,
  version: '1.0.0'
};
