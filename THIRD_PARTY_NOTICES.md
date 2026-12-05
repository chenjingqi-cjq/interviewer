# 第三方声明

本项目包含或依赖以下第三方作品。各自仍受其原始许可证约束，AGPL-3.0 不改变这些条款。

## QR Code 生成

`web/src/vendor/qrcode.js`、`frontend/js/qrcode.js`

算法结构参考 **Nayuki QR Code generator library**：

- 项目：https://www.nayuki.io/page/qr-code-generator-library
- 许可证：MIT
- 版权：Copyright (c) 2018 Project Nayuki

```text
MIT License

Copyright (c) 2018 Project Nayuki

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 后端依赖

- FastAPI（MIT）
- Uvicorn（BSD-3-Clause）
- PyMySQL（MIT）
- Pydantic（MIT）
- 其他依赖以 `backend/requirements.txt` 与各包许可证为准

## 前端依赖

- Vue 3（MIT）
- Vue Router（MIT）
- Vite（MIT）
- 其他依赖以 `web/package.json` / `package-lock.json` 与各包许可证为准

## 字体

页面通过 Google Fonts 加载 Noto Serif SC / Inter，未在仓库内分发字体文件；字体本身遵循 SIL Open Font License 等上游许可。

## 产品插画

`web/public/hero-illustration.png` 由作者陈竞棋（chenjingqi-cjq）使用 DeepSeek 图像生成功能生成，未使用第三方图库或嵌入他人作品。使用时遵循生成工具的服务条款；该图当前未被页面引用。
