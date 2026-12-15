#!/usr/bin/env python3
"""把 YouTube 播放清單轉成 Spotify 播放清單。

用法：
    python yt2spotify.py <YouTube 播放清單網址> [--name 清單名稱] [--dry-run] [--public]

--dry-run 只讀 YouTube、清理歌名，不連 Spotify。
"""
import argparse
import difflib
import os
import re
import sys
import unicodedata
import warnings

warnings.filterwarnings("ignore", message=".*OpenSSL.*")

# ---------------------------------------------------------------- YouTube

def fetch_playlist(url, limit=None):
    """回傳 (清單標題, [{title, channel, url}, ...])；讀不到就結束程式。"""
    try:
        return fetch_playlist_safe(url, limit)
    except ValueError as exc:
        sys.exit(str(exc))


def fetch_playlist_safe(url, limit=None):
    """同 fetch_playlist，但讀不到時丟出 ValueError（給網頁工具用）。"""
    import yt_dlp

    opts = {"extract_flat": "in_playlist", "quiet": True, "skip_download": True,
            "ignoreerrors": True, "no_warnings": True}
    if limit:
        opts["playlistend"] = limit
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise ValueError("讀不到這個播放清單，請確認網址是公開或不公開（非私人）的清單。")
    entries = []
    for e in info.get("entries") or []:
        if not e or not e.get("title") or e.get("title") in ("[Private video]", "[Deleted video]"):
            continue
        entries.append({
            "title": e["title"],
            "channel": e.get("channel") or e.get("uploader") or "",
            "url": e.get("url") or "",
        })
    return info.get("title") or "YouTube Playlist", entries


# ---------------------------------------------------------------- 歌名清理

NOISE = re.compile(
    r"official|music\s*video|lyric|audio|video|mv|m/v|hd|hq|4k|live|visualizer|"
    r"歌詞|字幕|中字|動態|官方|完整版|高音質|feat|ft\.|prod|remaster|"
    r"ライブ|歌ってみた|公式",
    re.I,
)
BRACKETS = re.compile(r"[\(\[【《〈「『（［].*?[\)\]】》〉」』）］]")
SEPARATORS = re.compile(r"\s+[-–—~|｜／/]\s+|\s*[｜|]\s*")


def _strip_noise_brackets(text):
    def repl(m):
        inner = m.group(0)[1:-1]
        return " " if NOISE.search(inner) or not inner.strip() else m.group(0)
    return BRACKETS.sub(repl, text)


def clean_title(title, channel):
    """盡量拆出 (artist, track)。artist 可能為空字串。"""
    t = unicodedata.normalize("NFKC", title)
    t = _strip_noise_brackets(t)
    t = re.sub(r"\b(official\s*(music\s*)?(video|mv|audio|visuali[sz]er)|lyrics?\s*video|lyrical|"
               r"visual\s*artwork|full\s*video|video\s*clip|mv|m/v)\b", " ", t, flags=re.I)
    t = re.sub(r"\s+(feat\.?|ft\.?)\s+[^-|｜]*", " ", t, flags=re.I)
    t = re.sub(r"[#@]\S+", " ", t)
    t = re.sub(r"[‘’'\"“”]", "", t)
    t = re.sub(r"\s+", " ", t).strip(" -–—|｜")

    ch = unicodedata.normalize("NFKC", channel or "")
    ch = re.sub(r"\s*-\s*Topic$", "", ch)
    ch = re.sub(r"(VEVO|Official|官方頻道|官方)$", "", ch, flags=re.I).strip()

    # 「歌手 - 歌名」
    dash = [p.strip() for p in re.split(r"\s+[-–—~]\s+", t) if p.strip()]
    if len(dash) >= 2:
        return dash[0], re.split(r"\s*[|｜/／]\s*", dash[1])[0].strip()
    # 「歌名 | 歌手 | 其他…」
    parts = [p.strip() for p in SEPARATORS.split(t) if p.strip()]
    if len(parts) >= 2:
        return parts[1], parts[0]
    # 歌名「XXX」 / 歌手『XXX』 這類日系、華語格式
    m = re.match(r"^(.+?)\s*[「『【](.+?)[」』】]", t)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    # YouTube Music 的 "Topic" 頻道：標題就是歌名、頻道就是歌手
    return ch, t


# ---------------------------------------------------------------- Spotify

SCOPES = "playlist-modify-private playlist-modify-public playlist-read-private playlist-read-collaborative"


