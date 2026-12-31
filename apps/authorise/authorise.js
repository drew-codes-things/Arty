const CODE_SHAPE = /^[A-Z2-9]{4}-?[A-Z2-9]{4}$/;
const PLAIN_CHARACTERS = /^[!-~]*$/;
const CODE_PARAM = "code";
export const SETTINGS_KEY = "arty.connection";
const WEB_PROTOCOLS = new Set(["http:", "https:"]);
const REQUEST_TIMEOUT_MS = 45000;
const SECONDS_PER_MINUTE = 60;
const MS_PER_SECOND = 1000;
export const UNAUTHORISED = 401;
const FORBIDDEN = 403;
const NOT_FOUND = 404;

const TITLE = "Approve a sign-in";
const ENDINGS = {
  expired: ["This code has run out", "A code works for 10 minutes. Start the sign-in again in the terminal to get a new one. Nothing was shared."],
  used: ["This code was already allowed", "Each code works once. If that wasn't you, turn that program's key off in Arty's list of approved devices."],
  refused: ["This code was already refused", "The program got no key. If you do want to let it in, start the sign-in again in the terminal."],
  unknown: ["Arty doesn't know this code", "Check it against the terminal. If it's the same, start the sign-in again there: Arty forgets its codes when it restarts."],
};
const NO_CODE = ["There's no code in this address", "Open the whole link the terminal shows, or start the sign-in again there."];
const ALLOWED = ["Allowed", "Go back to the terminal: it signs in by itself. You can close this page."];
const REFUSED = ["Refused", "The program got no key. You can close this page."];
const NEEDS_OWN_KEY = "The key you gave can't approve sign-ins. Enter Arty's own key, the app key.";
const SAVED_KEY_CAN_NOT = "The key this browser has saved can't approve sign-ins. Enter Arty's own key, the app key: it is used for this once and not saved.";
export const KEY_REFUSED = "Arty didn't accept that key.";
const REFUSED_ON_THE_WAY = "The way to Arty is closed for this browser. Away from home it needs the Cloudflare Access id and secret too.";
const KEYS_MISSING = "Enter the app key. The Access id and secret go together: both or neither.";
const NOT_A_KEY = "Those keys can't be right: a key only has plain letters, digits and signs, without spaces.";
const WRONG_CODE = "That isn't the code this page is about. If your terminal shows a different one, choose Refuse.";

