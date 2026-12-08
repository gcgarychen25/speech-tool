from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_note_ui_is_continuous_editor_with_collapsed_rounds():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert 'id="noteFinal"' in html
    assert 'id="clearNoteFinal"' in html
    assert 'id="roundsList"' in html
    assert 'id="roundInspector"' in html
    assert 'id="inspectorAsr"' not in html
    assert html.count('id="inspectorPolished"') == 1
    assert "max-height: calc(36px * 3)" in html
    assert 'id="turns"' not in html
    assert "Apply polish" not in html
    assert "incomingPane" not in html
    assert javascript.count("createElement(\"textarea\")") == 0
    assert "inspectorAsr" not in javascript
    assert "/api/notes/${noteId}/turns" in javascript
    assert "/api/notes/${state.note.id}/turns/${turnId}" in javascript
    assert "flushFinalSave()" in javascript
    assert "flushTurnSaves()" in javascript
    assert "pinnedRoundId" in javascript
    assert "visibleHistory" in javascript
    assert "cleanup unavailable" in javascript or "AI cleanup unavailable" in javascript
    assert "cleanup_provider_available" in javascript
    assert "cleanup_cooldown_seconds" in javascript
    assert "cleanup_guard_chunks" in javascript
    assert "cleanup_provider_failed_chunks" in javascript
    assert "transcript saved · original kept" in javascript
    assert "language or length check" in javascript
    assert "In-progress part discarded. Earlier parts of this lecture stay saved." in javascript
    assert "The empty lecture could not be deleted." in javascript
    assert "This part is still in this browser and can still upload." in javascript
    assert "The new note could not be deleted." in javascript
    assert "Earlier rounds stay in the note." in javascript
    assert "Original transcript kept. Cleanup did not replace it." in javascript
    assert "cleanup_failed_turns" in javascript
    assert "cleanup_guard_turns" in javascript
    assert "Recover audio only keeps lecture parts." in javascript
    pending = javascript.split("function hasPending()", 1)[1].split("function ", 1)[0]
    assert "transcription_pending_chunks" in pending
    assert "cleanup_pending_chunks" in pending
    assert '"captured"' in pending
    assert '"transcribed"' in pending
    assert '"open"' not in pending
    pause = javascript.split("function noteCleanupPause", 1)[1].split("function ", 1)[0]
    assert "quality_rejected" in pause
    assert "provider_unavailable" in pause
    assert "quality_rejected" in javascript
    queue = javascript.split("function recoveryQueueDetail", 1)[1].split("function ", 1)[0]
    assert "1 interrupted part needs review" in queue
    assert "interrupted parts need review" in queue
    assert 'state.recording ? " after you stop" : ""' in queue
    assert "1 completed part retries automatically" in queue
    assert "completed parts retry automatically" in queue
    assert "Use Recover audio${when} to download" in queue
    assert "1 part needs transcription retry" in javascript
    assert "parts need transcription retry" in javascript
    assert "1 cleanup result needs retry" in javascript
    assert "cleanup results need retry" in javascript
    assert "Cleanup retry did not start. The original transcript remains." in javascript
    assert "Transcription retry did not start. Saved audio remains." in javascript
    assert 'statusBesideUnsaved("Retrying polish")' in javascript
    assert 'statusBesideUnsaved("Retrying lecture polish")' in javascript
    assert 'setStatus("Retrying polish")' not in javascript
    assert 'setStatus("Retrying lecture polish")' not in javascript
    assert "Your notes are unchanged." not in javascript
    notes_clause = javascript.split("function cleanupNotesClause", 1)[1].split("function ", 1)[0]
    assert "state.notesDirty" in notes_clause
    assert "The notes on screen are still unsaved." in notes_clause
    assert "Your saved notes are unchanged." in notes_clause
    calendar_line = javascript.split("function showCalendarLine", 1)[1].split("async function applyCalendarSuggestion", 1)[0]
    assert "RECOVERED_LOCAL_EDITS" in calendar_line
    assert "unsavedRecordingNotice()" in calendar_line
    assert "questionRetentionOnNotice()" in calendar_line
    assert "statusBesideUnsaved(message, priority)" in calendar_line
    assert "showCalendarLine(courseLine, 0)" in javascript
    assert "showCalendarLine(denied, 1)" in javascript
    assert "showCalendarLine(missing, 1)" in javascript
    assert "Transcript path was not copied." in javascript
    assert "This polished draft was not copied. Clipboard unavailable." in javascript
    assert "Copied to the clipboard. The polished draft copy was not recorded." in javascript
    assert "This lecture was not copied. Clipboard unavailable." in javascript
    assert "Copied to the clipboard. The saved lecture copy was not updated." in javascript
    assert "This note was not copied. Clipboard unavailable." in javascript
    assert "This question was not copied. Clipboard unavailable." in javascript
    question_save = javascript.split('questionOut.addEventListener("input"', 1)[1].split("async function claimCapture", 1)[0]
    assert "questionSaveSerial" in question_save
    assert "rememberAcceptedQuestion(id, text, serial)" in question_save
    assert question_save.index("rememberAcceptedQuestion(id, text, serial)") < question_save.index("questionSavedText.get(id) === questionOut.value")
    assert question_save.index("questionSavedText.get(id) === questionOut.value") < question_save.index("showQuestionSaveFailure()")
    assert "questionAwaitingServer.add(id)" in question_save
    accepted = javascript.split("function clearAcceptedQuestionSave", 1)[1].split("function rememberAcceptedQuestion", 1)[0]
    assert "QUESTION_UNSAVED_NOTICE" in accepted
    assert "QUESTION_TAB_ONLY_NOTICE" in accepted
    assert "QUESTION_OTHER_TAB_ONLY" in accepted
    seed = javascript.split("function seedQuestionDraft", 1)[1].split("function queueQuestionSave", 1)[0]
    assert "latest_question" in seed
    assert "questionMemory.has(id)" in seed
    assert "questionAwaitingServer.add(id)" in seed
    assert "queueQuestionSave(id, text)" in seed
    assert "seedQuestionDraft(detail)" in javascript.split("async function renderSession", 1)[1].split("async function sync", 1)[0]
    assert "showQuestionRetention()" in javascript.split("async function renderSession", 1)[1].split("async function sync", 1)[0]
    assert "A question edit is only in this tab until it saves. Keep this tab open." in javascript
    assert 'state.selectedId === id' in javascript.split("function questionSaveIsCurrent", 1)[1].split("function questionEditorShows", 1)[0]
    assert "It was not copied." in javascript
    assert "The lecture was not copied." in javascript
    assert "This course was not saved." in javascript
    assert "Copied lecture" in javascript
    assert "Copied note" in javascript
    assert "Stop recording before opening another lecture." in javascript
    assert "Stop recording before opening another note." in javascript
    assert "Stop recording before deleting this lecture." in javascript
    assert "Stop recording before deleting this note." in javascript
    assert "This lecture could not be opened." in javascript
    assert "This note could not be opened." in javascript
    assert "This note is open. Its latest round could not be loaded." in javascript
    assert "This lecture could not be deleted. It is still in the list." in javascript
    assert "This note could not be deleted. It is still in the list." in javascript
    assert "Recording did not start." in javascript
    start_status = javascript.split("function captureStartStatus", 1)[1].split("function ", 1)[0]
    assert "text.length > 240" in start_status
    assert "(^|\\s)\\/" in start_status
    assert "/[\\\\/]/.test" not in start_status
    share_guidance = (ROOT / "web" / "capture.js").read_text(encoding="utf-8")
    assert "apps/screens" in share_guidance
    select_item = javascript.split("async function selectItem", 1)[1].split("async function switchMode", 1)[0]
    assert "blockWhileNoteTakeSaving()" in select_item
    assert select_item.index("blockWhileNoteTakeSaving()") < select_item.index("await flushFinalSave()")
    assert "blockWhileEditorUnsaved(clause)" in select_item
    assert select_item.index("blockWhileEditorUnsaved(clause)") < select_item.index("await api")
    assert select_item.index("await api") < select_item.index("state.selectedId = id")
    assert 'kind === "note" ? "This note was not opened." : "This lecture was not opened."' in select_item
    assert "reportBlockedByLectureSave(error, clause)" in select_item
    assert select_item.index("reportBlockedByLectureSave") < select_item.index("blockWhileEditorUnsaved(clause)")
    assert "${safeClientDetail(error)}. Your question is unchanged." in javascript
    assert "${error.message}. Your question is unchanged." not in javascript
    assert "setStatus(error.message)" not in javascript.split("copyInspectorPolished.addEventListener", 1)[1].split("retryInspectorPolish", 1)[0]
    assert "will not retry until you use Recover audio" in javascript
    assert "not marked ended yet" in javascript
    end_clause = javascript.split("function lectureEndClause", 1)[1].split("function ", 1)[0]
    assert "that end request retries automatically" in end_clause
    assert "those end requests retry automatically" in end_clause
    end_status = javascript.split("function lectureEndPendingStatus", 1)[1].split("function ", 1)[0]
    assert "lectureEndClause(pending)" in end_status
    done = javascript.split("function lectureEndDoneClause", 1)[1].split("function ", 1)[0]
    assert "The lecture is marked ended." in done
    assert "Those lectures are marked ended." in done
    settled = javascript.split("function settledLectureEndText", 1)[1].split("function settleLectureEndStatus", 1)[0]
    assert "lectureEndDoneClause(text)" in settled
    assert "replaceAll(waitingMany" in settled
    settle = javascript.split("function settleLectureEndStatus", 1)[1].split("function ", 1)[0]
    assert "state.recording || state.noteTakePending" in settle
    assert "captureNotice" in settle
    assert "that retry continues automatically" not in javascript
    assert "still transcribing" in javascript
    assert "need transcription retry" in javascript
    session_status = javascript.split("if (item.kind === 'session')", 1)[1].split("if (item.state === \"empty\")", 1)[0]
    assert session_status.index("transcription_pending_chunks") < session_status.index("cleanup_failed_chunks")
    assert session_status.index("duplicate_chunk_indices") < session_status.index("empty_transcript_chunks")
    assert session_status.index("empty_transcript_chunks") < session_status.index("cleanup_failed_chunks")
    assert session_status.index("cleanup_pending_chunks") < session_status.rindex("empty_transcript_chunks")
    assert session_status.index("empty_transcript_chunks === item.chunk_count") < session_status.index("noise_transcript_chunks === item.chunk_count")
    assert session_status.index("noise_transcript_chunks === item.chunk_count") < session_status.index("cleanup_failed_chunks")
    assert session_status.index("cleanup_pending_chunks") < session_status.rindex("noise_transcript_chunks")
    assert "1 part left out of the draft" in session_status
    assert "no lecture speech kept" in session_status
    assert "duplicate part numbers · review" in session_status
    assert session_status.index("cleanup_pending_chunks") < session_status.index(
        "item.empty_transcript_chunks && item.noise_transcript_chunks"
    )
    assert session_status.index("item.empty_transcript_chunks && item.noise_transcript_chunks") < session_status.rindex(
        "if (item.empty_transcript_chunks)"
    )
    health_setup = javascript.split("function renderLectureHealth", 1)[1].split("lectureHealthTitle').textContent", 1)[0]
    assert "const silentCount = detail.empty_transcript_chunks || 0;" in health_setup
    assert "silentCount === detail.chunk_count" in health_setup
    assert "const bothLeftovers = Boolean(silentCount) && Boolean(noise);" in health_setup
    health_title = javascript.split("lectureHealthTitle').textContent", 1)[1].split("const parts", 1)[0]
    assert health_title.index("transcription_pending_chunks") < health_title.index("providerPause")
    assert health_title.index("duplicate.length") < health_title.index("onlySilence")
    assert health_title.index("onlySilence") < health_title.index("AI cleanup unfinished")
    assert health_title.index("cleanup_pending_chunks") < health_title.index("bothLeftovers")
    assert health_title.index("bothLeftovers") < health_title.rindex("silentCount === 1")
    assert "Duplicate part numbers need review" in health_title
    assert health_title.index("AI cleanup unfinished") < health_title.index("cleanup_pending_chunks")
    assert "Transcript saved · cleaning up" in health_title
    assert "Audio saved · no lecture speech kept" in health_title
    assert "mixedLeftoverTitle" in health_title
    assert health_title.index("onlySilence") < health_title.index("onlyNoise")
    assert health_title.index("onlyNoise") < health_title.index("AI cleanup unfinished")
    assert health_title.index("cleanup_pending_chunks") < health_title.index("noise ? noiseTitle")
    turn = javascript.split("function turnStatus", 1)[1].split("function ", 1)[0]
    assert "polish skipped" not in turn
    assert "transcript saved · cleaning up" in turn
    assert turn.index("!turnHasSpeech(turn)") < turn.index("quality_rejected")
    assert 'return "no detected speech"' in turn
    assert 'return "left out of the note"' in turn
    assert turn.index('return "no detected speech"') < turn.index('return "left out of the note"')
    assert turn.index('return "left out of the note"') < turn.index("quality_rejected")
    note_status = javascript.split('if (item.state === "empty")', 1)[1].split("function historyMetaIsSerious", 1)[0]
    assert "empty_transcript_turns" in note_status
    assert "item.empty_transcript_turns === item.turn_count" in note_status
    assert 'return "no detected speech"' in note_status
    assert "1 round has no detected speech" in note_status
    assert note_status.index('return "no detected speech"') < note_status.index("1 round has no detected speech")
    assert note_status.index("polishing_failed") < note_status.index("empty_transcript_turns")
    assert "noise_transcript_turns === item.turn_count" in note_status
    assert "1 round left out of the note" in note_status
    assert note_status.index('return "no detected speech"') < note_status.index("1 round left out of the note")
    assert note_status.index("1 round has no detected speech") < note_status.rindex("1 round left out of the note")
    assert 'return "no note speech kept"' in note_status
    assert "no lecture speech kept" not in note_status
    assert note_status.index("no note speech kept") < note_status.index(
        "item.empty_transcript_turns && item.noise_transcript_turns"
    )
    retry = javascript.split("function polishRetryVisible", 1)[1].split("function ", 1)[0]
    assert 'detail.asr_status === "completed" && !turnHasSpeech(detail)' in retry
    assert 'detail.lm_version === "noise"' in retry
    assert retry.index("!turnHasSpeech(detail)") < retry.index('detail.lm_version === "noise"')
    assert "return false" in retry
    pause = javascript.split("function noteCleanupPause", 1)[1].split("function ", 1)[0]
    assert "!turnHasSpeech(detail)" in pause
    assert 'placeholder = detail.asr_status !== "completed"' in javascript
    assert '"No detected speech."' in javascript
    summary = javascript.split("el('cleanupSummary').textContent", 1)[1].split("function rememberStoppedLecture", 1)[0]
    assert summary.index("detail.cleanup_pending_chunks") < summary.index("parts still processing.")
    assert "No speech was detected, so there is nothing to clean up." in summary
    assert "Nothing was added to the draft, so there is nothing to clean up." in summary
    assert "No lecture speech was kept, so there is nothing to clean up." in summary
    assert summary.index("No speech was detected") < summary.index("Nothing was added to the draft")
    assert summary.index("Nothing was added to the draft") < summary.index("No lecture speech was kept")
    assert summary.index("detail.cleanup_pending_chunks") < summary.index("nothing to clean up")
    assert summary.index("nothing to clean up") < summary.index("Original text stays available.")
    assert "Optional cleanup. Original text stays available." in summary
    uploaded = javascript.split("const uploaded = detail.chunk_count || 0;", 1)[1].split("if (detail.transcription_pending_chunks)", 1)[0]
    assert 'part${uploaded === 1 ? "" : "s"} uploaded' in uploaded
    assert "parts uploaded" not in uploaded
    assert "transcript saved · cleanup needs retry" in turn
    chunk = javascript.split("async function saveLectureChunk", 1)[1].split("async function ", 1)[0]
    assert chunk.index("continueLectureCapture") < chunk.index("await state.captureReady")
    assert "Earlier part stays on this device" in chunk
    assert "Recover audio downloads it after you stop" in chunk
    assert "failure.unassigned = true" in chunk
    assert "localAudioRetained" in chunk
    assert "uploadBlocked" in chunk
    assert "retries automatically after you stop" in javascript
    assert "will not retry until you use Recover audio" in javascript
    assert "rejectedUploadStopStatus" in chunk
    assert "state.lastStatus !== stoppedLine" in chunk
    assert "could not join a lecture" in javascript
    assert "never joined a lecture" in javascript
    assert "Recover audio uploads" in javascript
    assert "Recover audio downloads" in javascript
    assert "It stays" in javascript
    assert "Recording lecture · part" in javascript
    assert "History could not refresh. Recording continues." in javascript
    assert 'const HISTORY_REFRESH_IDLE = "History could not refresh."' in javascript
    assert 'const NOTES_UNSAVED_IDLE = "Your lecture notes are still unsaved."' in javascript
    assert 'const NOTE_UNSAVED_IDLE = "This note is still unsaved."' in javascript
    assert 'const POLISH_UNSAVED_IDLE = "This polish edit is still unsaved."' in javascript
    assert "idleUnsavedStatus" in javascript
    assert "safeStatusDetail" in javascript
    assert "holdRecordingStatus" in javascript
    beside = javascript.split("function statusBesideUnsaved", 1)[1].split("function liveCaptureStatus", 1)[0]
    assert "editorUnsavedKind" in beside
    assert "QUESTION_TAB_ONLY_NOTICE" in beside
    assert "QUESTION_UNSAVED_NOTICE" in beside
    assert "QUESTION_OTHER_TAB_ONLY" in beside
    assert "showCaptureNotice(live, 1)" in beside
    assert "keepUnsavedInsteadOfCopy(idle, clause ? `${clause}.` : message)" in beside
    assert "if (replace)" in beside
    assert "setStatus(clause ? `${idle} ${clause}.` : idle, noticePriority)" in beside
    status_fn = javascript.split("function setStatus", 1)[1].split("function safeClientDetail", 1)[0]
    assert "recordingStatusIsLive" in status_fn
    assert "showCaptureNotice" in status_fn
    assert "noteTakePending" in status_fn
    assert "holdNoteTakeStatus" in status_fn
    assert "Local draft storage is full. Keep this tab open until saved." in javascript
    draft_cache = javascript.split("function cacheLectureDraft", 1)[1].split("function pageLeaveNeedsWarning", 1)[0]
    assert "clearDraftStorageFullNotice()" in draft_cache
    draft_clear = javascript.split("function clearDraftStorageFullNotice", 1)[1].split("function cacheLectureDraft", 1)[0]
    assert "state.lastStatus === DRAFT_STORAGE_FULL_NOTICE" in draft_clear
    assert "state.recording || state.noteTakePending" in draft_clear
    assert "only in this tab" in javascript
    assert "unjournaledCaptures" in javascript
    assert "putCaptureRow" in javascript
    assert "The lecture is not ready yet" in javascript
    assert "backupDurable" in javascript
    assert "backupEverDurable" in javascript
    assert "only in this tab until the browser backup succeeds" in javascript
    assert "An earlier backup of this part stays on this device." in javascript
    hold = javascript.split("function lectureSetupHoldStatus", 1)[1].split("function ", 1)[0]
    assert "This part stays on this device." in hold
    assert "recorder?.backupDurable" in hold
    assert "recorder?.backupEverDurable" in hold
    assert "pageLeaveNeedsWarning" in javascript
    leave = javascript.split("function pageLeaveNeedsWarning", 1)[1].split("function ", 1)[0]
    assert "finalDirty" in leave
    assert "finalPending" in leave
    assert "unjournaledCaptures" in leave
    assert "questionUncached" in leave
    assert "turnSaves" in leave
    assert "noteTakePending" in leave
    assert "recorderStopsPending" in leave
    assert "only in this tab until the server confirms" in javascript
    assert "the copy in this browser stays until the server confirms it" in javascript
    assert "the copies in this browser stay until the server confirms them" in javascript
    assert "The other copy stays in this browser until the server confirms it." in javascript
    assert "audio gaps" in javascript
    assert "1 part has no detected speech" in javascript
    assert "the downloads are the copies to keep" in javascript
    assert "Recover audio downloads it before this tab closes." in javascript
    assert "This question is only in this tab until it saves." in javascript
    assert "This part is only in this tab." in javascript
    assert "This part stays in this browser." in javascript
    assert "Local audio retained." not in javascript
    recover = javascript.split("async function recoverSavedAudio", 1)[1].split("el('recoverAudio')", 1)[0]
    assert "captureFailureReason(error)" in recover
    assert "safeClientDetail(error)" not in recover
    assert "error.message" not in recover
    attention = javascript.split("function recoveryAttentionStatus", 1)[1].split("function ", 1)[0]
    assert "Recovery needs attention." in attention
    assert "Recovery needs attention: ${reason}." in attention
    assert "Try Recover audio again before closing this tab." in recover
    assert "statusBesideUnsaved(lectureEndPendingStatus(" in recover
    assert "statusBesideUnsaved(captureBlockedMessage(true), 0, true)" in recover
    assert "statusBesideUnsaved(reason" in recover
    assert 'setStatus(lectureEndPendingStatus(' not in recover
    assert "lock ? finishStoppedLectures() : null" in recover
    assert "ended != null" in recover
    assert "endChecked" in recover
    assert recover.index("} else if (endChecked)") > recover.index("manual && endPending")
    assert "settleLectureEndStatus(endPending)" in recover
    question_failure = javascript.split("function showQuestionSaveFailure", 1)[1].split("function queueQuestionSave", 1)[0]
    assert "statusHasUnsaved(status)" in question_failure
    assert "statusHasUnsaved(notice)" in question_failure
    assert "showQuestionRetention()" in question_failure
    assert "statusHasUnsaved(notice)) showCaptureNotice(text, priority)" in question_failure
    assert question_failure.index("statusHasUnsaved(status)") < question_failure.index("showCaptureNotice(text, priority)")
    assert question_failure.index("statusHasUnsaved(notice)") < question_failure.index("setStatus(text, priority)")
    assert "failedMemory" in recover
    assert "recoveryAttentionStatus" in recover
    assert "These parts are only in this tab." in javascript
    assert "1 is only in this tab" in javascript
    assert '${tabBit}; ${browserBit}' in javascript
    assert "saved audio will continue processing" not in javascript
    assert "Meeting sharing ended. Recording stopped." in javascript
    assert "this part may still be only in this tab." in javascript
    share = javascript.split("function meetingShareEndedNotice", 1)[1].split("function ", 1)[0]
    assert 'current.startsWith("Audio backup failed")' in share
    assert "state.recorder?.backupEverDurable" in share
    assert share.index("MEETING_SHARE_STOPPED") < share.index("MEETING_SHARE_EARLIER_BACKUP")
    assert share.index("MEETING_SHARE_EARLIER_BACKUP") < share.index("MEETING_SHARE_TAB_ONLY")
    relax = javascript.split("function relaxMeetingShareNotice", 1)[1].split("function ", 1)[0]
    assert "dataset.meetingCapture !== captureId" in relax
    assert "MEETING_SHARE_TAB_ONLY" in relax
    assert "MEETING_SHARE_EARLIER_BACKUP" in relax
    assert "MEETING_SHARE_STOPPED" in relax
    assert "stopRecorderSoon" in javascript
    assert "recorder.pendingStop" in javascript
    backup = javascript.split("recorder.ondataavailable", 1)[1].split("state.recorder.onstop", 1)[0]
    assert "backupDurable = true" in backup
    assert "backupDurable = false" in backup
    assert "clearAudioBackupNotice()" in backup
    assert "audioBackupFailureNotice(error, recorder.backupEverDurable)" in backup
    assert ", 3);" in backup
    backup_notice = javascript.split("function audioBackupFailureNotice", 1)[1].split("function ", 1)[0]
    assert 'state.recording ? " Recording continues." : ""' in backup_notice
    assert "Keep this tab open." in backup_notice
    assert "This take is not saved if you stop now" in javascript
    assert "Saving this note take. Keep this tab open until it is stored." in javascript
    assert "History could not refresh. This note take is still saving. Keep this tab open." in javascript
    note_save = javascript.split("async function saveNoteTurn", 1)[1].split("async function ", 1)[0]
    assert note_save.index("const noteId = state.selectedId") < note_save.index("/api/notes/${noteId}/turns")
    assert "state.selectedId !== noteId" in note_save
    assert "The note for this take is not ready" in note_save
    assert note_save.index("releaseNoteTakeHold") < note_save.index("· transcribing")
    recorder_stop = javascript.split("async function onRecorderStop", 1)[1].split("async function ", 1)[0]
    assert recorder_stop.index("noteTakePending") < recorder_stop.index("await recorder.backupChain")
    assert recorder_stop.index("await recorder.backupChain") < recorder_stop.index("backupEverDurable = Boolean")
    assert recorder_stop.index("backupEverDurable = Boolean") < recorder_stop.index("forgetDiscardedLecturePart")
    assert recorder_stop.index("forgetDiscardedLecturePart") < recorder_stop.index("handleDiscard")
    assert "droppedLecturePart || !backupEverDurable" in recorder_stop
    assert "!droppedLecturePart && backupEverDurable" in recorder_stop
    assert recorder_stop.index("releaseNoteTakeHold") < recorder_stop.index("stoppedNoteTakeStatus")
    discard_failure = recorder_stop.split("if (failure)", 1)[1]
    assert discard_failure.index("state.discard") < discard_failure.index("stoppedLecturePartStatus")
    assert "discardFailureStatus" in discard_failure
    forget = javascript.split("async function forgetDiscardedLecturePart", 1)[1].split("async function ", 1)[0]
    assert "SpeechRecovery.remove" in forget
    assert "unjournaledCaptures" in forget
    discard_status = javascript.split("function discardFailureStatus", 1)[1].split("async function ", 1)[0]
    assert "safeStatusDetail" in discard_status
    assert "Recover audio" not in discard_status
    assert "The empty lecture could not be deleted." in discard_status
    assert "!droppedLecturePart && backupEverDurable" in discard_status
    assert discard_status.index("backupEverDurable") < discard_status.index("can still upload")
    assert "can still upload" in discard_status
    assert "stoppedLecturePartStatus(error)" in recorder_stop
    assert "stoppedNoteTakeStatus(error)" in recorder_stop
    assert "error.message} · This note take was not saved" not in recorder_stop
    reason = javascript.split("function captureFailureReason", 1)[1].split("function ", 1)[0]
    assert "safeClientDetail(error)" in reason
    assert "The audio could not be read" in reason
    assert "The server did not confirm this recording" in reason
    assert "The audio could not be stored" in reason
    assert "This recording conflicts with one already stored" in reason
    assert "retained in browser" in reason
    assert "could not be stored" not in reason.split("The audio could not be stored", 1)[-1]
    stopped_part = javascript.split("function stoppedLecturePartStatus", 1)[1].split("function ", 1)[0]
    assert "This part is only in this tab. Use Recover audio before closing it." in stopped_part
    assert "This part stays in this browser. Use Recover audio; do not clear browser storage." in stopped_part
    assert "safeClientDetail(error)" not in stopped_part
    stopped_note = javascript.split("function stoppedNoteTakeStatus", 1)[1].split("function ", 1)[0]
    assert "This note take was not saved. Record it again; Recover audio only keeps lecture parts." in stopped_note
    assert "retained in browser" not in stopped_note
    assert "safeClientDetail(error)} This part is only in this tab" not in javascript
    assert "liveUploadFailureStatus" in recorder_stop
    live_fail = javascript.split("function liveUploadFailureStatus", 1)[1].split("function ", 1)[0]
    assert "captureFailureReason(error)" in live_fail
    assert "safeClientDetail(error)" not in live_fail
    assert "Recording continues." in live_fail
    assert "Earlier part is only in this tab and will not retry until you use Recover audio." in live_fail
    assert "Earlier part stays on this device. It retries automatically after you stop." in live_fail
    assert "Recording lecture · chunk" not in javascript
    assert "transcript saved · cleaning up" in javascript
    assert "return item.status === 'open' ? 'open' : 'ended'" in javascript
    endLoop = javascript.split("async function finishStoppedLectures", 1)[1].split("async function ", 1)[0]
    assert "error.status === 404" in endLoop
    assert "pending += 1" in endLoop
    stop = javascript.split("async function saveLectureChunk", 1)[1].split("async function ", 1)[0]
    assert "state.stopEndPending" in stop
    assert stop.index("relaxMeetingShareNotice(captureId)") < stop.index("return sync()")
    assert "lectureEndPendingStatus" in stop
    assert "cannot coordinate the microphone" in javascript
    assert "Audio did not start" in (ROOT / "web" / "capture.js").read_text(encoding="utf-8")
    assert "Copy note" in html
    assert ">Clear</button>" in html
    assert "clearContinuousNote" in javascript
    clear_note = javascript.split("async function clearContinuousNote", 1)[1].split("clearNoteBtn.addEventListener", 1)[0]
    assert 'statusBesideUnsaved("Cleared")' in clear_note
    assert clear_note.index("state.finalDirty") < clear_note.index('statusBesideUnsaved("Cleared")')
    assert "state.finalPending" in clear_note
    copy_click = javascript.split('copyNoteBtn.addEventListener("click"', 1)[1].split("newBtn.addEventListener", 1)[0]
    assert copy_click.index("state.finalDirty") < copy_click.index("/api/notes/${state.selectedId}/copy")
    assert 'statusBesideUnsaved("It was not copied.")' in copy_click
    assert copy_click.index('statusBesideUnsaved("It was not copied.")') < copy_click.index("/api/notes/${state.selectedId}/copy")
    assert 'setStatus(idleUnsavedStatus("The lecture was not copied.", error))' in copy_click
    assert copy_click.index("state.lectureDirty || state.notesDirty || state.sessionSavePending") < copy_click.index("The lecture was not copied.")
    assert 'statusBesideUnsaved("Copied note")' in copy_click
    assert 'statusBesideUnsaved("The saved note was copied.")' in copy_click
    lecture_copy = copy_click.split('statusBesideUnsaved("Copied note")', 1)[1]
    assert lecture_copy.index('statusBesideUnsaved("The lecture was not copied.")') < lecture_copy.index("navigator.clipboard.writeText(text)")
    assert "lectureDraft.value !== text" in lecture_copy
    assert lecture_copy.index("JSON.stringify({ text })") < lecture_copy.index('statusBesideUnsaved("The saved lecture was copied.")')
    assert 'setStatus("Copied lecture")' in lecture_copy
    question_copy = javascript.split('copyQuestionBtn.addEventListener("click"', 1)[1].split('questionRefine.addEventListener', 1)[0]
    assert 'questionOut.value === text ? "Copied question" : "The earlier question text was copied."' in question_copy
    polish_copy = javascript.split('copyInspectorPolished.addEventListener("click"', 1)[1].split("retryInspectorPolish.addEventListener", 1)[0]
    assert 'inspectorPolished.value === text ? "Copied polished draft" : "The earlier polished draft was copied."' in polish_copy
    assert "setStatus(error.message)" not in polish_copy
    path_copy = javascript.split("el('copyTranscriptPath').onclick", 1)[1].split("async function automaticRecovery", 1)[0]
    assert "editorUnsavedKind" in path_copy
    assert 'statusBesideUnsaved(copied)' in path_copy
    assert "Transcript path copied. The file is empty until ASR finishes." in path_copy
    assert path_copy.index("if (editorUnsavedKind())") < path_copy.index("Transcript path copied · ${result.path}")
    course_change = javascript.split('courseEl.addEventListener("change"', 1)[1].split("stampBtn.addEventListener", 1)[0]
    assert "restoreCourse" in course_change
    assert course_change.count("reportCourseNotSaved(") == 2
    assert "reportCourseNotSaved(error, true)" in course_change
    assert course_change.index("await flushSessionSave()") < course_change.index("course: next")
    assert course_change.index("reportCourseNotSaved(error)") < course_change.index("course: next")
    report_course = javascript.split("function reportCourseNotSaved", 1)[1].split("function statusBesideUnsaved", 1)[0]
    assert "lectureNotesStillUnsaved()" in report_course
    assert report_course.index("!lectureNotesStillUnsaved()") < report_course.index("NOTES_UNSAVED_NOTICE")
    assert 'idleUnsavedStatus("This course was not saved.", error)' in report_course
    assert 'keepUnsavedInsteadOfCopy(NOTES_UNSAVED_IDLE, clause)' in report_course
    assert "`${clause} ${NOTES_UNSAVED_NOTICE}`" in report_course
    assert "error.message" not in report_course
    assert "Lecture" in html
    start = javascript.split("async function startRecording", 1)[1]
    setup_fail = start.split("function finishRecording", 1)[0]
    assert "lectureSetupHoldStatus()" in setup_fail
    open_ended = setup_fail.split("SpeechCapture.open", 1)[1].split("levels =>", 1)[0]
    assert "prepareCaptureNoticeForStart()" in setup_fail
    assert setup_fail.index("prepareCaptureNoticeForStart()") < setup_fail.index("claimCapture()")
    prepare_start = javascript.split("function prepareCaptureNoticeForStart", 1)[1].split("function ", 1)[0]
    assert "delete notice.dataset.meetingCapture" in prepare_start
    assert prepare_start.index("delete notice.dataset.meetingCapture") < prepare_start.index("restoreQuestionRetentionIfNoticeEmpty()")
    assert "idleFormOfUnsavedNotice(current)" in prepare_start
    assert "notice.textContent = idle" in prepare_start
    assert "showCaptureNotice" not in prepare_start
    show_unsaved = javascript.split("function showUnsavedWhileRecording", 1)[1].split("function ", 1)[0]
    assert "unsavedRecordingNotice()" in show_unsaved
    assert "questionRetentionOnNotice()" in show_unsaved
    assert "showCaptureNotice(live, 1)" in show_unsaved
    assert setup_fail.index('setStatus(state.recordingMode === "note" ? "Recording note" : "Recording lecture")') < setup_fail.index("showUnsavedWhileRecording()")
    assert "statusBesideUnsaved(captureBlockedMessage(false))" in setup_fail
    assert "statusBesideUnsaved(startFailure)" in setup_fail
    assert 'if (!editorUnsavedKind())' in setup_fail
    assert open_ended.index("meetingShareEndedNotice()") < open_ended.index("state.recorder?.captureId")
    assert open_ended.index("state.recorder?.captureId") < open_ended.index("stopRecording()")
    assert "notice.dataset.meetingCapture = shareCaptureId" in open_ended
    assert "MEETING_SHARE_STOPPED" in open_ended
    setup_show = javascript.split("function showSetupFailureNotice", 1)[1].split("function ", 1)[0]
    assert 'notice.startsWith("Audio backup failed")' in setup_show
    late_setup = setup_fail.split("await state.captureReady;", 1)[1]
    assert "setStatus(error.message)" not in late_setup
    assert 'showSetupFailureNotice("Lecture", error)' in late_setup
    assert 'showSetupFailureNotice("Note", error)' in late_setup
    assert "!state.discard" in late_setup
    assert "clearLiveCaptureNotices()" not in late_setup
    sync_fn = javascript.split("async function sync()", 1)[1].split("function hasPending", 1)[0]
    assert "holdRecordingStatus()" in sync_fn
    assert "error.message" not in sync_fn
    assert "HISTORY_REFRESH_IDLE" in sync_fn
    assert "state.lastStatus !== HISTORY_REFRESH_IDLE" in sync_fn
    assert "state.lastStatus === HISTORY_REFRESH_IDLE" in sync_fn
    stopped_notices = javascript.split("function clearLiveCaptureNotices", 1)[1].split("function fit", 1)[0]
    assert "HISTORY_REFRESH_IDLE" in stopped_notices
    assert "NOTES_UNSAVED_IDLE" in stopped_notices
    assert "NOTE_UNSAVED_IDLE" in stopped_notices
    assert "POLISH_UNSAVED_IDLE" in stopped_notices
    assert 'current.startsWith("Audio backup failed")' in stopped_notices
    assert 'current.startsWith("Lecture setup failed")' in stopped_notices
    assert 'current.startsWith("Note setup failed")' in stopped_notices
    assert "state.discard" in stopped_notices
    assert "RECORDING_BLOCKED_NOTICES" in stopped_notices
    assert "Recording continues\\.$" in stopped_notices
    assert 'current.includes("Recording continues")' in stopped_notices
    setup_notice = javascript.split("function setupFailureNotice", 1)[1].split("function ", 1)[0]
    assert 'state.recording ? " Recording continues." : ""' in setup_notice
    assert "safeClientDetail(error)" in setup_notice
    save_turn = javascript.split("async function saveTurn", 1)[1].split("async function ", 1)[0]
    assert "POLISH_UNSAVED_IDLE" in save_turn
    assert "error.message" not in save_turn
    assert "save.accepted = text" in save_turn
    assert "polishSaveStillShown(save, text)" in save_turn
    assert "save.applied !== text" in save_turn
    assert "inspectorPolished.value === save.accepted" in save_turn
    assert "save.applied = save.accepted" in save_turn
    assert "revealStillUnsaved(POLISH_UNSAVED_NOTICE, POLISH_UNSAVED_IDLE)" in save_turn
    save_final = javascript.split("async function saveFinal", 1)[1].split("async function flushFinalSave", 1)[0]
    assert "NOTE_UNSAVED_IDLE" in save_final
    assert "error.message" not in save_final
    assert "noteSaveSerial" in save_final
    assert "serial !== noteSaveSerial" in save_final
    assert "settleNoteSave(id, result.final_text, result.final_revision)" in save_final
    assert "noteFinal.value === serverText" in save_final
    save_session = javascript.split("async function flushSessionSave", 1)[1].split("async function mergeSessionChunks", 1)[0]
    assert "NOTES_UNSAVED_IDLE" in save_session
    assert "error.message" not in save_session
    assert "serverDraft" in save_session
    assert "lectureSaveStillShown(id, draft, notes, saveDraft, saveNotes)" in save_session
    assert "error.status !== 409" not in save_session
    assert "error.status === 409" in save_session
    assert "lectureDraft.value === serverDraft" in save_session
    assert "revealStillUnsaved(NOTES_UNSAVED_NOTICE, NOTES_UNSAVED_IDLE)" in save_session
    assert "state.sessionSavePending ? state.sessionSaveChain : undefined" in save_session
    assert "return state.sessionSaveChain;" not in save_session
    blocked_save = javascript.split("function reportBlockedByLectureSave", 1)[1].split("function statusBesideUnsaved", 1)[0]
    assert "lectureNotesStillUnsaved()" in blocked_save
    assert "keepUnsavedInsteadOfCopy(NOTES_UNSAVED_IDLE, clause)" in blocked_save
    assert "idleUnsavedStatus(clause, error)" in blocked_save
    assert "error.message" not in blocked_save
    switch_mode = javascript.split("async function switchMode", 1)[1].split("function resetQuestionFields", 1)[0]
    assert 'mode === "note" ? "Notes were not opened." : "Lectures were not opened."' in switch_mode
    assert "reportBlockedByLectureSave(error, clause)" in switch_mode
    assert "error.message" not in switch_mode
    assert "blockWhileNoteTakeSaving()" in switch_mode
    assert switch_mode.index("blockWhileNoteTakeSaving()") < switch_mode.index("await flushFinalSave()")
    assert "blockWhileEditorUnsaved(clause)" in switch_mode
    assert switch_mode.index("blockWhileEditorUnsaved(clause)") < switch_mode.index("state.mode = mode")
    round_polish = javascript.split("async function showRoundPolish", 1)[1].split("async function selectRound", 1)[0]
    assert 'editorUnsavedKind() === "polish"' in round_polish
    assert 'blockWhileEditorUnsaved("This round was not opened.")' in round_polish
    assert 'statusBesideUnsaved(idleUnsavedStatus("This round could not be opened.", error), 0)' in round_polish
    assert "previousId" in round_polish
    select_round = javascript.split("async function selectRound", 1)[1].split("async function refreshInspector", 1)[0]
    assert select_round.index("await showRoundPolish(turnId)") < select_round.index("state.pinnedRoundId")
    new_note = javascript.split('newBtn.addEventListener("click"', 1)[1].split("noteModeBtn.onclick", 1)[0]
    assert "blockWhileNoteTakeSaving()" in new_note
    assert 'blockWhileEditorUnsaved("A new note was not created.")' in new_note
    assert "A new note was not created." in new_note
    assert new_note.index('blockWhileEditorUnsaved("A new note was not created.")') < new_note.index("await createAndSelectNote()")
    lecture_new = new_note.split("await flushSessionSave()", 1)[1]
    assert 'reportBlockedByLectureSave(error, "A new lecture was not started.")' in lecture_new
    assert 'blockWhileEditorUnsaved("A new lecture was not started.")' in lecture_new
    assert lecture_new.index("A new lecture was not started.") < lecture_new.index("state.selectedId = null")
    delete_item = javascript.split("async function deleteHistoryItem", 1)[1].split("listenerNotes.addEventListener", 1)[0]
    assert delete_item.index("blockWhileNoteTakeSaving()") < delete_item.index("method: \"DELETE\"")
    assert 'kind === "note" ? "This note was not deleted." : "This lecture was not deleted."' in delete_item
    assert delete_item.index("await flushSessionSave()") < delete_item.index("method: \"DELETE\"")
    assert delete_item.index("blockWhileEditorUnsaved(clause)") < delete_item.index("method: \"DELETE\"")
    assert delete_item.index("await flushOpenQuestionSave()") < delete_item.index("method: \"DELETE\"")
    assert "lectureQuestionStillUnsaved()" in delete_item
    assert 'statusBesideUnsaved(idleUnsavedStatus(base, error))' in delete_item
    assert 'statusBesideUnsaved(idleUnsavedStatus(clause, error))' in delete_item
    assert "reportBlockedQuestion(clause)" in delete_item
    assert start.index("SpeechCapture.open") < start.index("prepareRecordingTarget")
    assert "forceNew" in javascript
    assert "isFreshLecture" in javascript
    assert 'bootParams.get("record")' in javascript
    assert "LECTURE_MAX" in javascript
    assert "Stopped after 2 hours" in javascript
    assert 'id="draftQuestion"' in html
    assert 'id="questionOut"' in html
    assert "/api/sessions/${id}/questions" in javascript
    assert "window.close()" not in javascript
    assert "base_revision: baseRevision" in javascript
    assert "recorder.start(5000)" in javascript
    assert "speech-microphone" in javascript
    assert "SpeechRecovery.remove" in javascript
    assert 'id="copyTranscriptPath"' in html
    assert "/api/sessions/${state.selectedId}/transcript-path" in javascript
    assert "overflow: hidden" in html
    assert "position: sticky" in html


