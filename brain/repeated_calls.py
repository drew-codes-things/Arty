from dataclasses import dataclass, field

import auto_ask
import known_tools
import policy
import reply_rules

MOST_REPEATS = 3
MOST_LOOKS = 3
RUNS = 1
RUNS_AFTER_A_FAILURE = 2
ALREADY_MADE = (f"{reply_rules.NOT_RUN_AGAIN} this exact call was already made in this reply and its result is above. Use that result, try something "
                "different, or answer from what you have.")
CHANGES_BY_ITSELF = ("*browser_read", "*browser_look", "*browser_scroll", "*browser_back", "*chrome_*", "*_look", "*look_at_desktop",
                     "*read_screen_text", "*find_on_screen", "*read_terminal", "*_window", "*_windows", "*clipboard", "*_camera",
                     "*_status", "*pufferpanel_servers", "desktop_notifications", "list_tasks", "time__*",
                     "quiz_*", "sequential_thinking__*")
REPEATED_ON_PURPOSE = ("*click*", "*press*", "*type*", "*key*", "*scroll*", "*mouse*", "*run_command", "*volume", "*brightness", "*media",
                       "*undo*", "*_play", "command_output")


@dataclass
class CallsMade:
    runs: dict = field(default_factory=dict)
    failed: set = field(default_factory=set)
    results: dict = field(default_factory=dict)
    watched: set = field(default_factory=set)
    repeated: str = ""
    repeats: int = 0

    def most_runs(self, name: str, key: str) -> int:
        if policy.matches(name, CHANGES_BY_ITSELF):
            return MOST_LOOKS
        return RUNS_AFTER_A_FAILURE if key in self.failed else RUNS

    def is_a_repeat(self, name: str, arguments: dict) -> bool:
        if policy.matches(name, REPEATED_ON_PURPOSE):
            return False
        key = auto_ask.call_key(name, arguments)
        is_repeated = self.runs.get(key, 0) >= self.most_runs(name, key)
        if is_repeated:
            self.repeats += 1
            self.repeated = key
        return is_repeated

    def note(self, name: str, arguments: dict, has_failed: bool, result: str = "") -> None:
        key = auto_ask.call_key(name, arguments)
        if name not in known_tools.ONLY_READS:
            self.runs = {key: self.runs.get(key, 0)}
        if policy.matches(name, CHANGES_BY_ITSELF):
            self.watched.add(key)
            self.runs[key] = self.runs.get(key, 0) if self.results.get(key, result) == result else 0
        self.runs[key] = self.runs.get(key, 0) + 1
        self.results[key] = result
        if has_failed:
            self.failed.add(key)
        else:
            self.start_counting_again(key)

    def start_counting_again(self, key: str) -> None:
        if key != self.repeated:
            self.repeats = 0
        self.runs = {made: runs for made, runs in self.runs.items() if made == key or made not in self.watched}

    def has_repeated_too_often(self) -> bool:
        return self.repeats >= MOST_REPEATS
