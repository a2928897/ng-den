# ng-den 內容資料規範（Content Schema）V1.1

> 狀態：**已定版**（2026-12-25）
> 上位文件：《App開發構想.md》V2.3。本文定義 OneDrive 中文章、圖片、說明、Catalog 與系統狀態的確切結構，是後端歸檔程式與 AI Agent 投遞內容時的共同依據。
> 互動（點讚／留言）與成員資料的欄位定義見《App開發構想.md》第六章，本文僅列出其存放位置。

## 0. 定版原則

1. **來源（source）是屬性，不是目錄分區**：`Inbox` 統一按日期收件，不分來源資料夾；正式庫 `/Content` 只按「類型 / 年月 / Content ID」組織。來源透過「檔名前綴 + sidecar 欄位 + Catalog 欄位」三處記錄，供追蹤與篩選。
2. **Content ID 是唯一關聯鍵**：圖片、說明、Catalog、互動檔、前端路由都用同一個 Content ID 串連（格式與產生規則見第 5 節）。
3. **Agent 只寫 `/Inbox`**：AI Agent 不可直接寫入 `/Content`、`/Catalog`、`/UserData`。正式內容一律由後端驗證歸檔後產生。
4. **圖片與說明必定成對**：每張進來的圖片必須附一份同 basename 的 `.meta.json` 說明檔；沒有說明的圖片不歸檔。

### 來源對照表（可擴充）

| 檔名前綴 | `source` 欄位值 | 說明 |
|---|---|---|
| `muse--` | `meta-muse` | Meta Muse 產出 |
| `grok--` | `grok-bot` | Grok Bot 產出 |
| `manual--` | `owner-upload` | 未來預留：擁有者手動上傳 |

前綴與 `source` 必須依上表一致，後端會交叉驗證；新增來源須先在本表登記。

**內容權限（visibility）是第二個屬性軸，與 source 並列：**

| `visibility` 值 | 可見範圍 | 正式存放位置 |
|---|---|---|
| `private` | 僅所屬成員本人（預設值） | `/Content/Private/{ownerMemberId}/…`、`/Catalog/private/{memberId}/…` |
| `family` | 所有家庭成員 | `/Content/Family/…`、`/Catalog/family/…` |

1. **預設 `private`（fail-closed）**：投遞時未指定 `visibility` 一律歸為個人，忘記標記也不會外洩。
2. **檔名只是標籤，權限以欄位為準**：檔名帶 `--private--`／`--family--` 方便人眼辨識，但後端歸檔與 App 讀取一律以 sidecar 與 Catalog 的 `visibility`＋`ownerMemberId` 判斷；檔名被改名不得改變權限。
3. **擁有者是普通成員**：包括擁有者在內，任何人（管理員、其他家人）都看不到他人 `private` 內容；App 只能讀取「通用 Catalog」與「自己的私人 Catalog」。
4. **`private` 內容的 `ownerMemberId` 只能是推送者本人**：閘道強制以金鑰所屬成員填入，Agent 不可替他人存放私人內容。
5. **權限變更＝搬移位置，Content ID 不變**：由 `private` 改為 `family` 時只移動 `/Content` 路徑並同步 Catalog，`id` 不變，點讚與留言不遺失。

---

## 1. 投遞區（`/Inbox`）

AI Agent 每日產出直接寫入以**內容日期**命名的資料夾（不分來源）：

```text
/ng-den/Inbox/
├── 2026-12-24/
│   ├── muse--owner--family--github-copilot-agents.md
│   ├── muse--owner--family--github-copilot-agents.meta.json
│   ├── muse--member--private--sunset-temple.png
│   └── muse--member--private--sunset-temple.meta.json
│
├── 2026-12-25/
│   ├── grok--owner--family--rust-async-notes.md
│   ├── grok--rust-async-notes.meta.json
│   ├── grok--rust-async-notes-cover.webp
│   └── grok--rust-async-notes-cover.meta.json
│
└── muse-migration-report.md        ← 整理作業報告（後端忽略日期資料夾以外的檔案）
```

### 1.1 檔名與配對規則

