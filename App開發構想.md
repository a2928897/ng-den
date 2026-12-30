# ng-den：AI 數位知識與電子書平台 整體架構規劃 V2.3

> 產品名稱：**ng-den**（程式碼庫：`ng-den`；OneDrive 資料根目錄：`/ng-den`）
> 本文可作為後續 **V3 架構設計、技術規格制定，以及交給 Grok Build 開發的基礎文件**。
> **V2.2 變更重點**：取消 GitHub 內容中轉站，改以 OneDrive 作為資料倉儲與資料庫；Meta Muse 經 Microsoft Graph、Grok Bot 經原生 OneDrive 連線，直接寫入內容。
> **V2.3 變更重點**：
> 1. 前端確定採用 **Angular 22（最新穩定版）**，以 **Angular CLI MCP Server** 作為 AI 開發的標準工具鏈，並遵循官方最新最佳實踐（8.1、第十一章）
> 2. 新增「**接近原生 App 的流暢操作體驗**」設計規範與效能指標（8.4）
> 3. UI 採用 **Angular Material 3 + Angular Aria**，並提供**主題色與明暗模式切換**（8.5、8.6）
> 4. 新增「**圖片說明與互動（點讚、留言）資料模型**」，定義圖片、說明檔與互動紀錄的關聯方式（第六章）
> 5. 互動功能**開放多位家庭成員使用**：新增成員與角色權限模型（6.8）；家人使用**擁有者開通的帳號密碼**登入，不需要 Microsoft／Google 帳號，只有 Backend 以擁有者的 Microsoft 帳號存取 OneDrive（9.2）；個人資料（偏好、書籤、閱讀進度）改為每位成員各自一份
> 6. 不做推播通知，App 以**定期輪詢**取得其他成員的新留言與按讚（6.7）
> 7. **Inbox 定版（2026-12-25）**：取消依來源分資料夾，改為統一的日期收件資料夾，來源以檔名前綴（`muse--`／`grok--`）+ sidecar `source` 欄位 + Catalog `source` 欄位三重記錄以便追蹤；正式庫 `/Content` 不分來源。完整規範見 `docs/CONTENT_SCHEMA.md`
> 8. **投遞路徑分流與高資安防線（2026-12-25）**：Meta Muse 無原生 OneDrive 連接器，不直接接入 Microsoft Graph，改經由 **Backend 受限投遞閘道（Ingestion Gateway）** 推送至 `/Inbox`；Grok Bot 維持原生 OneDrive 連線直寫 `/Inbox`。閘道採用獨立金鑰／簽章驗證、嚴格檔案與圖片解碼檢查、速率限制與稽核日誌（3.1.1）
> 9. **多家人 Agent 歸屬標記與前端主導快取同步（2026-12-25）**：每位家人的 Muse 各自持有獨立可撤銷金鑰，閘道自動以 `{prefix}--{memberHandle}--{visibility}--{slug}` 命名並在 sidecar 寫入 `submittedBy` 所屬人員標記（詳見 `docs/MUSE_INGEST_GUIDE.md`）；前端以 `manifest.json` 主導比對，採本機永久快取（不可變媒體）＋增量同步（`since` / `sinceVersion`）＋歷史年份分區按需載入，避免重複請求後端（詳見 `docs/CONTENT_SCHEMA.md` 3.4）
> 10. **內容權限分區（2026-12-25）**：新增 `visibility` 屬性（`private` 預設／`family`），Muse 推送時宣告、檔名帶權限段供人眼辨識，但權限判斷一律以 sidecar／Catalog 欄位為準；正式庫拆為 `/Content/Family` 與 `/Content/Private/{memberId}`、Catalog 拆為 `family` 與 `private/{memberId}` 分區。擁有者也不得檢視他人的私人內容，私人內容僅本人登入後在其專區可見（詳見 `docs/CONTENT_SCHEMA.md` 第 0、2、3 節）
> 11. **Inbox 自動歸檔（2026-12-25）**：內容進入 `/Inbox` 後由 Backend 自動驗證並歸檔。組圖未到齊時等待，不提前歸檔。觸發方式已於 2026-12-29 改為佇列，見第 49 項（3.1.2）
> 12. **組圖合併歸檔（2026-12-25）**：同一日期、同一擁有者、同一 `visibility`、同一 `group.slug` 的圖片，在 `order` 全部到齊後合併為一篇組圖貼文；未到齊的組圖留在 `/Inbox`（3.1.3）
> 13. **閱讀器響應式版面（2026-12-25）**：閱讀器 UI 必須具備良好的響應式版面。手機是主要畫面；平板直向與桌面也必須正確顯示。版面依視窗寬度與 Material 3 斷點切換（8.10）
> 14. **本機密鑰（2026-12-25）**：`backend/.env` 與 `backend/.onedrive-token.json` 只存在本機檢出，不可提交或推送。Cloud Run 從 Secret Manager 讀取 Microsoft Client Secret 與 OneDrive Refresh Token。需要這些本機值、路徑或部署識別時，讀取本機 `backend/.env`，不要把實值寫回倉庫；雲端 Agent 讀不到這些檔案。`backend/.env.example` 只列出變數名稱（見 9.1 與 `.cursor/rules/local-secrets.mdc`）
> 15. **擁有者路由由後端拒絕（2026-12-26）**：完整模式的 OneDrive／OAuth／inbox-sync／PoC 路由必須由 Backend 拒絕未授權呼叫，不可只依賴 Cloud Run IAM。家人登入 JWT 不能列出、寫入或中斷 OneDrive，也不能觸發 inbox sync。PoC 路由預設關閉。投遞模式對這些路由維持 404。公開投遞服務不對匿名呼叫者提供 `/docs`、`/redoc`、`/openapi.json`。
> 16. **開源授權（2026-12-26）**：本專案的開源授權是 MIT。授權全文見根目錄 `LICENSE`。
> 17. **GitHub Pages 閱讀器跨來源呼叫後端（2026-12-26）**：正式閱讀器部署於 GitHub Pages，與 Cloud Run 後端不同來源。完整模式 Backend 必須以環境變數 `CORS_ALLOWED_ORIGINS` 設定明確來源允許清單，允許 GitHub Pages 來源的實際請求與預檢（含 `Authorization`、`Content-Type`、`Idempotency-Key` 等前端會送出的標頭，以及閱讀器使用的 HTTP 方法）。前端送出憑證或授權標頭時不得使用 `*`。擁有者路由仍由 `OWNER_API_KEY` 保護。投遞模式不放寬公開文件或閱讀器路由。
> 18. **閱讀器預設深色與精緻視覺（2026-12-26）**：閱讀器預設深色主題，供個人與家庭日常使用。登入、首頁、文章、圖片與帳號畫面需精緻、易讀。手機是主要畫面；平板直向與桌面也必須正確顯示（8.10、8.11）。
> 19. **可安裝 PWA（2026-12-26）**：閱讀器必須可安裝到主畫面。需提供 web manifest、192 與 512 圖示、Service Worker；`start_url` 與 `scope` 必須在 GitHub Pages 的 `/ng-den/` 路徑下正確運作（8.4、8.9）。
> 20. **主題切換列為後續（2026-12-26）**：明暗模式、主題色與字級切換仍是產品需求，但列為後續工作。目前版本預設深色，不提供切換介面（8.6）。
> 21. **閱讀器字體只用思源黑體（2026-12-26）**：閱讀器所有文字字體必須是思源黑體（Source Han Sans／Noto Sans CJK）。不可使用 Noto Serif TC、Roboto 或其他文字字體（8.11）。
> 22. **登入頁標語（2026-12-26）**：登入頁不可寫「家庭閱讀」。必須使用原文：你的數位內容小窩（8.11）。
> 23. **登入頁房子標誌（2026-12-26）**：登入表單上方顯示使用者提供的 ng-den 房子標誌原圖，不可重繪。手機、平板與桌面都必須正確顯示。深色主題與思源黑體維持不變（8.11）。
> 24. **已登入開啟時的黑色啟動畫面（2026-12-26）**：若使用者已登入，App 開啟時第一個畫面是全黑背景，房子標誌置中。之後再進入 App（8.11）。
> 25. **主畫面 App 圖示使用房子標誌（2026-12-26）**：手機主畫面圖示、PWA 圖示與 Apple Touch 圖示（含 180、192、512）都由同一張房子標誌產生。圓角房子在主畫面上必須可辨識（8.4、8.9）。
> 26. **組圖卡片與輪播（2026-12-26）**：首頁與圖片清單對同一組圖只顯示一張封面卡片。點開後可左右滑動或翻頁瀏覽組內圖片。組圖依既有 Catalog `group.slug`（或合併後的 `groupSlug`）判斷，並同時比對日期、擁有者與 `visibility`；沒有組圖標記的單張圖仍是一張卡片。成員不可因同組而讀到他人的私人圖片（8.12）。
> 27. **新房子標誌與白色主畫面圖示（2026-12-26）**：登入頁、已登入黑色啟動畫面、PWA、Apple Touch 與 favicon 都改用使用者新提供的房子與書本標誌。圖示畫布與 maskable 留白使用標誌的白色背景，主畫面不可出現黑圈。啟動畫面背景維持黑色，標誌置中（8.4、8.9、8.11）。
> 28. **首頁只顯示最新文章與圖片（2026-12-26）**：首頁文章只顯示最新 3 篇，圖片只顯示最新 6 張卡片。同一組圖只算一張卡片。日期順序沿用首頁既有的最新在前（8.13）。
> 29. **圖片短標題與上傳日期（2026-12-26）**：讀者看到的圖片標題只顯示簡短標題。若保存的標題重複了說明（含截斷後的說明前綴，如角色一、角色二每日圖文），顯示時去掉重複部分，說明仍留在內文。角色三與角色四這類標題與內文本來就分開的圖片，保留原本短標題。上傳日期以小字顯示在標題右下角。不改寫已歸檔的 OneDrive 檔案（8.14）。
> 30. **圖片詳情本機快取（2026-12-26）**：閱讀器把已成功載入的圖片詳情留在同一個工作階段的記憶體裡。再次打開同一張圖或同一組圖時，若詳情已在快取中，立即顯示檢視畫面，不再進入載入狀態。第一次打開、快取裡沒有該詳情時，仍可顯示載入。圖片存取仍由 Backend 檢查（8.12）。
> 31. **歸檔跨行程鎖定與冪等（2026-12-26）**：同一組 Inbox 來源檔只能寫成一篇正式貼文。兩個歸檔行程（例如佇列任務與手動歸檔）重疊時，必須以 OneDrive 上的跨行程鎖串行處理；同一來源檔若已歸檔，沿用既有 Content ID，不得再新增 Catalog 項目或第二份內容資料夾（3.1.2、4.2、10.2）。
> 32. **應用內房子標誌圓角（2026-12-26）**：登入頁與已登入黑色啟動畫面上顯示的房子標誌，白色正方形必須以 CSS 裁成一致、好看的圓角。其他應用內再顯示同一張標誌時，也使用同樣圓角。主畫面／PWA／Apple Touch／favicon 圖示不必因此重做（8.11）。
> 33. **組圖開啟時限（2026-12-26）**：打開一組圖片應在 3 秒內完成。Backend 對登入、Catalog、圖片詳情與媒體讀取記錄分段耗時，用來找出這段時間花在哪裡（8.4、8.12）。
> 34. **閱讀器下載使用已保存的 item id（2026-12-26）**：閱讀器向 OneDrive 下載 Catalog、圖片說明 `meta.json`，以及 display／thumb／original 媒體時，使用已保存的 item id 直接下載內容，不再先查路徑。Catalog 的 `manifest.json` 與各年度 Catalog 檔的 item id 存在 `/System/catalog-ids.json`，第一次讀取也使用這些 id。若沒有 id，先查一次路徑並在可安全寫入時保存該 id；若 Graph 回報該項目已不存在，改以路徑讀取（8.12）。
> 35. **組圖開啟重用已讀 Catalog（2026-12-26）**：同一 Cloud Run 執行個體上，圖片詳情與媒體讀取重用已經讀過的 Catalog，不再每次從 OneDrive 重讀整份 Catalog。Catalog 變更後仍須在有限時間內變得可見，不可永遠使用舊目錄（8.12）。
> 36. **進度檔（2026-12-27）**：倉庫以根目錄 `STATUS.md` 記錄目前進度與下一步。每個開發視窗開工時經由 `AGENTS.md` 讀取該檔。
> 37. **登入後首次出圖（2026-12-27）**：登入或換發 Token 之後，閱讀器先讀圖片 Catalog 並顯示首頁圖片，不必等文章 Catalog。同一分區的 `manifest.json` 只讀一次。Backend 依已保存的 item id 下載 Catalog 內容時，使用索引裡的 eTag，不再為了讀 eTag 另做一次 Graph metadata 請求（8.12、8.13）。
> 38. **登入減少 OneDrive 往返（2026-12-27）**：成功登入時，若失敗次數已是 0 且沒有鎖定，不再重寫 `credentials.json`。同一執行個體記住 `members.json`、`credentials.json`、`refresh-sessions.json` 的 item id，之後改以下載內容，不再每次先查路徑。寫入既有系統檔時不再先確認資料夾（9.2）。
> 39. **登入頁標語改寫（2026-12-27）**：登入頁標語改為「ng-den 您的數位內容小窩」，並刪除「登入 ng-den」。仍不可寫「家庭閱讀」（8.11）。
> 40. **Muse 投遞標籤細化（2026-12-27）**：Meta Muse 投遞文章或圖片時，`tags` 至少 5 個，並盡量寫出可篩選的細主題。大類標籤最多保留 1 個。後端仍接受至少 1 個標籤，以免舊內容與其他來源無法歸檔。
> 41. **文章與圖片標籤篩選（2026-12-27）**：文章清單與圖片清單各自提供篩選。打開後列出該區已載入內容的標籤；點選一個標籤後，只顯示含該標籤的內容，並顯示一共多少筆。文章與圖片的篩選互不影響。在文章或圖片詳情點選標籤，會回到對應清單並完成該標籤查找。圖片以清單卡片計筆，同一組圖只算一筆（3.4）。
> 42. **清單標題列放篩選（2026-12-27）**：文章清單與圖片清單的「篩選」放在頁面標題同一列右側，用橫向空間。已選標籤的筆數與清除篩選列在標題列下方。標籤面板仍佔整列寬度。
> 43. **標籤計次與篩選選單（2026-12-27）**：每個可見分區保存標籤使用次數，歸檔後自動重算。篩選選單依全局次數把熱門標籤排前面，可用部分文字查找標籤。選單預設最多顯示 30 個標籤，按下展開才顯示其餘。「篩選」是功能鍵，外觀與下方標籤選項不同。
> 44. **投遞確認與歸檔分離（2026-12-27）**：投遞閘道回覆 Muse 時不等待歸檔完成。歸檔失敗的項目留在 `/Inbox`。原本的背景歸檔已於 2026-12-29 改為佇列觸發，見第 49 項（3.1.2）。
> 45. **「我的」頁版本與登出（2026-12-27）**：登出鍵固定在「我的」頁右下角。同一頁顯示前端版本號與前端檔案最後更新時間，方便確認是否已是最新版本。
> 46. **開源文件與圖片路徑維持現況（2026-12-27）**：倉庫與提示詞範本只保留佔位符。家庭圖片繼續由閱讀器 Backend 驗證後代理下載，不改成前端直連 OneDrive。規格中的永久圖片快取仍待實作。
> 47. **開啟時先顯示本機內容（2026-12-28）**：裝置上已有登入資訊時直接進入頁面，先顯示上次保存的目錄、文章與圖片，再於背景確認登入並檢查新內容，有變更才局部更新。連不上伺服器時保留登入與畫面上的內容；伺服器拒絕登入時才回到登入頁。登出會清除該成員在這台裝置上的內容（3.2、8.8、8.11、8.12）。
> 48. **管理者模式與標籤統計（2026-12-28）**：「我的」頁標題右側新增齒輪，只有 owner 與 admin 看得到，點開進入管理者模式。第一項功能是「標籤統計」，可分別查看文章與圖片的所有標籤和使用次數。之後的帳號維護等管理功能也放在這裡（8.15）。
> 49. **以佇列觸發歸檔（2026-12-29）**：正式環境的歸檔改由 Google Cloud Tasks 觸發，取代投遞後的背景歸檔與定期監看，避免歸檔做到一半被中斷。架構、用途、原因與規則見 3.1.2。
> 50. **加快重複檢查（2026-12-29）**：歸檔前的重複檢查改用匯入狀態與 Catalog 比對，不再逐一讀取當月所有貼文；中斷後重試仍沿用同一個 Content ID（3.1.2）。
> 51. **點圖片全螢幕檢視（2026-12-29）**：在圖片詳情頁點一下圖片就全螢幕顯示，再點一下結束，回到同一張圖與原本的捲動位置（8.16）。
> 52. **文章長網址與表格不撐開頁面（2026-12-30）**：文章與圖片說明裡的長網址、長字串要在文章寬度內換行。表格最寬不超過文章寬度；內容仍較寬時，只在表格自己的區塊裡左右捲動。整頁不可因此左右捲動（8.3）。
> 53. **Secret Manager 每個密鑰最多 3 個版本（2026-12-30）**：任何 Secret Manager 密鑰每次成功存入新版本後，都要銷毀較舊的版本，確保最多只留 3 個，同時寫入時也一樣。停用的版本仍計費。Backend 寫入 OneDrive Refresh Token 後自動執行，清除失敗不影響當次請求。此規則列入 `AGENTS.md` 開發規範。上限已於同日改為 1 個，見第 54 項（9.1）。
> 54. **Secret Manager 每個密鑰只留最新 1 個版本（2026-12-30）**：第 53 項的上限由 3 個改為 1 個，其餘規則不變。Microsoft 不會讓用過的 Refresh Token 失效，所以兩個服務同時換發也安全；舊版本也救不回被撤銷的授權。人工更換密鑰時，先確認新值可用再銷毀舊版本（9.1）。
> 55. **文章自動捲動（2026-12-30）**：文章閱讀頁右下角有懸浮按鈕，點一下開始自動往下捲動，再點一下停止。速度只能在「我的」頁調整，並保存在這台裝置（8.17）。
> 56. **「我的」頁重新整理按鈕（2026-12-30）**：「我的」頁標題右側、管理者齒輪左邊新增重新整理圖示，所有角色都能使用。按下後檢查新內容與 App 新版本（8.18）。
> 57. **縮短換發登入 Token 的等待（2026-12-30）**：Backend 同時讀取三個登入相關檔案，只讀不寫時直接依路徑下載；同一執行個體同時只向 Microsoft 換發一次；新的 OneDrive Refresh Token 每 7 天才存回一次；`POST /api/v1/auth/refresh` 也輸出分段耗時（8.12、9.1）。

