# Speech Tool

## Contributing and privacy

Read [PRIVACY.md](PRIVACY.md) before publishing changes. Install the commit/push
guards with `git config core.hooksPath .githooks`. Use synthetic test data and a
GitHub noreply commit email. Commit verified meaningful changes and push only to
the approved remote; personal data and local runtime snapshots stay off GitHub.
Personal glossary corrections belong in ignored `docs/asr_lexicon.local.json`.

macOS-first local speech ingestion: capture, persist raw audio, local ASR, LM polish, durable history.

Open **Speech Tool** from Spotlight, or press **Control-Option-L** to open a new lecture and start recording. Cursor and a terminal are not required. Chrome must have microphone permission once. When Calendar access is allowed, Control-Option-L prefills **Course** from the event that overlaps now (local macOS Calendar only; no Google OAuth).

## Daily use

### September 10: notes-first and meaning-preserving questions

Lecture notes have a larger, resizable editor; the raw and AI-cleaned transcript
panes are collapsed until needed. Command-Enter in the notes asks about the
selected thought/current line without replacing your notes or existing question.
Command-Enter in the question composer uses that question instead.

**Polish wording only** is the default: preserve subject, scope and uncertainty.
**Explore my question** is explicit and may return a clarification if intent is
unclear. **Use lecture context** is opt-in and defaults off. Context must not
redirect a question to another topic; previous-course memory is not included.
Suggestions still require explicit application. AI adherence is not guaranteed;
compare the original with the suggestion before using it.

### Audio reference copies (non-destructive, opt-in)

`python -m speech_tool.archive --root STORE --destination ARCHIVE` is a dry run.
Add `--apply` for verified lossless FLAC copies of WAV files, or `--apply --watch` to process
future transcribed files automatically. It skips failed/untranscribed files,
checks full decoding and duration, writes source/archive hashes and retains every
original. Already-compressed WebM is retained unchanged. Native decoded PCM must
match exactly for lossless copies. `--lossy` explicitly enables experimental
Opus32 copies; a real sample showed substantial ASR differences, so these must
not replace originals. `--event-id ID` and `--limit N` bound a test batch. Interrupted lock or
uncommitted output is left for inspection, never overwritten automatically.

This is **not enabled as a background service**: lossy copies need quality review
and add disk usage while originals remain. There is no delete/replace switch.
Actual space reclamation requires an approved retention policy. Do not treat
decoded-duration agreement as proof of speech clarity or transcription accuracy.

The installed app lives in `~/Applications/Speech Tool.app`. It starts the user-scoped background service when needed:

```bash
open -a "Speech Tool"
```

`com.speechtool.server` starts at login and restarts after exit. Runtime dependencies and a versioned application snapshot live under `~/Library/Application Support/SpeechTool/runtime/`, not the cloud-evictable Desktop virtual environment. HTTP starts before Whisper warmup; recording does not wait for polishing. The service uses `--no-replace` and never kills another listener on port 8787.

Rotating application logs live in `~/Library/Application Support/SpeechTool/runtime/logs/`. Each line is timestamped key=value with a stage such as `asr`, `polish`, `retention`, or `server`, and `runtime/logs/speech_tool.errors.log` keeps errors only. See [docs/logging.md](docs/logging.md) for rotation settings and grep examples.

```bash
curl -sf http://127.0.0.1:8787/api/health
```

Default ASR is `mlx-community/whisper-small-mlx`. Optional:

```bash
export SPEECH_TOOL_ASR_MODEL=mlx-community/whisper-tiny-mlx   # faster, worse quality
export SPEECH_TOOL_OPENCODE_MODEL=opencode/mimo-v2.6-flash-free
```

Default cleanup uses OpenCode. Free-tier models may refuse non-interactive CLI
calls; when that happens the UI keeps the raw transcript and reports cleanup as
paused, including about how long automatic retries wait. **Retry cleanup** tries
again immediately. A question-helper outage is reported separately and leaves
the question box unchanged. Override the model or provider credentials locally
if cleanup must stay enabled.

## Late-to-lecture

Global hotkey: **Control-Option-L**. The server is started automatically when necessary. Chrome should already have microphone permission for `127.0.0.1`. An existing recording in another tab is protected, not closed.

Equivalent commands:

```bash
./scripts/start-lecture.sh
# or
open "http://127.0.0.1:8787/?mode=lecture&record=1"
```

