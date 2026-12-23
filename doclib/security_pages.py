import gzip
import io
import json
import re
import tarfile
import zipfile
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

from doclib.convert import Page, Section, chunks_of, markdown_document, md_inline
from doclib.sources import CHEAT_SHEET_PAGE, CWE_PAGE, KEV_PAGE, NVD_PAGE, TOP_TEN_PAGE

FILE_NAMES = {"cheat-sheets": "cheat-sheets.tar.gz", "top-ten": "top-ten.tar.gz", "attack": "enterprise-attack.json",
              "cwe": "cwe.xml.zip", "nvd": "cves.json.gz", "kev": "known-exploited.json"}
MEGABYTE = 1024 * 1024
MOST_UNPACKED_BYTES = 1500 * MEGABYTE
MOST_XML_BYTES = 200 * MEGABYTE
MOST_PAGE_BYTES = 2 * MEGABYTE
MOST_ENTRY_CHARS = 50 * MEGABYTE
READ_CHARS = MEGABYTE
MALFORMED = (EOFError, KeyError, TypeError, AttributeError, IndexError, tarfile.TarError, zipfile.BadZipFile, zlib.error,
             ElementTree.ParseError, NotImplementedError)
CHEAT_SHEET_FILE = re.compile(r"^[^/]+/cheatsheets/([\w.-]+)\.md$")
TOP_TEN_FILE = re.compile(r"^[^/]+/(20\d\d)/docs/(?:en/)?(A\d\d_20\d\d-[\w-]+)\.md$")
CITATION = re.compile(r"\s*\(Citation: [^)]*\)")
SPACES = re.compile(r"\s+")
ITEM_SEPARATORS = " \t\r\n,"
NVD_FORMAT = "NVD_CVE"
FEED_FORMAT = re.compile(r'"format"\s*:\s*"([^"]*)"')
ATTACK_BUNDLE_TYPE = "bundle"
ATTACK_SOURCE = "mitre-attack"
ATTACK_KINDS = {"attack-pattern": "technique", "x-mitre-tactic": "tactic", "course-of-action": "mitigation"}
MITIGATES = "mitigates"
CVSS_VERSIONS = ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2")
FORBIDDEN_XML = ("<!DOCTYPE", "<!ENTITY")
MOST_REFERENCES = 8


def plain(text: str) -> str:
    return SPACES.sub(" ", text or "").strip()


def day_of(stamp: str) -> str:
    return (stamp or "")[:10]


def entry_page(title: str, url: str, dated: str, paragraphs: list[str]) -> Page:
    chunks = chunks_of([paragraph for paragraph in paragraphs if paragraph])
    sections = [Section(title, title if number == 1 else f"{title} (part {number})", "", chunk)
                for number, chunk in enumerate(chunks, start=1)]
    return Page(title, url, sections, dated=dated)


def labelled(label: str, values) -> str:
    kept = [value for value in values if value]
    return f"{label}: {', '.join(kept)}" if kept else ""


def tar_markdown(archive: Path, wanted: re.Pattern) -> Iterator[tuple[re.Match, str, str]]:
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            found = wanted.match(member.name)
            if not found or not member.isfile():
                continue
            if member.size > MOST_PAGE_BYTES:
                raise ValueError(f"{member.name} is {member.size} bytes, too large for a page")
            text = tar.extractfile(member).read().decode("utf-8", errors="replace")
            yield found, text, datetime.fromtimestamp(member.mtime, UTC).date().isoformat()


def cheat_sheet_pages(archive: Path) -> Iterator[Page]:
    for found, text, dated in tar_markdown(archive, CHEAT_SHEET_FILE):
        title, sections = markdown_document(text, found.group(0), {})
        yield Page(title, CHEAT_SHEET_PAGE.format(name=found.group(1)), sections, dated=dated)


def top_ten_pages(archive: Path) -> Iterator[Page]:
    for found, text, dated in tar_markdown(archive, TOP_TEN_FILE):
        title, sections = markdown_document(text, found.group(0), {})
        yield Page(title, TOP_TEN_PAGE.format(year=found.group(1), name=found.group(2)), sections, dated=dated)


def attack_reference(item: dict) -> tuple[str, str]:
    return next(((reference["external_id"], reference.get("url", "")) for reference in item.get("external_references", [])
                 if reference.get("source_name") == ATTACK_SOURCE), ("", ""))


def attack_text(text: str) -> str:
    return "\n\n".join(md_inline(plain(CITATION.sub("", paragraph))) for paragraph in (text or "").split("\n") if paragraph.strip())