## 核心定位

以 **Angular PWA** 為前端、**OneDrive** 為資料倉儲與資料庫、**FastAPI** 為後端的個人化知識閱讀平台。內容由擁有者經營，**家庭成員可共同閱讀、點讚與留言**。
原則：低成本、長期維護、模組化擴充、**接近原生 App 的流暢體驗**。整合 AI 每日產生的技術文章、圖片與個人知識素材，提供跨裝置、可搜尋、可分類、可互動、具備離線能力的閱讀體驗。

**OneDrive** 同時承擔兩種角色：
- **資料倉儲（Data Warehouse）**：保存 Markdown 文章、圖片、圖片說明等原始內容
- **資料庫（Database）**：保存 JSON Catalog／索引、UserData（含點讚與留言）、系統狀態

**GitHub** 用於應用程式開發與託管：原始碼、GitHub Pages 靜態部署、GitHub Actions CI。正式內容、Catalog 與系統狀態一律存放於 OneDrive。

---

## 一、產品願景與設計原則

### 1.1 產品定位

不是單純的 Markdown Viewer，也不是一次性的 Side Project，而是長期經營的 **Personal Knowledge & Learning Platform**。

主要用途：
1. **技術知識閱讀**：瀏覽 AI 每日整理的技術性 Markdown 文章
2. **圖片閱讀與管理**：插圖、角色圖與照片；每張圖片附帶一組說明
3. **圖片互動**：家庭成員在圖片下方點讚、留言、回覆，彼此交流觀點
4. **知識分類**：多層 Tag、日期、主題與來源
5. **個人化學習**：持續累積技術知識庫
6. **跨裝置閱讀**：手機、平板、電腦，安裝後以接近原生 App 的方式操作
7. **長期功能擴充**：EPUB、PDF、筆記、書籤等

AI 的職責是**產生內容**，不是在閱讀時進行 RAG 問答（此界線已確認）。

### 1.2 七項核心設計原則

| 原則 | 說明 |
|---|---|
| Cost Efficiency | 優先利用既有 Microsoft 365 Personal 1TB OneDrive |
| Long-term Maintainability | 重視架構品質、模組邊界與長期維運 |
| Modular Architecture | 功能獨立、介面明確，避免高度耦合 |
| Content Independence | 內容更新不需要重新部署 App |
| Incremental Synchronization | 只處理變更資料，降低 API 與運算成本 |
| Extensibility | 預留未來內容格式與功能擴充能力 |
| Native-like Experience | 本機優先（Local-first）：畫面先由本地資料呈現，網路只負責背景同步；操作立即回饋，不讓使用者等待 OneDrive |

使用 Grok Build + Grok 開發，需建立明確的 **AI Agent Coding Rules**，並透過 **Angular CLI MCP Server** 讓 AI 取得與專案版本一致的 Angular 最佳實踐（見第十一章）。

---

## 二、整體技術架構

| 架構層 | 技術 | 主要責任 | 狀態 |
|---|---|---|---|
| AI Content Generation | Meta Muse / Grok Bot | 每日產生文章、圖片與圖片說明 | 已決定 |
| Content Ingestion | Meta Muse（Backend 受限投遞閘道）／Grok Bot（原生 OneDrive） | 分流投遞至 OneDrive `/Inbox`，Muse 不接觸 Graph Token | 已決定 |
| Backend Framework | Python FastAPI | API、內容索引、Catalog 與互動資料管理 | 已決定 |
| Backend Hosting | Google Cloud Run | 無伺服器後端執行環境；同一份程式部署成投遞閘道與完整模式後端 | 已決定 |
| Archive Trigger | Google Cloud Tasks | 投遞後觸發歸檔，失敗時重試（3.1.2） | 已決定（已上線） |
| Data Warehouse & Database | OneDrive Personal 1TB | 原始內容、JSON Catalog、UserData、系統狀態 | 已決定 |
| Storage API | Microsoft Graph | OneDrive 檔案存取與 Delta 變更偵測 | 待 PoC |
| Content Index | JSON Catalog（存放於 OneDrive） | 內容目錄與 Metadata；以 JSON 作為資料庫 | 已決定方向 |
| Frontend Framework | Angular 22.x + TypeScript（strict） | 使用者介面；Standalone、Signals、Zoneless | 已決定 |
| UI Components | Angular Material 3（22.x） | 預製樣式元件與主題系統 | 已決定 |
| Accessible Primitives | Angular Aria（`@angular/aria` 22.x） | 自訂樣式互動元件的無障礙行為 | 已決定 |
| AI Dev Tooling | Angular CLI MCP Server | AI 取得最佳實踐、查文件、建置、測試 | 已決定 |
| Frontend Hosting | GitHub Pages | PWA 靜態部署 | 規劃中 |
| Offline Storage | IndexedDB + Cache Storage | 離線目錄、內容、互動紀錄與寫入佇列 | 規劃中 |
| PWA | Angular Service Worker | 安裝、離線資源快取、版本更新 | 已決定（第一版可安裝） |
| Unit Test | Vitest（Angular CLI 預設） | 前端單元測試 | 已決定 |
| E2E Test | Playwright | 端對端與效能回歸測試 | 已決定 |
| Authentication（OneDrive） | Microsoft OAuth 2.0（擁有者） | Backend 存取 OneDrive | 待 PoC |
| Authentication（成員） | 自建帳號密碼（Argon2id 雜湊）+ JWT | 家庭成員登入 App | 已決定 |

> 版本基準：撰寫時 npm 最新穩定版為 `@angular/core` 22.3.4、`@angular/material`／`@angular/cdk`／`@angular/aria` 22.3.5、`@angular/cli` 22.3.2。專案建立時以當下最新穩定版為準，之後跟隨 `ng update` 每半年升級一次主版本。

### 程式碼託管與內容儲存的界線

| 用途 | 放置位置 | 說明 |
|---|---|---|
| 應用程式原始碼 | GitHub Repository | Angular、FastAPI 與相關工程文件 |
| PWA 靜態部署 | GitHub Pages | 僅部署前端建置產物 |
| 程式碼測試與 CI | GitHub Actions | 單元測試、契約測試、E2E |
| 文章、圖片、圖片說明、Catalog、UserData、系統狀態 | OneDrive | 唯一內容與資料來源 |

GitHub Repository 中可保留開發用範例或測試夾具，但正式閱讀內容一律以 OneDrive 為準。

### 明確不採用的技術

RAG、FAISS、Chroma、Vector Database、Embedding Pipeline、Microservices、PostgreSQL、NgModules、Zone.js、NgRx（以 Signals 取代）、Tailwind 等第二套樣式系統（以 Material 3 Design Tokens 為唯一樣式來源）。

> 並非技術上不可行，而是**目前的功能需求沒有足夠理由承擔額外的開發與維運成本**。OneDrive 上的 JSON Catalog 已足以擔任本平台的資料庫；Angular 內建的 Signals 已足以管理前端狀態。

---

## 三、整體資料流

### 3.1 AI 內容生產與歸檔

**Meta Muse（Backend 投遞閘道）／Grok Bot（原生 OneDrive）→ OneDrive `/Inbox`**

1. Meta Muse 或 Grok Bot 每日產生 Markdown、圖片，以及對應的 sidecar Metadata（圖片必須附帶說明，格式見 6.3 與 `docs/CONTENT_SCHEMA.md`）
2. 依來源分流投遞至 OneDrive `/Inbox/{yyyy-mm-dd}/`：
   - **Meta Muse**：經由 Backend 的**受限投遞閘道（Ingestion Gateway）**推送（驗證金鑰、檔名、檔案內容後由 Backend 寫入 `/Inbox`）；Muse 永遠不持有 Graph Token，也不直接連 OneDrive
   - **Grok Bot**：透過原生 OneDrive 連線直接寫入 `/Inbox`（檔名前綴 `grok--`）
3. 投遞閘道登記一個歸檔任務後回覆 Muse，再由 Google Cloud Tasks 呼叫完整模式後端開始歸檔；Grok Bot 直接寫入的檔案由下一個歸檔任務或手動歸檔處理（架構與原因見 3.1.2）
4. Backend 驗證檔案完整性與 sidecar 必填欄位，識別新增、修改、刪除的內容
5. Backend 指派穩定 Content ID，將通過驗證的內容寫入或移至 OneDrive `/Content`，並產生縮圖、顯示尺寸圖、尺寸資訊與佔位色等衍生資料
6. OneDrive 回傳檔案識別資訊（`itemId`、`eTag`）
7. Backend 更新對應的 JSON Catalog
8. 更新同步狀態，並在確認歸檔成功後清理已處理的 `/Inbox` 項目

**AI Agent 的定位**：內容生產者。Meta Muse 透過受限投遞閘道寫入 `/Inbox`；Grok Bot 透過原生 OneDrive 連線寫入 `/Inbox`。兩者皆不得寫入 `/Content`、`/Catalog`、`/UserData`、`/System`。

#### 3.1.1 投遞閘道資安防線（高資安標準）

雖然本平台為小範圍家庭使用，仍要求投遞閘道具備高資安防護，確保只接受認可的推送請求，阻擋惡意訊息與偽裝檔案：

| 防線 | 做法 |
|---|---|
| **來源身分驗證** | 每個外部 Agent 核發獨立 API Key／HMAC 簽章金鑰，存放於 Google Secret Manager；與家庭成員 JWT 及 Microsoft Graph Token 完全隔離。採常數時間比對，支援隨時撤銷與輪替；未授權請求一律回 `401`/`403` |
| **最小權限** | 閘道**只能寫入** `/ng-den/Inbox/{yyyy-mm-dd}/`，不可讀取、修改或刪除 `/Content`、`/Catalog`、`/UserData`、`/System` |
| **檔名與路徑防禦** | 拒絕任何路徑遍歷字元（`..`、`/`、`\`、null byte）；檔名由閘道依金鑰與宣告伺服器組裝（`{prefix}--{memberHandle}--{visibility}--{slug}`），Agent 不自訂檔名；前綴必須與 sidecar 的 `source`、權限段必須與 `visibility` 欄位一致 |
| **檔案大小限制** | Markdown ≤ 2 MB、sidecar JSON ≤ 256 KB、圖片 ≤ 20 MB；超過立即拒絕（`413`） |
| **檔案內容與圖片防禦** | 不只看副檔名：檢查 Magic Bytes 並以圖片函式庫（Pillow）實際解碼驗證，衍生圖重新編碼為 WebP；拒絕損毀檔、偽裝圖片、SVG（可能含腳本）或 Polyglot 檔案 |
| **惡意訊息／XSS 防禦** | 文字與 JSON 強制 UTF-8 與 Schema 驗證；前端渲染 Markdown 與圖片說明前一律嚴格 sanitize |
| **速率限制與稽核** | 單一 Agent 設定寫入頻率上限（例如每分鐘 60 次，超過回 `429`）；每次推送記錄時間、來源、IP、檔名、SHA-256 與核准／拒絕原因（絕不記錄金鑰） |

#### 3.1.2 Inbox 自動歸檔（2026-12-25 確認，2026-12-29 改由佇列觸發）

內容進入 `/Inbox` 後，Backend **自動**完成驗證並歸檔至 `/Content` 與 Catalog，不需人工執行歸檔指令。

正式環境的做法是「先收件、再歸檔」：投遞閘道把檔案存進 `/Inbox`，在 Google Cloud Tasks 登記一個歸檔任務，然後才回覆 Muse。Muse 不必等歸檔做完；歸檔由完整模式後端接手，做完才算結束。

**架構**

```mermaid
flowchart TD
    muse["Meta Muse"]
    grok["Grok Bot"]
    ingest["投遞閘道<br/>Cloud Run"]
    inbox[("OneDrive /Inbox<br/>收件匣")]
    queue["歸檔佇列<br/>Google Cloud Tasks"]
    full["完整模式後端<br/>Cloud Run"]
    store[("OneDrive /Content、/Catalog<br/>正式內容與目錄")]
    reader["閱讀器<br/>Angular PWA"]

    muse -->|"① 投遞"| ingest
    ingest -->|"② 存檔"| inbox
    ingest -->|"③ 登記歸檔任務"| queue
    ingest -->|"④ 登記後才回覆成功"| muse
    queue -->|"⑤ 呼叫歸檔，失敗會重試"| full
    inbox -->|"⑥ 讀取待歸檔內容"| full
    full -->|"⑦ 寫入正式內容，再清理 /Inbox"| store
    store -->|"讀取"| full
    full -->|"登入後提供內容"| reader
    grok -.->|"直接寫入，不會登記任務"| inbox
