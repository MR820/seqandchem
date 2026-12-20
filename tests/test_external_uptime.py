import importlib.util
import json
import os
import subprocess
import sys
import threading
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "external_uptime.py"


def load_module():
    spec = importlib.util.spec_from_file_location("external_uptime", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


UPTIME = load_module()


class ProbeServer:
    def __init__(self, handler, host="127.0.0.1"):
        self.httpd = ThreadingHTTPServer((host, 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def _note(self, method):
            state.setdefault("seen", []).append({
                "method": method,
                "path": self.path,
                "ua": self.headers.get("User-Agent", ""),
                "accept": self.headers.get("Accept", ""),
                "content_type": self.headers.get("Content-Type", ""),
                "probe": self.headers.get("X-Uptime-Probe-Key"),
            })

        def do_GET(self):
            self._note("GET")
            state["paths"].append(self.path)
            if self.path == "/down":
                self._send(500, b"no")
                return
            if self.path == "/blocked":
                self._send(403, b"blocked")
                return
            if self.path == "/health-bad":
                self._send(200, b'{"ok": true, "formats": 0}')
                return
            if self.path == "/health":
                self._send(200, b'{"ok": true, "formats": 4}')
                return
            if self.path == "/":
                self._send(200, b"ok")
                return
            self._send(404, b"missing")

        def do_POST(self):
            self._note("POST")
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            state["posts"].append(json.loads(raw.decode()))
            if self.path == "/convert-bad":
                self._send(200, b'{"ok": false}')
                return
            if self.path == "/convert":
                self._send(200, b'{"ok": true}')
                return
            self._send(404, b"missing")

        def _send(self, status, body):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    return Handler


def run_cli(args, env=None):
    merged = os.environ.copy()
    merged.pop("FEISHU_WEBHOOK", None)
    merged.pop("FEISHU_WEBHOOK_SECRET", None)
    merged.pop("UPTIME_PROBE_KEY", None)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )


def test_script_has_no_production_or_feishu_defaults():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "seqandchem.com" not in text
    assert "open.feishu.cn" not in text
    assert "FEISHU_APP_SECRET" not in text
    assert "FEISHU_APP_ID" not in text
    assert "Mozilla/" not in text
    assert "Chrome/" not in text
    assert UPTIME.MONITOR_USER_AGENT.startswith("SeqChem-Uptime/")
    assert "Python-urllib" not in UPTIME.MONITOR_USER_AGENT


def test_check_requires_explicit_urls():
    result = run_cli(["check"])
    assert result.returncode != 0
    assert "seqandchem.com" not in result.stdout + result.stderr


def test_successful_local_probe():
    state = {"paths": [], "posts": []}
    server = ProbeServer(make_handler(state))
    try:
        base = server.base
        result = run_cli(
            [
                "check",
                "--site",
                base + "/",
                "--site-health",
                base + "/health",
                "--api-health",
                base + "/health",
                "--convert",
                base + "/convert",
                "--timeout",
                "2",
            ]
        )
    finally:
        server.close()
    assert result.returncode == 0, result.stderr
    assert state["posts"] == [{"from": "smi", "to": "inchi", "data": "CCO"}]
    assert "api convert 200" in result.stdout
    seen = {(item["method"], item["path"]): item for item in state["seen"]}
    homepage = seen[("GET", "/")]
    health = seen[("GET", "/health")]
    convert = seen[("POST", "/convert")]
    for item in (homepage, health, convert):
        assert item["ua"] == UPTIME.MONITOR_USER_AGENT
        assert not item["ua"].startswith("Python-urllib")
        assert item["probe"] is None
    assert homepage["accept"] == "text/html"
    assert health["accept"] == "application/json"
    assert convert["accept"] == "application/json"
    assert convert["content_type"] == "application/json"


def test_failed_health_and_convert_do_not_pass():
    state = {"paths": [], "posts": []}
    server = ProbeServer(make_handler(state))
    try:
        base = server.base
        bad_health = run_cli(
            [
                "check",
                "--site",
                base + "/",
                "--site-health",
                base + "/health-bad",
                "--api-health",
                base + "/health",
                "--convert",
                base + "/convert",
                "--timeout",
                "2",
            ]
        )
        bad_convert = run_cli(
            [
                "check",
                "--site",
                base + "/",
                "--site-health",
                base + "/health",
                "--api-health",
                base + "/health",
                "--convert",
                base + "/convert-bad",
                "--timeout",
                "2",
            ]
        )
        refused = run_cli(
            [
                "check",
                "--site",
                "http://127.0.0.1:1/",
                "--site-health",
                "http://127.0.0.1:1/health",
                "--api-health",
                "http://127.0.0.1:1/health",
                "--convert",
                "http://127.0.0.1:1/convert",
                "--timeout",
                "1",
            ]
        )
        blocked = run_cli(
            [
                "check",
                "--site",
                base + "/blocked",
                "--site-health",
                base + "/health",
                "--api-health",
                base + "/health",
                "--convert",
                base + "/convert",
                "--timeout",
                "2",
            ]
        )
    finally:
        server.close()
    assert bad_health.returncode == 1
    assert "site /health payload invalid" in bad_health.stderr
    assert bad_convert.returncode == 1
    assert "api convert payload invalid" in bad_convert.stderr
    assert refused.returncode == 1
    assert "seqandchem.com" not in refused.stderr
    assert blocked.returncode == 1
    assert "site HTTP 403" in blocked.stderr
    assert "site 403" not in blocked.stdout


def test_feishu_sign_and_local_notify():
    sign = UPTIME.feishu_sign("1700000000", "test-secret")
    payload = UPTIME.build_feishu_payload("hello", "test-secret", timestamp="1700000000")
    assert payload["sign"] == sign
    assert payload["timestamp"] == "1700000000"
    assert payload["msg_type"] == "text"
    assert "sign" not in UPTIME.build_feishu_payload("hello", "")

    captured = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            captured["body"] = json.loads(self.rfile.read(length).decode())
            captured["path"] = self.path
            body = b'{"StatusCode":0}'
            if self.path == "/reject":
                body = b'{"code":19001}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = ProbeServer(Handler)
    try:
        skipped = run_cli(["notify", "--text", "hello"])
        accepted = run_cli(
            ["notify", "--text", "hello", "--webhook", server.base + "/hook", "--timeout", "2"],
            env={"FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
        accepted_body = dict(captured["body"])
        rejected = run_cli(
            ["notify", "--text", "hello", "--webhook", server.base + "/reject", "--timeout", "2"],
            env={"FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
    finally:
        server.close()

    assert skipped.returncode == 0
    assert "FEISHU_WEBHOOK is not configured" in skipped.stdout
    assert accepted.returncode == 0, accepted.stderr
    assert accepted_body["content"]["text"] == "hello"
    assert accepted_body["sign"] == UPTIME.feishu_sign(accepted_body["timestamp"], "test-secret")
    assert "test-secret" not in accepted.stdout + accepted.stderr
    assert rejected.returncode == 1
    assert "code=19001" in rejected.stderr


WORKFLOW = ROOT / ".github" / "workflows" / "uptime.yml"


def check_args(base, site_path="/"):
    return [
        "check",
        "--site",
        base + site_path,
        "--site-health",
        base + "/health",
        "--api-health",
        base + "/health",
        "--convert",
        base + "/convert",
        "--timeout",
        "2",
    ]


def assert_secret_absent(blob, secret):
    assert secret not in blob
    stripped = secret.strip()
    if stripped:
        assert stripped not in blob
    for piece in secret.replace("\r", "\n").replace("\x00", "\n").split("\n"):
        piece = piece.strip()
        if len(piece) >= 4:
            assert piece not in blob


def test_probe_key_is_trimmed_on_probe_requests_and_omitted_when_blank():
    assert UPTIME.probe_key_from_env({}) == ""
    assert UPTIME.probe_key_from_env({"UPTIME_PROBE_KEY": " \n\t "}) == ""
    assert UPTIME.probe_key_from_env({"UPTIME_PROBE_KEY": "  café-probe  "}) == "café-probe"

    state = {"paths": [], "posts": []}
    server = ProbeServer(make_handler(state))
    trimmed = "probe key 55aa"
    try:
        sent = run_cli(check_args(server.base), env={"UPTIME_PROBE_KEY": "  probe key 55aa \n"})
        sent_seen = list(state["seen"])
        state["seen"].clear()
        state["posts"].clear()
        blank = run_cli(check_args(server.base), env={"UPTIME_PROBE_KEY": " \t\r\n "})
        blank_seen = list(state["seen"])
        state["seen"].clear()
        omitted = run_cli(check_args(server.base))
        omitted_seen = list(state["seen"])
    finally:
        server.close()

    assert sent.returncode == 0, sent.stderr
    assert sent_seen
    assert {item["probe"] for item in sent_seen} == {trimmed}
    assert trimmed not in sent.stdout + sent.stderr
    assert "X-Uptime-Probe-Key" not in sent.stdout + sent.stderr
    methods = {item["method"] for item in sent_seen}
    assert methods == {"GET", "POST"}

    assert blank.returncode == 0, blank.stderr
    assert blank_seen
    assert all(item["probe"] is None for item in blank_seen)
    assert omitted.returncode == 0, omitted.stderr
    assert omitted_seen
    assert all(item["probe"] is None for item in omitted_seen)


def test_notify_never_sends_probe_key():
    secret = "feishu-must-not-see-probe-key"
    bad = secret + "\r\nX-Injected: evil"
    captured = {"hits": []}
    landing_hits = []

    class Webhook(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            captured["hits"].append({
                "path": self.path,
                "probe": self.headers.get("X-Uptime-Probe-Key"),
                "body": json.loads(raw.decode()),
            })
            if self.path == "/bounce":
                self.send_response(302)
                self.send_header("Location", landing.base + "/landed")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = b'{"StatusCode":0}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    class Landing(BaseHTTPRequestHandler):
        def do_GET(self):
            landing_hits.append({
                "path": self.path,
                "probe": self.headers.get("X-Uptime-Probe-Key"),
                "ua": self.headers.get("User-Agent", ""),
            })
            body = b'{"StatusCode":0}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.do_GET()

        def log_message(self, fmt, *args):
            return

    landing = ProbeServer(Landing, host="127.0.0.2")
    server = ProbeServer(Webhook)
    try:
        accepted = run_cli(
            ["notify", "--text", "hello", "--webhook", server.base + "/hook", "--timeout", "2"],
            env={"UPTIME_PROBE_KEY": "  " + secret + "  ", "FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
        redirected = run_cli(
            ["notify", "--text", "hello", "--webhook", server.base + "/bounce", "--timeout", "2"],
            env={"UPTIME_PROBE_KEY": secret, "FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
        invalid = run_cli(
            ["notify", "--text", "hello", "--webhook", server.base + "/hook", "--timeout", "2"],
            env={"UPTIME_PROBE_KEY": bad, "FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
    finally:
        server.close()
        landing.close()

    assert accepted.returncode == 0, accepted.stderr
    assert redirected.returncode == 0, redirected.stderr
    assert invalid.returncode == 0, invalid.stderr
    assert captured["hits"]
    assert landing_hits
    for hit in captured["hits"]:
        assert hit["probe"] is None
        assert secret not in json.dumps(hit["body"])
    for hit in landing_hits:
        assert hit["probe"] is None
        assert hit["path"] == "/landed"
    for result in (accepted, redirected, invalid):
        blob = result.stdout + result.stderr
        assert_secret_absent(blob, secret)
        assert_secret_absent(blob, bad)
        assert "test-secret" not in blob


def _record(handler, state):
    state.setdefault("seen", []).append({
        "path": handler.path,
        "probe": handler.headers.get("X-Uptime-Probe-Key"),
        "ua": handler.headers.get("User-Agent", ""),
        "host": handler.headers.get("Host", ""),
    })


def _redirect_to(handler, location):
    handler.send_response(302)
    handler.send_header("Location", location)
    handler.send_header("Content-Length", "0")
    handler.end_headers()


def test_probe_header_follows_same_host_redirects_and_is_stripped_cross_host():
    secret = "redirect-probe-key"
    origin_state = {"paths": [], "posts": [], "seen": []}
    cross_state = {"seen": []}
    port_state = {"seen": []}

    class Origin(BaseHTTPRequestHandler):
        def _note(self, method):
            _record(self, origin_state)
            origin_state.setdefault("seen", [])
            origin_state["paths"].append(self.path)
            if method == "POST":
                length = int(self.headers.get("Content-Length", "0"))
                origin_state["posts"].append(json.loads(self.rfile.read(length).decode()))

        def do_GET(self):
            self._note("GET")
            host, port = self.server.server_address
            base = f"http://{host}:{port}"
            if self.path == "/same-rel":
                _redirect_to(self, "/landed")
                return
            if self.path == "/same-abs":
                _redirect_to(self, base + "/landed")
                return
            if self.path == "/cross":
                _redirect_to(self, cross.base + "/landed")
                return
            if self.path == "/port":
                _redirect_to(self, port_server.base + "/landed")
                return
            if self.path in ("/", "/landed"):
                body = b"ok"
            elif self.path == "/health":
                body = b'{"ok": true, "formats": 4}'
            else:
                body = b"missing"
                self.send_response(404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self._note("POST")
            if self.path == "/convert":
                body = b'{"ok": true}'
                self.send_response(200)
            else:
                body = b"missing"
                self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    class Other(BaseHTTPRequestHandler):
        def __init__(self, state, *args, **kwargs):
            self._state = state
            super().__init__(*args, **kwargs)

        def do_GET(self):
            _record(self, self._state)
            body = b"ok" if self.path == "/landed" else b"missing"
            status = 200 if self.path == "/landed" else 404
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    def other_handler(state):
        def factory(*args, **kwargs):
            return Other(state, *args, **kwargs)
        return factory

    cross = ProbeServer(other_handler(cross_state), host="127.0.0.2")
    port_server = ProbeServer(other_handler(port_state))
    origin = ProbeServer(Origin)
    try:
        unset = run_cli(check_args(origin.base, "/same-rel"))
        unset_seen = list(origin_state["seen"])
        origin_state["seen"].clear()
        relative = run_cli(check_args(origin.base, "/same-rel"), env={"UPTIME_PROBE_KEY": "  " + secret + "  "})
        relative_seen = list(origin_state["seen"])
        origin_state["seen"].clear()
        absolute = run_cli(check_args(origin.base, "/same-abs"), env={"UPTIME_PROBE_KEY": secret})
        absolute_seen = list(origin_state["seen"])
        origin_state["seen"].clear()
        crossed = run_cli(check_args(origin.base, "/cross"), env={"UPTIME_PROBE_KEY": secret})
        cross_origin_seen = list(origin_state["seen"])
        cross_landed = list(cross_state["seen"])
        origin_state["seen"].clear()
        cross_state["seen"].clear()
        port_changed = run_cli(check_args(origin.base, "/port"), env={"UPTIME_PROBE_KEY": secret})
        port_origin_seen = list(origin_state["seen"])
        port_landed = list(port_state["seen"])
    finally:
        origin.close()
        cross.close()
        port_server.close()

    assert unset.returncode == 0, unset.stderr
    unset_paths = [item["path"] for item in unset_seen]
    assert "/same-rel" in unset_paths and "/landed" in unset_paths
    assert unset_seen and all(item["probe"] is None for item in unset_seen)

    def probes(seen, path):
        return [item for item in seen if item["path"] == path]

    for seen, hop_path in ((relative_seen, "/same-rel"), (absolute_seen, "/same-abs")):
        hop = probes(seen, hop_path)
        landed = probes(seen, "/landed")
        assert hop and landed
        assert hop[0]["probe"] == secret
        assert landed[0]["probe"] == secret
        assert all(item["probe"] == secret for item in seen)

    assert relative.returncode == 0, relative.stderr
    assert absolute.returncode == 0, absolute.stderr
    assert secret not in relative.stdout + relative.stderr

    assert crossed.returncode == 0, crossed.stderr
    assert probes(cross_origin_seen, "/cross")[0]["probe"] == secret
    assert cross_landed and cross_landed[0]["path"] == "/landed"
    assert cross_landed[0]["probe"] is None
    assert cross_landed[0]["ua"] == UPTIME.MONITOR_USER_AGENT
    assert secret not in crossed.stdout + crossed.stderr

    assert port_changed.returncode == 0, port_changed.stderr
    assert probes(port_origin_seen, "/port")[0]["probe"] == secret
    assert port_landed and port_landed[0]["probe"] == secret


def test_redirect_handler_matches_host_not_port_or_scheme():
    key = "unit-probe-key"
    headers = {"X-Uptime-Probe-Key": key, "Accept": "text/html"}
    req = urllib.request.Request("http://Example.COM.:8080/start", headers=headers)
    handler = UPTIME._ProbeRedirectHandler()

    def carried(target, code=302):
        redirected = handler.redirect_request(req, None, code, "Redirect", {}, target)
        values = [value for _, value in redirected.header_items()]
        return key in values

    assert carried("http://example.com:9/next")
    assert carried("https://example.com/next", code=301)
    assert carried("/next", code=308)
    assert carried("//example.com/next")
    assert not carried("https://other.example/next")
    assert not carried("//evil.example/x", code=303)

    unicode_host = "例子.example"
    puny = unicode_host.encode("idna").decode("ascii")
    idna_req = urllib.request.Request(
        f"http://{unicode_host}/a",
        headers={"X-Uptime-Probe-Key": key},
    )
    landed = handler.redirect_request(idna_req, None, 302, "Found", {}, f"http://{puny}/b")
    assert key in [value for _, value in landed.header_items()]
    other = handler.redirect_request(idna_req, None, 302, "Found", {}, "http://example.com/b")
    assert all(value != key for _, value in other.header_items())


def test_invalid_probe_key_is_rejected_without_leaking_or_connecting():
    state = {"paths": [], "posts": [], "seen": []}
    server = ProbeServer(make_handler(state))
    secrets = [
        "invalid-probe-marker-55aa\r\nX-Injected: evil",
        "invalid-probe-marker-55aa\nbad-line",
        "invalid-probe-marker-密钥",
    ]
    try:
        results = [
            run_cli(check_args(server.base), env={"UPTIME_PROBE_KEY": secret})
            for secret in secrets
        ]
    finally:
        server.close()

    assert state["seen"] == []
    assert state["paths"] == []
    for secret, result in zip(secrets, results):
        assert result.returncode == 1
        blob = result.stdout + result.stderr
        assert "Traceback" not in blob
        assert UPTIME.ProbeKeyError.message in result.stderr
        assert_secret_absent(blob, secret)
        assert "X-Injected" not in blob
        assert "密钥" not in blob
    nul = "nul-marker-55aa\x00tail"
    try:
        UPTIME.probe_key_from_env({"UPTIME_PROBE_KEY": nul})
        raise AssertionError("expected ProbeKeyError")
    except UPTIME.ProbeKeyError as exc:
        rendered = traceback.format_exc() + str(exc) + repr(exc)
        args = exc.args
    assert args == (UPTIME.ProbeKeyError.message,)
    assert_secret_absent(rendered, nul)
    assert "nul-marker-55aa" not in rendered


def test_probe_key_error_traceback_does_not_contain_the_secret():
    secret = "traceback-marker-4412\r\ninjected-marker\x00密钥"
    try:
        UPTIME.probe_key_from_env({"UPTIME_PROBE_KEY": secret})
        raise AssertionError("expected ProbeKeyError")
    except UPTIME.ProbeKeyError as exc:
        rendered = traceback.format_exc() + repr(exc) + str(exc)
        assert exc.args == (UPTIME.ProbeKeyError.message,)
    assert_secret_absent(rendered, secret)
    assert "injected-marker" not in rendered
    assert "密钥" not in rendered
    assert "Traceback" in rendered


def test_library_traceback_redacts_embedded_probe_key(monkeypatch, capsys):
    secret = "library-leak-marker-991"
    monkeypatch.setenv("UPTIME_PROBE_KEY", f"  {secret}  ")

    def boom(url, data, headers, timeout):
        leaked = " ".join([
            secret,
            repr(secret),
            ascii("prefix-" + secret + "-密钥"),
            repr(secret.encode("latin-1")),
            "Invalid header value " + repr(secret.encode("latin-1")),
        ])
        raise RuntimeError(leaked)

    monkeypatch.setattr(UPTIME, "_request", boom)
    code = UPTIME.main([
        "check",
        "--site",
        "http://127.0.0.1/",
        "--site-health",
        "http://127.0.0.1/health",
        "--api-health",
        "http://127.0.0.1/health",
        "--convert",
        "http://127.0.0.1/convert",
    ])
    captured = capsys.readouterr()
    blob = captured.out + captured.err
    assert code == 1
    assert "Traceback" in blob
    assert secret not in blob
    assert "library-leak-marker-991" not in blob
    assert "[redacted]" in blob


def test_redact_probe_key_covers_escaped_forms_and_ignores_blank():
    secret = "probe-marker-价值\r\nX-Evil: 1\x00tail"
    leaked = " ".join([
        repr(secret),
        ascii(secret),
        repr(secret.encode("utf-8")),
        secret.encode("unicode_escape").decode("ascii"),
    ])
    cleaned = UPTIME.redact_probe_key(leaked, secret)
    assert "probe-marker" not in cleaned
    assert "价值" not in cleaned
    assert "X-Evil" not in cleaned
    assert "\\u4ef7" not in cleaned
    assert UPTIME.redact_probe_key("site HTTP 403", "   ") == "site HTTP 403"
    assert UPTIME.redact_probe_key("site HTTP 403", "") == "site HTTP 403"


def uptime_steps(text):
    marker = "\n    steps:\n"
    index = text.index(marker)
    preamble = text[:index]
    steps = []
    current = []
    for line in text[index + len(marker):].splitlines(keepends=True):
        if line.startswith("      - "):
            if current:
                steps.append("".join(current))
            current = [line]
        elif line.startswith("  ") or line.strip() == "":
            current.append(line)
        else:
            break
    if current:
        steps.append("".join(current))
    return preamble, steps


def test_uptime_workflow_puts_probe_key_only_on_the_check_step():
    text = WORKFLOW.read_text(encoding="utf-8")
    preamble, steps = uptime_steps(text)
    assert "UPTIME_PROBE_KEY" not in preamble
    assert "env:" not in preamble
    check_steps = [step for step in steps if "deploy/external_uptime.py check" in step]
    notify_steps = [step for step in steps if "deploy/external_uptime.py notify" in step]
    assert len(check_steps) == 1
    assert len(notify_steps) == 1
    check = check_steps[0]
    notify = notify_steps[0]
    assert sum("UPTIME_PROBE_KEY" in step for step in steps) == 1
    assert check is steps[[ "UPTIME_PROBE_KEY" in step for step in steps].index(True)]
    env_at = check.index("\n        env:\n")
    run_at = check.index("\n        run: |\n")
    assert env_at < run_at
    env_block = check[env_at:run_at]
    assert "UPTIME_PROBE_KEY: ${{ secrets.UPTIME_PROBE_KEY }}" in env_block
    assert "UPTIME_PROBE_KEY" not in check[run_at:]
    assert "FEISHU_WEBHOOK" not in check
    assert "UPTIME_PROBE_KEY" not in notify
    assert "secrets.UPTIME_PROBE_KEY" not in notify
    assert "FEISHU_WEBHOOK: ${{ secrets.FEISHU_WEBHOOK }}" in notify
    assert "FEISHU_WEBHOOK_SECRET: ${{ secrets.FEISHU_WEBHOOK_SECRET }}" in notify
    for step in steps:
        if step is not check:
            assert "UPTIME_PROBE_KEY" not in step
            assert "secrets.UPTIME_PROBE_KEY" not in step
