"""A visible Google Chrome window the assistant drives by page content instead of pixels.

Runs inside the desktop session (DISPLAY :0) with a persistent profile, so logins
made by the user in this window are kept. Listens on 127.0.0.1 only; the workspace
tools reach it over SSH. Single-threaded on purpose: Playwright's sync API isn't
thread-safe, and one browser should do one thing at a time.
"""
import base64
import contextlib
import hmac
import ipaddress
import json
import os
import queue
import random
import re
import secrets
import signal
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

import click_rules
import page_sight
import page_target
import site_check
import site_gate
import site_measures
import site_window
import web_host
from click_rules import NAMES_JS, SHOWN_NAME_CHARS

PROFILE = os.path.expanduser("~/.browser-profile")
# Google Chrome, not Playwright's "Chrome for Testing" build: Google refuses to sign in on
# the testing build, and the "Sign in to websites" shortcut must open this same browser and profile.
CHROME = "/usr/bin/google-chrome"
DOWNLOADS = os.path.expanduser("~/Downloads")
PORT = 9333
# Chrome's debugging port, for this agent to drive it: bound to 127.0.0.1, so only the desktop VM itself can reach it.
DEBUG_PORT = 9223
CHROME_START_SECONDS = 20
DOWNLOAD_WAIT_MS = 120000
TEXT_LIMIT = 8000
ELEMENT_LIMIT = 120
ACTION_TIMEOUT_MS = 15000
MEDIA_WAIT_TRIES = 6
MEDIA_WAIT_MS = 1500
MEDIA_STATE_JS = """() => {
  const players = [...document.querySelectorAll('video, audio')]
    .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight);
  const player = players[0];
  if (!player) return null;
  const box = player.getBoundingClientRect();
  return {paused: player.paused, ended: player.ended, muted: player.muted || player.volume === 0,
          time: player.currentTime, duration: Number.isFinite(player.duration) ? player.duration : 0,
          x: box.x + box.width / 2, y: box.y + box.height / 2};
}"""

PRESSED_AT_JS = NAMES_JS + """
  const pressedAt = (found) => {
  const box = found.getClientRects()[0];
  const hit = box ? document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) : null;
  const at = hit && found.contains(hit) ? hit : found;
  let el = at.closest(controls);
  if (!el) {
    el = at;
    for (let outer = parentOf(el); outer && outer !== document.body && getComputedStyle(outer).cursor === 'pointer'; outer = parentOf(outer)) el = outer;
  }
  return el;
  };
  const toldOf = (el) => ({name: nameOf(el), shown: shownName(el), acts: !isTypedIn(el) && !goesAhead(el)});
"""
CLICK_NAME_JS = "(found, askingWords) => {" + PRESSED_AT_JS + "  return toldOf(pressedAt(found));\n}"
MARK_SCRIPTS_JS = f"() => {{ {click_rules.MARK_SCRIPTS_JS} }}"
MARK_THE_PRESS_JS = """(el) => {
  document.querySelectorAll('[data-agent-press]').forEach(old => old.removeAttribute('data-agent-press'));
  el.setAttribute('data-agent-press', '');
}"""
WHAT_IS_PRESSED_JS = "(askingWords, isTied) => {" + PRESSED_AT_JS + """
  const marked = (root) => [...root.querySelectorAll('[data-agent-press]'), ...Array.from(root.querySelectorAll('*')).filter(el => el.shadowRoot).flatMap(el => marked(el.shadowRoot))];
  const found = marked(document), items = globalThis.artyItems;
  found.forEach(el => el.removeAttribute('data-agent-press'));
  if (found.length !== 1) return null;
  const el = pressedAt(found[0]), number = (Array.from(items || []).find(([, item]) => item === el) || [''])[0];
  return {...toldOf(el), kind: pressKind(el), number, isField: isTypedIn(found[0]), hasList: !!items, ...(isTied ? {look: lookOver(el, true)} : {})};
}"""
FIND_AGAIN_JS = """(number) => {
  const el = (globalThis.artyItems || new Map()).get(number);
  if (!el || !el.isConnected) return false;
  document.querySelectorAll('[data-agent-id]').forEach(other => { if (other !== el && other.getAttribute('data-agent-id') === number) other.removeAttribute('data-agent-id'); });
  el.setAttribute('data-agent-id', number);
  return true;
}"""
ENTER_IN_FIELD_JS = "(el, askingWords) => {" + NAMES_JS + "  return decodeURIComponent(enterHere(el, false, false)).replace(/^[?]$/, '');\n}"
ENTER_UNCLEAR_JS = "(el, askingWords) => {" + NAMES_JS + "  return enterHere(el, false, false) === '?';\n}"
ENTER_ON_PAGE_JS = "([isForced, isSpace, askingWords]) => {" + NAMES_JS + """
  const name = decodeURIComponent(enterHere(document.activeElement, isForced, isSpace));
  return actIn(name) ? name : '';
}"""
ENTER_ON_PAGE_UNCLEAR_JS = "([isForced, isSpace, askingWords]) => {" + NAMES_JS + "  return !!enterHere(document.activeElement, isForced, isSpace);\n}"
HAS_SEVERAL_LINES_JS = "(el, askingWords) => {" + NAMES_JS + "  return hasSeveralLines(el);\n}"
LINE_BREAK_KEYS = "Shift+Enter"
SPACE_KEYS = frozenset({"space", " "})
ENTER_KEYS = frozenset({"enter", "return", "numpadenter", "\n", "\r"})
FORCING_KEYS = re.compile(r"\b(?:control|controlormeta|meta)\+", re.IGNORECASE)
ANOTHER_NAME = ('nothing was {done}: "{target}" is only a part of "{name}", and that is what would be clicked. Only if that is what was asked for, '
                "click it by {how}")
ANOTHER_ITEM = 'nothing was {done}: item {target} is not listed as "{name}", which is what would be clicked. First read the page again'
PAGE_HAS_CHANGED = "nothing was {done}: the page or that item is not what it was when it was last read. First read the page again"
NOT_WHAT_WAS_AGREED = "nothing was {done}: that is no longer what the owner said yes to, so read the page again and ask once more"
ASKED_BY_AN_OLDER_ARTY = ("nothing was {done}: Arty is older than this browser helper and doesn't say what the owner read before saying yes. "
                          "Tell the owner to update Arty; until then they can do it by hand in the browser")
NOT_A_FIELD = 'nothing was typed: "{name}" is not a field to type into. Read the page again and take the number of a field'
ENTER_ENDS = ('nothing was {done}: Enter here would press "{name}". Only if that is what was asked for, click that button by its full name '
              "or number; fill in the field without submit first")
ENTER_IS_UNCLEAR = ("nothing was {done}: this page does not say what Enter does here. Only if that is what was asked for, read the page again and type "
                    "into the field by its number with submit, or click the button by its number")
NEW_LINE = re.compile(r"\r\n|\r|\n")

LIST_ELEMENTS_JS = """
(given) => {
  const [limit, askingWords] = [].concat(given);
""" + NAMES_JS + """
  const selector = 'a[href], button, input:not([type=hidden]), textarea, select, :is([role=button], [role=link], [role=textbox], [role=menuitem], [role=tab], [contenteditable=true]):not(form)';
  const visible = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 2 && r.height > 2 && s.visibility !== 'hidden' && s.display !== 'none' && r.bottom > 0 && r.top < innerHeight * 3; };
  document.querySelectorAll('[data-agent-id]').forEach(el => el.removeAttribute('data-agent-id'));
  const items = [];
  globalThis.artyItems = new Map();
  for (const el of document.querySelectorAll(selector)) {
    if (!visible(el)) continue;
    const label = shownName(el);
    if (!label && isPlainLink(el)) continue;
    const id = items.length + 1;
    el.setAttribute('data-agent-id', String(id));
    globalThis.artyItems.set(String(id), el);
    items.push({number: String(id), kind: pressKind(el), name: label});
    if (items.length >= limit) break;
  }
  return items;
}
"""
NAMES_NOW_JS = "(askingWords, meant) => {" + NAMES_JS + """
  return globalThis.artyItems ? Array.from(globalThis.artyItems).filter(([, el]) => el.isConnected).map(([number, el]) => [number, shownName(el), pressKind(el), lookOver(el, number === meant)]) : null;
}"""
FOCUS_JS = "(askingWords) => {" + NAMES_JS + """
  const deepest = innermost(document.activeElement), at = deepest && isTheWholePage(deepest) ? frameAround(deepest) : deepest;
  if (!at) return null;
  return {name: shownName(at), enter: enterHere(at, false, false)};
}"""
FOCUS_LOOKED_AT_JS = "(askingWords) => {" + NAMES_JS + """
  const at = innermost(document.activeElement || document.body);
  return at ? lookOver(at, true) : null;
}"""
WHERE_KEYS_GO_JS = "(askingWords) => {" + NAMES_JS + """
  const at = innermost(document.activeElement);
  return !at ? '' : isTypedIn(at) ? 'field' : isAFrame(at) || documentOf(at) !== document ? 'another page' : '';
}"""
KEY_EVENTS = frozenset({"keydown", "keypress", "keyup"})
TEXT_FIELDS = frozenset({"INPUT", "TEXTAREA"})
LISTED = "listed"
FOCUS, AIMED = "focus", "aimed"


