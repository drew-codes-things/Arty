from html import escape

import machine_look
import setup_state

STYLE = """
:root { color-scheme: light dark; --edge: #8886; --control: #888; --main: #2f6f4f; --bad: #b3261e; }
body { font: 16px/1.5 system-ui, sans-serif; margin: 0 auto; max-width: 42rem; padding: 1.5rem 1rem 4rem; }
h1 { font-size: 1.5rem; }
h2 { font-size: 1.15rem; margin-top: 2rem; }
label { display: block; font-weight: 600; margin-top: 1rem; }
textarea, input:not([type=radio]):not([type=checkbox]) { box-sizing: border-box; font: inherit; padding: .55rem; width: 100%;
  border: 1px solid var(--control); border-radius: .4rem; background: transparent; color: inherit; }
fieldset { border: 1px solid var(--edge); border-radius: .5rem; margin: 1rem 0; }
.choice { display: flex; gap: .6rem; font-weight: 400; min-height: 2.75rem; padding: .6rem 0; box-sizing: border-box; margin-top: 0; }
.choice input { margin-top: .35rem; }
.trail a { color: inherit; display: inline-block; min-width: 2.75rem; padding: .7rem 0; }
.small { font-size: .9rem; opacity: .8; }
.bad { border-left: 4px solid var(--bad); padding-left: .8rem; }
.good { border-left: 4px solid var(--main); padding-left: .8rem; }
button { display: block; min-height: 2.75rem; font: inherit; padding: .6rem 1.2rem; margin-top: 1.5rem; border: 0; border-radius: .4rem; background: var(--main); color: #fff; }
code { overflow-wrap: anywhere; }
"""
STEPS = {"you": "You", "engine": "Engine", "model": "Model", "parts": "Parts", "finish": "Finish"}
FIT_WORDS = {
    machine_look.ON_THE_CARD: "fits on your card",
    machine_look.IN_MEMORY: "fits in memory only, so it will be slow",
    machine_look.TOO_BIG: "looks too big for this machine",
    machine_look.TOO_SMALL: f"below {machine_look.FEWEST_BILLIONS}B: easier to trick into a wrong action, so not advised",
    machine_look.NOT_KNOWN: "size not known",
}
MIB_PER_GIB = 1024
EXTRAS = ('<p class="small">This engine offers extra runtimes for some cards and very big models. Once Arty has started you can look at them '
          'in its apps, under <b>Extra runtimes</b> in Arty\'s settings.</p>')
NO_PARTS = "<p>Optional parts are not offered on this system yet.</p>"


def trail(step: str) -> str:
    names = list(STEPS)
    earlier = names[:names.index(step)]
    return " &rsaquo; ".join(f"<b>{name}</b>" if key == step else f'<a href="/setup/{key}">{name}</a>' if key in earlier else name
                             for key, name in STEPS.items())


def page(title: str, body: str, step: str = "") -> str:
    top = f'<p class="small trail">{trail(step)}</p>' if step else ""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title)}</title><link rel="stylesheet" href="/setup/style.css"></head>'
            f"<body>{top}<h1>{escape(title)}</h1>{body}</body></html>")


def trouble(text: str) -> str:
    return f'<p class="bad" role="alert">{escape(text)}</p>' if text else ""


def field(name: str, label: str, value: str = "", kind: str = "text", hint: str = "") -> str:
    told = f'<span class="small">{escape(hint)}</span>' if hint else ""
    return (f'<label for="{name}">{escape(label)}</label>'
            f'<input id="{name}" name="{name}" type="{kind}" value="{escape(value, quote=True)}" autocomplete="off">{told}')


def long_field(name: str, label: str, value: str, hint: str) -> str:
    return (f'<label for="{name}">{escape(label)}</label><textarea id="{name}" name="{name}" rows="5" autocomplete="off">{escape(value)}</textarea>'
            f'<span class="small">{escape(hint)}</span>')


def choice(name: str, value: str, label: str, is_chosen: bool, kind: str = "radio") -> str:
    checked = " checked" if is_chosen else ""
    return f'<label class="choice"><input type="{kind}" name="{name}" value="{escape(value, quote=True)}"{checked}><span>{label}</span></label>'


def group(title: str, choices: str) -> str:
    return f"<fieldset><legend>{escape(title)}</legend>{choices}</fieldset>"


