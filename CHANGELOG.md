# Changelog

## Unreleased

- A silent end no longer deletes a take. Whisper invents words after the speech stops, and the junk gate gave the whole take one score, so a long dictation could be dropped, or pasted with the invented tail. The gate now judges each segment: the spoken segments are pasted, the invented ones are cut with a notice, and with `VOICE_FLOW_LOG_TEXT=1` the take list shows everything whisper heard. Noise with one stock phrase is still junk.
- `VOICE_PASTE_UPLOAD=opus` now covers the pill's live words too: each tick sends about 24 KB instead of 192 KB, so on a slow uplink the live words no longer hold up the take.
- The panel copies a part of a take: select words and Copy becomes Copy selection, or open Sentences and click one. What was heard before the clean-up is behind a Heard button, a dropped take says why in plain words, and open parts stay open when a new take arrives.
- The panel fits a narrow window: its rows wrap. In a tiled window under about 800 px the right side was cut off, and every Copy button with it.
- Every take leaves a line in `history.jsonl`, the dropped ones too (`"method":"dropped"` and its `"dropped"` reason; from the phone, `"method":"api"` with `"dropped"`, also for `no_engine` and `bad_audio`). With `VOICE_FLOW_LOG_TEXT=1` a line keeps `"raw"`, what whisper heard, when it differs from the text: the words before the rewrite, or the words a gate dropped. `whisper-paste` leaves them in `$XDG_RUNTIME_DIR/ormus-voice/last-raw` (mode 600).
- A failed take never shows the previous take's words: `voice-flow` and `vf` clear `last-raw` and `last-drop` before the engine runs. A new `history.jsonl` is created mode 600.
- A failed injection keeps the words on the clipboard: a failed type (a dead `ydotoold`), a failed `wl-copy` or an unknown `VOICE_FLOW_METHOD` diverts, and a failed paste chord no longer restores the old clipboard over the words. Before, the take ended with the words nowhere and no history line.
- The web page (`voice-flow-web`) opens on the takes: a Last take card, then every take newest first, by day, with search, the filters All / On the clipboard / Dropped, and Copy on each take (Copy what was heard for a dropped one). A new take shows within 3 s, never while text is selected. It needs a key made at each start (`web.token`, mode 600): `voice-flow-web` and the panel open it with the key, so another account on the machine cannot read the takes. It answers only its own host name (and `VOICE_FLOW_WEB_HOSTS`) and takes a change only as JSON from its own origin.
- A clean, neutral look for the web page and the panel: one bordered take list with day rows, shadcn-style tabs for the filters and the settings, settings as rows with a description, neutral charts (the speed line breaks on a day with no take). Small text and the focus ring meet WCAG contrast. The panel keeps the desktop theme's colors, with soft borders and underline tabs. The Live partial words setting shows On when the config does not set it, as both engines do.
- The panel has a Takes tab with the same list, search, filters and Copy, and Copy last take; the dictionary moves to a second tab. Dropped takes are counted apart, and the phone's takes are counted (the count missed `"ts": "` with a space).

- The Herdr desktop app (window class `herdr-app`) gets Ctrl+Shift+V, as the other terminals do. It got Ctrl+V, which Herdr binds to image paste on Linux, so a long dictation did not land.
- `voice-flow-api`: the Super+H pipeline over HTTP for a phone (`GET /v1/health`, `POST /v1/dictate`). Ships dark: a user unit that install.sh copies and does not enable. `whisper-paste --file PATH` takes a finished take; `VOICE_PASTE_REPORT_DIR` and `VOICE_REWRITE_STATUS_FILE` let a caller read the raw text, engine, timings and rewrite outcome. Super+H is unchanged when they are unset.
- A failing local `whisper-cli` ends the take as an empty transcript: the pill names the reason and the temp WAV is removed. It used to end `whisper-paste` with no text and no reason.
- `VOICE_PASTE_UPLOAD=opus` sends the take to the whisper server as Opus 32 kbit/s, for a slow uplink. WAV stays the default; a failed encode sends the WAV; the local `whisper-cli` reads the WAV.

## 1.0.0: public release

- The repo is public: whisper and Ollama hosts come from `voice-flow.conf` (this machine by default), and the tree names no private host, client or person (`tests/test_public.py` checks every file).
- MIT license, README for a fresh install, issue forms for bugs and feedback.