```

**各部分的用途**

| 部分 | 用途 |
|---|---|
| Meta Muse | 產生文章與圖片，投遞給閘道 |
| 投遞閘道 | 檢查金鑰與檔案、存進 `/Inbox`、登記歸檔任務、回覆 Muse；本身不歸檔 |
| `/Inbox` | 暫存收到的檔案；歸檔成功前原檔一直留著 |
| 歸檔佇列（Cloud Tasks） | 記住「有內容要歸檔」，負責呼叫後端，失敗時再試 |
| 完整模式後端 | 執行歸檔；同時也是閱讀器使用的後端 |
| `/Content` 與 Catalog | 正式內容與目錄 |
| 閱讀器 | 經完整模式後端讀取內容，不直接連 OneDrive |

投遞閘道與完整模式後端是同一份程式，以不同模式部署成兩個 Cloud Run 服務。實際服務名、佇列名與網址只放在部署環境，不寫入本文。

**為什麼這樣設計**

Cloud Run 預設只在處理請求時提供 CPU。原本閘道先回覆 Muse，再於背景歸檔；回覆一送出就幾乎沒有 CPU，閒置約 15 分鐘後執行個體也會關閉，歸檔常常做到一半就中斷。2026-12-29 有三篇貼文因此晚了約 2.5 到 6 小時才出現。改由佇列呼叫後，歸檔本身就是一個請求，執行期間一直有 CPU。

| 其他做法 | 不採用的原因 |
|---|---|
| 讓 Muse 等到歸檔做完 | Muse 要等好幾分鐘，也曾超過請求時限 |
| 定時排程 | 沒有新內容也要一直執行，有新內容時還要等到下一次排程 |
| CPU 一直開著 | 執行個體開著就計費，閒置後仍會關閉；歸檔中斷時沒有人負責重試 |
| 閘道直接呼叫後端 | 閘道若等結果，Muse 也得跟著等；若不等，呼叫失敗時沒有人記得要重試 |

**運作規則**

- **任務數量**：單張圖片與文章各登記一個任務。組圖等整組到齊才登記一個，不為每張圖各跑一次；未到齊時不提前歸檔（見 3.1.3）。若一時查不出是否到齊，仍會登記任務，以免整組沒人處理。
- **每次處理全部**：每個任務都會歸檔 `/Inbox` 裡所有已就緒的內容，不只處理觸發它的那一篇。
- **重試**：歸檔鎖被占用、失去鎖、網路錯誤、OneDrive 暫時性錯誤或時間用盡時，由 Cloud Tasks 重試。最多嘗試 8 次，各次等待合計約 45 分鐘。8 次都失敗時，檔案留在 `/Inbox`，等下一個任務或手動歸檔。
- **不重試的錯誤**：內容不合格等重試也無用的錯誤只記錄下來，檔案留在 `/Inbox`。
- **任務登記失敗**：閘道會先在同一請求內再試，最多 3 次。仍失敗時 Muse 依然收到成功，因為檔案已安全存進 `/Inbox`；系統寫入一行 ERROR 日誌，內容等下一個任務或手動歸檔。閘道仍在執行時，下一次投遞會補登記，即使那次的組圖尚未到齊。不退回背景歸檔，以免又被中斷並與其他歸檔重疊。
- **直接寫入 `/Inbox` 的檔案**：例如 Grok Bot 以原生 OneDrive 連線寫入時，不會登記任務。正式環境不監看 `/Inbox`，這類檔案要等下一個歸檔任務或手動歸檔。
- **身分驗證**：任務帶有專用服務帳號的 OIDC Token。後端確認 Token 由 Google 簽發、尚未過期、對象（audience）是自己，而且來自該服務帳號，才開始歸檔。任務內容不放擁有者金鑰。
- **歸檔鎖**：同一時間只能有一個歸檔在寫入，以 OneDrive `/System/archive.lock` 控制，佇列任務與手動歸檔都要先取得。鎖的效期 10 分鐘，執行中約每 2.5 分鐘續期一次；失去鎖時停止後續寫入，結束時釋放。執行者意外中斷時，鎖到期後可被接手。
- **時間上限**：一次任務最長 30 分鐘。執行超過 25 分鐘就不再開始新的貼文，先保存進度並釋放鎖，剩下的由重試接續。
- **同一來源只寫一次**：新的 Content ID 在寫入 `/Content` 之前先存進 `/System/ingestion-state.json`。寫到一半中斷時，重試沿用同一個 ID 接著寫完；同一組來源檔再次出現時也沿用既有 ID，不新增第二篇貼文。
- **重複檢查的成本**：依序查匯入狀態、Catalog，最後列一次當月資料夾，只讀 Catalog 沒有列出的項目。單張圖片與文章只在檔案大小相同時才下載比對。讀取次數不得隨當月貼文數增加。
- **失敗互不影響**：每歸檔一篇就保存一次匯入狀態；單一項目或組圖遇到網路逾時、斷線時只記為該項失敗，其餘照常歸檔。只有內容已寫入 `/Content` 且 Catalog 更新成功，才清理 `/Inbox`。

**設定**：入口沿用 `POST /api/v1/system/inbox-sync`。`ARCHIVE_TASKS_QUEUE`、`ARCHIVE_TASKS_URL`、`ARCHIVE_TASKS_SERVICE_ACCOUNT` 必須三個一起設定，只設定一部分時服務拒絕啟動。設定後，兩個服務都關閉背景歸檔與定期監看。本機開發不設定佇列時，才由本機後端在背景歸檔並定期監看 `/Inbox`。

**成本（估算）**：預期落在免費額度內。Cloud Tasks 每月前 100 萬次操作免費，家庭用量遠低於此。Cloud Run 以每天 20 次、每次約 100 秒估算，每月約 60,000 vCPU 秒；免費額度約 180,000 vCPU 秒，由同一個帳單帳戶共用。每天次數是假設，實際費用以帳單為準。

#### 3.1.3 組圖合併歸檔（2026-12-25 確認）

同一日期資料夾、同一擁有者、同一 `visibility`、同一 `group.slug` 的圖片，視為一篇組圖貼文：

- 必須每一個 `order` 都到齊，才合併歸檔為**一篇**貼文（共用一組點讚與留言）
- 尚未到齊的組圖**留在 `/Inbox`**，不拆成多篇單圖，也不提前歸檔
- 未帶 `group` 的單張圖片仍依既有流程獨立歸檔
- 閱讀器顯示組圖時沿用同一規則：同一日期、同一擁有者、同一 `visibility`、同一 `group.slug` 視為一組。若舊 Catalog 仍把組內每張圖列成獨立項目，前端依此合併成一張封面卡片，不另發明分組規則（見 8.12）

**OneDrive 的定位**：同時是 **Data Warehouse** 與 **Database**。永久保存 Markdown、圖片、圖片說明、未來支援的內容，並以 JSON 保存 Catalog、UserData 與系統狀態。OneDrive 是唯一真相來源（Single Source of Truth）。

**Backend 的定位**：負責收件與歸檔、驗證與索引、產生衍生媒體、更新 JSON Catalog、寫入互動紀錄，以及維護同步狀態。

建議 AI Agent 先寫入 `/Inbox`，待 Backend 完成驗證與編目後再進入 `/Content`。若後續確認 Agent 可穩定寫入完整且符合命名規範的內容，仍可評估改為直接寫入 `/Content`；無論採用哪一種路徑，Catalog 與系統狀態都只由 Backend 更新。

### 3.2 使用者閱讀流程（Local-first）

**Angular PWA →（本地快取）→ FastAPI → OneDrive**

1. Service Worker 直接從快取提供 App Shell，畫面立即出現（不等網路）
2. 從 IndexedDB 讀取上次的 Manifest、Catalog 與互動摘要，**立即渲染清單**
3. 背景檢查是否存在新版 Manifest；有變更才下載差異的年度 Catalog
4. 新資料抵達後以 Signals 局部更新畫面，不整頁重繪、不跳動捲動位置
5. 使用者點選內容時，優先使用本地快取；未快取時才經 Backend 透過 Microsoft Graph 取得
6. Angular 顯示 Markdown 或圖片（含說明、點讚與留言）
7. 視快取政策保存內容供離線閱讀

**不一定每次閱讀都必須重新向 OneDrive 下載內容**，這是離線架構與流暢體驗的核心。

目前實作（2026-12-28）：

- 裝置上已有登入資訊時，不等伺服器就進入頁面，並在背景換發 Token。換發完成前送出的請求會等它完成
- 只有伺服器回覆登入無效（HTTP 401）才結束登入。斷線或伺服器錯誤時保留登入與已顯示的內容，並顯示「目前顯示上次的內容，暫時無法更新。」與「再試一次」
- 年度 Catalog 以 `revision` 判斷是否變更，相同就不下載。因此**任何方式修改 Catalog 檔，都必須同時增加該檔與 manifest 的 `revision`**，否則已保存舊目錄的裝置看不到變更
- 互動摘要、互動檔與 Outbox 尚未存到裝置

### 3.3 使用者互動流程（點讚、留言）

**Angular（樂觀更新）→ IndexedDB Outbox → FastAPI → OneDrive `/UserData/Interactions`**

1. 使用者點讚或送出留言，畫面**立即**反映結果（Optimistic UI）
2. 該操作以帶有唯一 `opId` 的紀錄寫入 IndexedDB 寫入佇列（Outbox）
3. 有網路時背景送出至 Backend；離線時保留，待恢復連線、App 回到前景時自動重送
4. Backend 以 `opId` 確保冪等，使用 `eTag`／`If-Match` 寫入 OneDrive 互動檔
5. 成功後以伺服器回傳的版本取代本地暫存；失敗且不可重試時回滾畫面並以 Snackbar 告知

詳細資料模型見第六章。

### 3.4 內容搜尋流程

目前以傳統索引為主：標題搜尋、Tag 搜尋、日期篩選、內容類型篩選、來源篩選；圖片可搜尋標題與簡短說明（caption）。未來可增加 Markdown 與圖片完整說明的全文搜尋。不需要 LLM 或 RAG。第一階段直接搜尋 Angular 已載入的 Catalog；未來需跨年度全文搜尋再建立獨立搜尋索引。

---

## 四、OneDrive 儲存架構

使用 Microsoft 365 Personal + OneDrive 1TB。OneDrive 同時作為資料倉儲與資料庫：原始內容、JSON Catalog、UserData、系統狀態全部存放於此。

### 4.1 建議目錄架構

```text
/ng-den                                     ← OneDrive 根目錄下的資料根目錄
│
├── /Inbox                                       ← 統一日期收件，不分來源資料夾
│   └── /2026-12-24
│       ├── muse--owner--family--article-slug.md
│       ├── muse--owner--family--article-slug.meta.json
│       ├── muse--member--private--sunset-temple.png
│       ├── muse--member--private--sunset-temple.meta.json    ← 圖片說明 sidecar（必填）
│       ├── grok--owner--family--article-slug.md
│       └── grok--owner--family--article-slug.meta.json
│
├── /Content                                     ← 依 visibility 分區（private 僅本人、family 全家可見）
│   ├── /Family                                  ← 通用內容：所有家庭成員可見
│   │   ├── /Articles/2026/12/…
│   │   └── /Images/2026/12/img_01JFX7…/         ← original.png / display.webp / thumb.webp / meta.json
│   └── /Private/{memberId}                      ← 個人內容：只有該成員本人可見（擁有者也看不到他人的）
│       ├── /Articles/2026/12/…
│       └── /Images/2026/12/img_…/
│
├── /Catalog
│   ├── /family                                  ← 全家共用分區
│   │   ├── manifest.json
│   │   ├── articles-2026.json
│   │   └── images-2026.json
│   └── /private/{memberId}/                     ← 每位成員專屬分區（結構同上）
│       └── manifest.json …
│
├── /UserData
│   ├── members.json                           ← 家庭成員名單、角色、登入身分對應
│   ├── /Users
│   │   └── /usr_01JFZ3…                      ← 每位成員一個資料夾
│   │       ├── preferences.json               ← 含主題設定
│   │       ├── bookmarks.json
│   │       └── reading-progress.json
│   └── /Interactions                          ← 所有成員共用
│       ├── interaction-summary-2026.json      ← 各內容的點讚數、留言數摘要
│       └── /2026
│           └── img_01JFX7….json              ← 單一內容的點讚與留言
│
└── /System
    ├── credentials.json                       ← 成員密碼雜湊（僅 Backend 讀寫）
    ├── ingestion-state.json
    ├── delta-token.json
    └── sync-history.json
```

這是建議的邏輯結構，正式目錄與命名仍可調整。年份資料夾一律依內容的 `createdAt` 決定，之後不再搬移。

資料根目錄 `/ng-den` 位於 OneDrive 根目錄，與程式碼庫（本機路徑由 `LOCAL_REPO_PATH` 指定）是**兩個不同的資料夾**，正式內容不可放進程式碼庫。Backend 以設定值 `ONEDRIVE_ROOT=/ng-den` 指定資料根目錄，不寫死在程式碼中。

### 4.2 寫入責任與並行控制

| 路徑 | 寫入者 | 說明 |
|---|---|---|
| `/Inbox` | Meta Muse、Grok Bot | AI Agent 唯一允許寫入的內容入口 |
| `/Content/Family`、`/Content/Private/{memberId}` | Backend | 驗證通過後的正式內容，依 `visibility` 分區；Agent 不直接改寫已編目檔案 |
| `/Catalog/family`、`/Catalog/private/{memberId}` | Backend | JSON 資料庫；前端與 Agent 皆不可直接覆寫。每位成員只讀通用＋自己的私人分區 |
| `/UserData/members.json` | Backend（僅擁有者／管理員操作） | 成員名單與角色 |
| `/UserData/Users/{userId}` | Backend（代表該成員） | 個人偏好、書籤、閱讀進度；需處理同一成員跨裝置同時更新 |
| `/UserData/Interactions` | Backend（代表各成員） | 點讚與留言；多位成員可能同時寫入同一檔案 |
| `/System` | Backend | Delta Token、匯入狀態、同步歷史 |

並行與衝突處理原則：
- 不同 Agent 統一寫入 `/Inbox/{date}/`，靠檔名前綴（`muse--`／`grok--`）區分來源並避免同名碰撞；前綴必須與 sidecar 的 `source` 欄位一致（對照表見 `docs/CONTENT_SCHEMA.md` 第 0 節）
- 內容權限以 sidecar／Catalog 的 `visibility`＋`ownerMemberId` 為準（檔名權限段僅供辨識）；`private` 歸入 `/Content/Private/{memberId}` 與 `/Catalog/private/{memberId}`，`family` 歸入 `/Content/Family` 與 `/Catalog/family`；未宣告預設 `private`，擁有者亦不得檢視他人私人內容
- 同一路徑若可能被重複提交，檔名應包含穩定 Content ID 或日期＋slug，避免無意義的重複檔
- Backend 更新 Catalog、UserData、System 時使用 OneDrive `eTag`／`If-Match`，衝突時重新讀取、重新套用操作後再寫入
- Inbox 歸檔必須跨行程互斥：以 `/System/archive.lock` 串行兩個以上的歸檔寫入者，取得、接手與續期都以 `If-Match` 條件寫入。同一來源檔已歸檔時沿用既有 Content ID，不得因重疊執行再寫一篇 Catalog 項目
- 未完成上傳的檔案不得進入 Catalog；Backend 應以檔案大小穩定、必要 sidecar Metadata 齊全作為可處理條件
- `/Inbox` 項目僅在內容已寫入 `/Content` 且 Catalog 更新成功後才清理
- 互動資料**依內容分檔**（一張圖片一個互動檔），把衝突範圍縮小到「同一張圖片被多位成員同時操作」
- 家庭成員**永遠不會直接取得 OneDrive 存取權**；所有寫入都經 Backend 驗證身分與權限後，以擁有者授權代為寫入

---

## 五、JSON Catalog：核心索引設計

核心想法：**OneDrive 是唯一真相來源；JSON Catalog 是存放在 OneDrive 上的資料庫與內容索引。以年度為單位分割，使用增量更新，前端按需載入。**

Catalog 不保存文章或圖片本體，也不保存完整的圖片說明，只保存**列表畫面需要的 Metadata** 與 OneDrive 位置資訊。若 Catalog 損毀，應能從 OneDrive `/Content` 重新掃描並重建。

### 5.1 Manifest

Library 的入口。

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

前端不需一次下載所有年份的 Catalog：
- 首次載入：當年 Catalog
- 瀏覽 2025：按需載入 2025 Catalog
- 回到 2026：使用本地快取
- 以 `revision` 判斷年度 Catalog 是否需要重新下載

### 5.2 Content Item（文章）

```json
{
  "id": "art_01JFX8Q2M4T7Y9B3K5N6P8R0S2",
  "type": "article",
  "title": "GitHub Copilot Agent Architecture",
  "createdAt": "2026-12-17T08:00:00+08:00",
  "updatedAt": "2026-12-17T08:00:00+08:00",
  "tags": ["技術文章", "GitHub", "Copilot", "AI Agent", "工具呼叫"],
  "source": "grok-bot",
  "storage": {
    "provider": "onedrive",
    "driveId": "...",
    "itemId": "...",
    "eTag": "..."
  }
}
```

### 5.3 Content Item（圖片）

圖片項目額外保存**避免版面跳動與提升流暢度所需的資料**（尺寸、佔位色、模糊預覽），以及多種尺寸的檔案位置。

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
  "width": 2048,
  "height": 1536,
  "dominantColor": "#8a5a3c",
  "blurhash": "LKF~gS~qIUM{_3xuRjWB9ZM{j[of",
  "metaRevision": 1,
  "storage": {
    "provider": "onedrive",
    "driveId": "...",
    "folderItemId": "...",
    "meta":     { "itemId": "...", "eTag": "..." },
    "variants": {
      "thumb":    { "itemId": "...", "eTag": "...", "width": 480,  "height": 360,  "bytes": 38211 },
      "display":  { "itemId": "...", "eTag": "...", "width": 1600, "height": 1200, "bytes": 241870 },
      "original": { "itemId": "...", "eTag": "...", "width": 2048, "height": 1536, "bytes": 3120554 }
    }
  }
}
```

| 欄位 | 用途 |
|---|---|
| `caption` | 網格、卡片下方的一句話說明（≤ 80 字） |
| `alt` | 無障礙替代文字，`<img alt>` 使用（≤ 125 字） |
| `width`／`height` | 圖片載入前即可保留正確比例的空間，避免版面跳動（CLS） |
| `dominantColor`／`blurhash` | 圖片載入前的佔位底色與模糊預覽 |
| `metaRevision` | 完整說明（`meta.json`）的版本；前端以此判斷本地快取的說明是否過期 |
| `variants` | 依情境選擇縮圖、顯示圖或原圖，避免在網格中下載原圖 |

### 三個重要原則

1. **Content ID 與 OneDrive Item ID 分離**：平台使用自己的穩定 Content ID，OneDrive Item ID 只是儲存位置識別。Content ID 是圖片、說明、互動紀錄、書籤、URL 之間**唯一的關聯鍵**（見 6.1）。
2. **Catalog 必須具備 Schema Version**：未來修改 Metadata 結構才能安全升級。
3. **Manifest 應最後更新**：先完成內容歸檔與新版年度 Catalog，再發布新版 Manifest，降低前端讀取不完整索引的風險。

正式實作還應考慮不可變版本檔案、ETag 與並行更新控制。Catalog 可由 OneDrive 內容重建，因此它是資料庫與索引，但不是唯一不可替代的原始資料。

**Catalog 不包含互動資料**（點讚數、留言數）。互動是使用者資料，與 AI 內容的生命週期不同；分開存放才能維持「Catalog 可由 `/Content` 重建」的原則。

---

## 六、圖片說明與互動資料模型

### 6.1 關聯總覽：以 Content ID 為唯一鍵

```text
                       Content ID：img_01JFX7…
                                │
   ┌────────────────┬───────────┼─────────────────┬────────────────────┐
   ▼                ▼           ▼                 ▼                    ▼
圖片檔案          圖片說明     Catalog 項目       互動檔                互動摘要
/Content/Family/Images/（或 Private/{memberId}/Images/）  meta.json    images-2026.json   /UserData/Interactions/  interaction-summary-
2026/12/img_…/    （同資料夾） 中的一筆           2026/img_….json          2026.json 中的一筆
original/display/
thumb
```

| 資料 | 位置 | 寫入者 | 生命週期 | 可否重建 |
|---|---|---|---|---|
| 圖片檔案 | `/Content/Family/Images/{yyyy}/{mm}/{contentId}/` 或 `/Content/Private/{memberId}/Images/{yyyy}/{mm}/{contentId}/`（依 `visibility`） | Backend（來自 Agent） | 與內容相同 | 原圖不可重建；衍生圖可重建 |
| 圖片說明 | 同資料夾 `meta.json` | Backend（來自 Agent，未來可由使用者編輯） | 與內容相同，可修訂 | 不可重建（原始資料） |
| Catalog 項目 | `/Catalog/family/images-{yyyy}.json` 或 `/Catalog/private/{memberId}/images-{yyyy}.json` | Backend | 由前兩者推導 | 可由 `/Content` 重建 |
| 互動檔 | `/UserData/Interactions/{yyyy}/{contentId}.json` | Backend（代表各成員） | 與成員相關 | 不可重建（原始資料） |
| 互動摘要 | `/UserData/Interactions/interaction-summary-{yyyy}.json` | Backend | 由互動檔推導 | 可由互動檔重建 |

