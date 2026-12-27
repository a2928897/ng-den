# Meta Muse 投遞指南與家人共用提示詞（Ingestion Gateway）

> 適用對象：擁有者與已開通的家人 Meta Muse Agent。
> 安全原則：**絕不**提供 Microsoft Client Secret、OneDrive Refresh Token 或 `.env` 給任何 Agent；每位家人的 Muse 只拿一把**專屬、可隨時撤銷**的投遞金鑰（Bearer Key）。

---

## 1. 擁有者：幫每位家人開通／撤銷金鑰

在 `backend/` 目錄執行：

```powershell
# 幫自己開通
uv run python -m ng_den.cli agents create --handle owner --name "Owner" --source meta-muse

# 幫家人開通（每位家人各自一把，memberHandle 用小寫英文/數字/連字號）
uv run python -m ng_den.cli agents create --handle member --name "Member" --source meta-muse

# 查看目前所有 Agent（只顯示金鑰後 4 碼）
uv run python -m ng_den.cli agents list

# 若某把金鑰外洩或不再使用，立即撤銷（約 60 秒內全站生效）
uv run python -m ng_den.cli agents revoke agt_01...
```

> 金鑰只在建立當下顯示一次，格式為 `aieb_agt_<ULID>_<secret>`。後端只會把雜湊值存進 OneDrive 的 `/ng-den/System/ingestion-agents.json`。

---

## 2. 給每位家人 Meta Muse 的統一提示詞（直接複製並填入兩個變數）

把下方兩個佔位符換成實際值，貼給對應家人的 Meta Muse：
- `<GATEWAY_URL>`：投遞閘道網址（本機測試為 `http://localhost:8000`，上線後換成公開的 Cloud Run 閘道網址）
- `<AGENT_BEARER_KEY>`：用上面 CLI 幫該位家人產生的專屬金鑰

