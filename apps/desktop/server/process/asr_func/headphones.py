import re

from process.tools import session

WORN = re.compile(r"head-?(?:phone|set)|ear-?(?:phone|bud|pod)|airpod|\bbuds\b", re.I)
SHARED_WITH_SPEAKERS = re.compile(r"speaker", re.I)
IN_ENGLISH = ("env", "LC_ALL=C", "pactl")
SINK_START = re.compile(r"^Sink #", re.M)
SINK_LINES = re.compile(r"^\s*(?:Active Port|device\.form_factor)\b.*$", re.M)


def _device_name():
    import sounddevice

    try:
        return str(sounddevice.query_devices(kind="output")["name"])
    except (AttributeError, KeyError, ValueError, sounddevice.PortAudioError):
        return ""


def _linux_output():
    if not session.have("pactl"):
        return ""
    name = session.run([*IN_ENGLISH, "get-default-sink"])
    for sink in SINK_START.split(session.run([*IN_ENGLISH, "list", "sinks"]) or ""):
        if name and re.search(rf"^\s*Name: {re.escape(name)}$", sink, re.M):
            return " ".join(SINK_LINES.findall(sink))
    return ""


def are_worn():
    return any(WORN.search(output) and not SHARED_WITH_SPEAKERS.search(output) for output in (_device_name(), _linux_output()))
