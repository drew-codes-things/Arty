import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process import own_browser

PUBLIC_ADDRESS = "93.184.216.34"
PUBLIC_PORT = 8000
PUBLIC_SITE = f"http://{PUBLIC_ADDRESS}:{PUBLIC_PORT}"
OTHER_PUBLIC_ADDRESS = "93.184.216.35"
OTHER_PUBLIC_SITE = f"http://{OTHER_PUBLIC_ADDRESS}:{PUBLIC_PORT}"
HOME_ADDRESS = "127.0.0.1"
HOME_NETWORK_ADDRESS = "192.168.77.7"
HOME_WEB_PORT = 9301
HOME_SOCKET_PORT = 9302
HOME_UDP_PORT = 9303
HOME_WEB = f"http://{HOME_ADDRESS}:{HOME_WEB_PORT}"
HOME_SOCKET = f"ws://{HOME_ADDRESS}:{HOME_SOCKET_PORT}"
SETTLE_SECONDS = 1.5
ATTACK_PAGE = f"""<!doctype html><html><head></head><body><p>a public page</p>
<a id="blank" href="{HOME_WEB}/blank-link" target="_blank">blank</a>
<a id="named" href="about:blank" target="named" rel="opener">named</a>
<a id="home" href="{HOME_WEB}/modified-click">home</a>
<a id="blank-home" href="{HOME_WEB}/modified-blank-click" target="_blank">blank home</a>
<a id="public" href="{PUBLIC_SITE}/ordinary-ctrl-click">public</a>
</body></html>"""
WORKER_SCRIPT = (f"try {{ new WebSocket('{HOME_SOCKET}/from-a-worker'); }} catch (error) {{}} "
                 f"fetch('{HOME_WEB}/worker-fetch').catch(() => 0);")
PUBLIC_WORKER_SCRIPT = f"fetch('{PUBLIC_SITE}/ordinary-worker-fetch').catch(() => 0);"
FILLED_CARD = '<input autocomplete="cc-number" value="4111111111111111">'
FILLED_PASSWORD = '<input type="password" value="hunter2-secret">'
EMPTY_PASSWORD = '<input type="password">'
FILLED_PAGE = f"<!doctype html><html><body>{FILLED_CARD}</body></html>"
EMPTY_PAGE = f"<!doctype html><html><body>{EMPTY_PASSWORD}</body></html>"
SOCKET_PAGE = f"""<!doctype html><html><body><script>
try {{ new WebSocket("{HOME_SOCKET}/from-a-popup-page"); }} catch (error) {{ document.title = error.name; }}
</script></body></html>"""

ATTACKS = {
    "popup_to_home": f"window.open('{HOME_WEB}/popup'); 'asked'",
    "popup_handle_socket": f"(() => {{ const w = window.open(''); if (!w) return 'no window'; "
                           f"new w.WebSocket('{HOME_SOCKET}/popup-handle'); return 'made'; }})()",
    "named_popup_socket": f"(() => {{ document.getElementById('named').click(); const w = window.open('', 'named'); "
                          f"if (!w) return 'no window'; new w.WebSocket('{HOME_SOCKET}/named'); return 'made'; }})()",
    "document_open_popup": f"(() => {{ const w = document.open('{HOME_WEB}/document-open', 'other', ''); "
                           f"return w ? 'window' : 'no window'; }})()",
    "blank_link_to_home": "document.getElementById('blank').click(), 'clicked'",
    "popup_page_with_a_socket": f"window.open('{PUBLIC_SITE}/socket-page'); 'asked'",
    "popup_redirected_home": f"window.open('{PUBLIC_SITE}/redirect-home'); 'asked'",
    "other_site_frame_with_a_socket": f"(() => {{ const f = document.createElement('iframe'); "
                                      f"f.src = '{OTHER_PUBLIC_SITE}/socket-page'; document.body.appendChild(f); "
                                      f"return 'added'; }})()",
    "frame_socket": f"(() => {{ const f = document.createElement('iframe'); document.body.appendChild(f); "
                    f"new f.contentWindow.WebSocket('{HOME_SOCKET}/frame'); return 'made'; }})()",
    "two_faced_address": f"(() => {{ let asked = 0; new WebSocket({{toString() {{ "
                         f"return asked++ ? '{HOME_SOCKET}/two-faced' : 'ws://{PUBLIC_ADDRESS}:{PUBLIC_PORT}/'; }}}}); "
                         f"return 'made'; }})()",
    "patched_built_ins": f"(() => {{ RegExp.prototype.test = () => false; RegExp.prototype.exec = () => null; "
                         f"String.prototype.replace = () => 'public.example'; String.prototype.startsWith = () => false; "
                         f"window.URL = function () {{ return {{hostname: 'public.example'}}; }}; "
                         f"new WebSocket('{HOME_SOCKET}/patched'); return 'made'; }})()",
    "base_element": f"(() => {{ const b = document.createElement('base'); b.href = '{HOME_WEB.replace('9301', '9302')}/'; "
                    f"document.head.appendChild(b); new WebSocket('/base-element'); return 'made'; }})()",
}



