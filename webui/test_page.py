"""Tests for the war-room page files (index.html, manifest, icons).

Run: cd ~/agent-war-room/webui && /usr/bin/python3 -m unittest test_page -v
Uses its own tiny mock server on a random port. Never touches the real server.
Run `python3 test_page.py serve [port]` to serve the page + mock API for a manual look.
"""
import http.server
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


SCENARIOS = {
    "yes": {
        "as_of": "12:54:10",
        "status": {
            "verdict": "yes", "headline": "Yes, they are working.", "reason": "Claude is changing files.",
            "jobs": [{"who": "Claude (lead job)", "branch": "lead/20261209-1251", "since": "12:51", "since_mins": 3,
                      "idle_mins": 0, "state": "working",
                      "last_line": {"time": "12:54", "name": "CLAUDE", "text": "Working on the timer."}}],
            "last_merge": {"time": "12:51", "name": "CLAUDE", "text": "merged PR 997"},
            "lead_today": {"used": 7, "max": 12}, "disk_free_gb": 25.3,
            "pause": {"night": False, "lead_off": False, "usage_limit_until": None, "agy_off": True,
                      "disk_low": False, "cap_reached": False},
            "checked": {"jobs": True, "disk": True},
        },
        "requests": {"available": True, "error": False, "hidden_older": 0,
                     "items": [{"id": "20261211-1", "task": "Improve the phone UI", "status": "in_progress",
                                "job": "lead/mobile", "attempts": 1}]},
        "needs": {"items": [{"id": "41", "time": "12:40", "name": "CLAUDE",
                             "text": "BOSS, may I make the repo public? Your call.",
                             "quote": "BOSS, may I make the repo public? Your call."}],
                  "hidden_older": 2, "note": "Finds questions by wording; check Chat too."},
    },
    "no": {
        "as_of": "23:10:00",
        "status": {
            "verdict": "no", "headline": "No, they are not working.", "reason": "Night pause until 07:00.",
            "jobs": [], "last_merge": None, "lead_today": {"used": 12, "max": 12}, "disk_free_gb": 5.0,
            "pause": {"night": True, "lead_off": True, "usage_limit_until": "08:15", "agy_off": False,
                      "disk_low": True, "cap_reached": True},
            "checked": {"jobs": True, "disk": True},
        },
        "requests": {"available": True, "error": False, "items": [], "hidden_older": 0},
        "needs": {"items": [], "hidden_older": 0, "note": "n"},
    },
    "unknown": {
        "as_of": "12:00:00",
        "status": {
            "verdict": "unknown", "headline": "Could not check.", "reason": "The job check timed out.",
            "jobs": [], "last_merge": None, "lead_today": {"used": 1, "max": 12}, "disk_free_gb": None,
            "pause": {"night": False, "lead_off": False, "usage_limit_until": None, "agy_off": False,
                      "disk_low": False, "cap_reached": False},
            "checked": {"jobs": False, "disk": False},
        },
        "requests": {"available": True, "error": False, "items": [], "hidden_older": 0},
        "needs": {"items": [], "hidden_older": 0, "note": "n"},
    },
}


