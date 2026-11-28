<h1 align="center">Seedream Image MCP</h1>

<p align="center">
  <a href="./README.md">简体中文</a>
  ·
  <strong>繁體中文</strong>
  ·
  <a href="./README.en.md">English</a>
</p>

<h3 align="center"><code>uvx seedream-image-mcp</code></h3>

<p align="center"><b>基於火山引擎 Seedream API 的 AI 圖像生成 MCP 工具。</b></p>

<div align="center">
  <img src="https://img.shields.io/github/v/release/tengmmvp/Seedream_MCP?display_name=tag&sort=semver&label=Release&style=for-the-badge&color=4C51BF" alt="Version"/>
  <img src="https://img.shields.io/pypi/v/seedream-image-mcp?label=PyPI&style=for-the-badge&color=F37720" alt="PyPI"/>
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB.svg?style=for-the-badge" alt="Python"/>
  <img src="https://img.shields.io/badge/License-MIT-2DA44E.svg?style=for-the-badge" alt="License"/>
  <a href="https://zread.ai/tengmmvp/Seedream_MCP">
    <img src="https://img.shields.io/badge/Ask_Zread-_.svg?style=for-the-badge&color=00b0aa&labelColor=000000&logo=data%3Aimage%2Fsvg%2Bxml%3Bbase64%2CPHN2ZyB3aWR0aD0iMTYiIGhlaWdodD0iMTYiIHZpZXdCb3g9IjAgMCAxNiAxNiIgZmlsbD0ibm9uZSIgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIj4KPHBhdGggZD0iTTQuOTYxNTYgMS42MDAxSDIuMjQxNTZDMS44ODgxIDEuNjAwMSAxLjYwMTU2IDEuODg2NjQgMS42MDE1NiAyLjI0MDFWNC45NjAxQzEuNjAxNTYgNS4zMTM1NiAxLjg4ODEgNS42MDAxIDIuMjQxNTYgNS42MDAxSDQuOTYxNTZDNS4zMTUwMiA1LjYwMDEgNS42MDE1NiA1LjMxMzU2IDUuNjAxNTYgNC45NjAxVjIuMjQwMUM1LjYwMTU2IDEuODg2NjQgNS4zMTUwMiAxLjYwMDEgNC45NjE1NiAxLjYwMDFaIiBmaWxsPSIjZmZmIi8%2BCjxwYXRoIGQ9Ik00Ljk2MTU2IDEwLjM5OTlIMi4yNDE1NkMxLjg4ODEgMTAuMzk5OSAxLjYwMTU2IDEwLjY4NjQgMS42MDE1NiAxMS4wMzk5VjEzLjc1OTlDMS42MDE1NiAxNC4xMTM0IDEuODg4MSAxNC4zOTk5IDIuMjQxNTYgMTQuMzk5OUg0Ljk2MTU2QzUuMzE1MDIgMTQuMzk5OSA1LjYwMTU2IDE0LjExMzQgNS42MDE1NiAxMy43NTk5VjExLjAzOTlDNS42MDE1NiAxMC42ODY0IDUuMzE1MDIgMTAuMzk5OSA0Ljk2MTU2IDEwLjM5OTlaIiBmaWxsPSIjZmZmIi8%2BCjxwYXRoIGQ9Ik0xMy43NTg0IDEuNjAwMUgxMS4wMzg0QzEwLjY4NSAxLjYwMDEgMTAuMzk4NCAxLjg4NjY0IDEwLjM5ODQgMi4yNDAxVjQuOTYwMUMxMC4zOTg0IDUuMzEzNTYgMTAuNjg1IDUuNjAwMSAxMS4wMzg0IDUuNjAwMUgxMy43NTg0QzE0LjExMTkgNS42MDAxIDE0LjM5ODQgNS4zMTM1NiAxNC4zOTg0IDQuOTYwMVYyLjI0MDFDMTQuMzk4NCAxLjg4NjY0IDE0LjExMTkgMS42MDAxIDEzLjc1ODQgMS42MDAxWiIgZmlsbD0iI2ZmZiIvPgo8cGF0aCBkPSJNNCAxMkwxMiA0TDQgMTJaIiBmaWxsPSIjZmZmIi8%2BCjxwYXRoIGQ9Ik00IDEyTDEyIDQiIHN0cm9rZT0iI2ZmZiIgc3Ryb2tlLXdpZHRoPSIxLjUiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCIvPgo8L3N2Zz4K&logoColor=ffffff" alt="Ask Zread"/>
  </a>
  <br><br>
  <img src="https://raw.githubusercontent.com/tengmmvp/img2code/main/img/seedream-image-mcp.jpeg" alt="Seedream MCP" width="100%"/>
</div>

---

<details>
<summary>本專案由 智譜 GLM Coding Plan 提供支援</summary>

<div align="center">
  <a href="https://www.bigmodel.cn/invite?icode=DGfqlMKwV%2BAThYQ7VC85PnHEaazDlIZGj9HxftzTbt4%3D">
    <img src="https://raw.githubusercontent.com/tengmmvp/img2code/main/img/zhipu-glm-coding-plan-26-9-9.png" alt="Powered by 智譜 GLM Coding Plan · 智譜編碼套餐" />
  </a>
</div>

</details>

---

## 📑 目錄

<table align="center">
  <tr>
    <td><a href="#-快速安裝">⚡ 快速安裝</a></td>
    <td><a href="#-用戶端設定">🔧 用戶端設定</a></td>
    <td><a href="#️-web-操作台">🖥️ Web 操作台</a></td>
    <td><a href="#️-可用工具">🛠️ 可用工具</a></td>
  </tr>
  <tr>
    <td><a href="#-模型能力">📐 模型能力</a></td>
    <td><a href="#-模型價格">💰 模型價格</a></td>
    <td><a href="#-可用資源">📦 可用資源</a></td>
    <td><a href="#-agent-skills">🧠 Agent Skills</a></td>
  </tr>
  <tr>
    <td><a href="#-風格預設">🎭 風格預設</a></td>
    <td><a href="#️-啟動參數">⚙️ 啟動參數</a></td>
    <td><a href="#-環境變數設定">🔑 環境變數設定</a></td>
    <td><a href="#-常見問題">❓ 常見問題</a></td>
  </tr>
  <tr>
    <td><a href="#-本地開發">🧪 本地開發</a></td>
    <td><a href="#-貢獻者">👥 貢獻者</a></td>
    <td><a href="#-授權條款">📄 授權條款</a></td>
  </tr>