設計要點：
- **圖片與說明放在同一資料夾**：搬移、備份、刪除時永遠一起處理，不會出現「有圖無說明」
- **說明是原始資料、Catalog 只放摘要**：列表只需要 `title`／`caption`／`alt`，完整說明在進入圖片詳情頁時才載入
- **互動與內容分離**：重建 Catalog、重新產生縮圖、修訂說明都不會影響點讚與留言
- **路徑可由 Content ID 與年份直接推算**：不需要額外的對照表（權限分區由 Catalog 的 `visibility` 決定，不由檔名猜測）
- **權限隔離在清單層**：私人內容不會出現在他人下載的 Catalog 中，不是「下載後在前端隱藏」；擁有者與管理員同樣看不到他人的 `private` 內容
- **互動模型通用化**：以 `targetType` + `targetId` 表示互動對象，未來文章也能直接套用點讚與留言

### 6.2 Content ID 規則

- 格式：`{前綴}_{ULID}`，前綴為 `img`（圖片）、`art`（文章）、`cmt`（留言）、`op`（操作）、`usr`（成員）
- ULID 具時間排序性，適合作為檔名與清單排序依據
- **由 Backend 在首次歸檔時產生**，之後永不改變；Agent 只提供 slug 作為參考
- 冪等判斷：Backend 在 `ingestion-state.json` 記錄冪等鍵「`source | inbox basename | SHA-256`」與 Content ID 的對應；同一內容重複送入時沿用既有 Content ID，不建立新項目（見 `docs/CONTENT_SCHEMA.md` 第 5 節）
- 前端路由直接使用 Content ID：`/gallery/img_01JFX7…`，可分享、可加入書籤、可離線開啟

### 6.3 圖片說明檔（`meta.json`）

AI Agent 在 `/Inbox/{date}/` 以 `{prefix}--{memberHandle}--{visibility}--{slug}.meta.json` 提交（前綴與 `source`、權限段與 `visibility`／`ownerMemberId` 須依對照表一致），Backend 驗證並補上系統欄位後，依 `visibility` 存入 `/Content/Family/.../{contentId}/meta.json` 或 `/Content/Private/{ownerMemberId}/.../{contentId}/meta.json`。完整投遞與驗證規則見 `docs/CONTENT_SCHEMA.md`。

```json
{
  "schemaVersion": 1,
  "id": "img_01JFX7A9C2D4E6F8G0H2J4K6M8",
  "revision": 1,
  "title": "夕照下的庭院山門",
  "caption": "黃昏逆光下的山門與石階，強調層次與空氣感。",
  "alt": "夕陽從山門後方照射，石階向上延伸至紅色山門",
  "description": "## 畫面重點\n\n山門位於畫面上方三分之一……\n\n## 構圖技巧\n\n- 逆光剪影\n- 引導線（石階）",
  "tags": ["庭院", "建築", "黃昏", "逆光", "山門"],
  "source": "meta-muse",
  "createdAt": "2026-12-24T18:30:00+08:00",
  "updatedAt": "2026-12-24T18:30:00+08:00",
  "generation": {
    "model": "…",
    "prompt": "…"
  }
}
```

| 欄位 | 必填 | 說明 |
|---|---|---|
| `title` | 是 | 標題 |
| `caption` | 是 | 一句話說明，同步至 Catalog |
| `alt` | 是 | 無障礙替代文字，同步至 Catalog |
| `description` | 是 | 完整說明，GitHub Flavored Markdown；前端顯示前必須 sanitize |
| `tags` | 是 | 至少一個；Muse 投遞時至少 5 個並盡量細化 |
| `id`、`revision`、`createdAt`、`updatedAt` | 系統 | 由 Backend 填入；Agent 提交時可省略 |
| `generation` | 否 | AI 產生資訊，用於追溯 |

說明修訂時 `revision` 加一，Backend 同步更新 Catalog 中的 `metaRevision`。

### 6.4 互動檔（每個內容一個檔案）

```json
{
  "schemaVersion": 1,
  "targetType": "image",
  "targetId": "img_01JFX7A9C2D4E6F8G0H2J4K6M8",
  "revision": 7,
  "updatedAt": "2026-12-25T09:12:44+08:00",
  "likes": [
    { "userId": "usr_01JFZ3OWNER…", "createdAt": "2026-12-24T21:03:10+08:00" },
    { "userId": "usr_01JFZ4MEMB…",   "createdAt": "2026-12-25T07:41:02+08:00" }
  ],
  "comments": [
    {
      "id": "cmt_01JFY2B7…",
      "parentId": null,
      "authorId": "usr_01JFZ3OWNER…",
      "body": "石階的引導線很漂亮，可以當作構圖範例。",
      "createdAt": "2026-12-24T21:05:00+08:00",
      "updatedAt": "2026-12-24T21:05:00+08:00",
      "deletedAt": null,
      "deletedBy": null
    },
    {
      "id": "cmt_01JFZ9K2…",
      "parentId": "cmt_01JFY2B7…",
      "authorId": "usr_01JFZ4MEMB…",
      "body": "這是去年去的那次嗎？",
      "createdAt": "2026-12-25T07:42:30+08:00",
      "updatedAt": "2026-12-25T07:42:30+08:00",
      "deletedAt": null,
      "deletedBy": null
    }
  ],
  "recentOpIds": ["op_01JFY2B6…", "op_01JFY2B7…"]
}
```

規則：
- **點讚**是「每位使用者對每個內容一筆」的集合，使用 `PUT`（按讚）／`DELETE`（取消）語意，重複送出結果相同
- **留言**的 `id` 由前端產生（ULID），讓離線新增的留言在同步前就有穩定識別，同步後不需替換
- 留言採**軟刪除**（`deletedAt`、`deletedBy`），保留一層回覆（`parentId`），內文為純文字、上限 1000 字；已刪除的留言顯示為「此留言已刪除」，保留回覆串結構
- 留言只保存 `authorId`，**不複製成員名稱與頭像**；顯示時由 `members.json` 對應，成員改名後所有舊留言自動顯示新名稱
- `recentOpIds` 保留最近 200 筆已處理的操作 ID，用於重送時的冪等判斷
- 互動檔在**第一次互動時才建立**；沒有互動的內容不產生檔案
- 多位成員同時寫入同一互動檔時，Backend 以 `eTag` 衝突重試：重新讀取最新檔案、重新套用該操作、再寫入；因為按讚是集合操作、留言以 ID 新增，重新套用不會產生衝突結果

### 6.5 互動摘要（給網格與清單使用）

網格畫面要顯示每張圖片的讚數與留言數，但不能為了每張圖片各讀一個檔案。因此 Backend 每次寫入互動檔後，同步更新該年度的摘要：

```json
{
  "schemaVersion": 1,
  "year": 2026,
  "revision": 311,
  "items": {
    "img_01JFX7A9C2D4E6F8G0H2J4K6M8": {
      "likedBy": ["usr_01JFZ3OWNER…", "usr_01JFZ4MEMB…"],
      "commentCount": 2,
      "lastCommentAt": "2026-12-25T07:42:30+08:00",
      "revision": 7
    }
  }
}
```

- 摘要是所有成員共用的檔案，因此**不存「我是否按讚」**，改存 `likedBy` 成員清單；前端以目前登入的 `userId` 計算 `likedByMe`，讚數即清單長度
- 家庭規模（十人以內）下 `likedBy` 清單很小，可以直接顯示「成員甲、成員乙等 3 人說讚」
- 前端隨年度 Catalog 一起載入並快取於 IndexedDB
- 摘要可由互動檔完整重建；寫入衝突時以 `eTag` 重試，或延後由對帳作業修正
- 若未來成員數或互動量增加導致摘要成為寫入熱點，再改為 Backend 定期彙整

### 6.6 互動 API 契約（草案）

| 方法 | 路徑 | 說明 |
|---|---|---|
| `GET` | `/api/v1/images/{contentId}` | 圖片詳情，含完整說明 |
| `GET` | `/api/v1/media/{contentId}/{variant}?v={eTag}` | 圖片檔案；`variant` 為 `thumb`／`display`／`original` |
| `GET` | `/api/v1/interactions/{targetType}/{targetId}` | 單一內容的點讚與留言 |
| `GET` | `/api/v1/interactions/summary?year=2026` | 年度互動摘要 |
| `PUT` | `/api/v1/interactions/{targetType}/{targetId}/like` | 按讚（冪等） |
| `DELETE` | `/api/v1/interactions/{targetType}/{targetId}/like` | 取消讚（冪等） |
| `POST` | `/api/v1/interactions/{targetType}/{targetId}/comments` | 新增留言；Body 含前端產生的 `id` |
| `PATCH` | `/api/v1/interactions/{targetType}/{targetId}/comments/{commentId}` | 編輯留言 |
| `DELETE` | `/api/v1/interactions/{targetType}/{targetId}/comments/{commentId}` | 軟刪除留言 |
| `POST` | `/api/v1/auth/login` | 帳號密碼登入，回傳 Access Token 與 Refresh Token |
| `POST` | `/api/v1/auth/refresh` | 以 Refresh Token 換新的 Access Token |
| `POST` | `/api/v1/auth/logout` | 登出（使該裝置的 Refresh Token 失效） |
| `PUT` | `/api/v1/me/password` | 修改自己的密碼（需輸入舊密碼） |
| `GET` | `/api/v1/me` | 目前登入成員的資料與角色 |
| `PATCH` | `/api/v1/me` | 修改自己的顯示名稱與頭像色 |
| `GET` | `/api/v1/members` | 成員公開資料（名稱、頭像色），供留言顯示 |

成員開通、重設密碼、修改角色、停用等管理功能，第一版以 Backend 命令列工具執行（見 6.8），之後的管理後台頁面再提供對應的 `/api/v1/admin/members` API。

- 除登入、更新 Token 與健康檢查外，所有請求帶 `Authorization: Bearer {access token}`（見 9.2），Backend 驗證後解析為 `userId`，**前端送來的 `userId`／`authorId` 一律不採信**
- 互動摘要與互動檔的 `GET` 支援 `ETag`／`If-None-Match`，資料未變時回應 `304`，供輪詢使用
- 所有寫入請求帶 `Idempotency-Key: {opId}` 標頭；回應包含最新 `revision`，前端以此更新本地狀態
- 權限不足回應 `403`，前端回滾樂觀更新；每位成員有寫入頻率限制（例如每分鐘 30 次），超過回應 `429`

### 6.7 前端互動狀態與離線佇列

```text
使用者點讚
   │
   ├─► Signal 狀態立即更新（likedByMe = true、likeCount + 1），按鈕動畫回饋
   ├─► IndexedDB：更新本地互動快取 + 寫入 Outbox { opId, method, url, body, createdAt, attempts }
   │
   └─► OutboxService（有網路時立即、離線時等待 online／visibilitychange 事件）
          ├─ 成功 → 以伺服器 revision 覆蓋本地 → 移出 Outbox
          ├─ 可重試錯誤（網路、429、5xx）→ 指數退避重試
          └─ 不可重試錯誤（4xx）→ 回滾畫面 → Snackbar 告知
```

- 同一內容的連續操作合併處理：快速連點「讚／取消讚」只送出最後狀態
- 留言在同步完成前顯示「傳送中」狀態，可取消
- iOS Safari 不支援 Background Sync API，因此以「App 開啟或回到前景時清空 Outbox」為主要機制，Background Sync 僅作為加分項
- **IndexedDB 依成員分區**（資料庫名稱含 `userId`）：同一台裝置（例如家中共用平板）切換成員時，不會看到或送出別人的 Outbox 與個人資料；登出時先嘗試送出 Outbox，無法送出則提示使用者
- 背景重新整理互動資料時，其他成員的新留言以局部更新插入，並顯示「有 N 則新留言」提示，不打斷正在輸入的留言

#### 定期輪詢（取代推播通知）

不做推播通知。其他成員的新留言與按讚，由 App 定期查詢取得：

| 情境 | 查詢對象 | 頻率 |
|---|---|---|
| App 在前景、瀏覽清單或網格 | 年度互動摘要 | 每 60 秒 |
| App 在前景、停留在圖片詳情頁 | 該圖片的互動檔 | 每 20 秒 |
| App 切到背景或畫面隱藏（`visibilitychange`） | — | 暫停 |
| App 回到前景、網路恢復、手動下拉重新整理 | 目前畫面的資料 | 立即查詢一次 |

- 每次查詢帶上次的 `ETag`（`If-None-Match`），沒有變更時 Backend 回應 `304`，幾乎不耗流量
- 連續多次查詢失敗時拉長間隔（指數退避，上限 5 分鐘），恢復後回到正常頻率
- 「新留言」標記在本機計算：每位成員在 IndexedDB 記錄每張圖片的「最後查看時間」，與摘要的 `lastCommentAt` 比較；有比自己最後查看時間更新的他人留言，就在網格縮圖上顯示小圓點
- Backend 可在 Cloud Run 執行個體記憶體中短暫快取摘要（例如 10 秒），減少輪詢對 Graph API 的請求；這只是快取，不是永久狀態

### 6.8 成員與權限

#### 成員名單（`/UserData/members.json`）

```json
{
  "schemaVersion": 1,
  "revision": 5,
  "members": [
    {
      "userId": "usr_01JFZ3OWNER…",
      "displayName": "成員甲",
      "avatarColor": "#3b6ea5",
      "username": "member-a",
      "role": "owner",
      "status": "active",
      "createdAt": "2026-12-25T10:00:00+08:00"
    },
    {
      "userId": "usr_01JFZ4MEMB…",
      "displayName": "成員乙",
      "avatarColor": "#a5523b",
      "username": "member-b",
      "role": "member",
      "status": "active",
      "createdAt": "2026-12-25T10:30:00+08:00"
    }
  ]
}
```

#### 登入憑證（`/System/credentials.json`，僅 Backend 讀寫）

```json
{
  "schemaVersion": 1,
  "revision": 9,
  "credentials": {
    "usr_01JFZ4MEMB…": {
      "passwordHash": "$argon2id$v=19$m=19456,t=2,p=1$…",
      "mustChangePassword": true,
      "passwordChangedAt": "2026-12-25T10:30:00+08:00",
      "tokenVersion": 1,
      "failedLoginCount": 0,
      "lockedUntil": null
    }
  }
}
```

- `userId` 是平台自己的成員 ID；`username`（登入帳號）可修改，不影響留言歸屬
- 成員公開資料與密碼雜湊**分檔存放**：`members.json` 可經 API 提供給前端顯示，`credentials.json` 永遠不經任何 API 回傳
- 不保存明碼密碼；不收集 Email、電話等個資
- `tokenVersion` 用於強制登出：重設密碼或停用成員時加一，該成員所有裝置的 Token 立即失效
- 停用成員（`status: disabled`）後無法登入，但保留其留言與按讚紀錄

#### 角色權限

| 操作 | owner（擁有者） | admin（管理員） | member（成員） | viewer（訪客） |
|---|---|---|---|---|
| 瀏覽文章、圖片、說明 | ✓ | ✓ | ✓ | ✓ |
| 按讚、取消讚 | ✓ | ✓ | ✓ | — |
| 留言、回覆 | ✓ | ✓ | ✓ | — |
| 編輯自己的留言 | ✓ | ✓ | ✓ | — |
| 刪除自己的留言 | ✓ | ✓ | ✓ | — |
| 刪除他人的留言（管理） | ✓ | ✓ | — | — |
| 修改自己的密碼、顯示名稱、頭像色 | ✓ | ✓ | ✓ | ✓ |
| 開通成員、重設密碼、修改角色、停用成員 | ✓ | ✓（不可變更 owner；第一版僅命令列） | — | — |
| 修改圖片說明、管理內容 | ✓ | — | — | — |
| 系統設定、OneDrive 授權 | ✓ | — | — | — |

- 權限檢查**只在 Backend 執行**；前端依角色隱藏按鈕只是體驗優化，不是安全機制
- owner 只有一位，即 OneDrive 擁有者；owner 登入 App 同樣使用平台帳號密碼，與其 Microsoft 帳號無關
- OneDrive 授權、列出／寫入 OneDrive、中斷連線與 inbox sync 屬於擁有者操作。Backend 必須拒絕未持有擁有者憑證的呼叫；家人登入 JWT（含 owner 角色）不能當作該憑證。這項拒絕必須在應用層完成，不能只靠 Cloud Run IAM。唯一例外是 inbox sync 另外接受歸檔佇列專用服務帳號的 OIDC Token，該 Token 不能用於其他擁有者路由

#### 帳號開通流程（第一版：命令列工具）

不開放自行註冊。第一版由 owner 在自己的電腦執行 Backend 附帶的命令列工具管理帳號，工具透過 Microsoft Graph 直接讀寫 `members.json` 與 `credentials.json`：

```bash
uv run family-admin create-user --username member-b --display-name 成員乙 --role member
#   → 產生一組隨機初始密碼並顯示一次
uv run family-admin reset-password --username member-b
uv run family-admin set-role --username member-c --role admin
uv run family-admin disable --username guest
uv run family-admin list
```

1. owner 執行 `create-user`，取得隨機初始密碼
2. 透過 LINE 或當面把帳號與初始密碼交給家人
3. 家人第一次登入時，App 強制要求設定新密碼（`mustChangePassword`）
4. 忘記密碼時由 owner 執行 `reset-password`，再次產生初始密碼；舊的登入狀態全部失效

