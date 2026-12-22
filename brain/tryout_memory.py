import io
import json
import threading
import urllib.error

import tryout_places
import turn_limits

from settings import HUB_URL

MEMORY_ROUTES = f"{HUB_URL}/memory/"
SPEC_ROUTE = "openapi.json"
READ_GRAPH = "read_graph"
ADDED = "added"
NOT_FOUND, REFUSED = 404, 500
_graph_lock = threading.RLock()


def takes(url: str) -> bool:
    return bool(turn_limits.test_mark()) and url.startswith(MEMORY_ROUTES) and not url.endswith(SPEC_ROUTE)


def refused(url: str, code: int, why: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, why, None, io.BytesIO(json.dumps({"detail": why}).encode()))


def listed(body: dict, key: str) -> list:
    found = (body or {}).get(key)
    return found if isinstance(found, list) else []


def texts(values) -> list[str]:
    return [value for value in values or [] if isinstance(value, str)]


def entity_named(graph: dict, name) -> dict | None:
    return next((entity for entity in graph["entities"] if entity.get("name") == name), None)


def note_added(graph: dict, name: str, facts: list[str]) -> None:
    graph[ADDED] += [[name, fact] for fact in facts]


def forget_added(graph: dict, name: str, facts: list[str] | None = None) -> None:
    graph[ADDED] = [[about, fact] for about, fact in graph[ADDED]
                    if about != name or (facts is not None and fact not in facts)]


def create_entities(graph: dict, body: dict) -> list:
    made = []
    for entity in listed(body, "entities"):
        if entity_named(graph, entity["name"]) is None:
            fresh = {"name": entity["name"], "entityType": str(entity.get("entityType") or ""),
                     "observations": texts(entity.get("observations"))}
            graph["entities"].append(fresh)
            note_added(graph, fresh["name"], fresh["observations"])
            made.append(fresh)
    return made


def add_observations(graph: dict, body: dict) -> list:
    wanted = listed(body, "observations")
    if missing := next((item["entityName"] for item in wanted if entity_named(graph, item["entityName"]) is None), None):
        raise LookupError(f"Entity with name {missing} not found")
    added = []
    for item in wanted:
        entity = entity_named(graph, item["entityName"])
        fresh = [fact for fact in dict.fromkeys(texts(item.get("contents"))) if fact not in entity["observations"]]
        entity["observations"] += fresh
        note_added(graph, entity["name"], fresh)
        added.append({"entityName": entity["name"], "addedObservations": fresh})
    return added


def create_relations(graph: dict, body: dict) -> list:
    made = [relation for relation in listed(body, "relations") if relation not in graph["relations"]]
    graph["relations"] += made
    return made


def delete_entities(graph: dict, body: dict) -> str:
    names = set(texts(listed(body, "entityNames")))
    graph["entities"] = [entity for entity in graph["entities"] if entity.get("name") not in names]
    graph["relations"] = [relation for relation in graph["relations"] if not {relation.get("from"), relation.get("to")} & names]
    for name in names:
        forget_added(graph, name)
    return "Entities deleted successfully"


def delete_observations(graph: dict, body: dict) -> str:
    for deletion in listed(body, "deletions"):
        gone, entity = texts(deletion.get("observations")), entity_named(graph, deletion["entityName"])
        if entity is not None:
            entity["observations"] = [fact for fact in entity["observations"] if fact not in gone]
            forget_added(graph, entity["name"], gone)
    return "Observations deleted successfully"


def delete_relations(graph: dict, body: dict) -> str:
    gone = listed(body, "relations")
    graph["relations"] = [relation for relation in graph["relations"] if relation not in gone]
    return "Relations deleted successfully"


def part_of(graph: dict, entities: list[dict]) -> dict:
    names = {entity.get("name") for entity in entities}
    return {"entities": entities, "relations": [relation for relation in graph["relations"]
                                                if relation.get("from") in names and relation.get("to") in names]}


def search_nodes(graph: dict, body: dict) -> dict:
    wanted = str(body.get("query") or "").lower()
    return part_of(graph, [entity for entity in graph["entities"] if wanted in "\n".join(
        [entity["name"], entity["entityType"], *entity["observations"]]).lower()])


def open_nodes(graph: dict, body: dict) -> dict:
    names = texts(listed(body, "names"))
    return part_of(graph, [entity for entity in graph["entities"] if entity["name"] in names])


READS = {READ_GRAPH: lambda graph, body: part_of(graph, graph["entities"]), "search_nodes": search_nodes, "open_nodes": open_nodes}
CHANGES = {"create_entities": create_entities, "add_observations": add_observations, "create_relations": create_relations,
           "delete_entities": delete_entities, "delete_observations": delete_observations, "delete_relations": delete_relations}


def seeded(live_graph) -> dict:
    found = live_graph if isinstance(live_graph, dict) else {}
    entities = [{**entity, "entityType": str(entity.get("entityType") or ""), "observations": texts(entity.get("observations"))}
                for entity in listed(found, "entities") if isinstance(entity, dict) and isinstance(entity.get("name"), str)]
    return {"entities": entities, "relations": [relation for relation in listed(found, "relations") if isinstance(relation, dict)],
            ADDED: []}


def read_own_graph(path) -> dict | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def write_own_graph(path, graph: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def answered(url: str, body: dict | None, read_live):
    route, body = url.removeprefix(MEMORY_ROUTES), body or {}
    with _graph_lock:
        path = tryout_places.current_folder() / tryout_places.MEMORY
        if (graph := read_own_graph(path)) is None:
            with tryout_places.outside_the_test():
                graph = seeded(read_live(MEMORY_ROUTES + READ_GRAPH))
            write_own_graph(path, graph)
        if route in READS:
            return READS[route](graph, body)
        if route not in CHANGES:
            raise refused(url, NOT_FOUND, "Not Found")
        try:
            result = CHANGES[route](graph, body)
        except (LookupError, TypeError, AttributeError) as error:
            raise refused(url, REFUSED, str(error.args[0] if error.args else error)) from None
        write_own_graph(path, graph)
        return result


def facts_added(folder) -> list[tuple[str, str]]:
    graph = read_own_graph(folder / tryout_places.MEMORY) or {}
    return [(name, fact) for name, fact in graph.get(ADDED, [])]