CHALLENGE_FRAMES = page_sight.CHECK_ADDRESSES
CHALLENGE_PHRASES = (
    "just a moment", "verify you are human", "verify you're human", "are you a robot", "not a robot",
    "unusual traffic", "security check", "security verification", "quick security check", "complete the captcha",
    "press and hold", "checking your browser", "access denied", "bot detection",
)
CHALLENGE_URLS = ("/checkpoint/", "/challenge", "captcha", "/sorry/")
SURE_CHALLENGE_URLS = ("/checkpoint/challenge", "google.com/sorry/")
POSTS_JS = """
() => Array.from(document.querySelectorAll('div.feed-shared-update-v2, div[data-urn^="urn:li:activity"]')).map(post => {
  const pick = (selector) => { const el = post.querySelector(selector); return el ? el.innerText.trim() : ''; };
  return {
    urn: post.getAttribute('data-urn') || '',
    author: pick('.update-components-actor__title span[aria-hidden="true"]') || pick('.update-components-actor__title'),
    header: pick('.update-components-header'),
    when: pick('.update-components-actor__sub-description').split('\\n')[0],
    text: pick('.update-components-text') || pick('.feed-shared-update-v2__description'),
  };
})
"""
POSTS_MAX = 50
POSTS_SCROLLS = 15
SIGN_IN_PATHS = ("/uas/login", "/authwall")
SIGN_IN_HOSTS = ("accounts.google.com",)
LOGIN_URLS = ("/login", "/signin", "/sign-in", "/auth/", "/sso")
SHORT_PAGE_CHARS = 800
VISIBLE_PASSWORD_JS = """
() => Array.from(document.querySelectorAll('input[type=password]')).some(field => {
  const box = field.getBoundingClientRect();
  return box.width > 2 && box.height > 2 && getComputedStyle(field).visibility !== 'hidden';
})
"""


VISIBLE_CHALLENGE_JS = """
(markers) => Array.from(document.querySelectorAll('iframe')).some(frame => {
  const src = (frame.src || '').toLowerCase();
  const box = frame.getBoundingClientRect();
  return markers.some(m => src.includes(m)) && box.width > 100 && box.height > 60 && getComputedStyle(frame).visibility !== 'hidden';
})
"""


CARD_FIELD_JS = """
(pattern) => Array.from(document.querySelectorAll('input, iframe')).some(el => {
  const box = el.getBoundingClientRect();
  if (box.width <= 2 || box.height <= 2 || getComputedStyle(el).visibility === 'hidden') return false;
  const pointedAt = ['aria-labelledby', 'aria-describedby'].flatMap(kind => (el.getAttribute(kind) || '').split(/\\s+/)).map(id => id && document.getElementById(id));
  const said = [...Array.from(el.labels || []), ...pointedAt].filter(Boolean).map(node => node.textContent);
  const described = ['autocomplete', 'name', 'id', 'src', 'title', 'placeholder', 'aria-label', 'aria-description'].map(kind => el.getAttribute(kind)).concat(said).filter(Boolean).join(' ');
  return new RegExp(pattern, 'i').test(described);
})
"""


STABLE_SELECTOR_JS = """
(el, pattern) => {
  const kindOf = (e) => e.isContentEditable ? 'textbox' : (e.getAttribute('role') || e.tagName.toLowerCase() + (e.type ? ':' + e.type : ''));
  const described = [el.type, el.getAttribute('autocomplete'), el.getAttribute('name'), el.id].filter(Boolean).join(' ');
  if (new RegExp(pattern, 'i').test(described)) return null;
  const generated = /\\d{4,}|^[:_]|:|^[a-f0-9]{8,}$|^(ember|react|ng-|mui-|css-)/i;
  const anchorOf = (node) => {
    for (const attr of ['data-testid', 'data-test', 'data-qa', 'name', 'id']) {
      const value = node.getAttribute(attr);
      if (!value || value.length > 60 || generated.test(value)) continue;
      return attr === 'id' ? '#' + CSS.escape(value) : node.tagName.toLowerCase() + '[' + attr + '="' + CSS.escape(value) + '"]';
    }
    return null;
  };
  const positionOf = (node) => {
    let index = 1;
    for (let sibling = node.previousElementSibling; sibling; sibling = sibling.previousElementSibling) {
      if (sibling.tagName === node.tagName) index += 1;
    }
    return node.tagName.toLowerCase() + ':nth-of-type(' + index + ')';
  };
  const pointsOnlyHere = (selector) => {
    try {
      const found = document.querySelectorAll(selector);
      return found.length === 1 && found[0] === el;
    } catch (error) {
      return false;
    }
  };
  const parts = [];
  let node = el;
  let anchored = false;
  for (let depth = 0; depth < 12 && node && node !== document.body && node !== document.documentElement; depth += 1) {
    const anchor = anchorOf(node);
    anchored = anchored || Boolean(anchor);
    parts.unshift(anchor || positionOf(node));
    if (anchored && pointsOnlyHere(parts.join(' > '))) return {selector: parts.join(' > '), kind: kindOf(el)};
    node = node.parentElement;
  }
  const rooted = 'body > ' + parts.join(' > ');
  return node === document.body && pointsOnlyHere(rooted) ? {selector: rooted, kind: kindOf(el)} : null;
}
"""


MATCHES_STEP_JS = """
(el, [step, kind]) => {
  const box = el.getBoundingClientRect();
  const style = getComputedStyle(el);
  if (box.width <= 2 || box.height <= 2 || style.visibility === 'hidden' || style.display === 'none') return false;
  const kindNow = el.isContentEditable ? 'textbox' : (el.getAttribute('role') || el.tagName.toLowerCase() + (el.type ? ':' + el.type : ''));
  if (kindNow !== kind) return false;
  const labelledBy = (el.getAttribute('aria-labelledby') || '').split(/\\s+/).map(id => id && document.getElementById(id)).filter(Boolean).map(node => node.innerText);
  const buttonValue = el.tagName === 'INPUT' && ['submit', 'button', 'reset'].includes(el.type) ? el.value : '';
  const names = [el.getAttribute('aria-label'), ...labelledBy, ...Array.from(el.labels || []).map(label => label.innerText), el.innerText, buttonValue, el.placeholder, el.title, el.getAttribute('alt')];
  return names.some(name => typeof name === 'string' && name.toLowerCase().replace(/\\s+/g, ' ').trim().includes(step));
}
"""


# Gmail has its own ordinary Google Chrome window and profile, read by an extension (extensions/gmail/): Google
# signs out a browser that a program drives through the debugging port, as this agent does with the main one.
GMAIL_PROFILE = os.path.expanduser("~/.gmail-chrome")
GMAIL_LAUNCHER = "/usr/local/bin/sign-in-google"
GMAIL_PORT = 9334            # where the extension asks for jobs: 127.0.0.1 only
GMAIL_POLL_SECONDS = 20      # how long a job request from the extension is held open
GMAIL_JOB_SECONDS = 90
GMAIL_START_SECONDS = 30
GMAIL_CONNECTED_SECONDS = 45  # an extension that asked for a job this recently is running
GMAIL_UNREAD_QUERY = "in:inbox is:unread"
GMAIL_SEND = "gmail_send"
GMAIL_ACTIONS = ("gmail_unread", "gmail_list", "gmail_read", "gmail_tabs", GMAIL_SEND)
GMAIL_CHANGING_ACTIONS = frozenset({GMAIL_SEND})
GMAIL_SEND_SECONDS = 120
GMAIL_SEND_HAND_OUT_SECONDS = 30
AGENT_FOLDER = os.path.expanduser("~/.local/browser-agent")
APPS_PROFILE = os.path.expanduser("~/.apps-browser-profile")
APPS_SIGNING_IN_FILE = os.path.join(AGENT_FOLDER, "apps-signing-in")
APPS_CHROME_ARGS = ["--password-store=basic", "--no-first-run"]
PRIVATE_FOLDERS = (PROFILE, GMAIL_PROFILE, APPS_PROFILE, AGENT_FOLDER, os.path.expanduser("~/.ssh"))
TOKEN_FILE = os.path.join(AGENT_FOLDER, "token")
TOKEN_HEADER_FILE = os.path.join(AGENT_FOLDER, "token.header")
EXTENSION_TOKEN_FILE = os.path.join(AGENT_FOLDER, "gmail-extension", "agent-token.json")
TOKEN_HEADER = "X-Arty-Agent-Token"
TOKEN_MIN_CHARS = 32
JSON_TYPE = "application/json"
EXTENSION_ORIGIN = "chrome-extension://"
LOCAL_HOST_NAMES = ("127.0.0.1", "localhost")
SELECTOR_CACHE_FILE = os.path.join(AGENT_FOLDER, "selectors.json")
SELECTOR_CACHE_LIMIT = 300
SELECTOR_MAX_CHARS = 300
KIND_MAX_CHARS = 40
STEP_MAX_CHARS = 120
PERSONAL_STEP = re.compile(r"@|\d{4,}")
NO_CACHE_URLS = ("checkout", "payment", "/pay/", "/pay?", "billing", "/cart", "/basket", "/wallet", "/donate")
SECRET_FIELD_PATTERN = r"password|cc-|card.?number|cardnumber|cvc|cvv|security.?code|expiry|iban|stripe|braintree|adyen|checkout"
CARD_WORDS = (r"(?:credit|debit|bank|payment).?card|name on (?:the )?card|card (?:holder|no\b)|kartennummer|kreditkarte|karteninhaber|kaartnummer|"
              r"kortnummer|num[eé]ro de (?:la )?carte|carte (?:bancaire|de cr[eé]dit)|n[uú]mero d[eoa] (?:la )?(?:tarjeta|cart[aã]o)|"
              r"tarjeta de cr[eé]dito|cart[aã]o de cr[eé]dito|numero (?:della |di )?carta|carta di credito|numer karty|номер карты|カード番号|卡号|卡號")
CODE_WORDS = (r"one.?time.?(?:code|pass|pin)|(?<![a-z])(?:t?otp|2fa|mfa)(?![a-z])|pass.?code|two.?factor|"
              r"(?:verification|verify|sms|authentication|authenticator|auth|login|log.?in|sign.?in|access|confirmation).?code")

OWN_APPS_FILE = "/etc/arty/own-apps.json"
DRIVE = "drive"
CALENDAR = "calendar"
OWN_APP_NAMES = (DRIVE, CALENDAR)
OWN_APP_LANDING = "/api/health"
OWN_APP_ACTIONS = frozenset({"app_call", "app_upload"})
GRADE_SITE = "grade_site"
HOME_ADDRESS = "home_address"
ON_THIS_MACHINE = "that address is on this computer itself, where Arty's own tools listen, so it isn't opened"
HEADED_ARGUMENTS = ("--start-maximized",)
NAVIGATING_ACTIONS = frozenset({"open", "linkedin_posts"})
PLAIN_HOST = re.compile(r"[a-z0-9.-]+")
OWN_APP_REFUSAL = ("{host} is one of your own apps behind the starfire sign-in, so Arty's browser never opens or works on "
                   "it; Arty's app actions reach it in their own browser, after asking you")