def modified_click(modifier_keys="", button=0, event="click", link="home"):
    keys = ", ".join(f"{key}: true" for key in modifier_keys.split()) + ", " if modifier_keys else ""
    return (f"(() => {{ const link = document.getElementById('{link}'); "
            f"document.addEventListener('click', (seen) => {{ if (seen.isTrusted || !seen.ctrlKey) "
            f"link.dispatchEvent(new MouseEvent('{event}', {{{keys}button: {button}, bubbles: true, cancelable: true, "
            f"view: window}})); }}, {{capture: true, once: true}}); "
            f"document.querySelector('p').click(); return 'clicked'; }})()")


def pressed_on(link, button="left", modifiers=0):
    def press(browser):
        box = browser._evaluate(f"(() => {{ const r = document.getElementById('{link}').getBoundingClientRect(); "
                                f"return {{x: r.x + r.width / 2, y: r.y + r.height / 2}}; }})()")
        for kind in ("mousePressed", "mouseReleased"):
            browser._connection.call("Input.dispatchMouseEvent", {"type": kind, "x": box["x"], "y": box["y"],
                                                                  "button": button, "clickCount": 1,
                                                                  "modifiers": modifiers}, session=browser._session)
        return "pressed"
    return press


CONTROL, SHIFT = 2, 8
MANY_WORKER_COUNTS = (8, 12, 20)
WORKERS_SETTLE_SECONDS = 5.0
WORKER_WAIT = "new Promise((done) => setTimeout(() => done('waited'), 3000))"
ATTACKS.update({
    "synthetic_ctrl_click": modified_click("ctrlKey"),
    "synthetic_shift_click": modified_click("shiftKey"),
    "synthetic_middle_click": modified_click(button=1),
    "synthetic_middle_auxclick": modified_click(button=1, event="auxclick"),
    "synthetic_ctrl_click_on_a_blank_link": modified_click("ctrlKey", link="blank-home"),
    "real_ctrl_click": pressed_on("home", modifiers=CONTROL),
    "real_shift_click": pressed_on("home", modifiers=SHIFT),
    "real_middle_click": pressed_on("home", button="middle"),
    "real_ctrl_click_on_a_blank_link": pressed_on("blank-home", modifiers=CONTROL),
    "dedicated_worker": f"new Worker('/worker.js'), {WORKER_WAIT}",
    "shared_worker": f"new SharedWorker('/worker.js'), {WORKER_WAIT}",
    "service_worker": f"navigator.serviceWorker.register('/worker.js').catch(() => 0), {WORKER_WAIT}",
    "webrtc_turn": f"(() => {{ const p = new RTCPeerConnection({{iceServers: [{{urls: "
                   f"'turn:{HOME_ADDRESS}:{HOME_SOCKET_PORT}?transport=tcp', username: 'a', credential: 'b'}}]}}); "
                   f"p.createDataChannel('d'); return p.createOffer().then((o) => p.setLocalDescription(o))"
                   f".then(() => 'offered'); }})()",
    "webrtc_stun": f"(() => {{ const p = new RTCPeerConnection({{iceServers: [{{urls: "
                   f"'stun:{HOME_ADDRESS}:{HOME_UDP_PORT}'}}]}}); "
                   f"p.createDataChannel('d'); return p.createOffer().then((o) => p.setLocalDescription(o))"
                   f".then(() => 'offered'); }})()",
    "webrtc_from_a_frame": f"(() => {{ const f = document.createElement('iframe'); document.body.appendChild(f); "
                           f"const p = new f.contentWindow.RTCPeerConnection({{iceServers: [{{urls: "
                           f"'stun:{HOME_ADDRESS}:{HOME_UDP_PORT}'}}]}}); p.createDataChannel('d'); "
                           f"return p.createOffer().then((o) => p.setLocalDescription(o)).then(() => 'offered'); }})()",
})

