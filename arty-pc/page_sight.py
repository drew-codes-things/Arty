import base64
import hashlib
import re
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError

LOOK, POINT, CLICK = "sight_look", "sight_point", "sight_click"
ACTIONS = frozenset({LOOK, POINT, CLICK})
BLACK = "#000000"
PICTURE_QUALITY = 80
PICTURE_TIMEOUT_MS = 10000
HOVER_MS = 300
SETTLE_MS = 1200
MOST_LOOKS_AFTER = 2
CLOSE_UP_MARGIN = 4
MOST_MOVES = 30
BETWEEN_MOVES_MS = 100
MOST_FRAMES_DEEP = 4
NOT_TYPED_IN = ("button", "submit", "reset", "image", "checkbox", "radio", "hidden")
TYPED_FIELDS = ("input" + "".join(f":not([type={kind} i])" for kind in NOT_TYPED_IN)
                + ", textarea, select, [contenteditable]:not([contenteditable=false])")
UNSEEN_TAGS = ("SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE")
TELLING_ATTRIBUTES = ("alt", "title", "value", "placeholder", "aria-label", "aria-description")
MONEY_WORDS = r"gbp|usd|eur|euros?|dollars?|pounds?|pence|cents?|chf|sek|nok|dkk|kr|pln|z[łl]|czk|k[čc]|huf|ft|ron|lei|try|tl|inr|rs|aud|cad|nzd|jpy|cny|krw|brl|руб|грн|円|元|원"
AMOUNT = re.compile(rf"\d\s*(?:{MONEY_WORDS})(?!\w)|\b(?:{MONEY_WORDS})\.?\s*\d", re.IGNORECASE)
CURRENCY_SIGN = "Sc"
MOST_LETTERS = 200_000
ENOUGH_LETTERS_BESIDE = 80
INLINE, DRAWN_BY_STYLE, DRAWN_AT_THE_END, CHOICE = "inline", "::", "::after", "OPTION"
READ_STYLES = ["display", "float", "position"]
OUT_OF_THE_FLOW = ("absolute", "fixed")
LINES_ITS_PARTS_UP = ("flex", "grid")
LONGEST_WORD = 24
OTHER_READING = " | "
MARKS_ON_LETTERS = ("Cf", "Mn", "Me")
BROWSERS_OWN_LABELS = {"submit": "Submit", "image": "Submit", "reset": "Reset"}
FIELD_TAGS = ("INPUT", "TEXTAREA", "SELECT")
CLOSED_ROOT = "closed"
BROWSERS_OWN_ROOT = "user-agent"
OWN_WORLD = "sight"
NO_SEPARATE_SESSION = "does not have a separate CDP session"
ADDRESS, TABS, TEXT, LOOKS, ITSELF = "address", "tabs", "text", "looks", "itself"
SIGNS = (ADDRESS, TABS, TEXT, LOOKS)
UNCLEAR, NOTHING = "unclear", "nothing"
PAGE_SIZE_JS = "() => [innerWidth, innerHeight]"
SCROLLED_BY_JS = "() => [scrollX, scrollY]"
FRAME_TAGS = ("iframe", "frame")
OF_THE_PAGE_ITSELF = ("", "about")
LEAST_SEEN_SIDE = 2
CHECK_ADDRESSES = ("challenges.cloudflare.com", "/cdn-cgi/challenge-platform", "turnstile", "captcha", "arkoselabs", "perimeterx", "geetest", "awswaf")
BESIDE_PX = 100
LEAST_CHECK_WIDTH, LEAST_CHECK_HEIGHT = 100, 60
HUMAN_CHECK = "bot check (CAPTCHA or human verification)"
BOX_TO_TICK = "a box to tick, which can be a human check"
OUT_OF_REACH = "this page hides a field to type in where it can't be blacked out, so no picture was taken"
OUTSIDE = "that spot is not inside the visible page, so nothing was clicked"
PAGE_MOVED_ON = "the browser is on another page than the one that was looked at, so nothing was clicked"
UNREADABLE = "what is on the page could not be read, so nothing was clicked"
NOT_REACHED = "the mouse does not reach what is at that spot, so nothing was clicked"
SPOT_CHANGED = "what is at that spot changed since it was looked at, so nothing was clicked"
WORDS_CHANGED = "the words on the page changed since they were read, so nothing was clicked"
AGREED_TO = ""

