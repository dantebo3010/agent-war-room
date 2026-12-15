"""Tests for the war-room web page. Run: /usr/bin/python3 -m unittest -v   (in this folder).
Uses a temp log, temp post stub, temp password file and temp state dir. Never touches the real war room."""
import atexit, datetime, http.client, json, os, re, shutil, socket, subprocess, sys, tempfile, time, unittest
import unittest.mock, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))

# In-process unit tests import server.py with every path pointed into one temp tree (env overrides only).
UNIT = tempfile.mkdtemp(prefix="warroom-unit-")
atexit.register(shutil.rmtree, UNIT, True)
os.makedirs(os.path.join(UNIT, ".watchdog-state"))
U_LOG, U_POST, U_LEAD, U_ACT, U_FREE = [os.path.join(UNIT, n) for n in
                                       ("WARROOM.log", "post.sh", "lead.sh", "activity.sh", "free-ask.sh")]
os.environ.update(BUS_DIR=UNIT, WARROOM_LOG=U_LOG, POST_SH=U_POST, PLAN_FILE=os.path.join(UNIT, "plan.md"),
                  WEBUI_STATE_DIR=os.path.join(UNIT, "state"), LEAD_SH=U_LEAD, ACTIVITY_SH=U_ACT,
                  WEBUI_PASSWORD_FILE=os.path.join(UNIT, "no-password"), WAKE_SH=os.path.join(UNIT, "wake.sh"),
                  FREE_ASK_SH=U_FREE,
                  SETUP_SH=os.path.join(HERE, "..", "setup.sh"), AWR_KEYS_DIR=os.path.join(UNIT, "keys"))
os.makedirs(os.path.join(UNIT, "keys"), mode=0o700, exist_ok=True)
os.environ.pop("LEAD_MAX_DAY", None)
os.environ.pop("TEST_NOW", None)
os.makedirs(os.path.join(UNIT, "state"))
sys.path.insert(0, HERE)
import server  # noqa: E402

POST_STUB = '#!/bin/zsh\nprint -r -- "[$(date +%H:%M)] $1: $2" >> "$WARROOM_LOG"\n'
PNG = b"\x89PNG\r\n\x1a\nfake"
PASSWORD = "correct horse test"
H = {"X-Requested-With": "warroom"}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def call(port, method, path, body=None, headers=None, cookie=None):
    h = dict(headers or {})
    if cookie:
        h["Cookie"] = cookie
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, method=method, headers=h)
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def js(raw):
    return json.loads(raw.decode())


class Base(unittest.TestCase):
    password = PASSWORD

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="warroom-test-")
        cls.log = os.path.join(cls.tmp, "WARROOM.log")
        cls.state = os.path.join(cls.tmp, "state")
        cls.pwfile = os.path.join(cls.tmp, "pw")
        cls.plan = os.path.join(cls.tmp, "plan.md")
        cls.post_sh = os.path.join(cls.tmp, "post.sh")
        cls.wake_sh = os.path.join(cls.tmp, "wake.sh")
        cls.free_sh = os.path.join(cls.tmp, "free-ask.sh")
        cls.voice_prompt_file = os.path.join(cls.tmp, "voice-prompt.txt")
        cls.wd = os.path.join(cls.tmp, ".watchdog-state")
        cls.starts = os.path.join(cls.wd, "lead-starts.log")
        cls.lead_sh = os.path.join(cls.tmp, "lead.sh")
        cls.act_sh = os.path.join(cls.tmp, "activity.sh")
        cls.status_txt = os.path.join(cls.tmp, "status.txt")
        cls.keys_dir = os.path.join(cls.tmp, "keys")
        os.makedirs(cls.keys_dir, mode=0o700, exist_ok=True)
        os.makedirs(cls.wd)
        # a private copy of the server + pages, so the static files can be faked
        cls.app = os.path.join(cls.tmp, "app")
        os.makedirs(cls.app)
        for n in ("server.py", "login.html", "index.html"):
            if os.path.exists(os.path.join(HERE, n)):
                shutil.copy(os.path.join(HERE, n), cls.app)
        with open(os.path.join(cls.app, "manifest.webmanifest"), "w") as f:
            f.write('{"name":"x"}')
        for n in ("icon-180.png", "icon-512.png"):
            with open(os.path.join(cls.app, n), "wb") as f:
                f.write(PNG)
        with open(cls.post_sh, "w") as f:
            f.write(POST_STUB)
        os.chmod(cls.post_sh, 0o755)
        with open(cls.lead_sh, "w") as f:
            f.write('#!/bin/zsh\nprint -r -- "kick=$LEAD_BOSS_KICK prio=$(cat %s/boss-priority 2>/dev/null)" > %s/kick.txt\n'
                    'print -r -- "$(date +%%Y-%%m-%%d\ %%H:%%M) $(date +%%s) mcp:stub lead/stub" >> %s\n' % (cls.wd, cls.tmp, cls.starts))
        os.chmod(cls.lead_sh, 0o755)
        with open(cls.act_sh, "w") as f:
            f.write('claude_status() { cat %s }\n' % cls.status_txt)
        with open(cls.status_txt, "w") as f:
            f.write("mcp:1 lead/stubjob working 120\n")
        with open(cls.wake_sh, "w") as f:
            f.write("echo stub status ok\n")
        with open(cls.free_sh, "w") as f:
            f.write("#!/bin/zsh\ncat > %s\nprint -r -- 'One answer. Two answer. Three answer. Four answer.'\n"
                    % cls.voice_prompt_file)
        os.chmod(cls.free_sh, 0o755)
        with open(cls.plan, "w") as f:
            f.write("# Plan\nstep one\n")
        with open(cls.log, "wb") as f:
            for i in range(300):
                f.write(("[10:%02d] CLAUDE: line %d\n" % (i % 60, i)).encode())
            f.write(b"[11:00] OPERATOR: bad bytes \xff\xfe here\n")
        if cls.password is not None:
            with open(cls.pwfile, "w") as f:
                f.write(cls.password + "\n")
        cls.port = free_port()
        env = dict(os.environ, WARROOM_LOG=cls.log, POST_SH=cls.post_sh, WAKE_SH=cls.wake_sh, FREE_ASK_SH=cls.free_sh, PLAN_FILE=cls.plan,
                   WEBUI_PORT=str(cls.port), WEBUI_PASSWORD_FILE=cls.pwfile, WEBUI_STATE_DIR=cls.state,
                   BUS_DIR=cls.tmp, LEAD_SH=cls.lead_sh, ACTIVITY_SH=cls.act_sh,
                   SETUP_SH=os.path.join(HERE, "..", "setup.sh"), AWR_KEYS_DIR=cls.keys_dir)
        env.pop("TEST_NOW", None)
        cls.proc = subprocess.Popen([sys.executable, os.path.join(cls.app, "server.py")], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def conn(self):
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)

    def login(self):
        code, _, hd = call(self.port, "POST", "/login", {"password": PASSWORD}, H)
        self.assertEqual(code, 200)
        return hd["Set-Cookie"].split(";")[0]


