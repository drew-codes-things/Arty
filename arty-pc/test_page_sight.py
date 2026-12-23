import contextlib
import json

import pytest
from test_browser_agent import FakeContext, agent

sight = agent.page_sight
BOX = (100, 100, 200, 160)
SEEN = {"kind": "canvas", "label": "", "painted": True, "address": "", "site": "sight.example", "knows_target": True}


def field(kind="password", name="INPUT"):
    return {"nodeName": name, "attributes": ["name", "x", "type", kind]}


def with_root(inner, kind):
    return {"nodeName": "BODY", "children": [{"nodeName": "DIV", "shadowRoots": [{"shadowRootType": kind, "children": [inner]}]}]}


@pytest.mark.parametrize("root, is_hidden", [
    (with_root(field(), "closed"), True), (with_root(field("Password"), "closed"), True), (with_root({"nodeName": "TEXTAREA"}, "closed"), True),
    (with_root(field(), "open"), False), (with_root(field("SUBMIT"), "closed"), False), (with_root({"nodeName": "BUTTON"}, "closed"), False),
    (with_root(field(), "user-agent"), False), ({"nodeName": "IFRAME", "contentDocument": with_root(field(), "closed")}, True),
    ({"nodeName": "BODY", "children": [field()]}, False)])
def test_a_field_in_a_closed_tree_is_found(root, is_hidden):
    assert sight.holds_a_closed_field(root) is is_hidden


def test_a_thing_shown_through_a_closed_tree_is_told_from_one_inside_it():
    inner, slotted = {"backendNodeId": 3}, {"backendNodeId": 4, "children": [{"backendNodeId": 5}]}
    host = {"backendNodeId": 2, "children": [slotted], "shadowRoots": [{"backendNodeId": 6, "shadowRootType": "closed", "children": [inner]}]}
    root = {"backendNodeId": 1, "children": [host, {"backendNodeId": 7}]}
    assert [sight.is_shown_through_a_closed_tree(root, wanted) for wanted in (2, 3, 4, 5, 7, 99)] == [False, False, True, True, False, True]


@pytest.mark.parametrize("root, is_closed", [
    (with_root({"nodeName": "P"}, "closed"), True), (with_root({"nodeName": "P"}, "open"), False), (with_root({"nodeName": "P"}, "user-agent"), False),
    (with_root(with_root(field("checkbox"), "closed"), "open"), True), ({"nodeName": "IFRAME", "contentDocument": with_root(field("checkbox"), "closed")}, True),
    ({"nodeName": "BODY", "children": [field("checkbox")]}, False)])
def test_a_closed_tree_is_found_wherever_it_is(root, is_closed):
    assert sight.holds_a_closed_tree(root) is is_closed


def page_saying(*words, inside="P"):
    return {"nodeName": "BODY", "children": [{"nodeName": inside, "children": [{"nodeName": "#text", "nodeValue": text}]} for text in words]}


@pytest.mark.parametrize("root, is_told", [
    (page_saying("£20"), True), (page_saying("20", "EUR"), True), (page_saying("₿ 3"), True), (page_saying("CHF 20"), True), (page_saying("99 Kč"), True),
    (page_saying("$x = 1;", inside="SCRIPT"), False), (page_saying("Level 20", "Europe"), False), (page_saying("Match 3 gems"), False),
    ({"nodeName": "BODY", "children": [{"nodeName": "INPUT", "attributes": ["type", "button", "value", "£5"]}]}, True),
    (with_root({"nodeName": "#text", "nodeValue": "€5"}, "closed"), True),
    ({"nodeName": "IFRAME", "contentDocument": page_saying("5 dollars")}, True)])
def test_a_price_is_found_wherever_the_page_keeps_it(root, is_told):
    assert sight.tells_a_price(sight.words_in(root)) is is_told


def a_snapshot(*texts):
    strings = ["", "#document", "P", "#text", "block", *texts]
    names, parents, shown = [1], [-1], []
    for at in range(len(texts)):
        parents += [0, len(names)]
        names += [2, 3]
        shown += [(len(names) - 2, -1, [4]), (len(names) - 1, 5 + at, [])]
    nodes = {"nodeName": names, "parentIndex": parents, "attributes": [[]] * len(names), "nodeValue": [-1] * len(names),
             "backendNodeId": [100 + at for at in range(len(names))]}
    layout = dict(zip(("nodeIndex", "text", "styles"), map(list, zip(*shown))))
    return {"strings": strings, "documents": [{"nodes": nodes, "layout": layout}]}