const HIDDEN_NOTE = "This holds hidden characters. They are shown as marks like ^[ or [U+202E].";
const UNSEEN = /[\p{Cc}\p{Cf}\p{Co}\p{Cs}\p{Zl}\p{Zp}\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u2800\u3164\ufdd0-\ufdef\ufe00-\ufe0f\uffa0\ufff0-\ufffb\ufffe\uffff\u{16fe4}\u{1d159}\u{e0000}-\u{e0fff}]/u;
const PICTURE = /(?![\0-\x7f\u2800\u{1d159}])[\p{So}\p{Sm}\u203c\u2049\u2139\u3030]/u;
const PICTURE_STYLE = /[\ufe0e\ufe0f]/u;
const SKIN_TONE = /[\u{1f3fb}-\u{1f3ff}]/u;
const KEYCAP = /[0-9#*]/;
const JOINER = "\u200d";
const NON_JOINER = "\u200c";
const CURSIVE_LETTER = /(?=[\p{L}\p{M}])[\u0600-\u077f\u08a0-\u08ff]/u;
const LETTER_WITH_BOTH_JOINERS = /(?=[\p{L}\p{M}])[\u0700-\u074f\u0900-\u0dff\u1000-\u109f\u1780-\u17b3\u17b6-\u17ff]/u;
const LETTERS_OF_ONE_SCRIPT = 0x80;
const FLAG = "\u{1f3f4}";
const FIRST_TAG = 0xe0000;
const LAST_TAG = "\u{e007f}";
const inTags = (region) => [...region].map((sign) => String.fromCodePoint(FIRST_TAG + sign.charCodeAt(0))).join("");
const FLAG_ENDINGS = new Set(["gbeng", "gbsct", "gbwls"].map((region) => inTags(region) + LAST_TAG));
const FLAG_ENDING_LENGTH = 6;
const ENCLOSING_KEYCAP = "\u20e3";
const CARET_SHIFT = 0x40;
const LAST_CARET = 0x1f;
const DELETE = 0x7f;
const HEX = 16;
const HEX_DIGITS = 4;

function isPartOfPicture(letter, before, after) {
  if (PICTURE_STYLE.test(letter)) return PICTURE.test(before) || (KEYCAP.test(before) && after === ENCLOSING_KEYCAP);
  return letter === JOINER && (PICTURE.test(before) || PICTURE_STYLE.test(before) || SKIN_TONE.test(before)) && PICTURE.test(after);
}

function scriptOf(letter) {
  return Math.floor(letter.codePointAt(0) / LETTERS_OF_ONE_SCRIPT);
}

function isBetweenLetters(letter, before, after) {
  if (letter === NON_JOINER && CURSIVE_LETTER.test(before) && CURSIVE_LETTER.test(after)) return true;
  return (letter === JOINER || letter === NON_JOINER) && LETTER_WITH_BOTH_JOINERS.test(before) && LETTER_WITH_BOTH_JOINERS.test(after) && scriptOf(before) === scriptOf(after);
}

function isPartOfFlag(index, letters) {
  const flag = letters.slice(Math.max(0, index - FLAG_ENDING_LENGTH), index).lastIndexOf(FLAG);
  if (flag < 0) return false;
  const start = Math.max(0, index - FLAG_ENDING_LENGTH) + flag + 1;
  return FLAG_ENDINGS.has(letters.slice(start, start + FLAG_ENDING_LENGTH).join(""));
}

function isHidden(letter, index, letters) {
  if (letter === "\n" || letter === "\t" || !UNSEEN.test(letter)) return false;
  const [before, after] = [letters[index - 1] ?? "", letters[index + 1] ?? ""];
  return !isPartOfPicture(letter, before, after) && !isBetweenLetters(letter, before, after) && !isPartOfFlag(index, letters);
}

function markOf(letter) {
  const code = letter.codePointAt(0);
  if (code <= LAST_CARET || code === DELETE) return `^${String.fromCharCode(code ^ CARET_SHIFT)}`;
  return `[U+${code.toString(HEX).toUpperCase().padStart(HEX_DIGITS, "0")}]`;
}

export function marked(text) {
  return [...String(text ?? "")].map((letter, index, letters) => (isHidden(letter, index, letters) ? markOf(letter) : letter)).join("");
}

function hasHidden(text) {
  return [...String(text ?? "").replaceAll("\r\n", "\n")].some(isHidden);
}

export function readCode(search) {
  const raw = new URLSearchParams(search ?? "").get(CODE_PARAM);
  const code = String(raw ?? "").trim().toUpperCase();
  if (!CODE_SHAPE.test(code)) return null;
  const letters = code.replace("-", "");
  return `${letters.slice(0, 4)}-${letters.slice(4)}`;
}

export function withoutCode(href) {
  const url = new URL(href);
  url.searchParams.delete(CODE_PARAM);
  return url.pathname + url.search + url.hash;
}

function lettersOf(code) {
  return String(code ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "");
}

export function codesMatch(expected, typed) {
  const wanted = lettersOf(expected);
  return wanted.length > 0 && lettersOf(typed) === wanted;
}

export function isComplete(settings) {
  if (!settings || !settings.apiKey?.trim()) return false;
  return Boolean(settings.accessId?.trim()) === Boolean(settings.accessSecret?.trim());
}

export function cleanSettings({ apiKey = "", accessId = "", accessSecret = "" }) {
  return { apiKey: apiKey.trim(), accessId: accessId.trim(), accessSecret: accessSecret.trim() };
}

function isSendable(settings) {
  return Object.values(settings).every((key) => PLAIN_CHARACTERS.test(key));
}

export function loadSettings(storage) {
  try {
    const saved = JSON.parse(storage.getItem(SETTINGS_KEY) ?? "null");
    return isComplete(saved) ? cleanSettings(saved) : null;
  } catch {
    return null;
  }
}

export function saveSettings(storage, settings) {
  try {
    storage.setItem(SETTINGS_KEY, JSON.stringify(cleanSettings(settings)));
  } catch (error) {
    console.warn("This browser didn't keep the key:", error?.message);
  }
}

export function approveElsewhereLink(approvePage, code) {
  let page;
  try {
    page = new URL(String(approvePage ?? ""));
  } catch {
    return null;
  }
  if (!WEB_PROTOCOLS.has(page.protocol)) return null;
  page.searchParams.set(CODE_PARAM, code);
  return page.toString();
}

function minutesText(seconds) {
  const minutes = Math.floor(seconds / SECONDS_PER_MINUTE);
  if (minutes < 1) return "less than a minute";
  return minutes === 1 ? "1 minute" : `${minutes} minutes`;
}

export function askedSince(waitedSeconds, now = new Date()) {
  const asked = new Date(now.getTime() - waitedSeconds * MS_PER_SECOND);
  const clock = asked.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return `${clock}, ${minutesText(waitedSeconds)} ago`;
}

class AskError extends Error {
  constructor(status, message, reason = "") {
    super(message);
    this.status = status;
    this.reason = reason;
  }
}

async function errorOf(response) {
  const answer = await response.json().catch(() => null);
  return typeof answer?.error?.message === "string" ? answer.error : null;
}

export async function ask(settings, method, path, json) {
  const headers = { Accept: "application/json" };
  if (settings) headers.Authorization = `Bearer ${settings.apiKey}`;
  if (settings?.accessId) {
    headers["CF-Access-Client-Id"] = settings.accessId;
    headers["CF-Access-Client-Secret"] = settings.accessSecret;
  }
  if (json !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await globalThis.fetch(path, {
      method, headers, body: json === undefined ? undefined : JSON.stringify(json), redirect: "manual", cache: "no-store",
      credentials: "same-origin", signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch (error) {
    throw new AskError(0, `Can't reach Arty (${error?.message || "no connection"}). Check the connection and try again.`);
  }
  if (response.type === "opaqueredirect") throw new AskError(FORBIDDEN, REFUSED_ON_THE_WAY);
  if (!response.ok) {
    const told = await errorOf(response);
    if (told) throw new AskError(response.status, told.message, told.reason);
    if (response.status === UNAUTHORISED || response.status === FORBIDDEN) throw new AskError(FORBIDDEN, REFUSED_ON_THE_WAY);
    throw new AskError(response.status, `Arty couldn't answer (HTTP ${response.status}). Try again in a minute.`);
  }
  return response.json();
}

export function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === false) continue;
    if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else element.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children) element.append(child);
  return element;
}

function secretField(label, name) {
  return h("label", {}, label, h("input", { type: "password", name, autocomplete: "off", autocapitalize: "off", spellcheck: "false" }));
}

export function keyForm({ onKeys, showProblem }) {
  const connect = h("button", { type: "submit", class: "primary" }, "Continue");
  const form = h("form", {
    onsubmit: async (event) => {
      event.preventDefault();
      const typed = cleanSettings(Object.fromEntries(new FormData(form)));
      if (!isComplete(typed)) return showProblem(KEYS_MISSING);
      if (!isSendable(typed)) return showProblem(NOT_A_KEY);
      connect.disabled = true;
      await onKeys(typed);
      connect.disabled = false;
      return undefined;
    },
  }, secretField("App key", "apiKey"),
  h("details", {}, h("summary", {}, "Away from home, behind Cloudflare Access"),
    secretField("Cloudflare Access id", "accessId"), secretField("Cloudflare Access secret", "accessSecret")),
  h("p", { class: "help" }, "The app key is on the machine running the brain, in /srv/ai/secrets/arty-api.txt. With the easy install, one command shows it there: sudo arty-install key on Linux, sudo /Library/Arty/arty-install key on a Mac, or cmd /c \"C:\\Program Files\\Arty\\arty-install.cmd\" key on Windows, as administrator. It stays in this browser and is only sent to Arty."),
  connect);
  return form;
}

function codeShown(code) {
  return h("p", { class: "code" },
    h("span", { "aria-hidden": "true" }, code),
    h("span", { class: "spelled" }, `Code: ${[...code.replace("-", "")].join(" ")}`));
}

export function start({ storage, location, history }) {
  const [title, status, content] = ["title", "status", "content"].map((id) => document.getElementById(id));
  const code = readCode(location.search);
  let saved = loadSettings(storage);
  let turnedOff = "";

  const show = (heading, text, ...parts) => {
    title.textContent = heading;
    document.title = `${heading} - Arty`;
    status.textContent = text;
    status.className = "notice";
    content.replaceChildren(...parts);
    title.focus();
  };
  const showProblem = (text) => {
    status.textContent = text;
    status.className = "notice problem";
  };
  const showEnding = (reason) => show(...(ENDINGS[reason] ?? ENDINGS.unknown));

  const offerStarfire = async (slot) => {
    const answer = await ask(null, "GET", "/v1/device/approver").catch(() => null);
    const link = approveElsewhereLink(answer?.approve_page, code);
    if (link) slot.replaceChildren(h("a", { href: link, rel: "noopener noreferrer" }, "No key here? Approve it in starfire"));
  };

  const askForKey = (problem = "") => {
    const form = keyForm({ onKeys: lookUp, showProblem });
    const elsewhere = h("p", {});
    show(TITLE, `This link is about the code ${code}. Enter Arty's key to see which program asks.`, form, elsewhere);
    if (problem) showProblem(problem);
    offerStarfire(elsewhere);
  };

  const refusedKey = (error, wasSaved) => {
    if (error.status === UNAUTHORISED) {
      if (wasSaved) [turnedOff, saved] = [saved.apiKey, null];
      return askForKey(wasSaved ? "The key this browser has saved no longer works." : KEY_REFUSED);
    }
    return askForKey(error.message);
  };

  const keepTyped = (settings) => {
    const kept = loadSettings(storage);
    const isFree = kept ? [settings.apiKey, turnedOff].includes(kept.apiKey) : !saved;
    if (!isFree) return;
    const { accessId, accessSecret } = settings.accessId ? settings : kept ?? settings;
    saveSettings(storage, { ...settings, accessId, accessSecret });
    saved = settings;
  };

  const lookUp = async (settings) => {
    const wasSaved = settings === saved;
    let waiting;
    try {
      waiting = await ask(settings, "GET", `/v1/device/pending?code=${encodeURIComponent(code)}`);
    } catch (error) {
      if (error.status === NOT_FOUND) return showEnding(error.reason);
      if (error.status === UNAUTHORISED || error.status === FORBIDDEN) return refusedKey(error, wasSaved);
      return show(TITLE, error.message, h("button", { type: "button", class: "primary", onclick: () => lookUp(settings) }, "Try again"));
    }
    if (!waiting.may_approve) return askForKey(wasSaved ? SAVED_KEY_CAN_NOT : NEEDS_OWN_KEY);
    if (!wasSaved) keepTyped(settings);
    return showRequest(settings, waiting);
  };

  const showRequest = (settings, waiting) => {
    const typed = h("input", {
      type: "text", autocomplete: "off", autocapitalize: "characters", spellcheck: "false", "aria-describedby": "code-problem",
      oninput: () => {
        typed.setAttribute("aria-invalid", "false");
        problem.textContent = "";
      },
    });
    const problem = h("p", { id: "code-problem", class: "problem", role: "alert" });
    const allow = h("button", { type: "submit", class: "primary" }, "Allow");
    const refuse = h("button", { type: "button", onclick: () => answer(false) }, "Refuse");
    const answer = async (approve) => {
      allow.disabled = refuse.disabled = true;
      try {
        await ask(settings, "POST", "/v1/device/approve", { user_code: code, approve });
      } catch (error) {
        if (error.status === NOT_FOUND) return showEnding(error.reason);
        if (error.status === UNAUTHORISED || error.status === FORBIDDEN) return refusedKey(error, settings === saved);
        allow.disabled = refuse.disabled = false;
        return showProblem(error.message);
      }
      return show(...(approve ? ALLOWED : REFUSED));
    };
    const form = h("form", {
      onsubmit: (event) => {
        event.preventDefault();
        if (allow.disabled) return undefined;
        if (codesMatch(code, typed.value)) return answer(true);
        typed.setAttribute("aria-invalid", "true");
        problem.textContent = WRONG_CODE;
        return typed.focus();
      },
    }, h("label", {}, "Type the code your terminal shows", typed), problem, h("div", { class: "row" }, allow, refuse));
    show("A program wants to sign in", "Only allow this if you started it yourself. It gets its own key and can then do everything Arty can.",
      h("dl", {},
        h("dt", {}, "It calls itself"), h("dd", {}, h("bdi", {}, marked(waiting.name || "A device"))),
        h("dt", {}, "Asks from"), h("dd", {}, h("bdi", {}, marked(waiting.address || "an unknown address"))),
        h("dt", {}, "Since"), h("dd", {}, askedSince(waiting.waited_seconds))),
      ...([waiting.name, waiting.address].some(hasHidden) ? [h("p", { class: "problem" }, HIDDEN_NOTE)] : []),
      codeShown(code), form);
  };

  if (!code) return show(...NO_CODE);
  history.replaceState(null, "", withoutCode(location.href));
  if (!saved) return askForKey();
  show(TITLE, "Checking the code...");
  return lookUp(saved);
}

function storageOf(page) {
  try {
    return page.localStorage;
  } catch {
    return null;
  }
}

if (globalThis.document?.getElementById?.("content")) start({ storage: storageOf(window), location: window.location, history: window.history });