class TestWithLogin(Base):
    def test_no_cookie_api_401(self):
        code, body, _ = call(self.port, "GET", "/api/log")
        self.assertEqual(code, 401)
        self.assertIn("error", js(body))
        code, body, _ = call(self.port, "POST", "/api/post", {"text": "x"}, H)
        self.assertEqual(code, 401)

    def test_no_cookie_page_is_login(self):
        code, body, _ = call(self.port, "GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"Sign in", body)
        self.assertNotIn(b"/api/post", body)
        code, body, _ = call(self.port, "GET", "/login-page")
        self.assertEqual(code, 200)
        self.assertIn(b'autocomplete="current-password"', body)

    def test_wrong_then_right_password(self):
        code, _, hd = call(self.port, "POST", "/login", {"password": "nope"}, H)
        self.assertEqual(code, 401)
        self.assertIsNone(hd["Set-Cookie"])
        cookie = self.login()
        _, _, hd = call(self.port, "POST", "/login", {"password": PASSWORD}, H)
        flags = hd["Set-Cookie"]
        for f in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=2592000"):
            self.assertIn(f, flags)
        self.assertNotIn("Secure", flags)
        _, _, hd = call(self.port, "POST", "/login", {"password": PASSWORD}, dict(H, **{"X-Forwarded-Proto": "https"}))
        self.assertIn("Secure", hd["Set-Cookie"])
        code, body, _ = call(self.port, "GET", "/", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertIn(b"War room", body)
        code, body, _ = call(self.port, "GET", "/api/log?n=3", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(len(js(body)["lines"]), 3)

    def test_forged_cookie_rejected(self):
        code, _, _ = call(self.port, "GET", "/api/log", cookie="warroom_session=1999999999.abc.deadbeef")
        self.assertEqual(code, 401)

    def test_session_survives_restart_secret(self):
        # The secret file is persisted with mode 600.
        mode = os.stat(os.path.join(self.state, ".secret")).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_csrf_header_required(self):
        cookie = self.login()
        code, _, _ = call(self.port, "POST", "/api/post", {"text": "x"}, None, cookie)
        self.assertEqual(code, 403)
        code, _, _ = call(self.port, "POST", "/login", {"password": PASSWORD})
        self.assertEqual(code, 403)

    def test_log_tail(self):
        cookie = self.login()
        code, body, _ = call(self.port, "GET", "/api/log", cookie=cookie)
        d = js(body)
        self.assertEqual(len(d["lines"]), 200)
        self.assertIn("bad bytes", d["lines"][-1])
        self.assertEqual(d["size"], os.path.getsize(self.log))
        d = js(call(self.port, "GET", "/api/log?n=5", cookie=cookie)[1])
        self.assertEqual(len(d["lines"]), 5)
        self.assertIn("line 298", d["lines"][-3])
        d = js(call(self.port, "GET", "/api/log?n=99999", cookie=cookie)[1])
        self.assertEqual(len(d["lines"]), 500 if 301 > 500 else 301)
        d = js(call(self.port, "GET", "/api/log?since=%d" % d["size"], cookie=cookie)[1])
        self.assertTrue(d.get("unchanged"))

    def test_post_flow(self):
        cookie = self.login()
        code, body, _ = call(self.port, "POST", "/api/post", {"text": "hello\nthere\r\n  boss"}, H, cookie)
        self.assertEqual((code, js(body)), (200, {"ok": True}))
        with open(self.log, errors="replace") as f:
            last = f.read().strip().split("\n")[-1]
        self.assertRegex(last, r"^\[\d\d:\d\d\] BOSS: hello there boss$")
        for bad in ({"text": ""}, {"text": "  \n \t "}, {}, {"text": 5}):
            code, _, _ = call(self.port, "POST", "/api/post", bad, H, cookie)
            self.assertEqual(code, 400, bad)
        call(self.port, "POST", "/api/post", {"text": "a" * 5000}, H, cookie)
        with open(self.log, errors="replace") as f:
            last = f.read().strip().split("\n")[-1]
        self.assertEqual(len(last), len("[10:00] BOSS: ") + 2000)

    def test_cmd(self):
        cookie = self.login()
        for cmd, want in (("status", "stub status ok"), ("plan", "step one"), ("last", "line")):
            code, body, _ = call(self.port, "POST", "/api/cmd", {"cmd": cmd}, H, cookie)
            self.assertEqual(code, 200)
            self.assertIn(want, js(body)["text"])
        for bad in ("rm", "", None, 5):
            code, _, _ = call(self.port, "POST", "/api/cmd", {"cmd": bad}, H, cookie)
            self.assertEqual(code, 400)

    def test_team_endpoints(self):
        cookie = self.login()
        code, body, _ = call(self.port, "GET", "/api/presets", cookie=cookie)
        self.assertEqual(code, 200)
        ids = {p["id"] for p in js(body)["presets"]}
        self.assertEqual(ids, {"zero-dollar", "budget", "heavyweight", "student-teacher"})
        code, body, _ = call(self.port, "GET", "/api/setup", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertIn("keys", js(body))
        code, body, _ = call(self.port, "POST", "/api/preset", {"id": "zero-dollar", "dry_run": True}, H, cookie)
        self.assertEqual(code, 200)
        self.assertEqual(js(body)["tiers"][:1], ["oc-free"])
        secret = "test-key-value-123"
        code, body, _ = call(self.port, "POST", "/api/keys", {"name": "gemini-key", "value": secret}, H, cookie)
        self.assertEqual(code, 200)
        self.assertNotIn(secret.encode(), body)
        path = os.path.join(self.keys_dir, "gemini-key")
        with open(path) as f:
            self.assertEqual(f.read().strip(), secret)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        code, body, _ = call(self.port, "GET", "/api/setup", cookie=cookie)
        self.assertEqual(js(body)["keys"]["gemini-key"], "set")
        self.assertEqual(call(self.port, "POST", "/api/keys", {"name": "../evil", "value": "x"}, H, cookie)[0], 400)
        self.assertEqual(call(self.port, "POST", "/api/preset", {"id": "nope"}, H, cookie)[0], 400)
        with open(os.path.join(self.state, "server.log"), errors="replace") as f:
            self.assertNotIn(secret, f.read())

    # ----- keep-alive regression: early returns must swallow the request body -----
    def _same_conn(self, first_req, want_first):
        c = self.conn()
        try:
            c.request(*first_req[:2], **first_req[2])
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, want_first)
            self.assertFalse(r.will_close, "connection must stay open")
            sock = c.sock
            c.request("GET", "/login.html")
            r = c.getresponse()
            body = r.read()
            self.assertEqual(r.status, 200)
            self.assertIn(b"Sign in", body)
            self.assertIs(c.sock, sock, "second request must reuse the same connection")
        finally:
            c.close()

    def test_keepalive_after_401(self):
        body = json.dumps({"text": "x" * 300})
        self._same_conn(("POST", "/api/post", {"body": body, "headers": dict(H, **{"Content-Type": "application/json"})}), 401)

    def test_keepalive_after_403(self):
        body = json.dumps({"text": "x" * 300})
        self._same_conn(("POST", "/api/post", {"body": body, "headers": {"Content-Type": "application/json"}}), 403)

    def test_keepalive_after_404(self):
        cookie = self.login()
        body = json.dumps({"x": "y" * 300})
        self._same_conn(("POST", "/api/nothing", {"body": body, "headers": dict(H, Cookie=cookie)}), 404)

    def test_keepalive_after_get_401_and_404(self):
        c = self.conn()
        try:
            cookie = self.login()
            c.request("GET", "/api/log", body=b"junk-body-bytes", headers={"Content-Length": "15"})
            r = c.getresponse(); r.read()
            self.assertEqual(r.status, 401)
            c.request("GET", "/nope", body=b"junk-body-bytes", headers={"Cookie": cookie})
            r = c.getresponse(); r.read()
            self.assertEqual(r.status, 404)
            c.request("GET", "/api/log?n=1", headers={"Cookie": cookie})
            r = c.getresponse(); r.read()
            self.assertEqual(r.status, 200)
        finally:
            c.close()

    def test_oversize_body_closes_connection(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            s.sendall(b"POST /api/post HTTP/1.1\r\nHost: x\r\nX-Requested-With: warroom\r\nContent-Length: 30000\r\n\r\n")
            data = s.recv(4096).lower()
            self.assertIn(b" 401 ", data.split(b"\r\n")[0] + b" ")
            self.assertIn(b"connection: close", data)
        finally:
            s.close()

    # ----- static, overview, control over HTTP -----
    def test_static_routes_need_no_cookie(self):
        code, body, hd = call(self.port, "GET", "/manifest.webmanifest")
        self.assertEqual(code, 200)
        self.assertEqual(hd["Content-Type"], "application/manifest+json")
        self.assertEqual(hd["Cache-Control"], "public, max-age=3600")
        self.assertIn("img-src 'self' data:", hd["Content-Security-Policy"])
        self.assertIn("manifest-src 'self'", hd["Content-Security-Policy"])
        for n in ("/icon-180.png", "/icon-512.png"):
            code, body, hd = call(self.port, "GET", n)
            self.assertEqual((code, hd["Content-Type"], hd["Cache-Control"], body[:4]),
                             (200, "image/png", "public, max-age=3600", b"\x89PNG"))
        code, _, hd = call(self.port, "GET", "/login.html")
        self.assertEqual(code, 200)
        os.remove(os.path.join(self.app, "icon-512.png"))
        try:
            self.assertEqual(call(self.port, "GET", "/icon-512.png")[0], 404)
        finally:
            with open(os.path.join(self.app, "icon-512.png"), "wb") as f:
                f.write(PNG)

    def test_new_api_routes_need_cookie(self):
        try:
            os.remove(self.voice_prompt_file)
        except OSError:
            pass
        for path in ("/api/overview", "/api/progress", "/api/plan"):
            code, body, _ = call(self.port, "GET", path)
            self.assertEqual(code, 401, path)
            self.assertIn("error", js(body))
        code, _, _ = call(self.port, "POST", "/api/control", {"action": "pause"}, H)
        self.assertEqual(code, 401)
        code, _, _ = call(self.port, "POST", "/api/voice-ask", {"text": "are logged out posts answered"}, H)
        self.assertEqual(code, 401)
        self.assertFalse(os.path.exists(self.voice_prompt_file))

    def test_voice_ask_route_returns_a_short_reply_from_the_free_model_stub(self):
        try:
            os.remove(self.voice_prompt_file)
        except OSError:
            pass
        cookie = self.login()
        # the route needs the page's header as well as the session cookie
        code, _, _ = call(self.port, "POST", "/api/voice-ask", {"text": "hi"}, None, cookie)
        self.assertEqual(code, 403)
        # blank or non-string caption text is refused before any model is called
        for bad in ({"text": "  \n "}, {"text": 7}, {}):
            code, body, _ = call(self.port, "POST", "/api/voice-ask", bad, H, cookie)
            self.assertEqual(code, 400, bad)
            self.assertIn("error", js(body))
        self.assertFalse(os.path.exists(self.voice_prompt_file))
        code, body, _ = call(self.port, "POST", "/api/voice-ask", {"text": "are the tests green\nreally?"}, H, cookie)
        self.assertEqual(code, 200)
        # the stub answers in four sentences; the route keeps at most three
        self.assertEqual(js(body), {"reply": "One answer. Two answer. Three answer."})
        with open(self.voice_prompt_file) as f:
            prompt = f.read()
        self.assertIn("1 to 3 short sentences", prompt)
        self.assertIn("Question: are the tests green really?", prompt)
        # what was asked must not land in the server log (method, path and status only)
        with open(os.path.join(self.state, "server.log"), errors="replace") as f:
            self.assertNotIn("are the tests green", f.read())

    def test_overview_http_shape(self):
        cookie = self.login()
        d = None
        for _ in range(60):  # first refresh runs at start-up
            d = js(call(self.port, "GET", "/api/overview", cookie=cookie)[1])
            if d["status"]["checked"]["jobs"]:
                break
            time.sleep(0.2)
        st = d["status"]
        self.assertEqual((st["verdict"], st["headline"]), ("yes", "Yes, they are working."))
        self.assertEqual(st["jobs"][0]["branch"], "lead/stubjob")
        self.assertEqual(st["jobs"][0]["idle_mins"], 2)
        self.assertEqual(set(st["pause"]), {"night", "lead_off", "usage_limit_until", "agy_off", "disk_low", "cap_reached"})
        self.assertEqual(set(d["needs"]), {"items", "hidden_older", "note"})
        self.assertEqual(set(d["requests"]), {"available", "error", "items", "hidden_older"})
        self.assertFalse(d["requests"]["available"])
        self.assertRegex(d["as_of"], r"^\d\d:\d\d:\d\d$")
        d = js(call(self.port, "GET", "/api/progress?n=3", cookie=cookie)[1])
        self.assertLessEqual(len(d["items"]), 3)
        d = js(call(self.port, "GET", "/api/plan", cookie=cookie)[1])
        self.assertEqual(d["items"], [{"done": False, "text": "step one"}])
        self.assertRegex(d["updated"], r"^\d\d:\d\d$")

    def test_control_http_pause_resume_nudge(self):
        cookie = self.login()
        off = os.path.join(self.tmp, "LEAD_OFF")
        d = js(call(self.port, "POST", "/api/control", {"action": "pause"}, H, cookie)[1])
        self.assertTrue(d["ok"])
        self.assertTrue(os.path.exists(off))
        d = js(call(self.port, "POST", "/api/control", {"action": "resume"}, H, cookie)[1])
        self.assertEqual(d["message"][:7], "Resumed")
        self.assertFalse(os.path.exists(off))
        self.assertEqual(call(self.port, "POST", "/api/control", {"action": "rm -rf"}, H, cookie)[0], 400)
        d = js(call(self.port, "POST", "/api/control", {"action": "nudge"}, H, cookie)[1])
        self.assertEqual(d, {"ok": True, "message": "Started a new lead job right away."})
        with open(os.path.join(self.tmp, "kick.txt")) as f:
            self.assertIn("kick=1 prio=Keep going please", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.wd, "boss-priority")))
        d = js(call(self.port, "POST", "/api/control", {"action": "nudge"}, H, cookie)[1])
        self.assertFalse(d["ok"])
        with open(self.log, "rb") as f:
            data = f.read()
        self.assertEqual(data.count(b"BOSS: Keep going please"), 1)
        with open(self.log, "wb") as f:  # put the shared log back for the other tests
            f.write(data[:data.index(b"[", data.rindex(b"\xfe here\n"))])

    def test_old_cookie_from_other_password_is_401_json(self):
        cookie = self.login()
        self.assertEqual(call(self.port, "GET", "/api/overview", cookie=cookie)[0], 200)
        with open(self.pwfile, "w") as f:
            f.write("a different password\n")
        try:
            code, body, hd = call(self.port, "GET", "/api/overview", cookie=cookie)
            self.assertEqual(code, 401)
            self.assertIn("application/json", hd["Content-Type"])
            self.assertIn("error", js(body))
        finally:
            with open(self.pwfile, "w") as f:
                f.write(PASSWORD + "\n")

    def test_zz_rate_limit(self):
        # Runs last (name order): five wrong tries, then 429 even for the right password.
        codes = [call(self.port, "POST", "/login", {"password": "bad%d" % i}, H)[0] for i in range(8)]
        self.assertIn(429, codes)
        self.assertEqual(codes[0], 401)
        code, _, _ = call(self.port, "POST", "/login", {"password": PASSWORD}, H)
        self.assertEqual(code, 429)
        # keep-alive after a 429 with a body
        self._same_conn(("POST", "/login", {"body": json.dumps({"password": "z" * 300}), "headers": H}), 429)

    def test_bound_to_loopback_only(self):
        out = subprocess.run(["lsof", "-nP", "-a", "-p", str(self.proc.pid), "-iTCP", "-sTCP:LISTEN"],
                             stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertIn("127.0.0.1:%d" % self.port, out)
        self.assertNotIn("*:%d" % self.port, out)
        self.assertNotIn("0.0.0.0", out)

    def test_server_log_has_no_secrets(self):
        self.login()
        call(self.port, "POST", "/api/post", {"text": "needle-in-body"}, H, self.login())
        with open(os.path.join(self.state, "server.log")) as f:
            text = f.read()
        self.assertNotIn("needle-in-body", text)
        self.assertNotIn(PASSWORD, text)
        self.assertNotIn("warroom_session", text)
        self.assertIn("POST /api/post 200", text)


class TestNoPassword(Base):
    password = None

    def test_runs_without_login(self):
        code, body, _ = call(self.port, "GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"War room", body)
        code, _, _ = call(self.port, "GET", "/api/log")
        self.assertEqual(code, 200)
        with open(os.path.join(self.state, "server.log")) as f:
            self.assertIn("NO PASSWORD FILE", f.read())


def L(*lines):
    return list(lines)


def write(path, text, mode=None):
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


class TestPort(unittest.TestCase):
    def test_invalid_port_logs_and_exits_without_starting(self):
        for value in ("abc", "0", "65536"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as state:
                env = dict(os.environ, WEBUI_PORT=value, WEBUI_STATE_DIR=state)
                result = subprocess.run(
                    [sys.executable, os.path.join(HERE, "server.py")],
                    env=env, capture_output=True, text=True, timeout=3,
                )
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("WEBUI_PORT", result.stderr)
                self.assertFalse(os.path.exists(os.path.join(state, "server.pid")))
                with open(os.path.join(state, "server.log")) as log:
                    self.assertIn("WEBUI_PORT", log.read())

    def test_valid_port_values(self):
        for value, expected in (("8787", 8787), ("1", 1), ("65535", 65535)):
            with self.subTest(value=value):
                self.assertEqual(server.parse_port(value), expected)


class TestPure(unittest.TestCase):
    def test_needs_detection(self):
        lines = L("[10:01] CLAUDE: BOSS, should I merge PR 5?",
                  "[10:02] OPERATOR: Owner, this needs your OK before I touch main.",
                  "[10:03] CLAUDE: Just a status line about BOSS, nothing to ask",
                  "[10:04] TEST: BOSS what is going on?",
                  "[10:05] Watchdog: BOSS, please approve this",
                  "[10:06] BOSS: a plain note from me")
        # the BOSS line at the end is "any later BOSS line": both questions are probably answered
        n = server.find_needs(lines)
        self.assertEqual((n["items"], n["hidden_older"]), ([], 2))
        self.assertIn("probably answered", n["note"])
        self.assertIn("by their wording", n["note"])
        n = server.find_needs(lines[:-1], first_no=100)
        self.assertEqual([i["id"] for i in n["items"]], ["101", "100"])  # newest first
        self.assertEqual(n["items"][1], {"id": "100", "time": "10:01", "name": "CLAUDE",
                                         "text": "BOSS, should I merge PR 5?", "quote": "BOSS, should I merge PR 5?"})
        self.assertEqual(n["hidden_older"], 0)

    def test_needs_answered_by_re_quote(self):
        q = "CLAUDE: BOSS, do you want me to delete the old branch and also rebuild everything from scratch?"
        lines = L("[10:01] " + q,
                  '[10:02] BOSS: Re "BOSS, do you want me to delete the old branch and also": Yes',
                  "[10:03] CLAUDE: Owner, which one should I pick, A or B?")
        n = server.find_needs(lines)
        self.assertEqual([i["name"] for i in n["items"]], ["CLAUDE"])
        self.assertEqual(n["items"][0]["id"], "3")
        self.assertEqual(n["hidden_older"], 0)  # answered exactly, not just "probably"
        self.assertEqual(len(n["items"][0]["quote"]), len("Owner, which one should I pick, A or B?"))

    def test_needs_limits(self):
        lines = ["[10:%02d] CLAUDE: BOSS, approve step %d?" % (i, i) for i in range(8)]
        n = server.find_needs(lines)
        self.assertEqual(len(n["items"]), 5)
        self.assertEqual(n["items"][0]["id"], "8")
        long = "[10:00] CLAUDE: BOSS " + "x" * 200 + "?"
        self.assertEqual(len(server.find_needs([long])["items"][0]["quote"]), 70)

    def test_progress_classification(self):
        lines = L("[09:00] CLAUDE: Reading the code",                       # nothing
                  "[09:01] CLAUDE: PR #5 merged to main",                      # merge
                  "[09:02] OPERATOR: The 75-line check is done and public",      # done
                  "[09:03] CLAUDE: Could not build, CI is red",                # blocker (before done/merge)
                  "[09:04] TEST: all 3 engines match the chip",                # test ok
                  "[09:05] TEST: engine two mismatch on line 4",               # test false
                  "[09:06] TEST: running the next case",                       # test null
                  "[09:07] BOSS: merged it? done, fixed, failed",              # skipped
                  "[09:08] CLAUDE: merged PR #6 but the run was red   " + "z" * 300,  # merge wins
                  "[09:09] CLAUDE: CI went red on main " + "z" * 300)
        got = server.classify_progress(lines)
        self.assertEqual([(g["time"], g["kind"], g["ok"]) for g in got],
                         [("09:09", "blocker", None), ("09:08", "merge", None), ("09:06", "test", None), ("09:05", "test", False),
                          ("09:04", "test", True), ("09:03", "blocker", None), ("09:02", "done", None),
                          ("09:01", "merge", None)])
        self.assertEqual(len(got[0]["text"]), 240)
        self.assertTrue(got[0]["text"].endswith("..."))
        self.assertNotIn("  ", got[1]["text"])
        self.assertEqual(len(server.classify_progress(lines, n=2)), 2)

    def test_progress_no_false_blockers(self):
        kinds = lambda *ls: [g["kind"] for g in server.classify_progress(L(*ls))]
        self.assertEqual(kinds("[10:00] CLAUDE: BOSS, first numbers: starting a program takes 2.8 ms. Honest limits: so I could NOT check Linux"), [])
        self.assertNotIn("blocker", kinds("[10:01] CLAUDE: BOSS, honest status on the paper script: nothing has gone wrong, but it is not finished."))
        self.assertEqual(kinds("[10:02] CLAUDE: BOSS, I tested the free models, 4 of the 11 are broken right now, so I could NOT use them"), [])
        self.assertEqual(kinds("[10:03] CLAUDE: it could not run, I can't tell, cannot say, the red one"), [])
        self.assertEqual(kinds("[10:04] CLAUDE: a run failed. Honest limit: no Linux"), [])
        self.assertEqual(kinds("[10:05] CLAUDE: a run failed"), ["blocker"])
        self.assertEqual(kinds("[10:06] CLAUDE: tests are failing", "[10:07] CLAUDE: out of usage", "[10:08] CLAUDE: crashed"),
                         ["blocker", "blocker", "blocker"])
        self.assertEqual(kinds("[10:09] CLAUDE: Merged as PR #999, could not check Linux"), ["merge"])
        self.assertEqual(kinds("[10:10] LEAD-HELPER: ok, done, fixed"), [])
        self.assertEqual(kinds("[10:11] lead-helper: blocked"), [])
        self.assertEqual(kinds("[10:12] CLAUDE: is the build blocked?"), [])

    def test_progress_negation(self):
        kinds = lambda *ls: [g["kind"] for g in server.classify_progress(L(*ls))]
        self.assertEqual(kinds("[11:00] CLAUDE: my-project PR #996 open ... Native paper runs show Could not check, never green. Not merged."), [])
        self.assertEqual(kinds("[11:01] CLAUDE: BOSS, honest status on the paper script: nothing has gone wrong, but it is not finished."), [])
        self.assertEqual(kinds("[11:22] CLAUDE: BOSS 11:22 done: OpenCode is removed (stuck test processes stopped, 3 files cleaned)"), ["done"])
        self.assertEqual(kinds("[11:03] CLAUDE: PR #5 merged, CI green"), ["merge"])
        self.assertEqual(kinds("[11:04] CLAUDE: I have not merged PR #5 yet"), [])
        self.assertEqual(kinds("[11:05] CLAUDE: Fixed the bug, not finished with docs"), ["done"])
        self.assertEqual(kinds("[11:06] CLAUDE: PR #7 is now merged, a stuck run was stopped"), ["merge"])
        self.assertEqual(kinds("[11:07] CLAUDE: it will be merged once CI is green"), [])
        self.assertEqual(kinds("[11:08] CLAUDE: not merged. Later: merged PR #8"), ["merge"])

    def test_progress_test_cap(self):
        lines = ["[09:00] CLAUDE: merged the big one"] + ["[09:%02d] TEST: case %d passed" % (i, i) for i in range(1, 31)]
        got = server.classify_progress(lines, n=100)
        self.assertEqual(sum(1 for g in got if g["kind"] == "test"), 12)
        self.assertEqual(got[-1]["kind"], "merge")  # not buried by test spam

    def test_build_status_pure(self):
        calm = dict(night=False, lead_off=False, usage_limit_until=None, agy_off=True, disk_low=False, cap_reached=False)
        j = lambda *a: server.parse_jobs("\n".join(a))
        b = lambda jobs, pause=calm, age=None: server.build_status(jobs, pause, 3, 12, 25.3, {"x1": 1000.0}, None, None, age, 1600.0)
        self.assertEqual(b(j("x1 lead/a working 30"))["verdict"], "yes")
        s = b(j("x1 lead/a working 30"))["jobs"][0]
        self.assertEqual((s["branch"], s["since_mins"], s["idle_mins"], s["state"]), ("lead/a", 10, 0, "working"))
        s = b(j("x1 lead/a frozen 3600"))
        self.assertEqual(s["verdict"], "no")
        self.assertEqual(s["reason"], "lead/a has not changed any file for 60 minutes, it looks stuck.")
        s = b(j())
        self.assertEqual((s["verdict"], s["reason"]), ("no", "No job is running right now; the watchdog starts the next one within a few minutes."))
        s = b(j(), age=60)
        self.assertEqual((s["verdict"], s["reason"][:7]), ("yes", "Between"))
        s = b(j(), pause=dict(calm, lead_off=True), age=60)  # a pause beats "between jobs"
        self.assertEqual(s["verdict"], "no")
        s = b(None)
        self.assertEqual((s["verdict"], s["headline"], s["checked"]["jobs"]), ("unknown", "Could not check.", False))
        self.assertTrue(s["reason"])
        order = server.pause_reasons(dict(night=True, lead_off=True, usage_limit_until="14:05", cap_reached=True, disk_low=True), 12)
        self.assertEqual(len(order), 5)
        self.assertIn("paused", order[0])
        self.assertIn("night", order[1])
        self.assertIn("14:05", order[2])
        self.assertIn("12", order[3])
        self.assertIn("disk", order[4])

    def test_parse_jobs_ignores_webui_and_junk(self):
        out = "mcp:1 webui/v2-server working 5\nmcp:2 lead/x frozen 99\ngarbage\nmcp:3 lead/y working notnum\n"
        self.assertEqual(server.parse_jobs(out), [{"id": "mcp:2", "branch": "lead/x", "state": "frozen", "idle": 99}])

    def test_plan_parsing(self):
        text = ("# TODAY'S PLAN - title\n\n*** 9 DEC UPDATE: Claude is lead now ***\n"
                "Owner ask DONE 9 Dec 11:30 (lead job): BOSS asked about models\n---\n1. Fix CI\n2. Review PRs (DONE, merged)\n"
                + "x" * 400 + "\nYou are Antigravity running\nold stuff that must not show\n")
        banner, items = server.parse_plan(text)
        self.assertEqual(banner, "9 DEC UPDATE: Claude is lead now")
        self.assertEqual([i["done"] for i in items], [True, False, True, False])
        self.assertEqual(items[0]["text"], "BOSS asked about models")
        self.assertEqual(items[1]["text"], "1. Fix CI")
        self.assertEqual(len(items[3]["text"]), 300)
        self.assertFalse(any("old stuff" in i["text"] for i in items))
        banner, items = server.parse_plan("# t\n" + "\n".join("item %d" % i for i in range(60)) + "\nLoop until 21:00\nno\n")
        self.assertEqual((banner, len(items)), ("", 40))


class TestUnitWithFiles(unittest.TestCase):
    """In-process, all files in the temp tree (env overrides set at the top of this file)."""

    def setUp(self):
        self.st = os.path.join(UNIT, ".watchdog-state")
        shutil.rmtree(os.path.join(self.st, "owner-queue"), ignore_errors=True)
        for n in ("lead-starts.log", "lead-pause-until", "boss-priority"):
            try:
                os.remove(os.path.join(self.st, n))
            except OSError:
                pass
        for n in ("LEAD_OFF", "AGY_OFF", "kick.txt"):
            try:
                os.remove(os.path.join(UNIT, n))
            except OSError:
                pass
        write(U_LOG, "[10:00] CLAUDE: started\n")
        write(U_POST, POST_STUB, 0o755)
        write(U_ACT, 'claude_status() { cat %s/status.txt }\n' % UNIT)
        write(os.path.join(UNIT, "status.txt"), "")
        os.environ["TEST_NOW"] = "12:00"
        os.environ.pop("LEAD_MAX_DAY", None)
        server._last_nudge = 0.0
        server._jobs.update(ts=0.0, jobs=None, last_running=None)
        self.patches = [unittest.mock.patch.object(server, "disk_free_gb", server.disk_free_gb)]

    def tearDown(self):
        os.environ.pop("TEST_NOW", None)
        os.environ.pop("LEAD_MAX_DAY", None)

    def status(self, out="", script=None):
        write(os.path.join(UNIT, "status.txt"), out)
        if script:
            write(U_ACT, script)
        server.refresh_jobs()
        return server.build_overview()["status"]

    def test_unchecked_until_first_refresh(self):
        st = server.build_overview()["status"]
        self.assertEqual((st["verdict"], st["checked"]["jobs"]), ("unknown", False))

    def test_verdicts_with_stub_activity(self):
        st = self.status("mcp:1 lead/20261209-1251 working 90\nmcp:9 webui/side working 1\n")
        self.assertEqual((st["verdict"], st["headline"]), ("yes", "Yes, they are working."))
        self.assertEqual([j["branch"] for j in st["jobs"]], ["lead/20261209-1251"])  # webui/ ignored
        self.assertTrue(st["checked"]["jobs"])
        st = self.status("mcp:1 lead/a frozen 3000\n")
        self.assertEqual(st["verdict"], "no")
        self.assertIn("lead/a has not changed any file for 50 minutes", st["reason"])
        write(os.path.join(UNIT, "LEAD_OFF"), "x\n")
        st = self.status("")
        self.assertEqual(st["verdict"], "no")
        self.assertIn("paused", st["reason"])
        self.assertTrue(st["pause"]["lead_off"])
        os.remove(os.path.join(UNIT, "LEAD_OFF"))
        os.environ["TEST_NOW"] = "23:30"
        st = self.status("")
        self.assertEqual(st["verdict"], "no")
        self.assertTrue(st["pause"]["night"])
        self.assertIn("night", st["reason"])
        os.environ["TEST_NOW"] = "07:00"
        self.assertFalse(self.status("")["pause"]["night"])
        os.environ["TEST_NOW"] = "22:54"
        self.assertFalse(self.status("")["pause"]["night"])
        os.environ["TEST_NOW"] = "03:00"
        self.assertTrue(self.status("")["pause"]["night"])
        st = self.status("", "claude_status() { echo boom; return 1 }\n")
        self.assertEqual((st["verdict"], st["checked"]["jobs"], st["headline"]), ("unknown", False, "Could not check."))
        st = self.status("", "claude_status() { sleep 0; }\nexit 3\n")  # script that fails to load
        self.assertEqual(st["verdict"], "unknown")

    def test_stale_cache_is_unknown(self):
        self.status("mcp:1 lead/a working 1\n")
        server._jobs["ts"] = time.time() - 200
        self.assertEqual(server.build_overview()["status"]["verdict"], "unknown")

    def test_usage_pause_and_agy(self):
        write(os.path.join(self.st, "lead-pause-until"), str(int(time.time()) + 3600))
        write(os.path.join(UNIT, "AGY_OFF"), "x")
        st = self.status("")
        self.assertEqual(st["pause"]["usage_limit_until"], time.strftime("%H:%M", time.localtime(time.time() + 3600)))
        self.assertTrue(st["pause"]["agy_off"])
        write(os.path.join(self.st, "lead-pause-until"), str(int(time.time()) - 5))
        self.assertIsNone(self.status("")["pause"]["usage_limit_until"])

    def test_lead_today_and_max(self):
        today = server.now_dt().strftime("%Y-%m-%d")
        write(server.os.path.join(self.st, "lead-starts.log"),
              "2020-01-01 10:00 1 old1 lead/o\n%s 08:00 1796800000 mcp:a lead/a\n%s 09:00 1796803600 mcp:b lead/b\nbad line\n" % (today, today))
        st = self.status("")
        self.assertEqual(st["lead_today"], {"used": 2, "max": 100})
        self.assertFalse(st["pause"]["cap_reached"])
        os.environ["LEAD_MAX_DAY"] = "2"
        st = self.status("")
        self.assertEqual(st["lead_today"], {"used": 2, "max": 2})
        self.assertTrue(st["pause"]["cap_reached"])
        self.assertIn("2", st["reason"])

    def test_disk_number(self):
        v = os.statvfs(os.path.expanduser("~"))
        st = self.status("")
        self.assertEqual(st["disk_free_gb"], round(v.f_bavail * v.f_frsize / 1024 ** 3, 1))
        self.assertTrue(st["checked"]["disk"])
        with unittest.mock.patch.object(server, "disk_free_gb", lambda: 5.0):
            self.assertTrue(server.build_overview()["status"]["pause"]["disk_low"])
        with unittest.mock.patch.object(server, "disk_free_gb", lambda: None):
            st = server.build_overview()["status"]
            self.assertEqual((st["checked"]["disk"], st["pause"]["disk_low"]), (False, False))

    def test_last_merge_and_last_claude_line(self):
        write(U_LOG, "[10:00] CLAUDE: Merged PR 4 into main\n[10:01] BOSS: merged?\n[10:02] OPERATOR: BOSS, shall I merge PR 5?\n"
                     "[10:03] TEST: merged build matches\n[10:04] CLAUDE: working on the next thing\n")
        st = self.status("mcp:1 lead/a working 5\n")
        self.assertEqual(st["last_merge"], {"time": "10:00", "name": "CLAUDE", "text": "Merged PR 4 into main"})
        self.assertEqual(st["jobs"][0]["last_line"]["text"], "working on the next thing")

    def test_overview_needs_uses_absolute_line_numbers(self):
        write(U_LOG, "[10:00] CLAUDE: hi\n[10:01] CLAUDE: BOSS, approve the merge?\n")
        n = server.build_overview()["needs"]
        self.assertEqual([i["id"] for i in n["items"]], ["2"])

    def test_owner_requests_active_only(self):
        self.assertFalse(server.owner_requests()["available"])
        q = os.path.join(self.st, "owner-queue")
        os.makedirs(q)
        rows = [
            {"id": "20261211-1", "task": "  Improve   the phone UI ", "status": "pending", "attempts": 0,
             "raw": "private context must not be returned"},
            {"id": "20261211-2", "task": "Check CI", "status": "in_progress", "attempts": 2, "job": "lead/ci"},
            {"id": "20261211-3", "task": "Already finished", "status": "done", "attempts": 1},
        ]
        for row in rows:
            write(os.path.join(q, row["id"] + ".json"), json.dumps(row))
        r = server.owner_requests()
        self.assertTrue(r["available"])
        self.assertFalse(r["error"])
        self.assertEqual([x["id"] for x in r["items"]], ["20261211-2", "20261211-1"])
        self.assertEqual(r["items"][0]["job"], "lead/ci")
        self.assertEqual(r["items"][1]["task"], "Improve the phone UI")
        self.assertNotIn("private context", json.dumps(r))
        self.assertEqual(server.build_overview()["requests"], r)

    def test_owner_requests_reports_damaged_files(self):
        q = os.path.join(self.st, "owner-queue")
        os.makedirs(q)
        write(os.path.join(q, "broken.json"), "not json")
        r = server.owner_requests()
        self.assertTrue(r["available"])
        self.assertTrue(r["error"])
        self.assertEqual(r["items"], [])

    def test_control_pause_resume(self):
        off = os.path.join(UNIT, "LEAD_OFF")
        self.assertEqual(server.do_control("resume"), (True, "Was not paused."))
        ok, msg = server.do_control("pause")
        self.assertTrue(ok)
        self.assertTrue(msg.startswith("Paused."))
        with open(off) as f:
            self.assertRegex(f.read(), r"^paused from phone at \d\d:\d\d\n$")
        self.assertEqual(server.do_control("pause"), (True, "Already paused."))
        self.assertTrue(server.do_control("resume")[1].startswith("Resumed."))
        self.assertFalse(os.path.exists(off))
        self.assertFalse(server.do_control("explode")[0])

    def _lead(self, body):
        write(U_LEAD, "#!/bin/zsh\n" + body, 0o755)

    def test_control_nudge_starts_job(self):
        self._lead('print -r -- "kick=$LEAD_BOSS_KICK prio=$(cat %s/boss-priority)" > %s/kick.txt\n'
                   'print -r -- "$(date +%%Y-%%m-%%d\\ %%H:%%M) $(date +%%s) mcp:s lead/s" >> %s/lead-starts.log\n' % (self.st, UNIT, self.st))
        ok, msg = server.do_control("nudge")
        self.assertEqual((ok, msg), (True, "Started a new lead job right away."))
        with open(os.path.join(UNIT, "kick.txt")) as f:
            self.assertEqual(f.read().strip(), "kick=1 prio=Keep going please, and tell me where things stand. (sent from my phone)")
        self.assertFalse(os.path.exists(os.path.join(self.st, "boss-priority")))
        with open(U_LOG) as f:
            self.assertEqual(f.read().strip().split("\n")[-1][8:], "BOSS: Keep going please, and tell me where things stand. (sent from my phone)")
        ok, msg = server.do_control("nudge")  # within 60 s
        self.assertFalse(ok)
        self.assertIn("moment", msg)
        with open(U_LOG) as f:
            self.assertEqual(f.read().count("Keep going please"), 1)  # refused nudge posts nothing

    def test_control_nudge_without_new_job(self):
        self._lead("exit 0\n")
        with unittest.mock.patch.object(server, "disk_free_gb", lambda: 50.0):
            ok, msg = server.do_control("nudge")
            self.assertEqual((ok, msg), (True, "The nudge is posted. No new job started: a lead job is already running."))
            server._last_nudge = 0.0
            write(os.path.join(UNIT, "LEAD_OFF"), "x")
            msg = server.do_control("nudge")[1]
            self.assertTrue(msg.startswith("The nudge is posted. No new job started: You paused"), msg)
        self.assertFalse(os.path.exists(os.path.join(self.st, "boss-priority")))

    def test_control_nudge_without_lead_script(self):
        os.remove(U_LEAD) if os.path.exists(U_LEAD) else None
        ok, msg = server.do_control("nudge")
        self.assertTrue(ok)
        self.assertIn("watchdog will pick it up", msg)
        server._last_nudge = 0.0
        write(U_LEAD, "exit 0\n", 0o644)  # present but not executable
        self.assertIn("watchdog will pick it up", server.do_control("nudge")[1])

    def test_control_nudge_post_failure(self):
        write(U_POST, "#!/bin/zsh\nexit 1\n", 0o755)
        ok, msg = server.do_control("nudge")
        self.assertFalse(ok)
        self.assertEqual(server._last_nudge, 0.0)  # a failed post does not use up the 60 s


class TestVoiceAsk(unittest.TestCase):
    """Step 2 units: the prompt asks for 1 to 3 sentences, and the reply is cut to suit speaking."""

    def setUp(self):
        self.prompt_file = os.path.join(UNIT, "voice-prompt.txt")
        for p in (U_FREE, self.prompt_file):
            try:
                os.remove(p)
            except OSError:
                pass

    def stub(self, body):
        write(U_FREE, "#!/bin/zsh\ncat > %s\n%s\n" % (self.prompt_file, body), 0o755)

    def test_prompt_asks_for_one_to_three_sentences(self):
        p = server.voice_prompt("how is the hive?")
        self.assertIn("1 to 3 short sentences", p)
        self.assertIn("Question: how is the hive?", p)

    def test_short_reply_keeps_at_most_three_sentences(self):
        self.assertEqual(server.short_reply("One. Two! Three? Four. Five."), "One. Two! Three?")
        self.assertEqual(server.short_reply("  Just   this.  "), "Just this.")
        self.assertEqual(server.short_reply("no punctuation here"), "no punctuation here")
        self.assertEqual(server.short_reply("<think>hidden reasoning</think>Visible answer. More here. And more. Extra."),
                         "Visible answer. More here. And more.")
        self.assertEqual(server.short_reply("   "), "")
        self.assertEqual(server.short_reply(""), "")

    def test_short_reply_caps_a_long_sentence_at_a_word_boundary(self):
        out = server.short_reply("word " * 400)
        self.assertLessEqual(len(out), server.VOICE_MAX_REPLY + 1)
        self.assertTrue(out.endswith("."))
        self.assertNotIn("  ", out)

    def test_voice_ask_sends_the_prompt_and_truncates_the_reply(self):
        self.stub("print -r -- 'One. Two. Three. Four.'")
        self.assertEqual(server.voice_ask("are the tests green"), "One. Two. Three.")
        with open(self.prompt_file) as f:
            prompt = f.read()
        self.assertIn("1 to 3 short sentences", prompt)
        self.assertIn("Question: are the tests green", prompt)

    def test_voice_ask_failures_return_none(self):
        self.stub("print -r -- 'the model is busy' >&2; exit 1")
        self.assertIsNone(server.voice_ask("anyone there"))
        self.stub("exit 0")  # no answer at all
        self.assertIsNone(server.voice_ask("anyone there"))
        with unittest.mock.patch.object(server, "FREE_ASK_SH", os.path.join(UNIT, "no-such-script.sh")):
            self.assertIsNone(server.voice_ask("anyone there"))


class TestHtml(unittest.TestCase):
    def test_no_innerhtml_and_basics(self):
        for name in ("index.html", "login.html"):
            with open(os.path.join(HERE, name)) as f:
                html = f.read()
            self.assertNotIn("innerHTML", html)
            self.assertNotIn("outerHTML", html)
            self.assertNotIn("document.write", html)
            self.assertNotRegex(html, r"https?://")
            self.assertNotIn("/Use" + "rs/", html)
            self.assertIn("viewport", html)
        with open(os.path.join(HERE, "index.html")) as f:
            html = f.read()
        self.assertIn("textContent", html)
        self.assertIn("prefers-color-scheme", html)
        self.assertIn("safe-area-inset", html)

    def test_server_source_never_binds_all_interfaces(self):
        with open(os.path.join(HERE, "server.py")) as f:
            src = f.read()
        self.assertNotIn("0.0.0.0", src)
        self.assertNotRegex(src, r'\(\s*["\']["\']\s*,')

    def test_in_process_socket_is_loopback(self):
        srv = server.make_server(0)
        try:
            self.assertEqual(srv.socket.getsockname()[0], "127.0.0.1")
        finally:
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