That opens a new Chrome tab in Lecture mode and starts a new session immediately. Recording is on when Lecture is selected, the button is a red rounded square, and the timer is ticking. **Discard** drops only the part still recording, including its browser backup, so a failed lecture delete does not upload that part later. Earlier lecture parts and earlier note rounds stay saved, and the status says so. If the empty lecture or the new note cannot be deleted, the status says that. If a saved browser backup cannot be removed, the status says that part can still upload. A part that never saved a browser backup is not described as waiting to upload. A lecture left running auto-stops after **2 hours**. Saved audio keeps uploading and transcribing in the background. Record/Stop stay visible at the bottom; scroll the lecture pane, not the whole page.

A cleanup result that changed the language or removed too much is labeled as the original kept, with retry still available. Note history uses that same label when every failed cleanup on the note kept the original. A note that is still being cleaned up says the transcript is already saved. A provider pause says how long automatic cleanup waits, including on a note round. The lecture list keeps refreshing while a part is still waiting to transcribe or clean up. An empty ended lecture is labeled ended, not as if cleanup were still running. While a part is still transcribing, the lecture list and health title say that before any optional cleanup status. When every stored part is silent, they say there is no detected speech before any cleanup status. When only some parts are silent, a duplicate part number, a cleanup failure, or cleanup still in progress stays the title, and the health detail still names the silent parts. When that work is finished, the title names how many parts have no detected speech. A silent part stays out of the cleanup-in-progress and provider-failure counts. A part that looks like leftover microphone noise stays in the raw audio and is left out of the lecture draft, the cleaned transcript, and question context. It is not counted as cleanup. A normal stretch of lecture speech stays, including Chinese: a minute is sparse only when there are very few words or Chinese characters, not because a whole sentence was counted as one word. When every stored part is that kind of noise, the list and health title say it was left out of the draft, and the summary says nothing was added to the draft. When silence and that noise are the whole lecture, they say no lecture speech was kept. When only some parts are noise and cleanup is finished, the title names how many parts were left out of the draft, without hiding a gap, a duplicate part number, or cleanup that still applies to the other parts. When both a quiet part and a noise part remain after that, the title names both. A note round like that says it was left out of the note, and Retry polish stays hidden. A note round with no detected speech says that, and Retry polish stays hidden on that round. The note list says that too when every round is silent, instead of calling the note ready. When every round is leftover microphone noise, the list says those rounds were left out of the note. Restarting the service leaves that noise and any silent round out of the note draft. A note that does not yet have a draft file is opened the same way. When silence and that noise are the whole note, the list says no note speech was kept. When some rounds are silent and the note is otherwise ready, the list says how many rounds have no detected speech. When some rounds were left out of the note and it is otherwise ready, the list says how many. When both remain, it names both. When every stored lecture part is silent, the summary says there is nothing to clean up. Otherwise, when cleanup is not waiting, the summary says the original text stays available. One stored part is labeled 1 part uploaded. Duplicate part numbers are labeled for review before a silent part or a saved transcript is the title. Optional cleanup still in progress is titled transcript saved · cleaning up. Live recording status counts parts, the same unit as the health line. If a finished part cannot upload, or the lecture session is not ready, the next part keeps recording. The status says the earlier part stays on this device when the browser backup succeeded, and that it is only in this tab when that backup did not. That live line names when the audio could not be read, could not be stored, or conflicts with one already stored, and when the server did not confirm the recording. It does not repeat a server claim that the browser kept the part. If that part never joined a lecture, the recording line says Recover audio downloads it, and stopping says the same. Recover audio downloads a part that never joined a lecture. While more than one part is uploading, the recovery line says the copies stay in this browser until the server confirms them, and a mix says which copies are only in this tab. The lecture list says “1 audio gap” or “2 audio gaps,” and one silent part is “1 part has no detected speech.” A history refresh, note save, question save, calendar hint, copy, cleanup retry, transcript-path copy, or recovered-edit warning does not replace that live recording line; the detail stays in the capture notice. If lecture notes cannot be stored in the browser, the notice says to keep the tab open and the recording line stays. That full-storage notice clears once a later browser write succeeds. A note, polish edit, or lecture draft clears its unsaved warning only when the stored text is still on screen, and a failed save does not call the edit unsaved when the box is already back to the stored text. A failed lecture save that already matches the text on screen does not keep blocking the next open, mode switch, New, or delete. Opening, switching, New, another round, or deleting the open item says what did not happen while a note, polish edit, or lecture draft is still unsaved. Deleting the open lecture also waits while its question is still unsaved. If lecture setup fails while the microphone is already on, the status says the lecture is not ready yet and that the part is only in this tab until the browser backup succeeds. Once that backup succeeds, the status says the part stays on this device. A failed backup notice stays visible instead of being replaced by the setup notice. Stopping drops “recording continues” from that notice and leaves the warning to keep this tab open. A backup that fails after Stop does not say that recording is still going. If note setup fails, the status says the take is not saved if you stop now. Stopping keeps a lecture or note setup failure in the capture notice and drops “recording continues.” A setup failure reported after Stop does not replace the stopped status line. Discard clears that setup notice. After Recover audio downloads a part that never joined a lecture, the status says it remains in this browser. An interrupted part says whether Recover audio will upload it or download it. While recording is still going, that line waits until you stop. After you stop, it does not ask you to stop again. One interrupted part says it needs review, and one completed part says it retries. The health line says one part needs a transcription retry, and one cleanup result needs retry. A cleanup, transcription, copy, or transcript-path failure names that action and keeps a short redacted detail, without a file path. Clear says the note was cleared only after that empty text is saved. Copy note does not copy an older saved draft while the editor is still unsaved, and copy lecture does not run while those notes are still unsaved. A failed lecture save that already matches the text on screen says the lecture was not copied, without calling those notes unsaved. A copy that does finish leaves any other unsaved edit in the status: copying a note does not clear an unsaved polish edit, and copying a question, a polished draft, or a transcript path does not clear unsaved lecture notes. A recovery result, including one that runs on its own, stays beside that unsaved edit instead of clearing it. A question the server did not accept stays beside it too. If the lecture text changes during that copy, the status says the saved lecture was copied. Beside an unsaved edit, the transcript-path status does not include the file path. A course change that does not save restores the previous course and says it was not saved. That notice calls the lecture notes unsaved only when they still differ from the stored text, including when the course save itself fails. A finished part that cannot be written into the browser backup stays in this tab, is still uploaded when the lecture exists, and Recover audio can retry it until the tab closes. If a later backup of that part fails after an earlier one succeeded, the status says the earlier backup stays on this device. While a part is uploading, the recovery line says when that copy is only in this tab until the server confirms it. Closing the page warns when the note, a polish edit, or a lecture part still exists only in this tab, while a note take is still uploading, and after Stop until that part is stored. When meeting sharing ends, the notice says recording stopped. It does not claim the audio is already processing. If the browser backup failed and no earlier backup was saved, it says to keep this tab open because this part may still be only in this tab. If an earlier backup was saved, it says that backup stays on this device and the latest backup did not save. Once the server confirms the part, that keep-open warning is cleared. If a question cannot be stored in this browser, the notice says it is only in this tab until it saves. That edit stays with its lecture if you open another one, and the warning stays up when recording starts. A question left in this browser because the server did not accept it is sent again when that lecture is opened.

