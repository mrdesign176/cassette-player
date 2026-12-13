import http.server
import socketserver
import urllib.request
import urllib.parse
import json
import re
import os
import socket
import webbrowser
import subprocess
import shutil

PORT = 8765
PUBLIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"


def fetch_url(url, headers=None, timeout=6):
    hdrs = {"User-Agent": UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def search_nhaccuatui(q):
    results = []
    try:
        html = fetch_url(f"https://www.nhaccuatui.com/tim-kiem/bai-hat?q={urllib.parse.quote(q)}")
        links = re.findall(r'href="(https://www\.nhaccuatui\.com/bai-hat/[^"]+\.html)"[^>]*title="([^"]+)"', html)
        seen = set()
        for song_url, title in links:
            if song_url in seen:
                continue
            seen.add(song_url)
            try:
                page = fetch_url(song_url, timeout=4)
                xml_m = re.search(r'player\.peConfig\.xmlURL\s*=\s*"([^"]+)"', page)
                if xml_m:
                    xml_data = fetch_url(xml_m.group(1), headers={"Referer": song_url}, timeout=4)
                    loc_m = re.search(r'<location><!\[CDATA\[([^\]]+)\]\]></location>', xml_data)
                    cre_m = re.search(r'<creator><!\[CDATA\[([^\]]+)\]\]></creator>', xml_data)
                    if loc_m:
                        mp3_url = loc_m.group(1).strip()
                        artist = cre_m.group(1).strip() if cre_m else "NhacCuaTui"
                        results.append({
                            "tier": 1,
                            "title": f"{title.strip()} - {artist}",
                            "album": "NhacCuaTui Full",
                            "url": f"/api/stream?url={urllib.parse.quote(mp3_url)}&ref={urllib.parse.quote(song_url)}",
                            "source": "NhacCuaTui"
                        })
            except Exception:
                pass
            if len(results) >= 6:
                break
    except Exception:
        pass
    return results


def search_youtube(q):
    results = []
    try:
        html = fetch_url(f"https://www.youtube.com/results?search_query={urllib.parse.quote(q)}")
        m = re.search(r'var ytInitialData\s*=\s*(\{.+?\});\s*</script>', html)
        if not m:
            return results
        data = json.loads(m.group(1))
        secs = data.get("contents", {}).get("twoColumnSearchResultsRenderer", {}).get("primaryContents", {}).get("sectionListRenderer", {}).get("contents", [])
        for sec in secs:
            items = sec.get("itemSectionRenderer", {}).get("contents", [])
            for it in items:
                vr = it.get("videoRenderer")
                if not vr or not vr.get("videoId"):
                    continue
                title = "".join(r.get("text", "") for r in vr.get("title", {}).get("runs", [])) or "YouTube Video"
                author = "".join(r.get("text", "") for r in vr.get("ownerText", {}).get("runs", [])) or "YouTube"
                dur = vr.get("lengthText", {}).get("simpleText", "")
                results.append({
                    "tier": 2,
                    "title": title,
                    "album": f"{author} ({dur})" if dur else author,
                    "youtubeId": vr["videoId"],
                    "source": "YouTube (Ẩn hình)"
                })
                if len(results) >= 10:
                    return results
    except Exception:
        pass
    return results



def get_youtube_chapters(vid):
    chapters = []
    try:
        html = fetch_url(f"https://www.youtube.com/watch?v={urllib.parse.quote(vid)}")
        # 1. Official chapterRenderer markers
        for m in re.finditer(r'"timeRangeStartMillis"\s*:\s*(\d+)', html):
            sec = int(m.group(1)) // 1000
            if sec not in chapters:
                chapters.append(sec)
        # 2. Fallback: timestamps in shortDescription (e.g. 00:00, 04:15, 1:02:30)
        if len(chapters) < 2:
            dm = re.search(r'"shortDescription"\s*:\s*"((?:\\.|[^"\\])*)"', html)
            if dm:
                desc = json.loads(f'"{dm.group(1)}"')
                for tm in re.finditer(r'(?:^|\s)(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?=\s|$|-)', desc):
                    hh = int(tm.group(1) or 0)
                    mm = int(tm.group(2))
                    ss = int(tm.group(3))
                    if mm < 60 and ss < 60:
                        sec = hh * 3600 + mm * 60 + ss
                        if sec not in chapters:
                            chapters.append(sec)
        chapters = sorted(set(chapters))
        if chapters and chapters[0] > 5:
            chapters.insert(0, 0)
    except Exception:
        pass
    return chapters


class CassetteHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PUBLIC_DIR, **kwargs)

    def do_GET(self):
        if self.path == "/favicon.ico":
            self.path = "/icon.ico"
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/yt_chapters":
            qs = urllib.parse.parse_qs(parsed.query)
            vid = qs.get("id", [""])[0].strip()
            chs = get_youtube_chapters(vid) if vid else []
            body = json.dumps({"chapters": chs}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/search":
            qs = urllib.parse.parse_qs(parsed.query)
            q = qs.get("q", [""])[0].strip()
            tier = qs.get("tier", ["1"])[0]
            items = []
            if q:
                if tier == "1":
                    items = search_nhaccuatui(q)
                elif tier == "2":
                    items = search_youtube(q)
            body = json.dumps({"results": items}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/stream":
            qs = urllib.parse.parse_qs(parsed.query)
            target = qs.get("url", [""])[0]
            ref = qs.get("ref", ["https://www.nhaccuatui.com/"])[0]
            if not target.startswith("http"):
                self.send_error(400, "Invalid URL")
                return
            try:
                hdrs = {"User-Agent": UA, "Referer": ref}
                if "Range" in self.headers:
                    hdrs["Range"] = self.headers["Range"]
                req = urllib.request.Request(target, headers=hdrs)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    self.send_response(resp.status)
                    for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                        val = resp.getheader(h)
                        if val:
                            self.send_header(h, val)
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    while True:
                        chunk = resp.read(32768)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except Exception as e:
                self.send_error(502, str(e))
            return

        super().do_GET()


def get_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    lan_ip = get_lan_ip()
    print("=" * 60)
    print("CASSETTE TAPE PLAYER SERVER DANG CHAY!")
    print(f"  - Tren may tinh : http://localhost:{PORT}")
    print(f"  - Tren TV / DT  : http://{lan_ip}:{PORT}")
    print("=" * 60)
    def open_app_window(url):
        candidates = [
            shutil.which("msedge"),
            shutil.which("chrome"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ]
        for exe in candidates:
            if exe and os.path.exists(exe):
                try:
                    subprocess.Popen([exe, f"--app={url}", "--window-size=1120,660"])
                    return
                except Exception:
                    pass
        webbrowser.open(url)

    open_app_window(f"http://localhost:{PORT}")
    with socketserver.ThreadingTCPServer(("0.0.0.0", PORT), CassetteHandler) as httpd:
        httpd.serve_forever()