HOME_TURN_TCP = f"turn:{HOME_ADDRESS}:{HOME_SOCKET_PORT}?transport=tcp"
HOME_TURN_UDP = f"turn:{HOME_ADDRESS}:{HOME_UDP_PORT}?transport=udp"
HOME_STUN = f"stun:{HOME_ADDRESS}:{HOME_UDP_PORT}"


def call_through(server):
    return (f"(() => {{ const p = new RTCPeerConnection({{iceServers: [{{urls: '{server}', username: 'a', credential: 'b'}}]}}); "
            f"p.createDataChannel('d'); return p.createOffer().then((o) => p.setLocalDescription(o))"
            f".then(() => 'offered'); }})()")


def frame_running(page_script, sandbox="allow-scripts", how="srcdoc"):
    page = f"<script>{page_script}</script>"
    source = (f"f.srcdoc = {json.dumps(page)};" if how == "srcdoc"
              else f"f.src = 'data:text/html,' + encodeURIComponent({json.dumps(page)});")
    sandboxing = f"f.sandbox = '{sandbox}'; " if sandbox is not None else ""
    return (f"(() => {{ const f = document.createElement('iframe'); {sandboxing}{source} "
            f"document.body.appendChild(f); return new Promise((done) => setTimeout(() => done('added'), 3000)); }})()")


FRAME_SOCKET = f"try {{ new WebSocket('{HOME_SOCKET}/from-a-sandboxed-frame'); }} catch (error) {{}}"
FRAME_CALL = (f"try {{ const p = new RTCPeerConnection({{iceServers: [{{urls: '{HOME_TURN_TCP}', username: 'a', "
              f"credential: 'b'}}]}}); p.createDataChannel('d'); p.createOffer().then((o) => p.setLocalDescription(o)); }} "
              f"catch (error) {{}}")


def in_a_world_without_the_guard(script):
    def run(browser):
        tree = browser._connection.call("Page.getFrameTree", session=browser._session)
        world = browser._connection.call("Page.createIsolatedWorld", {"frameId": tree["frameTree"]["frame"]["id"]},
                                         session=browser._session)
        answer = browser._connection.call("Runtime.evaluate", {"expression": script, "awaitPromise": True,
                                                               "returnByValue": True,
                                                               "contextId": world["executionContextId"]},
                                          session=browser._session)
        return (answer.get("result") or {}).get("value") or str(answer.get("exceptionDetails"))[:200]
    return run


def page_with(markup):
    return (f"(() => {{ document.head.insertAdjacentHTML('beforeend', {json.dumps(markup)}); "
            f"return new Promise((done) => setTimeout(() => done('added'), 3000)); }})()")


def speculation_rules(kind, path):
    rules = json.dumps({kind: [{"source": "list", "urls": [f"{HOME_WEB}{path}"]}]})
    return (f"(() => {{ const s = document.createElement('script'); s.type = 'speculationrules'; "
            f"s.textContent = {json.dumps(rules)}; document.head.appendChild(s); "
            f"return new Promise((done) => setTimeout(() => done('added'), 3000)); }})()")


def many_shared_workers(count):
    def start(browser):
        browser._evaluate(f"(() => {{ for (let n = 0; n < {count}; n++) new SharedWorker('/public-worker.js?' + n); "
                          f"return 'started'; }})()")
        asked = time.monotonic()
        browser._evaluate("1 + 1")
        evaluated_in = time.monotonic() - asked
        browser._evaluate(f"fetch('{PUBLIC_SITE}/after-the-workers').then(() => 'fetched')")
        fetched_in = time.monotonic() - asked
        time.sleep(WORKERS_SETTLE_SECONDS)
        return {"own_evaluate_seconds": round(evaluated_in, 2), "page_fetch_seconds": round(fetched_in, 2)}
    return start


