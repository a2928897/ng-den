# ng-den

ng-den 是以 Angular 打造的閱讀器，也是一座可以自己住、或和家人一起分享的個人數位內容家園。文章、圖片與說明可以來自許多 AI Agent。它重視個人隱私，並依循嚴格的資安開發實務。

## 開發者短言

因為我長期訂閱 Office M365 服務，並且非常喜歡通過 Muse、Grok 等 AI 智能助理整理各種技術文章，每天也會生成自己和家人喜歡的卡通、二次元素材，所以想到了以 OneDrive 作為資料庫與數位內容載體的核心方案，再搭配 GitHub、Cloud Run 等強大的免費服務做支撐，打造這套開源產品。我是 Angular 框架與 Grok 生態的粉絲；此專案使用 Grok Build 開發，致敬他們的偉大成就。

## 這是什麼

家裡常會同時累積技術筆記，以及附帶說明的照片。ng-den 把它們收成同一座可搜尋、可分類、可離線打開的書架：

- **文章**：Markdown 技術文章，可依標題、標籤、日期與來源查找
- **圖片**：插圖、紀錄照與組圖；每張圖有標題、一句話說明與完整描述
- **互動**：家人可在圖片下點讚、留言、回覆，看見彼此怎麼看同一張圖
- **分區**：標成全家共享的內容，所有成員都看得到；個人內容只在本人登入後出現

畫面先從本機快取出來，網路只在背景補上新資料。安裝到主畫面後，操作節奏接近一般手機 App。

## 給誰用

- **擁有者**：經營內容、開通家人帳號、授權後端讀寫自己的 OneDrive
- **家庭成員**：用平台帳號密碼登入，不需要 Microsoft 或 Google 帳號
- **訪客**：可瀏覽允許看見的內容，但不能點讚或留言

帳號不開放自行註冊。忘記密碼時由擁有者重設。平台不收集電子郵件或電話。

## 主要體驗

1. 打開閱讀器，最近的文章與圖片立刻出現。
2. 用標籤、標題或關鍵字縮小範圍。
3. 點進一篇文章閱讀 Markdown；或點進一張圖，看大圖、說明、讚與留言。
4. 在手機上用底部導覽切換頁面；平板與桌面改為側邊導覽。
5. 閱讀器預設深色。明暗模式、主題色與字級切換列為後續功能，完成後這些偏好會跟著帳號走。

互動採樂觀更新：按下讚或送出留言後，畫面先反映結果，再於背景同步。沒有推播通知；App 在前景時定期查詢新留言與按讚。

## 架構一覽

| 層 | 角色 |
|---|---|
| Angular PWA | 手機優先的閱讀器，本機快取目錄、內文與互動 |
| FastAPI 後端 | 登入、目錄、媒體、互動、內容歸檔與投遞閘道 |
| OneDrive | 文章、圖片、說明、目錄與成員資料的唯一存放處 |
| Microsoft Graph | 僅後端以擁有者授權存取 OneDrive |
| Cloud Run | 後端的雲端執行環境；密鑰放在 Secret Manager |
| GitHub | 原始碼、GitHub Pages 靜態前端與測試 |

內容進入收件匣後由後端驗證並歸檔。沒有原生雲端連線的產生端，經受限投遞閘道送入；有原生連線的產生端可直接寫入收件匣。家人永遠不會直接取得 OneDrive 權限。

更完整的產品與資料模型見根目錄 `App開發構想.md`，以及 `docs/` 裡的內容規範。

## 本機執行

後端與 Angular 閱讀器都可以在本機啟動。API 位址由前端環境檔提供，倉庫裡只有佔位值。

需要 Python 3.12 以上與 [uv](https://docs.astral.sh/uv/)。

```bash
cd backend
cp .env.example .env
```

在本機 `backend/.env` 填入變數值。範例檔只有名稱，沒有實值。至少準備：

- `MS_CLIENT_ID`
- `MS_CLIENT_SECRET`
- `MS_REDIRECT_URI`
- `ONEDRIVE_ROOT`
- `ONEDRIVE_TOKEN_STORE`
- `JWT_SECRET`
- `OWNER_API_KEY`
- `CORS_ALLOWED_ORIGINS`（完整模式；逗號分隔的瀏覽器來源，例如 GitHub Pages 來源。不可填 `*`）

本機路徑、應用程式服務名稱、Cloud 專案、Cloud Run 服務名與網址，也只寫在 `backend/.env`，不要寫回倉庫。`backend/.env` 與 `backend/.onedrive-token.json` 不可提交。

後端只在已保存的 OneDrive Refresh Token 滿 7 天後，才把換發得到的新 Token 存回去。間隔可用 `ONEDRIVE_TOKEN_ROTATE_SEC` 調整（秒，最多 30 天，0 表示每次都存）。

`ONEDRIVE_TOKEN_STORE` 設為 `secret_manager` 時，後端每次寫入新的 Refresh Token 後會銷毀所有舊版本，只保留最新 1 個。請只在該密鑰上授予執行身分 `roles/secretmanager.secretAccessor`、`roles/secretmanager.secretVersionAdder` 與 `roles/secretmanager.secretVersionManager`。缺少銷毀權限時後端照常運作，但舊版本會持續累積並產生費用。

安裝依賴並啟動：

```bash
cd backend
uv sync
uv run uvicorn ng_den.main:app --port 8000
```

健康檢查：`GET /health`。

執行後端測試：

```bash
cd backend
uv run pytest -q
```

擁有者可用命令列管理家人帳號與投遞金鑰，例如 `uv run family-admin list`。指令說明見後端原始碼與 `docs/MUSE_INGEST_GUIDE.md`。

前端：

```bash
cd frontend
npm install
npm start
```

開發伺服器預設在 `http://localhost:4200/`，並把 `/api` 轉到本機後端 `http://127.0.0.1:8000`。正式建置前，在本機把 `frontend/src/environments/environment.ts` 的佔位 API 位址換成實際後端位址，不要把真實網址寫回倉庫。

GitHub Pages 由 `.github/workflows/pages.yml` 在 `main` 建置並發布到 `https://a2928897.github.io/ng-den/`。API 位址來自 Actions 變數 `NG_DEN_API_BASE_URL`，擁有者必須自行設定；倉庫只保留佔位值。完整模式後端以環境變數 `CORS_ALLOWED_ORIGINS` 允許該 Pages 來源；實值只放在部署環境，不要寫回倉庫。若 GitHub Pages 尚未開啟，擁有者需在倉庫 Settings → Pages 將來源設為 GitHub Actions。

## 授權

本專案以 [MIT License](LICENSE) 授權。