| 類型 | 本體檔名 | 說明檔名 |
|---|---|---|
| 文章（經閘道） | `{prefix}--{memberHandle}--{visibility}--{slug}.md` | `{prefix}--{memberHandle}--{visibility}--{slug}.meta.json` |
| 圖片（經閘道） | `{prefix}--{memberHandle}--{visibility}--{slug}.{ext}` | `{prefix}--{memberHandle}--{visibility}--{slug}.meta.json` |
| 文章／圖片（直寫） | `{prefix}--{memberHandle}--{visibility}--{slug}.{ext}` | `{prefix}--{memberHandle}--{visibility}--{slug}.meta.json` |

- `{visibility}` 為 `private`（個人，預設）或 `family`（通用），由投遞者在請求明確宣告；經投遞閘道者由伺服器依金鑰與宣告組裝檔名，Agent 傳入的檔名一律不採用。最長檔名約 107 字元，遠低於 OneDrive 255 字元上限。

- `{prefix}` 為來源短前綴（`muse`、`grok`）；`{memberHandle}` 為家人代號（小寫 kebab-case，≤ 20 字元，如 `owner`、`member`），**由投遞閘道依金鑰自動填入，Agent 不可偽造**；`{slug}` 為小寫英文 kebab-case（`^[a-z0-9]+(?:-[a-z0-9]+)*$`），建議 ≤ 60 字元。
- 經投遞閘道寫入的 `.meta.json` 會由後端自動注入 `submittedBy`（`{memberId, memberHandle, memberName, agentId, channel, submittedAt}`）與 `integrity`（`{sha256, bytes}`），讓每篇文章與圖文都能精確追溯是哪位家人的哪個 Agent 推送的。
- 本體與說明**必須同 basename 配對**，後端以此配對；孤兒檔案不歸檔。
- 圖片副檔名可為 `png`、`jpg`、`jpeg`、`webp`；歸檔時保留原格式存為 `original.{ext}`（`jpeg` 正規化為 `jpg`）。
- 同一日期資料夾內不得有重複 basename（前綴已區分不同來源；同來源重複投遞視為更新同一內容）。

### 1.2 文章 sidecar（`{prefix}--{slug}.meta.json`，Agent 提交版）

```json
{
  "schemaVersion": 1,
  "title": "GitHub Copilot Agent 架構解析",
  "summary": "解析 Copilot Agent 的工具呼叫與上下文管理設計。",
  "tags": ["技術文章", "GitHub", "Copilot", "AI Agent", "工具呼叫"],
  "source": "meta-muse",
  "createdAt": "2026-12-24T08:00:00+08:00",
  "generation": {
    "model": "Meta Muse",
    "prompt": "每日技術整理：<original prompt>"
  }
}
```

| 欄位 | 必填 | 說明 |
|---|---|---|
| `schemaVersion` | 是 | 固定 `1` |
| `title` | 是 | 文章標題 |
| `tags` | 是 | 後端至少 1 個（最多 20 個）。Muse 投遞時至少 5 個，並盡量細化到主題、產品、公司、技術、角色或場景；大類如 `AI知識`、`技術文章`、`娛樂`、`生活`、`旅遊`、`閱讀筆記` 最多當其中 1 個。使用者可指定，未指定由 AI 自動標記；後端自動去空白與去重，未來 App 亦支援事後編輯 |
| `source` | 是 | 必須與檔名前綴對應（見對照表） |
| `summary` | 否 | 清單畫面摘要，≤ 160 字元；有值才寫入 Catalog |
| `createdAt` | 否 | ISO 8601（含時區）；缺值時後端以資料夾日期的台北時間 00:00 補齊 |
| `generation` | 否 | 產出追溯資訊 |

系統欄位（`id`、`revision`、`updatedAt`）由後端歸檔時補入，Agent 不要填寫。

### 1.3 圖片說明 sidecar（`{prefix}--{slug}.meta.json`，Agent 提交版）

