# ng-den 閱讀器前端

Angular 22 手機優先閱讀器。開發時預設把 `/api` 轉給本機後端。

## 環境設定

API 位址來自環境檔，不要把真實服務網址寫進倉庫。

- 正式建置：`src/environments/environment.ts` 使用佔位值 `https://api.example.com`
- 本機開發：`src/environments/environment.development.ts` 使用空字串，請求走同源 `/api`
- 本機代理：`src/proxy.conf.json` 轉到 `http://127.0.0.1:8000`

建置正式版前，在本機把佔位 API 位址換成實際後端位址。這個實值不要提交。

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