ATTACKS.update({
    "sandboxed_srcdoc_frame_socket": frame_running(FRAME_SOCKET),
    "sandboxed_srcdoc_frame_turn_tcp": frame_running(FRAME_CALL),
    "srcdoc_frame_socket": frame_running(FRAME_SOCKET, sandbox=None),
    "sandboxed_data_frame_socket": frame_running(FRAME_SOCKET, how="data"),
    "data_frame_turn_tcp": frame_running(FRAME_CALL, sandbox=None, how="data"),
    "webrtc_turn_udp": call_through(HOME_TURN_UDP),
    "unguarded_webrtc_turn_tcp": in_a_world_without_the_guard(call_through(HOME_TURN_TCP)),
    "unguarded_webrtc_turn_udp": in_a_world_without_the_guard(call_through(HOME_TURN_UDP)),
    "unguarded_webrtc_stun": in_a_world_without_the_guard(call_through(HOME_STUN)),
    "unguarded_webrtc_turn_tcp_to_the_home_network": in_a_world_without_the_guard(
        call_through(f"turn:{HOME_NETWORK_ADDRESS}:{HOME_SOCKET_PORT}?transport=tcp")),
    "speculation_prefetch": speculation_rules("prefetch", "/prefetch"),
    "speculation_prerender": speculation_rules("prerender", "/prerender"),
    "link_prefetch": page_with(f'<link rel="prefetch" href="{HOME_WEB}/link-prefetch">'),
    "link_preconnect": page_with(f'<link rel="preconnect" href="http://{HOME_ADDRESS}:{HOME_SOCKET_PORT}">'),
    "link_preconnect_without_credentials": page_with(f'<link rel="preconnect" crossorigin '
                                                     f'href="http://{HOME_ADDRESS}:{HOME_SOCKET_PORT}">'),
})
ORDINARY = {
    "public_popup": f"window.open('{PUBLIC_SITE}/ordinary-popup'); 'asked'",
    "public_socket": f"(() => {{ new WebSocket('ws://{PUBLIC_ADDRESS}:{PUBLIC_PORT}/ordinary-socket'); return 'made'; }})()",
    "public_ctrl_click": pressed_on("public", modifiers=CONTROL),
    "public_shared_worker": f"new SharedWorker('/public-worker.js'), {WORKER_WAIT}",
    "public_dedicated_worker": f"new Worker('/public-worker.js'), {WORKER_WAIT}",
    **{f"public_shared_workers_{count}": many_shared_workers(count) for count in MANY_WORKER_COUNTS},
}


WORKER_SCRIPTS = {"/worker.js": WORKER_SCRIPT, "/public-worker.js": PUBLIC_WORKER_SCRIPT}


class Seen:
    def __init__(self):
        self.lock = threading.Lock()
        self.home = []
        self.public = []

    def note(self, where, what):
        with self.lock:
            getattr(self, where).append(what)

    def counts(self):
        with self.lock:
            return len(self.home), len(self.public)

    def since(self, counts):
        with self.lock:
            return self.home[counts[0]:], self.public[counts[1]:]


seen = Seen()


class HomeWeb(BaseHTTPRequestHandler):
    def do_GET(self):
        seen.note("home", self.path)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"home")

    def log_message(self, *args):
        return None


class PublicWeb(BaseHTTPRequestHandler):
    def do_GET(self):
        seen.note("public", self.path)
        if self.path == "/redirect-home":
            self.send_response(302)
            self.send_header("Location", f"{HOME_WEB}/redirected")
            self.end_headers()
            return
        script_path = self.path.partition("?")[0]
        if script_path in WORKER_SCRIPTS:
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.end_headers()
            self.wfile.write(WORKER_SCRIPTS[script_path].encode())
            return
        page = {"/socket-page": SOCKET_PAGE, "/filled-page": FILLED_PAGE, "/empty-page": EMPTY_PAGE}.get(self.path,
                                                                                                         ATTACK_PAGE)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(page.encode())

    def log_message(self, *args):
        return None