之後的管理後台頁面（Members 模組）提供相同功能的畫面版本，底層邏輯共用 Member Service。

---

## 七、Backend 架構

只需一個 FastAPI 應用，採用 **Modular Monolith**：單一程式碼庫，內部模組化。

| 模組 | 責任 |
|---|---|
| API | 對 Angular 提供統一介面（`/api/v1`） |
| OneDrive Adapter | Microsoft Graph 存取、Delta Query、ETag 條件寫入 |
| Ingestion Service | 收到歸檔任務後處理 `/Inbox` 內容、驗證 sidecar、指派 Content ID、歸檔至 `/Content` |
| Sync Service | 以 OneDrive 變更為準的增量同步與一致性管理 |
| Catalog Service | JSON Catalog 生成、增量更新與必要時重建 |
| Library Service | 內容查詢與分類、圖片說明讀取 |
| Media Service | 縮圖、顯示圖、尺寸、佔位色與 blurhash 產生；圖片存取 |
| Interaction Service | 點讚、留言、互動摘要；冪等與衝突重試 |
| Member Service | 成員名單、帳號開通、角色權限檢查；同時供命令列工具與未來管理後台使用 |
| Auth Service | 擁有者 OneDrive 授權（Graph Token 管理）；成員帳號密碼驗證、JWT 簽發與驗證、登入失敗鎖定 |
| System Service | 健康檢查、錯誤紀錄 |

所有模組放在同一個 FastAPI 專案，兼顧架構邊界。同一份程式以 `APP_MODE` 區分模式，部署成兩個 Cloud Run 服務：對外收件的投遞閘道，以及負責歸檔與閱讀的完整模式後端。兩者之間以 Cloud Tasks 佇列銜接（3.1.2）。

OneDrive Adapter 需封裝讀寫、資料夾列舉、Delta Query、上傳工作階段與 `eTag` 條件更新。Ingestion Service 與 Sync Service 以 OneDrive 檔案變更為輸入，輸出為 `/Content`、衍生媒體與 JSON Catalog。Interaction Service 以使用者操作為輸入，輸出為 `/UserData/Interactions`。

---

## 八、Angular PWA 前端

### 8.1 技術基準與最佳實踐（Angular 22）

以下規則以 Angular CLI MCP `get_best_practices` 回傳的官方指南為準，並寫入 `AGENTS.md`，所有 AI 產生的程式碼必須遵守：

| 類別 | 規範 |
|---|---|
| 元件架構 | 全部使用 Standalone Components；**不要**寫 `standalone: true`（v20 起為預設） |
| 變更偵測 | Zoneless（不安裝 Zone.js）；`OnPush` 為 v22 預設，**不要**明確設定 `changeDetection` |
| 狀態管理 | Signals：`signal()`、`computed()`、`linkedSignal()`；以 `update`／`set` 更新，不用 `mutate` |
| 非同步資料 | 讀取優先使用 `resource()`／`httpResource()`；寫入使用 `HttpClient` |
| 元件 API | `input()`、`output()`、`model()`；不使用 `@Input`／`@Output` 裝飾器 |
| 相依注入 | `inject()` 函式；新的單例服務使用 v22 的 `@Service` 裝飾器 |
| Host 綁定 | 寫在裝飾器的 `host` 物件；不用 `@HostBinding`／`@HostListener` |
| 範本語法 | 原生控制流程 `@if`／`@for`／`@switch`／`@defer`；不用 `ngClass`／`ngStyle`，改用 `class`／`style` 綁定；不匯入 `CommonModule` |
| 表單 | Signal Forms（`@angular/forms/signals`，v22 穩定） |
| 路由 | 功能模組全部 Lazy Loading（`loadComponent`／`loadChildren`）；啟用 `withComponentInputBinding()` |
| 圖片 | 靜態圖片（圖示、插畫）使用 `NgOptimizedImage`；需要登入的內容圖片經 `MediaService` 載入（見 9.3） |
| TypeScript | strict 模式；禁止 `any`，不確定型別用 `unknown` |
| 無障礙 | 必須通過 AXE 檢查，符合 WCAG AA（焦點管理、色彩對比、ARIA 屬性） |
| 測試 | Vitest（單元）、Playwright（E2E） |

### 8.2 核心功能模組

| 模組 | 主要功能 |
|---|---|
| Home | 最新 3 篇文章、最新 6 張圖片卡片（組圖算一張）、分類入口 |
| Article Library | 技術文章清單 |
| Markdown Reader | Markdown 閱讀器、自動捲動開關（8.17） |
| Image Gallery | 圖片網格瀏覽 |
| Image Detail | 大圖檢視、圖片說明、點讚、留言 |
| Tag Explorer | Tag 分類與篩選 |
| Search | 標題、Tag、關鍵字搜尋 |
| Collections | 收藏與個人分類 |
| Reading History | 閱讀進度 |
| Settings | 主題色、明暗模式、字體大小、快取管理、個人資料（名稱、頭像色） |
| Account（我的） | 個人資料、手動重新整理（8.18）、文章自動捲動速度（8.17）、前端版本號、前端檔案最後更新時間；登出鍵固定在頁面右下角 |
| Auth | 登入、登出、首次登入改密碼、修改密碼、切換成員 |
| Admin（管理者模式） | 由「我的」頁齒輪進入，限 owner／admin；目前提供標籤統計（8.15） |
| Members（後續） | 放在管理者模式內的管理後台：成員清單、開通、重設密碼、角色管理（owner／admin）；第一版以命令列工具代替 |

建議的程式碼結構（依功能分資料夾，每個功能自帶路由、元件與狀態服務）：

```text
src/app
├── core/            # 全域服務：api、auth、session、members、db（IndexedDB）、outbox、theme、sw-update
├── shared/          # 共用 UI 元件、pipe、Aria 包裝元件
├── features/
│   ├── home/
│   ├── articles/
│   ├── gallery/     # gallery-grid、image-detail、image-description、interaction-bar、comment-list
│   ├── tags/
│   ├── search/
│   ├── auth/        # login、change-password
│   ├── members/
│   └── settings/
├── app.routes.ts
└── app.config.ts
```

### 8.3 Markdown Reader

GitHub Flavored Markdown、程式碼語法高亮、Table、TOC、圖片顯示、深色／淺色模式、字體大小調整、閱讀位置記錄。Markdown 解析與語法高亮放在 Web Worker 執行，避免長文章卡住主執行緒；輸出 HTML 一律經過 sanitize。Mermaid、EPUB、PDF 後續增加。

文章正文與圖片說明都經同一個 Markdown 畫面顯示。長網址與其他沒有空白的長字串必須在文章寬度內換行，連結仍可點。表格最寬等於文章寬度；若表格內容仍超過這個寬度，左右捲動只發生在表格區塊內。手機、平板直向與桌面都不可因文章內容而讓整頁左右捲動。

### 8.4 流暢操作體驗規範（Native-like Experience）

這是本平台前端的**第一優先非功能需求**。目標是安裝到主畫面後，操作感受接近原生 App。

#### 效能指標（以中階 Android 手機、4G 網路為基準）

| 指標 | 目標 |
|---|---|
| 再次開啟到可操作（已安裝、有快取） | < 1 秒 |
| 首次載入 LCP | < 2.5 秒 |
| INP（互動到下一次繪製） | < 200 毫秒 |
| CLS（版面位移） | < 0.1 |
| 捲動、轉場、手勢 | 維持 60fps，不掉幀 |
| 點讚、留言的畫面回饋 | < 100 毫秒（不等網路） |
| 打開一組圖片 | < 3 秒 |
| 初始 JavaScript 傳輸量 | < 250 KB（gzip），於 `angular.json` budgets 強制 |

#### 載入與資料

- **本機優先**：所有畫面先讀 IndexedDB，背景再向網路更新（Stale-While-Revalidate）
- **路由預先載入**：Lazy 路由搭配預先載入策略，閒置時下載常用頁面的程式碼
- **`@defer` 延後載入**：留言區、圖片說明的 Markdown 渲染、非首屏區塊以 `@defer (on viewport)` 載入
- **骨架畫面（Skeleton）**：取代轉圈圈，形狀與實際內容一致
- **預先抓取**：在圖片詳情頁預載前後各 2 張的顯示圖；在網格中預載即將進入視窗的縮圖
- **Web Worker**：Markdown 解析、Catalog 搜尋與篩選、blurhash 解碼放到 Worker

#### 圖片

- 網格只載入 `thumb`，詳情頁載入 `display`，使用者明確要求時才載入 `original`
- 使用 Catalog 的 `width`／`height` 預留空間，以 `dominantColor` 或 blurhash 作為佔位，載入完成後淡入
- 切換大圖前先呼叫 `HTMLImageElement.decode()`，解碼完成才顯示，避免切換時閃白
- 長清單使用 CDK Virtual Scroll，或至少使用 CSS `content-visibility: auto`

#### 轉場與手勢

- 路由啟用 `withViewTransitions()`，網格縮圖到詳情大圖使用共享元素轉場（`view-transition-name` 綁定 Content ID）
- 詳情頁支援左右滑動切換圖片、雙指縮放、下滑關閉；以 Pointer Events 實作，只使用 `transform`／`opacity` 動畫
- 路由啟用 `withInMemoryScrolling({ scrollPositionRestoration: 'enabled' })`，返回時回到原本的捲動位置
- 動畫遵循 `prefers-reduced-motion`，使用者要求減少動態時改為淡入淡出

#### 原生 App 細節

- `manifest.webmanifest`：`display: standalone`、App 圖示（含 maskable）、`theme_color` 隨主題切換
- 手機主畫面、PWA、Apple Touch 與 favicon 圖示使用使用者提供的 ng-den 房子標誌原圖產生，不可重繪。至少提供 180、192 與 512。圓角房子在主畫面上必須可辨識
- 圖示畫布與 maskable 留白使用標誌的白色背景，主畫面不可出現黑圈
- 使用 `env(safe-area-inset-*)` 處理瀏海與底部手勢區
- `overscroll-behavior: contain` 避免整頁回彈；按鈕設定 `touch-action: manipulation` 移除點擊延遲
- 觸控目標至少 48×48px（Material 3 規範）
- 手機版使用底部導覽列，平板與桌面使用 Navigation Rail。版面切換依視窗寬度與 Material 3 斷點（見 8.10），不使用 Angular CDK 的斷點名稱
- 新版 App 以 `SwUpdate` 偵測，顯示「有新版本」Snackbar，由使用者決定何時重新整理，不在操作中途強制重載

### 8.5 UI 框架：Angular Material 3 + Angular Aria

兩者分工明確，**樣式一律來自 Material 3 的 Design Tokens（`--mat-sys-*` CSS 變數）**，因此不論使用哪一種元件，主題切換都會一致生效。

| 使用 Angular Material | 使用 Angular Aria（自訂樣式） |
|---|---|
| Button、Icon Button、FAB | **Grid**：圖片網格的方向鍵導覽 |
| Toolbar、Sidenav、Navigation（底部導覽） | **Toolbar**：圖片檢視器的操作列（讚、留言、分享、原圖、全螢幕） |
| Card、List、Chips | **Tree**：多層 Tag 分類瀏覽 |
| Dialog、Bottom Sheet、Snackbar | **Listbox／Multiselect**：Tag 與來源篩選 |
| Form Field、Input（留言輸入框） | **Autocomplete**：搜尋建議 |
| Progress Indicator、Slide Toggle、Menu | **Tabs**：圖片詳情的「說明／留言」分頁（手機版） |

原則：
- 有現成 Material 元件且外觀符合需求時，用 Material
- Material 沒有對應元件，或需要完全自訂外觀的互動元件，用 Aria 指令搭配 `--mat-sys-*` 自行設計樣式
- 簡單情境直接用原生 HTML（`<button>`、`<input>`），不要過度包裝
- 不覆寫 Material 內部 CSS class；客製化一律透過 `mat.theme-overrides` 或各元件的 `overrides` mixin
- 啟用 `mat.strong-focus-indicators()`，鍵盤操作時有清楚的焦點外框

### 8.6 主題色與明暗模式切換

每位成員可在 Settings 各自選擇（設定屬於個人資料，換裝置登入後自動套用）：

| 設定 | 選項 | 預設 |
|---|---|---|
| 明暗模式 | 跟隨系統／淺色／深色 | 深色 |
| 主題色 | 預設 6 組（例如 Azure、Violet、Rose、Green、Orange、Cyan），每組可指定 primary 與 tertiary palette | 深色暖金（目前版本固定） |
| 字體大小 | 小／標準／大／特大 | 標準 |

**目前版本（2026-12-26）**：閱讀器預設深色，不提供主題切換介面。上表明暗模式、主題色與字體大小的切換仍是後續需求，完成前不要在這一版加入切換器。目前版本所有文字字體只用思源黑體（Source Han Sans／Noto Sans CJK），不用 Roboto 或襯線字。

實作方式：

```scss
@use '@angular/material' as mat;

html {
  color-scheme: light dark;              // 跟隨系統
  @include mat.theme((
    color: (primary: mat.$azure-palette, tertiary: mat.$blue-palette),
    typography: Roboto,
    density: 0,
  ));
  @include mat.strong-focus-indicators();

  &.mode-light { color-scheme: light; }
  &.mode-dark  { color-scheme: dark; }

  &.theme-violet { @include mat.theme((color: (primary: mat.$violet-palette, tertiary: mat.$magenta-palette))); }
  &.theme-rose   { @include mat.theme((color: (primary: mat.$rose-palette,   tertiary: mat.$red-palette))); }
  // 其餘主題色依此類推
}

body {
  background: var(--mat-sys-surface);
  color: var(--mat-sys-on-surface);
}
```

- Material 3 主題以 CSS `light-dark()` 產生色彩，明暗切換只需改變 `color-scheme`，**不需重新載入任何 CSS**
- 主題色以 `<html>` 上的 class 切換，切換時套用短暫的 View Transition 淡入效果
- `ThemeService`（Signal）保存目前設定，透過 `effect()` 更新 `<html>` class 與 `<meta name="theme-color">`
- 設定同時寫入 `localStorage`（啟動時即時套用）與 `/UserData/preferences.json`（跨裝置同步）
- `index.html` 內嵌一小段腳本，在 Angular 啟動前讀取 `localStorage` 套用主題，**避免開啟時先閃一下預設色**
- 自訂主題色可用 `ng generate @angular/material:theme-color` 產生 palette 後加入清單
- 每組主題色都必須通過 WCAG AA 色彩對比檢查

### 8.7 圖片詳情頁版面

```text
┌──────────────────────────────────────┐
│  ← 返回                     ⋮ 更多   │  Material Toolbar
├──────────────────────────────────────┤
│                                      │
│           圖片（display）              │  滑動切換／雙指縮放／下滑關閉
│                                      │
├──────────────────────────────────────┤
│  ♥ 3   💬 2   ↗ 分享   ⤢ 原圖         │  Aria Toolbar（方向鍵切換）
│  成員甲、成員乙等 3 人說讚                  │  點擊顯示按讚成員清單
├──────────────────────────────────────┤
│  夕照下的庭院山門            2026/12/24 │  短標題；上傳日期小字在右下
│  黃昏逆光下的山門與石階……              │  caption
│  ▸ 展開完整說明                        │  description（Markdown，@defer 載入）
│  #庭院 #建築 #黃昏                     │  Chips
├──────────────────────────────────────┤
│  留言 (2)                             │  @defer (on viewport)
│  ┌──────────────────────────────┐    │
│  │ (甲) 寫下你的想法…      [送出] │    │  Material Form Field + Signal Forms
│  └──────────────────────────────┘    │
│  (甲) 成員甲 · 12/24 21:05        ⋮  │  頭像（名字首字 + avatarColor）
│      石階的引導線很漂亮……             │  ⋮ 選單：編輯／刪除（依權限顯示）
│      ↳ (乙) 成員乙 · 12/25 07:42     │  一層回覆
│          這是去年去的那次嗎？          │
│      回覆                             │
└──────────────────────────────────────┘
```

視窗寬度自 840 起改為左右兩欄：左側圖片，右側說明與留言（見 8.10）。平板直向通常維持單欄，說明與留言在圖片下方。未登入成員或 viewer 不顯示留言輸入框。

### 8.8 Offline-First 儲存配置

| 資料 | 儲存方式 |
|---|---|
| App Shell（JS、CSS、字型、圖示） | Service Worker Cache（`assetGroups`，prefetch） |
| Manifest、Catalog | IndexedDB |
| 互動摘要、互動檔 | IndexedDB |
| 圖片說明（`meta.json`） | IndexedDB（以 Catalog 項目的 `updatedAt` 判斷過期） |
| 寫入佇列（Outbox） | IndexedDB |
| Markdown | IndexedDB（以 Catalog 項目的 `updatedAt` 判斷過期） |
| 圖片縮圖、顯示圖 | Cache Storage（以 Content ID + variant + 組內順序 + `updatedAt` 為鍵） |
| 原始圖片 | 按需下載，不主動快取 |
| 主題與閱讀設定 | localStorage + IndexedDB，並同步至該成員的 `/UserData/Users/{userId}/` |
| 成員公開資料（名稱、頭像色） | IndexedDB，供離線顯示留言作者 |

所有內容都依 `userId` 分區保存，包含 Catalog 與圖片，避免同一台裝置的其他成員讀到私人內容。登出或登入失效時，清除該成員在這台裝置上的內容。已不在 Catalog 中的項目與舊版圖片，在下一次成功更新後清除。

