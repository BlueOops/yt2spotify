#!/usr/bin/env python3
"""yt2spotify 本地網頁工具。

啟動：.venv/bin/python app.py   然後打開 http://127.0.0.1:8888
只聽 127.0.0.1，不會對外開放。
"""
import os
import re
import threading
import uuid
import warnings

warnings.filterwarnings("ignore")

import spotipy  # noqa: E402
from flask import Flask, abort, jsonify, redirect, request, send_from_directory  # noqa: E402
from spotipy.oauth2 import SpotifyClientCredentials, SpotifyOAuth  # noqa: E402

import yt2spotify as core  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(HERE, ".env")
TOKEN_PATH = os.path.join(HERE, ".spotify_token")
HOST, PORT = "127.0.0.1", 8888
REDIRECT_URI = f"http://{HOST}:{PORT}/callback"
THRESHOLD = 0.65

app = Flask(__name__, static_folder=None)
JOBS = {}
JOBS_LOCK = threading.Lock()


# ---------------------------------------------------------------- 金鑰儲存

def read_env():
    data = {}
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def write_env(data):
    lines = ["# yt2spotify 的 Spotify 金鑰（由網頁工具寫入，請勿分享這個檔案）"]
    lines += [f"{k}={v}" for k, v in data.items()]
    fd = os.open(ENV_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(ENV_PATH, 0o600)


def creds():
    env = read_env()
    return env.get("SPOTIPY_CLIENT_ID", ""), env.get("SPOTIPY_CLIENT_SECRET", "")


def oauth():
    cid, secret = creds()
    if not cid or not secret:
        return None
    return SpotifyOAuth(client_id=cid, client_secret=secret, redirect_uri=REDIRECT_URI,
                        scope=core.SCOPES, cache_path=TOKEN_PATH, open_browser=False)


def user_client():
    """已登入的 Spotify client；尚未登入回傳 None。"""
    auth = oauth()
    if not auth or not auth.validate_token(auth.get_cached_token()):
        return None
    return spotipy.Spotify(auth_manager=auth)


def app_client():
    """只用金鑰（不需登入）的 client，用於搜尋。"""
    cid, secret = creds()
    return spotipy.Spotify(auth_manager=SpotifyClientCredentials(cid, secret))


# ---------------------------------------------------------------- 安全：只接受本機頁面發出的請求

@app.before_request
def same_origin_only():
    if request.method in ("POST", "PUT", "DELETE"):
        origin = request.headers.get("Origin")
        if origin and origin not in (f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"):
            abort(403)
        if not request.is_json:
            abort(415)


def err(msg, code=400):
    return jsonify({"error": msg}), code


def spotify_error(exc):
    if isinstance(exc, spotipy.SpotifyException):
        if exc.http_status == 403:
            return err("Spotify 拒絕了這個操作（403）。請確認開 app 的帳號有 Premium，"
                       "且這個 Spotify 帳號在 app 的 User Management 名單裡。", 502)
        return err(f"Spotify 錯誤 {exc.http_status}：{exc.msg}", 502)
    return err(f"發生錯誤：{exc}", 500)


# ---------------------------------------------------------------- 頁面與狀態

@app.get("/")
def index():
    return send_from_directory(os.path.join(HERE, "web"), "index.html")


@app.get("/api/status")
def status():
    cid, secret = creds()
    out = {"has_keys": bool(cid and secret), "client_id": cid,
           "redirect_uri": REDIRECT_URI, "logged_in": False, "user": None}
    try:
        sp = user_client()
        if sp:
            me = sp.me()
            out["logged_in"] = True
            out["user"] = me.get("display_name") or me.get("id")
    except Exception:  # noqa: BLE001
        pass
    return jsonify(out)


@app.post("/api/settings")
def save_settings():
    body = request.get_json()
    cid = (body.get("client_id") or "").strip()
    secret = (body.get("client_secret") or "").strip()
    old_id, old_secret = creds()
    secret = secret or old_secret  # 秘密欄位留空 = 保留原本的
    if not re.fullmatch(r"[0-9a-f]{32}", cid):
        return err("Client ID 格式不對：應該是 32 個英數字（0-9、a-f）。")
    if not re.fullmatch(r"[0-9a-f]{32}", secret or ""):
        return err("Client Secret 格式不對：應該是 32 個英數字（0-9、a-f）。")
    try:  # 先驗證再存
        spotipy.Spotify(auth_manager=SpotifyClientCredentials(cid, secret)).search(
            q="test", type="track", limit=1)
    except Exception:  # noqa: BLE001
        return err("Spotify 不接受這組金鑰，請再確認 Client ID 和 Client Secret。")
    env = read_env()
    env.update({"SPOTIPY_CLIENT_ID": cid, "SPOTIPY_CLIENT_SECRET": secret})
    write_env(env)
    if cid != old_id and os.path.exists(TOKEN_PATH):
        os.remove(TOKEN_PATH)  # 換了 app，舊的登入失效
    return jsonify({"ok": True})


@app.get("/login")
def login():
    auth = oauth()
    if not auth:
        return redirect("/")
    return redirect(auth.get_authorize_url())


@app.get("/callback")
def callback():
    code = request.args.get("code")
    auth = oauth()
    if code and auth:
        auth.get_access_token(code, as_dict=False, check_cache=False)
    return redirect("/")


@app.post("/api/logout")
def logout():
    if os.path.exists(TOKEN_PATH):
        os.remove(TOKEN_PATH)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- 轉換工作

def track_json(score, t):
    imgs = (t.get("album") or {}).get("images") or []
    return {
        "uri": t["uri"],
        "name": t["name"],
        "artists": ", ".join(a["name"] for a in t["artists"]),
        "album": (t.get("album") or {}).get("name", ""),
        "image": imgs[-1]["url"] if imgs else "",
        "url": (t.get("external_urls") or {}).get("spotify", ""),
        "score": round(score, 2),
    }


def run_job(job_id, url, limit):
    job = JOBS[job_id]
    try:
        job["stage"] = "讀取 YouTube 播放清單…"
        title, entries = core.fetch_playlist_safe(url, limit)
        job["title"] = title
        job["total"] = len(entries)
        sp = app_client()
        job["stage"] = "在 Spotify 配對中…"
        for e in entries:
            artist, name = core.clean_title(e["title"], e["channel"])
            cands = core.find_candidates(sp, artist, name, e["title"], e["channel"], max_n=5)
            cj = [track_json(s, t) for s, t in cands]
            best = cj[0] if cj and cj[0]["score"] >= THRESHOLD else None
            job["rows"].append({
                "yt_title": e["title"], "yt_channel": e["channel"], "yt_url": e["url"],
                "candidates": cj, "selected": best["uri"] if best else None,
            })
            job["done"] = len(job["rows"])
        job["stage"] = "完成"
        job["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        job["status"] = "error"
        job["error"] = str(exc)


@app.post("/api/jobs")
def start_job():
    body = request.get_json()
    url = (body.get("url") or "").strip()
    if not re.search(r"(youtube\.com|youtu\.be).*[?&]list=", url):
        return err("請貼上 YouTube 播放清單網址（網址裡要有 list=）。")
    if not all(creds()):
        return err("請先在上方設定 Spotify 金鑰。")
    limit = body.get("limit")
    limit = int(limit) if limit else None
    if not limit and re.search(r"[?&]list=RD", url):
        limit = 50
    job_id = uuid.uuid4().hex[:8]
    with JOBS_LOCK:
        JOBS[job_id] = {"id": job_id, "status": "running", "stage": "準備中…", "title": "",
                        "total": 0, "done": 0, "rows": [], "error": None, "url": url,
                        "is_mix": bool(re.search(r"[?&]list=RD", url)), "limit": limit}
    threading.Thread(target=run_job, args=(job_id, url, limit), daemon=True).start()
    return jsonify({"id": job_id})


@app.get("/api/jobs/<job_id>")
def get_job(job_id):
    job = JOBS.get(job_id)
    if not job:
        return err("找不到這個工作（伺服器可能重新啟動過）。", 404)
    since = int(request.args.get("since", 0))
    out = {k: v for k, v in job.items() if k != "rows"}
    out["rows"] = job["rows"][since:]
    out["since"] = since
    return jsonify(out)


@app.post("/api/search")
def manual_search():
    q = (request.get_json().get("q") or "").strip()
    if not q:
        return err("請輸入搜尋文字。")
    try:
        items = app_client().search(q=q[:250], type="track", limit=10)["tracks"]["items"]
    except Exception as exc:  # noqa: BLE001
        return spotify_error(exc)
    return jsonify({"results": [track_json(1.0, t) for t in items if t]})


# ---------------------------------------------------------------- 發佈到 Spotify

@app.get("/api/playlists")
def my_playlists():
    sp = user_client()
    if not sp:
        return err("請先登入 Spotify。", 401)
    try:
        me = sp.me()["id"]
        out, r = [], sp._get("me/playlists", limit=50)
        while True:
            for p in r.get("items") or []:
                if p and (p.get("owner") or {}).get("id") == me:
                    out.append({"id": p["id"], "name": p["name"]})
            if not r.get("next") or len(out) >= 200:
                break
            r = sp._get(r["next"])
    except Exception as exc:  # noqa: BLE001
        return spotify_error(exc)
    return jsonify({"playlists": out})


@app.post("/api/publish")
def publish():
    sp = user_client()
    if not sp:
        return err("請先登入 Spotify。", 401)
    body = request.get_json()
    uris = []
    for u in body.get("uris") or []:
        if isinstance(u, str) and u.startswith("spotify:track:") and u not in uris:
            uris.append(u)
    if not uris:
        return err("沒有勾選任何歌曲。")
    try:
        if body.get("mode") == "update":
            pid = core.playlist_id_from(body.get("playlist") or "")
            if not re.fullmatch(r"[A-Za-z0-9]{10,40}", pid):
                return err("請選擇或貼上要更新的 Spotify 清單。")
            core.replace_items(sp, pid, uris)
        else:
            name = (body.get("name") or "").strip() or "YouTube Playlist"
            pl = core.create_playlist(sp, name, (body.get("description") or "")[:300],
                                      bool(body.get("public")))
            pid = pl["id"]
            core.add_items(sp, pid, uris)
    except Exception as exc:  # noqa: BLE001
        return spotify_error(exc)
    return jsonify({"ok": True, "count": len(uris),
                    "url": f"https://open.spotify.com/playlist/{pid}"})


if __name__ == "__main__":
    print(f"yt2spotify 網頁工具：http://{HOST}:{PORT}")
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
