import { CONVERSATIONS_KEY, DELETED_KEY, waitingKeys } from "./conversations.js";
import { DEFAULT_REPLY_MODE, storedReplyMode } from "./replymode.js";
import { DEFAULT_PERCENT, storedPercent } from "./confidence.js";

const SETTINGS_KEY = "arty.connection";
const PREFERENCES_KEY = "arty.preferences";
const PLAIN_CHARACTERS = /^[!-~]*$/;

export function isComplete(settings) {
  if (!settings || !settings.apiKey?.trim()) return false;
  return Boolean(settings.accessId?.trim()) === Boolean(settings.accessSecret?.trim());
}

export function cleanSettings({ apiKey = "", accessId = "", accessSecret = "" }) {
  return { apiKey: apiKey.trim(), accessId: accessId.trim(), accessSecret: accessSecret.trim() };
}

export function isSendable({ apiKey, accessId, accessSecret }) {
  return [apiKey, accessId, accessSecret].every((key) => PLAIN_CHARACTERS.test(key));
}

function readJson(storage, key) {
  try {
    return JSON.parse(storage.getItem(key) ?? "null");
  } catch {
    return null;
  }
}

export function loadSettings(storage) {
  const saved = readJson(storage, SETTINGS_KEY);
  return isComplete(saved) ? cleanSettings(saved) : null;
}

export function saveSettings(storage, settings) {
  const cleaned = cleanSettings(settings);
  if (!isComplete(cleaned)) throw new Error("The app key is needed, and the Access id and secret go together.");
  storage.setItem(SETTINGS_KEY, JSON.stringify(cleaned));
  return cleaned;
}

export function forgetSettings(storage) {
  storage.removeItem(SETTINGS_KEY);
}

export function forgetEverything(storage) {
  for (const key of [SETTINGS_KEY, PREFERENCES_KEY, CONVERSATIONS_KEY, DELETED_KEY, ...waitingKeys(storage)]) storage.removeItem(key);
}

export function loadPreferences(storage) {
  const saved = { readAloud: false, lastChat: null, lastSeenUpdate: 0, quietCategories: [], updateCheck: true, dismissedUpdate: "",
    replyMode: DEFAULT_REPLY_MODE, confidenceOn: false, confidencePercent: DEFAULT_PERCENT, ...(readJson(storage, PREFERENCES_KEY) ?? {}) };
  if (typeof saved.updateCheck !== "boolean") saved.updateCheck = true;
  if (typeof saved.dismissedUpdate !== "string") saved.dismissedUpdate = "";
  if (!Array.isArray(saved.quietCategories)) saved.quietCategories = [];
  saved.replyMode = storedReplyMode(saved.replyMode);
  if (typeof saved.confidenceOn !== "boolean") saved.confidenceOn = false;
  saved.confidencePercent = storedPercent(saved.confidencePercent);
  return saved;
}

export function savePreferences(storage, changes) {
  const updated = { ...loadPreferences(storage), ...changes };
  storage.setItem(PREFERENCES_KEY, JSON.stringify(updated));
  return updated;
}