def test_google_meet_capture_safeguards():
    capture = (ROOT / "web" / "capture.js").read_text(encoding="utf-8")
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    ui = (ROOT / "web" / "ui.js").read_text(encoding="utf-8")

    # AudioContext must be created synchronously before awaiting getDisplayMedia so Chrome
    # focusing the shared Google Meet tab does not suspend AudioContext initialization.
    assert capture.index("new AudioContext()") < capture.index("await navigator.mediaDevices.getDisplayMedia")
    assert 'addEventListener("statechange"' in capture
    # Microphone-only mode must disable echoCancellation/noiseSuppression so Chrome AEC
    # does not subtract Google Meet speaker audio from the microphone.
    assert "echoCancellation: false" in capture
    assert "noiseSuppression: false" in capture
    # Meeting mode keeps mic echoCancellation on, requests unprocessed tab audio,
    # falls back on OverconstrainedError, and attaches a muted Audio sink for Chromium WebAudio.
    assert "echoCancellation: true" in capture
    assert "suppressLocalAudioPlayback: false" in capture
    assert "OverconstrainedError" in capture
    assert "sink.muted = true" in capture
    assert "sink.srcObject = meetingStream" in capture
    assert "createDynamicsCompressor" in capture
    assert "CaptureController" in capture
    # UI exposes Google Meet capture clearly and surfaces an inline tip on silent mic-only sessions.
    assert "Google Meet / Tab + Mic" in html
    assert "capture.js?v=3" in html
    assert "ui.js?v=6" in html
    assert "meetingSourceTip" in ui
    # Active deployment telemetry reporter captures browser actions and errors cleanly.
    assert "/api/telemetry" in ui
    assert "unhandledrejection" in ui
    assert "capture_error" in ui
    assert "navigator.sendBeacon" in ui
    assert "classifyCaptureNotice" in ui
    # Permanently rejected recovery chunks stay blocked across tab reloads until manual Recover audio.
    app_js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert "speech-blocked-captures" in app_js
    assert "saveBlockedCaptures()" in app_js
    # Question List (Ideas) panel lives under Craft a Question with credit-safe controls.
    assert 'id="qTabCraft"' in html
    assert 'id="qTabIdeas"' in html
    assert 'id="proposeIdeasBtn"' in html
    assert 'id="ideasAutoToggle"' in html
    assert "/question-ideas" in ui
    assert "IDEAS_AUTO_MIN_MS" in ui