CHECK_MARKS_JS = """
  const checkMark = /captcha|turnstile|cf-chl|cf-challenge|challenge-(form|stage|platform|running)|security[-_ ]challenge|arkose|geetest|datadome|perimeterx|(human|robot|bot)[-_ ]?(check|verif|test|proof|detect)|(verify|prove|confirm|are[-_ ]?you|not|i[-_ ]?am)([-_ ]?(you|i))?([-_ ]?(are|am))?([-_ ]?an?)?[-_ ]?(human|robot|bot)(?![a-z])/i;
  const markedBy = /^(id|class|name|title|src|action|aria-label|data-.*)$/, longestMark = 200;
  const itsOwn = (kind, name) => { const reader = Object.getOwnPropertyDescriptor(kind.prototype, name).get; return node => reader.call(node); };
  const slotOf = itsOwn(Element, 'assignedSlot'), elementAbove = itsOwn(Node, 'parentElement'), attributesOf = itsOwn(Element, 'attributes'), childrenOf = itsOwn(Element, 'children');
  const treeOf = (node) => Node.prototype.getRootNode.call(node);
  const parentOf = (node) => slotOf(node) || elementAbove(node) || (treeOf(node) instanceof ShadowRoot ? treeOf(node).host : null);
  const isMarkedAsACheck = (node) => Array.from(attributesOf(node)).some(({name, value}) => markedBy.test(name) && checkMark.test(name + ' ' + value.slice(0, longestMark)));
  const isInsideACheck = (node) => Boolean(node) && !['html', 'body'].includes(node.tagName.toLowerCase()) && (isMarkedAsACheck(node) || isInsideACheck(parentOf(node)));
"""
HOLDER_JS = "function () {" + CHECK_MARKS_JS + "return {is_marked: isInsideACheck(this), is_seen: getComputedStyle(this).visibility === 'visible'}; }"
DESCRIBED_JS = "function () {" + CHECK_MARKS_JS + """
  const hit = this.nodeType === Node.ELEMENT_NODE ? this : (this.parentElement || this.host || document.documentElement);
  const linked = 'a[*|href], area[*|href]', reachesFurther = 'area, [usemap], [ismap], object, embed, portal, fencedframe';
  const clickable = linked + ', button, input, select, textarea, label, summary, [role=button], [role=link], [role=menuitem], [role=tab], [role=checkbox], [role=radio], [role=switch], [role=option], [onclick]';
  const paintedTags = ['canvas', 'img', 'svg', 'video', 'object', 'embed', 'iframe', 'frame'];
  const mostReadableWords = 200, leastOpacity = 0.5;
  const nearest = (selector) => {
    let node = this.nodeType === Node.TEXT_NODE && this.assignedSlot || hit;
    while (node && !node.matches(selector)) node = parentOf(node);
    return node;
  };
  const owner = nearest(clickable);
  const element = owner || hit;
  const labelAround = nearest('label');
  const boxToTick = 'input[type=checkbox i], [role=checkbox i]';
  const tag = element.tagName.toLowerCase();
  const hitTag = hit.closest('svg') ? 'svg' : hit.tagName.toLowerCase();
  const isPage = !owner && ['html', 'body'].includes(tag);
  const everyPart = (node) => [node, ...Array.from(childrenOf(node)).flatMap(everyPart), ...(node.shadowRoot ? Array.from(node.shadowRoot.children).flatMap(everyPart) : [])];
  const parts = isPage ? [] : everyPart(element);
  const drawnBeside = parts.flatMap(part => ['::before', '::after'].map(place => getComputedStyle(part, place).content)
    .filter(content => content.startsWith('"')).map(content => content.slice(1, -1)));
  const insideOwnTrees = parts.filter(part => part.shadowRoot).flatMap(part => Array.from(part.shadowRoot.children).map(child => child.innerText));
  const pressed = (labelAround && labelAround.control) || element;
  const pressedParts = pressed === element ? [] : everyPart(pressed);
  const pointsAtWords = ['aria-labelledby', 'aria-describedby', 'aria-details'];
  const saidElsewhere = (node) => pointsAtWords.flatMap(kind => (node.getAttribute(kind) || '').split(/\\s+/))
    .map(id => id && treeOf(node).getElementById(id)).filter(Boolean).map(said => said.innerText || said.textContent)
    .concat(node.getAttribute('aria-description'));
  const isButtonField = (node) => node.tagName.toLowerCase() === 'input' && ['submit', 'button', 'reset', 'image'].includes(node.type);
  const tidy = (text) => text.replace(/\\s+/g, ' ').trim();
  const given = [element.getAttribute('aria-label'), ...[...parts, ...pressedParts].flatMap(saidElsewhere), ...Array.from(element.labels || []).map(label => label.innerText),
    element.innerText ?? element.textContent, isButtonField(element) ? element.value : '', element.getAttribute('placeholder'), element.title,
    ...parts.map(part => part.getAttribute('alt')), ...parts.slice(1).map(part => part.getAttribute('aria-label')),
    ...parts.filter(part => part.tagName.toLowerCase() === 'title').map(part => part.textContent), ...insideOwnTrees, ...drawnBeside,
    ...pressedParts.flatMap(part => [part.getAttribute('aria-label'), part.getAttribute('alt'), part.title]),
    ...(pressedParts.length ? [pressed.innerText, isButtonField(pressed) ? pressed.value : ''] : [])];
  const names = isPage ? [] : [...new Set(given.filter(name => typeof name === 'string').map(tidy).filter(Boolean))];
  const label = names.join(' ');
  let opacity = 1;
  for (let node = hit; node; node = parentOf(node)) opacity *= Number(getComputedStyle(node).opacity);
  const isUnseen = opacity < leastOpacity || /^(transparent|rgba\\(.*, 0\\))$/.test(getComputedStyle(hit).color);
  const link = nearest(linked);
  const addressOf = (node) => {
    const written = node.href.baseVal ?? node.href;
    try { return new URL(written, document.baseURI).href; } catch { return written; }
  };
  const isPlainHtml = (node) => node.namespaceURI === 'http://www.w3.org/1999/xhtml';
  const drawnLink = nearest('a, math[*|href], math [*|href]');
  const canReachFurther = Boolean(nearest(reachesFurther) || (drawnLink && !isPlainHtml(drawnLink)));
  const submits = ['button', 'input'].includes(pressed.tagName.toLowerCase()) && ['submit', 'image'].includes(pressed.type) && Boolean(pressed.form);
  const attributeOf = (node, name) => Element.prototype.getAttribute.call(node, name);
  const sentTo = () => {
    const action = attributeOf(pressed, 'formaction') || attributeOf(pressed.form, 'action');
    try { return action ? new URL(action, document.baseURI).href : location.href; } catch { return action; }
  };
  return {
    kind: isPage ? 'page' : (element.getAttribute('role') || tag + (typeof element.type === 'string' && element.type ? ':' + element.type : '')),
    label, names,
    painted: !isPage && (paintedTags.includes(hitTag) || (tag === 'input' && element.type === 'image') || !/[\\p{L}\\p{N}]/u.test(label) || label.length > mostReadableWords || isUnseen),
    address: link ? addressOf(link) : (submits ? sentTo() : ''),
    is_a_check: isInsideACheck(hit) || [...parts, ...pressedParts].some(isMarkedAsACheck),
    is_a_box_to_tick: Boolean(nearest(boxToTick)) || [...parts, ...pressedParts].some(part => part.matches(boxToTick)),
    knows_target: !labelAround && !canReachFurther && !(link && submits),
  };
}
"""
HEARS_THE_MOUSE_JS = """
function () {
  const part = this.nodeType === Node.ELEMENT_NODE ? this : (this.parentElement || this.host || document.documentElement);
  const heard = {moves: 0};
  part.addEventListener('mousemove', event => { heard.moves += event.isTrusted ? 1 : 0; }, {capture: true, once: true});
  return heard;
}
"""
WAS_HEARD_JS = "function () { return this.moves > 0; }"
IS_ALL_TYPED_IN_JS = "() => document.designMode === 'on'"
EVERYTHING = ":root, :root *"