If marking the lecture ended fails, the recorded audio stays saved and the status says a lecture is not marked ended yet. That end request retries on its own, including after Recover audio. When that retry runs and finishes, the status says the lecture is marked ended. A retry that does not get to run leaves the waiting line in place. When more than one lecture is waiting, the status says those end requests retry, and after they finish it says those lectures are marked ended. An empty open lecture does not keep the history list refreshing. The lecture health line counts parts still transcribing and parts that need a transcription retry even when cleanup also needs attention.

In Lecture, type directly into **Your question · ask in class** and press **Command-Enter** or **Polish wording**. This text is always the primary input. If it is empty, the selected note or cursor line supplies the thought. **Use selected note** explicitly copies a different note into the question box. **Command-Shift-Q** adds a note timestamp.

Progress and elapsed waiting time appear beside the question, independently of recording status. The server allows 20 seconds for AI; the browser stops waiting after 30 seconds and offers retry. **Stop waiting** stops the browser request, not an already-running server computation. A completed suggestion remains in the lecture's question history and can be recovered by reopening the lecture.

Suggestions appear separately; **Use this wording** applies one to your editable, saved question, and **Copy suggestion** copies it directly. Newer edits are never overwritten by an arriving suggestion. Add an optional refinement instruction to iterate. Selected lecture text takes precedence; otherwise keyword-matched excerpts from this lecture are used, falling back to its latest two transcribed chunks. A Chinese question matches the phrase inside it, so the whole sentence does not have to appear in the lecture. Words such as 这个 or 什么 do not by themselves select an earlier excerpt. Untranscribed speech is unavailable. Question generation uses its own text-only OpenCode prompt, not the transcript-polish queue. It targets the missing relationship or mechanism without inventing a more sophisticated concern. AI quality still needs classroom feedback.

Question start/completion/failure, request reference, model and elapsed time are written to `runtime/logs/speech_tool.log`; raw question text is not added to those diagnostic lines. The original thought, generated suggestion and source IDs remain in `questions.jsonl`.