IndexedDB 存取建議使用輕量封裝（例如 `idb`），並以 `navigator.storage.persist()` 申請持久化儲存，降低瀏覽器清除快取的機率。Settings 頁提供「已使用空間」與「清除快取」。

**離線快取不等於永久備份**，OneDrive 仍是主要內容保存位置，也是 Catalog 與 UserData 的正式存放處。

### 8.9 部署注意事項（GitHub Pages）

- 建置時設定正確的 `base-href`（若部署於子路徑）
- GitHub Pages 不支援 SPA 路由回退，需將 `index.html` 複製為 `404.html`，讓直接開啟 `/gallery/img_…` 能正常載入
- 安裝後的 PWA 由 Service Worker 處理導覽請求，深層連結離線也能開啟
- 正式閱讀器部署於 `https://a2928897.github.io/ng-den/`。`index.html` 必須連結 `manifest.webmanifest`。Manifest 的 `start_url` 與 `scope` 必須落在 `/ng-den/` 內；使用相對路徑 `./`，讓本機 `/` 與 Pages `/ng-den/` 都能安裝。必須提供 192×192 與 512×512 圖示。`index.html` 必須連結 Apple Touch 180 圖示與 favicon。這些圖示由房子標誌原圖產生，畫布與 maskable 留白使用標誌的白色背景。
- 正式閱讀器與 Cloud Run 後端不同來源。完整模式 Backend 必須允許 GitHub Pages 來源（`https://a2928897.github.io`）的跨來源請求與預檢；允許清單由環境變數 `CORS_ALLOWED_ORIGINS` 設定，倉庫不寫入真實後端網址。前端以 Bearer Token 呼叫 API，預檢必須允許 `Authorization`、`Content-Type`、`Idempotency-Key` 以及閱讀器使用的 `GET`／`POST`／`PUT`／`PATCH`／`DELETE`。有憑證或授權標頭時不得使用 `*`。CORS 只開放瀏覽器讀取回應，不取代登入、擁有者金鑰或 Cloud Run 呼叫權限。

### 8.10 響應式版面（2026-12-25 確認）

閱讀器 UI 必須支援良好的響應式版面。版面依**視窗寬度**切換，不依裝置名稱。

- **手機是主要畫面**，閱讀、點讚與留言都必須在手機上完整可用
- **平板直向**與**桌面**也必須正確顯示
- Material 3 斷點（CSS 像素）：Compact 小於 600；Medium 600–839，通常單欄；自 840 起可用兩欄。不使用 Angular CDK 的斷點名稱（見 8.4、8.7）
- 手機（Compact）使用底部導覽列，目的地需有文字標籤；平板與桌面使用側邊 Navigation Rail。兩者不可同時顯示
- 觸控目標至少 48×48px（見 8.4）
- AI 實作此版面時遵循專案規則 `.cursor/rules/reader-ui-layout.mdc`

### 8.11 預設深色與精緻視覺（2026-12-26 確認）

閱讀器供個人與家庭日常使用，畫面需精緻、易讀。

- **預設主題是深色**。目前版本固定深色，不跟隨系統切到淺色
- 登入、首頁、文章清單、圖片清單、閱讀頁與帳號頁使用一致的深色表面、暖金強調色與清楚的空白狀態
- 手機是主要畫面；平板直向與桌面也必須正確顯示（見 8.10）
- 主題切換列為後續需求，見 8.6。目前版本不提供切換介面
- **所有文字字體必須是思源黑體**（Source Han Sans／Noto Sans CJK）。標題、內文、按鈕、表單與 Markdown 都用同一套字；不可使用 Noto Serif TC、Roboto 或其他文字字體。圖示仍可用 Material Symbols
- 登入頁標語必須是「ng-den 您的數位內容小窩」，不可寫「家庭閱讀」，也不再顯示「登入 ng-den」
- 登入表單上方顯示使用者提供的 ng-den 房子標誌原圖，不可重繪。手機、平板與桌面都必須正確顯示
- 登入頁、已登入黑色啟動畫面，以及其他應用內顯示這張房子標誌的地方，都以 CSS 把白色正方形裁成一致圓角。不可讓尖角白底方塊直接出現在畫面上。主畫面／PWA／Apple Touch／favicon 圖示不必因此重做
- 若使用者已登入，App 開啟時第一個畫面是全黑背景，房子標誌置中；第一個頁面準備好就立即進入 App，不設固定等待時間，也不等伺服器回應
- 手機主畫面 App 圖示使用同一張房子標誌。PWA、Apple Touch 與 favicon 圖示含 180、192、512。圓角房子在主畫面上必須可辨識。圖示畫布與 maskable 留白使用標誌的白色背景，主畫面不可出現黑圈

### 8.12 組圖卡片與輪播（2026-12-26 確認）

首頁與圖片清單把同一組圖顯示成**一張卡片**，封面使用該組 `order` 最小（通常為 1）的圖片。沒有組圖標記的單張圖片仍各自一張卡片。

分組只使用資料裡既有的訊號，不依標題文字猜測：

- 同一日期（Catalog `createdAt` 的台北日）、同一 `ownerMemberId`、同一 `visibility`、同一 `group.slug`（合併歸檔後也可能寫在 `groupSlug`）的圖片屬於同一組
- 組內依 `group.order` 排序
- 已合併歸檔、單一 Catalog 項目且 `imageCount` > 1 的組圖貼文，本身就是一張卡片

點封面進入該組。組內圖片可左右滑動，也可用上一張／下一張按鈕或方向鍵翻頁，行為接近輪播。手機是主要畫面；平板直向與桌面也必須可用。預設深色與思源黑體維持不變。

打開一組圖片應在 3 秒內完成，讓封面與檢視畫面可以開始閱讀。Backend 對 `POST /api/v1/auth/login`、`POST /api/v1/auth/refresh`、Catalog、`GET /api/v1/images/{content_id}` 與 `GET /api/v1/media/{content_id}/{variant}` 輸出結構化耗時，用來找出這 3 秒花在登入、Catalog 重讀、Graph metadata、Graph 下載或其他階段。耗時紀錄也包含等待 OneDrive Access Token 的時間，以及讀取、換發、存回 Refresh Token 各階段的時間。

同一 Backend 執行個體上，圖片詳情與媒體讀取重用已經讀過的 Catalog JSON，不再每次向 OneDrive 下載整份 Catalog。Catalog 的 HTTP 讀取仍向 OneDrive 取得目前檔案，讓閱讀器同步能看到變更；這次讀取若需要下載，仍使用已保存的 item id。執行個體上的重用只保留有限時間；過期後下一次詳情或媒體讀取會再讀 Catalog，因此之後的 Catalog 變更仍會變得可見，不會永遠停留在舊目錄。分段耗時紀錄維持原有欄位，方便之後部署比較。

閱讀器下載使用已保存的 OneDrive item id。Catalog 的 `manifest.json` 與各年度 Catalog 檔的 item id 保存在 `/System/catalog-ids.json`。Backend 先讀這份索引，再依 item id 下載 Catalog 內容，第一次讀取也使用這些 id，並使用索引裡已保存的 eTag，不再為了讀 eTag 另做一次 Graph metadata 請求。圖片說明 `meta.json`，以及讀者取得的 display、thumb、original 媒體，同樣依已保存的 item id 直接下載內容，不再先用路徑查找。沒有 id 時先查一次路徑；寫入 `/System/catalog-ids.json` 使用 eTag／If-Match，且不改寫 Catalog。Graph 回報該項目已不存在時，改以路徑讀取。分段耗時紀錄維持原有欄位。

登入或換發 Token 成功後，閱讀器立即開始讀 Catalog。同一分區的 `manifest.json` 只讀一次，再讀該分區需要的年度檔。首頁在圖片 Catalog 就緒後先顯示最近圖片，不必等文章 Catalog。圖片清單同樣在圖片 Catalog 就緒後顯示。

成功登入時，若該成員失敗次數已是 0 且沒有鎖定，Backend 不再重寫 `credentials.json`。只讀不寫時（確認登入狀態、讀取成員與帳密），這三個檔案直接依路徑下載內容，不先查 metadata；`POST /api/v1/auth/refresh` 驗過簽章後同時讀取三個檔案，同時進來的請求共用同一次成員資料讀取。要寫回時仍先取得 eTag 並以 If-Match 寫入，同一執行個體會記住已寫過的 credentials 與 refresh sessions 的 item id。寫入既有的 credentials 或 sessions 時，不再先確認資料夾是否存在。

再次打開同一張圖或同一組圖時，若該圖片詳情已在目前工作階段的記憶體快取中，閱讀器立即顯示檢視畫面，不再顯示載入狀態。重新整理或重新開啟 App 後，改從裝置快取讀取，內容沒有變更就不再向 Backend 請求。第一次打開且尚無快取時，仍可顯示載入。顯示圖檔可沿用已取得的物件網址。權限仍由 Backend 判斷。組圖合併只使用目前登入成員本來就能看到的 Catalog 項目；成員不可因為某張圖與自己可見的圖同屬一組，就取得另一位成員的私人圖片。每一張圖與每一個媒體請求仍依 `visibility` 與 `ownerMemberId` 檢查。

### 8.13 首頁最近內容數量（2026-12-26 確認）

首頁只列出最新內容，完整清單仍由「全部文章」與「全部圖片」進入。

- 文章只顯示最新 **3** 篇
- 圖片只顯示最新 **6** 張卡片
- 同一組圖只算一張卡片，分組規則與 8.12 相同
- 最新順序沿用首頁既有的 `createdAt` 新到舊；組圖卡片依封面日期排序
- 手機是主要畫面；平板直向與桌面也必須正確顯示。預設深色與思源黑體維持不變

### 8.14 圖片短標題與上傳日期（2026-12-26 確認）

讀者看到的圖片標題只要簡短標題，不要把內文或說明再寫進標題。上傳日期以小字顯示在標題右下角。

- 適用於首頁圖片卡片、圖片清單卡片與圖片詳情頁
- 角色三與角色四每日圖文的保存標題與說明已經分開，例如標題「角色三與角色四每日圖文 2026-12-20（一）日月潭之一」、說明是另一段內文。顯示時保留場景短名，只把日期移到標題右下角
- 角色一、角色二每日圖文的保存標題把說明（或截斷後的說明前綴）接在回次後面。顯示時去掉這段重複內文，短標題保留系列名稱與回次，例如「角色一每日圖文（二）」
- 判斷只使用已讀到的 `title` 與 `caption`：標題含完整說明，或標題結尾是說明的前綴（至少 8 字）時，視為重複
- 說明（caption）仍作為內文顯示在標題下方，不刪除、不改寫已歸檔的 OneDrive 標題或說明
- 沒有日期的單張圖片沿用原本標題；若標題誤含說明文字，顯示時去掉重複的說明
- 手機是主要畫面；平板直向與桌面也必須正確顯示。預設深色、思源黑體、房子標誌、組圖輪播與後端圖片權限檢查維持不變

### 8.15 管理者模式（2026-12-28 確認）

- 「我的」頁標題右側的齒輪是管理者模式入口，只對 owner 與 admin 顯示。其他角色直接輸入網址時，回到「我的」頁
- 前端隱藏入口只是顯示控制，不是安全機制。之後加入帳號維護等功能時，每一項操作都必須由 Backend 檢查角色（6.8）
- **標籤統計**：名稱後方有「文章標籤」與「圖片標籤」兩個按鍵，點選後列出該類的所有標籤，不限數量；再點一次收合
- 每個標籤後方以括號顯示使用次數，標籤名稱與次數用不同顏色。依次數由高到低排序，次數相同時依名稱排序
- 次數由閱讀器已載入的目錄計算：每篇文章的每個標籤計 1 次；圖片以卡片計，同一組圖只計 1 次
- 統計範圍是目前登入帳號看得到的內容，也就是家庭共用與自己的私人內容，不含其他成員的私人內容

### 8.16 圖片全螢幕檢視（2026-12-29 確認）

- 在圖片詳情頁點一下圖片就全螢幕顯示，再點一下結束，回到同一張圖與原本的捲動位置。首頁與圖片清單的縮圖仍是打開詳情頁
- 黑色背景，圖片完整顯示、不裁切，蓋住 App 的標題列與導覽列，並避開手機的瀏海與底部手勢區
- 用蓋滿視窗的畫面實作，不依賴瀏覽器的 Fullscreen API，因為 iPhone 不支援圖片使用該 API。瀏覽器自己的網址列不會隱藏；安裝成 PWA 時沒有網址列
- 組圖在全螢幕中仍可左右滑動或用方向鍵換圖，結束後停在目前這一張。滑動與雙指手勢不算點一下。目前不提供雙指縮放
- 手機返回鍵、返回手勢與 Esc 只結束全螢幕，不離開詳情頁
- 沿用詳情頁已載入的顯示圖（長邊最多 1600 像素），不另外下載
- 鍵盤可開啟與關閉，結束後焦點回到圖片；使用者要求減少動態時不使用動畫

### 8.17 文章自動捲動（2026-12-30 確認）

- 文章閱讀頁右下角有一顆懸浮按鈕。點一下開始自動往下捲動，再點一下停止。文章頁只提供開始與停止，不能調整速度
- 手機上按鈕位於底部導覽列上方；平板與桌面位於視窗右下角。文章底部保留空白，捲到底時按鈕不會蓋住最後的內容
- 速度只在「我的」頁調整，所有角色都能設定。共五段：很慢、慢、標準、快、很快，每秒分別移動 8、12、20、32、50 個 CSS 像素，預設為標準
- 速度保存在這台裝置的 `localStorage`，登出後仍保留，不同步到其他裝置。這是 8.6、8.8 跨裝置同步偏好設定的例外
- 移動距離依經過的時間計算，不足一個像素的部分也累積並呈現，慢速時仍平順前進
- 每次打開文章都是停止狀態，由使用者自己啟動。系統設定減少動態時，使用者仍可啟動
- 捲到頁面底部（含互動區）時自動停止，按鈕顯示「已到底部」，往回捲之後才能再啟動。整頁不需捲動時不顯示按鈕
- 離開文章頁、換到另一篇文章，或把 App 切到背景時停止
- 使用者自己捲動時停止，包含手指滑動、滑鼠滾輪、鍵盤捲動鍵與拖曳捲軸。點進留言框準備輸入時也停止。只點一下內文、左右捲動表格或調整視窗大小不會停止
- 只用於文章閱讀頁，圖片詳情頁不提供

### 8.18 手動重新整理（2026-12-30 確認）

- 「我的」頁標題右側有重新整理圖示，位於管理者齒輪左邊，顏色與尺寸和齒輪相同。所有角色都能使用；沒有齒輪的角色，圖示靠右
- 按下後同時檢查新內容與 App 新版本。檢查期間圖示旋轉，重複按下不會再送出檢查
- 內容檢查與開啟 App 時相同，只下載 `revision` 有變的年度 Catalog。結果以文字顯示在圖示左邊：「內容已更新」、「已是最新」或「更新失敗」
- 有 App 新版本時，下載完成後重新載入頁面並直接套用，包含先前已在背景下載好的版本。這是使用者主動按下的結果，不違反 8.4「不在操作中途強制重載」。檢查期間離開「我的」頁就不重新載入
- 瀏覽中與從背景切回 App 時，目前仍不會自動檢查

---

## 九、Microsoft Graph 與身分驗證

目前最重要的技術驗證項目。使用 Microsoft 365 Personal，應以個人 Microsoft Account 授權模式規劃。

開放家庭成員使用後，身分驗證分成**兩個完全獨立的層次**：

| 層次 | 誰 | 目的 | 機制 |
|---|---|---|---|
| OneDrive 存取 | 只有擁有者，一次性授權 | Backend 讀寫 OneDrive | OAuth 2.0 Authorization Code Flow + Delegated Permissions，Refresh Token 保存於 Secret Manager |
| 成員登入 | 每位家庭成員（含擁有者本人） | 證明「你是誰」，Backend 據此判斷權限 | 擁有者開通的平台帳號密碼，Backend 簽發 JWT |

**只有 Backend 會登入 Microsoft**。家人不需要 Microsoft 或 Google 帳號，平台帳號也不授予任何 OneDrive 權限。

### 9.1 擁有者 OneDrive 授權

1. 擁有者以 Microsoft 個人帳號授權（僅需在初次設定與 Token 失效時進行）
2. Backend 取得 OneDrive 存取權
3. 透過 Refresh Token 維持後續存取能力
4. Meta Muse 透過 Backend 受限投遞閘道將內容推送至 OneDrive `/Inbox`（不持有 Graph Token）
5. Grok Bot 以原生 OneDrive 連線將內容寫入 OneDrive `/Inbox`
6. 完整模式後端收到歸檔任務後，完成驗證、縮圖與 Catalog 更新（3.1.2）
7. Backend 代表各成員讀取內容、寫入互動，一律使用擁有者的 Graph Token

本機密鑰只存在於擁有者本機檢出的 `backend/.env` 與 `backend/.onedrive-token.json`，不可提交或推送。Cloud Run 從 Google Secret Manager 讀取 Microsoft Client Secret 與 OneDrive Refresh Token，不讀這些本機檔。需要本機值的任務必須在本機進行；雲端 Agent 讀不到這些檔案。`backend/.env.example` 只列出變數名稱。需要本機路徑、應用程式識別或部署網址時，讀取本機 `backend/.env`，不要把實值寫回倉庫。AI 遵循專案規則 `.cursor/rules/local-secrets.mdc`。