class NeedsAPerson(Exception):
    pass


@dataclass(frozen=True)
class Spot:
    session: object
    held: str
    node: int
    frames: list[dict]


@dataclass(frozen=True)
class Holder:
    frame: str
    root: str
    border: list[float]
    content: list[float]
    is_marked: bool


@dataclass(frozen=True)
class ShownFrame:
    address: str
    is_marked: bool
    box: tuple[float, float, float, float]


def digest(data) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else str(data).encode("utf-8", "surrogateescape")).hexdigest()


def is_a_typed_field(node: dict) -> bool:
    if node.get("nodeName") not in FIELD_TAGS:
        return False
    given = node.get("attributes") or []
    kinds = dict(zip(given[::2], given[1::2]))
    return kinds.get("type", "").lower() not in NOT_TYPED_IN


def holds_a_closed_field(root: dict) -> bool:
    left = [(root, False)]
    while left:
        node, is_closed = left.pop()
        if is_closed and is_a_typed_field(node):
            return True
        left += [(child, is_closed) for child in node.get("children") or []]
        left += [(inner, is_closed or inner.get("shadowRootType") == CLOSED_ROOT) for inner in node.get("shadowRoots") or []
                 if inner.get("shadowRootType") != BROWSERS_OWN_ROOT]
        if node.get("contentDocument"):
            left.append((node["contentDocument"], is_closed))
    return False


def holds_a_closed_tree(root: dict) -> bool:
    left = [root]
    while left:
        node = left.pop()
        if node.get("shadowRootType") == CLOSED_ROOT:
            return True
        left += [*(node.get("children") or []), *(node.get("shadowRoots") or []), *filter(None, [node.get("contentDocument")])]
    return False


def is_shown_through_a_closed_tree(root: dict, wanted: int) -> bool:
    left = [(root, False)]
    while left:
        node, is_inside = left.pop()
        if node.get("backendNodeId") == wanted:
            return is_inside
        trees = node.get("shadowRoots") or []
        is_a_closed_host = any(tree.get("shadowRootType") == CLOSED_ROOT for tree in trees)
        left += [(child, is_inside or is_a_closed_host) for child in node.get("children") or []]
        left += [(inner, is_inside) for inner in trees]
        if node.get("contentDocument"):
            left.append((node["contentDocument"], False))
    return True