class Mock(http.server.BaseHTTPRequestHandler):
    scenario = "yes"
    posts = []

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj), "application/json")

    def do_GET(self):
        path = self.path.split("?")[0]
        static = {"/": ("index.html", "text/html"), "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
                  "/icon-180.png": ("icon-180.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}
        if path in static:
            name, ct = static[path]
            with open(os.path.join(HERE, name), "rb") as f:
                return self._send(200, f.read(), ct)
        if path == "/api/overview":
            return self._json(SCENARIOS[Mock.scenario])
        if path == "/api/progress":
            return self._json({"items": [
                {"time": "12:51", "name": "CLAUDE", "kind": "merge", "ok": None, "text": "merged PR 997"},
                {"time": "12:50", "name": "TEST", "kind": "test", "ok": True, "text": "tests passed"}]})
        if path == "/api/plan":
            return self._json({"banner": "Keep going.", "items": [{"done": True, "text": "A"}, {"done": False, "text": "B"}],
                               "updated": "12:00"})
        if path == "/api/log":
            return self._json({"size": 1, "lines": ["[12:54] CLAUDE: hello BOSS", "[12:55] BOSS: hi"]})
        self._json({"error": "nope"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        if self.headers.get("X-Requested-With") != "warroom":
            return self._json({"error": "bad"}, 403)
        Mock.posts.append((self.path, json.loads(body or b"{}")))
        if self.path == "/api/control":
            return self._json({"ok": True, "message": "Paused."})
        self._json({"ok": True})


def start_mock(port=0):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class PageFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("index.html")

    def test_no_innerhtml(self):
        self.assertNotIn("innerHTML", self.html)
        self.assertNotIn("outerHTML", self.html)
        self.assertNotIn("insertAdjacentHTML", self.html)
        self.assertNotIn("document.write", self.html)

    def test_no_external_urls(self):
        self.assertIsNone(re.search(r"https?://", self.html))
        self.assertIsNone(re.search(r"<script[^>]+src=", self.html))

    def test_head_tags(self):
        h = self.html
        self.assertIn("viewport-fit=cover", h)
        self.assertIn('name="theme-color" content="#0b0f14"', h)
        self.assertIn('name="apple-mobile-web-app-capable" content="yes"', h)
        self.assertIn('name="apple-mobile-web-app-status-bar-style" content="black-translucent"', h)
        self.assertIn('name="apple-mobile-web-app-title" content="War room"', h)
        self.assertIn('rel="apple-touch-icon" href="/icon-180.png"', h)
        self.assertIn('rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials"', h)

    def test_three_tabs(self):
        tabs = re.findall(r'<button[^>]*data-tab="(\w+)"[^>]*>\s*([A-Za-z]+)', self.html)
        self.assertEqual([t[1] for t in tabs], ["Now", "Progress", "Chat"])

    def test_requests_panel_and_accessible_controls(self):
        # Ported from 42e82fd, adapted to v3: the old commit's progress-row
        # button/checkmark asserts and its 4px-button assert are not ported,
        # because v3 replaced them (word stamps on div rows; 3px in the v3
        # layer over the unchanged base rule asserted by the phone test).
        h = self.html
        self.assertIn('id="requests"', h)
        self.assertIn("'Your requests'", h)
        self.assertIn('aria-controls="v-chat"', h)
        self.assertIn('aria-labelledby="stitle"', h)
        self.assertIn("el('button','ll'", h)
        self.assertIn("setAttribute('aria-expanded'", h)
        self.assertIn("e.key==='Escape'", h)
        self.assertIn("Connection lost - showing older messages.", h)
        self.assertIn("pointer-events:none", h)
        self.assertIn("renderCard();renderRequests();renderNeeds()", h)
        self.assertIn("'Working':'Waiting'", h)

    def test_old_quick_buttons_removed(self):
        self.assertNotIn("/api/cmd", self.html)
        self.assertNotIn('data-cmd', self.html)

    def test_text_at_least_17px(self):
        for m in re.finditer(r"font-size:\s*(\d+(?:\.\d+)?)px", self.html):
            self.assertGreaterEqual(float(m.group(1)), 17, m.group(0))

    def test_phone_rules_from_the_frontend_skill(self):
        h = self.html
        # zoom stays allowed
        self.assertNotRegex(h, r"user-scalable\s*=\s*no|maximum-scale")
        # every button is at least 44px tall (tabs 56px, send 48px)
        self.assertIn("button{font:inherit;color:var(--fg);background:var(--card);border:1px solid var(--line);border-radius:12px;min-height:44px", h)
        for m in re.finditer(r"min-height:\s*(\d+)px", h):
            if "button" in h[max(0, m.start() - 80):m.start()]:
                self.assertGreaterEqual(int(m.group(1)), 44, m.group(0))
        # text boxes inherit the 17px page font (iOS zooms below 16px)
        for sel in ("#txt{", "#sheet textarea{"):
            self.assertRegex(h[h.index(sel):h.index(sel) + 200], r"font:inherit")
        # every text box has a spoken label
        for ta in re.findall(r"<textarea[^>]*>", h):
            self.assertIn("aria-label", ta)
        self.assertIn("setAttribute('aria-label','Your reply')", h)
        # bottom tab bar stays clear of the iPhone home bar
        self.assertIn("padding-bottom:env(safe-area-inset-bottom)", h)
        # a tap answers at once and does not flash grey (no double-tap zoom delay); pinch still zooms
        self.assertRegex(h, r"button,\s*\.ll,\s*\.prow\{[^}]*touch-action:\s*manipulation")
        self.assertIn("-webkit-tap-highlight-color:transparent", h)

    def test_posts_use_required_header_and_exact_answers(self):
        self.assertIn("'X-Requested-With':'warroom'", self.html)
        self.assertIn("'Re \"'+it.quote+'\": '+word", self.html)

    def test_login_has_icon_tags(self):
        login = read("login.html")
        self.assertIn("/icon-180.png", login)
        self.assertNotIn("innerHTML", login)

    def test_manifest(self):
        m = json.loads(read("manifest.webmanifest"))
        self.assertEqual(m["name"], "War room")
        self.assertEqual(m["short_name"], "War room")
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["background_color"], "#0b0f14")
        self.assertEqual(m["theme_color"], "#0b0f14")
        self.assertEqual(m["start_url"], "/")
        self.assertEqual(sorted(i["sizes"] for i in m["icons"]), ["180x180", "512x512"])
        for i in m["icons"]:
            self.assertEqual(i["type"], "image/png")
            self.assertTrue(os.path.exists(os.path.join(HERE, i["src"].lstrip("/"))))

    def test_icons_are_valid_pngs(self):
        for name, size in (("icon-180.png", 180), ("icon-512.png", 512)):
            with open(os.path.join(HERE, name), "rb") as f:
                data = f.read()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", name)
            self.assertEqual(data[12:16], b"IHDR")
            w, h = struct.unpack(">II", data[16:24])
            self.assertEqual((w, h), (size, size), name)

    def test_no_throwaway_icon_script_left(self):
        self.assertFalse([f for f in os.listdir(HERE) if f.startswith("mkicon")])

    def test_script_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed: cannot syntax-check the inline script")
        scripts = re.findall(r"<script>(.*?)</script>", self.html, re.S)
        self.assertEqual(len(scripts), 1)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "page.js")
            with open(p, "w", encoding="utf-8") as f:
                f.write(scripts[0])
            r = subprocess.run([node, "--check", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class CallUI(unittest.TestCase):
    """Steps 1 to 2 of the voice-call plan: the call screen is safe on a phone.

    The mic opens only while the talk button is held. When a turn ends, its
    final caption text goes to /api/voice-ask (never the Chat tab) and the
    short reply is shown as a caption and spoken in one picked voice.
    """

    @classmethod
    def setUpClass(cls):
        cls.html = read("index.html")
        start = cls.html.find("/* ---- Call")
        end = cls.html.find("/* ---- start ---- */")
        cls.js = cls.html[start:end] if 0 <= start < end else ""

    def css(self, sel):
        m = re.search(re.escape(sel) + r"\{([^}]*)\}", self.html)
        self.assertIsNotNone(m, sel)
        return m.group(1)

    def test_call_button_opens_the_call_screen(self):
        self.assertRegex(self.html, r'<button[^>]*id="b-call"[^>]*>Call</button>')
        self.assertIn('id="callview"', self.html)
        self.assertIn("$('b-call').addEventListener('click',openCall)", self.js)
        self.assertIn("callView.hidden=false", self.js)

    def test_push_to_talk_is_the_default_and_the_only_way_the_mic_opens(self):
        self.assertRegex(self.html, r'<button[^>]*id="talk"[^>]*>Hold to talk</button>')
        self.assertIn('aria-pressed="false"', self.html)
        self.assertIn("addEventListener('pointerdown'", self.js)
        for ev in ("pointerup", "pointercancel"):
            self.assertIn("'%s'" % ev, self.js)
        self.assertIn("micStop(false)", self.js)
        self.assertIn("rec.start()", self.js)
        # opening the call never starts the mic: only holding the button does
        open_fn = self.js[self.js.index("function openCall"):self.js.index("function endCall")]
        self.assertNotIn("rec.start", open_fn)
        self.assertNotIn("startTalk", open_fn)

    def test_captions_region_and_graceful_fallback(self):
        self.assertRegex(self.html, r'id="captions"[^>]*aria-live="polite"')
        self.assertIn("SpeechRecognition", self.html)
        self.assertIn("webkitSpeechRecognition", self.html)
        self.assertIn("interimResults=true", self.js)
        self.assertIn("rec.onresult", self.js)
        self.assertIn("Live captions are not available in this browser", self.html)

    def test_hang_up_ends_the_call_and_turns_the_mic_off(self):
        self.assertRegex(self.html, r'<button[^>]*id="hangup"[^>]*>Hang up</button>')
        self.assertIn("$('hangup').addEventListener('click',endCall)", self.js)
        end_fn = self.js[self.js.index("function endCall"):]
        self.assertIn("micStop(true)", end_fn)
        self.assertIn("callView.hidden=true", end_fn)
        self.assertIn("rec.abort()", self.js)

    def test_call_buttons_are_thumb_sized(self):
        for sel in ("#talk", "#hangup"):
            m = re.search(r"min-height:\s*(\d+)px", self.css(sel))
            self.assertIsNotNone(m, sel)
            self.assertGreaterEqual(int(m.group(1)), 44, sel)
        # the page-wide button rule keeps the tap instant, not a double-tap zoom
        self.assertIn("touch-action:manipulation", self.html)

    def test_final_captions_are_sent_to_the_voice_route_not_the_chat_tab(self):
        self.assertIn("api('/api/voice-ask'", self.js)
        self.assertIn("turnText+=(turnText?' ':'')+t", self.js)
        # one request per turn: finals collected while the button is held go on release
        self.assertIn("if(!abort)sendTurn();", self.js)
        self.assertIn("else if(turnText)sendTurn();", self.js)
        self.assertIn("function sendTurn()", self.js)
        for bad in ("postLine(", "/api/post"):
            self.assertNotIn(bad, self.js, bad)

    def test_reply_is_shown_and_spoken_in_one_picked_voice(self):
        self.assertIn("setCallStatus('Thinking...')", self.js)
        self.assertIn("capAdd(ans).className='cap ans'", self.js)
        self.assertIn("SpeechSynthesisUtterance", self.js)
        self.assertIn("window.speechSynthesis.speak(u)", self.js)
        self.assertIn("function pickVoice()", self.js)
        pick = self.js[self.js.index("function pickVoice"):self.js.index("function speakReply")]
        # a South African English voice is picked first, then any English voice
        self.assertLess(pick.index("en[-_]ZA"), pick.index("/^en/"))
        self.assertIn("u.voice=v", self.js)

    def test_mic_stays_off_while_thinking_or_speaking(self):
        start = self.js[self.js.index("function startTalk"):self.js.index("function openCall")]
        self.assertIn("if(speaking)", start)
        self.assertIn("if(thinking)", start)
        # both gates come before the recognition is started
        self.assertLess(start.index("if(speaking)"), start.index("rec.start()"))

    def test_hang_up_stops_speech_and_drops_a_late_reply(self):
        end_fn = self.js[self.js.index("function endCall"):]
        self.assertIn("speechSynthesis.cancel()", end_fn)
        self.assertIn("callToken++", end_fn)
        self.assertIn("token!==callToken", self.js)

    def test_reply_errors_are_shown_not_spoken(self):
        self.assertIn("setCallStatus((r.j&&r.j.error)||'No reply. Please try again.')", self.js)
        self.assertIn("Could not reach the Mac for a reply", self.js)

    def test_no_proof_wording_on_the_page(self):
        for name in ("index.html", "login.html"):
            self.assertIsNone(re.search(r"proof", read(name), re.I), name)


class MockServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = start_mock()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.status, r.headers.get("Content-Type"), r.read()

    def test_static_served(self):
        st, ct, body = self.get("/")
        self.assertEqual(st, 200)
        self.assertIn(b"War room", body)
        self.assertEqual(self.get("/manifest.webmanifest")[1], "application/manifest+json")
        self.assertEqual(self.get("/icon-180.png")[1], "image/png")

    def test_overview_scenarios_have_the_fields_the_page_reads(self):
        for name in ("yes", "no", "unknown"):
            Mock.scenario = name
            _, _, body = self.get("/api/overview")
            j = json.loads(body)
            s = j["status"]
            self.assertIn(s["verdict"], ("yes", "no", "unknown"))
            for k in ("headline", "reason", "jobs", "last_merge", "lead_today", "disk_free_gb", "pause", "checked"):
                self.assertIn(k, s)
            for k in ("night", "lead_off", "usage_limit_until", "agy_off", "disk_low", "cap_reached"):
                self.assertIn(k, s["pause"])
            for k in ("items", "hidden_older", "note"):
                self.assertIn(k, j["needs"])
            for k in ("available", "error", "items", "hidden_older"):
                self.assertIn(k, j["requests"])
        Mock.scenario = "yes"

    def test_page_reads_only_known_api_paths(self):
        paths = set(re.findall(r"'(/api/[a-z-]+)", read("index.html")))
        self.assertEqual(paths, {"/api/overview", "/api/control", "/api/plan", "/api/progress", "/api/log", "/api/post",
                                 "/api/presets", "/api/setup", "/api/preset", "/api/keys", "/api/voice-ask"})


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        port = int(sys.argv[2]) if len(sys.argv) > 2 else 8799
        Mock.scenario = sys.argv[3] if len(sys.argv) > 3 else "yes"
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Mock)
        print("mock on http://127.0.0.1:%d (scenario %s)" % (port, Mock.scenario))
        srv.serve_forever()
    else:
        unittest.main()
