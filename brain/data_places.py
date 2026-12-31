from pathlib import Path

PLACES = {
    "ARTY_ENGINE_MODELS": "arty-engine/models",
    "BRAIN_FILES": "brain/files", "BRAIN_CONFIG": "brain/live-settings/brain.json", "BRAIN_OWN_APPS_FILE": "brain/own-apps.json",
    "BRAIN_SHARES": "brain/shares", "APP_ACTIONS_STATE": "brain/state/app-actions.json", "BRAIN_DB": "brain/state/arty.db",
    "CALENDAR_REMINDED": "brain/state/calendar-reminded.json", "COACH_RULES_FILE": "brain/state/coach-rules.json",
    "CRISIS_VECTORS_FILE": "brain/state/crisis-vectors.json", "DESKTOP_LOOK_STATE": "brain/state/desktop-look.json",
    "EMAIL_WATCH_STATE": "brain/state/email-watch.json", "EXPIRY_STATE": "brain/state/expiry-warned.json", "FAIL_CASES_DIR": "brain/state/fail-cases",
    "FOLLOW_UPS_STATE": "brain/state/follow-ups.json", "HELD_ACTIONS_STATE": "brain/state/held-actions.json",
    "LEARNED_LOG": "brain/state/learned.jsonl", "RECALL_LEFT_OUT_FILE": "brain/state/left-out-of-recall.json",
    "MADE_MOVES_FILE": "brain/state/made-moves.json", "MEMORY_DOUBTS_FILE": "brain/state/memory-doubts.json",
    "MEMORY_EVIDENCE_FILE": "brain/state/memory-evidence.json", "MEMORY_FACT_IDS_FILE": "brain/state/memory-fact-ids.json",
    "MEMORY_TIDY_STATE": "brain/state/memory-tidy.json",
    "MEMORY_VERSIONS_FILE": "brain/state/memory-versions.jsonl", "MODEL_LEVELS_STATE": "brain/state/model-levels.json",
    "MODEL_DOWNLOAD_FILE": "brain/state/model-download.json",
    "MOOD_NOTES_FILE": "brain/state/mood-notes.json", "OUTBOUND_LOG": "brain/state/outbound.log",
    "OPENERS_FILE": "brain/state/openers.json", "PC_TAKEOVER_STATE": "brain/state/pc-takeover.json",
    "PERSON_MEMORY_FILE": "brain/state/person-memory.json", "PERSONA_IMPORT_FILE": "brain/state/persona-import.json",
    "QUIET_HOURS_STATE": "brain/state/quiet-hours.json", "REVISION_OFFERS_STATE": "brain/state/revision-offers.json",
    "ROOM_NOTES_STATE": "brain/state/room-notes.json", "SERVER_ALERTS_STATE": "brain/state/server-alerts.json",
    "SETTINGS_VERSIONS_FILE": "brain/state/settings-versions.json",
    "STYLE_FILE": "brain/state/style.json", "TURN_SOURCES_FILE": "brain/state/turn-sources.json", "UNREAD_TIME_FILE": "brain/state/unread-time.json",
    "WATCHERS_STATE": "brain/state/watchers.json", "WRITING_VOICE_FILE": "brain/state/writing-voice.json", "BRAIN_GPU_LOCK": "cache/gpu-lock",
    "WHISPER_MODELS_DIR": "media/models", "WHISPER_PYTHON": "media/venv/bin/python", "MEMORY_ARCHIVE_FILE": "memory/archived-facts.jsonl",
    "ARTY_CONVERSATIONS": "memory/conversations", "ARTY_OWN_SECRETS": "secrets/brain", "ARTY_HOME_ENGINE_FILE": "secrets/brain/home-engine.json",
    "ONLINE_MODELS_FILE": "secrets/brain/online-models.json", "RECALL_KEY_FILE": "secrets/brain/recall-left-out.key",
    "CALENDAR_ENV": "secrets/calendar.env", "MAIL_ENV": "secrets/mail.env", "OWN_APPS_ENV": "secrets/own-apps.env",
    "REMOTE_HOSTS_FILE": "secrets/remote-access.env",
}


def settings_under(folder) -> dict[str, str]:
    return {name: str(Path(folder, path)) for name, path in PLACES.items()}