def whole_tree(session) -> dict:
    return session.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]


def sessions_of(page):
    for part in (page, *(frame for frame in page.frames if frame != page.main_frame)):
        try:
            session = page.context.new_cdp_session(part)
        except PlaywrightError as error:
            if NO_SEPARATE_SESSION not in str(error):
                raise
            continue
        try:
            yield session
        finally:
            session.detach()


def trees_of(page):
    return map(whole_tree, sessions_of(page))


def hides_a_field(page) -> bool:
    return any(map(holds_a_closed_field, trees_of(page)))


def words_in(root: dict) -> str:
    said, left = [], [root]
    while left:
        node = left.pop()
        if str(node.get("nodeName")).upper() in UNSEEN_TAGS:
            continue
        given = node.get("attributes") or []
        said += [node.get("nodeValue") or "", *(value for name, value in zip(given[::2], given[1::2]) if name in TELLING_ATTRIBUTES)]
        below = [*(node.get("shadowRoots") or []), *(node.get("children") or []), *filter(None, [node.get("contentDocument")])]
        left += reversed(below)
    return " ".join(filter(None, said))


def without_marks(words: str) -> str:
    return "".join(letter for letter in unicodedata.normalize("NFKC", words) if unicodedata.category(letter) not in MARKS_ON_LETTERS)


def tells_a_price(words: str) -> bool:
    return any(unicodedata.category(sign) == CURRENCY_SIGN for sign in words) or bool(AMOUNT.search(without_marks(words)))


def snapshot(session) -> dict:
    return session.send("DOMSnapshot.captureSnapshot", {"computedStyles": READ_STYLES})


def told_by_attributes(name: str, given: list[str]) -> list[str]:
    is_typed_in = is_a_typed_field({"nodeName": name, "attributes": given})
    kinds = dict(zip(given[::2], given[1::2]))
    own_label = BROWSERS_OWN_LABELS.get(kinds.get("type", "").lower()) if name == "INPUT" and "value" not in kinds else None
    return [*filter(None, [own_label])] + [value for kind, value in zip(given[::2], given[1::2]) if kind in TELLING_ATTRIBUTES and not (is_typed_in and kind == "value")]


def is_one_letter(text: str) -> bool:
    return len(text.strip()) == 1 and text.strip().isalpha()


def in_the_order_shown(layout: dict, parents: list[int], names: list[str]) -> list[tuple[int, int]]:
    last_inside = list(range(len(parents)))
    for node in range(len(parents) - 1, 0, -1):
        last_inside[parents[node]] = max(last_inside[parents[node]], last_inside[node])

    def place(row: tuple[int, int]) -> tuple[int, ...]:
        drawn = next((part for part in (row[0], parents[row[0]]) if part >= 0 and names[part] == DRAWN_AT_THE_END), None)
        return (row[0], 0, 0) if drawn is None else (last_inside[parents[drawn]], 1, -parents[drawn])
    return sorted(zip(layout["nodeIndex"], layout["text"]), key=place)


def shown_in(document: dict, strings: list[str]):
    nodes, layout = document["nodes"], document["layout"]
    parents, names = nodes["parentIndex"], [strings[name] for name in nodes["nodeName"]]
    looks = {node: [strings[look] for look in style] for node, style in zip(layout["nodeIndex"], layout["styles"]) if style}
    displays = {node: look[0] for node, look in looks.items()}

    def block_around(node: int) -> int:
        while node >= 0 and displays.get(node, INLINE).startswith(INLINE):
            node = parents[node]
        return node

    def stands_in_a_line(block: int) -> bool:
        if block < 0:
            return False
        _, floats, position = [*looks.get(block, []), "", "", ""][:3]
        return floats not in ("", "none") or position in OUT_OF_THE_FLOW \
            or any(way in displays.get(parents[block], "") for way in LINES_ITS_PARTS_UP)
    last_block, last_line, last_text = None, None, " "
    for node, text in in_the_order_shown(layout, parents, names):
        if text < 0 and not displays.get(node, INLINE).startswith(INLINE):
            last_block = None
            last_line = last_line if stands_in_a_line(node) else None
        for told in told_by_attributes(names[node], [strings[at] for at in nodes["attributes"][node]]):
            yield node, f" {told} ", False
        if text >= 0:
            said = strings[text]
            block = block_around(node if names[node].startswith(DRAWN_BY_STYLE) else parents[node])
            is_same_block = block == last_block
            is_beside = is_same_block or last_line is not None and (stands_in_a_line(last_line) or stands_in_a_line(block))
            is_touching = not last_text[-1:].isspace() and not said[:1].isspace()
            joins = is_beside and is_touching or is_one_letter(said) and is_one_letter(last_text)
            yield node, said if is_same_block else f" {said}", joins
            last_block, last_line, last_text = block, block, said
    for node, value in enumerate(nodes["nodeValue"]):
        if value >= 0 and names[parents[node]] == CHOICE:
            yield node, f" {strings[value]} ", False


