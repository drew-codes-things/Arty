import difflib
from dataclasses import dataclass

PREVIEW_CONTEXT_LINES = 2
MOST_COMPARED_LINES = 400


@dataclass(frozen=True)
class Merged:
    text: str | None
    conflicts: int

    @property
    def clean(self):
        return self.text is not None


def _shared_ends(first, second):
    limit = min(len(first), len(second))
    start = 0
    while start < limit and first[start] == second[start]:
        start += 1
    end = 0
    while end < limit - start and first[-1 - end] == second[-1 - end]:
        end += 1
    return start, end


def _middles(first, second):
    start, end = _shared_ends(first, second)
    return start, first[start:len(first) - end], second[start:len(second) - end]


def _is_too_long_to_compare(first, second):
    return len(first) > MOST_COMPARED_LINES or len(second) > MOST_COMPARED_LINES


def _opcodes(first, second):
    if _is_too_long_to_compare(first, second):
        return [("replace", 0, len(first), 0, len(second))]
    return difflib.SequenceMatcher(None, first, second, autojunk=False).get_opcodes()


def _changes(base, other):
    start, base_middle, other_middle = _middles(base, other)
    if not base_middle and not other_middle:
        return []
    return [(start + base_start, start + base_end, tuple(other_middle[other_start:other_end]))
            for tag, base_start, base_end, other_start, other_end in _opcodes(base_middle, other_middle)
            if tag != "equal"]


def _clash(first, second):
    return first != second and first[0] <= second[1] and second[0] <= first[1]


def _applied(base, changes):
    lines, at = [], 0
    for start, end, replacement in sorted(set(changes)):
        lines += base[at:start]
        lines += replacement
        at = end
    return "".join(lines + base[at:])


def merged(base, mine, theirs):
    base_lines, my_lines, their_lines = (text.splitlines(keepends=True) for text in (base, mine, theirs))
    my_changes, their_changes = _changes(base_lines, my_lines), _changes(base_lines, their_lines)
    conflicts = sum(1 for mine_change in my_changes for their_change in their_changes if _clash(mine_change, their_change))
    if conflicts:
        return Merged(None, conflicts)
    return Merged(_applied(base_lines, my_changes + their_changes), 0)


def _middle_lines(old_middle, new_middle):
    lines = []
    for tag, old_start, old_end, new_start, new_end in _opcodes(old_middle, new_middle):
        if tag == "equal":
            lines += [f" {line}" for line in old_middle[old_start:old_end]]
            continue
        lines += [f"-{line}" for line in old_middle[old_start:old_end]]
        lines += [f"+{line}" for line in new_middle[new_start:new_end]]
    return lines


def preview(name, now, then, most_lines):
    old, new = now.splitlines(), then.splitlines()
    start, old_middle, new_middle = _middles(old, new)
    if not old_middle and not new_middle:
        return f"{name}: no difference"
    after_middle = start + len(old_middle)
    lines = [f"--- {name} now", f"+++ {name} after", f"@@ from line {start + 1} @@"]
    lines += [f" {line}" for line in old[max(0, start - PREVIEW_CONTEXT_LINES):start]]
    lines += _middle_lines(old_middle, new_middle)
    lines += [f" {line}" for line in old[after_middle:after_middle + PREVIEW_CONTEXT_LINES]]
    if len(lines) <= most_lines:
        return "\n".join(lines)
    return "\n".join(lines[:most_lines] + [f"... ({len(lines) - most_lines} more lines)"])