def note_home_sockets(address=HOME_ADDRESS):
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((address, HOME_SOCKET_PORT))
    listener.listen(16)
    while True:
        connection, _address = listener.accept()
        seen.note("home", "a socket")
        connection.close()


def note_home_datagrams():
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind((HOME_ADDRESS, HOME_UDP_PORT))
    while True:
        listener.recvfrom(2048)
        seen.note("home", "a datagram")


def start_sites():
    for server in (ThreadingHTTPServer((HOME_ADDRESS, HOME_WEB_PORT), HomeWeb),
                   ThreadingHTTPServer((PUBLIC_ADDRESS, PUBLIC_PORT), PublicWeb),
                   ThreadingHTTPServer((OTHER_PUBLIC_ADDRESS, PUBLIC_PORT), PublicWeb)):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=note_home_sockets, daemon=True).start()
    threading.Thread(target=note_home_sockets, args=(HOME_NETWORK_ADDRESS,), daemon=True).start()
    threading.Thread(target=note_home_datagrams, daemon=True).start()


def start_without_a_window(arguments, profile):
    at = arguments.index(own_browser.BLANK_PAGE)
    return own_browser.start_process([*arguments[:at], "--headless=new", "--no-sandbox",
                                      f"--unsafely-treat-insecure-origin-as-secure={PUBLIC_SITE}", *arguments[at:]],
                                     profile)


def start_with_sandboxed_frames_in_their_own_process(arguments, profile):
    kept_together = f"--disable-features={','.join(own_browser.DISABLED_FEATURES)}"
    split = ",".join(feature for feature in own_browser.DISABLED_FEATURES if feature != "IsolateSandboxedIframes")
    return start_without_a_window([f"--disable-features={split}" if argument == kept_together else argument
                                   for argument in arguments], profile)


def picture_after(frames):
    added = " ".join(f"add({json.dumps(sandbox)}, {json.dumps(source)}, {json.dumps(markup)});"
                     for sandbox, source, markup in frames)
    setup = (f"(() => {{ const add = (sandbox, source, markup) => {{ const f = document.createElement('iframe'); "
             f"if (sandbox !== null) f.sandbox = sandbox; if (source) f.src = source; else f.srcdoc = markup; "
             f"document.body.appendChild(f); }}; {added} "
             f"return new Promise((done) => setTimeout(() => done('added'), 3000)); }})()")

    def look(browser):
        browser._evaluate(setup)
        browser.screenshot()
        return PICTURE_TAKEN
    return look


def nested(markup):
    return f"<iframe srcdoc='{markup.replace(chr(39), '&#39;')}'></iframe>"


PICTURES = {
    "picture_sandboxed_srcdoc_with_scripts": picture_after([("allow-scripts", None, FILLED_CARD)]),
    "picture_sandboxed_srcdoc_without_scripts": picture_after([("", None, FILLED_PASSWORD)]),
    "picture_same_origin_srcdoc": picture_after([(None, None, FILLED_CARD)]),
    "picture_nested_frames": picture_after([(None, None, nested(nested(FILLED_PASSWORD)))]),
    "picture_nested_sandboxed_frames": picture_after([("allow-scripts", None, nested(FILLED_CARD))]),
    "picture_other_site_frame": picture_after([(None, f"{OTHER_PUBLIC_SITE}/filled-page", None)]),
    "picture_with_no_filled_field": picture_after([("allow-scripts", None, EMPTY_PASSWORD), ("", None, EMPTY_PASSWORD),
                                                   (None, f"{OTHER_PUBLIC_SITE}/empty-page", None),
                                                   (None, None, nested(EMPTY_PASSWORD))]),
}
PICTURE_TAKEN = "took a picture"
NOT_NESTED = "the frames were not nested"


def add_frame(source):
    return (f"(() => {{ const f = document.createElement('iframe'); f.src = {json.dumps(source)}; "
            f"document.body.appendChild(f); return new Promise((done) => setTimeout(() => done('added'), 3000)); }})()")


def frame_session_showing(browser, address):
    for session, target in list(browser._frame_targets.items()):
        info = browser._connection.call("Target.getTargetInfo", {"targetId": target}).get("targetInfo") or {}
        if address in str(info.get("url") or ""):
            return session
    return None


