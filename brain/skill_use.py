from dataclasses import dataclass

import agent_loop
import connections
import plugin_store
import policy
import skill_checks
import skill_match
import skill_shape
import skill_store

from native_tools import NATIVE_TOOLS

PAUSED = "a tool it needs isn't there just now"
NO_LONGER = '(My skill "{name}" no longer works: {reason}. I\'ve set it aside and did this the normal way.)'


@dataclass(frozen=True)
class Suggestion:
    note: str = ""
    outside: bool = False
    tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class Found:
    suggestion: Suggestion | None = None
    set_aside: str = ""


def offered_inputs(config: dict) -> dict:
    return skill_checks.offered_inputs(agent_loop.tools_for_turn(config, agent_loop.AgentRun(), False))


def offered_now() -> dict:
    connections.hub.refresh()
    return offered_inputs(connections.load_config())


def for_request(said: str, offered, has_a_file: bool) -> Found:
    ready = [skill for skill in skill_store.listed() if skill["state"] == skill_store.READY]
    resting = plugin_store.resting_skills() if ready else frozenset()
    skill = skill_match.best(said, [skill for skill in ready if skill["id"] not in resting])
    if skill is None or (skill_checks.needs_a_file(skill["steps"]) and not has_a_file):
        return Found()
    if reason := recheck(skill, offered()):
        return Found() if reason == PAUSED else Found(set_aside=NO_LONGER.format(name=skill["name"], reason=reason))
    skill_store.note_use(skill["id"])
    return Found(Suggestion(skill_shape.note_for(skill), skill["outside"], tuple(skill_match.tools_of(skill))))


def is_missing_for_now(tool: str) -> bool:
    hub = connections.hub
    is_known = tool in NATIVE_TOOLS or any(offered["function"]["name"] == tool for offered in hub.tools)
    return is_known or not hub.tools or hub.is_silent_about(tool)


def recheck(skill: dict, offered: dict) -> str:
    here = [step for step in skill["steps"] if step["tool"] in offered or not is_missing_for_now(step["tool"])]
    if reason := skill_checks.problem(here, offered):
        skill_store.set_aside(skill["id"], reason)
        return reason
    if len(here) < len(skill["steps"]):
        return PAUSED
    if skill["state"] == skill_store.SET_ASIDE:
        skill_store.bring_back(skill["id"])
    return ""


def groups_with(tools: tuple[str, ...], groups: dict) -> list[str]:
    return [name for name, group in groups.items() if any(policy.matches(tool, group.get("tools", [])) for tool in tools)]
