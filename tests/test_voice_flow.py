"""voice-flow: where the words go and how, decided by the focused window.

Runs bin/voice-flow start then stop with stubbed hyprctl, ydotool, the
clipboard and the engine. Run: python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest

from stubs import BIN, REPO, log_lines, make_env, read_log_file, tmpdir

CTRL_V = "key 29:1 47:1 47:0 29:0"
CTRL_SHIFT_V = "key 29:1 42:1 47:1 47:0 42:0 29:0"
LONG = "These words are long enough that voice-flow pastes them instead of typing them one by one."


def dictate(env: dict) -> subprocess.CompletedProcess:
    start = subprocess.run([str(BIN / "voice-flow")], env=env, capture_output=True, text=True)
    assert start.returncode == 0, start.stderr
    return subprocess.run([str(BIN / "voice-flow")], env=env, capture_output=True, text=True)


class Inject(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_FLOW_PILL="0", STUB_TEXT=LONG)
        conf = self.tmp / "config" / "ormus-voice"
        conf.mkdir(parents=True)
        shutil.copy(REPO / "config" / "app-profiles.conf", conf / "app-profiles.conf")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_terminal_pastes_with_ctrl_shift_v_and_rewrites(self):
        self.env["STUB_CLASS"] = "foot"
        r = dictate(self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(CTRL_SHIFT_V, log_lines(self.env, "ydotool"))
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "voice-rewrite-ollama")

    def test_workboard_window_is_a_terminal_and_rewrites(self):
        self.env["STUB_CLASS"] = "org.ormus.workboard.ormus"
        dictate(self.env)
        self.assertIn(CTRL_SHIFT_V, log_lines(self.env, "ydotool"))
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "voice-rewrite-ollama")

    def test_herdr_app_pastes_with_ctrl_shift_v(self):
        # Herdr app binds Ctrl+V to terminal.paste_image on Linux: text needs Ctrl+Shift+V.
        self.env["STUB_CLASS"] = "herdr-app"
        dictate(self.env)
        self.assertIn(CTRL_SHIFT_V, log_lines(self.env, "ydotool"))
        self.assertNotIn(CTRL_V, log_lines(self.env, "ydotool"))
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "voice-rewrite-ollama")

    def test_browser_pastes_with_ctrl_v_and_rewrites(self):
        self.env["STUB_CLASS"] = "firefox"
        dictate(self.env)
        self.assertIn(CTRL_V, log_lines(self.env, "ydotool"))
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "voice-rewrite-ollama")
        clipboard = read_log_file(self.env, "clipboard.txt").split("\n--\n")
        self.assertEqual(clipboard[0], LONG)
        self.assertEqual(clipboard[1], "OLD")  # the old clipboard comes back

    def test_line_breaks_are_typed_as_spaces(self):
        self.env["STUB_CLASS"] = "firefox"
        self.env["STUB_TEXT"] = "first line\nsecond line"
        dictate(self.env)
        self.assertEqual(read_log_file(self.env, "typed.txt"), "first line second line")

    def test_history_row_counts_the_dictation(self):
        self.env["STUB_CLASS"] = "firefox"
        dictate(self.env)
        rows = (self.tmp / "data" / "ormus-voice" / "history.jsonl").read_text().splitlines()
        self.assertEqual(len(rows), 1)
        self.assertIn('"method":"paste"', rows[0])
        self.assertNotIn('"text"', rows[0])  # counts only unless VOICE_FLOW_LOG_TEXT=1



class Express(unittest.TestCase):
    """Express is the tone of the cleanup: formal, casual, or verbatim (no rewrite)."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_FLOW_PILL="0", STUB_TEXT=LONG, STUB_CLASS="firefox")
        conf = self.tmp / "config" / "ormus-voice"
        conf.mkdir(parents=True)
        shutil.copy(REPO / "config" / "app-profiles.conf", conf / "app-profiles.conf")
        self.conf = conf / "voice-flow.conf"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_verbatim_skips_the_rewrite(self):
        self.conf.write_text("VOICE_FLOW_EXPRESS=verbatim\n")
        dictate(self.env)
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "")

    def test_casual_keeps_the_rewrite(self):
        self.conf.write_text("VOICE_FLOW_EXPRESS=casual\n")
        dictate(self.env)
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "voice-rewrite-ollama")

    def test_unknown_value_reads_as_prompt_and_rewrites(self):
        self.conf.write_text("VOICE_FLOW_EXPRESS=shouty\n")
        r = dictate(self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "voice-rewrite-ollama")

    def test_a_listed_app_stays_verbatim_whatever_the_express(self):
        self.conf.write_text("VOICE_FLOW_EXPRESS=formal\n")
        (self.conf.parent / "app-profiles.conf").write_text("foot  verbatim\n")
        self.env["STUB_CLASS"] = "foot"
        dictate(self.env)
        self.assertEqual(read_log_file(self.env, "rewrite_cmd.txt"), "")