</table>

## ⚡ 快速安裝

### 1. 前置準備

安裝 [uv](https://docs.astral.sh/uv/)，安裝後即可直接使用 `uvx` 指令：

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

在[火山引擎控制台](https://ark.volcengine.com/region:cn-beijing/apiKey)取得 API 金鑰，透過環境變數 `ARK_API_KEY` 提供。

### 2. 一鍵啟動

```bash
# 透過環境變數提供金鑰（推薦）
ARK_API_KEY=your_api_key_here uvx seedream-image-mcp

# 也可明確指定模型、尺寸等執行參數
ARK_API_KEY=your_api_key_here uvx seedream-image-mcp --model doubao-seedream-5.0-pro --default-size 1.5K
```

`uvx` 會自動從 [PyPI](https://pypi.org/project/seedream-image-mcp/) 拉取最新版本並在隔離環境中執行——無需 clone 儲存庫、無需手動建立虛擬環境、無需安裝相依套件。

### 3. 選用：Docker Compose

```bash
# 下載 docker-compose.yml
curl -O https://raw.githubusercontent.com/tengmmvp/Seedream_MCP/main/docker-compose.yml

# 選用：參照 .env.example 建立 .env，compose 自動讀取其中變數，免去下行命令的環境變數前置

# Linux 需先建立屬主為 1000 的資料目錄，Docker Desktop 不受影響
mkdir -p .seedream && chown 1000:1000 .seedream

# 啟動服務
ARK_API_KEY=your_api_key_here SEEDREAM_HTTP_AUTH_TOKEN=your_token_here docker compose up -d
```

服務以 streamable-http 傳輸監聽容器內 `8000` 連接埠，MCP 端點路徑為 `/mcp`；宿主機映射連接埠由 `SEEDREAM_HTTP_PORT` 控制，預設 8000。連接埠映射預設僅綁定回環位址 `127.0.0.1`，需從其他裝置直連時，把 docker-compose.yml 改為 `0.0.0.0:${SEEDREAM_HTTP_PORT:-8000}:8000` 或指定宿主機網卡位址。映射一旦改為 `0.0.0.0`，服務即暴露給網路，`SEEDREAM_HTTP_AUTH_TOKEN` 會以明文 HTTP 在網路上傳輸；此時必須將服務置於 TLS 反向代理之後，或經 `SEEDREAM_EXTRA_CLI_ARGS` 向容器提供 TLS 憑證參數，無 TLS 禁止對外暴露。

終端用戶標識預設按機器名與使用者名稱派生，容器部署下會隨容器重建漂移；需要固定標識時在 `.env` 中設定 `SEEDREAM_SAFETY_IDENTIFIER`（見 `.env.example`）。

用戶端接入設定以 Claude Desktop 為例，其他支援 streamable-http 的用戶端同理：

```json
{
  "mcpServers": {
    "seedream-image-mcp": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <token>"
      }
    }
  }
}
```

`<token>` 為佔位符，須與伺服器端環境變數 `SEEDREAM_HTTP_AUTH_TOKEN` 一致；若經 TLS 反向代理或容器內 TLS 暴露，`url` 改用 `https://` 形態（如 `https://mcp.example.com/mcp`）。靜態令牌鑑權不提供 OAuth 受保護資源元資料發現，標準 OAuth 客戶端需手動配置認證。

## 🔧 用戶端設定

> [!WARNING]
> 推薦透過 `env` 注入 `ARK_API_KEY`，避免把金鑰寫進 `args`：命令列參數會出現在行程清單中，存在洩漏風險。

以下均為 stdio 本機行程形態，統一經 `uvx` 執行（見[快速安裝](#-快速安裝)）。

### Zcode

經 Zcode 設定中的 MCP 伺服器管理介面新增，或直接編輯使用者層級 `~/.zcode/cli/config.json`（工作區層級為 `<專案根>/.zcode/config.json`）：

```json
{
  "mcp": {
    "servers": {
      "seedream-image-mcp": {
        "command": "uvx",
        "args": ["seedream-image-mcp"],
        "env": { "ARK_API_KEY": "your_api_key_here" }
      }
    }
  }
}
```

### Claude Code

一條命令完成註冊：

```bash
claude mcp add seedream-image-mcp --env ARK_API_KEY=your_api_key_here -- uvx seedream-image-mcp
```

<details>
<summary><b>其他用戶端設定</b>（Claude Desktop · Cline · Codex · OpenCode）</summary>

### Claude Desktop

編輯 `claude_desktop_config.json`：

```json
{
  "mcpServers": {
    "seedream-image-mcp": {
      "command": "uvx",
      "args": ["seedream-image-mcp"],
      "env": { "ARK_API_KEY": "your_api_key_here" }
    }
  }
}
```

### Cline

編輯 Cline 的 MCP 設定 JSON（CLI 為 `~/.cline/mcp.json`，IDE 擴充功能經「MCP Servers → Configure」開啟）。Cline 啟動的 MCP 行程取不到使用者環境變數，`ARK_API_KEY` 無法依賴環境變數注入，須經設定檔或命令列參數等其他方式傳入，本例經設定的 `env` 欄位：

```json
{
  "mcpServers": {
    "seedream-image-mcp": {
      "command": "uvx",
      "args": ["seedream-image-mcp"],
      "env": { "ARK_API_KEY": "your_api_key_here" }
    }
  }
}
```

### Codex

編輯 `~/.codex/config.toml`：

```toml
[mcp_servers.seedream-image-mcp]
command = "uvx"
args = ["seedream-image-mcp"]

[mcp_servers.seedream-image-mcp.env]
ARK_API_KEY = "your_api_key_here"
```

### OpenCode

編輯 `opencode.json`（全域為 `~/.config/opencode/opencode.json`，也可置於專案根目錄）：

```json
{
  "mcp": {
    "seedream-image-mcp": {
      "type": "local",
      "command": ["uvx", "seedream-image-mcp"],
      "environment": { "ARK_API_KEY": "your_api_key_here" }
    }
  }
}
```

### 其他用戶端

凡支援 `mcpServers` 標準 stdio 結構（`command` + `args` + `env`）的用戶端，均可使用 Claude Desktop 同款設定。以 Cursor 為例，在專案根目錄建立 `.cursor/mcp.json`：

```json
{
  "mcpServers": {
    "seedream-image-mcp": {
      "command": "uvx",
      "args": ["seedream-image-mcp"],
      "env": { "ARK_API_KEY": "your_api_key_here" }
    }
  }
}
```

</details>

> [!NOTE]
> 需要指定模型/尺寸時，附加到 `args`，例如 `["seedream-image-mcp", "--model", "doubao-seedream-5.0-pro"]`。

設定後重啟對應用戶端即可使用。

## 🖥️ Web 操作台

不使用 MCP 用戶端的使用者也可以直接透過網頁操作：以 `--web` 旗標（或環境變數 `SEEDREAM_WEB_ENABLED=true`）啟動 streamable-http 傳輸後，瀏覽器開啟 `http://127.0.0.1:8000/web` 即可使用文生圖、圖生圖、多圖融合、組圖生成、圖層拆分與歷史圖庫。預設關閉，stdio 傳輸與未開啟時不暴露任何 Web 端點。

```bash
ARK_API_KEY=your_api_key_here uvx seedream-image-mcp --transport streamable-http --web --auth-token your_token_here
```

鑑權方式：網頁本身無需權杖即可開啟；網頁的功能介面在部署設定了權杖時需要驗證——在頁面中輸入後權杖僅存於目前分頁的工作階段，關閉分頁即失效，下次使用需重新輸入，不會出現在網址中。僅本機使用且未設定權杖時，全程無需輸入任何東西，介面也只接受來自本頁面與本機程式的請求。

上傳較大的圖片（如參考圖）時，伺服器會限制同時處理的大型上傳數量，並為每次上傳計時——這些開箱即用，無需設定。只有當網路較慢、頻繁遇到 408 錯誤時，才需要在環境變數中調大 `SEEDREAM_BODY_READ_TIMEOUT`（預設 300 秒）。

## 🛠️ 可用工具

<details>
<summary><b>1. <code>text_to_image</code></b> — 文生圖</summary>

根據文字提示詞生成圖像。該工具呼叫外部計費 API、在本機產出檔案，非唯讀。

**參數：**

- `prompt` (必要) - 圖像生成的文字提示詞，建議不超過 300 個漢字或 600 個英文單字
- `optimize_prompt_options` (選用) - 提示詞最佳化選項，支援 mode: "standard" 或 "fast"
- `size` (選用) - 圖像尺寸：`1K`、`1.5K`、`2K`、`3K`、`4K` 或 `<寬>x<高>` 像素值，預設使用設定檔值，需與所選模型相容
- `background` (選用) - 透明通道：`transparent` 生成透明背景圖（與 `output_format=jpeg` 互斥）、`opaque` 生成常規圖或 `auto` 由模型按提示詞與輸出格式自動判斷
- `watermark` (選用) - 是否新增浮水印，預設使用設定檔值（預設 false）
- `tools` (選用) - 模型工具設定，例如 `[{"type":"web_search"}]` 開啟連網搜尋
- `output_format` (選用) - 輸出檔案格式，可選 `jpeg` 或 `png`，預設不指定，由 API 按模型預設處理
- `response_format` (選用) - 回應格式：`url`或`b64_json`，預設`url`
- `stream` (選用) - 是否啟用串流輸出，預設`false`；開啟時 `request_count` 須為 1
- `request_count` (選用) - 同一提示並行發起的獨立生成次數，每次各產出一張圖，範圍 1-10，預設 1
- `parallelism` (選用) - 並行度上限，範圍 1-10，預設 `min(request_count, 10)`，不得超過 `request_count`，一般無需手動指定
- `auto_save` (選用) - 是否自動儲存到本地，預設使用全域設定（預設 true）
- `save_path` (選用) - 自訂儲存目錄路徑
- `custom_name` (選用) - 自訂檔名前置詞

**呼叫範例：**

```json
{
  "name": "text_to_image",
  "arguments": {
    "prompt": "水彩风格的江南水乡，清晨薄雾"
  }
}
```

</details>

<details>
<summary><b>2. <code>image_to_image</code></b> — 圖文生圖</summary>

根據輸入圖像和文字提示生成新圖像。該工具呼叫外部計費 API、在本機產出檔案，非唯讀。

**參數：**

- `prompt` (必要) - 圖像修改要求或風格轉換指令，建議不超過 300 個漢字或 600 個英文單字
- `optimize_prompt_options` (選用) - 提示詞最佳化選項，支援 mode: "standard" 或 "fast"
- `image` (必要) - 輸入圖像，支援圖像 URL、本地檔案路徑或 Base64 圖片資料；本地檔案路徑須在讀取範圍內，其中相對路徑僅限圖片儲存目錄內
- `size` (選用) - 圖像尺寸：`1K`、`1.5K`、`2K`、`3K`、`4K` 或 `<寬>x<高>` 像素值，預設使用設定檔值，需與所選模型相容
- `background` (選用) - 透明通道：`transparent` 生成透明背景圖（與 `output_format=jpeg` 互斥）、`opaque` 生成常規圖或 `auto` 由模型按提示詞與輸出格式自動判斷
- `watermark` (選用) - 是否新增浮水印，預設使用設定檔值（預設 false）
- `tools` (選用) - 模型工具設定，例如 `[{"type":"web_search"}]` 開啟連網搜尋
- `output_format` (選用) - 輸出檔案格式，可選 `jpeg` 或 `png`，預設不指定，由 API 按模型預設處理
- `response_format` (選用) - 回應格式：`url`或`b64_json`，預設`url`
- `stream` (選用) - 是否啟用串流輸出，預設`false`；開啟時 `request_count` 須為 1
- `request_count` (選用) - 同一提示並行發起的獨立生成次數，每次各產出一張圖，範圍 1-10，預設 1
- `parallelism` (選用) - 並行度上限，範圍 1-10，預設 `min(request_count, 10)`，不得超過 `request_count`，一般無需手動指定
- `auto_save` (選用) - 是否自動儲存到本地，預設使用全域設定（預設 true）
- `save_path` (選用) - 自訂儲存目錄路徑
- `custom_name` (選用) - 自訂檔名前置詞

**呼叫範例：**

```json
{
  "name": "image_to_image",
  "arguments": {
    "prompt": "把这张人像照片转换为吉卜力动画风格",
    "image": "2026-08-15/image_to_image/portrait.jpeg"
  }
}
```

</details>

<details>
<summary><b>3. <code>multi_image_fusion</code></b> — 多圖融合</summary>

將多張圖像融合生成新圖像。該工具呼叫外部計費 API、在本機產出檔案，非唯讀。

**參數：**

- `prompt` (必要) - 圖像融合要求或風格指令，建議不超過 300 個漢字或 600 個英文單字
- `optimize_prompt_options` (選用) - 提示詞最佳化選項，支援 mode: "standard" 或 "fast"
- `image` (必要) - 輸入圖像（2-14 張），每張支援圖像 URL、本地檔案路徑或 Base64 圖片資料；本地檔案路徑須在讀取範圍內，其中相對路徑僅限圖片儲存目錄內
- `size` (選用) - 圖像尺寸：`1K`、`1.5K`、`2K`、`3K`、`4K` 或 `<寬>x<高>` 像素值，預設使用設定檔值，需與所選模型相容
- `background` (選用) - 透明通道：`transparent` 生成透明背景圖（與 `output_format=jpeg` 互斥）、`opaque` 生成常規圖或 `auto` 由模型按提示詞與輸出格式自動判斷
- `watermark` (選用) - 是否新增浮水印，預設使用設定檔值（預設 false）
- `tools` (選用) - 模型工具設定，例如 `[{"type":"web_search"}]` 開啟連網搜尋
- `output_format` (選用) - 輸出檔案格式，可選 `jpeg` 或 `png`，預設不指定，由 API 按模型預設處理
- `response_format` (選用) - 回應格式：`url`或`b64_json`，預設`url`
- `stream` (選用) - 是否啟用串流輸出，預設`false`；開啟時 `request_count` 須為 1
- `request_count` (選用) - 同一提示並行發起的獨立生成次數，每次各產出一張圖，範圍 1-10，預設 1
- `parallelism` (選用) - 並行度上限，範圍 1-10，預設 `min(request_count, 10)`，不得超過 `request_count`，一般無需手動指定
- `auto_save` (選用) - 是否自動儲存到本地，預設使用全域設定（預設 true）
- `save_path` (選用) - 自訂儲存目錄路徑
- `custom_name` (選用) - 自訂檔名前置詞

**呼叫範例：**

```json
{
  "name": "multi_image_fusion",
  "arguments": {
    "prompt": "把两张人像融合为一张双人合影，影棚灯光",
    "image": [
      "2026-08-15/multi_image_fusion/person_a.jpeg",
      "2026-08-15/multi_image_fusion/person_b.jpeg"
    ]
  }
}
```

</details>

<details>
<summary><b>4. <code>sequential_generation</code></b> — 組圖輸出</summary>

連續生成多張圖像，支援文生組圖、單圖生組圖、多圖生組圖。該工具呼叫外部計費 API、在本機產出檔案，非唯讀。

**參數：**

- `prompt` (必要) - 圖像生成的文字提示詞，應明確指明生成數量與內容，建議不超過 300 個漢字或 600 個英文單字
- `optimize_prompt_options` (選用) - 提示詞最佳化選項，支援 mode: "standard" 或 "fast"
- `image` (選用) - 參考圖像（最多 14 張，且參考圖數量與生成數量之和不超過 15），每張支援圖像 URL、本地檔案路徑或 Base64 圖片資料；本地檔案路徑須在讀取範圍內，其中相對路徑僅限圖片儲存目錄內
- `sequential_image_generation_options` (選用) - 組圖設定物件：`max_images` 為最大生成圖像數量，範圍 1-15，預設 15，提供參考圖時預設自動扣減為 15 減參考圖數量
- `size` (選用) - 圖像尺寸：`1K`、`1.5K`、`2K`、`3K`、`4K` 或 `<寬>x<高>` 像素值，預設使用設定檔值，需與所選模型相容
- `background` (選用) - 透明通道：`transparent` 生成透明背景圖（與 `output_format=jpeg` 互斥）、`opaque` 生成常規圖或 `auto` 由模型按提示詞與輸出格式自動判斷
- `watermark` (選用) - 是否新增浮水印，預設使用設定檔值（預設 false）
- `tools` (選用) - 模型工具設定，例如 `[{"type":"web_search"}]` 開啟連網搜尋
- `output_format` (選用) - 輸出檔案格式，可選 `jpeg` 或 `png`，預設不指定，由 API 按模型預設處理
- `response_format` (選用) - 回應格式：`url`或`b64_json`，預設`url`
- `stream` (選用) - 是否啟用串流輸出，預設`false`；開啟時 `request_count` 須為 1
- `request_count` (選用) - 同一提示並行發起的獨立生成次數，每次各產出一組圖片，組內圖片數量由模型按提示詞決定，最多 `sequential_image_generation_options.max_images` 張，範圍 1-10，預設 1
- `parallelism` (選用) - 並行度上限，範圍 1-10，預設 `min(request_count, 10)`，不得超過 `request_count`，一般無需手動指定
- `auto_save` (選用) - 是否自動儲存到本地，預設使用全域設定（預設 true）
- `save_path` (選用) - 自訂儲存目錄路徑
- `custom_name` (選用) - 自訂檔名前置詞

**呼叫範例：**

```json
{
  "name": "sequential_generation",
  "arguments": {
    "prompt": "四格漫画：一只柴犬的一天，起床、吃饭、散步、睡觉"
  }
}
```

</details>

<details>
<summary><b>5. <code>layer_decompose</code></b> — 圖層拆分</summary>

將單張圖片拆解為 1 張底圖與多個帶透明通道的 PNG 圖層，圖層條目額外回傳 `z_index`、`name`、`description`、`bounding_box` 欄位；`output_format` 僅控制底圖格式，圖層恆為 PNG。該工具呼叫外部計費 API、在本機產出檔案，非唯讀。

**參數：**

- `prompt` (選用) - 圖層拆分意圖，建議不超過 300 個漢字或 600 個英文單字；缺省時由模型自動識別圖片主要元素並拆分
- `optimize_prompt_options` (選用) - 提示詞最佳化選項，支援 mode: "standard" 或 "fast"
- `image` (必要) - 輸入圖像，支援圖像 URL、本地檔案路徑或 Base64 圖片資料；本地檔案路徑須在讀取範圍內，其中相對路徑僅限圖片儲存目錄內
- `layer_decomposition_options` (選用) - 拆分設定物件：`max_images` 為含底圖的最大產出圖片數，範圍 2-100，預設 30；`text_recognition` 開啟後對規整文字圖層回傳富文本 OCR 結果。未指定時由 API 按官方預設取值
- `size` (選用) - 輸出尺寸，僅支援解析度檔位或 `auto`（按輸入圖尺寸與寬高比自適應，未指定時的預設值）；檔位需與所選模型相容
- `watermark` (選用) - 是否新增浮水印，預設使用設定檔值（預設 false）
- `tools` (選用) - 模型工具設定，例如 `[{"type":"web_search"}]` 開啟連網搜尋
- `output_format` (選用) - 底圖輸出格式，可選 `jpeg` 或 `png`，預設不指定，由 API 按模型預設處理
- `response_format` (選用) - 回應格式：`url`或`b64_json`，預設`url`
- `stream` (選用) - 是否啟用串流輸出，預設`false`；開啟時 `request_count` 須為 1
- `request_count` (選用) - 同一提示並行發起的獨立生成次數，每次各產出一次拆分結果，範圍 1-10，預設 1
- `parallelism` (選用) - 並行度上限，範圍 1-10，預設 `min(request_count, 10)`，不得超過 `request_count`，一般無需手動指定
- `auto_save` (選用) - 是否自動儲存到本地，預設使用全域設定（預設 true）
- `save_path` (選用) - 自訂儲存目錄路徑
- `custom_name` (選用) - 自訂檔名前置詞

**呼叫範例：**

```json
{
  "name": "layer_decompose",
  "arguments": {
    "image": "2026-08-15/image_to_image/poster.png",
    "layer_decomposition_options": {
      "max_images": 50,
      "text_recognition": true
    }
  }
}
```

</details>

<details>
<summary><b>6. <code>browse_images</code></b> — 圖片瀏覽</summary>

瀏覽工作區中的圖片檔案，取得檔案路徑用於圖像生成。該工具唯讀、冪等、不存取網路。

**參數：**

- `directory` (選用) - 要瀏覽的目錄路徑，預設瀏覽圖片儲存目錄；相對路徑僅限圖片儲存目錄內，絕對路徑須在讀取範圍內。返回的條目為絕對路徑，可直接作為參考圖路徑
- `recursive` (選用) - 是否遞迴搜尋子目錄，預設`true`
- `max_depth` (選用) - 最大搜尋深度，範圍 1-10，預設 3
- `limit` (選用) - 回傳的最大檔案數量，範圍 1-200，預設 50
- `offset` (選用) - 分頁偏移量（0-100000，從第幾張開始回傳），搭配 `limit` 翻頁，預設 0
- `format_filter` (選用) - 篩選特定圖片格式，如`['.jpeg', '.png']`
- `show_details` (選用) - 是否顯示詳細檔案資訊，預設`false`

**呼叫範例：**

```json
{
  "name": "browse_images",
  "arguments": {}
}
```

</details>

<details>
<summary><b>7. <code>get_model_info</code></b> — 模型資訊</summary>

查詢目前設定模型的能力快照，供呼叫生成工具前確認參數支援情況。該工具唯讀、不存取網路。

**回傳欄位：**

- `model_id` - 目前設定的模型 ID
- `display_name` - 家族展示名，未識別家族時為 null
- `aliases` - 目前模型的全部可用別名
- `family` - 模型家族；未識別的模型為 `unknown`，生成參數能力按全放行兜底
- `capabilities` - 提示詞優化檔位、參考圖上限、圖層拆分、圖層拆分設定與富文本 OCR、透明背景、透明通道取值、尺寸檔位與像素區間，以及 `output_format`、`stream`、`web_search`、`sequential_generation`、`safety_identifier` 各項支援情況

**呼叫範例：**

```json
{
  "name": "get_model_info",
  "arguments": {}
}
```

</details>

## 📐 模型能力

各模型支援的能力與參數範圍不同，選擇模型時請留意：

<table align="center">
  <tr>
    <th style="text-align: center">對比維度</th>
    <th style="text-align: center">5.5</th>
    <th style="text-align: center">5.0 Pro</th>
    <th style="text-align: center">5.0 / 5.0 Lite</th>
    <th style="text-align: center">5.0 Flash</th>
    <th style="text-align: center">4.5</th>
    <th style="text-align: center">4.0</th>
  </tr>
  <tr>
    <td>文生圖 / 圖生圖 / 多圖生圖</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
  </tr>
  <tr>
    <td>組圖生成</td>
    <td style="text-align: center">暫不支援</td>
    <td style="text-align: center">暫不支援</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">暫不支援</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
  </tr>
  <tr>
    <td>連網搜尋</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
  </tr>
  <tr>
    <td>串流輸出</td>
    <td style="text-align: center">暫不支援</td>
    <td style="text-align: center">暫不支援</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">暫不支援</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
  </tr>
  <tr>
    <td>輸出格式</td>
    <td style="text-align: center">png, jpeg</td>
    <td style="text-align: center">png, jpeg</td>
    <td style="text-align: center">png, jpeg</td>
    <td style="text-align: center">png, jpeg</td>
    <td style="text-align: center">jpeg</td>
    <td style="text-align: center">jpeg</td>
  </tr>
  <tr>
    <td>圖層拆分</td>
    <td style="text-align: center">✓（1+99）</td>
    <td style="text-align: center">✓（1+16）</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✓（1+16）</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
  </tr>
  <tr>
    <td>富文本 OCR</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
  </tr>
  <tr>
    <td>透明背景</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
  </tr>
  <tr>
    <td>文生透明圖</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
  </tr>
  <tr>
    <td>原生 RGBA 透明圖</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
  </tr>
  <tr>
    <td>提示詞優化模式</td>
    <td style="text-align: center">標準模式</td>
    <td style="text-align: center">標準模式, 極速模式</td>
    <td style="text-align: center">標準模式</td>
    <td style="text-align: center">標準模式</td>
    <td style="text-align: center">標準模式</td>
    <td style="text-align: center">標準模式, 極速模式</td>
  </tr>
  <tr>
    <td>提示詞語言</td>
    <td style="text-align: center">中英及另外 13 種語言</td>
    <td style="text-align: center">中英及另外 13 種語言</td>
    <td style="text-align: center">中英</td>
    <td style="text-align: center">中英及另外 13 種語言</td>
    <td style="text-align: center">中英</td>
    <td style="text-align: center">中英</td>
  </tr>
  <tr>
    <td>終端用戶標識</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✓</td>
    <td style="text-align: center">✗</td>
    <td style="text-align: center">✗</td>
  </tr>
  <tr>
    <td>解析度選項</td>
    <td style="text-align: center">1K / 1.5K / 2K</td>
    <td style="text-align: center">1K / 1.5K / 2K</td>
    <td style="text-align: center">2K / 3K / 4K</td>
    <td style="text-align: center">1K / 1.5K / 2K</td>
    <td style="text-align: center">2K / 4K</td>
    <td style="text-align: center">1K / 2K / 4K</td>
  </tr>
  <tr>
    <td>參考圖上限</td>
    <td style="text-align: center">10 張</td>
    <td style="text-align: center">10 張</td>
    <td style="text-align: center">14 張</td>
    <td style="text-align: center">10 張</td>
    <td style="text-align: center">14 張</td>
    <td style="text-align: center">14 張</td>
  </tr>
</table>

> [!TIP]
> **提示**：預設模型為 **doubao-seedream-5.5**，各模型能力差異與切換建議見上表。

## 💰 模型價格

各模型按張計費，單價如下：

<table align="center">
  <tr>
    <th style="text-align: center">模型</th>
    <th style="text-align: center">輸入圖單價（元/張）</th>
    <th style="text-align: center">輸出圖單價（元/張）</th>
  </tr>
  <tr>
    <td>5.5</td>
    <td style="text-align: center">0.05</td>
    <td style="text-align: center">1.5K 及以下 0.13，1.5K 以上 0.23</td>
  </tr>
  <tr>
    <td>5.0 Pro</td>
    <td style="text-align: center">首張免費，第 2 張起 0.02</td>
    <td style="text-align: center">單圖生成：1.5K 及以下 0.30，1.5K 以上 0.60<br>圖層拆分：1.5K 及以下 0.15，1.5K 以上 0.30</td>
  </tr>
  <tr>
    <td>5.0 / 5.0 Lite</td>
    <td style="text-align: center">免費</td>
    <td style="text-align: center">0.22</td>
  </tr>
  <tr>
    <td>5.0 Flash</td>
    <td style="text-align: center">免費</td>
    <td style="text-align: center">0.12</td>
  </tr>
  <tr>
    <td>4.5</td>
    <td style="text-align: center">免費</td>
    <td style="text-align: center">0.25</td>
  </tr>
  <tr>
    <td>4.0</td>
    <td style="text-align: center">免費</td>
    <td style="text-align: center">0.20</td>
  </tr>
</table>

> [!NOTE]
> **計費說明**：因審核等原因未成功輸出的圖片不計費；組圖按實際生成的圖片數量計費；5.0 Pro 圖層拆分按每個圖層實際像素檔位單獨計費，像素檔以 261 萬像素（約 1.5K）劃界。本文價格為參考刊例，完整計費邏輯與最新單價以 [火山方舟模型價格](https://ark.volcengine.com/region:cn-beijing/docs/ark/model-pricing) 為準。

## 📦 可用資源

除工具外，伺服器還公開以下 MCP 資源供用戶端讀取執行時資訊：

<table align="center">
  <tr>
    <th style="text-align: center">資源 URI</th>
    <th style="text-align: center">說明</th>
  </tr>
  <tr>
    <td><code>seedream://workspace/roots</code></td>
    <td>當前生效的工作區根：用戶端授權的 MCP Roots，未宣告時回退環境配置的工作目錄。為參數化資源，部分用戶端的資源列表不直接展示，按 URI 讀取即可。</td>
  </tr>
  <tr>
    <td><code>seedream://server/info</code></td>
    <td>伺服器名稱、版本與目前生效設定摘要。</td>
  </tr>
  <tr>
    <td><code>seedream://models/info</code></td>
    <td>各模型別名與能力宣告：支援的尺寸檔位、像素範圍、參考圖上限、輸出格式/工具/串流等能力，供用戶端按需選擇模型。</td>
  </tr>
  <tr>
    <td><code>skill://seedream-image-generation/SKILL.md</code></td>
    <td>Agent Skill 主檔案：圖像生成指南入口，內文含工具速查、模型差異與參數規則。</td>
  </tr>
  <tr>
    <td><code>skill://seedream-image-generation/references/{+path}</code></td>
    <td>Agent Skill 參考檔案範本：多步工作流與故障排查，按需讀取。</td>
  </tr>
</table>

## 🧠 Agent Skills

伺服器隨包分發 [Agent Skills](https://agentskills.io) 開放標準技能目錄，為 AI 用戶端提供圖像生成的完整方法論，兩種方式可用：

- **資源自動發現**：用戶端直接讀取上表 `skill://` 資源，主檔案常駐資源清單，參考檔案按需讀取
- **手動安裝**：將包內 `seedream_mcp/skills/seedream-image-generation/` 整目錄拷貝到用戶端技能目錄，例如 Claude Code 的 `~/.claude/skills/`

```bash
python -c "import pathlib, shutil, seedream_mcp; src = pathlib.Path(seedream_mcp.__file__).parent / 'skills' / 'seedream-image-generation'; shutil.copytree(src, pathlib.Path.home() / '.claude' / 'skills' / 'seedream-image-generation', dirs_exist_ok=True)"
```

技能目錄包含以下檔案：

<table align="center">
  <tr>
    <th style="text-align: center">檔案</th>
    <th style="text-align: center">內容</th>
  </tr>
  <tr>
    <td><code>SKILL.md</code></td>
    <td>生成指南主檔案：工具速查、模型差異、提示詞寫法、參數規則</td>
  </tr>
  <tr>
    <td><code>references/workflows.md</code></td>
    <td>多步工作流：連環畫端到端、圖層拆分與再合成、風格一致性迭代</td>
  </tr>
  <tr>
    <td><code>references/troubleshooting.md</code></td>
    <td>故障排查：錯誤碼對策、常見失敗模式、輸入與配額限制</td>
  </tr>
</table>

## 🎭 風格預設

伺服器內建以下 MCP 提示詞範本，一鍵產生指定風格的文生圖 prompt，可透過 `subject` 參數指定畫面主題：

<table align="center">
  <tr>
    <th style="text-align: center">Prompt 名稱</th>
    <th style="text-align: center">風格</th>
    <th style="text-align: center">預設主題</th>
  </tr>
  <tr>
    <td><code>seedream_style_anime</code></td>
    <td>日系動漫風格，賽璐珞上色，鮮豔飽和色彩</td>
    <td>一個女孩站在櫻花樹下</td>
  </tr>
  <tr>
    <td><code>seedream_style_realistic</code></td>
    <td>寫實攝影風格，高畫質細節，自然光影</td>
    <td>城市夜景</td>
  </tr>
  <tr>
    <td><code>seedream_style_watercolor</code></td>
    <td>水彩畫風格，柔和暈染，通透色彩</td>
    <td>山間小屋</td>
  </tr>
  <tr>
    <td><code>seedream_style_oil_painting</code></td>
    <td>油畫風格，厚重筆觸，豐富層次</td>
    <td>海邊夕陽</td>
  </tr>
</table>

## ⚙️ 啟動參數

```bash
# 設定來源
--config-file TEXT                                 # .env 設定檔路徑，留空視同未指定；指定後不再讀取專案根與目前目錄的 .env

# 必要設定
--api-key TEXT                                     # API 金鑰（推薦使用環境變數 ARK_API_KEY；命令列傳入會留在行程清單與 shell 歷史中）

# 模型與端點
--model [doubao-seedream-5.5|doubao-seedream-5.0-pro|doubao-seedream-5.0|doubao-seedream-5.0-lite|doubao-seedream-5.0-flash|doubao-seedream-4.5|doubao-seedream-4.0]
                                                 # 模型選擇；完整 Model ID 或 Endpoint ID 經 SEEDREAM_MODEL_ID 傳入 (預設: doubao-seedream-5.5)
--base-url TEXT                                    # 模型 API 端點 URL（須 https，http 需設 SEEDREAM_ALLOW_HTTP_BASE_URL=true 豁免）

# 生成請求行為
--default-size [1K|1.5K|2K|3K|4K|<寬>x<高>]        # 預設生成尺寸，需與所選模型相容 (預設: 2K)
--watermark                                        # 啟用浮水印
--no-watermark                                     # 關閉浮水印

# 日誌
--log-level [DEBUG|INFO|WARNING|ERROR|CRITICAL]    # 日誌層級 (預設: INFO)

# 傳輸與 Web
--transport [stdio|streamable-http]                # MCP 傳輸方式 (預設: stdio)
--host TEXT                                        # streamable-http 監聽位址 (預設: 127.0.0.1；繫結非回環位址必須設定鑑權權杖與 TLS，否則拒絕啟動)
--port INTEGER                                     # streamable-http 監聽連接埠 (預設: 8000，範圍 1-65535)
--auth-token TEXT                                  # Bearer 鑑權權杖 (非回環繫結必須設定；推薦使用 SEEDREAM_HTTP_AUTH_TOKEN)
--ssl-certfile TEXT                                # TLS 憑證檔案 (非回環繫結必須設定，與 --ssl-keyfile 成對)
--ssl-keyfile TEXT                                 # TLS 私鑰檔案 (與 --ssl-certfile 成對)
--insecure-allow-non-tls                           # 允許非回環明文執行 (僅受信任反向代理終結 TLS 場景)
--stateless                                        # 無狀態模式，僅影響帶交握工作階段的舊規範修訂用戶端，代價是失去反向通道 (預設關閉)
--web                                              # 開啟 Web 操作台，瀏覽器存取 /web 直接使用 (預設關閉；未傳入時按 SEEDREAM_WEB_ENABLED 解析)
--no-web                                           # 關閉 Web 操作台，覆蓋 SEEDREAM_WEB_ENABLED 的開啟設定
--version                                          # 印出版本號並退出
```

> [!IMPORTANT]
> **安全提示**：`localhost` 不被視為回環位址，須按非回環位址要求設定 Bearer 鑑權權杖與 TLS，未設定則拒絕啟動；如需免鑑權使用回環位址，請改繫結 `127.0.0.1` 或 `::1`。非回環繫結預設按該位址校驗 Host 與 Origin 標頭以防 DNS rebinding；萬用繫結（`0.0.0.0`/`::`）無法預知存取位址，校驗預設關閉，等效防護由強制 Bearer 鑑權承擔，設定 `SEEDREAM_HTTP_ALLOWED_HOSTS` 可啟用校驗。跨源瀏覽器用戶端接入 `/mcp`（如網頁版用戶端）另需設定 `SEEDREAM_HTTP_ALLOWED_ORIGINS`，設定後自動應答跨源預檢並放行清單內來源；放行清單內的公網頁面同時豁免瀏覽器的私有網路存取限制，可直接存取本地繫結的服務。生產與容器部署的金鑰應經環境變數（`ARK_API_KEY` / `SEEDREAM_HTTP_AUTH_TOKEN`）傳遞，而非 CLI `--api-key` / `--auth-token`——命令列參數會留在行程清單與 shell 歷史記錄中；多用戶主機上 streamable-http 即使繫結回環位址，也建議設定鑑權權杖。Web 操作台不改變上述傳輸層安全要求：開啟後新增的 API 面全部強制權杖，免鑑權的僅限無資料的靜態頁面骨架。

### 使用範例

```bash
# 基本使用
ARK_API_KEY=your_key uvx seedream-image-mcp

# 使用自訂設定檔
ARK_API_KEY=your_key uvx seedream-image-mcp --config-file ./my-config.env

# 切換其他模型（如 4.0 / 4.5）並指定尺寸與除錯模式
ARK_API_KEY=your_key uvx seedream-image-mcp --model doubao-seedream-4.5 --default-size 4K --log-level DEBUG

# 高精度生圖（5.0 Pro）
ARK_API_KEY=your_key uvx seedream-image-mcp --model doubao-seedream-5.0-pro
```

## 🔑 環境變數設定

全部設定項、預設值與說明見 **[.env.example](.env.example)**，複製為 `.env` 後按需修改。

設定優先順序：MCP 用戶端明確設定（命令列參數） > 執行階段系統環境變數 > `.env` 檔案 > 預設值。

`.env` 載入規則：

- 使用 `--config-file` 時：僅載入指定檔案。
- 未指定 `--config-file` 時：按「專案根 `.env` -> 目前工作目錄 `.env`」順序合併，後者覆寫前者。
- `.env` 的值**不會注入**行程環境變數，僅按上述優先順序解析後寫入設定物件，避免污染全域狀態；系統環境變數優先於 `.env` 檔案。

### 部署注意事項

- **儲存目錄由服務管理**：按天清理與總量配額只作用於圖片目錄 `<資料根目錄>/.seedream/images`，目錄內**所有**過期的圖片檔案與空目錄都會被刪除，不看檔案來源；經 `save_path` 儲存到其他目錄的檔案不受管理。
- **多用戶端部署建議顯式設定 `SEEDREAM_DATA_ROOT`**：資料根目錄預設跟隨用戶端宣告的 MCP Roots 變化，不同用戶端的圖片會散落在各自目錄；顯式宣告後所有工作階段共用同一落點，讀取範圍與資料位置隨之確定。
- **有狀態會話依賴用戶端正確斷開**：舊規範修訂用戶端的 streamable-http 會話在用戶端傳送 DELETE 或程序結束時回收，用戶端異常退出時會話駐留；大量短連用戶端的部署建議改用 `--stateless`，新規範修訂用戶端無會話、不受此影響。
- **Linux 宿主掛載目錄屬主**：容器以 uid 1000 執行，compose 掛載的 `./.seedream` 目錄需對該使用者可寫：`mkdir -p .seedream && chown 1000:1000 .seedream`；Docker Desktop 不受影響。
- **出站連線不走系統代理**：API 呼叫與圖片下載固定忽略 `HTTP_PROXY` 等系統代理環境變數；企業代理環境需保證主機直連網際網路，或經網路層透明代理轉送。
- **預設模型已切換**：預設模型已由 doubao-seedream-5.0 切換，升級前依賴 3K/4K 預設尺寸的部署需明確指定原模型或調整 `SEEDREAM_DEFAULT_SIZE`。
- **顯式設定 `SEEDREAM_SSE_EVENT_MAX_SIZE` 的部署須複核取值**：單事件閾值的推導下界改為按模型家族的輸出像素上限計算，解析度檔位含 4K 的模型下由約 66.7 MiB 升至約 90.7 MiB，低於下界的顯式值會拒絕啟動，錯誤訊息會給出推導值。

## ❓ 常見問題

**Q: 找不到 uvx 指令？**

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**Q: 如何取得 API 金鑰？**
前往 [火山引擎控制台](https://ark.volcengine.com/region:cn-beijing/apiKey) 建立金鑰

**Q: Docker 服務無法啟動？**
請確保已設定環境變數：

```bash
# Linux/macOS
export ARK_API_KEY=your_key
export SEEDREAM_HTTP_AUTH_TOKEN=your_token
docker compose up -d

# Windows
$env:ARK_API_KEY="your_key"
$env:SEEDREAM_HTTP_AUTH_TOKEN="your_token"
docker compose up -d
```

## 🧪 本地開發

```bash
# 複製儲存庫
git clone https://github.com/tengmmvp/Seedream_MCP
cd Seedream_MCP

# 安裝相依套件（開發模式）
uv sync

# 建立 .env 檔案
cp .env.example .env
# 編輯 .env 檔案，新增您的 API 金鑰

# 啟動服務
uv run python -m seedream_mcp.server

# 或直接使用 API 金鑰啟動
uv run python -m seedream_mcp.server --api-key your_key
```

## 👥 貢獻者

### 專案維護者

- **[@tengmmvp](https://github.com/tengmmvp)** - 專案維護者

### 重要貢獻者

- **[@caoergou](https://github.com/caoergou)** - 透過 [PR #2](https://github.com/tengmmvp/Seedream_MCP/pull/2) 貢獻了 uvx 支援、Docker 容器化設定、GitHub Actions 自動化發布流程，大幅簡化了專案的安裝與部署體驗

## 📄 授權條款

本專案基於 MIT 授權條款開源。更多資訊請查看 [LICENSE](LICENSE) 檔案。

<div align="center">
  <a href="https://github.com/tengmmvp/Seedream_MCP/discussions">
    <img src="./assets/discussions-banner-zh-hant.svg" alt="Discussions" width="100%"/>
  </a>
</div>