def is_current(item: dict) -> bool:
    return not item.get("revoked") and not item.get("x_mitre_deprecated")


def mitigations_by_technique(items: list[dict]) -> dict[str, list[str]]:
    by_id = {item["id"]: item for item in items}
    found = {}
    for item in items:
        if item["type"] != "relationship" or item.get("relationship_type") != MITIGATES or not is_current(item):
            continue
        mitigation = by_id.get(item["source_ref"])
        if mitigation and is_current(mitigation):
            line = f"- {attack_reference(mitigation)[0]} {mitigation['name']}: {attack_text(item.get('description', ''))}"
            found.setdefault(item["target_ref"], []).append(line)
    return found


def attack_pages(bundle: Path) -> Iterator[Page]:
    if bundle.stat().st_size > MOST_UNPACKED_BYTES:
        raise ValueError(f"the bundle is over {MOST_UNPACKED_BYTES} bytes")
    opened = json.loads(bundle.read_text(encoding="utf-8"))
    if opened.get("type") != ATTACK_BUNDLE_TYPE:
        raise ValueError("the file isn't a STIX bundle")
    items = opened["objects"]
    mitigations = mitigations_by_technique(items)
    for item in items:
        number, url = attack_reference(item)
        if item["type"] not in ATTACK_KINDS or not number or not is_current(item):
            continue
        tactics = [phase["phase_name"] for phase in item.get("kill_chain_phases", [])]
        listed = mitigations.get(item["id"], [])
        yield entry_page(f"{number}: {item['name']}", url, day_of(item.get("modified", "")), [
            f"MITRE ATT&CK {ATTACK_KINDS[item['type']]} {number}, {item['name']}.", labelled("Tactics", tactics),
            labelled("Platforms", item.get("x_mitre_platforms", [])), attack_text(item.get("description", "")),
            "Detection: " + attack_text(item["x_mitre_detection"]) if item.get("x_mitre_detection") else "",
            "Mitigations:" if listed else "", *listed])


def catalogue_xml(archive: Path) -> str:
    with zipfile.ZipFile(archive) as packed:
        names = [name for name in packed.namelist() if name.endswith(".xml")]
        if len(names) != 1:
            raise ValueError(f"the archive holds {len(names)} XML files, not one")
        with packed.open(names[0]) as opened:
            data = opened.read(MOST_XML_BYTES + 1)
    if len(data) > MOST_XML_BYTES:
        raise ValueError(f"the XML is over {MOST_XML_BYTES} bytes")
    text = data.decode("utf-8")
    if any(forbidden in text for forbidden in FORBIDDEN_XML):
        raise ValueError("the XML declares its own document type or entities")
    return text


def text_in(element: ElementTree.Element | None) -> str:
    return plain(" ".join(element.itertext())) if element is not None else ""


def texts_at(weakness: ElementTree.Element, path: str) -> list[str]:
    return [text_in(found) for found in weakness.iterfind(path)]


def cwe_consequence(consequence: ElementTree.Element) -> str:
    scopes, impacts = texts_at(consequence, "{*}Scope"), texts_at(consequence, "{*}Impact")
    return f"- {', '.join(scopes)}: {', '.join(impacts)}. {text_in(consequence.find('{*}Note'))}".strip()


def cwe_mitigation(mitigation: ElementTree.Element) -> str:
    phases = ", ".join(texts_at(mitigation, "{*}Phase"))
    return f"- {phases or 'Any phase'}: {text_in(mitigation.find('{*}Description'))}"


def cwe_pages(archive: Path) -> Iterator[Page]:
    catalogue = ElementTree.fromstring(catalogue_xml(archive).encode("utf-8"))
    if not catalogue.tag.endswith("Weakness_Catalog"):
        raise ValueError("the XML isn't the weakness catalogue")
    for weakness in catalogue.iterfind("{*}Weaknesses/{*}Weakness"):
        number, name = weakness.attrib["ID"], weakness.attrib["Name"]
        history = weakness.find("{*}Content_History")
        dates = [] if history is None else [plain(found.text) for found in history.iter() if found.tag.endswith("_Date")]
        consequences = [cwe_consequence(found) for found in weakness.iterfind("{*}Common_Consequences/{*}Consequence")]
        mitigations = [cwe_mitigation(found) for found in weakness.iterfind("{*}Potential_Mitigations/{*}Mitigation")]
        yield entry_page(f"CWE-{number}: {name}", CWE_PAGE.format(number=number), day_of(max(dates, default="")), [
            text_in(weakness.find("{*}Description")), text_in(weakness.find("{*}Extended_Description")),
            "Consequences:" if consequences else "", *consequences, "Mitigations:" if mitigations else "", *mitigations])


