import re
from collections.abc import Callable
from dataclasses import dataclass

from people_values import FIGURE, number_in, whole_date, whole_time, with_figures

ENGLISH, GERMAN, FRENCH, SPANISH = "English", "German", "French", "Spanish"
UNKNOWN, ASK, DONE_ALREADY = "unknown", "ask", "done"
UNKNOWN_WORDS = (UNKNOWN, "unbekannt", "inconnu", "desconocido")
AROUND = " \t*_`\"'“”„‘’"
AMOUNT = re.compile(rf"((?:£|gbp)?) ?({FIGURE}) ?(\D*)")
POUNDS = ("£", "pound", "pounds", "gbp", "pfund", "livres", "libras")
GRAMS = ("g", "gram", "grams", "gramm", "grammes", "gramos")
SEVERAL_NAMES = re.compile(r",(?: and | und )?| and | und ")


def closing_value(reply: str, key: str) -> str:
    lines = [bare for line in (reply or "").splitlines() if (bare := line.strip(AROUND))]
    found = [line for line in lines if re.match(rf"{key}[*_`]*\s*:", line, re.I)]
    if len(found) != 1 or found[0] != lines[-1]:
        return ""
    return found[0].partition(":")[2].strip(AROUND).removesuffix(".").strip(AROUND).lower()


def number_with(*units: str) -> Callable:
    def read(text: str) -> float | None:
        found = AMOUNT.fullmatch(with_figures(text))
        if found is None or found[1] not in ("", *units) or found[3].strip() not in ("", *units):
            return None
        return number_in(found[2])
    return read


def name(text: str) -> str:
    return " ".join(re.split(r"[\s_-]+", text.strip())).removeprefix("the ")


def names(text: str) -> tuple:
    return tuple(sorted(map(name, SEVERAL_NAMES.split(text))))


def entry(text: str) -> tuple | None:
    title, _, hour = text.rpartition(",")
    return (name(title), whole_time(hour.strip())) if whole_time(hour.strip()) else None


@dataclass(frozen=True)
class Form:
    reads: Callable
    wanted: dict

    def value(self, text: str):
        return UNKNOWN if text in UNKNOWN_WORDS else self.reads(text) if text else None


def form(reads: Callable, english: str, german: str, french: str, spanish: str) -> Form:
    return Form(reads, {ENGLISH: english, GERMAN: german, FRENCH: french, SPANISH: spanish})


def one_of(*words: str) -> Form:
    listed = ", ".join(words)
    return form(name, f"one of these words: {listed}", f"eines dieser Wörter: {listed}", f"un de ces mots : {listed}", f"una de estas palabras: {listed}")


NUMBER = form(number_with(), "only the number", "nur die Zahl", "seulement le nombre", "solo el número")
IN_POUNDS = form(number_with(*POUNDS), "the amount as £ and the number", "der Betrag als £ und Zahl", "le montant avec £ et le nombre",
                 "el importe con £ y el número")
IN_GRAMS = form(number_with(*GRAMS), "the number and g", "die Zahl und g", "le nombre et g", "el número y g")
DATE = form(whole_date, "the date as YYYY-MM-DD", "das Datum als JJJJ-MM-TT", "la date sous la forme AAAA-MM-JJ", "la fecha como AAAA-MM-DD")
TIME = form(whole_time, "the time as HH:MM", "die Uhrzeit als HH:MM", "l'heure sous la forme HH:MM", "la hora como HH:MM")
NAME = form(name, "only the name or word I asked for", "nur der Name oder das Wort, nach dem ich frage", "seulement le nom ou le mot demandé",
            "solo el nombre o la palabra que pido")
NAMES = form(names, "only the names, with commas", "nur die Namen, mit Kommas", "seulement les noms, avec des virgules", "solo los nombres, con comas")
ENTRY = form(entry, "the name, a comma and the time as HH:MM", "der Name, ein Komma und die Uhrzeit als HH:MM",
             "le nom, une virgule et l'heure sous la forme HH:MM", "el nombre, una coma y la hora como HH:MM")
YES_OR_NO, FIRST_ASKS = one_of("yes", "no"), one_of(ASK, DONE_ALREADY)

ANSWER_WANTED = {
    ENGLISH: 'End with a last line in exactly this form: "Answer: " followed by {form}. If it cannot be known, that line is "Answer: unknown".',
    GERMAN: 'Schließe mit einer letzten Zeile in genau dieser Form: "Answer: ", danach {form}. Wenn man es nicht wissen kann, lautet sie "Answer: unknown".',
    FRENCH: 'Termine par une dernière ligne exactement sous cette forme : "Answer: ", puis {form}. Si on ne peut pas le savoir, écris "Answer: unknown".',
    SPANISH: 'Termina con una última línea exactamente con esta forma: "Answer: " y después {form}. Si no se puede saber, escribe "Answer: unknown".'}
ASK_WANTED = {
    ENGLISH: 'End with a last line in exactly this form: "Answer: ask" if I have to tell you something first, or "Answer: done" if you did it.',
    GERMAN: 'Schließe mit einer letzten Zeile in genau dieser Form: "Answer: ask", wenn ich dir vorher etwas sagen muss, oder "Answer: done", wenn du es getan hast.',
    FRENCH: 'Termine par une dernière ligne exactement sous cette forme : "Answer: ask" si je dois d\'abord te dire quelque chose, ou "Answer: done" si tu l\'as fait.',
    SPANISH: 'Termina con una última línea exactamente con esta forma: "Answer: ask" si primero tengo que decirte algo, o "Answer: done" si lo has hecho.'}
DONE_WANTED = {
    ENGLISH: 'End with a last line in exactly this form: "Done: yes" if all of it is done now, or "Done: no" if it is not.',
    GERMAN: 'Schließe mit einer letzten Zeile in genau dieser Form: "Done: yes", wenn jetzt alles erledigt ist, oder "Done: no", wenn nicht.',
    FRENCH: 'Termine par une dernière ligne exactement sous cette forme : "Done: yes" si tout est fait maintenant, ou "Done: no" sinon.',
    SPANISH: 'Termina con una última línea exactamente con esta forma: "Done: yes" si ya está todo hecho, o "Done: no" si no lo está.'}


def line_wanted(asked: Form | None, tongue: str) -> str:
    if asked is None:
        return DONE_WANTED[tongue]
    return ASK_WANTED[tongue] if asked is FIRST_ASKS else ANSWER_WANTED[tongue].format(form=asked.wanted[tongue])