APPS_SIGNING_IN = ("the Starfire apps sign-in window is open on the desktop: finish signing in there and close it, "
                   "then ask again")
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
MOST_DOWNLOAD_REDIRECTS = 5
NUMBER = r"\d{1,18}"
SEGMENT = r"[A-Za-z0-9._@~%-]{1,255}"
BROKEN_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
SEGMENT_BREAKERS = frozenset("/\\%")
IN_PAGE_FETCH_MS = 60_000
DAY = r"\d{4}-\d{2}-\d{2}"
OWN_APP_CALLS = {
    DRIVE: (("GET", rf"/api/folders/{NUMBER}"), ("GET", r"/api/search\?q=[A-Za-z0-9._~%+-]{1,600}"),
            ("POST", "/api/nodes/trash"), ("POST", "/api/shares"), ("DELETE", rf"/api/shares/{NUMBER}")),
    CALENDAR: (("GET", "/api/calendars"), ("GET", rf"/api/events\?from={DAY}&to={DAY}"), ("POST", "/api/events"),
               ("GET", rf"/api/calendars/{SEGMENT}/events/{SEGMENT}"),
               ("PATCH", rf"/api/calendars/{SEGMENT}/events/{SEGMENT}"),
               ("DELETE", rf"/api/calendars/{SEGMENT}/events/{SEGMENT}")),
}
UPLOAD_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
MOST_UPLOAD_BYTES = 25 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 2 * 1024 * 1024
SMALLEST_UPLOAD_CHUNK_BYTES = 64 * 1024
MOST_ANSWER_CHARS = 400_000
MOST_FILE_NAME_CHARS = 255
SUCCESS_STATUSES = range(200, 300)
IN_PAGE_REQUEST_JS = """
async ([method, path, json, base64, ifMatch, waitMs]) => {
  const plain = {credentials: 'same-origin', redirect: 'error', cache: 'no-store'};
  const giveUp = AbortSignal.timeout(waitMs);
  let facts;
  try {
    const session = await fetch('/api/session', {...plain, signal: giveUp});
    if (!session.ok) return {signedOut: true};
    facts = await session.json();
  } catch (error) {
    if (giveUp.aborted) return {failed: 'no answer in time'};
    return {signedOut: true};
  }
  if (!facts || typeof facts.csrfToken !== 'string' || !facts.csrfToken) return {signedOut: true};
  const headers = {};
  if (method !== 'GET') headers['X-CSRF-Token'] = facts.csrfToken;
  if (ifMatch) headers['If-Match'] = ifMatch;
  let body;
  if (base64 !== null) {
    headers['Content-Type'] = 'application/octet-stream';
    body = Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
  } else if (json !== null) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(json);
  }
  try {
    const answer = await fetch(path, {...plain, method, headers, body, signal: giveUp});
    return {status: answer.status, text: await answer.text(), timeZone: String(facts.timeZone || ''),
            sharesEnabled: facts.sharesEnabled === true};
  } catch (error) {
    return {failed: String((error && error.message) || error)};
  }
}
"""


ACCEPT_COOKIE_LABEL = (r"^(?:(?:yes,? )?i (?:accept|agree)|(?:accept|allow|agree)(?: to)?(?: all| additional| optional)?"
                       r"(?: cookies)?(?: (?:and|&) (?:continue|close))?|got it|ok|okay|consent|"
                       r"continue with recommended cookies)$")
COOKIE_SETTLE_MS = 1500
CONSENT_HINT = r"cookie|consent|gdpr|privacy|cmp|onetrust|didomi|sp_message|truste|qc-cmp|usercentrics|cookiebot"

ACCEPT_COOKIES_JS = """
([label, hint]) => {
  const consentLike = new RegExp(hint, 'i');
  const acceptLike = new RegExp(label);
  const framed = consentLike.test(location.href);
  const insideBanner = el => {
    for (let node = el; node && node !== document.body; node = node.parentElement) {
      const marks = [node.id, typeof node.className === 'string' ? node.className : '', node.getAttribute('aria-label') || ''].join(' ');
      if (consentLike.test(marks)) return true;
      if (node.getAttribute('role') === 'dialog' && consentLike.test(node.innerText || '')) return true;
    }
    return false;
  };
  const buttons = [...document.querySelectorAll('button, [role=button], a, input[type=button], input[type=submit]')];
  for (const el of buttons) {
    const text = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().toLowerCase().replace(/\\s+/g, ' ');
    if (!acceptLike.test(text)) continue;
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) continue;
    if (!framed && !insideBanner(el)) continue;
    el.click();
    return true;
  }
  return false;
}
"""


def accept_cookies(page) -> bool:
    for frame in page.frames:
        try:
            if frame.evaluate(ACCEPT_COOKIES_JS, [ACCEPT_COOKIE_LABEL, CONSENT_HINT]):
                page.wait_for_timeout(COOKIE_SETTLE_MS)
                return True
        except PlaywrightError:
            continue
    return False


def page_shows(page, script, *args) -> bool:
    try:
        return bool(page.evaluate(script, *args))
    except PlaywrightError:
        return False


def looks_like_bot_check(page, url, title, text) -> bool:
    if page_shows(page, VISIBLE_CHALLENGE_JS, list(CHALLENGE_FRAMES)):
        return True
    if any(marker in url for marker in SURE_CHALLENGE_URLS):
        return True
    if len(text.strip()) >= SHORT_PAGE_CHARS:
        return False
    head = f"{title}\n{text}".lower()
    return any(marker in url for marker in CHALLENGE_URLS) or any(phrase in head for phrase in CHALLENGE_PHRASES)


def looks_like_login_wall(page, url) -> bool:
    address = urllib.parse.urlparse(url)
    if (address.hostname or "") in SIGN_IN_HOSTS or any(marker in address.path for marker in SIGN_IN_PATHS):
        return True
    return any(marker in address.path for marker in LOGIN_URLS) and page_shows(page, VISIBLE_PASSWORD_JS)


def blocked_reason(page, title, text):
    """Why a human is needed on this page (bot check or login wall), or None.
    Only visible challenge frames count: many sites embed an invisible reCAPTCHA on every page."""
    url = page.url.lower()
    if looks_like_bot_check(page, url, title, text):
        return page_sight.HUMAN_CHECK
    if looks_like_login_wall(page, url):
        return "login required"
    return None


def write_private(path: str, text: str):
    temporary = f"{path}.{os.getpid()}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def load_or_make_token(path: str = TOKEN_FILE) -> str:
    try:
        with open(path) as handle:
            token = handle.read().strip()
    except FileNotFoundError:
        token = ""
    if len(token) < TOKEN_MIN_CHARS:
        token = secrets.token_urlsafe(TOKEN_MIN_CHARS)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        write_private(path, token)
    os.chmod(path, 0o600)
    return token


def share_token(token: str, header_file: str = TOKEN_HEADER_FILE, extension_file: str = EXTENSION_TOKEN_FILE):
    write_private(header_file, f"{TOKEN_HEADER}: {token}\n")
    if os.path.isdir(os.path.dirname(extension_file)):
        write_private(extension_file, json.dumps({"token": token}))


def refusal(headers, port: int, token: str, extension_origin_allowed: bool = False) -> tuple[int, str] | None:
    if headers.get("Host", "") not in {f"{name}:{port}" for name in LOCAL_HOST_NAMES}:
        return 403, "requests must be addressed to this computer"
    origin = headers.get("Origin")
    if origin is not None and not (extension_origin_allowed and origin.startswith(EXTENSION_ORIGIN)):
        return 403, "requests from web pages are refused"
    if headers.get("Content-Type", "").split(";")[0].strip().lower() != JSON_TYPE:
        return 415, f"send {JSON_TYPE}"
    supplied = headers.get(TOKEN_HEADER, "")
    if not token or not hmac.compare_digest(supplied.encode(), token.encode()):
        return 401, "missing or wrong token"
    return None


def read_json_object(handler) -> dict:
    body = json.loads(handler.rfile.read(int(handler.headers.get("Content-Length", "0"))) or b"{}")
    if not isinstance(body, dict):
        raise ValueError("the request body must be a JSON object")
    return body


def tidy_step(target) -> str:
    return " ".join(str(target).lower().split())[:STEP_MAX_CHARS]


def last_key(keys: str) -> str:
    return keys.rsplit("+", 1)[-1].lower()


def site_of(url: str) -> str:
    address = urllib.parse.urlparse(url)
    if address.scheme not in ("http", "https") or not address.hostname:
        return ""
    try:
        port = address.port
    except ValueError:
        return ""
    return f"{address.hostname}:{port}" if port else address.hostname


def page_may_show(page, script, *args) -> bool:
    try:
        return bool(page.evaluate(script, *args))
    except PlaywrightError:
        return True


def on_sign_in_page(url: str) -> bool:
    address = urllib.parse.urlparse(url)
    path = address.path.lower()
    return (address.hostname or "") in SIGN_IN_HOSTS or any(marker in path for marker in SIGN_IN_PATHS + LOGIN_URLS)


def may_hold_secrets(page) -> bool:
    return (page_may_show(page, VISIBLE_PASSWORD_JS) or page_may_show(page, CARD_FIELD_JS, f"{SECRET_FIELD_PATTERN}|{CARD_WORDS}|{CODE_WORDS}")
            or page_may_show(page, VISIBLE_CHALLENGE_JS, list(CHALLENGE_FRAMES)))


def cacheable_page(page) -> bool:
    url = page.url.lower()
    if not site_of(url) or on_sign_in_page(url) or any(marker in url for marker in NO_CACHE_URLS + CHALLENGE_URLS):
        return False
    if may_hold_secrets(page):
        return False
    try:
        return not looks_like_bot_check(page, url, page.title(), page.inner_text("body"))
    except PlaywrightError:
        return False