class SnapshotOnly:
    def __init__(self, answer):
        self.main_frame, self.frames, self.context, self.answer = "top", ["top"], self, answer

    def new_cdp_session(self, part):
        return self

    def detach(self):
        pass

    def send(self, method, given):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_all_words_are_read_or_none_at_all(monkeypatch):
    assert sight.all_words(SnapshotOnly(a_snapshot("Place your", "bid"))) == "Place your bid"
    assert sight.all_words(SnapshotOnly(agent.PlaywrightError("Target closed"))) is None
    monkeypatch.setattr(sight, "MOST_LETTERS", 10)
    assert sight.all_words(SnapshotOnly(a_snapshot("Place your", "bid"))) is None


def test_the_words_beside_a_thing_grow_until_there_are_enough():
    far, near = "w" * 90, "n" * 90
    assert sight.words_beside(a_snapshot(near, far), 102) == near
    assert sight.words_beside(a_snapshot("near", far), 102) == f"near {far}"
    assert sight.words_beside(a_snapshot("near", far), 999) is None


def styled(*pieces):
    looks = {"block": ["block", "none", "static"], "inline": ["inline", "none", "static"], "button": ["inline-block", "none", "static"],
             "float": ["block", "left", "static"], "placed": ["block", "none", "absolute"], "row": ["flex", "none", "static"]}
    strings, nodes, layout = ["#document", "P", "#text"], [(0, -1), (1, 0)], [(1, -1, "block")]
    parents = {"": 1}
    for look, text in pieces:
        if look == "row":
            nodes.append((1, 0))
            parents[""] = len(nodes) - 1
            layout.append((parents[""], -1, "row"))
            continue
        nodes.append((1, parents[""]))
        layout.append((len(nodes) - 1, -1, look))
        if text:
            nodes.append((2, len(nodes) - 1))
            strings.append(text)
            layout.append((len(nodes) - 1, len(strings) - 1, None))
    at = {word: len(strings) + place for place, word in enumerate(("block", "none", "static", "inline", "inline-block", "left", "absolute", "flex"))}
    strings += at
    return {"strings": strings, "documents": [{
        "nodes": {"nodeName": [name for name, _ in nodes], "parentIndex": [parent for _, parent in nodes], "attributes": [[]] * len(nodes),
                  "nodeValue": [-1] * len(nodes), "backendNodeId": list(range(100, 100 + len(nodes)))},
        "layout": {"nodeIndex": [node for node, _, _ in layout], "text": [text for _, text, _ in layout],
                   "styles": [[at[word] for word in looks[look]] if look else [] for _, _, look in layout]}}]}


@pytest.mark.parametrize("pieces, words", [
    ([("button", "Bid"), ("button", "Later")], "BidLater | Bid | BidLater | Later"),
    ([("inline", "B"), ("inline", "id"), ("button", "Later")], "BidLater | B | Bid | BidLater | id | idLater | Later"),
    ([("button", "Bid now"), ("button", "Later on")], "Bid nowLater on | now | nowLater | Later"),
    ([("button", "Bid "), ("button", "Later")], "Bid Later"), ([("inline", "Wel"), ("inline", "come")], "Welcome | Wel | Welcome | come"),
    ([("float", "B"), ("inline", "id")], "B id | B | Bid | id"), ([("placed", "Bi"), ("inline", "d")], "Bi d | Bi | Bid | d"),
    ([("row", ""), ("block", "Bi"), ("block", "d")], "Bi d | Bi | Bid | d"), ([("block", "B"), ("block", "i")], "B i | B | Bi | i"),
    ([("inline", "Place"), ("block", ""), ("inline", "bid")], "Place bid"), ([("block", "Place"), ("block", "bid")], "Place bid")])
def test_words_that_touch_are_read_together_and_apart(pieces, words):
    assert sight.all_words(SnapshotOnly(styled(*pieces))) == words


def test_a_page_of_endless_single_letters_does_not_grow_without_end():
    parts = list(sight.parts_that_touch(["a"] * 100))
    assert max(map(len, parts)) == sight.LONGEST_WORD and len(parts) < 100 * sight.LONGEST_WORD


@pytest.mark.parametrize("given, told", [
    (["type", "submit"], ["Submit"]), (["type", "RESET"], ["Reset"]), (["type", "image"], ["Submit"]), (["type", "submit", "value", "Search"], ["Search"]),
    (["type", "submit", "value", ""], [""]), (["type", "button"], []), (["type", "text"], [])])
def test_the_label_a_browser_gives_a_button_by_itself_is_told(given, told):
    assert sight.told_by_attributes("INPUT", given) == told