```json
{
  "schemaVersion": 1,
  "title": "夕照下的庭院山門",
  "caption": "黃昏逆光下的山門與石階，強調層次與空氣感。",
  "alt": "夕陽從山門後方照射，石階向上延伸至紅色山門",
  "description": "## 畫面重點\n\n山門位於畫面上方三分之一……\n\n## 構圖技巧\n\n- 逆光剪影\n- 引導線（石階）",
  "tags": ["庭院", "建築", "黃昏", "逆光", "山門"],
  "source": "meta-muse",
  "createdAt": "2026-12-24T18:30:00+08:00",
  "generation": {
    "model": "Meta Muse",
    "prompt": "黃昏庭院山門，逆光……<original prompt>"
  }
}
```

| 欄位 | 必填 | 上限 | 說明 |
|---|---|---|---|
| `title` | 是 | — | 圖片標題 |
| `caption` | 是 | 80 字 | 一句話說明，顯示於卡片與詳情頁 |
| `alt` | 是 | 125 字 | 無障礙替代文字 |
| `description` | 是 | — | 完整說明，GitHub Flavored Markdown；前端顯示前必須 sanitize |
| `tags` | 是 | — | 後端至少 1 個；Muse 投遞時至少 5 個並盡量細化 |
| `source` | 是 | — | 必須與檔名前綴一致 |
| `createdAt` | 否 | — | ISO 8601；缺值規則同文章 |
| `generation` | 否 | — | 產出追溯資訊 |
| `group` | 否 | — | 組圖（一文多圖）標記：`{ "slug": "kebab-case", "order": 1..N, "total": 2..50 }`；同日、同人、同 `group.slug` 歸檔時合併為同一篇組圖貼文（共用一組點讚與留言），`order > 1` 時可省略 `description` |

### 1.4 驗證規則（後端歸檔前檢查，任一失敗即不歸檔）

1. 本體與 `.meta.json` 配對存在、本體非空、編碼為 UTF-8（圖片須可解碼）
2. 檔名前綴與 `source`、檔名權限段與 `visibility` 欄位依對照表一致；`private` 時 `ownerMemberId` 必須等於所屬成員，欄位缺失視為不一致而拒絕歸檔
3. 必填欄位齊全且長度未超上限；`tags` 至少 1 個
4. `slug` 符合 kebab-case 正規式
5. 檔案上傳完成（大小穩定後才處理）

失敗項目保留在 `/Inbox`，錯誤紀錄寫入 `/System/ingestion-state.json` 的 `errors`，待下次同步重試或人工修正，不產生半成品正式內容。

---

## 2. 正式內容（`/Content`，由後端產生）

```text
/Content/
├── Family/                       ← visibility=family：全家可見
│   ├── Articles/
│   │   └── 2026/12/
│   │       ├── art_01JFX8Q2M4T7Y9B3K5N6P8R0S2.md
│   │       └── art_01JFX8Q2M4T7Y9B3K5N6P8R0S2.meta.json
│   └── Images/
│       └── 2026/12/
│           └── img_01JFX7A9C2D4E6F8G0H2J4K6M8/
│               ├── original.png     ← 原圖（原始格式）
│               ├── display.webp     ← 顯示用（長邊 1600px）
│               ├── thumb.webp       ← 縮圖（長邊 480px）
│               └── meta.json        ← 完整說明（後端補齊系統欄位後）
│
└── Private/{ownerMemberId}/        ← visibility=private：只有本人可見（含擁有者）
    ├── Articles/2026/12/…
    └── Images/2026/12/img_…/…
```

- 目錄年月依內容的 `createdAt` 決定，歸檔後不再搬移。
- `meta.json` 在 Agent 提交版基礎上補入 `id`、`revision`、`updatedAt`；圖片另由後端補入尺寸資訊到 Catalog（不寫回 `meta.json`）。
- 圖片與其說明永遠在同一資料夾，搬移／備份／刪除一起處理。
- **權限分區**：`Family/` 與 `Private/{ownerMemberId}/` 按 `visibility` 分流（見第 0 節）。權限變更（`private` → `family`）是搬移整個內容位置，Content ID 不變。

---

## 3. Catalog（`/Catalog`，由後端產生）

### 3.1 `manifest.json`

```json
{
  "schemaVersion": 1,
  "catalogVersion": 128,
  "latestYear": 2026,
  "partitions": [
    { "type": "article", "year": 2026, "file": "articles-2026.json", "revision": 42 },
    { "type": "image", "year": 2026, "file": "images-2026.json", "revision": 18 }
  ]
}
```

