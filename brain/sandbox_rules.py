import contextvars
from dataclasses import dataclass, field
from typing import Callable

READ = "read"
WRITE = "write"
ADDRESS = "address"
ARGUMENT_KINDS = (READ, WRITE, ADDRESS)
PUBLIC_WEB = "any public web address"
DESKTOP_HOME = "~"
DESKTOP_TEMP = "/tmp"

confined_tools: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar("confined_tools", default=())


@dataclass(frozen=True)
class Named:
    label: str
    values: Callable[[], object]

    def resolved(self) -> list[str]:
        found = self.values()
        listed = [found] if isinstance(found, str) else list(found or ())
        return [str(value) for value in listed if str(value or "").strip()]


@dataclass(frozen=True)
class ToolPolicy:
    reads: tuple = ()
    writes: tuple = ()
    desktop_reads: tuple = ()
    desktop_writes: tuple = ()
    hosts: tuple = ()
    programs: tuple = ()
    arguments: dict = field(default_factory=dict)

    def __post_init__(self):
        unknown = sorted(kind for kind in self.arguments.values() if kind not in ARGUMENT_KINDS)
        if unknown:
            raise ValueError(f"a tool policy names unknown argument kinds: {', '.join(unknown)}")


def label_of(entry) -> str:
    return entry.label if isinstance(entry, Named) else str(entry)


def values_of(entry) -> list[str]:
    return entry.resolved() if isinstance(entry, Named) else [str(entry)]