@pytest.mark.parametrize("words", ["20 E\u034fUR", "20 E\ufe0fUR", "2\u200b0 euro\u0336s"])
def test_marks_nobody_sees_do_not_hide_an_amount(words):
    assert sight.tells_a_price(words)


@pytest.mark.parametrize("address, is_unknown", [
    ("https://sight.example/inside", False), ("", False), ("about:blank", False), ("about:srcdoc", False), ("https://elsewhere.example/", True),
    ("http://sight.example/", True), ("https://sight.example:8443/", True), ("data:text/html,x", True), ("https://[broken/", True)])
def test_a_frame_of_another_site_is_one_nobody_can_tell_about(address, is_unknown):
    assert sight.is_of_another_site(address, "https://sight.example/") is is_unknown


class AnswersWithAnError:
    def send(self, method, given):
        return {"result": {"type": "object"}, "exceptionDetails": {"text": "Uncaught"}}


def test_an_error_while_a_frame_is_read_never_means_that_it_holds_no_secrets():
    frame = sight.FrameApart(AnswersWithAnError(), 1)
    with pytest.raises(agent.PlaywrightError):
        frame.evaluate("() => false")
    assert agent.may_hold_secrets(frame) is True


@pytest.mark.parametrize("words, tree, is_told", [
    (None, page_saying("Welcome"), True), ("Only £20", page_saying("Welcome"), True), ("Welcome", page_saying("Only £20"), True),
    ("Welcome", page_saying("Welcome"), False)])
def test_a_price_is_told_from_the_words_the_tree_or_when_nothing_could_be_read(monkeypatch, words, tree, is_told):
    page = StillPage(monkeypatch)
    page.words = words
    monkeypatch.setattr(sight, "trees_of", lambda page: iter([tree]))
    monkeypatch.setattr(sight, "words_around", lambda page, x, y: "Welcome")
    assert sight.point(page, asked())["shows_a_price"] is is_told


FRAMES = {"frame": {"id": "top", "securityOrigin": "https://sight.example"}, "childFrames": [
    {"frame": {"id": "one", "securityOrigin": "https://elsewhere.example:8443"}, "childFrames": [
        {"frame": {"id": "deep", "securityOrigin": "https://sight.example"}}]}, {"frame": {"id": "two", "securityOrigin": "://"}}]}


def test_the_way_to_a_frame_is_found_in_the_tree_of_frames():
    assert [[frame["id"] for frame in sight.way_to(FRAMES, wanted)] for wanted in ("top", "deep", "two", "gone")] == [
        ["top"], ["top", "one", "deep"], ["top", "two"], []]


@pytest.mark.parametrize("origins, site, is_known", [
    (["https://sight.example"], "sight.example", True), (["https://sight.example", "https://sight.example"], "sight.example", True),
    (["https://sight.example", "https://elsewhere.example:8443", "https://sight.example"], "elsewhere.example:8443", True),
    (["https://sight.example", "https://elsewhere.example", "://"], "elsewhere.example", False),
    (["https://sight.example", "://"], "sight.example", False), (["file://"], "", False), ([], "", False)])
def test_anything_inside_another_sites_frame_belongs_to_that_site(origins, site, is_known):
    assert sight.whose_it_is(origins) == (site, is_known)


def state(**changed):
    return {"address": "a", "tabs": 1, "text": "t", "looks": ["l"], "itself": "i", **changed}


@pytest.mark.parametrize("first, after, told", [
    (state(), state(), "nothing"), (state(), state(itself="j"), "itself"), (state(), state(looks=["m"]), "looks"),
    (state(), state(text="u"), "text"), (state(), state(address="b", looks=["m"]), "address"),
    (state(looks=["k"]), state(looks=["m"]), "unclear"), (state(looks=["k"]), state(looks=["m"], text="u"), "text")])
def test_a_change_only_counts_when_the_page_was_still_before(first, after, told):
    assert sight.what_changed(first, state(), after) == told