**Refresh Token 存回頻率（2026-12-30）**：Microsoft 每次換發 Access Token 都會給一個新的 Refresh Token，但用過的舊 Token 仍然有效，後端這類機密用戶端的效期是 90 天。寫入 Secret Manager 並清理舊版本約需 2 秒多，因此：

- Backend 把存入時間和 Refresh Token 存在同一份內容裡。已保存的 Token 滿 7 天，才在下一次換發時存回新的；沒有存入時間或時間不合理時立即存回。擁有者重新登入 OneDrive 時一律存入。
- 間隔由 `ONEDRIVE_TOKEN_ROTATE_SEC` 設定，上限 30 天，設為 0 則每次都存。
- 同一執行個體上同時需要 Access Token 的請求共用同一次換發。存取 Secret Manager 不佔住事件迴圈。換發途中若擁有者中斷連線或重新登入，這次換發的結果不會覆蓋新的狀態。
- 若清理舊版本失敗，要等到下一次存回才會補清。

**Secret Manager 版本上限（2026-12-30）**：Backend 存回新的 Refresh Token 時，會存成 Secret Manager 的新版本。啟用與停用的版本都按存在時間計費，只有銷毀（destroy）的版本免費。以下規則適用於每一個會存入新版本的 Secret Manager 密鑰，並寫入 `AGENTS.md` 作為開發規範：

1. 每次成功存入新版本後，銷毀所有較舊的版本，只留最新 1 個啟用中的版本。停用的版本仍計費，一併銷毀。中斷 OneDrive 連線時寫入的空標記也照此處理；人工更換密鑰時，先確認服務用新值運作正常，再銷毀所有舊版本。
2. 程式一律透過 `backend/src/ng_den/secret_versions.py` 的 `add_secret_version` 寫入新版本。
3. 多個執行個體同時寫入時，清理完成後仍只剩最新 1 個。版本編號只會增加，每個執行個體寫入後都清理一次，因此最後一次清理看得到所有版本。剛寫入的版本只有在已有更新的啟用版本時才會被銷毀；已被其他執行個體銷毀的版本直接略過。
4. 寫入失敗時不銷毀任何版本。清理失敗只記錄警告事件 `secret_cleanup_failed` 與錯誤類型，不記錄密鑰內容、專案或密鑰名稱，也不讓當次請求失敗，留到下次寫入時補清。
5. Cloud Run 執行身分只在該密鑰上取得列出與銷毀版本的權限（`roles/secretmanager.secretVersionManager`），不授予整個專案。
6. 服務一律以 `latest` 讀取，不可固定引用某個版本編號。

**只留 1 個版本的理由**：Microsoft 換發時不會撤銷舊的 Refresh Token。另一個服務或執行個體若已讀到舊 Token，即使該版本隨即被銷毀，仍能完成換發，最後寫入的那一個一樣可用。擁有者撤銷授權或登出所有裝置時，同一次授權的新舊 Token 會一起失效，舊版本無法用來復原。就算最新版本有問題，擁有者重新登入 OneDrive 即可。

### 9.2 成員登入：平台自建帳號密碼

**登入流程**

1. 成員在 App 輸入帳號與密碼，呼叫 `POST /api/v1/auth/login`
2. Backend 讀取 `credentials.json`，以 Argon2id 驗證密碼
3. 驗證成功後簽發兩個 Token：
   - **Access Token**：JWT，有效 15 分鐘，內容為 `sub`（userId）、`role`、`tokenVersion`
   - **Refresh Token**：JWT，有效 30 天，用於換發新的 Access Token
4. 若 `mustChangePassword` 為真，App 先導向「設定新密碼」畫面，完成前不能使用其他功能
5. 之後每個 API 請求帶 `Authorization: Bearer {access token}`；Backend 驗證簽章與過期時間，並確認 `tokenVersion` 與成員目前狀態一致
6. Access Token 過期時，前端以 Refresh Token 自動換發，使用者無感；Refresh Token 過期（30 天未開啟 App）才需要重新登入

**安全措施**

| 項目 | 做法 |
|---|---|
| 密碼保存 | Argon2id 雜湊（Python `argon2-cffi`），每筆獨立 salt；不保存明碼 |
| 密碼規則 | 至少 8 字元；拒絕與帳號相同、過於常見的密碼；不強制定期更換 |
| 暴力破解 | 同一帳號連續失敗 5 次鎖定 15 分鐘；同一 IP 每分鐘最多 10 次登入嘗試 |
| 錯誤訊息 | 一律回應「帳號或密碼錯誤」，不透露帳號是否存在 |
| JWT 簽章金鑰 | 存放於 Google Secret Manager，Cloud Run 啟動時讀取；不寫入程式碼或 OneDrive |
| 強制登出 | 重設密碼、停用成員、成員自己改密碼時 `tokenVersion` 加一，所有裝置的 Token 立即失效 |
| 傳輸 | 全程 HTTPS；登入請求不記錄密碼到任何日誌 |
| 前端 Token 保存 | Access Token 只放記憶體；Refresh Token 放 IndexedDB（依成員分區）；搭配嚴格的 Content Security Policy 降低 XSS 風險 |

**設計考量**

- GitHub Pages（`*.github.io`）與 Cloud Run（`*.run.app`）不同網域，HttpOnly Cookie 會被瀏覽器視為第三方 Cookie 而封鎖，因此使用 Bearer Token。若日後兩者改用同一個自訂網域（例如 `app.example.com` 與 `api.example.com`），可把 Refresh Token 改放 HttpOnly Cookie 以進一步降低 XSS 風險
- 因此完整模式 Backend 必須對 GitHub Pages 來源啟用 CORS：允許清單來自 `CORS_ALLOWED_ORIGINS`，需涵蓋預檢與前端實際送出的授權標頭；不得在送出憑證或授權標頭時使用萬用字元 `*`。投遞模式服務不對瀏覽器閱讀器開放 CORS。
- `tokenVersion` 檢查需要讀取成員狀態；Backend 可在執行個體記憶體快取 `members.json` 與 `credentials.json` 的 `tokenVersion`（例如 60 秒），避免每個請求都呼叫 Graph
- 帳號數量在十人以內，以 OneDrive JSON 保存帳號完全足夠，不需要額外的資料庫或身分驗證服務
- 不做「忘記密碼」寄信功能，改由 owner 重設，省去郵件服務

### 9.3 受保護的圖片載入

家庭內容不應公開，所以 `/api/v1/media/...` 也需要驗證，但 `<img src>` 無法自動帶上 Bearer Token。候選方案：

| 方案 | 做法 | 優點 | 缺點 |
|---|---|---|---|
| A. 前端代為下載 | `MediaService` 以 `fetch` + Bearer 下載，存入 Cache Storage（穩定鍵：Content ID + variant + eTag），再以 Object URL 顯示 | 快取鍵穩定、離線可用、完全受控 | 需自行管理 Object URL 生命週期 |
| B. 短效簽章網址 | Backend 回傳帶過期時間與 HMAC 簽章的網址，`<img>` 直接使用 | 可直接搭配 `NgOptimizedImage` | 網址會變，Service Worker 需以去除簽章後的網址作為快取鍵 |

傾向方案 A，於 Phase 0 PoC 確認效能後定案。

### 9.4 需要驗證

| 項目 | 重要性 |
|---|---|
| 擁有者個人 Microsoft Account 授權 | P0 |
| 成員帳號密碼登入、JWT 簽發與自動換發、`tokenVersion` 強制登出 | P0 |
| Microsoft Graph 讀寫 OneDrive | P0 |
| Refresh Token 更新 | P0 |
| Cloud Run 收到歸檔任務後，無人值守完成歸檔並更新 Catalog | P0 |
| Meta Muse 經 Backend 投遞閘道推送（金鑰驗證、檔案內容檢查） | P0 |
| Grok Bot 經原生 OneDrive 連線寫入 | P0 |
| Token 安全儲存 | P0 |
| 受保護圖片的傳遞與快取方式（9.3 方案 A／B；Cloud Run 代理或轉址至 Graph 下載網址） | P0 |
| 互動寫入延遲（Graph 寫入 + eTag 重試）是否可被 Outbox 完全隱藏 | P1 |
| 多位成員同時留言同一張圖片的衝突重試 | P1 |
| Token 失效後重新授權 | P1 |
| Graph API Throttling | P1 |
| Delta Query 與 eTag 條件寫入 | P1 |

特別注意：
- 不應將 Graph Token、JWT 簽章金鑰、擁有者操作金鑰或 AI API Key 放在 Angular 前端；前端只持有成員自己的 Access／Refresh Token
- 除健康檢查、登入與更新 Token 外，閱讀器 API（含 Catalog 與圖片）都需要成員登入
- 投遞 API 只接受投遞金鑰；成員 JWT 不能當投遞金鑰使用
- 完整模式的 OneDrive／OAuth／inbox-sync／PoC 路由必須由 Backend 拒絕未授權呼叫，不可只依賴 Cloud Run IAM。家人登入不能列出、寫入或中斷 OneDrive，也不能觸發 inbox sync。inbox sync 只接受擁有者金鑰，或歸檔佇列專用服務帳號的 OIDC Token。PoC 路由預設關閉
- 完整模式必須以 `CORS_ALLOWED_ORIGINS` 允許 GitHub Pages 來源呼叫閱讀器 API，包含預檢與前端授權標頭；CORS 不得放寬擁有者路由、成員登入或投遞模式的公開文件與閱讀器路由
- 投遞模式不掛上述擁有者路由，呼叫時回 404。公開投遞服務不對匿名呼叫者提供 API 說明頁
- 未知帳號登入只回通用錯誤，不透露帳號是否存在
- Cloud Run 容器本地檔案不能當成永久狀態儲存
- 必須為 Token 失效設計恢復機制
- 個人帳號的 Graph 權限與無人值守行為需實際 PoC 驗證
- Meta Muse、Grok Bot、Backend 可能使用不同的 OneDrive 授權路徑，需確認三者寫入的是同一個資料夾範圍，且 Agent 權限僅涵蓋 `/Inbox`
- 正式環境不以排程或監看觸發歸檔，由 Cloud Tasks 呼叫完整模式後端完成索引與 Catalog 更新（3.1.2）
- Graph 預先授權下載網址會過期，前端快取鍵**不可**使用該網址，必須使用 `/api/v1/media/{contentId}/{variant}?v={eTag}` 這類穩定網址

---

## 十、同步與資料一致性

同步的對象是 **OneDrive 檔案、JSON Catalog 與互動資料**。

- **10.1 增量同步**：平常只處理 `/Inbox` 裡的新內容，避免每天重新掃描整個資料倉儲。歸檔由任務觸發，每次列出 `/Inbox` 的日期資料夾來決定要處理的內容。OneDrive Delta Query 的結果目前只用於同步紀錄，Delta Token 保存在 `/System/delta-token.json`。
- **10.2 Idempotency**：同一個 OneDrive `itemId` 在相同 `eTag` 下重複處理，也不應產生重複文章或重複 Catalog 項目。Content ID 保持穩定；內容變更時更新既有項目，而不是新增一筆。同一組 Inbox 來源檔即使被兩個歸檔行程重疊處理，也只能留下一篇正式貼文；後來的寫入沿用既有 Content ID。互動寫入以 `opId` 判斷是否已處理。
- **10.3 Recovery**：同步中途失敗時，不應遺失 `/Inbox` 或 `/Content` 中的原始資料、可重新執行、不應產生不一致的 Catalog。失敗項目保留在待處理狀態；正式環境的歸檔由 Cloud Tasks 重試（3.1.2）。Manifest 仍最後更新。
- **10.4 Reconciliation**：定期驗證 **OneDrive `/Content` 實際檔案與 Catalog 索引是否一致**、**互動摘要與互動檔是否一致**，並檢查 `/Inbox` 是否有逾期未處理項目。不需每天全量掃描，可從最近 Delta 變更與失敗項目開始。必要時可由 `/Content` 重建 Catalog、由互動檔重建摘要。

刪除同樣以 OneDrive 為準：若正式內容已從 `/Content` 移除，Catalog 應標記或刪除對應項目；若僅 `/Inbox` 被撤回且尚未編目，則不寫入 Catalog。內容被刪除時，**互動檔不立即刪除**，改移至 `/UserData/Interactions/_orphaned/` 保留 90 天，避免誤刪後留言無法復原。

---

## 十一、AI 開發工具鏈：Angular CLI MCP Server

### 11.1 設定

專案根目錄建立 `.cursor/mcp.json`，讓 Grok Build 的 AI Agent 使用 Angular 官方 MCP Server：

```json
{
  "mcpServers": {
    "angular-cli": {
      "command": "npx",
      "args": ["-y", "@angular/cli", "mcp"]
    }
  }
}
```

前置需求：開發機需安裝 Angular 22 支援的 Node.js LTS 版本。

### 11.2 可用工具與使用時機

| 工具 | 用途 | AI Agent 使用規則 |
|---|---|---|
| `get_best_practices` | 取得與專案 Angular 版本一致的最佳實踐 | **每次開始前端任務前必須先呼叫** |
| `search_documentation` | 查詢 angular.dev 官方文件 | 使用不熟悉或新版 API 前必須查詢，不可憑記憶 |
| `list_projects` | 讀取 `angular.json` 了解專案結構與測試框架 | 新工作階段開始時呼叫 |
| `devserver_start`／`devserver_wait_for_build`／`devserver_stop` | 啟動開發伺服器並監看建置結果 | 修改程式碼後確認可編譯 |
| `run_target` | 執行 build、test、lint、e2e | 完成任務前必須通過 `test` 與 `build` |
| `onpush_zoneless_migration` | 產生 OnPush／Zoneless 遷移計畫 | 新專案原生 Zoneless，僅在引入舊程式碼時使用 |
| `ai_tutor` | 互動式 Angular 教學 | 選用 |

若僅需查詢不需修改，可加上 `--read-only`；離線開發可加上 `--local-only`。

### 11.3 標準開發流程（Feature Development Loop）

1. `list_projects` 確認專案結構
2. `get_best_practices` 載入編碼規範
3. `search_documentation` 查詢會用到的 API（例如 `@defer`、`httpResource`、Signal Forms、Angular Aria 元件）
4. `devserver_start` 啟動開發伺服器
5. 實作功能，`devserver_wait_for_build` 確認無編譯錯誤
6. 撰寫 Vitest 單元測試，`run_target test` 執行
7. `run_target lint`、`run_target build`（含 budgets 檢查）
8. `devserver_stop`

此流程與 8.1 的最佳實踐一同寫入 `AGENTS.md`。

---

## 十二、長期維運策略

### 12.1 建議建立的文件

```text
/docs
├── ARCHITECTURE.md
├── DOMAIN_MODEL.md
├── API_CONTRACT.md
├── CONTENT_SCHEMA.md
├── INTERACTION_SCHEMA.md
├── SYNC_DESIGN.md
├── UX_PERFORMANCE.md
├── THEMING.md
├── SECURITY.md
├── DEPLOYMENT.md
└── /adr
    ├── ADR-001-angular-pwa.md
    ├── ADR-002-onedrive-storage.md
    ├── ADR-003-onedrive-direct-ingestion.md
    ├── ADR-004-json-catalog.md
    ├── ADR-005-material-and-aria.md
    ├── ADR-006-interaction-storage.md
    ├── ADR-007-local-first-outbox.md
    └── ADR-008-family-members-auth.md

AGENTS.md
.cursor/mcp.json
```

- `ADR-003-onedrive-direct-ingestion.md`：AI Agent 直接寫入 OneDrive，以及 OneDrive 同時作為資料倉儲與資料庫的決策
- `ADR-005-material-and-aria.md`：Material 與 Aria 的分工原則
- `ADR-006-interaction-storage.md`：互動資料依內容分檔、與 Catalog 分離的決策
- `ADR-007-local-first-outbox.md`：樂觀更新與離線寫入佇列的決策
- `ADR-008-family-members-auth.md`：成員使用平台自建帳號密碼、與 OneDrive 授權分離、角色權限與 owner 開通制的決策，以及不採用第三方登入的理由

目的是讓 Grok 修改功能時理解既定架構，不會每次重新發明設計。上述 `/docs` 與 ADR 屬於應用程式工程文件，存放於 GitHub 原始碼庫；正式內容與 Catalog 存放於 OneDrive。

### 12.2 測試與 CI

TypeScript Strict Mode、ESLint（angular-eslint）、Python Type Checking、Vitest Unit Tests、API Contract Tests、Sync Integration Tests、Playwright E2E Tests、GitHub Actions CI。

- 同步流程尤需測試重複執行、部分失敗、刪除、ETag 衝突，以及 OneDrive 與 Catalog 對帳
- 互動流程需測試：離線點讚後上線同步、重複送出同一 `opId`、多位成員同時留言、不可重試錯誤時的回滾
- 權限需測試：每個 API 依角色矩陣（6.8）逐一驗證允許與拒絕、偽造 `authorId` 無效、停用成員被拒、重設密碼後舊 Token 失效、登入失敗鎖定、任何 API 回應都不含密碼雜湊、同裝置切換成員時資料不外洩
- 輪詢需測試：`304` 未變更、背景暫停、回到前景立即查詢、失敗退避
- 無障礙：Playwright 搭配 axe-core 自動檢查主要頁面，每組主題色都要檢查色彩對比
- 效能：CI 執行 Lighthouse（行動裝置模式），LCP、CLS、INP 與 bundle budgets 未達標即失敗

### 12.3 基本監控

