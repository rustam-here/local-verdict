"""Task packs: a folder with pack.toml + tasks.jsonl (+ optional grader.py).

pack.toml
    name = "contacts-mini"          # kebab-case, unique
    version = "0.1.0"               # bump when tasks or grading change: results are not comparable across versions
    description = "..."
    kind = "generate"               # generate: one model call; agent: tool loop, needs tools.py with tools()
    grader = "json_fields"          # built-in name, or "grader.py" with a function grader() -> Scorer
    system = "..."                  # system prompt, same for every model
    visibility = "public"           # private packs never go to cloud models or to the public site
    attachments = "text"            # tasks with "files": give them as converted text, or "image" (page images)
    requires = ["vision"]           # model capabilities the pack needs; other models skip it
    group_by = "template"           # metadata key of tasks that come from one template: statistics treat
                                    # tasks of a group as alike, not independent (default: every task alone)
    [limits]                        # optional, per task
    time = 300
    max_tokens = 3000
    messages = 40                   # agent packs: message limit per task

tasks.jsonl: one object per line:
    {"id": "...", "input": "...", "target": "...", "oracle": "...?", "cheats": ["..."]?, "metadata": {"world": {...}?}}
`oracle` must pass the grader (defaults to target); every entry in `cheats` must fail. Both used by `pack check`.
Agent packs put the task's observable world in metadata.world (see local_verdict.agent).
"""

import hashlib
import importlib.util
import json
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from inspect_ai import Task
from inspect_ai.agent import AgentSubmit, react
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import (
    ChatMessage,
    ChatMessageSystem,
    ChatMessageUser,
    Content,
    ContentImage,
    ContentText,
    GenerateConfig,
)
from inspect_ai.scorer import Scorer
from inspect_ai.solver import Generate, Solver, TaskState, generate, solver
from inspect_ai.tool import Tool

from .. import documents
from ..agent import load_world
from ..graders import BUILTIN
from ..paths import user_config_dir

KINDS = {"generate", "agent"}
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class PackError(ValueError):
    pass