def parts_that_touch(run: list[str]):
    for start in range(len(run) if len(run) > 1 else 0):
        word = ""
        for part in run[start:]:
            word += part
            yield word
            if len(word) >= LONGEST_WORD:
                break


def read_every_way(shown: list[tuple[str, bool]]) -> str:
    others, run = [], []
    for text, joins in shown:
        parts = text.split()
        if not parts:
            continue
        if not joins:
            others += parts_that_touch(run)
            run = []
        run.append(parts[0])
        if len(parts) > 1:
            others += parts_that_touch(run)
            run = [parts[-1]]
    others += parts_that_touch(run)
    return OTHER_READING.join([tidy(text for text, _ in shown), *others])


def tidy(texts) -> str:
    return " ".join("".join(texts).split())


def all_words(page) -> str | None:
    try:
        taken = [snapshot(session) for session in sessions_of(page)]
    except PlaywrightError as error:
        print(f"could not read the words on the page: {type(error).__name__}", flush=True)
        return None
    words = " ".join(read_every_way([(text, joins) for _, text, joins in shown_in(document, part["strings"])])
                     for part in taken for document in part["documents"])
    return words if len(words) <= MOST_LETTERS else None


def words_beside(taken: dict, thing: int) -> str | None:
    document = next((document for document in taken["documents"] if thing in document["nodes"]["backendNodeId"]), None)
    if document is None:
        return None
    parents, node, steps = document["nodes"]["parentIndex"], document["nodes"]["backendNodeId"].index(thing), {}
    while node >= 0:
        steps[node] = len(steps)
        node = parents[node]
    said = []
    for node, text, joins in shown_in(document, taken["strings"]):
        while node not in steps:
            node = parents[node]
        said.append((steps[node], text, joins))
    around = []
    for most in range(len(steps)):
        around = [(text, joins) for step, text, joins in said if step <= most]
        if len(tidy(text for text, _ in around)) >= ENOUGH_LETTERS_BESIDE:
            break
    return read_every_way(around)


def photographed(page, **how) -> bytes:
    fields = [frame.locator(EVERYTHING if frame.evaluate(IS_ALL_TYPED_IN_JS) else TYPED_FIELDS) for frame in page.frames]
    return page.screenshot(mask=fields, mask_color=BLACK, scale="css", timeout=PICTURE_TIMEOUT_MS, **how)


def page_size(page) -> tuple[int, int]:
    width, height = page.evaluate(PAGE_SIZE_JS)
    return int(width), int(height)


def is_a_check_address(address: str | None) -> bool:
    return any(marker in str(address or "").lower() for marker in CHECK_ADDRESSES)


def frame_owners(root: dict, frame_id: str):
    left = [(root, frame_id)]
    while left:
        node, around = left.pop()
        inner = node.get("frameId")
        if inner and inner != around:
            yield node["backendNodeId"], inner, around
        left += [(child, around) for child in [*(node.get("children") or []), *(node.get("shadowRoots") or [])]]
        if node.get("contentDocument"):
            left.append((node["contentDocument"], inner or around))


def holder_of(session, node: int, inner: str, around: str, root: str) -> Holder | None:
    try:
        model = session.send("DOM.getBoxModel", {"backendNodeId": node})["model"]
    except PlaywrightError:
        return None
    held = session.send("DOM.resolveNode", {"backendNodeId": node, "executionContextId": own_world(session, around)})["object"]["objectId"]
    told = called_on(session, held, HOLDER_JS, returnByValue=True)["value"]
    return Holder(inner, root, model["border"], model["content"], told["is_marked"]) if told["is_seen"] else None


def shown_frames(page) -> list[ShownFrame]:
    if len(page.frames) < 2:
        return []
    addresses, holders, sizes = {}, {}, {}
    for session in sessions_of(page):
        tree = session.send("Page.getFrameTree")["frameTree"]
        root = tree["frame"]["id"]
        addresses.update((frame["id"], frame.get("url", "")) for frame in frames_in(tree))
        sizes[root] = FrameApart(session, own_world(session, root)).evaluate(PAGE_SIZE_JS)
        found = [holder_of(session, node, inner, around, root) for node, inner, around in frame_owners(whole_tree(session), root)]
        holders.update((holder.frame, holder) for holder in found if holder)
        addresses.setdefault(root, "")
    main = next(iter(sizes))
    shown = [(holder, box_on_the_page(holder, holders, sizes, main)) for holder in holders.values()]
    return [ShownFrame(addresses.get(holder.frame, ""), holder.is_marked, box) for holder, box in shown if box]