New lecture audio is submitted every minute, with best-effort browser backups every five seconds. If an upload fails or the tab is interrupted, reopen the tool and use **Recover audio**. Completed parts retry on their own after recording stops. A part the server rejected stays in this browser until you use **Recover audio**. If recovery of a part fails, the status says whether that part stays in this browser or only in this tab. When several parts fail, it counts them and says if any are only in this tab. That failure line uses the same wording as a stopped part: it names unreadable, unstored, or conflicting audio, and it does not also claim the browser retained the part. If recovery itself fails, the status asks you to try Recover audio again before closing the tab, and it does not include a file path. An audio file the decoder cannot read is reported without a local file path. Do not clear site data before recovering. The most recent unflushed audio can still be lost during an OS/browser crash; note-mode audio does not yet use this journal. While a note take is uploading, the status says to keep this tab open, and a history refresh failure stays in the capture notice. When you are not recording, that failure says history could not refresh, leaves a status already on screen in place, and clears after the list loads. It does not include a file path. Stopping keeps an unsaved note, polish edit, or lecture-notes warning, and drops the claim that recording continues. Starting again keeps that warning, including when it was only on the status line, and says recording continues. A question warning already on screen stays. If the microphone is busy or recording does not start, the unsaved warning stays beside that fact. If saving a note take fails, the status says to record it again and does not claim that take was retained in the browser. Recover audio does not list that take. After stop, a lecture part the server did not accept says whether that part stays in this browser or is only in this tab. If the audio could not be read, the status says so without a file path.

After approved code changes, publish a new local snapshot with `scripts/install-desktop.py --install --replace-service` using the dedicated runtime Python. This restarts only this tool's service and backs up its previous service configuration. Do not update during a recording.

Legacy hotkey setup (the desktop installer relocates an existing helper into the local runtime):

```bash
./scripts/install-lecture-hotkey.sh
```

Unload it:

```bash
launchctl bootout "gui/$(id -u)/com.speechtool.lecture-hotkey"
```

## Tests

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$HOME/Library/Application Support/SpeechTool/runtime/venv/bin/python" -m pytest -q -p no:capture -p no:cacheprovider
SPEECH_TOOL_VERIFY_POLISHER=passthrough python tests/verify_success_criteria.py
```

The 7-day / 40-recording field test in the success criteria is manual.

## Data

Under `~/Library/Application Support/SpeechTool/`:

- `events/<id>/` — `audio.*` (never overwritten), `transcript.raw.txt`, `transcript.polished.txt`, `event.json`
- `notes/<id>/` — `note.json`, `note.final.edited.txt` (canonical draft; Clear empties this only)
- `sessions/<id>/` — lecture chunks, `listener_notes.txt`, `questions.jsonl`, and after recording `transcript.raw.txt` (assembled full ASR snapshot; use **Copy transcript path** in the UI)
- `index.sqlite` — derived SQLite WAL + FTS5 (`trigram`) search index (Mac-local, rebuildable with `speech-tool reindex`)

## Personal Context Hub & Multi-Agent Sharing

Distilled personal context lives outside this source repo in a unified local Git workspace (default `~/PersonalContext`, override with `SPEECH_TOOL_CONTEXT_HUB`), backed up to a private Git remote if configured. Raw audio, unredacted raw transcripts, and `index.sqlite` stay strictly Mac-local.

- **Direct OpenCode Go HTTP + local scrubbing:** Set `OPENCODE_API_KEY` (or `SPEECH_TOOL_OPENCODE_API_KEY`) to route polishing and distillation directly to `https://opencode.ai/zen/go/v1/chat/completions` instead of spawning the `opencode` CLI per chunk. Secrets, tokens, emails, home paths, and custom terms in `privacy_blocklist.json` are scrubbed locally before outbound calls. Mark any confidential recording **Private (never send to cloud)** to keep it strictly local and invisible to MCP.
- **Localhost MCP server & cross-agent preference sync:** Run `speech-tool setup-agents` (dry-run; add `--apply` to sync) to initialize the hub, print MCP configs for Antigravity, Cursor, Codex, and Qoder (`speech-tool mcp`), and sync the fenced personal profile block into each agent's global rules file. When any agent calls `update_my_preference`, the hub commits atomically to Git (undo via `speech-tool revert-context <sha>`) and refreshes all configured agents immediately.
- **ChatGPT Data Export importer:** Run `speech-tool import-chatgpt /path/to/export.zip` (dry-run by default; add `--apply` to index locally and distill into the hub). Quick memory snippets can also be posted to `POST /api/context/inbox`.
- **Reindex & manual session distillation:** `speech-tool reindex` rebuilds `index.sqlite` from immutable files + hub markdown; `speech-tool distill <session_id>` distills a non-private session into `capsules/`.