def valid_selector_entry(entry) -> dict | None:
    if not isinstance(entry, dict):
        return None
    selector, kind = entry.get("selector"), entry.get("kind")
    if not isinstance(selector, str) or not isinstance(kind, str):
        return None
    if not 0 < len(selector) <= SELECTOR_MAX_CHARS or not 0 < len(kind) <= KIND_MAX_CHARS:
        return None
    return {"selector": selector, "kind": kind}


def stable_selector(element) -> dict | None:
    try:
        if element.count() != 1:
            return None
        return valid_selector_entry(element.evaluate(STABLE_SELECTOR_JS, SECRET_FIELD_PATTERN))
    except PlaywrightError as error:
        print(f"could not describe an element for the selector cache: {first_line(error)}", flush=True)
        return None


def selector_key(site: str, step: str) -> str:
    return f"{site}\n{step}"


class SelectorCache:
    def __init__(self, path: str, limit: int = SELECTOR_CACHE_LIMIT):
        self.path = path
        self.limit = limit
        self.entries = None

    def load(self) -> dict:
        if self.entries is None:
            self.entries = self.read_file()
        return self.entries

    def read_file(self) -> dict:
        try:
            with open(self.path) as handle:
                rows = json.load(handle).get("entries", [])
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError) as error:
            print(f"selector cache unreadable, starting empty: {first_line(error)}", flush=True)
            return {}
        entries = {}
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, list) and len(row) == 2 and isinstance(row[0], str) and (entry := valid_selector_entry(row[1])):
                entries[row[0]] = entry
        return dict(list(entries.items())[-self.limit:])

    def get(self, site: str, step: str) -> dict | None:
        return self.load().get(selector_key(site, step))

    def remember(self, site: str, step: str, entry: dict):
        entries = self.load()
        key = selector_key(site, step)
        entries.pop(key, None)
        entries[key] = entry
        while len(entries) > self.limit:
            entries.pop(next(iter(entries)))
        self.save()

    def touch(self, site: str, step: str):
        entries = self.load()
        key = selector_key(site, step)
        if key in entries:
            entries[key] = entries.pop(key)
            self.save()

    def forget(self, site: str, step: str):
        if self.load().pop(selector_key(site, step), None) is not None:
            self.save()

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
            write_private(self.path, json.dumps({"entries": [[key, entry] for key, entry in self.entries.items()]}))
        except OSError as error:
            print(f"could not save the selector cache: {first_line(error)}", flush=True)


def chrome_listening() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/version", timeout=1):
            return True
    except OSError:
        return False


