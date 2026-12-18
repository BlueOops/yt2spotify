# yt2spotify：YouTube 播放清單 → Spotify 播放清單

本地網頁工具：在網頁上設定 Spotify 金鑰、登入、貼上 YouTube 播放清單，逐首確認配對後建立或更新 Spotify 清單。所有資料只存在這台電腦。

## 安裝

需要 Python 3.9 以上（建議 3.10+）。

```bash
git clone https://github.com/BlueOops/yt2spotify.git
cd yt2spotify
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

## 啟動網頁工具

```bash
.venv/bin/python app.py
```

然後打開 <http://127.0.0.1:8888>，用完在終端機按 `Ctrl+C` 關掉。

（伺服器只聽 `127.0.0.1`，同一個網路的其他電腦連不到。）

## 使用流程

1. **Spotify 設定**：第一次使用時貼上 Client ID 和 Client Secret，按「儲存並驗證」，再按「登入 Spotify」。
   - 金鑰存在專案資料夾的 `.env`（只有你的帳號能讀），登入憑證存在 `.spotify_token`。
2. **貼上 YouTube 播放清單網址**，可以只取前幾首。YouTube 自動合輯（Mix，網址裡是 `list=RD…`）沒填數量時預設取前 50 首。
3. **確認配對**：
   - 標籤：綠色「高信心」、黃色「需確認」、紅色「找不到」，上方可以篩選。
   - 每首的下拉選單有其他候選版本，也可以按「手動搜尋」自己找。
   - 取消勾選的歌不會寫入。
4. **寫入 Spotify**：建立新清單，或選一份你現有的清單整份覆蓋。

## 第一次要建立 Spotify App（需要 Spotify Premium）

1. 打開 <https://developer.spotify.com/dashboard>，按 **Create app**
2. **Redirect URI** 填：`http://127.0.0.1:8888/callback`（Spotify 不接受 `localhost`）
3. API 勾選 **Web API**
4. 建好後進入 **Settings**，複製 **Client ID** 和 **Client Secret**，貼到網頁工具裡

> 新的 app 會在 Personal 方案（以前叫 Development Mode）：只有你自己和最多 5 個加進 User Management 的帳號可以使用。

## 指令列版本（選用）

同一組金鑰也可以在終端機直接使用：

```bash
.venv/bin/python yt2spotify.py --dry-run "https://www.youtube.com/playlist?list=XXXX"
.venv/bin/python yt2spotify.py "https://www.youtube.com/playlist?list=XXXX"
```

| 參數 | 說明 |
|---|---|
| `--name "我的清單"` | 自訂 Spotify 清單名稱（預設沿用 YouTube 清單標題） |
| `--public` | 建立公開清單（預設是私人） |
| `--limit 50` | 只取前 N 首 |
| `--update <Spotify清單網址>` | 不建立新清單，改成覆蓋這份清單的內容 |
| `--threshold 0.7` | 配對越嚴格，錯配越少，但找不到的歌會變多（預設 0.65） |

## 限制

- YouTube 清單必須是「公開」或「不公開」；私人清單讀不到。
- YouTube 的 Mix 每次讀取的內容可能不一樣。
- 翻唱、現場版、remix、Spotify 上沒有的歌，會配對失敗或配到原版，請在步驟 3 確認。
- yt-dlp 已停止支援 Python 3.9。如果 YouTube 讀不到，請改用 Python 3.10 以上重建 `.venv`，並更新 yt-dlp（`.venv/bin/pip install -U yt-dlp`）。

## 授權

[MIT](LICENSE)
