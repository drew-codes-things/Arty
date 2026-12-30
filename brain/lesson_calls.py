import fail_cases
import known_tools
import tryout_tools

ASKS_THE_OWNER = "ask_user"
GIT_TOOL, GIT_DEFAULT = "research__git", "status"
GIT_LOOKS = tryout_tools.GIT_READS | {GIT_DEFAULT, "diff"}


def opens_an_acting_link(arguments: dict) -> bool:
    document = str(arguments.get("path_or_url") or "")
    address = arguments.get("url") or (document if tryout_tools.SCHEME in document else "")
    return not tryout_tools.opens_no_acting_link({"url": address})


def changes_something(call: dict) -> bool:
    name, arguments = call["name"], call["arguments"] if isinstance(call["arguments"], dict) else {}
    if name == ASKS_THE_OWNER:
        return False
    if name == GIT_TOOL:
        return str(arguments.get("action") or GIT_DEFAULT) not in GIT_LOOKS
    return name not in known_tools.ONLY_READS or opens_an_acting_link(arguments)


def fits(expected: dict, call: dict) -> bool:
    try:
        return fail_cases.call_fits(expected, call)
    except fail_cases.PatternTooSlow:
        return False


def extra_calls(expected: list[dict], calls: list[dict]) -> list[dict]:
    fitting = [[place for place, wanted in enumerate(expected) if fits(wanted, call)] for call in calls]
    taken_by: dict[int, int] = {}

    def finds_a_place(number: int, tried: set) -> bool:
        for place in fitting[number]:
            if place in tried:
                continue
            tried.add(place)
            if place not in taken_by or finds_a_place(taken_by[place], tried):
                taken_by[place] = number
                return True
        return False
    return [call for number, call in enumerate(calls) if not finds_a_place(number, set())]