**權限分流**：`/Catalog/family/` 為全家共用分區（`manifest.json`、`articles-{yyyy}.json`、`images-{yyyy}.json`、`tag-stats.json`）；`/Catalog/private/{memberId}/` 為每位成員專屬分區，結構相同。每位成員只讀取通用 manifest 與自己的私人 manifest，私人內容不會出現在他人的清單中。

### 3.1.1 `tag-stats.json`

```json
{
  "schemaVersion": 1,
  "revision": 3,
  "updatedAt": "2026-12-27T07:00:00+00:00",
  "tags": {
    "技術文章": { "articles": 15, "images": 0, "total": 15 },
    "庭院": { "articles": 0, "images": 4, "total": 4 }
  }
}
```

每個 Catalog 項目的每個標籤計 1 次。組圖若已合併成一筆 Catalog，只計一次。閱讀器把通用分區與自己的私人分區加總後，用 `total` 把較熱門的標籤排在前面。歸檔寫入 Catalog 後會重算該分區的 `tag-stats.json`。既有內容可用 `python -m ng_den.cli tags-recount` 重算。

### 3.2 文章項目（`articles-2026.json` 中的一筆）

```json
{
  "id": "art_01JFX8Q2M4T7Y9B3K5N6P8R0S2",
  "type": "article",
  "title": "GitHub Copilot Agent 架構解析",
  "summary": "解析 Copilot Agent 的工具呼叫與上下文管理設計。",
  "createdAt": "2026-12-24T08:00:00+08:00",
  "updatedAt": "2026-12-24T08:00:00+08:00",
  "tags": ["技術文章", "GitHub", "Copilot", "AI Agent", "工具呼叫"],
  "source": "meta-muse",
  "visibility": "family",
  "ownerMemberId": "usr_01JFX000000000000000000001",
  "metaRevision": 1,
  "storage": {
    "provider": "onedrive",
    "driveId": "...",
    "itemId": "...",
    "eTag": "..."
  }
}
```

### 3.3 圖片項目（`images-2026.json` 中的一筆）

```json
{
  "id": "img_01JFX7A9C2D4E6F8G0H2J4K6M8",
  "type": "image",
  "title": "夕照下的庭院山門",
  "caption": "黃昏逆光下的山門與石階，強調層次與空氣感。",
  "alt": "夕陽從山門後方照射，石階向上延伸至紅色山門",
  "createdAt": "2026-12-24T18:30:00+08:00",
  "updatedAt": "2026-12-24T18:30:00+08:00",
  "tags": ["庭院", "建築", "黃昏", "逆光", "山門"],
  "source": "meta-muse",
  "visibility": "private",
  "ownerMemberId": "usr_01JFX000000000000000000001",
  "width": 2048,
  "height": 1536,
  "dominantColor": "#8a5a3c",
  "blurhash": "LKF~gS~qIUM{_3xuRjWB9ZM{j[of",
  "metaRevision": 1,
  "storage": {
    "provider": "onedrive",
    "driveId": "...",
    "folderItemId": "...",
    "meta": { "itemId": "...", "eTag": "..." },
    "variants": {
      "thumb":    { "itemId": "...", "eTag": "...", "width": 480,  "height": 360,  "bytes": 38211 },
      "display":  { "itemId": "...", "eTag": "...", "width": 1600, "height": 1200, "bytes": 241870 },
      "original": { "itemId": "...", "eTag": "...", "width": 2048, "height": 1536, "bytes": 3120554 }
    }
  }
}
```

Catalog 只保存列表畫面需要的資訊與位置，不保存本體與完整說明（`description` 只在圖片詳情時讀取 `meta.json`）。Catalog **不包含互動資料**，可由 `/Content` 完整重建。

欄位說明重點：`width`／`height` 讓前端在圖片載入前保留正確比例；`dominantColor`、`blurhash` 為佔位預覽；`updatedAt` 供前端判斷本機快取的內容、說明與圖片是否過期；`visibility`＋`ownerMemberId` 為權限依據（後端依此分區與過濾，不依檔名），歸檔時另帶入 `submittedBy`（所屬家人標記）供前端顯示與篩選。