def form(action: str, inside: str, button: str) -> str:
    return f'<form method="post" action="/setup/{action}">{inside}<button>{escape(button)}</button></form>'


def code_page(problem: str = "") -> str:
    inside = field("code", "Setup code", hint="Printed when Arty was installed. It works once.")
    lost = (f'<p class="small">No code, or it ran out? On the machine itself run <code>{escape(setup_state.own_command("setup"))}</code>, or with Docker '
            "<code>docker compose exec arty python3 brain/setup_code.py</code>.</p>")
    return page("Set up Arty", trouble(problem) + "<p>These pages set Arty up and then close.</p>" + form("code", inside, "Start") + lost)


def you_page(draft: dict, problem: str = "") -> str:
    inside = (field("name", "Your name", draft["name"], hint="What Arty calls you in its notes. This Arty has one owner: you.")
              + field("time_zone", "Time zone", draft["time_zone"], hint="Such as Europe/London")
              + long_field("crisis_help", "Help line", draft["crisis_help"],
                           "What Arty names when someone may be in danger. Change it to the numbers of your own country."))
    return page("About you", trouble(problem) + form("you", inside, "Next"), "you")


def engine_page(draft: dict, problem: str = "") -> str:
    is_online = draft["kind"] == "online"
    places = (choice("kind", "home", "On this machine or my home network", not is_online)
              + choice("kind", "online", "With an online service", is_online))
    key_hint = "A key is saved. Leave it empty to keep it." if draft["key"] else "Leave it empty if the engine has none."
    inside = (group("Where the model runs", places)
              + field("address", "Address", draft["address"], hint="Such as http://127.0.0.1:8080/v1. Any engine with an OpenAI-style address works.")
              + field("key", "Key", kind="password", hint=key_hint))
    online = ('<p class="small">An online service only gets the words you type in a chat. Your memories, files and private tools stay here, so '
              "an online model can do less than one at home.</p>")
    return page("The engine", trouble(problem) + form("engine", inside + online, "Look for models"), "engine")


def machine_words(machine: dict) -> str:
    cards = ", ".join(f"{card['name']} with {card['memory_mb'] // MIB_PER_GIB} GB" for card in machine.get("cards") or []) or "no graphics card found"
    billions, place = machine_look.largest_that_fits(machine)
    suits = (f"A model of up to about {billions}B at 4-bit {FIT_WORDS[place]}." if billions else
             f"A model of {machine_look.FEWEST_BILLIONS}B or more will not run well here: use another machine or an online service.")
    return f"This machine: {cards}, {machine.get('memory_mb', 0) // MIB_PER_GIB} GB of memory. {suits} These are estimates."


def model_label(model: dict, is_best: bool) -> str:
    fit = f" - {escape(FIT_WORDS[model['fit']])}" if model.get("fit") else ""
    return f"{escape(model['name'])}{fit}{' <b>(suggested)</b>' if is_best else ''}"


def model_page(draft: dict, models: list[dict], machine: dict | None, best: str, problem: str = "",
               has_extras: bool = False) -> str:
    chosen = draft["model"] if any(model["name"] == draft["model"] for model in models) else best
    listed = "".join(choice("model", model["name"], model_label(model, model["name"] == best), model["name"] == chosen) for model in models)
    about = f"<p>{escape(machine_words(machine))}</p>" if machine else ""
    inside = group("Model", listed) if listed else field("model", "Model name", draft["model"])
    inside += field("context_tokens", "Context window in tokens (optional)", draft["context_tokens"], "number",
                    "Set it if you started the engine with another window than 24576.")
    if draft["kind"] == "online":
        inside += (field("monthly_cap", "Most to spend in a month (optional)", draft["monthly_cap"], hint="Needs both prices below.")
                   + field("input_price", "Price per million tokens read", draft["input_price"])
                   + field("output_price", "Price per million tokens written", draft["output_price"]))
    else:
        inside += choice("vision", "yes", "This model can see pictures", draft["vision"], "checkbox")
    return page("The model", trouble(problem) + about + (EXTRAS if has_extras else "") + form("model", inside, "Test it"), "model")


def trial_words(trial: dict) -> str:
    tools = "It can use tools." if trial["tools"] else ("It did not use a tool when asked, so Arty can chat with it but not act for you. "
                                                        "Go back to pick another model, or carry on.")
    return f'<div class="good"><p>The model answered: {escape(trial["said"])}</p><p>{tools}</p></div>'


