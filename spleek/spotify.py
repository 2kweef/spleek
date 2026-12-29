"""Small Spotify Web API client using Authorization Code + PKCE (no client secret)."""
import base64
import hashlib
import json
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

PORT = 8765
REDIRECT_URI = f"http://127.0.0.1:{PORT}/callback"
SCOPES = ("user-read-playback-state user-modify-playback-state "
          "playlist-read-private playlist-read-collaborative")
ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"

CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / "spleek"
CONFIG_FILE = CONFIG_DIR / "config.json"


class SpotifyError(Exception):
    pass


class NotLoggedIn(SpotifyError):
    pass


class Spotify:
    def __init__(self):
        self._lock = threading.RLock()
        self._session = requests.Session()
        self._retry_at = 0.0
        self._login_cancel = threading.Event()
        try:
            self.config = json.loads(CONFIG_FILE.read_text("utf-8"))
        except (OSError, ValueError):
            self.config = {}

    # ---------- config ----------
    def _save(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.config), "utf-8")
        os.replace(tmp, CONFIG_FILE)

    @property
    def client_id(self):
        return self.config.get("client_id", "")

    @property
    def logged_in(self):
        return bool(self.config.get("refresh_token"))

    def logout(self):
        with self._lock:
            for key in ("refresh_token", "access_token", "expires_at"):
                self.config.pop(key, None)
            self._save()

    # ---------- auth ----------
    def cancel_login(self):
        self._login_cancel.set()

    def login(self, client_id, timeout=180):
        self._login_cancel.clear()
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        state = secrets.token_urlsafe(16)
        result = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlparse(self.path)
                query = parse_qs(url.query)
                if url.path != "/callback" or query.get("state", [""])[0] != state:
                    self.send_response(404)
                    self.end_headers()
                    return
                result["code"] = query.get("code", [""])[0]
                result["error"] = query.get("error", [""])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                message = "spleek is connected." if result["code"] else "Login was not completed."
                self.wfile.write(
                    ("<body style='background:#121212;color:#fff;font-family:Segoe UI;"
                     f"text-align:center;padding-top:20vh'><h1>{message}</h1>"
                     "<p>You can close this tab.</p></body>").encode())

            def log_message(self, *args):
                pass

        try:
            server = HTTPServer(("127.0.0.1", PORT), Handler)
        except OSError as exc:
            raise SpotifyError(f"Port {PORT} is busy. Close whatever is using it.") from exc
        server.timeout = 0.5
        webbrowser.open(f"{ACCOUNTS}/authorize?" + urlencode({
            "client_id": client_id, "response_type": "code",
            "redirect_uri": REDIRECT_URI, "scope": SCOPES, "state": state,
            "code_challenge_method": "S256", "code_challenge": challenge}))
        try:
            deadline = time.time() + timeout
            while not result and time.time() < deadline and not self._login_cancel.is_set():
                server.handle_request()
        finally:
            server.server_close()
        if not result.get("code"):
            raise SpotifyError(result.get("error") or "Login timed out. Try again.")
        self._token_request({
            "grant_type": "authorization_code", "code": result["code"],
            "redirect_uri": REDIRECT_URI, "client_id": client_id,
            "code_verifier": verifier}, client_id)

    def _token_request(self, data, client_id):
        with self._lock:
            r = self._session.post(f"{ACCOUNTS}/api/token", data=data, timeout=10)
            if r.status_code != 200:
                if r.status_code == 400 and data["grant_type"] == "refresh_token":
                    self.logout()
                    raise NotLoggedIn("Your login expired. Please connect again.")
                raise SpotifyError(f"Spotify login failed ({r.status_code}).")
            token = r.json()
            self.config["client_id"] = client_id
            self.config["access_token"] = token["access_token"]
            self.config["expires_at"] = time.time() + token["expires_in"] - 60
            if token.get("refresh_token"):
                self.config["refresh_token"] = token["refresh_token"]
            self._save()

    def _access_token(self, force=False):
        with self._lock:
            if not self.logged_in:
                raise NotLoggedIn("Not connected.")
            if force or time.time() >= self.config.get("expires_at", 0):
                self._token_request({
                    "grant_type": "refresh_token",
                    "refresh_token": self.config["refresh_token"],
                    "client_id": self.client_id}, self.client_id)
            return self.config["access_token"]

    # ---------- requests ----------
    def _request(self, method, path, params=None, body=None, retry=True):
        if time.time() < self._retry_at:
            raise SpotifyError("Spotify asked us to slow down. One moment.")
        url = path if path.startswith("http") else API + path
        try:
            r = self._session.request(
                method, url, params=params, json=body, timeout=10,
                headers={"Authorization": f"Bearer {self._access_token()}"})
        except requests.RequestException as exc:
            raise SpotifyError("Can't reach Spotify. Check your connection.") from exc
        if r.status_code == 401 and retry:
            self._access_token(force=True)
            return self._request(method, path, params, body, retry=False)
        if r.status_code == 429:
            self._retry_at = time.time() + int(r.headers.get("Retry-After", 5))
            raise SpotifyError("Spotify asked us to slow down. One moment.")
        if r.status_code >= 400:
            try:
                error = r.json()["error"]
                message, reason = error.get("message", ""), error.get("reason", "")
            except (ValueError, KeyError, TypeError, AttributeError):
                message, reason = r.text[:120], ""
            if reason == "PREMIUM_REQUIRED":
                message = "Spotify Premium is required for playback control."
            elif reason == "NO_ACTIVE_DEVICE":
                message = "No active device. Open Spotify, then pick a device."
            elif reason == "VOLUME_CONTROL_DISALLOW":
                message = "This device doesn't allow remote volume."
            raise SpotifyError(message or f"Spotify error {r.status_code}.")
        if r.status_code == 204 or "json" not in r.headers.get("Content-Type", ""):
            return None
        return r.json()

    def state(self):
        return self._request("GET", "/me/player")

    def devices(self):
        return (self._request("GET", "/me/player/devices") or {}).get("devices", [])

    def playlists(self):
        items, url, params = [], "/me/playlists", {"limit": 50}
        while url and len(items) < 500:
            page = self._request("GET", url, params=params)
            items += [p for p in page["items"] if p]
            url, params = page.get("next"), None
        return items

    def _device(self, device_id):
        return {"device_id": device_id} if device_id else None

    def search(self, query):
        return self._request("GET", "/search", params={
            "q": query, "type": "track,artist,album,playlist", "limit": 8})

    def queue(self):
        return (self._request("GET", "/me/player/queue") or {}).get("queue", [])

    def add_to_queue(self, uri, device_id=None):
        params = {"uri": uri, **(self._device(device_id) or {})}
        self._request("POST", "/me/player/queue", params)

    def play(self, context_uri=None, device_id=None, track_uri=None):
        body = {"context_uri": context_uri} if context_uri else None
        if track_uri and context_uri:  # start at this song, then carry on through the album
            body["offset"] = {"uri": track_uri}
        elif track_uri:
            body = {"uris": [track_uri]}
        self._request("PUT", "/me/player/play", self._device(device_id), body)

    def pause(self):
        self._request("PUT", "/me/player/pause")

    def next(self):
        self._request("POST", "/me/player/next")

    def previous(self):
        self._request("POST", "/me/player/previous")

    def seek(self, ms):
        self._request("PUT", "/me/player/seek", {"position_ms": int(ms)})

    def volume(self, percent):
        self._request("PUT", "/me/player/volume", {"volume_percent": int(percent)})

    def shuffle(self, on):
        self._request("PUT", "/me/player/shuffle", {"state": "true" if on else "false"})

    def repeat(self, mode):
        self._request("PUT", "/me/player/repeat", {"state": mode})

    def transfer(self, device_id):
        self._request("PUT", "/me/player", body={"device_ids": [device_id]})

    def image(self, url):
        try:
            r = self._session.get(url, timeout=10)
            r.raise_for_status()
            return r.content
        except requests.RequestException as exc:
            raise SpotifyError("Couldn't load artwork.") from exc