### 3.4 前端主導比對、本機快取與增量／按需同步原則

- **前端主導比對**：前端開啟時先抓極輕量的 `manifest.json`（通用一份＋自己的私人一份），與本機 IndexedDB 比對各年份分區的 `revision`；沒變就 **0 請求**，有變才只抓「上次同步之後的增量（`since` / `sinceVersion`）」或變動的年份分區。
- **歷史資料按需載入**：使用者往回查找去年或更早資料時，前端發現本機尚未快取該年份分區，才向後端按需請求該年份（例如 `images-2025.json`）並寫入本機快取。
- **不可變媒體本機永久快取**：已下載的縮圖、顯示圖與文章本體以 Content ID 與 Catalog 項目的 `updatedAt` 判斷版本，依成員存在 PWA Cache Storage / IndexedDB，不重複向後端請求。
- **修改 Catalog 必須增加 `revision`**：任何方式修改年度 Catalog 檔，都要同時增加該檔與 `manifest.json` 對應分區的 `revision`；修改文章、說明或圖片時，也要更新該項目的 `updatedAt`。否則已保存舊版本的裝置看不到變更。

---

## 4. 互動與個人資料（`/UserData`，由後端代表各成員寫入）

```text
/UserData/
├── members.json                 ← 成員名單與角色（欄位見 App開發構想.md 6.8）
├── Users/{userId}/              ← 每位成員：
│   ├── preferences.json         ← 主題等個人偏好
│   ├── bookmarks.json
│   └── reading-progress.json
└── Interactions/
    ├── interaction-summary-2026.json        ← 年度互動摘要（likedBy / commentCount …）
    └── 2026/
        └── img_01JFX7….json                ← 單一內容的點讚與留言
```

互動檔、摘要、成員與憑證欄位定義見《App開發構想.md》6.4–6.8 與 9.2，本文不重複。

---

## 5. Content ID 與冪等規則

- 格式：`{前綴}_{ULID}`，前綴為 `img`（圖片）、`art`（文章）、`cmt`（留言）、`op`（操作）、`usr`（成員）
- **由後端在首次歸檔時產生**，之後永不改變；Agent 不自行產生正式 Content ID
- 冪等鍵：`{source}|{inbox basename}|{entry SHA-256}`，記錄於 `/System/ingestion-state.json`：

```json
{
  "schemaVersion": 1,
  "items": {
    "meta-muse|muse--member--private--sunset-temple.png|9f2c…": {
      "contentId": "img_01JFX7A9C2D4E6F8G0H2J4K6M8",
      "inboxPath": "/ng-den/Inbox/2026-12-24/muse--member--private--sunset-temple.png",
      "archivedAt": "2026-12-25T12:00:00+08:00"
    }
  },
  "errors": []
}
```

- 新的 Content ID 在寫入 `/Content` 之前先存入，此時項目只有 `startedAt`，沒有 `archivedAt`；歸檔完成後才補上 `archivedAt`
- 同一內容（同冪等鍵）重複投遞或同步重跑 → 沿用既有 Content ID、不新增 Catalog 項目
- 狀態檔沒有記錄時，先比對 Catalog，再檢查當月 `/Content` 中 Catalog 未列出的項目；內容相同就沿用其 Content ID
- 內容有變更（hash 不同）→ 更新既有項目，`metaRevision` 加一

---

## 6. 後端歸檔流程（對照用）

投遞閘道在本體與 sidecar 寫入 `/Inbox` 後即回覆成功，不等下列歸檔步驟。正式環境設定 Cloud Tasks 佇列後，由佇列任務觸發歸檔；本機未設定佇列時在背景執行。

1. Delta API 偵測 `/Inbox/{date}/` 新增檔案 → 以 basename 配對本體與 `.meta.json`
2. 依第 1.4 節驗證；失敗 → 記入 `ingestion-state.json` 的 `errors`，保留在 Inbox
3. 依第 5 節查既有 Content ID；沒有才新產生，並先存入 `ingestion-state.json`
4. 依 `visibility` 分流：`family` 寫入 `/Content/Family/…` 與 `/Catalog/family/…`；`private` 寫入 `/Content/Private/{ownerMemberId}/…` 與 `/Catalog/private/{memberId}/…`
   文章：本體與補齊系統欄位的 `meta.json` 寫入對應分區的 `Articles/{yyyy}/{mm}/`
   圖片：原圖寫入內容資料夾，產生 `display.webp`、`thumb.webp`、尺寸、`dominantColor`、`blurhash`