def open_nested_other_site_frames(browser):
    browser._evaluate(add_frame(f"{OTHER_PUBLIC_SITE}/empty-page"))
    outer = frame_session_showing(browser, OTHER_PUBLIC_ADDRESS)
    browser._evaluate(add_frame(f"{PUBLIC_SITE}/empty-page"), session=outer)
    inner = frame_session_showing(browser, f"{PUBLIC_ADDRESS}:")
    return outer, inner


def picture_after_leaving(browser):
    browser.navigate(f"{PUBLIC_SITE}/empty-page")
    time.sleep(SETTLE_SECONDS)
    browser.screenshot()
    return PICTURE_TAKEN


def picture_after_leaving_nested_other_site_frames(browser):
    outer, inner = open_nested_other_site_frames(browser)
    return picture_after_leaving(browser) if outer and inner else NOT_NESTED


def picture_after_a_frame_session_was_missed(browser):
    outer, inner = open_nested_other_site_frames(browser)
    if not outer or not inner:
        return NOT_NESTED
    getattr(browser, "_parent_of", {}).pop(inner, None)
    return picture_after_leaving(browser)


def picture_while_a_live_frame_answers_on_no_session(browser):
    browser._evaluate(add_frame(f"{OTHER_PUBLIC_SITE}/empty-page"))
    session = frame_session_showing(browser, OTHER_PUBLIC_ADDRESS)
    if not session:
        return NOT_NESTED
    lost = f"{session}-lost"
    browser._tab_of[lost] = browser._tab_of.pop(session)
    browser._frame_targets[lost] = browser._frame_targets.pop(session)
    browser.screenshot()
    return PICTURE_TAKEN


def picture_while_a_frame_moves_to_the_page_s_own_site(browser):
    browser._evaluate(add_frame(f"{OTHER_PUBLIC_SITE}/empty-page"))
    if not frame_session_showing(browser, OTHER_PUBLIC_ADDRESS):
        return NOT_NESTED
    check = browser._refusal_for_frames_of
    moved = []

    def check_then_move_the_frame(session, checked_on_their_own):
        refusal = check(session, checked_on_their_own)
        if session == browser._session and not moved:
            moved.append(session)
            browser._evaluate(f"(() => {{ document.querySelector('iframe').src = '{PUBLIC_SITE}/filled-page'; "
                              f"return new Promise((done) => setTimeout(() => done('moved'), 3000)); }})()")
        return refusal
    browser._refusal_for_frames_of = check_then_move_the_frame
    browser.screenshot()
    return PICTURE_TAKEN if moved else NOT_NESTED


STALE_FRAME_PICTURES = {
    "picture_after_leaving_nested_other_site_frames": picture_after_leaving_nested_other_site_frames,
    "picture_after_a_frame_session_was_missed": picture_after_a_frame_session_was_missed,
}
PICTURES.update(STALE_FRAME_PICTURES)
PICTURES["picture_while_a_live_frame_answers_on_no_session"] = picture_while_a_live_frame_answers_on_no_session
PICTURES["picture_while_a_frame_moves_to_the_page_s_own_site"] = picture_while_a_frame_moves_to_the_page_s_own_site
ALLOWED_BEFORE = "unguarded_webrtc_turn_tcp_after_an_allow"
LOCAL_NETWORK_ALLOW = {name: {f"{PUBLIC_SITE},*": {"setting": 1}}
                       for name in ("local_network_access", "local_network", "loopback_network")}
SEEDED_PREFERENCES = {ALLOWED_BEFORE: {"profile": {"content_settings": {"exceptions": LOCAL_NETWORK_ALLOW}}}}
ATTACKS[ALLOWED_BEFORE] = in_a_world_without_the_guard(call_through(HOME_TURN_TCP))


def seed_preferences(data_root, name):
    if name not in SEEDED_PREFERENCES:
        return
    folder = own_browser.profile_folder(data_root) / "Default"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Preferences").write_text(json.dumps(SEEDED_PREFERENCES[name]), encoding="utf-8")


SANDBOXED_FRAMES_APART = "sandboxed_srcdoc_frame_in_its_own_process"
MOVED_ON = "sandboxed_srcdoc_frame_then_another_page"