def part_label(part: dict) -> str:
    here = "already here" if part["is_here"] else f"size: {part['size'] or 'not known yet'}"
    return (f"<b>{escape(part['title'])}</b>: {escape(part['gives'])}<br>"
            f'<span class="small">{escape(here)}. Needs: {escape(", ".join(part["needs"]))}</span>')


def parts_page(trial: dict, parts: list[dict], by_hand, problem: str = "") -> str:
    offered = "".join(choice("parts", part["name"], part_label(part), part["is_wanted"] or part["is_here"], "checkbox") for part in parts)
    later = "".join(f"<li><b>{escape(part.title)}</b>: needs {escape(part.needs)} ({escape(part.guide)})</li>" for part in by_hand)
    return page("Optional parts", trouble(problem) + trial_words(trial) + form("parts", group("Optional parts", offered) if offered else NO_PARTS, "Next")
                + f"<h2>Set up by hand later</h2><ul>{later}</ul>", "parts")


def apps_choice(draft: dict) -> str:
    is_on = draft["settings_in_apps"] == "yes"
    told = ("<p>The iPhone app, the Android app and Arty Desktop can always show Arty's models, rules and connections. Changing them there "
            "only works if you allow it here, and so does downloading or removing models on the iPhone and in Arty Desktop. It takes Arty's own key, so anybody who has that key could do it too.</p>")
    return group("Changing Arty's settings from the apps", told + choice("settings_in_apps", "no", "Keep it off. This is the safe choice.", not is_on)
                 + choice("settings_in_apps", "yes", "Allow it", is_on)
                 + f'<p class="small">To change it later, run <code>{escape(setup_state.apps_command(setup_state.ON))}</code> on this machine, or the same with '
                   f"<code>{setup_state.OFF}</code>. No app and no chat can change it.</p>")


def finish_page(draft: dict, problem: str = "") -> str:
    where = "an online service" if draft["kind"] == "online" else "your own engine"
    rows = (("You", draft["name"]), ("Time zone", draft["time_zone"]), ("Engine", f"{where}, {draft['address']}"), ("Model", draft["model"]),
            ("Optional parts", ", ".join(draft["parts"]) or "none"))
    told = "".join(f"<li><b>{escape(name)}</b>: {escape(value)}</li>" for name, value in rows)
    return page("Ready to finish", trouble(problem) + f"<ul>{told}</ul>" + form("finish", apps_choice(draft), "Finish and start Arty"), "finish")


def parts_by_command(command: str) -> str:
    return f"<p>Run this on the machine:</p><ul><li><code>{escape(command)}</code></li></ul>"


def parts_in_docker(names: list[str]) -> str:
    return ("<p>On the machine, open a text editor and put this line in the file <code>.env</code> in the <code>install</code> folder, "
            "where the line with <code>ARTY_PYTHON_DIGEST</code> is. If a line there starts with <code>ARTY_PARTS</code> already, change that one:</p>"
            f"<ul><li><code>ARTY_PARTS={escape(' '.join(names))}</code></li></ul>"
            "<p>Then run this in that folder:</p><ul><li><code>docker compose up -d --build</code></li></ul>")


def done_page(app_key: str, address: str, how_to_add_parts: str) -> str:
    parts = f"<h2>Your optional parts</h2>{how_to_add_parts}" if how_to_add_parts else ""
    return page("Arty is starting", (
        "<p>These setup pages are closed now. Your key for the apps:</p>"
        f"<p><code>{escape(app_key)}</code></p>"
        "<p><b>Copy it before you leave: this is the only time this page shows it.</b> To see it again, run "
        f"<code>{escape(setup_state.own_command('key'))}</code> on the machine, or with Docker "
        "<code>docker compose exec arty python3 brain/setup_code.py key</code>.</p>"
        f'<p>Open <a href="/start">{escape(address)}/start</a> in a minute, paste the key and ask your first question. '
        "That page also shows how to connect your phone, Arty Desktop and starfire.</p>"
        f"{parts}<h2>Changing it later</h2><p><code>{escape(setup_state.own_command('setup'))}</code> opens these pages again with a new code. With Docker: "
        "<code>docker compose exec arty python3 brain/setup_code.py again</code>, then <code>docker compose restart arty</code>.</p>"))