class StillPage:
    url = "https://sight.example/"
    main_frame, frames = "top", ["top"]

    def __init__(self, monkeypatch, found=SEEN):
        self.clicks, self.mouse, self.found = [], self, dict(found)
        self.fails, self.is_reached, self.words = False, True, "Welcome"
        monkeypatch.setattr(sight, "page_size", lambda page: (800, 600))
        monkeypatch.setattr(sight, "signs", lambda page, box: state(address=page.url))
        monkeypatch.setattr(sight, "element_at", lambda page, x, y: page.found)
        monkeypatch.setattr(sight, "close_up", lambda page, box: b"crop")
        monkeypatch.setattr(sight, "all_words", lambda page: page.words, raising=False)
        monkeypatch.setattr(sight, "is_reached_by_the_mouse", lambda page, x, y: page.is_reached)

    def wait_for_timeout(self, milliseconds):
        pass

    @property
    def context(self):
        return FakeContext(1)

    def move(self, x, y):
        self.at = (x, y)

    def up(self):
        pass

    def down(self):
        self.clicks.append(self.at)
        if self.fails:
            raise agent.PlaywrightError("Mouse.click: Target page, context or browser has been closed")


def asked(**changed):
    return {"url": StillPage.url, "box": list(BOX), "element": SEEN, "mark": sight.digest(b"crop"), "words_mark": sight.digest("Welcome"), **changed}


def test_the_middle_of_the_box_is_clicked_once(monkeypatch):
    page = StillPage(monkeypatch)
    assert sight.click(page, asked()) == "nothing"
    assert page.clicks == [(150, 130)]


@pytest.mark.parametrize("changed", [{"url": "https://sight.example/other"}, {"box": [700, 100, 801, 160]}, {"box": [100, -1, 200, 40]},
                                     {"element": {**SEEN, "label": "Pay"}}, {"mark": "other"},
                                     {"element": {**SEEN, "address": "https://sight.example/buy-now"}}])
def test_anything_different_from_what_was_looked_at_is_not_clicked(monkeypatch, changed):
    page = StillPage(monkeypatch)
    with pytest.raises(ValueError, match="nothing was clicked"):
        sight.click(page, asked(**changed))
    assert page.clicks == []


def test_a_page_that_moves_on_while_the_spot_is_read_again_is_not_clicked(monkeypatch):
    page = StillPage(monkeypatch)

    def moves_on(moved, box):
        moved.url = "https://sight.example/other"
        return dict(SEEN), b"crop"
    monkeypatch.setattr(sight, "what_is_at", moves_on)
    with pytest.raises(ValueError, match="another page"):
        sight.click(page, asked())
    assert page.clicks == []


@pytest.mark.parametrize("words", ["Welcome, you will be charged", "", None])
def test_words_that_changed_since_they_were_judged_hold_a_click_nobody_agreed_to(monkeypatch, words):
    page = StillPage(monkeypatch)
    page.words = words
    with pytest.raises(ValueError, match="nothing was clicked"):
        sight.click(page, asked())
    assert page.clicks == []
    assert sight.click(page, asked(words_mark=sight.AGREED_TO)) == "nothing"
    assert len(page.clicks) == 1


class PageThatLosesTheFirstMoves:
    def __init__(self, lost):
        self.mouse, self.lost, self.moves = self, lost, 0

    def move(self, x, y):
        self.moves += 1

    def wait_for_timeout(self, milliseconds):
        pass

    def send(self, method, given):
        return {"result": {"objectId": "heard", "value": self.moves > self.lost}}


@pytest.mark.parametrize("lost, is_reached", [(0, True), (3, True), (sight.MOST_MOVES, False)])
def test_the_mouse_is_moved_until_the_thing_itself_feels_it(monkeypatch, lost, is_reached):
    page = PageThatLosesTheFirstMoves(lost)
    monkeypatch.setattr(sight, "spot_at", lambda page, x, y: contextlib.nullcontext(sight.Spot(page, "held", 1, [])))
    assert sight.is_reached_by_the_mouse(page, 5, 5) is is_reached
    assert page.moves == min(lost + 1, sight.MOST_MOVES)


def test_a_spot_the_mouse_does_not_reach_is_not_clicked(monkeypatch):
    page = StillPage(monkeypatch)
    page.is_reached = False
    with pytest.raises(ValueError, match="nothing was clicked"):
        sight.click(page, asked())
    assert page.clicks == []


def test_a_thing_that_changes_when_the_mouse_moves_over_it_is_not_clicked(monkeypatch):
    page = StillPage(monkeypatch)

    def changes_it(moved, x, y):
        moved.found = {**SEEN, "label": "Pay"}
        return True
    monkeypatch.setattr(sight, "is_reached_by_the_mouse", changes_it)
    with pytest.raises(ValueError, match="changed since"):
        sight.click(page, asked())
    assert page.clicks == []


@pytest.mark.parametrize("change", [{"found": {**SEEN, "label": "Pay"}}, {"found": {**SEEN, "site": "elsewhere.example"}}, {"words": "Pay now"},
                                    {"url": "https://sight.example/other"}])
