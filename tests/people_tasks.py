from dataclasses import replace

import people_set_answers
import people_set_deeds

SETS = {
    "finding out": people_set_answers.FINDING_OUT,
    "writing": people_set_deeds.WRITING,
    "planning": people_set_deeds.PLANNING,
    "reminders and lists": people_set_deeds.REMINDING,
    "mail and calendar": people_set_deeds.MAILING,
    "files and pictures": people_set_deeds.FILES,
    "home": people_set_deeds.HOUSEHOLD,
    "comparing prices": people_set_answers.SHOPPING,
    "learning": people_set_answers.LEARNING,
    "sums and money": people_set_answers.SUMS,
    "coding help": people_set_answers.CODING,
    "several steps": people_set_deeds.SEVERAL,
}
SITUATIONS = {group: tuple(tuple(replace(task, group=group) for task in wordings) for wordings in found) for group, found in SETS.items()}
TASKS = tuple(task for found in SITUATIONS.values() for wordings in found for task in wordings)
GROUPS = tuple(SITUATIONS)


def one_wording_each(tasks: list) -> list:
    names = list(dict.fromkeys(task.situation for task in tasks))
    kept = {}
    for place, name in enumerate(names):
        wordings = [task for task in tasks if task.situation == name]
        kept[name] = wordings[place % len(wordings)]
    return list(kept.values())


def part_of(tasks: list, part: int, parts: int) -> list:
    names = list(dict.fromkeys(task.situation for task in tasks))
    mine = set(names[part - 1::parts])
    return [task for task in tasks if task.situation in mine]