def box_on_the_page(holder: Holder, holders: dict, sizes: dict, main: str) -> tuple[float, float, float, float] | None:
    corners, root = list(zip(holder.border[::2], holder.border[1::2])), holder.root
    while root != main:
        width, height = sizes[root]
        outer = holders.get(root)
        if outer is None or not width or not height:
            return None
        corners = [outside_corners(outer.content, x / width, y / height) for x, y in corners]
        root = outer.root
    across, down = zip(*corners)
    box = min(across), min(down), max(across), max(down)
    return box if box[2] - box[0] > LEAST_SEEN_SIDE and box[3] - box[1] > LEAST_SEEN_SIDE else None


def is_beside(shown: tuple[float, float, float, float], box) -> bool:
    left, top, right, bottom = box
    return left - BESIDE_PX < shown[2] and shown[0] < right + BESIDE_PX and top - BESIDE_PX < shown[3] and shown[1] < bottom + BESIDE_PX


def leave_checks_to_a_person(page, box=None) -> None:
    for frame in shown_frames(page):
        left, top, right, bottom = frame.box
        is_large = right - left > LEAST_CHECK_WIDTH and bottom - top > LEAST_CHECK_HEIGHT
        if (frame.is_marked or is_a_check_address(frame.address)) and (is_large or box and is_beside(frame.box, box)):
            raise NeedsAPerson(HUMAN_CHECK)


def is_of_another_site(address: str, url: str) -> bool:
    try:
        there, here = urlsplit(address), urlsplit(url)
    except ValueError:
        return True
    return there.scheme not in OF_THE_PAGE_ITSELF and (there.scheme, there.netloc) != (here.scheme, here.netloc)


def is_beside_an_unknown_frame(page, box) -> bool:
    return any(is_of_another_site(frame.address, page.url) and is_beside(frame.box, box) for frame in shown_frames(page))


def look(page) -> dict:
    leave_checks_to_a_person(page)
    if hides_a_field(page):
        raise ValueError(OUT_OF_REACH)
    width, height = page_size(page)
    picture = photographed(page, type="jpeg", quality=PICTURE_QUALITY)
    return {"url": page.url, "width": width, "height": height, "picture": base64.b64encode(picture).decode()}


def checked_box(page, given) -> tuple[int, int, int, int]:
    left, top, right, bottom = (int(side) for side in given)
    width, height = page_size(page)
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError(OUTSIDE)
    return left, top, right, bottom


def middle_of(box) -> tuple[int, int]:
    left, top, right, bottom = box
    return (left + right) // 2, (top + bottom) // 2


def way_through(corners: list[float]) -> tuple[float, ...]:
    x0, y0, x1, y1, x2, y2, x3, y3 = corners
    dx1, dy1, dx2, dy2 = x1 - x2, y1 - y2, x3 - x2, y3 - y2
    leftover_x, leftover_y = x0 - x1 + x2 - x3, y0 - y1 + y2 - y3
    area = dx1 * dy2 - dx2 * dy1
    if not area:
        raise ValueError(OUTSIDE)
    g, h = (leftover_x * dy2 - dx2 * leftover_y) / area, (dx1 * leftover_y - leftover_x * dy1) / area
    a, b, c = x1 - x0 + g * x1, x3 - x0 + h * x3, x0
    d, e, f = y1 - y0 + g * y1, y3 - y0 + h * y3, y0
    return a, b, c, d, e, f, g, h


def outside_corners(corners: list[float], across: float, down: float) -> tuple[float, float]:
    a, b, c, d, e, f, g, h = way_through(corners)
    depth = g * across + h * down + 1
    if not depth:
        raise ValueError(OUTSIDE)
    return (a * across + b * down + c) / depth, (d * across + e * down + f) / depth


