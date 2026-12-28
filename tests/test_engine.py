"""whisper-paste and voice-train: the silence gate, the remote failover and the CPU-only fallback.

Run: python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from stubs import BIN, DEAD_PID, log_lines, make_env, silent_wav, tmpdir


class WhisperPaste(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_PASTE_QUIET="1")
        models = self.tmp / "data" / "ormus-voice" / "models"
        models.mkdir(parents=True)
        (models / "ggml-base.en.bin").write_bytes(b"model")
        run = self.tmp / "run" / "ormus-voice"
        run.mkdir(parents=True)
        self.wav = silent_wav(self.tmp / "take.wav")
        (run / "recording.state").write_text(f"{DEAD_PID}:{self.wav}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stop(self) -> subprocess.CompletedProcess:
        self.env["VOICE_PASTE_PHASE"] = "stop"
        return subprocess.run([str(BIN / "whisper-paste")], env=self.env, capture_output=True, text=True)

    def test_silence_gate_drops_a_quiet_take(self):
        self.env["STUB_RMS"] = "0.0010"
        r = self.stop()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(log_lines(self.env, "curl"), [])

    def test_remote_text_passes_through(self):
        self.env["STUB_CURL_OUT"] = "  Hello there.  "
        r = self.stop()
        self.assertEqual(r.stdout.strip(), "Hello there.")
        self.assertEqual(log_lines(self.env, "whisper-cli"), [])

    def test_empty_remote_answer_is_not_a_fallback(self):
        self.env["STUB_CURL_OUT"] = ""
        r = self.stop()
        self.assertEqual(r.stdout, "")
        self.assertEqual(log_lines(self.env, "whisper-cli"), [])

    def test_local_fallback_is_cpu_only(self):
        self.env["STUB_CURL_EXIT"] = "7"
        r = self.stop()
        self.assertEqual(r.stdout.strip(), "LOCAL")
        calls = log_lines(self.env, "whisper-cli")
        self.assertEqual(len(calls), 1)
        self.assertIn(" -ng ", " " + calls[0] + " ")
        self.assertNotIn("-dev", calls[0])

    def test_a_failing_local_whisper_ends_the_take_cleanly(self):
        """No host served and whisper-cli failed: the take ends as empty, with its reason and no temp file left."""
        scratch = self.tmp / "scratch"
        scratch.mkdir()
        (self.tmp / "stubs" / "whisper-cli").write_text("#!/usr/bin/env bash\nexit 127\n")
        self.env.update(STUB_CURL_EXIT="7", TMPDIR=str(scratch))
        r = self.stop()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual((self.tmp / "run" / "ormus-voice" / "last-drop").read_text(), "empty")
        self.assertEqual(sorted(p.name for p in scratch.iterdir()), [])

    def test_the_heard_words_wait_in_last_raw_for_the_owner_only(self):
        """last-raw holds the transcript before substitutions and the rewrite, mode 600."""
        self.env["STUB_CURL_OUT"] = "  Hello there.  "
        self.stop()
        raw = self.tmp / "run" / "ormus-voice" / "last-raw"
        self.assertEqual(raw.read_text(), "Hello there.")
        self.assertEqual(raw.stat().st_mode & 0o777, 0o600)

    def test_a_new_take_never_shows_the_old_raw(self):
        old = self.tmp / "run" / "ormus-voice" / "last-raw"
        old.write_text("words of an earlier take")
        self.env["STUB_RMS"] = "0.0010"  # the silence gate: nothing is heard this time
        self.stop()
        self.assertFalse(old.exists())

    def test_an_api_take_leaves_super_h_files_alone(self):
        """voice-flow-api reads its own report dir; last-raw belongs to Super+H."""
        report = self.tmp / "report"
        report.mkdir()
        self.env.update(STUB_CURL_OUT="Hello there.", VOICE_PASTE_REPORT_DIR=str(report))
        self.stop()
        self.assertEqual((report / "raw").read_text(), "Hello there.")
        self.assertFalse((self.tmp / "run" / "ormus-voice" / "last-raw").exists())


class VoiceTrain(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_TRAIN_TAKES="1")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_an_answering_host_that_hears_nothing_is_final(self):
        self.env["STUB_CURL_OUT"] = ""
        r = subprocess.run([str(BIN / "voice-train"), "PyTorch"], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("heard nothing", r.stdout)
        self.assertEqual(log_lines(self.env, "whisper-cli"), [])

    def test_local_fallback_is_cpu_only(self):
        self.env["STUB_CURL_EXIT"] = "7"
        subprocess.run([str(BIN / "voice-train"), "PyTorch"], env=self.env, capture_output=True, text=True)
        calls = log_lines(self.env, "whisper-cli")
        self.assertEqual(len(calls), 1)
        self.assertIn(" -ng ", " " + calls[0] + " ")


if __name__ == "__main__":
    unittest.main()


class Hosts(unittest.TestCase):
    """Speech goes to this machine's :8093 first unless voice-flow.conf names the hosts; the LLM
    steps go to this machine's Ollama unless it names others."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_PASTE_QUIET="1", VOICE_TRAIN_TAKES="1")
        models = self.tmp / "data" / "ormus-voice" / "models"
        models.mkdir(parents=True)
        (models / "ggml-base.en.bin").write_bytes(b"model")
        run = self.tmp / "run" / "ormus-voice"
        run.mkdir(parents=True)
        self.wav = silent_wav(self.tmp / "take.wav")
        (run / "recording.state").write_text(f"{DEAD_PID}:{self.wav}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_whisper_paste_asks_this_machine_first(self):
        self.env.update(VOICE_PASTE_PHASE="stop", STUB_CURL_OUT="Hi.")
        subprocess.run([str(BIN / "whisper-paste")], env=self.env, capture_output=True, text=True)
        self.assertIn("http://127.0.0.1:8093/inference", log_lines(self.env, "curl")[0])

    def test_voice_train_asks_this_machine_first(self):
        self.env["STUB_CURL_OUT"] = "Hi."
        subprocess.run([str(BIN / "voice-train"), "PyTorch"], env=self.env, capture_output=True, text=True)
        self.assertIn("http://127.0.0.1:8093/inference", log_lines(self.env, "curl")[0])

    def test_rewrite_runs_qwen_on_this_machine_by_default(self):
        self.env["STUB_OLLAMA_RESPONSE"] = '{"response":"Hello there."}'
        r = subprocess.run([str(BIN / "voice-rewrite-ollama")], input="um hello there",
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "Hello there.")
        log = "\n".join(log_lines(self.env, "curl"))
        self.assertTrue(log.startswith("-s --connect-timeout 0.4 -m 1 http://127.0.0.1:11434/api/version"), log[:120])
        self.assertIn('"model": "qwen3:32b"', log)
        self.assertIn('"think": false', log)

    def test_rewrite_passes_through_when_no_host_answers(self):
        self.env["STUB_CURL_EXIT"] = "7"
        r = subprocess.run([str(BIN / "voice-rewrite-ollama")], input="um hello there",
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "um hello there")

    def test_agent_asks_this_machine_by_default(self):
        self.env["STUB_OLLAMA_RESPONSE"] = '{"response":"42"}'
        r = subprocess.run([str(BIN / "voice-agent-ollama")], input="what is six times seven",
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "42")
        self.assertIn("http://127.0.0.1:11434/api/version", log_lines(self.env, "curl")[0])

    def conf(self, text: str) -> None:
        d = self.tmp / "config" / "ormus-voice"
        d.mkdir(parents=True, exist_ok=True)
        (d / "voice-flow.conf").write_text(text)

    def test_the_conf_names_the_hosts(self):
        """Each tool reads voice-flow.conf itself, run by voice-flow or on its own."""
        self.conf('VOICE_FLOW_METHOD=auto\nVOICE_PASTE_REMOTE_HOSTS="192.0.2.7:8093 127.0.0.1:8093"\n'
                  'OLLAMA_HOSTS="http://192.0.2.7:11434"\n')
        self.env.update(VOICE_PASTE_PHASE="stop", STUB_CURL_OUT="Hi.", STUB_OLLAMA_RESPONSE='{"response":"x"}')
        for tool, args, want in (("whisper-paste", [], "http://192.0.2.7:8093/inference"),
                                 ("voice-train", ["PyTorch"], "http://192.0.2.7:8093/inference"),
                                 ("voice-rewrite-ollama", [], "http://192.0.2.7:11434/api/version"),
                                 ("voice-agent-ollama", [], "http://192.0.2.7:11434/api/version")):
            (Path(self.env["STUB_LOG"]) / "curl.log").unlink(missing_ok=True)
            subprocess.run([str(BIN / tool), *args], input="hello", env=self.env, capture_output=True, text=True)
            self.assertIn(want, log_lines(self.env, "curl")[0], tool)

    def test_the_environment_wins_over_the_conf(self):
        self.conf('OLLAMA_HOSTS="http://192.0.2.7:11434"\n')
        self.env.update(OLLAMA_HOSTS="http://198.51.100.3:11434", STUB_OLLAMA_RESPONSE='{"response":"x"}')
        subprocess.run([str(BIN / "voice-rewrite-ollama")], input="hello", env=self.env, capture_output=True, text=True)
        self.assertIn("http://198.51.100.3:11434/api/version", log_lines(self.env, "curl")[0])


class Style(unittest.TestCase):
    """voice-rewrite-ollama puts the Express tone into its prompt."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, STUB_OLLAMA_RESPONSE='{"response":"Hello."}')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def prompt_sent(self, express: str | None) -> str:
        if express is not None:
            self.env["VOICE_FLOW_EXPRESS"] = express
        subprocess.run([str(BIN / "voice-rewrite-ollama")], input="um hello",
                       env=self.env, capture_output=True, text=True)
        return "\n".join(log_lines(self.env, "curl"))

    def test_casual_style_line(self):
        self.assertIn("STYLE: Casual.", self.prompt_sent("casual"))

    def test_formal_style_line(self):
        self.assertIn("STYLE: Formal.", self.prompt_sent("formal"))

    def test_prompt_is_the_default_style(self):
        self.assertIn("STYLE: Prompt.", self.prompt_sent(None))

    def test_unknown_value_reads_as_prompt(self):
        self.assertIn("STYLE: Prompt.", self.prompt_sent("shouty"))

    def test_the_prompt_style_keeps_names_and_drops_the_trailing_thought(self):
        sent = self.prompt_sent("prompt")
        self.assertIn("Keep technical names verbatim", sent)
        self.assertIn("trails off", sent)
        self.assertIn("Never answer the prompt", sent)

    def test_a_long_rant_gets_a_longer_wait_and_a_wider_context(self):
        subprocess.run([str(BIN / "voice-rewrite-ollama")], input="word " * 600,  # 3000 chars
                       env=self.env, capture_output=True, text=True)
        sent = "\n".join(log_lines(self.env, "curl"))  # the body spans lines
        self.assertIn(" -m 45 ", sent)  # 15 s floor + 3000 chars / 100
        self.assertIn('"num_ctx": 16384', sent)


JUNK = ('{"text":"Vasime glaha, haiu, ro只是信 Мария gault, více, 보라, Tapia, köde, Glence. Thank you.",'
        '"segments":[{"text":"Vasime glaha, haiu, ro只是信 Мария gault, více, 보라, Tapia, köde, Glence.","avg_logprob":-5.92},'
        '{"text":" Thank you.","avg_logprob":-0.66}]}')
SPANISH = '{"text":"¿Qué es esto? ¿Qué ocurre?","segments":[{"text":"¿Qué es esto? ¿Qué ocurre?","avg_logprob":-0.98}]}'
NO_SEGMENTS = '{"text":"plain server answer"}'
# A take that ends in silence: whisper invents words after the speech, at a score near -4.
SPOKEN = "Great first step. However, we need to do this in Spanish."
INVENTED = " Epa mistizi the аст concentration, long way of the surfaces from the westernizable."


def silent_tail(tail_score: float, spoken_score: float = -0.06) -> str:
    return json.dumps({"text": SPOKEN + INVENTED, "segments": [
        {"text": " Great first step.", "avg_logprob": spoken_score},
        {"text": " However, we need to do this in Spanish.", "avg_logprob": spoken_score},
        {"text": INVENTED, "avg_logprob": tail_score}]})


class JunkGate(unittest.TestCase):
    """Whisper's own confidence decides: a transcript with a low log-prob is junk and is dropped."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_PASTE_QUIET="1", VOICE_PASTE_PHASE="stop")
        models = self.tmp / "data" / "ormus-voice" / "models"
        models.mkdir(parents=True)
        (models / "ggml-base.en.bin").write_bytes(b"model")
        run = self.tmp / "run" / "ormus-voice"
        run.mkdir(parents=True)
        (run / "recording.state").write_text(f"{DEAD_PID}:{silent_wav(self.tmp / 'take.wav')}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stop(self, answer: str) -> subprocess.CompletedProcess:
        self.env["STUB_CURL_OUT"] = answer
        return subprocess.run([str(BIN / "whisper-paste")], env=self.env, capture_output=True, text=True)

    def test_the_2018_junk_is_dropped(self):
        r = self.stop(JUNK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("junk", (self.tmp / "run" / "ormus-voice" / "last-drop").read_text())

    def test_spanish_speech_passes(self):
        self.assertEqual(self.stop(SPANISH).stdout.strip(), "¿Qué es esto? ¿Qué ocurre?")

    def test_a_silent_end_does_not_take_the_spoken_words_with_it(self):
        """The whole take scores below the gate (-2.6), its spoken segments score -0.06."""
        self.assertEqual(self.stop(silent_tail(-4.4)).stdout.strip(), SPOKEN)

    def test_invented_words_go_also_when_the_whole_take_passes(self):
        """The whole take scores above the gate, so the invented tail used to be pasted."""
        self.assertEqual(self.stop(silent_tail(-1.7)).stdout.strip(), SPOKEN)

    def test_the_cut_words_stay_in_last_raw(self):
        self.stop(silent_tail(-4.4))
        raw = (self.tmp / "run" / "ormus-voice" / "last-raw").read_text()
        self.assertIn("westernizable", raw)

    def test_a_silent_end_does_not_delete_quiet_speech(self):
        """Each spoken segment passes the gate alone (-1.3), so the tail must not decide for it."""
        self.assertEqual(self.stop(silent_tail(-4.4, spoken_score=-1.3)).stdout.strip(), SPOKEN)

    def test_a_stock_phrase_in_noise_is_still_junk(self):
        """Noise often gives one confident phrase; a few words do not make a take of it."""
        for phrase in (" Bye bye.", " Gracias.", " Thanks for watching!"):
            r = self.stop(json.dumps({"text": INVENTED + phrase, "segments": [
                {"text": INVENTED, "avg_logprob": -5.9}, {"text": phrase, "avg_logprob": -0.6}]}))
            self.assertEqual(r.stdout, "", phrase)
            self.tearDown()
            self.setUp()

    def test_a_short_clear_take_survives_its_silent_end(self):
        r = self.stop(json.dumps({"text": " Send it now." + INVENTED, "segments": [
            {"text": " Send it now.", "avg_logprob": -0.1}, {"text": INVENTED, "avg_logprob": -4.0}]}))
        self.assertEqual(r.stdout.strip(), "Send it now.")

    def test_a_cut_leaves_word_for_the_pill(self):
        self.stop(silent_tail(-4.4))
        self.assertEqual((self.tmp / "run" / "ormus-voice" / "last-drop").read_text(), "cut")

    def test_lines_are_trimmed_the_same_in_both_engines(self):
        r = self.stop(json.dumps({"text": "x", "segments": [
            {"text": " one two three\n", "avg_logprob": -0.1}, {"text": " four five", "avg_logprob": -0.1},
            {"text": INVENTED, "avg_logprob": -4.0}]}))
        self.assertEqual(r.stdout.strip(), "one two three\nfour five")

    def test_a_segment_without_a_score_turns_the_cut_off(self):
        self.assertEqual(self.stop(json.dumps({"text": SPOKEN, "segments": [
            {"text": " Great first step.", "avg_logprob": -4.0},
            {"text": " However, we need to do this in Spanish."}]})).stdout.strip(), SPOKEN)

    def test_a_space_after_the_limit_changes_nothing(self):
        self.env["VOICE_PASTE_MIN_LOGPROB"] = "-1.5 "
        self.assertEqual(self.stop(silent_tail(-4.4)).stdout.strip(), SPOKEN)

    def test_a_server_without_segments_is_not_gated(self):
        self.assertEqual(self.stop(NO_SEGMENTS).stdout.strip(), "plain server answer")

    def test_a_text_only_server_still_works(self):
        self.assertEqual(self.stop("Hello there.").stdout.strip(), "Hello there.")

    def test_silence_names_its_reason(self):
        self.env["STUB_RMS"] = "0.0010"
        self.stop(SPANISH)
        self.assertIn("silent", (self.tmp / "run" / "ormus-voice" / "last-drop").read_text())

    def test_a_junk_drop_keeps_what_whisper_heard(self):
        """The gate can be wrong: the words it dropped wait in last-raw for the take log."""
        self.stop(JUNK)
        raw = (self.tmp / "run" / "ormus-voice" / "last-raw").read_text()
        self.assertIn("Vasime glaha", raw)


class TakeLength(unittest.TestCase):
    """A long take is kept whole: no two-minute cap on the recorder, and whisper gets time for the length of the take."""

    def setUp(self):
        self.tmp = tmpdir()
        self.env = make_env(self.tmp, VOICE_PASTE_QUIET="1")
        models = self.tmp / "data" / "ormus-voice" / "models"
        models.mkdir(parents=True)
        (models / "ggml-base.en.bin").write_bytes(b"model")
        (self.tmp / "run" / "ormus-voice").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_recorder_runs_an_hour_not_two_minutes(self):
        self.env["VOICE_PASTE_PHASE"] = "start"
        subprocess.run([str(BIN / "whisper-paste")], env=self.env, capture_output=True, text=True)
        calls = log_lines(self.env, "arecord")
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(" -d 3600 ", " " + calls[0] + " ")

    def test_whisper_waits_a_tenth_of_the_take_over_the_floor(self):
        wav = silent_wav(self.tmp / "take.wav", seconds=300)  # a five-minute rant
        (self.tmp / "run" / "ormus-voice" / "recording.state").write_text(f"{DEAD_PID}:{wav}")
        self.env.update(VOICE_PASTE_PHASE="stop", STUB_CURL_OUT="Hello there.")
        r = subprocess.run([str(BIN / "whisper-paste")], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "Hello there.", r.stderr)
        calls = [c for c in log_lines(self.env, "curl") if "/inference" in c]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(" -m 36 ", " " + calls[0] + " ")  # 6 s floor + 300 s / 10


FFMPEG_STUB = r'''#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG/ffmpeg.log"
[ -n "${STUB_FFMPEG_EXIT:-}" ] && exit "$STUB_FFMPEG_EXIT"
for last; do :; done
printf 'OggS' > "$last"
'''


class Upload(unittest.TestCase):
    """VOICE_PASTE_UPLOAD=opus sends the take to the whisper server as Opus, about a tenth of the
    WAV, for a slow uplink. WAV stays the default, a failed encode sends the WAV, and the local
    whisper-cli still reads the WAV."""

    def setUp(self):
        self.tmp = tmpdir()
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        self.env = make_env(self.tmp, VOICE_PASTE_QUIET="1", VOICE_PASTE_PHASE="stop", STUB_CURL_OUT="Hi.",
                            TMPDIR=str(self.scratch))
        ffmpeg = self.tmp / "stubs" / "ffmpeg"
        ffmpeg.write_text(FFMPEG_STUB)
        ffmpeg.chmod(0o755)
        models = self.tmp / "data" / "ormus-voice" / "models"
        models.mkdir(parents=True)
        (models / "ggml-base.en.bin").write_bytes(b"model")
        run = self.tmp / "run" / "ormus-voice"
        run.mkdir(parents=True)
        (run / "recording.state").write_text(f"{DEAD_PID}:{silent_wav(self.tmp / 'take.wav')}")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def uploaded(self) -> str:
        r = subprocess.run([str(BIN / "whisper-paste")], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [c for c in log_lines(self.env, "curl") if "/inference" in c]
        self.assertEqual(len(calls), 1, calls)
        return calls[0]

    def test_wav_is_the_default(self):
        self.assertRegex(self.uploaded(), r"file=@\S+\.wav\b")
        self.assertEqual(log_lines(self.env, "ffmpeg"), [])

    def test_opus_sends_an_ogg(self):
        self.env["VOICE_PASTE_UPLOAD"] = "opus"
        self.assertRegex(self.uploaded(), r"file=@\S+\.ogg\b")
        encode = log_lines(self.env, "ffmpeg")
        self.assertEqual(len(encode), 1, encode)
        self.assertIn("-c:a libopus", encode[0])
        self.assertIn("-b:a 32k", encode[0])

    def test_the_conf_turns_it_on(self):
        d = self.tmp / "config" / "ormus-voice"
        d.mkdir(parents=True)
        (d / "voice-flow.conf").write_text('VOICE_PASTE_UPLOAD=opus\n')
        self.assertRegex(self.uploaded(), r"file=@\S+\.ogg\b")

    def test_a_failed_encode_sends_the_wav(self):
        self.env.update(VOICE_PASTE_UPLOAD="opus", STUB_FFMPEG_EXIT="1")
        self.assertRegex(self.uploaded(), r"file=@\S+\.wav\b")

    def test_the_local_fallback_reads_the_wav(self):
        self.env.update(VOICE_PASTE_UPLOAD="opus", STUB_CURL_EXIT="7")
        subprocess.run([str(BIN / "whisper-paste")], env=self.env, capture_output=True, text=True)
        calls = log_lines(self.env, "whisper-cli")
        self.assertEqual(len(calls), 1, calls)
        self.assertRegex(calls[0], r" -f \S+\.wav ")

    def test_no_encoded_file_is_left_behind(self):
        self.env["VOICE_PASTE_UPLOAD"] = "opus"
        self.uploaded()
        self.assertEqual(sorted(p.name for p in self.scratch.iterdir()), [])
