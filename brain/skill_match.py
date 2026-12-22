import skill_words


def tools_of(skill: dict) -> list[str]:
    return [step["tool"] for step in skill["steps"]]


def distance(asked: skill_words.Asked, skill: dict) -> int:
    return len(set(asked.topics) ^ set(skill["topics"]))


def fitting(said: str, skills: list[dict]) -> list[dict]:
    asked = skill_words.asked_in(said)
    if asked is None:
        return []
    fits = [skill for skill in skills if skill_words.fits(asked, tools_of(skill), skill["topics"])]
    return sorted(fits, key=lambda skill: distance(asked, skill))


def best(said: str, skills: list[dict]) -> dict | None:
    fits = fitting(said, skills) if skills else []
    if len(fits) > 1:
        asked = skill_words.asked_in(said)
        return fits[0] if distance(asked, fits[0]) < distance(asked, fits[1]) else None
    return fits[0] if fits else None