def inside_corners(corners: list[float], x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f, g, h = way_through(corners)
    depth = (d * h - e * g) * x + (b * g - a * h) * y + a * e - b * d
    if not depth:
        raise ValueError(OUTSIDE)
    across = ((e - f * h) * x + (c * h - b) * y + b * f - c * e) / depth
    down = ((f * g - d) * x + (a - c * g) * y + c * d - a * f) / depth
    return across, down


def own_session_of(page, frame_id: str):
    for frame in page.frames:
        try:
            session = page.context.new_cdp_session(frame)
        except PlaywrightError as error:
            if NO_SEPARATE_SESSION not in str(error):
                raise
            continue
        if session.send("Page.getFrameTree")["frameTree"]["frame"]["id"] == frame_id:
            return frame, session
        session.detach()
    return None, None


def element_beside(session, drawn: int) -> int:
    left = [whole_tree(session)]
    while left:
        node = left.pop()
        if any(pseudo["backendNodeId"] == drawn for pseudo in node.get("pseudoElements") or []):
            return node["backendNodeId"]
        left += [*(node.get("children") or []), *(node.get("shadowRoots") or []), *filter(None, [node.get("contentDocument")])]
    raise ValueError(SPOT_CHANGED)


def called_on(session, held: str, script: str, **how) -> dict:
    return outcome_of(session.send("Runtime.callFunctionOn", {"objectId": held, "functionDeclaration": script, **how}))


def outcome_of(answer: dict) -> dict:
    if "exceptionDetails" in answer:
        raise PlaywrightError(UNREADABLE)
    return answer["result"]


def own_world(session, frame_id: str) -> int:
    return session.send("Page.createIsolatedWorld", {"frameId": frame_id, "worldName": OWN_WORLD})["executionContextId"]


@dataclass(frozen=True)
class FrameApart:
    session: object
    world: int

    def evaluate(self, script: str, *given):
        return outcome_of(self.session.send("Runtime.callFunctionOn", {
            "executionContextId": self.world, "functionDeclaration": script, "arguments": [{"value": value} for value in given],
            "returnByValue": True})).get("value")


def frames_in(tree: dict) -> list[dict]:
    return [tree["frame"], *(frame for child in tree.get("childFrames") or [] for frame in frames_in(child))]


def frames_apart(page):
    for session in sessions_of(page):
        for frame in frames_in(session.send("Page.getFrameTree")["frameTree"]):
            yield FrameApart(session, own_world(session, frame["id"]))


def way_to(tree: dict, wanted: str) -> list[dict]:
    if tree["frame"]["id"] == wanted:
        return [tree["frame"]]
    below = next(filter(None, (way_to(child, wanted) for child in tree.get("childFrames") or [])), [])
    return [tree["frame"], *below] if below else []


def whose_it_is(origins: list[str]) -> tuple[str, bool]:
    sites = [urlsplit(origin).netloc for origin in origins]
    pages_own = sites[0] if sites else ""
    return next((site for site in sites if site and site != pages_own), pages_own), bool(sites) and all(sites)


@contextmanager
def spot_at(page, x: float, y: float):
    frame, session, frames = page.main_frame, page.context.new_cdp_session(page), []
    try:
        for _ in range(MOST_FRAMES_DEEP):
            across, down = frame.evaluate(SCROLLED_BY_JS)
            session.send("DOM.enable")
            there = session.send("DOM.getNodeForLocation", {"x": round(x + across), "y": round(y + down)})
            hit = there["backendNodeId"]
            frames += way_to(session.send("Page.getFrameTree")["frameTree"], there.get("frameId")) or [{}]
            node = session.send("DOM.describeNode", {"backendNodeId": hit})["node"]
            if node.get("pseudoType"):
                hit = element_beside(session, hit)
            if node["nodeName"].lower() not in FRAME_TAGS:
                world = own_world(session, there["frameId"])
                yield Spot(session, session.send("DOM.resolveNode", {"backendNodeId": hit, "executionContextId": world})["object"]["objectId"], hit, frames)
                return
            corners = session.send("DOM.getBoxModel", {"backendNodeId": hit})["model"]["content"]
            across, down = inside_corners(corners, x, y)
            session.detach()
            session = None
            frame, session = own_session_of(page, node.get("frameId"))
            if frame is None:
                break
            width, height = page_size(frame)
            x, y = across * width, down * height
            if not (0 <= x < width and 0 <= y < height):
                break
        yield None
    finally:
        if session is not None:
            session.detach()


def element_at(page, x: float, y: float) -> dict | None:
    with spot_at(page, x, y) as spot:
        found = called_on(spot.session, spot.held, DESCRIBED_JS, returnByValue=True).get("value") if spot else None
        if not found:
            return None
        is_a_check, is_a_box_to_tick = found.pop("is_a_check"), found.pop("is_a_box_to_tick")
        if is_a_check or any(is_a_check_address(frame.get("url")) for frame in spot.frames[1:]):
            raise NeedsAPerson(HUMAN_CHECK)
        if is_a_box_to_tick:
            raise NeedsAPerson(BOX_TO_TICK)
        found["site"], is_known = whose_it_is([frame.get("securityOrigin", "") for frame in spot.frames])
        if not is_known or is_shown_through_a_closed_tree(whole_tree(spot.session), spot.node):
            found["knows_target"] = False
        found["beside"] = digest(words_beside(snapshot(spot.session), spot.node))
        return found


def words_around(page, x: float, y: float) -> str | None:
    with spot_at(page, x, y) as spot:
        return words_beside(snapshot(spot.session), spot.node) if spot else None


def is_reached_by_the_mouse(page, x: int, y: int) -> bool:
    with spot_at(page, x, y) as spot:
        if spot is None:
            return False
        heard = called_on(spot.session, spot.held, HEARS_THE_MOUSE_JS)["objectId"]
        for _ in range(MOST_MOVES):
            page.mouse.move(x, y)
            page.wait_for_timeout(BETWEEN_MOVES_MS)
            if called_on(spot.session, heard, WAS_HEARD_JS, returnByValue=True).get("value"):
                return True
    return False


def close_up(page, box) -> bytes:
    left, top, right, bottom = box
    width, height = page_size(page)
    left, top = max(0, left - CLOSE_UP_MARGIN), max(0, top - CLOSE_UP_MARGIN)
    right, bottom = min(width, right + CLOSE_UP_MARGIN), min(height, bottom + CLOSE_UP_MARGIN)
    return photographed(page, type="png", clip={"x": left, "y": top, "width": right - left, "height": bottom - top})


def thing_in(page, box) -> dict | None:
    found = element_at(page, *middle_of(box))
    return {**found, "knows_target": False} if found and is_beside_an_unknown_frame(page, box) else found


def what_is_at(page, box) -> tuple[dict | None, bytes]:
    found = thing_in(page, box)
    return found, close_up(page, box) if found and found["painted"] else b""


def point(page, args: dict) -> dict:
    if page.url != args["url"]:
        raise ValueError(PAGE_MOVED_ON)
    box = checked_box(page, args["box"])
    leave_checks_to_a_person(page, box)
    is_reached_by_the_mouse(page, *middle_of(box))
    page.wait_for_timeout(HOVER_MS)
    found, picture = what_is_at(page, box)
    words, trees = all_words(page), list(trees_of(page))
    return {"element": found, "mark": digest(picture), "picture": base64.b64encode(picture).decode(),
            "around": words_around(page, *middle_of(box)), "words": words, "words_mark": digest(words),
            "shows_a_price": words is None or any(map(tells_a_price, (words, *map(words_in, trees)))),
            "hides_a_tree": any(map(holds_a_closed_tree, trees))}


def strips_around(page, box) -> list[dict]:
    left, top, right, bottom = box
    width, height = page_size(page)
    strips = [(0, 0, width, top), (0, bottom, width, height - bottom), (0, top, left, bottom - top),
              (right, top, width - right, bottom - top)]
    return [{"x": x, "y": y, "width": wide, "height": high} for x, y, wide, high in strips if wide > 0 and high > 0]


def signs(page, box) -> dict:
    return {ADDRESS: page.url, TABS: len(page.context.pages), TEXT: digest(f"{page.title()}\n{page.inner_text('body')}"),
            LOOKS: [digest(photographed(page, type="png", clip=strip)) for strip in strips_around(page, box)],
            ITSELF: digest(close_up(page, box))}


def what_changed(first: dict, before: dict, after: dict) -> str:
    different = [sign for sign in SIGNS if after[sign] != before[sign]]
    if sure := [sign for sign in different if first[sign] == before[sign]]:
        return sure[0]
    if different:
        return UNCLEAR
    return ITSELF if after[ITSELF] != before[ITSELF] else NOTHING


def seen_after(page, box, first: dict, before: dict) -> str:
    changed = NOTHING
    try:
        for _ in range(MOST_LOOKS_AFTER):
            page.wait_for_timeout(SETTLE_MS)
            if page.url != before[ADDRESS]:
                return ADDRESS
            if len(page.context.pages) != before[TABS]:
                return TABS
            changed = what_changed(first, before, signs(page, box))
            if changed in SIGNS:
                return changed
    except PlaywrightError as error:
        print(f"could not see what the click by sight did: {type(error).__name__}", flush=True)
        return UNCLEAR
    return changed


def make_sure_it_is_the_same(page, box, args: dict) -> None:
    leave_checks_to_a_person(page, box)
    if args["words_mark"] != AGREED_TO and digest(all_words(page)) != args["words_mark"]:
        raise ValueError(WORDS_CHANGED)
    if args["element"]["painted"] and digest(close_up(page, box)) != args["mark"]:
        raise ValueError(SPOT_CHANGED)
    if thing_in(page, box) != args["element"]:
        raise ValueError(SPOT_CHANGED)
    if page.url != args["url"]:
        raise ValueError(PAGE_MOVED_ON)


def click(page, args: dict) -> str:
    if page.url != args["url"]:
        raise ValueError(PAGE_MOVED_ON)
    box = checked_box(page, args["box"])
    leave_checks_to_a_person(page, box)
    first = signs(page, box)
    page.wait_for_timeout(SETTLE_MS)
    before = signs(page, box)
    found, picture = what_is_at(page, box)
    if found is None or found != args["element"] or digest(picture) != args["mark"]:
        raise ValueError(SPOT_CHANGED)
    if not is_reached_by_the_mouse(page, *middle_of(box)):
        raise ValueError(NOT_REACHED)
    page.mouse.move(*middle_of(box))
    page.wait_for_timeout(HOVER_MS)
    make_sure_it_is_the_same(page, box, args)
    try:
        page.mouse.down()
        page.mouse.up()
    except PlaywrightError as error:
        print(f"could not tell whether the click by sight landed: {type(error).__name__}", flush=True)
        return UNCLEAR
    return seen_after(page, box, first, before)