@solver
def pack_system(text: str) -> Solver:
    """The pack's system prompt, unless the task brought its own."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        if not any(m.role == "system" for m in state.messages):
            state.messages.insert(0, ChatMessageSystem(content=text))
        return state

    return solve


# one-line `category = ...` / `tags = [...]` entries are left out of the fingerprint, so regrouping never hides results
PRESENTATION = re.compile(rb"^(?:category|tags)[ \t]*=.*\n", flags=re.M)


def presets() -> list[dict[str, Any]]:
    """Typical mixes of packs for the "best set" view, from the first presets.toml found next to the packs."""
    for base in search_dirs():
        f = base / "presets.toml"
        if f.is_file():
            data = tomllib.loads(f.read_text(encoding="utf-8"))
            return [
                {"id": p["id"], "title": p["title"], "description": p.get("description", ""), "packs": list(p["packs"])}
                for p in data.get("preset", [])
            ]
    return []


def categories() -> list[dict[str, str]]:
    """The categories packs are shown in, in order, from the first categories.toml found next to the packs."""
    for base in search_dirs():
        f = base / "categories.toml"
        if f.is_file():
            data = tomllib.loads(f.read_text(encoding="utf-8"))
            return [
                {"id": c["id"], "title": c["title"], "description": c.get("description", "")}
                for c in data.get("category", [])
            ]
    return []


@dataclass
class Pack:
    path: Path
    name: str
    version: str
    description: str
    kind: str
    grader: str
    system: str
    visibility: str
    limits: dict[str, Any]
    tasks: list[dict[str, Any]] = field(repr=False)
    group_by: str | None = None
    attachments: str = "text"
    requires: list[str] = field(default_factory=list)
    category: str = ""  # where the pack is shown (packs/categories.toml); not part of the fingerprint
    tags: list[str] = field(default_factory=list)
    _fingerprint: str | None = field(default=None, repr=False, compare=False)

    def group_of(self, task: dict[str, Any]) -> str:
        meta = task.get("metadata", {})
        return str(meta.get(self.group_by, task["id"])) if self.group_by else str(task["id"])

    @property
    def private(self) -> bool:
        return self.visibility == "private"

    def fingerprint(self) -> str:
        """Hash of the pack as loaded. Computed once: editing files while a run is going must not change what
        that run records (a run keeps the tasks it loaded)."""
        if self._fingerprint is None:
            self._fingerprint = self._compute_fingerprint()
        return self._fingerprint

    def _compute_fingerprint(self) -> str:
        h = hashlib.sha256()
        names = ["pack.toml", "tasks.jsonl", "grader.py", "tools.py"]
        names += sorted({f for t in self.tasks for f in t.get("files", [])})
        for name in names:
            f = self.path / name
            if f.is_file():
                data = f.read_bytes()
                if name == "pack.toml":  # category and tags only decide where the pack is shown
                    data = PRESENTATION.sub(b"", data)
                elif name.endswith(".py"):  # the project was renamed; an import of it is not a change of the pack
                    data = data.replace(b"local_verdict", b"local_ai_eval")
                h.update(name.encode() + b"\0" + data)
        return h.hexdigest()[:16]

    def _module(self, filename: str):
        module_path = self.path / filename
        name = f"lae_pack_{self.name.replace('-', '_')}_{module_path.stem}"
        spec = importlib.util.spec_from_file_location(name, module_path)
        if spec is None or spec.loader is None:
            raise PackError(f"{self.name}: cannot load {module_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def scorer(self) -> Scorer:
        if self.grader in BUILTIN:
            return BUILTIN[self.grader]()
        factory: Callable[[], Scorer] | None = getattr(self._module(self.grader), "grader", None)
        if factory is None:
            raise PackError(f"{self.name}: {self.grader} must define grader() -> Scorer")
        return factory()

    def tools(self) -> list[Tool]:
        factory: Callable[[], list[Tool]] | None = getattr(self._module("tools.py"), "tools", None)
        if factory is None:
            raise PackError(f"{self.name}: tools.py must define tools() -> list[Tool]")
        return factory()

    def _content(self, task: dict[str, Any]) -> str | list[Content]:
        """The user message: the task text, plus its files as text or as page images."""
        files = [self.path / f for f in task.get("files", [])]
        if not files:
            return task["input"]
        if self.attachments == "image":
            parts: list[Content] = [ContentText(text=task["input"])]
            for f in files:
                parts += [ContentImage(image=uri) for uri in documents.to_data_uris(f)]
            return parts
        blocks = [
            f"[file: {f.name} - converted to text with {documents.CONVERTERS.get(f.suffix, '?')}]\n"
            f"{documents.to_text(f)}"
            for f in files
        ]
        return task["input"] + "\n\n" + "\n\n".join(blocks)

    def _messages(self, task: dict[str, Any]) -> str | list[ChatMessage]:
        """Plain text input, or messages: a task may bring its own system prompt (instruction-priority tests need it),
        and images must sit inside a user message."""
        content = self._content(task)
        if not task.get("system") and isinstance(content, str):
            return content
        user = ChatMessageUser(content=content)
        return [ChatMessageSystem(content=task["system"]), user] if task.get("system") else [user]

    def samples(self, limit: int | None = None) -> list[Sample]:
        # a limited run (smoke) takes tasks spread evenly over the file, which is grouped by template
        if limit and limit < len(self.tasks):
            chosen = [self.tasks[i * len(self.tasks) // limit] for i in range(limit)]
        else:
            chosen = self.tasks
        return [
            Sample(
                id=t["id"],
                input=self._messages(t),
                target=t["target"],
                metadata={
                    **t.get("metadata", {}),
                    "pack": self.name,
                    "pack_version": self.version,
                    "group": self.group_of(t),
                },
            )
            for t in chosen
        ]

    def to_task(self, limit: int | None = None) -> Task:
        agent = self.kind == "agent"
        if agent:
            # keep submit() in the history so graders see the call; completion = the submitted answer only
            # a pack may define submit_tool() with typed fields instead of one JSON string
            custom = getattr(self._module("tools.py"), "submit_tool", None)
            submit = AgentSubmit(tool=custom() if custom else None, answer_only=True, keep_in_messages=True)
            solver = react(prompt=self.system or None, tools=self.tools(), submit=submit)
        else:
            solver = ([pack_system(self.system)] if self.system else []) + [generate()]
        return Task(
            name=self.name,
            dataset=MemoryDataset(self.samples(limit), name=self.name),
            setup=load_world() if agent else None,
            solver=solver,
            scorer=self.scorer(),
            config=GenerateConfig(max_tokens=int(self.limits.get("max_tokens", 3000))),
            time_limit=int(self.limits.get("time", 300)),
            message_limit=int(self.limits.get("messages", 40)) if agent else None,
            metadata={
                "pack": self.name,
                "pack_version": self.version,
                "pack_fingerprint": self.fingerprint(),
                "visibility": self.visibility,
            },
            version=0,
        )


def load(path: str | Path) -> Pack:
    root = Path(path)
    meta_file, tasks_file = root / "pack.toml", root / "tasks.jsonl"
    if not meta_file.is_file() or not tasks_file.is_file():
        raise PackError(f"{root}: a pack needs pack.toml and tasks.jsonl")
    try:
        meta = tomllib.loads(meta_file.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise PackError(f"{meta_file}: {e}") from None
    for key in ("name", "version", "grader"):
        if not meta.get(key):
            raise PackError(f"{meta_file}: missing '{key}'")
    if not NAME.match(meta["name"]):
        raise PackError(f"{meta_file}: name must be kebab-case, got '{meta['name']}'")
    kind = meta.get("kind", "generate")
    if kind not in KINDS:
        raise PackError(f"{meta_file}: kind must be one of {sorted(KINDS)}, got '{kind}'")
    visibility = meta.get("visibility", "public")
    if visibility not in ("public", "private"):
        raise PackError(f"{meta_file}: visibility must be public or private")
    if kind == "agent" and not (root / "tools.py").is_file():
        raise PackError(f"{meta_file}: agent packs need tools.py")
    grader = meta["grader"]
    if grader not in BUILTIN and not (root / grader).is_file():
        raise PackError(
            f"{meta_file}: grader '{grader}' is neither built-in ({', '.join(BUILTIN)}) nor a file in the pack"
        )

    attachments = meta.get("attachments", "text")
    if attachments not in ("text", "image"):
        raise PackError(f"{meta_file}: attachments must be text or image")
    tasks, seen = [], set()
    for n, line in enumerate(tasks_file.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            task = json.loads(line)
        except json.JSONDecodeError as e:
            raise PackError(f"{tasks_file}:{n}: {e}") from None
        for key in ("id", "input", "target"):
            if key not in task:
                raise PackError(f"{tasks_file}:{n}: missing '{key}'")
        missing = [f for f in task.get("files", []) if not (root / f).is_file()]
        if missing:
            raise PackError(f"{tasks_file}:{n}: missing files {missing}")
        if task["id"] in seen:
            raise PackError(f"{tasks_file}:{n}: duplicate id '{task['id']}'")
        seen.add(task["id"])
        tasks.append(task)
    if not tasks:
        raise PackError(f"{tasks_file}: no tasks")

    pack = Pack(
        path=root,
        name=meta["name"],
        version=str(meta["version"]),
        description=meta.get("description", ""),
        kind=kind,
        grader=grader,
        system=meta.get("system", ""),
        visibility=visibility,
        limits=dict(meta.get("limits", {})),
        tasks=tasks,
        group_by=meta.get("group_by"),
        attachments=attachments,
        requires=list(meta.get("requires", [])),
        category=str(meta.get("category", "")),
        tags=[str(t) for t in meta.get("tags", [])],
    )
    pack.fingerprint()  # fixed at load time
    return pack


def search_dirs() -> list[Path]:
    return [Path.cwd() / "packs", Path.cwd() / "examples" / "packs", user_config_dir() / "packs"]


def resolve(spec: str) -> Pack:
    """A path to a pack folder, or a pack name found in ./packs, ./examples/packs, ~/.config/<app>/packs."""
    if Path(spec).is_dir():
        return load(spec)
    for base in search_dirs():
        if (base / spec).is_dir():
            return load(base / spec)
    raise PackError(f"pack '{spec}' not found (looked in: {', '.join(str(d) for d in search_dirs())})")


TEMPLATE_TOML = """name = "{name}"
version = "0.1.0"
description = "Describe what this pack measures and why it matters to you."
kind = "generate"
grader = "exact"
system = "Answer with the final answer only."
visibility = "{visibility}"

[limits]
time = 120
max_tokens = 1000
"""

TEMPLATE_TASKS = [
    {"id": "example-1", "input": "What is 17 + 25?", "target": "42"},
    {"id": "example-2", "input": "Spell the word 'queue' backwards.", "target": "eueuq"},
    {"id": "example-3", "input": "Which is larger, 9.11 or 9.9? Answer with the number.", "target": "9.9"},
]


def scaffold(name: str, parent: Path, private: bool = False) -> Path:
    if not NAME.match(name):
        raise PackError(f"name must be kebab-case, got '{name}'")
    root = parent / name
    if root.exists():
        raise PackError(f"{root} already exists")
    root.mkdir(parents=True)
    (root / "pack.toml").write_text(
        TEMPLATE_TOML.format(name=name, visibility="private" if private else "public"), encoding="utf-8"
    )
    (root / "tasks.jsonl").write_text("".join(json.dumps(t) + "\n" for t in TEMPLATE_TASKS), encoding="utf-8")
    return root
