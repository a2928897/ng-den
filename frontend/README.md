# ng-den 閱讀器前端

Angular 22 手機優先閱讀器。開發時預設把 `/api` 轉給本機後端。

## 環境設定

API 位址來自環境檔，不要把真實服務網址寫進倉庫。

- 正式建置：`src/environments/environment.ts` 使用佔位值 `https://api.example.com`
- 本機開發：`src/environments/environment.development.ts` 使用空字串，請求走同源 `/api`
- 本機代理：`src/proxy.conf.json` 轉到 `http://127.0.0.1:8000`
- GitHub Pages 建置：Actions 讀取倉庫變數 `NG_DEN_API_BASE_URL`，在建置時寫入正式 API 位址

建置正式版前，在本機或 GitHub Actions 變數設定實際後端位址。這個實值不要提交。擁有者必須在倉庫 Settings → Secrets and variables → Actions 建立變數 `NG_DEN_API_BASE_URL`。未設定時，Pages 仍會部署靜態畫面，但登入與內容請求會打到佔位位址。

Pages 與後端不同來源。完整模式後端必須在部署環境設定 `CORS_ALLOWED_ORIGINS`，把 GitHub Pages 來源列入允許清單。這個實值不要寫進倉庫。

## 本機執行

先啟動後端（見倉庫根目錄 README），再啟動前端：

```bash
cd frontend
npm install
npm start
```

瀏覽器開啟 `http://localhost:4200/`。登入使用擁有者開通的家庭帳號。

## 測試與建置

```bash
cd frontend
npm test -- --watch=false
npm run build
```

GitHub Pages 建置使用 `--base-href /ng-den/`，發布網址為 `https://a2928897.github.io/ng-den/`。

正式建置會產生 `manifest.webmanifest`、房子標誌圖示與 Angular Service Worker。PWA、Apple Touch 與 favicon 圖示由 `public/ng-den-logo.jpg` 產生，至少包含 180、192 與 512。圖示畫布與 maskable 留白使用標誌的白色背景。重新產生：`py scripts/write-pwa-icons.py`。Manifest 的 `start_url` 與 `scope` 使用相對路徑 `./`，因此本機根路徑與 GitHub Pages 的 `/ng-den/` 都能安裝。Service Worker 只在正式建置啟用。