def load_dotenv():
    """讀取同資料夾的 .env（KEY=VALUE），不覆蓋已存在的環境變數。"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:
                os.environ.setdefault(k.strip(), v)


def spotify_client():
    import spotipy
    from spotipy.oauth2 import SpotifyOAuth

    load_dotenv()
    missing = [k for k in ("SPOTIPY_CLIENT_ID", "SPOTIPY_CLIENT_SECRET") if not os.environ.get(k)]
    if missing:
        sys.exit("缺少環境變數：" + ", ".join(missing) + "（請看 README.md 的設定步驟）")
    auth = SpotifyOAuth(
        scope=SCOPES,
        redirect_uri=os.environ.get("SPOTIPY_REDIRECT_URI", "http://127.0.0.1:8888/callback"),
        cache_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".spotify_token"),
        open_browser=True,
    )
    return spotipy.Spotify(auth_manager=auth)


def _norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"\(.*?\)|\[.*?\]|-\s*remaster.*$", "", s)
    return re.sub(r"[^\w]", "", s)


VERSION_WORDS = re.compile(
    r"sped\s*up|speed\s*up|slowed|reverb|nightcore|\blive\b|remix|acoustic|instrumental|"
    r"karaoke|cover|8d|piano\s*version|demo", re.I)


def _version_penalty(track_name, raw_title):
    """Spotify 版本是 sped up / live / remix…，但 YouTube 標題沒寫 → 扣分，優先選原版。"""
    pen = 0.0
    for m in VERSION_WORDS.finditer(track_name):
        if not re.search(re.escape(m.group(0)), raw_title, re.I):
            pen += 0.3
    return pen


def _base_name(s):
    # 去掉 " - Live"、" - Sped Up"、"(feat. …)" 這類後綴，只留主要歌名
    s = re.sub(r"\s+-\s+.*$", "", s or "")
    return _norm(s)


def _score(track, artist, name, raw_title="", channel=""):
    pen = _version_penalty(track["name"], raw_title)
    # 歌名與任一歌手都出現在原始 YouTube 標題／頻道裡 → 視為高信心
    raw = _norm(raw_title) + _norm(channel)
    tn = _base_name(track["name"])
    if tn and len(tn) >= 2 and tn in raw and any(
            _norm(a["name"]) and _norm(a["name"]) in raw for a in track["artists"]):
        return 0.9 - pen
    # 只有歌名剛好等於標題的某一段（歌手不同）→ 中等信心，交給人工確認
    segs = {_norm(x) for x in re.split(r"\s+[-–—•/|｜]\s+", BRACKETS.sub(" ", raw_title))}
    if tn and len(tn) >= 3 and tn in segs:
        return 0.7 - pen
    t_sim = difflib.SequenceMatcher(None, _norm(name), _norm(track["name"])).ratio()
    if not artist:
        return t_sim - pen
    a_sim = max(difflib.SequenceMatcher(None, _norm(artist), _norm(a["name"])).ratio()
                for a in track["artists"])
    return 0.6 * t_sim + 0.4 * a_sim - pen


def find_track(sp, artist, name, raw_title, channel=""):
    """回傳 (track 或 None, 分數)。"""
    cands = find_candidates(sp, artist, name, raw_title, channel, max_n=1)
    return (cands[0][1], cands[0][0]) if cands else (None, 0.0)


def find_candidates(sp, artist, name, raw_title, channel="", max_n=5):
    """回傳依分數排序的 [(分數, track), ...]。Spotify 搜尋 limit 上限為 10。"""
    queries = []
    if artist:
        queries.append(f"track:{name} artist:{artist}")
        queries.append(f"{artist} {name}")
        # 有些標題是「歌名 - 歌手」，反過來再試一次
        queries.append(f"track:{artist} artist:{name}")
    queries.append(name)
    queries.append(re.sub(r"\s+", " ", BRACKETS.sub(" ", raw_title)).strip())
    queries.append(raw_title)

    found = {}  # uri -> (score, track)
    seen = set()
    for q in queries:
        if not q or q in seen:
            continue
        seen.add(q)
        try:
            items = sp.search(q=q[:250], type="track", limit=10)["tracks"]["items"]
        except Exception as exc:  # noqa: BLE001
            print(f"    搜尋失敗：{exc}", file=sys.stderr)
            continue
        for it in items:
            if not it or not it.get("uri"):
                continue
            s = _score(it, artist, name, raw_title, channel)
            if it["uri"] not in found or s > found[it["uri"]][0]:
                found[it["uri"]] = (s, it)
        if found and max(v[0] for v in found.values()) >= 0.85:
            break
    return sorted(found.values(), key=lambda v: -v[0])[:max_n]


def create_playlist(sp, name, description, public):
    # 2026/02 起舊的 /users/{id}/playlists 已移除，改用 /me/playlists
    return sp._post("me/playlists", payload={
        "name": name, "description": description, "public": public})


def add_items(sp, playlist_id, uris):
    # 2026/02 起 /tracks 已移除，改用 /items，每次最多 100 首
    for i in range(0, len(uris), 100):
        sp._post(f"playlists/{playlist_id}/items", payload={"uris": uris[i:i + 100]})


def replace_items(sp, playlist_id, uris):
    # PUT /items 會把清單內容整個換成這批（最多 100 首），其餘再用 POST 補上
    sp._put(f"playlists/{playlist_id}/items", payload={"uris": uris[:100]})
    if len(uris) > 100:
        add_items(sp, playlist_id, uris[100:])


def playlist_id_from(text):
    m = re.search(r"playlist[/:]([A-Za-z0-9]+)", text)
    return m.group(1) if m else text.strip()


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="YouTube 播放清單 → Spotify 播放清單")
    ap.add_argument("url", help="YouTube 播放清單網址")
    ap.add_argument("--name", help="Spotify 清單名稱（預設沿用 YouTube 清單標題）")
    ap.add_argument("--public", action="store_true", help="建立公開清單（預設私人）")
    ap.add_argument("--dry-run", action="store_true", help="只讀 YouTube 並顯示清理後歌名")
    ap.add_argument("--limit", type=int,
                    help="只取前 N 首（YouTube 自動合輯 Mix 預設取前 50 首）")
    ap.add_argument("--update", metavar="SPOTIFY清單網址",
                    help="不建立新清單，改成把這個現有清單的內容換成新的配對結果")
    ap.add_argument("--threshold", type=float, default=0.65,
                    help="配對分數低於這個值就視為找不到（0~1，預設 0.65）")
    args = ap.parse_args()

    print("讀取 YouTube 播放清單…")
    limit = args.limit
    if not limit and re.search(r"[?&]list=RD", args.url):
        limit = 50
        print("這是 YouTube 自動產生的合輯（Mix），清單會無限延伸，先取前 50 首（可用 --limit 調整）")
    yt_title, entries = fetch_playlist(args.url, limit)
    print(f"《{yt_title}》共 {len(entries)} 首\n")

    parsed = [(e, *clean_title(e["title"], e["channel"])) for e in entries]

    if args.dry_run:
        for i, (e, artist, name) in enumerate(parsed, 1):
            print(f"{i:3}. {e['title']}\n     → 歌手：{artist or '?'}｜歌名：{name}")
        return

    sp = spotify_client()
    uris, misses, report = [], [], []
    for i, (e, artist, name) in enumerate(parsed, 1):
        track, score = find_track(sp, artist, name, e["title"], e["channel"])
        if track and score >= args.threshold:
            artists = ", ".join(a["name"] for a in track["artists"])
            mark = "✓" if score >= 0.85 else "~"
            print(f"{i:3}. {mark} {e['title']}\n       → {artists} - {track['name']}  ({score:.2f})")
            if track["uri"] not in uris:
                uris.append(track["uri"])
            report.append(f"{mark} {e['title']}  →  {artists} - {track['name']}  ({score:.2f})")
        else:
            print(f"{i:3}. ✗ {e['title']}  （找不到）")
            misses.append(e)
            report.append(f"✗ {e['title']}  {e['url']}")

    if not uris:
        sys.exit("\n一首都沒配對到，沒有建立清單。")

    name = args.name or yt_title
    if args.update:
        pid = playlist_id_from(args.update)
        replace_items(sp, pid, uris)
        pl = {"external_urls": {"spotify": f"https://open.spotify.com/playlist/{pid}"}}
    else:
        pl = create_playlist(sp, name, f"由 YouTube 播放清單轉換：{args.url}", args.public)
        add_items(sp, pl["id"], uris)

    safe = re.sub(r"[^\w]+", "_", name)[:40]
    report_path = os.path.join(os.getcwd(), "report_" + safe + ".txt")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")

    print(f"\n完成！{'更新為' if args.update else '加入'} {len(uris)} 首，找不到 {len(misses)} 首。")
    print(f"Spotify 清單：{pl['external_urls']['spotify']}")
    print(f"對照報告：{report_path}")
    print("（✓ 高信心、~ 建議人工確認、✗ 找不到）")


if __name__ == "__main__":
    main()