5. 更新年度 Catalog，最後更新 `manifest.json`，並在 `/Inbox` 清理已歸檔檔案

---

## 7. 給 Meta Muse 的存量資料整理指令（可直接複製貼上）

```text
請將我 OneDrive 中現有的 Markdown 文章、圖片與對應文字說明，依以下規範
整理到 /ng-den/Inbox/，這是 ng-den 平台的投遞區，後端會再驗證歸檔。

【存放位置】
- 只寫入 /ng-den/Inbox/{yyyy-mm-dd}/，日期資料夾依內容日期（文章的
  撰寫/發布日期、圖片的拍攝或產生日期；無法判斷時用檔案日期）
- 不要寫入 /Content、/Catalog、/UserData（那些由後端產生）
- 把檔案複製到 Inbox 即可，不要刪除或移動你找到的原始檔案來源位置，
  等擁有者確認歸檔完成後再處理

【檔名規則】
- 一律以 muse--{memberHandle}--{visibility}-- 為前綴：文章 muse--{memberHandle}--{visibility}--{slug}.md、
  圖片 muse--{memberHandle}--{visibility}--{slug}.{ext}
  （memberHandle 為所屬家人代號，本次整理一律用 owner；visibility 為 private 或 family）
- slug 為小寫英文 kebab-case（由標題轉寫，≤60 字元），同一日期內不可重複

【權限判斷（整理時必填，不要猜）】
- 原本就是個人私密內容（僅擁有者自己使用）→ visibility=private 並在 sidecar 寫 ownerMemberId
- 明確是全家人共享內容 → visibility=family
- 無法判斷 → 一律 private，並列入報告「需人工複查」清單，等擁有者確認後再改

【每篇文章必須附 muse--{memberHandle}--{visibility}--{slug}.meta.json，欄位：】
schemaVersion(固定1)、title、tags(至少5個，盡量細化)、source="meta-muse"、
createdAt(ISO 8601 含時區，有就填)、summary(選填，≤160字)、
generation{model, prompt}(有就填)
不要填 id、revision、updatedAt（後端會補）

【每張圖片必須附 muse--{memberHandle}--{visibility}--{slug}.meta.json，欄位：】
schemaVersion(固定1)、title、caption(一句話，≤80字)、
alt(無障礙替代文字，≤125字)、description(完整說明，Markdown)、
tags(至少5個，盡量細化)、source="meta-muse"、createdAt(有就填)、
generation{model, prompt}(有就填)
- 若圖片原本沒有說明文字，請依圖片內容撰寫 caption/alt/description，
  並在報告中把該圖片列入「需人工複查」清單
- 若圖片原本有說明文字（圖說、檔名敘述、相鄰文字等），請據此整理，
  不要憑空杜撰畫面內容

【完成後請在 /ng-den/Inbox/muse-migration-report.md 寫一份報告，包含：】
1. 對照清單：原始檔案路徑 → Inbox 目標路徑（一行一筆）
2. 需人工複查清單：缺說明、日期不明、來源不確定或無法配對的項目
3. 總筆數統計：文章數、圖片數、失敗數與原因
```

整理完成後，由擁有者通知後端執行者（Grok Build）跑歸檔程式，驗證無誤後再刪除原始來源檔案。

---

## 8. 變更紀錄

| 日期 | 版本 | 說明 |
|---|---|---|
| 2026-12-25 | 1.0 | 定版：Inbox 統一日期收件、來源以檔名前綴 + 欄位追蹤；Content/Catalog/冪等規則與 Muse 整理指令 |
| 2026-12-25 | 1.1 | 新增內容權限 `visibility`（private 預設／family）：檔名加權限段、Content 與 Catalog 按 Family／Private 分區、擁有者不得檢視他人私人內容、權限以欄位為準 |