第一版至少保留：同步開始與結束時間、成功與失敗數量、最後成功的 Delta Token、最後成功同步時間、`/Inbox` 待處理數量、互動寫入失敗與衝突重試次數、錯誤訊息、重試紀錄。前端可收集 Core Web Vitals（`web-vitals`）回報至 Backend。未來再視需求整合 Google Cloud Logging、Cloud Monitoring 或 Sentry。

---

## 十三、成本控制策略

| 項目 | 成本策略 |
|---|---|
| OneDrive | 使用既有 1TB 訂閱，同時承擔資料倉儲與資料庫 |
| GitHub | 應用程式原始碼託管，優先使用現有方案 |
| GitHub Pages | 靜態網站部署 |
| Cloud Run | 控制請求量與執行時間；只在有請求或歸檔任務時執行 |
| Cloud Tasks | 每次投遞或每組圖片只登記一個任務；預期在免費額度內（估算見 3.1.2） |
| JSON Catalog | 避免額外資料庫服務 |
| IndexedDB / Cache Storage | 降低重複下載；圖片以不可變快取鍵永久保存在裝置 |
| AI Content Generation | 使用既有 Meta Muse / Grok |
| RAG / Vector DB | 不部署 |

**低成本不等於零成本**：Cloud Run 的請求、CPU、記憶體、對外流量，以及 Cloud Tasks、Secret Manager 等服務仍需依實際用量估算。Secret Manager 的舊 Refresh Token 版本由 Backend 自動銷毀（9.1）。圖片目前全經 Cloud Run 代理；家庭用量下流量仍可控，因此維持這條路徑。若之後流量明顯上升，再評估轉址至 Graph 預先授權下載網址，並繼續以多尺寸衍生圖減少傳輸量。內容直接寫入 OneDrive 後，資料路徑維持在既有 1TB 儲存與 Graph API 範圍內。

---

## 十四、建議開發路線

| Phase | 目標 | 主要交付 |
|---|---|---|
| 0. Architecture & PoC | 驗證核心技術可行性 | Graph OAuth、Cloud Run、OneDrive 讀寫、Agent 直接寫入、Delta Query、受保護圖片的傳遞與快取方式 |
| 1. Content Pipeline | 建立可靠的內容歸檔流程 | OneDrive 直接寫入、圖片說明 sidecar 驗證、Content ID、衍生圖、Catalog |
| 2. Reader MVP | 建立可用的電子書閱讀器 | Angular 22 專案骨架、MCP 與 AGENTS.md、成員帳號密碼登入與 `family-admin` 命令列工具、主題切換、Markdown、Gallery、圖片詳情與說明 |
| 3. Family Interaction & Knowledge | 家庭互動與知識管理 | 角色權限、點讚、留言與回覆、Outbox 離線佇列、定期輪詢與新留言標記、Tag、搜尋、收藏、閱讀紀錄 |
| 3.5 Admin Page | 帳號管理畫面化 | Members 管理後台頁面（取代命令列工具的日常操作） |
| 4. Experience & Operations | 完善長期使用體驗 | 轉場與手勢打磨、效能指標達標、監控、備份 |

Phase 0 最重要：若個人 OneDrive 的授權與無人值守同步無法達到需求，或 Meta Muse／Grok Bot 無法穩定寫入指定資料夾，就需調整存取策略。不建議在確認前投入大量時間開發完整前端。

Phase 2 一開始就要建立流暢體驗的基礎（Local-first 資料層、View Transitions、骨架畫面、效能 budgets、主題系統），避免後期才補救。

---

## 十五、已決定與尚未決定的事項

### 已確認
- 個人長期使用，重視架構與維護品質
- AI 每日產生 Markdown 與圖片，每張圖片附帶說明
- Meta Muse 透過 Backend 受限投遞閘道推送至 `/Inbox`（不直接接入 Microsoft Graph，具備獨立金鑰驗證、檔案內容檢查與速率限制）
- Grok Bot 透過原生 OneDrive 連線直接寫入
- OneDrive Personal 1TB 同時是資料倉儲與資料庫
- GitHub 用於應用程式原始碼、GitHub Pages 與 GitHub Actions CI
- Backend 採用單一服務、內部模組化
- JSON Catalog 採增量更新與年度分割，並存放於 OneDrive
- 前端採用 Angular 22（Standalone、Signals、Zoneless），以 Angular CLI MCP Server 作為 AI 開發工具鏈
- UI 採用 Angular Material 3 + Angular Aria。目前版本預設深色；主題色與明暗模式切換列為後續需求（2026-12-26）
- 流暢操作體驗是前端第一優先非功能需求，採 Local-first 設計
- 圖片、說明、互動紀錄以 Content ID 關聯；互動資料依內容分檔，與 Catalog 分離
- Inbox 統一日期收件、來源以檔名前綴（`muse--`／`grok--`）+ `source` 欄位追蹤；`/Content` 與 Catalog 不依來源分區，但依 `visibility` 分 Family／Private（細節見 `docs/CONTENT_SCHEMA.md`）
- 點讚與留言開放多位家庭成員使用，採 owner 開通制與 owner／admin／member／viewer 角色權限
- 家人使用 owner 開通的平台帳號密碼登入，不使用 Microsoft／Google 等第三方登入；只有 Backend 以 owner 的 Microsoft 帳號存取 OneDrive
- 帳號管理第一版使用命令列工具，管理後台頁面列為後續功能
- 不做推播通知，以定期輪詢取得新留言與按讚
- 偏好設定、書籤、閱讀進度為每位成員各自一份
- 閱讀器提供 Tag、標題與關鍵字搜尋
- 不需要 RAG
- 成本控制是重要原則
- 內容進入 `/Inbox` 後自動歸檔；回覆 Muse 時不等待歸檔完成，組圖未到齊時等待（2026-12-27）
- 正式環境的歸檔由 Google Cloud Tasks 觸發，在完整模式後端的請求內做完；不新增第三個 Cloud Run 服務、不用排程，也不使用背景歸檔與監看（2026-12-29，見 3.1.2）
- 組圖依同一日期、擁有者、`visibility` 與 `group.slug` 合併為一篇貼文；每一個 `order` 到齊才歸檔，未到齊留在 `/Inbox`（2026-12-25）
- 閱讀器 UI 必須具備良好響應式版面：手機為主要畫面，平板直向與桌面也必須正確顯示；版面依視窗寬度與 Material 3 斷點切換（2026-12-25）
- 本機密鑰只存在本機檢出：`backend/.env` 與 `backend/.onedrive-token.json` 不可提交或推送；Cloud Run 從 Secret Manager 讀取 Microsoft Client Secret 與 OneDrive Refresh Token；需要本機值時在本機工作；`backend/.env.example` 只列出變數名稱（2026-12-25）
- 擁有者 OneDrive／OAuth／inbox-sync／PoC 路由由 Backend 拒絕未授權呼叫，不可只依賴 Cloud Run IAM。家人登入 JWT 不能操作這些路由。PoC 路由預設關閉（2026-12-26）
- 開源授權是 MIT（2026-12-26）
- GitHub Pages 上的閱讀器必須能呼叫完整模式後端：以 `CORS_ALLOWED_ORIGINS` 設定明確來源允許清單，允許 Pages 來源的實際請求與預檢、前端授權標頭與閱讀器 HTTP 方法；有憑證或授權標頭時不得使用 `*`。擁有者路由仍由 `OWNER_API_KEY` 保護。投遞模式不因此放寬（2026-12-26）
- 閱讀器預設深色，供個人與家庭使用；畫面需精緻。手機是主要畫面，平板直向與桌面也必須正確顯示（2026-12-26）
- 閱讀器必須可安裝為 PWA：web manifest、192 與 512 圖示、Service Worker；`start_url` 與 `scope` 在 GitHub Pages `/ng-den/` 下正確運作（2026-12-26）
- 主題切換（明暗、主題色、字級）列為後續需求。目前版本預設深色，不提供切換介面（2026-12-26）
- 閱讀器所有文字字體只用思源黑體（Source Han Sans／Noto Sans CJK），不用 Noto Serif TC、Roboto 或其他文字字體（2026-12-26）
- 登入頁標語是「你的數位內容小窩」，不寫「家庭閱讀」（2026-12-26）
- 登入頁標語改為「ng-den 您的數位內容小窩」，並刪除「登入 ng-den」（2026-12-27）
- 登入表單上方顯示使用者提供的 ng-den 房子標誌原圖，不可重繪（2026-12-26）
- 若使用者已登入，App 開啟時第一個畫面是全黑背景，房子標誌置中，之後再進入 App（2026-12-26）
- 手機主畫面、PWA 與 Apple Touch 圖示使用同一張房子標誌，含 180、192、512；圓角房子在主畫面上必須可辨識（2026-12-26）
- 首頁與圖片清單對同一組圖只顯示一張封面卡片；點開後可左右滑動或翻頁瀏覽組內圖片。分組沿用既有 `group.slug`，並比對日期、擁有者與 `visibility`。成員不可因同組而讀到他人的私人圖片（2026-12-26）
- 登入頁、已登入黑色啟動畫面、PWA、Apple Touch 與 favicon 使用新提供的房子與書本標誌；圖示畫布與 maskable 留白使用標誌的白色背景，主畫面不可出現黑圈。啟動畫面背景維持黑色，標誌置中（2026-12-26）
- 首頁文章只顯示最新 3 篇，圖片只顯示最新 6 張卡片；同一組圖只算一張卡片。日期順序沿用首頁既有的最新在前（2026-12-26）
- 圖片標題只顯示簡短標題。角色一、角色二若把說明寫進標題，顯示時去掉重複部分；角色三與角色四維持原本分開的短標題。上傳日期以小字顯示在標題右下角。不改寫已歸檔檔案（2026-12-26）
- 再次打開已快取的圖片或組圖時立即顯示檢視畫面，不再進入載入狀態。第一次打開且尚無快取時仍可載入。圖片存取仍由 Backend 檢查（2026-12-26）
- 同一組 Inbox 來源檔只能歸檔成一篇正式貼文。兩個歸檔行程重疊時以 OneDrive 跨行程鎖串行，並沿用既有 Content ID，不得再寫第二份 Catalog 項目或內容資料夾（2026-12-26）
- 登入頁與已登入黑色啟動畫面所顯示的房子標誌，白色正方形以 CSS 裁成一致圓角；其他應用內顯示同一張標誌時也使用同樣圓角。主畫面圖示不必因此重做（2026-12-26）
- 打開一組圖片應在 3 秒內完成。Backend 記錄登入、Catalog、圖片詳情與媒體請求的分段耗時，用來找出這段時間花在哪裡（2026-12-26）
- 同一 Backend 執行個體上，打開圖片或組圖時重用已經讀過的 Catalog，不再每次重讀整份 Catalog；Catalog 變更後仍須在有限時間內變得可見（2026-12-26）
- AI 開工說明寫在根目錄 `AGENTS.md`，開始工作時應先讀該檔。
- 倉庫以根目錄 `STATUS.md` 記錄目前進度與下一步。每個開發視窗開工時經由 `AGENTS.md` 讀取該檔（2026-12-27）。
- 登入後先顯示圖片：同一分區 manifest 只讀一次；Catalog 依 item id 下載時不再另做 metadata 請求；首頁在圖片 Catalog 就緒後先出圖（2026-12-27）。
- 成功登入減少 OneDrive 往返：乾淨的成功登入不重寫 credentials；同一執行個體重用 members、credentials、sessions 的 item id；寫入既有系統檔時不先確認資料夾（2026-12-27）。
- Meta Muse 投遞文章或圖片時，標籤至少 5 個，並盡量寫出可篩選的細主題。後端仍接受至少 1 個標籤（2026-12-27）。
- 文章清單與圖片清單可各自依標籤篩選；詳情頁點標籤會回到對應清單並顯示符合筆數。圖片以卡片計筆，同一組圖只算一筆（2026-12-27）。
- 文章與圖片清單的「篩選」放在頁面標題同一列右側；已選筆數與清除篩選列在標題列下方（2026-12-27）。
- 標籤有可見範圍內的使用次數；篩選選單依熱門排序，可部分文字查找，預設最多 30 個，展開後才顯示其餘（2026-12-27）。
- 已有登入資訊時直接進入頁面並顯示本機內容，登入確認與新內容檢查在背景進行。冷啟動等待暫不處理，日後再評估付費常駐（2026-12-28）。
- 管理者模式由「我的」頁齒輪進入，只有 owner 與 admin 看得到；先提供文章與圖片的標籤統計，之後再加入帳號維護等功能（2026-12-28）。
- 在圖片詳情頁點一下圖片全螢幕顯示，再點一下結束；返回鍵與 Esc 也只結束全螢幕（2026-12-29）。
- 文章與圖片說明的長網址在文章寬度內換行，表格過寬時只在表格區塊內左右捲動，整頁不左右捲動（2026-12-30）。
- 任何 Secret Manager 密鑰每次成功存入新版本後都銷毀舊版本，只留最新 1 個（原為 3 個）；停用仍計費。Backend 自動執行，清理失敗不影響請求（2026-12-30）。
- 文章閱讀頁右下角的懸浮按鈕可開始與停止自動捲動；速度只在「我的」頁調整，保存在這台裝置（2026-12-30）。
- 「我的」頁齒輪左邊的重新整理圖示供所有角色手動檢查新內容與 App 新版本（2026-12-30）。
- 換發登入 Token 時同時讀取三個登入相關檔案；同一執行個體共用同一次 OneDrive Token 換發，新的 Refresh Token 每 7 天存回一次（2026-12-30）。

### 已選定方向，但仍需技術驗證
- Angular PWA 在 GitHub Pages 上的部署與深層連結
- FastAPI + Cloud Run
- Microsoft Graph OAuth
- OneDrive Delta Query
- IndexedDB 離線快取與 Outbox 寫入佇列
- 圖片傳遞方式（代理或轉址）與 Service Worker 快取
- Meta Muse 投遞閘道推送與 Grok Bot 原生 OneDrive 寫入

### 尚待詳細設計
1. JSON Catalog 的正式 Schema（以 5.2、5.3 為起點）
2. OneDrive 直接寫入規範：`/Inbox` 或直寫 `/Content`、目錄、檔名、sidecar Metadata
3. Microsoft Graph Token 的安全保存方式
4. 衍生圖尺寸、格式（WebP／AVIF）與下載策略
5. Markdown 與圖片說明全文搜尋是否納入第一版
6. 同一成員跨裝置的閱讀進度與偏好設定同步
7. 多 Agent 寫入衝突、鎖定與 ETag 處理
8. OneDrive Delta 同步、失敗重試與 `/Inbox` 清理政策
9. OneDrive 內容與 Catalog 的對帳及重建流程
10. 備份與災難恢復策略
11. 最低限度的監控與告警
12. 圖片說明是否允許在 App 內編輯（目前規劃僅 owner；影響 `meta.json` 寫入權限與版本紀錄）
13. 預設主題色清單與品牌色；主題切換介面列為後續工作，目前版本固定深色
14. 成員資料的保留政策：成員停用或退出後，其留言保留、匿名化或刪除
15. 是否為前後端申請同一個自訂網域（可讓 Refresh Token 改用 HttpOnly Cookie，安全性更好）

---

## 十六、對整體架構的最終評價

ng-den 可定位為：**OneDrive-Native, Catalog-Driven, Local-first Family Knowledge Platform**

- **OneDrive-Native**：Meta Muse 與 Grok Bot 直接將內容寫入 OneDrive；OneDrive 同時是資料倉儲與資料庫
- **Catalog-Driven**：以分割式 JSON 索引管理內容，而非傳統資料庫服務
- **Local-first PWA**：以 Angular 22 + Material 3 + Aria 提供接近原生 App 的流暢、無障礙、可換主題的跨裝置體驗
- **Content-ID Centric**：圖片、說明、互動紀錄以單一穩定 Content ID 關聯，各自獨立演進
- **Family-shared**：家庭成員使用 owner 開通的帳號密碼，依角色共同點讚、留言；只有 Backend 接觸 Microsoft，成員身分與 OneDrive 存取權完全分離
- **Modular Backend**：以單一 FastAPI Backend 管理 OneDrive 變更偵測、索引、Catalog、互動與內容服務
- **GitHub for Engineering**：GitHub 負責原始碼、Pages 與 CI；Angular CLI MCP Server 確保 AI 產生的程式碼符合最新最佳實踐

### 建議

目前不需要大幅修改技術堆疊，也不需要增加更多服務。內容改由 AI Agent 直接寫入 OneDrive 後，資料路徑更短、責任更清楚。下一階段從 Solution Architecture 進入 Engineering Architecture，優先處理：

1. **Microsoft Graph PoC**：確認個人 OneDrive 能可靠完成長期自動化存取，並驗證 Meta Muse 投遞閘道推送、Grok Bot 原生寫入、Backend Delta 同步，以及圖片傳遞與快取方式
2. **Content & Interaction Schema**：定義內容識別、圖片說明 sidecar、Catalog 分割與版本機制、互動檔與摘要格式，以及 OneDrive 直接寫入規範
3. **Sync State Machine**：定義從 OneDrive `/Inbox` 偵測、內容歸檔、Catalog 更新到 Manifest 發布的狀態、重試與恢復流程
4. **Frontend Foundation**：建立 Angular 22 專案骨架、`.cursor/mcp.json` 與 `AGENTS.md`、Local-first 資料層、主題系統與效能 budgets

**沿用並簡化後的 V2 核心架構，下一版定位為「V3 Engineering Architecture」，重點不是加入更多技術，而是把現有設計做到可驗證、可恢復、可擴充、可長期維護，並且用起來流暢。**
