import ast
import functools
from pathlib import Path

BRAIN = Path(__file__).resolve().parents[1]
RUNS_A_TOOL = {("connections", "ToolHub.call"), ("native_calls", "run_native"), ("plugin_tools", "run")}
SETS_A_GUARD = {"leak_guard.watching", "leak_guard.set_to", "leak_guard.on_its_own", "leak_guard.agreed_call", "engine_guard.run_background"}
CARRIES_A_GUARD = SETS_A_GUARD | {"leak_guard.carrying", "outbound_watch.keeping_the_tool", "contextvars.copy_context"}
STARTS_A_THREAD = {"Thread", "Timer", "submit"}
WHOLE_MODULE = ""
REQUEST_CLASS, REQUESTS, REQUEST_METHODS = "Handler", "Handler.handle_one_request", "Handler.do_"

Node = tuple[str, str]


def assigned_names(statement: ast.AST) -> list[str]:
    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target] if isinstance(statement, ast.AnnAssign) else []
    return [part.id for target in targets for part in ast.walk(target) if isinstance(part, ast.Name)]


def names_of(statement: ast.AST) -> list[str]:
    if isinstance(statement, (ast.FunctionDef, ast.ClassDef)):
        return [statement.name]
    return assigned_names(statement) or [WHOLE_MODULE]


def mentions(tree: ast.AST, names: set[str]) -> bool:
    return any(isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and f"{node.value.id}.{node.attr}" in names for node in ast.walk(tree))


class Module:
    def __init__(self, path: Path):
        self.name = str(path.relative_to(BRAIN).with_suffix("")).replace("/", ".")
        self.tree = ast.parse(path.read_text(encoding="utf-8"))
        self.modules, self.imported = {}, {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                self.modules |= {name.asname or name.name: name.name for name in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.imported |= {name.asname or name.name: (node.module, name.name) for name in node.names}
        self.parts: dict[str, list[ast.AST]] = {}
        for statement in self.tree.body:
            for name in names_of(statement):
                self.parts.setdefault(name, []).append(statement)
            if isinstance(statement, ast.ClassDef):
                self.add_the_methods_of(statement)

    def add_the_methods_of(self, kind: ast.ClassDef) -> None:
        methods = [part for part in kind.body if isinstance(part, ast.FunctionDef)]
        self.parts[kind.name] = [part for part in kind.body if part not in methods] + [ast.Expr(ast.Name(f"{kind.name}.{part.name}")) for part in methods]
        for method in methods:
            named = {node.attr for node in ast.walk(method) if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self"}
            others = [ast.Expr(ast.Name(f"{kind.name}.{part.name}")) for part in methods if part.name in named]
            self.parts[f"{kind.name}.{method.name}"] = [method, *others]

    def meant_by(self, node: ast.AST) -> Node | None:
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in self.modules:
            return self.modules[node.value.id], node.attr
        if not isinstance(node, ast.Name):
            return None
        return self.imported.get(node.id) or ((self.name, node.id) if node.id in self.parts else None)

    @functools.cached_property
    def uses(self) -> dict[Node, set[Node]]:
        return {(self.name, name): set().union(*map(self.used_in, trees)) - {(self.name, name)} for name, trees in self.parts.items()}

    @functools.cached_property
    def guarded(self) -> set[Node]:
        return {(self.name, name) for name, trees in self.parts.items() if any(mentions(tree, SETS_A_GUARD) for tree in trees)}

    @functools.cached_property
    def threads(self) -> list[tuple[str, ast.AST, ast.Call]]:
        return [(name, tree, node) for name, trees in self.parts.items() for tree in trees for node in ast.walk(tree) if starts_a_thread(node)]

    def used_in(self, tree: ast.AST) -> set[Node]:
        return {meant for node in ast.walk(tree) if (meant := self.meant_by(node))}


def loaded() -> dict[str, Module]:
    paths = sorted((*BRAIN.glob("*.py"), *BRAIN.glob("local_addon/*.py")))
    return {module.name: module for module in map(Module, paths)}


class Ways:
    def __init__(self, modules: dict[str, Module], without: Node | None = None):
        self.modules, self.without = modules, without
        self.uses = {node: used for module in modules.values() for node, used in module.uses.items()}
        self.guarded = set().union(*(module.guarded for module in modules.values())) - {without}
        if ("brain", REQUESTS) in self.guarded:
            self.guarded |= {node for node in self.uses if node[0] == "brain" and (node[1] == REQUEST_CLASS or node[1].startswith(REQUEST_METHODS))}
        self.used_by: dict[Node, set[Node]] = {}
        for user, used in self.uses.items():
            for node in used:
                self.used_by.setdefault(node, set()).add(user)
        self.reaching = self.nodes_that_run_a_tool()

    def nodes_that_run_a_tool(self) -> set[Node]:
        reached, waiting = set(), list(RUNS_A_TOOL)
        while waiting:
            node = waiting.pop()
            if node in reached:
                continue
            reached.add(node)
            if node not in self.guarded:
                waiting += self.used_by.get(node, ())
        return reached - self.guarded

    def starts_without_a_guard(self) -> set[str]:
        return {".".join(node) for node in self.reaching if node[1] != WHOLE_MODULE
                and all(name == WHOLE_MODULE for _, name in self.used_by.get(node, ()))}

    def threads_without_a_guard(self) -> set[str]:
        return {f"{module.name}.{name}" for module in self.modules.values() for name, tree, call in module.threads
                if self.may_run_a_tool_bare(module, name, tree, call)}

    def may_run_a_tool_bare(self, module: Module, name: str, tree: ast.AST, call: ast.Call) -> bool:
        given = [*call.args, *(keyword.value for keyword in call.keywords)]
        if (module.name, name) != self.without and any(mentions(part, CARRIES_A_GUARD) for part in given):
            return False
        inner = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node is not tree and node.name in names_in(given)]
        if any(module.used_in(part) & self.reaching for part in (*given, *inner)):
            return True
        is_given_the_work = bool(names_in(given) & arguments_of(tree))
        return is_given_the_work and bool(self.used_by.get((module.name, name), set()) & self.reaching)


def starts_a_thread(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and (isinstance(node.func, ast.Attribute) and node.func.attr in STARTS_A_THREAD)


def names_in(trees: list[ast.AST]) -> set[str]:
    return {node.id for tree in trees for node in ast.walk(tree) if isinstance(node, ast.Name)}


def arguments_of(tree: ast.AST) -> set[str]:
    return {argument.arg for argument in (*tree.args.args, *tree.args.kwonlyargs)} if isinstance(tree, ast.FunctionDef) else set()