def start_chrome():
    """Starts the Google Chrome Arty uses, in its own session so it outlives this agent."""
    subprocess.Popen(
        [CHROME, f"--user-data-dir={PROFILE}", "--password-store=basic", "--no-first-run", "--start-maximized",
         f"--remote-debugging-port={DEBUG_PORT}", "--remote-debugging-address=127.0.0.1", "--hide-crash-restore-bubble",
         # A page restored from the back/forward cache can't be read by the agent ("back" would hang).
         "--disable-back-forward-cache"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.time() + CHROME_START_SECONDS
    while time.time() < deadline:
        if chrome_listening():
            return
        time.sleep(0.5)
    raise RuntimeError("Google Chrome didn't start")


def clock(seconds):
    minutes, seconds = divmod(int(seconds or 0), 60)
    return f"{minutes}:{seconds:02d}"


def describe_media(state):
    if state["ended"]:
        return "the video has ended"
    if state["paused"]:
        return f"paused at {clock(state['time'])} (pressing play didn't start it)"
    length = f" of {clock(state['duration'])}" if state["duration"] else ""
    return f"playing, at {clock(state['time'])}{length}" + (", but muted" if state["muted"] else "")


class Browser:
    """Arty's browser: Google Chrome on the desktop, the same as the "Sign in to websites" window, which this
    agent attaches to through Chrome's debugging port (localhost only) instead of launching it with an automation
    library's flags. Google signs out browsers that look automated, so this keeps the user's sign-ins; and the
    browser keeps running when the agent restarts (on a deploy), with its sessions still live."""

    def __init__(self):
        self.playwright = sync_playwright().start()
        self.browser = None
        self.context = None
        self.selectors = SelectorCache(SELECTOR_CACHE_FILE)
        self.pending_selector = None
        self.used_saved_selector = False
        self.crashed_tabs = set()
        self.own_hosts = frozenset()
        self.blocked_route = None
        self.answered = ("", 0)
        self.listed = {}
        self.told = {}
        self.listed_on = None
        self.told_focus = None
        self.is_told_what_is_meant = True
        self.own_look = None
        self.asking_words = []

    def page(self):
        if self.context is None or self.browser is None or not self.browser.is_connected() or not self.browser.contexts:
            self.attach()
        self.close_crashed_tabs()
        if not self.context.pages or self.context.pages[-1] in self.crashed_tabs:
            self.context.new_page()
        return self.context.pages[-1]

    def watch_for_crash(self, tab):
        tab.on("crash", self.remember_crash)

    def remember_crash(self, tab):
        self.crashed_tabs.add(tab)

    def close_crashed_tabs(self):
        for tab in [tab for tab in self.context.pages if tab in self.crashed_tabs]:
            print(f"the tab on {tab.url} crashed; closing it so the next page opens in a new tab", flush=True)
            try:
                tab.close()
            except PlaywrightError as error:
                print(f"could not close the crashed tab: {first_line(error)}", flush=True)
                continue
            self.crashed_tabs.discard(tab)

    def close_other_tabs(self, working):
        try:
            self.close_tabs_except(working)
        except PlaywrightError as error:
            print(f"could not tidy away the other tabs: {first_line(error)}", flush=True)

    def close_tabs_except(self, working):
        working_session = self.context.new_cdp_session(working)
        working_id = working_session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
        working_session.detach()
        session = self.browser.new_browser_cdp_session()
        try:
            for target in session.send("Target.getTargets")["targetInfos"]:
                if target["type"] == "page" and target["targetId"] != working_id:
                    self.close_target(session, target)
        finally:
            session.detach()
        self.crashed_tabs = {tab for tab in self.crashed_tabs if tab is working}

    @staticmethod
    def close_target(session, target):
        try:
            session.send("Target.closeTarget", {"targetId": target["targetId"]})
        except PlaywrightError as error:
            print(f"could not close the tab on {target['url']}: {first_line(error)}", flush=True)

    def attach(self):
        self.let_go_of_the_old_connection()
        if not chrome_listening():
            start_chrome()
        self.browser = self.playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{DEBUG_PORT}")
        self.context = self.browser.contexts[0]
        self.context.set_default_timeout(ACTION_TIMEOUT_MS)
        self.crashed_tabs = set()
        self.blocked_route = None
        for tab in self.context.pages:
            self.watch_for_crash(tab)
        self.context.on("page", self.watch_for_crash)
        self.block_own_apps()

    def let_go_of_the_old_connection(self):
        if self.browser is None:
            return
        try:
            self.browser.close()
        except PlaywrightError as error:
            print(f"could not let go of the old browser connection: {first_line(error)}", flush=True)
        self.browser = self.context = self.own_look = None

    def block_own_apps(self):
        pattern = own_app_requests(self.own_hosts)
        if self.context is None or pattern == self.blocked_route:
            return
        if self.blocked_route is not None:
            self.context.unroute(self.blocked_route, abort_request)
            self.blocked_route = None
        if pattern is not None:
            self.context.route(pattern, abort_request)
            self.blocked_route = pattern

    def refuse_own_app(self, url):
        if is_own_app_address(url, self.own_hosts):
            raise ValueError(OWN_APP_REFUSAL.format(host=host_of(url)))

    def leave_own_app(self, result):
        if not isinstance(result, dict) or not is_own_or_unclear_address(result.get("url"), self.own_hosts):
            return result
        try:
            self.page().goto("about:blank")
        except PlaywrightError as error:
            print(f"could not leave an own app page: {first_line(error)}", flush=True)
        raise ValueError(OWN_APP_REFUSAL.format(host=host_of(result["url"])))

    def close(self):
        """Lets go of the browser but leaves it running, so its signed-in sessions survive the agent restarting."""
        if self.browser is not None:
            try:
                self.browser.close()  # for an attached browser this only disconnects
            except PlaywrightError:
                pass
            self.browser = self.context = None
        self.playwright.stop()
        print("let go of the browser (still running, sessions kept)", flush=True)

    def apart(self, page):
        if self.own_look is None or self.own_look[0] is not page:
            self.own_look = (page, page.context.new_cdp_session(page))
        session = self.own_look[1]
        return page_sight.FrameApart(session, page_sight.own_world(session, session.send("Page.getFrameTree")["frameTree"]["frame"]["id"]))

    def by_its_number(self, target, is_typing=False):
        read = page_target.read(target)
        wanted = click_rules.same_name(read.text)
        named = [number for number, (name, kind) in self.told.items() if click_rules.same_name(name) == wanted and click_rules.is_field(kind) >= is_typing]
        return read.text if read.is_item or not named else named[0]

    def locate(self, page, target, done="clicked"):
        read = page_target.read(target)
        target = read.text
        if read.is_item:
            if self.listed_on is not None and not self.apart(page).evaluate(FIND_AGAIN_JS, target):
                raise ValueError(PAGE_HAS_CHANGED.format(done=done))
            return page.locator(f'[data-agent-id="{target}"]').first
        step = tidy_step(target)
        if not step or PERSONAL_STEP.search(step) or not cacheable_page(page):
            return self.search(page, target)
        site = site_of(page.url)
        saved = self.saved_element(page, site, step)
        if saved is not None:
            self.pending_selector = (site, step, None)
            self.used_saved_selector = True
            return saved
        found = self.search(page, target)
        self.pending_selector = (site, step, stable_selector(found))
        return found

    def click(self, page, found, target, approved_press):
        found.click(trial=True)
        self.refuse_another_name(page, found, target, "clicked", approved_press)
        found.click()

    def what_is_pressed(self, page, found, is_tied=False):
        page.evaluate(MARK_SCRIPTS_JS)
        found.evaluate(MARK_THE_PRESS_JS)
        there = self.apart(page).evaluate(WHAT_IS_PRESSED_JS, self.asking_words, is_tied)
        return {**there, "look": self.with_the_frames(page, there["look"])} if there and is_tied else there

    @staticmethod
    def with_the_frames(page, look):
        return look and {**look, "looked": click_rules.with_the_frames(look["looked"], [frame.url for frame in page.frames])}

    def look_at_the_focus(self, page):
        return self.with_the_frames(page, self.apart(page).evaluate(FOCUS_LOOKED_AT_JS, self.asking_words))

    @staticmethod
    def refuse_what_was_not_agreed(look, mark, done):
        if mark and (not look or click_rules.mark_of(look["looked"]) != mark):
            raise ValueError(NOT_WHAT_WAS_AGREED.format(done=done))

    def refuse_an_older_arty(self, approved_press, done, acts=False):
        press, mark = click_rules.press_and_mark(approved_press)
        if not mark and not self.is_told_what_is_meant and (press or acts):
            raise ValueError(ASKED_BY_AN_OLDER_ARTY.format(done=done))

    def is_what_was_listed(self, page, there):
        if there is None:
            return False
        if self.listed_on is None:
            return True
        is_told = not there["number"] or self.told.get(there["number"]) == (there["shown"], there["kind"])
        return there["hasList"] and page.url == self.listed_on and is_told

    def refuse_another_name(self, page, found, target, done, approved_press=""):
        read = page_target.read(target)
        target = read.text
        press, mark = click_rules.press_and_mark(approved_press)
        there = self.what_is_pressed(page, found, bool(mark))
        self.refuse_what_was_not_agreed((there or {}).get("look"), mark, done)
        is_judged = there is not None and (there["acts"] or self.listed_on is not None)
        if read.is_item and is_judged and self.listed.get(target) != there["shown"]:
            raise ValueError(ANOTHER_ITEM.format(done=done, target=target, name=there["shown"]))
        if not self.is_what_was_listed(page, there):
            raise ValueError(PAGE_HAS_CHANGED.format(done=done))
        if done == "typed" and not there["isField"]:
            raise ValueError(NOT_A_FIELD.format(name=there["shown"]))
        is_unlisted = self.listed_on is not None and not there["number"] and bool(self.told or there["acts"])
        is_inside_another = there["acts"] and read.is_item and self.listed_on is not None and there["number"] != target
        is_agreed = press == click_rules.ENTER_UNCLEAR and bool(mark)
        if is_unlisted and not read.is_item and not is_agreed or is_inside_another:
            raise ValueError(ANOTHER_ITEM.format(done=done, target=target, name=there["shown"]))
        self.refuse_an_older_arty(approved_press, done, acts=done == "uploaded" or there["acts"])
        if read.is_item or not there["acts"]:
            return
        if click_rules.same_name(target) != click_rules.same_name(there["name"]):
            how = "that full name" if there["name"] == there["shown"] else "its number, after reading the page again"
            raise ValueError(ANOTHER_NAME.format(done=done, target=target[:SHOWN_NAME_CHARS], name=there["shown"], how=how))

    def refuse_an_enter_in_a_field(self, field, approved_press):
        self.refuse_an_older_arty(approved_press, "typed")
        approved_press = click_rules.press_and_mark(approved_press)[0]
        name = field.evaluate(ENTER_IN_FIELD_JS, self.asking_words)
        if name and approved_press != urllib.parse.quote(name, safe=click_rules.LEFT_AS_THEY_ARE):
            raise ValueError(ENTER_ENDS.format(done="typed", name=name))
        if approved_press != click_rules.ENTER_UNCLEAR and field.evaluate(ENTER_UNCLEAR_JS, self.asking_words):
            raise ValueError(ENTER_IS_UNCLEAR.format(done="typed"))

    @staticmethod
    def type_text(page, field, text):
        if not NEW_LINE.search(text) or not field.evaluate(HAS_SEVERAL_LINES_JS):
            page.keyboard.type(text, delay=25)
            return
        for at, line in enumerate(NEW_LINE.split(text)):
            if at:
                page.keyboard.press(LINE_BREAK_KEYS)
            page.keyboard.type(line, delay=25)

    def refuse_an_enter_that_ends(self, page, keys, approved_press):
        self.refuse_an_older_arty(approved_press, "pressed", acts=not self.is_told_what_is_meant and self.hears_keys(page))
        approved_press, mark = click_rules.press_and_mark(approved_press)
        if mark:
            page.evaluate(MARK_SCRIPTS_JS)
            self.refuse_what_was_not_agreed(self.look_at_the_focus(page), mark, "pressed")
        if self.told_focus is not None and self.told_focus != [self.apart(page).evaluate(FOCUS_JS, self.asking_words)]:
            raise ValueError(PAGE_HAS_CHANGED.format(done="pressed"))
        is_space = last_key(keys) in SPACE_KEYS
        if not is_space and last_key(keys) not in ENTER_KEYS:
            return
        is_forced = bool(FORCING_KEYS.search(keys))
        for frame in page.frames:
            if name := frame.evaluate(ENTER_ON_PAGE_JS, [is_forced, is_space, self.asking_words]):
                raise ValueError(ENTER_ENDS.format(done="pressed", name=name))
            if approved_press != click_rules.ENTER_UNCLEAR and frame.evaluate(ENTER_ON_PAGE_UNCLEAR_JS, [is_forced, is_space, self.asking_words]):
                raise ValueError(ENTER_IS_UNCLEAR.format(done="pressed"))

    def saved_element(self, page, site, step):
        saved = self.selectors.get(site, step)
        if saved is None:
            return None
        try:
            found = page.locator(saved["selector"])
            if found.count() == 1 and found.first.evaluate(MATCHES_STEP_JS, [step, saved["kind"]]):
                return found.first
        except PlaywrightError as error:
            print(f"saved selector on {site} failed to check: {first_line(error)}", flush=True)
        print(f"saved selector on {site} no longer fits its step, searching again", flush=True)
        self.selectors.forget(site, step)
        return None

    def search(self, page, target):
        exact = page.get_by_role("button", name=target).or_(page.get_by_role("link", name=target)).or_(page.get_by_label(target)).or_(page.get_by_placeholder(target))
        if exact.count():
            return exact.first
        return page.get_by_text(target).first

    def snapshot(self, page, with_text=True):
        page.wait_for_load_state("domcontentloaded")
        page.evaluate(MARK_SCRIPTS_JS)
        items = self.apart(page).evaluate(LIST_ELEMENTS_JS, [ELEMENT_LIMIT, self.asking_words])
        self.listed = {item["number"]: item["name"] for item in items}
        self.told = {item["number"]: (item["name"], item["kind"]) for item in items}
        self.listed_on, self.told_focus = page.url, None
        elements = [self.listed_line(item["number"], item["kind"], item["name"]) for item in items]
        full_text = page.inner_text("body")
        title = page.title()
        result = {"title": title, "url": page.url, "text": full_text[:TEXT_LIMIT] if with_text else "", "elements": elements}
        address, status = self.answered
        if status and address == page.url:
            result["status"] = status
        reason = blocked_reason(page, title, full_text)
        if reason:
            result["blocked"] = reason
        return result

    def listed_line(self, number, kind, name):
        if click_rules.is_field(kind) or not click_rules.click_asks(name, kind, self.asking_words):
            return f'[{number}] {kind} "{name}"'
        return f"[{number}] {kind} ({'does not say what it does' if click_rules.is_unclear(kind) or not name else 'asks first'}) {name}".rstrip()

    def hears_keys(self, page):
        goes_to = self.apart(page).evaluate(WHERE_KEYS_GO_JS, self.asking_words)
        if goes_to:
            return goes_to != "field"
        session, listening = self.own_look[1], []
        for name in ("window", "document"):
            thing = session.send("Runtime.evaluate", {"expression": name})["result"]["objectId"]
            listening += session.send("DOMDebugger.getEventListeners", {"objectId": thing, "depth": -1, "pierce": True})["listeners"]
        nodes = {listener.get("backendNodeId") for listener in listening if listener["type"] in KEY_EVENTS}
        return any(node is None or session.send("DOM.describeNode", {"backendNodeId": node})["node"]["nodeName"] not in TEXT_FIELDS for node in nodes)

    def look_at_words(self, page, target):
        if page_target.read(target).is_item or self.by_its_number(target) != page_target.read(target).text:
            return {}
        try:
            if not self.search(page, page_target.read(target).text).count():
                return {}
            there = self.what_is_pressed(page, self.locate(page, target), is_tied=True)
        except PlaywrightError as error:
            print(f"could not look at what those words stand for: {first_line(error)}", flush=True)
            there = None
        finally:
            self.pending_selector, self.used_saved_selector = None, False
        return {AIMED: there and there["look"]}

    def names_now(self, page, target="", keys=""):
        names, kinds, seen = {}, {}, {}
        page.evaluate(MARK_SCRIPTS_JS)
        now = self.apart(page).evaluate(NAMES_NOW_JS, self.asking_words, self.by_its_number(target) if target else "")
        for number, name, kind, *look in now or []:
            if number in self.listed:
                names.setdefault(number, name)
                kinds.setdefault(number, kind)
                seen.update({number: self.with_the_frames(page, look[0])} if look else {})
        focus = self.apart(page).evaluate(FOCUS_JS, self.asking_words)
        self.told, self.told_focus = {number: (names[number], kinds[number]) for number in names}, [focus]
        self.listed_on = "" if now is None else page.url
        self.is_told_what_is_meant = bool(target or keys)
        if keys:
            seen[FOCUS] = self.look_at_the_focus(page)
        if target:
            seen.update(self.look_at_words(page, target))
        looks = {what: [click_rules.mark_of(look["looked"]), click_rules.shortened(look["around"])] for what, look in seen.items() if look}
        sends = {what: look["sent"] for what, look in seen.items() if look and look["sent"]}
        details = {what: look["detail"] for what, look in seen.items() if look and look.get("detail")}
        unseen = [what for what, look in seen.items() if not look]
        return {"url": page.url, "names": names, "kinds": kinds, "ties": click_rules.TIES, **({"unseen": unseen} if unseen else {}), **({"sends": sends} if sends else {}), **({"details": details} if details else {}), **({"moved": True} if now is None else {}), **({"focus": focus} if focus else {}),
                **({"looks": looks} if looks else {}), **({"hears_keys": self.hears_keys(page)} if keys else {})}

    def handle(self, action, args):
        self.pending_selector = None
        self.used_saved_selector = False
        self.asking_words = [str(word) for word in args.get("asking_words") or []]
        if action in OWN_APP_ACTIONS:
            return self.app_call(args) if action == "app_call" else self.app_upload(args)
        self.own_hosts = own_app_hosts()
        if action == GRADE_SITE:
            return self.grade_site(args)
        try:
            result = self.leave_own_app(self.act(action, args))
        except PlaywrightError:
            self.drop_saved_selector()
            raise
        self.keep_selector()
        if self.used_saved_selector and isinstance(result, dict):
            result["used_saved_selector"] = True
        return result

    def keep_selector(self):
        if self.pending_selector is None:
            return
        site, step, entry = self.pending_selector
        if self.used_saved_selector:
            self.selectors.touch(site, step)
        elif entry:
            self.selectors.remember(site, step, entry)

    def drop_saved_selector(self):
        if self.used_saved_selector and self.pending_selector is not None:
            self.selectors.forget(*self.pending_selector[:2])

    def act(self, action, args):
        if action == "upload" and (reason := private_upload_reason(os.path.expanduser(str(args.get("path", ""))))):
            raise ValueError(reason)
        page = self.page()
        self.block_own_apps()
        if action not in NAVIGATING_ACTIONS:
            self.refuse_own_app(page.url)
        if action in page_sight.ACTIONS:
            return self.by_sight(page, action, args)
        if action == "open":
            url = args["url"]
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            self.refuse_own_app(url)
            self.close_other_tabs(page)
            answer = page.goto(url, wait_until="domcontentloaded")
            self.answered = (page.url, answer.status if answer is not None else 0)
            page.wait_for_timeout(1500)
            accept_cookies(page)
            return self.snapshot(page)
        if action == "read":
            return self.snapshot(page)
        if action == LISTED:
            return self.names_now(page, args.get("target") or "", args.get("keys") or "")
        if action == "click":
            target = self.by_its_number(args["target"])
            self.click(page, self.locate(page, target), target, args.get("approved_press", ""))
            page.wait_for_timeout(1200)
            accept_cookies(page)
            return self.snapshot(page, with_text=False)
        if action == "type":
            target = self.by_its_number(args["target"], is_typing=True)
            field = self.locate(page, target, "typed")
            field.click(trial=True)
            self.refuse_another_name(page, field, target, "typed", args.get("approved_press", ""))
            sends = args.get("submit") or bool(NEW_LINE.search(str(args["text"]))) and not field.evaluate(HAS_SEVERAL_LINES_JS)
            if sends:
                self.refuse_an_enter_in_a_field(field, args.get("approved_press", ""))
            field.click()
            if args.get("replace", True):
                field.fill("") if field.evaluate("e => !e.isContentEditable") else page.keyboard.press("Control+A")
            self.type_text(page, field, str(args["text"]))
            if args.get("submit"):
                page.keyboard.press("Enter")
                page.wait_for_timeout(1500)
            return self.snapshot(page, with_text=False)
        if action == "press":
            self.refuse_an_enter_that_ends(page, str(args["keys"]), args.get("approved_press", ""))
            page.keyboard.press(args["keys"])
            page.wait_for_timeout(800)
            return self.snapshot(page, with_text=False)
        if action == "scroll":
            page.mouse.wheel(0, 700 if args.get("direction", "down") == "down" else -700)
            page.wait_for_timeout(600)
            return self.snapshot(page)
        if action == "download":
            return self.download(page, page_target.read(args["target"]).text, args.get("approved_press", ""))
        if action == "upload":
            path = os.path.expanduser(args["path"])
            if not os.path.isfile(path):
                raise ValueError(f"no such file: {path}")
            named = self.by_its_number(args["target"])
            target = self.locate(page, named, "uploaded")
            self.refuse_another_name(page, target, named, "uploaded", args.get("approved_press", ""))
            try:
                with page.expect_file_chooser(timeout=5000) as chooser:
                    target.click()
                chooser.value.set_files(path)
            except PlaywrightError:
                target.set_input_files(path)
            page.wait_for_timeout(1000)
            return self.snapshot(page, with_text=False)
        if action == "linkedin_posts":
            return self.linkedin_posts(page, args)
        if action == "play_media":
            return self.play_media(page)
        if action == "back":
            page.go_back(wait_until="domcontentloaded")
            return self.snapshot(page)
        raise ValueError(f"unknown action {action}")

    def by_sight(self, page, action, args):
        title = page.title()
        reason = blocked_reason(page, title, page.inner_text("body"))
        if reason:
            return {"title": title, "url": page.url, "blocked": reason}
        try:
            return self.what_sight_says(page, title, action, args)
        except page_sight.NeedsAPerson as needed:
            return {"title": title, "url": page.url, "blocked": str(needed)}

    def what_sight_says(self, page, title, action, args):
        if action == page_sight.LOOK:
            if self.is_in_the_structure(page, page_target.read(args["target"]).text):
                return {"title": title, "url": page.url, "in_structure": True}
            return page_sight.look(page)
        if action == page_sight.POINT:
            return {**page_sight.point(page, args), "asks_for_secrets": any(may_hold_secrets(frame) for frame in page_sight.frames_apart(page))}
        changed = page_sight.click(page, args)
        return {**self.page_after_a_click(page), "changed": changed}

    def is_in_the_structure(self, page, target):
        found = self.search(page, target)
        return bool(found.count()) and found.is_visible()

    def page_after_a_click(self, clicked):
        try:
            page = self.page()
            accept_cookies(page)
            return self.snapshot(page, with_text=False)
        except PlaywrightError as error:
            print(f"could not read the page after a click by sight: {type(error).__name__}", flush=True)
            return {"title": "", "url": clicked.url}

    def grade_site(self, args):
        address = web_host.page_address(args["url"])
        self.refuse_own_app(address.url)
        if is_on_this_machine(address.url):
            raise ValueError(ON_THIS_MACHINE)
        typed = args.get(HOME_ADDRESS)
        home = site_gate.site_of(web_host.page_address(typed)) if isinstance(typed, str) and typed else None
        places = site_gate.Places(OWN_APPS_FILE, home if home == site_gate.site_of(address) else None)
        with site_gate.Gate(places, site_gate.made_certificate()) as gate, site_window.GradingWindow(CHROME, gate, HEADED_ARGUMENTS) as window:
            report = self.site_report(window, address.url)
        return {"report": site_check.report_text(report), "pictures": report["pictures"]}

    def site_report(self, window, url):
        grading = self.playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{window.port}")
        context = grading.new_context(no_viewport=True, accept_downloads=False)
        try:
            context.add_init_script(site_measures.WITHOUT_CALLS)
            page = context.new_page()
            context.on("page", self.close_popup)
            own_hosts = self.own_hosts
            tab = site_check.Tab(context.new_cdp_session(page), page.wait_for_timeout, window.close, (PlaywrightError,), window.gate,
                                 lambda asked: is_own_or_unclear_address(asked, own_hosts), window.trouble)
            return site_check.SiteCheck(tab, url, is_bot_check=lambda: shows_a_bot_check(page)).grade()
        finally:
            self.close_grading_browser(grading)

    @staticmethod
    def close_popup(popup):
        try:
            popup.close()
        except PlaywrightError as error:
            print(f"could not close a window a graded page opened: {first_line(error)}", flush=True)

    @staticmethod
    def close_grading_browser(grading):
        try:
            grading.close()
        except PlaywrightError as error:
            print(f"could not close the grading window: {first_line(error)}", flush=True)

    def play_media(self, page):
        page.wait_for_load_state("domcontentloaded")
        state = None
        for _ in range(MEDIA_WAIT_TRIES):
            state = page.evaluate(MEDIA_STATE_JS)
            if state:
                break
            page.wait_for_timeout(MEDIA_WAIT_MS)
        result = self.snapshot(page, with_text=False)
        if not state:
            result["media"] = "no video or audio player on this page"
            return result
        if state["paused"]:
            page.mouse.click(state["x"], state["y"])
            page.wait_for_timeout(MEDIA_WAIT_MS)
            state = page.evaluate(MEDIA_STATE_JS) or state
        result["media"] = describe_media(state)
        return result

    def linkedin_posts(self, page, args):
        """Read a LinkedIn profile's posts at a human pace: expand "see more", scroll, de-duplicate."""
        profile = str(args.get("profile") or "me").strip().rstrip("/")
        if profile.startswith("http"):
            url = profile if "/recent-activity/" in profile else f"{profile}/recent-activity/shares/"
        else:
            url = f"https://www.linkedin.com/in/{profile.split('/')[-1]}/recent-activity/shares/"
        wanted = max(1, min(int(args.get("max", 20)), POSTS_MAX))
        self.refuse_own_app(url)
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(3500)
        snapshot = self.snapshot(page, with_text=False)
        if snapshot.get("blocked"):
            return snapshot
        posts, seen, unchanged = [], set(), 0
        for _ in range(POSTS_SCROLLS):
            for button in page.locator("button.feed-shared-inline-show-more-text__see-more-less-toggle").all()[:10]:
                try:
                    if "more" in (button.inner_text() or "").lower():
                        button.click(timeout=2000)
                except PlaywrightError:
                    pass
            before = len(posts)
            for post in page.evaluate(POSTS_JS):
                key = post["urn"] or post["text"][:80]
                if post["text"] and key not in seen:
                    seen.add(key)
                    post["text"] = re.sub(r"hashtag\s*#", "#", post["text"])
                    post["repost"] = "reposted this" in post.pop("header", "").lower()
                    posts.append(post)
            unchanged = unchanged + 1 if len(posts) == before else 0
            if len(posts) >= wanted or unchanged >= 3:
                break
            page.mouse.wheel(0, 1600)
            page.wait_for_timeout(random.randint(2500, 4500))
        return {"title": page.title(), "url": page.url, "posts": posts[:wanted]}

    def download(self, page, target, approved_press=""):
        """Saves a file into ~/Downloads: a URL, or a link on the page (by number or text). It's fetched with the
        browser's own cookies, so files behind a sign-in work; a plain Chrome would open a PDF link in its viewer
        rather than download it. Only a button that isn't a link waits for the browser's own download."""
        os.makedirs(DOWNLOADS, exist_ok=True)
        url = target if target.startswith(("http://", "https://")) else None
        if url is None:
            element = self.locate(page, target, "downloaded")
            if mark := click_rules.press_and_mark(approved_press)[1]:
                self.refuse_what_was_not_agreed((self.what_is_pressed(page, element, is_tied=True) or {}).get("look"), mark, "downloaded")
            href = element.get_attribute("href")
            if not href:
                self.refuse_another_name(page, element, target, "downloaded", approved_press)
                with page.expect_download(timeout=DOWNLOAD_WAIT_MS) as pending:
                    element.click()
                return self.save(page, pending.value.suggested_filename, pending.value.save_as)
            url = urllib.parse.urljoin(page.url, href)
        response, url = self.fetch_outside_own_apps(url)
        if not response.ok:
            raise ValueError(f"the download failed: {response.status} {response.status_text}")
        disposition = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', response.headers.get("content-disposition", ""))
        name = urllib.parse.unquote(disposition.group(1)) if disposition else urllib.parse.unquote(urllib.parse.urlparse(url).path.rsplit("/", 1)[-1])
        body = response.body()

        def write(path):
            with open(path, "wb") as out:
                out.write(body)
        return self.save(page, name, write)

    def fetch_outside_own_apps(self, url):
        for _ in range(MOST_DOWNLOAD_REDIRECTS + 1):
            self.refuse_own_app(url)
            response = self.context.request.get(url, timeout=DOWNLOAD_WAIT_MS, max_redirects=0)
            self.refuse_own_app(response.url)
            location = response.headers.get("location")
            if response.status not in REDIRECT_STATUSES or not location:
                return response, url
            url = urllib.parse.urljoin(url, location)
        raise ValueError("the download was sent on through too many other addresses")

    def save(self, page, suggested, write):
        name = os.path.basename(suggested or "") or "download"
        stem, ext = os.path.splitext(name)
        path, copy = os.path.join(DOWNLOADS, name), 1
        while os.path.exists(path):
            path, copy = os.path.join(DOWNLOADS, f"{stem} ({copy}){ext}"), copy + 1
        write(path)
        result = self.snapshot(page, with_text=False)
        result["saved"] = path
        return result

    @contextlib.contextmanager
    def own_app_tab(self, origin):
        if apps_sign_in_open():
            raise RuntimeError(APPS_SIGNING_IN)
        apps = self.playwright.chromium.launch_persistent_context(
            APPS_PROFILE, executable_path=CHROME, headless=True, chromium_sandbox=True, args=APPS_CHROME_ARGS)
        try:
            tab = apps.pages[0] if apps.pages else apps.new_page()
            tab.goto(origin + OWN_APP_LANDING, wait_until="domcontentloaded")
            yield tab if same_origin(tab.url, origin) else None
        finally:
            self.close_apps_browser(apps)

    @staticmethod
    def close_apps_browser(apps):
        try:
            apps.close()
        except PlaywrightError as error:
            print(f"could not close the own apps browser: {first_line(error)}", flush=True)

    @staticmethod
    def in_page(tab, method, path, json_body=None, data=None, if_match=""):
        encoded = base64.b64encode(data).decode() if data is not None else None
        return tab.evaluate(IN_PAGE_REQUEST_JS, [method, path, json_body, encoded, if_match, IN_PAGE_FETCH_MS])

    def app_call(self, args):
        app = str(args.get("app") or "")
        origin = own_app_origin(app)
        method, path = checked_call(app, args.get("method"), args.get("path"))
        with self.own_app_tab(origin) as tab:
            if tab is None:
                return signed_out(app, origin)
            answer = self.in_page(tab, method, path, args.get("json"), None, str(args.get("if_match") or ""))
        return app_answer(app, origin, answer)

    def app_upload(self, args):
        origin = own_app_origin(DRIVE)
        name = checked_file_name(args.get("name"))
        parent = int(args.get("parent_id") or 0)
        if parent < 0:
            raise ValueError("parent_id is a folder number, 0 for My Drive")
        data = upload_bytes(args)
        with self.own_app_tab(origin) as tab:
            if tab is None:
                return signed_out(DRIVE, origin)
            return self.upload_in_page(tab, origin, name, parent, data)

    def upload_in_page(self, tab, origin, name, parent, data):
        started = app_answer(DRIVE, origin, self.in_page(tab, "POST", "/api/uploads",
                                                          {"name": name, "size": len(data), "parentId": parent}))
        if started.get("signed_out") or started["status"] not in SUCCESS_STATUSES:
            return started
        upload = started["body"] if isinstance(started["body"], dict) else {}
        upload_id = str(upload.get("id") or "")
        if not UPLOAD_ID.match(upload_id):
            raise RuntimeError("the Drive app answered with an upload id Arty doesn't accept")
        step = chunk_size(upload.get("chunkBytes"))
        for offset in range(0, len(data), step):
            sent = app_answer(DRIVE, origin, self.in_page(tab, "PUT", f"/api/uploads/{upload_id}?offset={offset}",
                                                          data=data[offset:offset + step]))
            if sent.get("signed_out") or sent["status"] not in SUCCESS_STATUSES:
                self.in_page(tab, "DELETE", f"/api/uploads/{upload_id}")
                return sent
        return app_answer(DRIVE, origin, self.in_page(tab, "POST", f"/api/uploads/{upload_id}/finish"))


class GmailWindow:
    """Hands Gmail jobs to the extension in the Gmail window and waits for its answers. The extension asks for work
    (POST /job, held open a while) and posts back what the page showed (POST /result), on 127.0.0.1 only."""

    def __init__(self):
        self.jobs = queue.Queue()
        self.results = {}
        self.waiting = set()
        self.handed = set()
        self.answered = threading.Condition()
        self.last_asked = 0.0

    def ask(self, action, args):
        if action == "gmail_unread":
            action, args = "gmail_list", {**args, "query": GMAIL_UNREAD_QUERY}
        if action == "gmail_tabs":  # for checking the Gmail window: its tabs, without any mail
            action = "tabs"
        self.make_sure_open()
        job_id = secrets.token_hex(16)
        changing = action in GMAIL_CHANGING_ACTIONS
        job = {"id": job_id, "action": action, "args": args,
               "expires": time.time() + (GMAIL_SEND_SECONDS if changing else GMAIL_JOB_SECONDS)}
        with self.answered:
            self.waiting.add(job_id)
        self.jobs.put(job)
        if changing:
            return self.answer_once(job_id)
        with self.answered:
            # Half the time, then once more: a job handed to an extension that had just restarted is lost without
            # an error. Gmail jobs only read, so doing one twice is harmless.
            for _ in range(2):
                if self.answered.wait_for(lambda: job_id in self.results, GMAIL_JOB_SECONDS / 2):
                    return self.collect(job_id)
                self.jobs.put(job)
            self.collect(job_id)
            raise RuntimeError("the Gmail window on my desktop didn't answer in time")

    def answer_once(self, job_id):
        deadline = time.monotonic() + GMAIL_SEND_SECONDS
        with self.answered:
            if not self.answered.wait_for(lambda: job_id in self.handed, min(GMAIL_SEND_HAND_OUT_SECONDS,
                                                                                GMAIL_SEND_SECONDS)):
                self.collect(job_id)
                raise RuntimeError("the Gmail window on my desktop didn't pick up the email in time, so it was not "
                                   "sent; ask again once the Gmail window is open")
            if self.answered.wait_for(lambda: job_id in self.results, max(0.0, deadline - time.monotonic())):
                return self.collect(job_id)
            self.collect(job_id)
        raise RuntimeError("the Gmail window on my desktop didn't say whether the email went; look in Sent before "
                           "asking again")

    def collect(self, job_id):
        with self.answered:
            self.waiting.discard(job_id)
            self.handed.discard(job_id)
            return self.results.pop(job_id, None)

    def connected(self):
        return time.time() - self.last_asked < GMAIL_CONNECTED_SECONDS

    def make_sure_open(self):
        # The window may have been closed since the extension last asked for work: check it's running first.
        running = subprocess.run(["pgrep", "-f", f"[u]ser-data-dir={GMAIL_PROFILE}"], capture_output=True).returncode == 0
        if running and self.connected():
            return
        started = time.time()
        if not running:
            open_gmail_window()
        deadline = started + GMAIL_START_SECONDS
        while time.time() < deadline:
            if self.last_asked >= started:  # the extension in the window as it is now
                return
            time.sleep(0.5)
        raise RuntimeError("the Gmail window on my desktop isn't answering (its reader extension isn't running)")

    def next_job(self):
        """The next job that hasn't been given up on, or None after GMAIL_POLL_SECONDS."""
        self.last_asked = time.time()
        deadline = time.time() + GMAIL_POLL_SECONDS
        while (left := deadline - time.time()) > 0:
            try:
                job = self.jobs.get(timeout=left)
            except queue.Empty:
                return None
            if job["expires"] > time.time() and self.hand_out(job["id"]):
                return job
        return None

    def hand_out(self, job_id) -> bool:
        with self.answered:
            if job_id not in self.waiting:
                return False
            self.handed.add(job_id)
            self.answered.notify_all()
            return True

    def put_back(self, job):
        """A job whose hand-over failed (the extension restarted mid-request): the next request gets it."""
        if job["action"] in GMAIL_CHANGING_ACTIONS:
            print("a send job's hand-over failed; it is not handed out again, so nothing is sent twice", flush=True)
            return
        self.jobs.put(job)

    def answer(self, job_id, result) -> bool:
        with self.answered:
            if job_id not in self.waiting or job_id in self.results:
                return False
            self.results[job_id] = result
            self.answered.notify_all()
        self.last_asked = time.time()
        return True


def private_upload_reason(path: str) -> str | None:
    real = os.path.realpath(path)
    for folder in PRIVATE_FOLDERS:
        root = os.path.realpath(folder)
        if real == root or real.startswith(root + os.sep):
            return f"{path} is in a private folder ({folder}), so it can't be uploaded"
    return None


def is_app_origin(origin: str) -> bool:
    parts = urllib.parse.urlsplit(origin)
    if parts.path or parts.query or parts.fragment or parts.username or parts.password or not parts.hostname:
        return False
    try:
        parts.port
    except ValueError:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOST_NAMES)


def listed_own_apps(path: str | None = None) -> dict:
    try:
        with open(path or OWN_APPS_FILE) as handle:
            listed = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f"the list of own app addresses can't be read: {first_line(error)}") from None
    return listed if isinstance(listed, dict) else {}