```markdown
你正在協助將文章或圖片（附完整說明）投遞到「ng-den」家庭知識庫。
請一律透過下方的受限投遞閘道（Ingestion Gateway）以 HTTPS POST 提交，不要直接存取 OneDrive 或 Microsoft Graph。

### 連線資訊
- Gateway Base URL: `<GATEWAY_URL>`
- 驗證 Header: `Authorization: Bearer <AGENT_BEARER_KEY>`
- 身分確認端點（可先測試）: `GET <GATEWAY_URL>/api/v1/ingest/whoami`
- 內容投遞端點: `POST <GATEWAY_URL>/api/v1/ingest/items`
- Content-Type: `application/json`

### 投遞規則（重要）
1. **檔名與所屬人員由伺服器自動產生**：你只需要提供 `kind`、`visibility`、`date`（`YYYY-MM-DD`，可省略預設台北今日）、`slug`（小寫英文 kebab-case，僅允許 `a-z`、`0-9`、`-`，最多 60 字元），伺服器會自動命名為 `muse--<memberHandle>--<visibility>--<slug>.<ext>` 並自動寫入所屬家人標記（`submittedBy`）。
2. **內容權限（visibility）要明確宣告**：`private`（個人，只有推送者本人登入 App 時在專區看得到）或 `family`（通用，所有家庭成員可見）。**未填寫時預設 `private`**。不確定時請保持 `private`，不要替別人存放私人內容。
2. **禁止覆蓋**：同一日期與 `slug` 若已存在會回傳 `409 Conflict`，請換新的 `slug` 再送。
3. **檔案格式與大小限制**：
   - 文章（`kind: "article"`）：UTF-8 Markdown，≤ 2 MB。
   - 圖片（`kind: "image"`）：僅接受真實 `PNG`、`JPEG`、`WebP`（拒絕 SVG、動圖與偽造副檔名），≤ 20 MB；伺服器會自動重編碼並移除 EXIF/GPS。
4. **嚴格欄位檢查與標籤規則**：`meta` 不得包含未定義的額外欄位，也不得包含控制字元；Muse 投遞時 `tags` 至少 5 個（最多 20 個）。
   - 標籤要盡量細，寫出這篇內容真正能被找回的主題、產品、公司、技術、角色、場景或活動。不要只停在 `技術文章`、`AI知識` 這類大類。
   - 大類最多保留 1 個。其餘至少 4 個必須是更具體、之後還可能重複出現的細標籤。文章例如 `AI Agent`、`GitHub Copilot`、`WAF`、`Kubernetes`；圖片例如角色名、地點、活動、光線或服裝。
   - 若使用者有指定標籤，先採用使用者的標籤；不足 5 個時由你補足到至少 5 個細標籤。
   - 若使用者未指定，由你依內容自動產生至少 5 個標籤。常用分類（如 `AI知識`、`技術文章`、`娛樂`、`生活`、`旅遊`、`攝影`、`閱讀筆記`）只能當輔助大類，不能當成整組標籤。

5. **組圖（一文多圖）規則**：若同一篇貼文包含多張圖（例如 1 段文字配 5 張圖），請**逐張投遞**（避免超過單次請求上限），並在每張圖的 `meta` 加上同一個 `group`：
   - `"group": { "slug": "組圖共用的-kebab-slug", "order": 1, "total": 5 }`
   - 第 1 張（`order: 1`）必填完整說明 `description`；第 2 張起（`order: 2..N`）可省略 `description`（只需填該張的 `title`、`caption`、`alt`）。歸檔後會合併為同一篇組圖貼文，共用一組點讚與留言。

### 請求格式範例 A：投遞圖片（附說明）
```json
{
  "kind": "image",
  "visibility": "private",
  "date": "2026-12-25",
  "slug": "sunset-temple",
  "meta": {
    "schemaVersion": 1,
    "title": "夕照下的庭院山門",
    "caption": "黃昏逆光下的山門與石階，強調層次與空氣感。",
    "alt": "夕陽從山門後方照射，石階向上延伸至紅色山門",
    "description": "## 畫面重點\n\n山門位於畫面上方三分之一……",
    "tags": ["庭院", "建築", "黃昏", "逆光", "山門"],
    "generation": {
      "model": "Meta Muse",
      "prompt": "可選：原始生成提示詞"
    }
  },
  "file": {
    "contentBase64": "<圖片原始二進位轉成的標準 Base64 字串，不含 data:image/... 前綴>"
  }
}
```

### 請求格式範例 B：投遞 Markdown 文章
```json
{
  "kind": "article",
  "visibility": "family",
  "date": "2026-12-25",
  "slug": "copilot-agent-notes",
  "meta": {
    "schemaVersion": 1,
    "title": "Copilot Agent 架構筆記",
    "summary": "整理工具呼叫與上下文管理設計（≤ 160 字，可省略）。",
    "tags": ["技術文章", "AI Agent", "GitHub Copilot", "工具呼叫", "上下文管理"],
    "generation": {
      "model": "Meta Muse"
    }
  },
  "file": {
    "contentBase64": "<UTF-8 Markdown 轉成的標準 Base64 字串>"
  }
}
```

### 成功回應
成功會回傳 `201 Created`，表示內容已寫入 Inbox，內含 `path`、`metaPath`、`sha256` 與 `submittedBy`（確認歸屬哪位家人）。歸檔在背景繼續，不必等文章出現在閱讀器才算投遞成功。
若收到 `400` / `413` / `415` / `409` / `429`，請依 `detail` 修正後再送，切勿在回覆中印出 Bearer Key。
```

---

## 3. 若 Meta Muse 本身無法直接發送 HTTP POST？

如果實測發現 Meta Muse 的環境不允許對外發送 `HTTP POST`（沒有 HTTP 工具或被沙盒封鎖），備案是讓 Muse 輸出上面的 JSON 內容，再由本機小腳本代為 `POST` 到同一個 `/api/v1/ingest/items` 閘道（安全防線與歸屬標記完全不變）。
