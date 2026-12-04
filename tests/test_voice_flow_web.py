"""voice-flow-web: a settings save keeps every conf key it does not own; the take list finds and
serves every take, to this machine's own page only.

Run: python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import http.client
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

from stubs import BIN, tmpdir


def load_web(config_home: str):
    os.environ["XDG_CONFIG_HOME"] = config_home
    loader = importlib.machinery.SourceFileLoader("voice_flow_web", str(BIN / "voice-flow-web"))
    spec = importlib.util.spec_from_loader("voice_flow_web", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class ConfWriter(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.conf_dir = self.tmp / "config" / "ormus-voice"
        self.conf_dir.mkdir(parents=True)
        self.conf = self.conf_dir / "voice-flow.conf"
        self.web = load_web(str(self.tmp / "config"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.environ.pop("XDG_CONFIG_HOME", None)

    def test_a_save_keeps_keys_it_does_not_own(self):
        self.conf.write_text(
            "# mine\nVOICE_FLOW_METHOD=auto\nVOICE_FLOW_EXPRESS=casual\nVOICE_IDEAS_PAUSE_MS=1500\n"
        )
        cfg = self.web.read_conf()
        cfg["VOICE_FLOW_REWRITE"] = "off"
        self.web.write_conf(cfg)
        text = self.conf.read_text()
        self.assertIn("VOICE_FLOW_EXPRESS=casual\n", text)
        self.assertIn("VOICE_IDEAS_PAUSE_MS=1500\n", text)
        self.assertIn("VOICE_FLOW_REWRITE=off\n", text)
        self.assertEqual(text.count("VOICE_FLOW_METHOD="), 1)

    def test_a_save_updates_a_key_in_place(self):
        self.conf.write_text("VOICE_FLOW_EXPRESS=casual\nVOICE_FLOW_PILL=1\n")
        cfg = self.web.read_conf()
        cfg["VOICE_FLOW_PILL"] = "0"
        self.web.write_conf(cfg)
        lines = self.conf.read_text().splitlines()
        self.assertEqual(lines.index("VOICE_FLOW_PILL=0"), 1)  # same place, new value

    def test_an_unset_key_shows_the_value_the_engines_use(self):
        # The page must show what both engines do with no key, not a switch with neither side on.
        bash = re.search(r"VOICE_FLOW_PARTIALS:-(\w+)", (BIN / "voice-flow").read_text()).group(1)
        rust_src = (BIN.parent / "crates" / "vf" / "src" / "main.rs").read_text()
        rust = re.search(r'"VOICE_FLOW_PARTIALS",\s*s\.get\("VOICE_FLOW_PARTIALS"\)'
                         r'\.unwrap_or_else\(\|\| "(\w+)"', rust_src).group(1)
        self.assertEqual(bash, rust)
        self.assertEqual(self.web.read_conf()["VOICE_FLOW_PARTIALS"], bash)

    def test_a_fresh_conf_is_written(self):
        cfg = self.web.read_conf()
        self.web.write_conf(cfg)
        self.assertIn("VOICE_FLOW_METHOD=auto\n", self.conf.read_text())



def row(ts: str, method: str = "paste", words: int = 3, **extra) -> str:
    rec = {"ts": ts, "words": words, "chars": words * 5, "model": "medium.en", "method": method,
           "rewrite": True, "transcribe_ms": 1200, "diverted": int(method == "clipboard-divert")}
    rec.update(extra)
    return json.dumps(rec)


class Takes(unittest.TestCase):
    """The take list: every take newest first, found by its words, copied in one click."""

    def setUp(self):
        self.tmp = tmpdir()
        data = self.tmp / "data" / "ormus-voice"
        data.mkdir(parents=True)
        self.history = data / "history.jsonl"
        self.history.write_text("\n".join([
            row("2026-12-01T09:00:00-05:00", text="deploy the gateway"),
            row("2026-12-02T10:00:00-05:00", "clipboard-divert", text="the words that missed", raw="um the words that missed"),
            "not json",
            row("2026-12-03T11:00:00-05:00", "dropped", 0, dropped="junk -5.9", raw="what the room said"),
            row("2026-12-04T12:00:00-05:00", "type", text="Short one", raw="short one"),
        ]) + "\n")
        os.environ["XDG_DATA_HOME"] = str(self.tmp / "data")
        self.web = load_web(str(self.tmp / "config"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.environ.pop("XDG_CONFIG_HOME", None)
        os.environ.pop("XDG_DATA_HOME", None)

    def test_newest_first_with_the_outcome(self):
        t = self.web.takes()
        self.assertEqual([x["ts"][:10] for x in t["takes"]], ["2026-12-04", "2026-12-03", "2026-12-02", "2026-12-01"])
        self.assertEqual([x["outcome"] for x in t["takes"]], ["typed", "dropped", "clipboard", "pasted"])
        self.assertEqual((t["total"], t["matched"]), (4, 4))

    def test_a_search_finds_the_heard_words_too(self):
        t = self.web.takes(q="ROOM")
        self.assertEqual([x["dropped"] for x in t["takes"]], ["junk -5.9"])
        t = self.web.takes(q="words missed")  # every word, in any order
        self.assertEqual([x["text"] for x in t["takes"]], ["the words that missed"])
        self.assertEqual(self.web.takes(q="nothing like this")["matched"], 0)

    def test_the_filters(self):
        self.assertEqual([x["outcome"] for x in self.web.takes(kind="dropped")["takes"]], ["dropped"])
        self.assertEqual([x["outcome"] for x in self.web.takes(kind="clipboard")["takes"]], ["clipboard"])

    def test_pages(self):
        first = self.web.takes(limit=3)
        rest = self.web.takes(offset=3, limit=3)
        self.assertEqual(len(first["takes"]), 3)
        self.assertEqual([x["text"] for x in rest["takes"]], ["deploy the gateway"])
        ids = [x["id"] for x in first["takes"] + rest["takes"]]
        self.assertEqual(len(set(ids)), 4)

    def test_a_dropped_take_is_not_a_dictation_in_the_numbers(self):
        s = self.web.summary()
        self.assertEqual(s["total_count"], 3)
        self.assertEqual(s["total_dropped"], 1)


class Guard(unittest.TestCase):
    """The page serves every take it keeps: another site in the browser must not read or change it."""

    def setUp(self):
        self.tmp = tmpdir()
        os.environ["XDG_DATA_HOME"] = str(self.tmp / "data")
        os.environ["XDG_RUNTIME_DIR"] = str(self.tmp / "run")
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()
        os.environ["VOICE_FLOW_WEB_PORT"] = str(self.port)
        self.web = load_web(str(self.tmp / "config"))
        self.token = self.web.make_token()
        self.cookie = {"Cookie": f"vf_web={self.token}"}
        self.server = self.web.ThreadingHTTPServer(("127.0.0.1", self.port), self.web.H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "VOICE_FLOW_WEB_PORT",
                  "VOICE_FLOW_WEB_HOSTS"):
            os.environ.pop(k, None)

    def ask(self, method: str, path: str, headers: dict, body: bytes | None = None) -> int:
        return self.answer(method, path, headers, body).status

    def answer(self, method: str, path: str, headers: dict, body: bytes | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest(method, path, skip_host=True)
        for k, v in headers.items():
            conn.putheader(k, v)
        if body is not None:
            conn.putheader("Content-Length", str(len(body)))
        conn.endheaders(body)
        r = conn.getresponse()
        r.read()
        conn.close()
        return r

    def test_the_page_answers_its_own_host(self):
        self.assertEqual(self.ask("GET", "/api/takes", {"Host": f"127.0.0.1:{self.port}", **self.cookie}), 200)
        self.assertEqual(self.ask("GET", "/api/takes?q=x&kind=dropped",
                                  {"Host": f"localhost:{self.port}", **self.cookie}), 200)

    def test_another_host_name_is_refused(self):
        # DNS rebinding: a site's own name that resolves to 127.0.0.1 reaches the port.
        self.assertEqual(self.ask("GET", "/api/takes", {"Host": f"evil.example:{self.port}", **self.cookie}), 403)

    def test_a_named_host_is_let_in(self):
        # A tunnel to the page sends its own name; the person names it in VOICE_FLOW_WEB_HOSTS.
        os.environ["VOICE_FLOW_WEB_HOSTS"] = "voice.example.org"
        self.assertEqual(self.ask("GET", "/api/takes", {"Host": "voice.example.org", **self.cookie}), 200)

    def test_no_token_no_takes(self):
        """Another account on the machine sets any Host it wants: the token is what it lacks."""
        host = {"Host": f"127.0.0.1:{self.port}"}
        self.assertEqual(self.ask("GET", "/api/takes", host), 403)
        self.assertEqual(self.ask("GET", "/api/takes", {**host, "Cookie": "vf_web=guess"}), 403)
        self.assertEqual(self.ask("GET", "/", host), 403)
        self.assertEqual(self.ask("POST", "/api/config", {**host, "Content-Type": "application/json"},
                                  b'{"VOICE_FLOW_LOG_TEXT":"1"}'), 403)

    def test_the_launch_link_sets_the_cookie_and_drops_the_token_from_the_address(self):
        # A 200 page that moves on by itself: the launch comes from a file, another site, and
        # a Strict cookie would not travel on a redirect it started.
        host = {"Host": f"127.0.0.1:{self.port}"}
        r = self.answer("GET", f"/?t={self.token}", host)
        self.assertEqual(r.status, 200)
        cookie = r.getheader("Set-Cookie")
        self.assertIn(f"vf_web={self.token}", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertEqual(self.ask("GET", "/?t=wrong", host), 403)
        self.assertEqual(self.ask("GET", "/", {**host, **self.cookie}), 200)

    def test_the_launcher_opens_the_running_page_with_its_key(self):
        stubs = self.tmp / "stubs"
        stubs.mkdir()
        opened = self.tmp / "opened.txt"
        (stubs / "xdg-open").write_text(f'#!/bin/sh\nprintf "%s" "$1" > {opened}\n')
        (stubs / "xdg-open").chmod(0o755)
        path, argv = os.environ["PATH"], sys.argv
        os.environ["PATH"], sys.argv = f"{stubs}:{path}", ["voice-flow-web"]
        try:
            self.web.main()  # the port is open: it reuses the server
        finally:
            os.environ["PATH"], sys.argv = path, argv
        for _ in range(50):
            if opened.exists():
                break
            time.sleep(0.05)
        # Every account reads a command line in /proc: the key travels in a file only its owner reads.
        arg = opened.read_text()
        self.assertNotIn(self.token, arg)
        launch = Path(arg.removeprefix("file://"))
        self.assertEqual(launch.stat().st_mode & 0o777, 0o600)
        self.assertIn(f"http://127.0.0.1:{self.port}/?t={self.token}", launch.read_text())

    def test_a_launch_that_loses_the_bind_keeps_the_running_key(self):
        # Two launches at once: the second sees a closed port, then loses the bind. It must not
        # write a key that no server holds.
        stubs = self.tmp / "stubs"
        stubs.mkdir()
        (stubs / "xdg-open").write_text("#!/bin/sh\n")
        (stubs / "xdg-open").chmod(0o755)
        path, argv, port_open = os.environ["PATH"], sys.argv, self.web.port_open
        os.environ["PATH"], sys.argv = f"{stubs}:{path}", ["voice-flow-web"]
        self.web.port_open = lambda: False
        try:
            self.web.main()
        finally:
            os.environ["PATH"], sys.argv, self.web.port_open = path, argv, port_open
        token_file = self.tmp / "run" / "ormus-voice" / "web.token"
        self.assertEqual(token_file.read_text(), self.token)

    def test_the_key_is_found_among_other_cookies(self):
        # Cookies on 127.0.0.1 are shared by every port: another app's cookie must not lock us out.
        host = {"Host": f"127.0.0.1:{self.port}"}
        for jar in (f'prefs={{"a":1,"b":2}}; vf_web={self.token}', f"x=a b; vf_web={self.token}"):
            self.assertEqual(self.ask("GET", "/api/takes", {**host, "Cookie": jar}), 200, jar)

    def test_the_token_file_is_the_owners_only(self):
        f = self.tmp / "run" / "ormus-voice" / "web.token"
        self.assertEqual(f.read_text(), self.token)
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)

    def test_a_post_from_another_site_is_refused(self):
        body = b'{"VOICE_FLOW_LOG_TEXT":"0"}'
        host = {"Host": f"127.0.0.1:{self.port}", **self.cookie}
        self.assertEqual(self.ask("POST", "/api/config", {**host, "Content-Type": "text/plain"}, body), 403)
        self.assertEqual(self.ask("POST", "/api/config", {**host, "Content-Type": "application/json",
                                                          "Origin": "https://evil.example"}, body), 403)
        self.assertEqual(self.ask("POST", "/api/config", {**host, "Content-Type": "application/json",
                                                          "Origin": f"http://127.0.0.1:{self.port}"}, body), 200)


if __name__ == "__main__":
    unittest.main()