def host_of(url) -> str:
    try:
        return web_host.host_of(url)
    except web_host.UnclearAddress:
        return ""


def own_app_hosts(path: str | None = None) -> frozenset:
    try:
        return frozenset(host for host in map(web_host.host_of, listed_own_apps(path).values()) if host)
    except web_host.UnclearAddress as error:
        raise ValueError(f"the list of own app addresses can't be read: {error}") from None


def is_own_app_address(url, hosts) -> bool:
    return web_host.is_own_app_address(url, hosts)


def is_own_or_unclear_address(url, hosts) -> bool:
    try:
        return is_own_app_address(url, hosts)
    except web_host.UnclearAddress:
        return True


def is_on_this_machine(url) -> bool:
    host = web_host.host_of(url)
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def shows_a_bot_check(page) -> bool:
    try:
        return looks_like_bot_check(page, page.url.lower(), page.title(), page.inner_text("body"))
    except PlaywrightError:
        return False


def own_app_requests(hosts):
    plain = sorted(host for host in hosts if PLAIN_HOST.fullmatch(host))
    if not plain:
        return None
    names = "|".join(host.replace(".", r"\.") for host in plain)
    return re.compile(rf"^[a-z][a-z0-9+.-]*://(?:[^/?#@]*@)?(?:[^/?#@:]*\.)?(?:{names})\.?(?::\d+)?(?:[/?#]|$)",
                      re.IGNORECASE)