class FocusGuard(unittest.TestCase):
    """A window switch during transcription sends the text to the clipboard, never to the new window."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_FLOW_PILL="0", STUB_TEXT=LONG, STUB_CLASS="firefox")
        conf = self.tmp / "config" / "ormus-voice"
        conf.mkdir(parents=True)
        shutil.copy(REPO / "config" / "app-profiles.conf", conf / "app-profiles.conf")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_focus_moved_diverts_to_the_clipboard(self):
        # Stop-phase hyprctl calls: 1 profile, 2 focus before, 3 focus after.
        self.env["STUB_FOCUS_MOVE_AT"] = "3"
        dictate(self.env)
        self.assertEqual([line for line in log_lines(self.env, "ydotool") if line.startswith("key")], [])
        self.assertEqual(read_log_file(self.env, "clipboard.txt").split("\n--\n")[0], LONG)
        row = (self.tmp / "data" / "ormus-voice" / "history.jsonl").read_text()
        self.assertIn('"method":"clipboard-divert"', row)
        self.assertIn('"diverted":1', row)

    def test_focus_steady_injects(self):
        dictate(self.env)
        self.assertIn(CTRL_V, log_lines(self.env, "ydotool"))
        self.assertIn('"diverted":0', (self.tmp / "data" / "ormus-voice" / "history.jsonl").read_text())


class Forecast(unittest.TestCase):
    """The pill says what will happen to the words: verbatim or the Express style on start, the paste key on a divert."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_FLOW_PILL="1", STUB_TEXT=LONG)
        conf = self.tmp / "config" / "ormus-voice"
        conf.mkdir(parents=True)
        shutil.copy(REPO / "config" / "app-profiles.conf", conf / "app-profiles.conf")
        self.conf = conf / "voice-flow.conf"
        self.pill_state = self.tmp / "run" / "ormus-voice" / "pill.state"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self):
        r = subprocess.run([str(BIN / "voice-flow")], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_terminal_forecasts_the_prompt_style(self):
        self.env["STUB_CLASS"] = "foot"
        self.start()
        self.assertEqual(self.pill_state.read_text(), "listening:prompt")

    def test_a_listed_app_forecasts_verbatim(self):
        (self.conf.parent / "app-profiles.conf").write_text("foot  verbatim\n")
        self.env["STUB_CLASS"] = "foot"
        self.start()
        self.assertEqual(self.pill_state.read_text(), "listening:verbatim")

    def test_a_browser_forecasts_the_prompt_style(self):
        self.env["STUB_CLASS"] = "firefox"
        self.start()
        self.assertEqual(self.pill_state.read_text(), "listening:prompt")

    def test_a_chosen_express_is_the_forecast(self):
        self.env["STUB_CLASS"] = "firefox"
        self.conf.write_text("VOICE_FLOW_EXPRESS=formal\n")
        self.start()
        self.assertEqual(self.pill_state.read_text(), "listening:formal")

    def test_express_verbatim_forecasts_verbatim(self):
        self.env["STUB_CLASS"] = "firefox"
        self.conf.write_text("VOICE_FLOW_EXPRESS=verbatim\n")
        self.start()
        self.assertEqual(self.pill_state.read_text(), "listening:verbatim")

    def test_rewrite_off_forecasts_verbatim(self):
        self.env["STUB_CLASS"] = "firefox"
        self.conf.write_text("VOICE_FLOW_REWRITE=off\n")
        self.start()
        self.assertEqual(self.pill_state.read_text(), "listening:verbatim")

    def test_a_divert_in_a_terminal_names_ctrl_shift_v(self):
        # hyprctl calls with the pill on: 1 forecast, 2 profile, 3 focus before, 4 focus after.
        self.env.update(STUB_CLASS="foot", STUB_FOCUS_MOVE_AT="4")
        dictate(self.env)
        self.assertTrue(self.pill_state.read_text().startswith("copied:Ctrl+Shift+V "), self.pill_state.read_text())
        self.assertIn("Ctrl+Shift+V", "\n".join(log_lines(self.env, "notify-send")))

    def test_the_pill_says_that_an_unclear_part_was_cut(self):
        self.env.update(STUB_DROP="cut", STUB_TEXT="Water the plants.")
        dictate(self.env)
        state = self.pill_state.read_text()
        self.assertTrue(state.startswith("done:"), state)
        self.assertIn("cut", state)
        self.assertIn("Water the plants.", state)

    def test_a_divert_elsewhere_names_ctrl_v(self):
        self.env.update(STUB_CLASS="firefox", STUB_FOCUS_MOVE_AT="4")
        dictate(self.env)
        self.assertTrue(self.pill_state.read_text().startswith("copied:Ctrl+V "), self.pill_state.read_text())


class TakeLog(unittest.TestCase):
    """Every take leaves a line in history.jsonl, so no words are lost on the way: a dropped take
    names its reason, a failed injection leaves the words on the clipboard, and with
    VOICE_FLOW_LOG_TEXT=1 the line keeps what whisper heard beside what landed."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_FLOW_PILL="0", STUB_TEXT=LONG, STUB_CLASS="firefox")
        conf = self.tmp / "config" / "ormus-voice"
        conf.mkdir(parents=True)
        shutil.copy(REPO / "config" / "app-profiles.conf", conf / "app-profiles.conf")
        self.conf = conf / "voice-flow.conf"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rows(self) -> list[dict]:
        path = self.tmp / "data" / "ormus-voice" / "history.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_a_dropped_take_names_its_reason(self):
        self.env.update(STUB_TEXT="", STUB_DROP="junk -5.92", STUB_RAW="what the room said")
        r = dictate(self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        [row] = self.rows()
        self.assertEqual(row["method"], "dropped")
        self.assertEqual(row["dropped"], "junk -5.92")
        self.assertEqual(row["words"], 0)
        self.assertNotIn("raw", row)  # counts only unless VOICE_FLOW_LOG_TEXT=1
        self.assertNotIn("text", row)

    def test_a_dropped_take_keeps_what_was_heard_when_text_is_on(self):
        self.conf.write_text("VOICE_FLOW_LOG_TEXT=1\n")
        self.env.update(STUB_TEXT="", STUB_DROP="hallucination", STUB_RAW="thank you thank you")
        dictate(self.env)
        [row] = self.rows()
        self.assertEqual(row["dropped"], "hallucination")
        self.assertEqual(row["raw"], "thank you thank you")

    def test_a_take_with_no_reason_still_counts_as_dropped(self):
        self.env["STUB_TEXT"] = ""
        dictate(self.env)
        [row] = self.rows()
        self.assertEqual(row["method"], "dropped")
        self.assertTrue(row["dropped"])

    def test_an_engine_that_fails_early_never_shows_the_last_takes_words(self):
        """The engine can exit before it clears its files (a missing model, a double press, a
        crash): the take log must not show the previous take's words or reason."""
        self.conf.write_text("VOICE_FLOW_LOG_TEXT=1\n")
        state = self.tmp / "run" / "ormus-voice"
        state.mkdir(parents=True, exist_ok=True)
        (state / "last-raw").write_text("words of an earlier take")
        (state / "last-drop").write_text("junk -5.9")
        self.env["STUB_TEXT"] = ""
        dictate(self.env)
        [row] = self.rows()
        self.assertNotIn("raw", row)
        self.assertEqual(row["dropped"], "no text")

    def test_a_new_take_log_is_the_owners_only(self):
        dictate(self.env)
        log = self.tmp / "data" / "ormus-voice" / "history.jsonl"
        self.assertEqual(log.stat().st_mode & 0o777, 0o600)

    def test_the_rewrite_keeps_the_heard_words_beside_the_text(self):
        self.conf.write_text("VOICE_FLOW_LOG_TEXT=1\n")
        self.env["STUB_RAW"] = "um so these words are long enough that voice flow pastes them"
        dictate(self.env)
        [row] = self.rows()
        self.assertEqual(row["text"], LONG)
        self.assertEqual(row["raw"], self.env["STUB_RAW"])
        self.assertNotIn("dropped", row)

    def test_no_raw_when_it_is_the_text(self):
        self.conf.write_text("VOICE_FLOW_LOG_TEXT=1\n")
        self.env["STUB_RAW"] = LONG
        dictate(self.env)
        [row] = self.rows()
        self.assertNotIn("raw", row)

    def test_a_failed_type_leaves_the_words_on_the_clipboard(self):
        self.env.update(STUB_TEXT="short words", STUB_YDOTOOL_FAIL="type")
        r = dictate(self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read_log_file(self.env, "clipboard.txt").split("\n--\n")[0], "short words")
        [row] = self.rows()
        self.assertEqual(row["method"], "clipboard-divert")
        self.assertEqual(row["diverted"], 1)

    def test_a_failed_paste_chord_keeps_the_words_on_the_clipboard(self):
        self.env["STUB_YDOTOOL_FAIL"] = "key"
        r = dictate(self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        clipboard = read_log_file(self.env, "clipboard.txt").split("\n--\n")
        self.assertEqual(clipboard[0], LONG)
        self.assertNotIn("OLD", clipboard)  # the old clipboard never comes back over the words
        [row] = self.rows()
        self.assertEqual(row["method"], "clipboard-divert")

    def test_an_unknown_method_still_keeps_the_words(self):
        self.conf.write_text("VOICE_FLOW_METHOD=telepathy\n")
        r = dictate(self.env)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(read_log_file(self.env, "clipboard.txt").split("\n--\n")[0], LONG)
        [row] = self.rows()
        self.assertEqual(row["method"], "clipboard-divert")


if __name__ == "__main__":
    unittest.main()