def test_what_changes_under_the_very_last_move_is_not_pressed(monkeypatch, change):
    page = StillPage(monkeypatch)
    moved = page.move

    def changes_after_it(x, y):
        moved(x, y)
        vars(page).update(change)
    page.move = changes_after_it
    with pytest.raises(ValueError, match="nothing was clicked"):
        sight.click(page, asked())
    assert page.clicks == []


class FramesOfAPage:
    def __init__(self, separate_error=""):
        self.main_frame, self.frames, self.context, self.separate_error = "top", ["top", "inner"], self, separate_error
        self.trees = {id(self): {"nodeName": "BODY"}, id("inner"): with_root(field(), "closed")}

    def new_cdp_session(self, part):
        if part == "inner" and self.separate_error:
            raise agent.PlaywrightError(self.separate_error)
        session = type("Session", (), {})()
        session.send = lambda method, given: {"root": self.trees[id(part)]}
        session.detach = lambda: None
        return session


def test_a_closed_field_in_a_frame_with_its_own_process_is_found():
    assert sight.hides_a_field(FramesOfAPage())
    assert not sight.hides_a_field(FramesOfAPage("This frame does not have a separate CDP session, it is a part of the parent frame's session"))
    with pytest.raises(agent.PlaywrightError):
        sight.hides_a_field(FramesOfAPage("Target closed"))


def seen_through(corners, across, down):
    x0, y0, x1, y1, x2, y2, x3, y3 = corners
    top = (x0 + (x1 - x0) * across, y0 + (y1 - y0) * across)
    bottom = (x3 + (x2 - x3) * across, y3 + (y2 - y3) * across)
    return top[0] + (bottom[0] - top[0]) * down, top[1] + (bottom[1] - top[1]) * down


@pytest.mark.parametrize("corners", [(0, 0, 200, 0, 200, 100, 0, 100), (25, 25, 225, 25, 225, 125, 25, 125), (300, 20, 300, 420, 100, 420, 100, 20),
                                     (10, 10, 210, 60, 230, 160, 30, 110)])
def test_a_point_is_mapped_into_a_moved_scaled_turned_or_slanted_frame(corners):
    for across, down in ((0, 0), (0.25, 0.5), (0.9, 0.1)):
        assert sight.inside_corners(corners, *seen_through(corners, across, down)) == pytest.approx((across, down))


def test_a_point_of_a_frame_is_mapped_out_to_the_page_and_back():
    for corners in ((25, 25, 225, 25, 225, 125, 25, 125), (300, 20, 300, 420, 100, 420, 100, 20), (10, 10, 210, 60, 230, 160, 30, 110), (0, 0, 200, 20, 180, 90, 10, 100)):
        assert sight.inside_corners(corners, *sight.outside_corners(corners, 0.25, 0.5)) == pytest.approx((0.25, 0.5))


def test_a_frame_without_any_size_has_no_inside():
    with pytest.raises(ValueError, match="nothing was clicked"):
        sight.inside_corners((5, 5) * 4, 5, 5)


def test_a_click_that_ends_in_an_error_is_never_reported_as_not_clicked_nor_done_twice(monkeypatch):
    page = StillPage(monkeypatch)
    page.fails = True
    assert sight.click(page, asked()) == "unclear"
    assert len(page.clicks) == 1


@pytest.mark.parametrize("holding", [None, "top", "inner"])
def test_a_secret_field_in_any_frame_of_the_page_is_told(monkeypatch, holding):
    page = FakeContext(1).pages[0]
    monkeypatch.setattr(sight, "frames_apart", lambda page: ["top", "inner"])
    monkeypatch.setattr(agent, "blocked_reason", lambda *_: "")
    monkeypatch.setattr(agent, "may_hold_secrets", lambda part: part == holding)
    monkeypatch.setattr(sight, "point", lambda page, args: {"element": SEEN})
    assert agent.Browser().by_sight(page, sight.POINT, {})["asks_for_secrets"] is (holding is not None)


def test_a_page_that_needs_a_person_is_never_photographed(monkeypatch):
    browser = agent.Browser()
    page = FakeContext(1).pages[0]
    monkeypatch.setattr(agent, "blocked_reason", lambda *_: "bot check (CAPTCHA or human verification)")
    monkeypatch.setattr(sight, "look", lambda page: pytest.fail("a picture was made"))
    for action in sight.ACTIONS:
        assert browser.by_sight(page, action, json.loads('{"target": "Continue"}'))["blocked"].startswith("bot check")