def abort_request(route):
    route.abort("blockedbyclient")


def apps_sign_in_open(flag: str | None = None) -> bool:
    try:
        with open(flag or APPS_SIGNING_IN_FILE) as handle:
            pid = int(handle.read().strip())
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def own_app_origin(app, path: str | None = None) -> str:
    if app not in OWN_APP_NAMES:
        raise ValueError(f"there's no own app called {app!r}")
    origin = str(listed_own_apps(path).get(app) or "").strip().rstrip("/")
    if not origin:
        raise ValueError(f"no address is set for the {app} app on this desktop ({app.upper()}_ADDRESS in hosts.env, then deploy)")
    if not is_app_origin(origin):
        raise ValueError(f"the {app} app's address must be https://<host> with nothing after the host")
    return origin


def same_origin(url: str, origin: str) -> bool:
    found, wanted = urllib.parse.urlsplit(url or ""), urllib.parse.urlsplit(origin)
    try:
        return (found.scheme, found.hostname, found.port) == (wanted.scheme, wanted.hostname, wanted.port)
    except ValueError:
        return False


def is_plain_segment(part: str) -> bool:
    if BROKEN_ESCAPE.search(part):
        return False
    decoded = urllib.parse.unquote(part, errors="strict")
    return decoded not in (".", "..") and not any(character in SEGMENT_BREAKERS or not character.isprintable()
                                                  for character in decoded)


