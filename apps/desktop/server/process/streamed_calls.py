import json
from collections import defaultdict, deque
from dataclasses import dataclass, replace

CUT_OFF_REASONS = frozenset({"length", "max_tokens"})
WITHHELD_REASONS = frozenset({"content_filter", "refusal"})
NO_ARGUMENTS = "{}"
BLANK_ARGUMENTS = frozenset({"", "null"})


def is_an_object(text: str) -> bool:
    if not text.rstrip().endswith("}"):
        return False
    try:
        return isinstance(json.loads(text), dict)
    except (ValueError, RecursionError):
        return False


def is_blank(arguments: str) -> bool:
    return arguments.strip() in BLANK_ARGUMENTS


def may_leave_out_arguments(reason) -> bool:
    return reason not in CUT_OFF_REASONS | WITHHELD_REASONS


def tools_needing_arguments(tools) -> frozenset[str]:
    functions = [tool["function"] for tool in tools or ()]
    return frozenset(function["name"] for function in functions if (function.get("parameters") or {}).get("required"))


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def arguments_text(value) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value) if value or value == {} else ""


@dataclass
class StreamedCall:
    index: int | None
    id: str = ""
    name: str = ""
    arguments: str = ""

    def is_unmarked(self) -> bool:
        return bool(self.name) and not self.id and self.index is None

    def has_no_mark_and_no_name(self) -> bool:
        return not self.name and not self.id and self.index is None

    def said(self) -> tuple[str, str]:
        return self.name, self.arguments.strip()

    def meaning(self) -> tuple[str, str]:
        return self.name, NO_ARGUMENTS if is_blank(self.arguments) else self.arguments.strip()

    def is_whole(self) -> bool:
        return bool(self.name) and is_an_object(self.arguments)

    def has_no_arguments_yet(self) -> bool:
        return self.arguments.strip() == NO_ARGUMENTS or is_blank(self.arguments)

    def take(self, piece: "StreamedCall") -> None:
        self.id, self.name = self.id or piece.id, self.name or piece.name
        is_the_real_start = self.has_no_arguments_yet() and piece.arguments.strip()
        self.arguments = piece.arguments if is_the_real_start else self.arguments + piece.arguments

    def repeats(self, sent: "StreamedCall") -> bool:
        is_the_same_call = self.id == sent.id if sent.id else self.index == sent.index
        return is_the_same_call and self.said() == sent.said()

    def is_followed_by(self, piece: "StreamedCall") -> bool:
        if not piece.name or not self.name:
            return False
        may_go_on = self.index is not None and self.has_no_arguments_yet()
        return piece.name != self.name or bool(piece.arguments.strip()) and self.is_whole() and not may_go_on


def piece_from(sent) -> StreamedCall:
    if not isinstance(sent, dict):
        raise ValueError("a piece of a tool call isn't an object")
    function = sent.get("function") if isinstance(sent.get("function"), dict) else {}
    index = sent.get("index")
    return StreamedCall(index if type(index) is int else None, _text(sent.get("id")), _text(function.get("name")),
                        arguments_text(function.get("arguments")))


def by_what_they_say(calls) -> dict[tuple[str, str], deque[StreamedCall]]:
    alike = defaultdict(deque)
    for call in calls:
        alike[call.meaning()].append(call)
    return alike


class StreamedCalls:
    def __init__(self):
        self._calls: list[StreamedCall] = []
        self._mentioned_last: StreamedCall | None = None

    def add_event(self, sent) -> None:
        pieces = [piece_from(piece) for piece in sent]
        earlier = list(self._calls) if len(pieces) > 1 else []
        waiting, named_again = None, set()
        for position, piece in enumerate(pieces):
            if piece.is_unmarked() and (piece.is_whole() or is_blank(piece.arguments)):
                if waiting is None:
                    waiting = by_what_they_say(call for call in earlier if id(call) not in named_again)
                if waiting[piece.meaning()]:
                    self._mentioned_last = waiting[piece.meaning()].popleft()
                    named_again.add(id(self._mentioned_last))
                    continue
            if position and piece.is_unmarked():
                self._start(piece)
            else:
                self._add(piece)
                waiting = None

    def _start(self, piece: StreamedCall) -> None:
        self._calls.append(piece)
        self._mentioned_last = piece

    def _add(self, piece: StreamedCall) -> None:
        if piece.is_whole() and any(call.repeats(piece) for call in self._calls):
            return
        call = self._call_of(piece)
        if call is None:
            self._start(piece)
            return
        call.take(piece)
        self._mentioned_last = call

    def _call_of(self, piece: StreamedCall) -> StreamedCall | None:
        if piece.has_no_mark_and_no_name():
            return self._mentioned_last
        nearby = [call for call in self._calls if piece.index is None or call.index == piece.index]
        same_id = [call for call in nearby if piece.id and call.id == piece.id]
        if same_id:
            return same_id[-1]
        if not nearby or nearby[-1].is_followed_by(piece):
            return None
        is_another = bool(piece.id) and (bool(nearby[-1].id) or piece.index is None)
        return None if is_another else nearby[-1]

    def in_order(self) -> list[StreamedCall]:
        if any(call.index is None for call in self._calls):
            return list(self._calls)
        return sorted(self._calls, key=lambda call: call.index)

    def finished(self, may_be_blank: bool, needing_arguments: frozenset[str]) -> list[StreamedCall]:
        def settled(call: StreamedCall) -> StreamedCall:
            is_without = may_be_blank and call.name not in needing_arguments and is_blank(call.arguments)
            return replace(call, arguments=NO_ARGUMENTS) if is_without else call

        def one_call_from(pieces: list[StreamedCall]) -> tuple[StreamedCall, int]:
            whole, used, joined = settled(pieces[0]), 1, replace(pieces[0])
            for position, piece in enumerate(pieces[1:], 2):
                is_apart = piece.index is None or piece.index != joined.index or bool(piece.name and joined.name and piece.name != joined.name)
                if is_apart or settled(joined).is_whole() and settled(piece).is_whole():
                    break
                joined.take(piece)
                if settled(joined).is_whole():
                    whole, used = settled(joined), position
            return whole, used

        left, calls = self.in_order(), []
        while left:
            call, used = one_call_from(left)
            calls.append(call)
            left = left[used:]
            if not call.is_whole():
                return calls + left
        return calls