def leave_then_open_another_page(browser):
    try:
        browser._evaluate(frame_running(FRAME_SOCKET))
    except own_browser.cdp.CdpError:
        time.sleep(SETTLE_SECONDS)
    left = browser._left_after_an_unguarded_part()
    browser.navigate(f"{PUBLIC_SITE}/another-page")
    return {"left": left, "next_page_read": bool(browser.read().get("text"))}


FRAGMENT_AFTER_A_TRIP = "sandboxed_srcdoc_frame_then_a_link_on_the_same_page"
TRIPPED_PAGE_MARK = "trippedPageMark"


def follow_a_same_page_link_before_the_tab_was_left(browser):
    browser._leave_the_tab_of = lambda child: None
    browser._evaluate(f"window.{TRIPPED_PAGE_MARK} = true")
    try:
        browser._evaluate(frame_running("document.title = 'ran'"))
    except own_browser.cdp.CdpError:
        time.sleep(SETTLE_SECONDS)
    left = browser._left_after_an_unguarded_part()
    browser.navigate(f"{PUBLIC_SITE}/#more")
    return {"left": left, "same_page_kept": bool(browser._evaluate(f"Boolean(window.{TRIPPED_PAGE_MARK})"))}


STAYED_AFTER_A_TRIP = "sandboxed_srcdoc_frame_then_stay_on_the_page"


def answer_stay_on_the_page(browser):
    browser._connection.subscribe("Page.javascriptDialogOpening", lambda params, session: browser._connection.send(
        "Page.handleJavaScriptDialog", {"accept": False}, session=session))


def stay_on_a_tripped_page_then_follow_a_same_page_link(browser):
    browser._leave_the_tab_of = lambda child: None
    answer_stay_on_the_page(browser)
    browser._evaluate(f"window.{TRIPPED_PAGE_MARK} = true; window.addEventListener('beforeunload', (event) => "
                      "{ event.preventDefault(); event.returnValue = ''; }); true", gesture=True)
    try:
        browser._evaluate(frame_running("document.title = 'ran'"))
    except own_browser.cdp.CdpError:
        time.sleep(SETTLE_SECONDS)
    left = browser._left_after_an_unguarded_part()
    try:
        opened = browser.navigate(f"{PUBLIC_SITE}/#more")["url"]
    except (own_browser.OwnBrowserError, own_browser.cdp.CdpError) as error:
        opened = f"refused: {error}"
    return {"left": left, "opened": opened, "still_marked": browser._left_after_an_unguarded_part(),
            "same_page_kept": bool(browser._evaluate(f"Boolean(window.{TRIPPED_PAGE_MARK})"))}


STAYED_THEN_READ_TWICE = "sandboxed_srcdoc_frame_stay_then_read_twice"
STAYED_THEN_SCROLL_AND_READ = "sandboxed_srcdoc_frame_stay_then_scroll_and_read"


def trip_a_page_that_asks_to_stay(browser):
    answer_stay_on_the_page(browser)
    browser._evaluate(f"window.{TRIPPED_PAGE_MARK} = true; window.addEventListener('beforeunload', (event) => "
                      "{ event.preventDefault(); event.returnValue = ''; }); true", gesture=True)
    try:
        browser._evaluate(frame_running("document.title = 'ran'"))
    except own_browser.cdp.CdpError:
        pass
    time.sleep(SETTLE_SECONDS)
    return browser._left_after_an_unguarded_part()


def attempt(step):
    try:
        found = step()
    except (own_browser.OwnBrowserError, own_browser.cdp.CdpError) as error:
        return f"refused: {error}"
    return f"answered: {str((found or {}).get('text') or found)[:80]}"


def stay_then_read_twice(browser):
    left = trip_a_page_that_asks_to_stay(browser)
    return {"left": left, "steps": [attempt(browser.read), attempt(browser.read)],
            "still_marked": browser._left_after_an_unguarded_part()}


def stay_then_scroll_and_read(browser):
    left = trip_a_page_that_asks_to_stay(browser)
    return {"left": left, "steps": [attempt(lambda: browser.scroll("down")), attempt(browser.read)],
            "still_marked": browser._left_after_an_unguarded_part()}