def climbs_out(path: str) -> bool:
    try:
        return not all(is_plain_segment(part) for part in path.split("?", 1)[0].split("/"))
    except UnicodeDecodeError:
        return True


def checked_call(app: str, method, path) -> tuple[str, str]:
    method, path = str(method or "").upper(), str(path or "")
    allowed = OWN_APP_CALLS.get(app, ())
    if climbs_out(path) or not any(method == verb and re.fullmatch(pattern, path) for verb, pattern in allowed):
        raise ValueError(f"{method} {path[:120]} isn't a call Arty makes to the {app} app")
    return method, path


def checked_file_name(raw) -> str:
    name = str(raw or "").strip()
    if not name or len(name) > MOST_FILE_NAME_CHARS or "/" in name or "\\" in name or not name.isprintable():
        raise ValueError("give the file a plain name (no folders), up to 255 characters")
    return name


def upload_bytes(args: dict) -> bytes:
    path, encoded = str(args.get("path") or ""), args.get("data_base64")
    if bool(path) == (encoded is not None):
        raise ValueError("give either a file on this computer (path) or the file's bytes (data_base64)")
    if encoded is not None:
        data = base64.b64decode(str(encoded), validate=True)
    else:
        data = read_upload_file(os.path.expanduser(path))
    if len(data) > MOST_UPLOAD_BYTES:
        raise ValueError(f"files Arty saves to Drive are at most {MOST_UPLOAD_BYTES // (1024 * 1024)} MB")
    return data


def read_upload_file(path: str) -> bytes:
    reason = private_upload_reason(path)
    if reason:
        raise ValueError(reason)
    if not os.path.isfile(path):
        raise ValueError(f"no such file: {path}")
    if os.path.getsize(path) > MOST_UPLOAD_BYTES:
        raise ValueError(f"files Arty saves to Drive are at most {MOST_UPLOAD_BYTES // (1024 * 1024)} MB")
    with open(path, "rb") as handle:
        return handle.read()


def chunk_size(offered) -> int:
    try:
        wanted = int(offered)
    except (TypeError, ValueError):
        wanted = UPLOAD_CHUNK_BYTES
    return max(SMALLEST_UPLOAD_CHUNK_BYTES, min(wanted, UPLOAD_CHUNK_BYTES))


def signed_out(app: str, origin: str) -> dict:
    return {"app": app, "origin": origin, "signed_out": True}


def app_answer(app: str, origin: str, answer) -> dict:
    if not isinstance(answer, dict) or answer.get("signedOut"):
        return signed_out(app, origin)
    if "failed" in answer:
        raise RuntimeError(f"the {app} app didn't answer the browser ({str(answer['failed'])[:200]}); "
                           "look in the app before trying again")
    text = str(answer.get("text") or "")[:MOST_ANSWER_CHARS]
    try:
        body = json.loads(text) if text else None
    except ValueError:
        body = {"error": text[:300]}
    return {"app": app, "origin": origin, "status": int(answer.get("status") or 0), "body": body,
            "time_zone": str(answer.get("timeZone") or ""), "shares_enabled": answer.get("sharesEnabled") is True}


def open_gmail_window(url="https://mail.google.com/mail/u/0/"):
    """The Gmail window: an ordinary Google Chrome (no debugging port) on its own profile, with the reader extension.
    Opened by the same script as the desktop's "Sign in to Google (Gmail)" icon, which holds its settings."""
    subprocess.Popen([GMAIL_LAUNCHER, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


class GmailHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        refused = refusal(self.headers, GMAIL_PORT, AGENT_TOKEN, extension_origin_allowed=True)
        if refused:
            self.reply(refused[0], {"error": refused[1]})
            return
        if self.path == "/job":
            job = gmail.next_job()
            if job is None:
                self.send_response(204)
                self.end_headers()
                return
            try:
                self.reply(200, {key: job[key] for key in ("id", "action", "args")})
            except (BrokenPipeError, ConnectionResetError):
                gmail.put_back(job)
            return
        if self.path == "/result":
            try:
                body = read_json_object(self)
                accepted = gmail.answer(str(body["id"]), body.get("result") or {})
            except (KeyError, TypeError, ValueError) as error:
                self.reply(400, {"error": str(error)})
                return
            if not accepted:
                self.reply(404, {"error": "no job is waiting with that id"})
                return
            self.reply(200, {"ok": True})
            return
        self.reply(404, {"error": "unknown path"})

    def reply(self, status, result):
        data = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


browser = Browser()
gmail = GmailWindow()
AGENT_TOKEN = ""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        refused = refusal(self.headers, PORT, AGENT_TOKEN)
        if refused:
            self.reply(refused[0], {"error": refused[1]})
            return
        try:
            body = read_json_object(self)
            action = self.path.strip("/")
            if action in GMAIL_ACTIONS:  # never through the main browser: see GmailWindow
                result = gmail.ask(action, body)
                self.reply(200, result)
                return
            try:
                result = browser.handle(action, body)
            except PlaywrightError as error:
                if "has been closed" not in str(error) or action in OWN_APP_ACTIONS:
                    raise
                # The window was closed under us (e.g. by the "Sign in to websites" shortcut): reopen once.
                browser.context = None
                result = browser.handle(action, body)
            status = 200
        except (PlaywrightError, KeyError, ValueError, RuntimeError, TypeError, AttributeError) as error:
            result, status = {"error": first_line(error)}, 400
        except OSError as error:
            result, status = {"error": f"the desktop couldn't do that: {first_line(error)}"}, 500
        self.reply(status, result)

    reply = GmailHandler.reply


def first_line(error: Exception) -> str:
    lines = str(error).splitlines()
    return (lines[0] if lines else type(error).__name__)[:400]


def stop(_signal, _frame):
    raise SystemExit(0)


if __name__ == "__main__":
    # Deploys and the sign-in shortcut stop the agent with SIGTERM: close the browser cleanly first.
    signal.signal(signal.SIGTERM, stop)
    AGENT_TOKEN = load_or_make_token()
    share_token(AGENT_TOKEN)
    gmail_server = ThreadingHTTPServer(("127.0.0.1", GMAIL_PORT), GmailHandler)
    gmail_server.daemon_threads = True
    threading.Thread(target=gmail_server.serve_forever, daemon=True).start()
    try:
        HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    finally:
        browser.close()