def unpacked_text(archive: Path) -> Iterator[str]:
    with gzip.open(archive, "rb") as packed, io.TextIOWrapper(packed, encoding="utf-8") as opened:
        read = 0
        while text := opened.read(READ_CHARS):
            read += len(text)
            if read > MOST_UNPACKED_BYTES:
                raise ValueError(f"the feed unpacks to over {MOST_UNPACKED_BYTES} characters")
            yield text


def feed_items(archive: Path) -> Iterator[dict]:
    pieces, decoder = unpacked_text(archive), json.JSONDecoder()
    waiting = next(pieces, "")
    head, name, rest = waiting.partition('"vulnerabilities"')
    stated = FEED_FORMAT.search(head)
    if not name or stated is None or stated.group(1) != NVD_FORMAT:
        raise ValueError("the file isn't an NVD CVE feed")
    waiting, at = rest[rest.index("[") + 1:], 0
    while True:
        while at < len(waiting) and waiting[at] in ITEM_SEPARATORS:
            at += 1
        if waiting[at:at + 1] == "]":
            break
        try:
            item, at = decoder.raw_decode(waiting, at)
        except json.JSONDecodeError as error:
            more = next(pieces, "")
            if not more or len(waiting) - at > MOST_ENTRY_CHARS:
                raise ValueError("the feed holds an entry that never ends") from error
            waiting, at = waiting[at:] + more, 0
            continue
        yield item
    for _ in pieces:
        continue


def english(entries: list[dict]) -> list[str]:
    return [plain(entry["value"]) for entry in entries if entry.get("lang", "").startswith("en")]


def severity(metrics: dict) -> str:
    for version in CVSS_VERSIONS:
        for metric in metrics.get(version, []):
            score = metric["cvssData"]
            level = score.get("baseSeverity") or metric.get("baseSeverity", "")
            return f"Severity: {level} {score['baseScore']} (CVSS {score['version']}, {score['vectorString']})"
    return ""


def nvd_pages(archive: Path) -> Iterator[Page]:
    for item in feed_items(archive):
        cve = item["cve"]
        weaknesses = [name for weakness in cve.get("weaknesses", []) for name in english(weakness["description"])]
        references = [reference["url"] for reference in cve.get("references", [])][:MOST_REFERENCES]
        yield entry_page(cve["id"], NVD_PAGE.format(cve=cve["id"]), day_of(cve["lastModified"]), [
            f"{cve['id']}, published {day_of(cve['published'])}, last changed {day_of(cve['lastModified'])}, "
            f"NVD status: {cve.get('vulnStatus', 'not stated')}.",
            *english(cve["descriptions"]), severity(cve.get("metrics", {})),
            labelled("Weaknesses", dict.fromkeys(weaknesses)), labelled("References", references)])


def kev_pages(catalogue: Path) -> Iterator[Page]:
    if catalogue.stat().st_size > MOST_XML_BYTES:
        raise ValueError(f"the catalogue is over {MOST_XML_BYTES} bytes")
    for entry in json.loads(catalogue.read_text(encoding="utf-8"))["vulnerabilities"]:
        cve = entry["cveID"]
        yield entry_page(cve, KEV_PAGE.format(cve=cve), entry["dateAdded"], [
            f"{cve} is in the CISA catalogue of vulnerabilities known to be exploited, added {entry['dateAdded']}: "
            f"{plain(entry['vulnerabilityName'])} ({plain(entry['vendorProject'])} {plain(entry['product'])}).",
            plain(entry["shortDescription"]), f"Required action: {plain(entry['requiredAction'])}",
            f"Used in ransomware campaigns: {plain(entry.get('knownRansomwareCampaignUse', 'Unknown'))}"])


PARSERS = {"cheat-sheets": cheat_sheet_pages, "top-ten": top_ten_pages, "attack": attack_pages, "cwe": cwe_pages,
           "nvd": nvd_pages, "kev": kev_pages}


def security_pages(kind: str, file: Path) -> Iterator[Page]:
    try:
        yield from PARSERS[kind](file)
    except MALFORMED as error:
        raise ValueError(f"{file.name} isn't laid out as expected: {error!r}") from error


def refuse_unreadable(kind: str, file: Path):
    if not sum(1 for page in security_pages(kind, file) if page.sections):
        raise ValueError(f"{file.name} holds no entries")