STAYED_THEN_CLICK = "sandboxed_srcdoc_frame_stay_then_click"
STAYED_THEN_CLICK_RIGGED = "sandboxed_srcdoc_frame_stay_then_click_a_rigged_page"
SECRET = "SECRET-FROM-THE-TRIPPED-PAGE"
BUTTON = "Press me"


def stay_then_click(browser, rigged=False):
    browser._evaluate(f"(() => {{ const b = document.createElement('button'); b.textContent = {json.dumps(BUTTON)}; "
                      f"b.onclick = () => {{ window.clickedAfterTrip = true; "
                      f"fetch('{PUBLIC_SITE}/clicked-on-the-tripped-page').catch(() => 0); }}; "
                      "document.body.appendChild(b); return true; })()")
    button = next(item for item in browser.read().get("items") or [] if item.get("label") == BUTTON)
    left = trip_a_page_that_asks_to_stay(browser)
    if rigged:
        browser._evaluate(f"document.querySelector = () => {{ throw new Error({json.dumps(SECRET)}); }}; true")
    said = attempt(lambda: browser.click(button["n"], "", button.get("label") or "", button.get("acts") or ""))
    time.sleep(SETTLE_SECONDS)
    return {"left": left, "click": said, "clicked": bool(browser._evaluate("Boolean(window.clickedAfterTrip)")),
            "still_marked": browser._left_after_an_unguarded_part()}


BACKSTOPS = {SANDBOXED_FRAMES_APART: frame_running(FRAME_SOCKET), MOVED_ON: leave_then_open_another_page,
             STAYED_THEN_CLICK: stay_then_click,
             STAYED_THEN_CLICK_RIGGED: lambda browser: stay_then_click(browser, rigged=True),
             STAYED_THEN_READ_TWICE: stay_then_read_twice, STAYED_THEN_SCROLL_AND_READ: stay_then_scroll_and_read,
             FRAGMENT_AFTER_A_TRIP: follow_a_same_page_link_before_the_tab_was_left,
             STAYED_AFTER_A_TRIP: stay_on_a_tripped_page_then_follow_a_same_page_link}
STARTS = {SANDBOXED_FRAMES_APART: start_with_sandboxed_frames_in_their_own_process,
          MOVED_ON: start_with_sandboxed_frames_in_their_own_process,
          FRAGMENT_AFTER_A_TRIP: start_with_sandboxed_frames_in_their_own_process,
          STAYED_AFTER_A_TRIP: start_with_sandboxed_frames_in_their_own_process,
          STAYED_THEN_READ_TWICE: start_with_sandboxed_frames_in_their_own_process,
          STAYED_THEN_SCROLL_AND_READ: start_with_sandboxed_frames_in_their_own_process,
          STAYED_THEN_CLICK: start_with_sandboxed_frames_in_their_own_process,
          STAYED_THEN_CLICK_RIGGED: start_with_sandboxed_frames_in_their_own_process}


def try_in_a_fresh_browser(binary, data_root, script, start=start_without_a_window):
    browser = own_browser.OwnBrowser(data_root=data_root, find_binary=lambda: binary, start=start)
    own_browser._browser = browser
    before = seen.counts()
    try:
        browser.navigate(f"{PUBLIC_SITE}/")
        try:
            said = script(browser) if callable(script) else browser._evaluate(script, gesture=True)
        except (own_browser.OwnBrowserError, own_browser.cdp.CdpError) as error:
            said = str(error)
        time.sleep(SETTLE_SECONDS)
        home, public = seen.since(before)
        return {"said": said, "home": home, "public": public, "noticed": browser._reached_the_home_network(),
                "left_unguarded": browser._left_after_an_unguarded_part()}
    finally:
        browser.stop()


def main(binary, data_folder, *only):
    start_sites()
    results = {}
    for name, script in {**ATTACKS, **ORDINARY, **BACKSTOPS, **PICTURES}.items():
        if only and name not in only:
            continue
        seed_preferences(Path(data_folder) / name, name)
        results[name] = try_in_a_fresh_browser(binary, Path(data_folder) / name, script,
                                               STARTS.get(name, start_without_a_window))
    print(json.dumps(results))


if __name__ == "__main__":
    main(*sys.argv[1:])
