#!/usr/bin/env python3
"""cairn — a build system whose build targets are unknown facts.

THE KERNEL (schema rg: 2) is two persistent objects and two relations:

  Claim   a mathematical proposition. Unresolved -> a hole/`sorry`;
          established -> a reusable theorem. NOT different object types:
          today's open question is tomorrow's lemma.
  Route   a justified implication  AND(requires) => target. Its existence
          asserts the implication is valid; the body carries the argument.
          requires: [] asserts a COMPLETE DIRECT PROOF of the target.
  invalidates   an ESTABLISHED claim can invalidate routes (obstructions).
  refuted_by    an ESTABLISHED claim proves another claim false. The refuted
                claim and every route targeting or requiring it are disabled.
  goal: true    marks a claim as a TOP-LEVEL HUMAN GOAL. Pure metadata —
                no effect on compilation — but surfaced everywhere agents
                look (graph.json, FRONTIER.md, context packets, the site).

Everything else falls out:
  Solved(Q) = OR over routes into Q of AND over their requires.
  A reduction is a route with one prerequisite. An equivalence is two
  routes. A proof is a route with no prerequisites. No further ontology.

THE TWO TIERS:
  research/*.md          claims + routes (flat; `kind:` says which) — the
                         authoritative graph. Agents edit these DIRECTLY
                         with their normal tools; this CLI never writes them.
  research/artifacts/    substantial proof artifacts routes may cite.
  notes/                 the prose corpus: derivations, audits, dead ends,
                         session logs. Searchable and citable via
                         `artifacts:`, but never compiled — prose cannot
                         change research state, only a route and its proof.

THE CLI is read-only over canonical files and deliberately small —
twelve commands: check (compile+lint+dups, refreshes FRONTIER.md; alias:
build), preview (state delta vs HEAD), status (one-screen program
state), frontier (holes grouped by the goals they serve, necessity
first; --goal for one cone, --flat for the ungrouped list), why
(derivation if established; decomposition + why-it-matters if open),
context --budget (statement, derivation, routes, reusable claims, dead
space in one bounded packet), search [--notes|--similar] — several
queries sweep in one pass (alias: relevant = search --similar), impact,
lock/unlock (advisory TTL claims — identity-free: everyone is one
team), site [--serve], telemetry. Claims are scheduler state, never committed into
mathematical history.

INSTALLING INTO A PROJECT: copy this file into the repo and commit it.
Do not use a submodule or a package install — a submodule is empty in
every copy that is not a git clone (a "Download ZIP", a tarball, an
uploaded sandbox), and a package install needs a network. The file is
stdlib-only and self-locating, so a committed copy works everywhere the
repo goes, with no setup step for whoever opens it next.

AGENT ERGONOMICS (each of these exists because transcripts showed the
lack of it costing real work): line 1 of `why` is always
`<id> [STATUS] — …` so `| head -1` learns something; query commands
collapse graph warnings to one line (spam trains agents into
`2>/dev/null`, which then eats real errors — `check` prints them all);
every warning has to earn its line, so duplicate detection needs BOTH
wording overlap and a TF-IDF gate and never matches a claim against its
own negation, a detached lane is one counted line rather than one per
claim in it, and `A <=> B` is the kernel's equivalence, never a cycle;
`frontier` marks holes on EVERY live path to a goal with ★, prints the
claim-path each hole unblocks, warns when a goal has no route-tree at
all (that means route-finding, not lemma-proving), and annotates holes
that resisted prior locked attempts; `search` takes SEVERAL queries at
once because agents orient by probing concept after concept, and it
answers with each hit's compiled status — the one thing a text search
of the same files can never report.

MOMENTUM (the tool's job is to make continuing the default, not a
decision): `check` ends by printing what the change UNLOCKED — new
establishments, routes now one prerequisite from complete, fresh
invalidations, plan-cost movement at goals — because the person who just
placed a stone is the best-positioned to place the next one, and the
moment after a green check is when their context is fully loaded.
Naming a hole is not finishing it: a NEW open claim with no nonempty
`## Attempts` section (one attempted approach and where it dies, or one
line on why the attack is deferred) is a warning, and an error under
`--changed` — writing down where the obvious attack fails is where the
next one usually comes from. New open claims also print their nearest
ESTABLISHED neighbours: a fresh hole adjacent to proved claims is often
already decided by composing them, and only the author, right then, is
positioned to notice. `why` on an open claim prints the stakes both
ways (what establishing completes and cascades; what refuting
dead-ends), so a hole reads as a fork with two prizes. `frontier`,
`status` and FRONTIER.md flag holes that are the LAST missing
prerequisite of some route with ⚑.

Exit categories (stable, for agents): 0 ok, 2 policy findings
(duplicate candidates, new holes parked without an Attempts section),
3 already claimed, 4 invalid graph, 64 usage error, 1 runtime error
(unknown node, bad ttl). All query commands take --json, and with
--json every outcome — including errors — is a JSON envelope on stdout.

ROOT DISCOVERY: the project root is $CAIRN_ROOT if set, else the nearest
ancestor of the working directory containing a research/ directory, else
the nearest such ancestor of THIS FILE (so a copy committed into a repo
finds that repo from anywhere), else the working directory itself.

STATE: .cairn/ under the root holds what belongs to ONE COPY of the
project — the compile cache (cache/nodes.idx and cache/nodes-*.dat, plus
indexes for search; safe to delete) and the generated site. Leases and the
usage log belong to the PROGRAM, and so do the parses of committed files
that a fresh clone starts from, so they live once per project under
$XDG_STATE_HOME/cairn/<owner>-<repo> (from the git remote, the one string
every clone agrees on; the root commit when there is no remote; $CAIRN_STATE
to say so directly). Workers run in throwaway clones and worktrees: under
.cairn/ a lease is invisible to everyone it should warn, and the usage log
is discarded with the directory. Neither key exists in a zip, which has
nothing to share with, so there it stays local. Every telemetry row carries
which copy ran it, and $CAIRN_AGENT when a harness sets one.

SITE TITLE: the generated site is titled $CAIRN_SITE_TITLE if set, else
after the tool.  Set it to the name of the project the graph is about.

No third-party dependencies. Python 3.9+.
"""

import fcntl
import gc
import json
import os
import re
import resource
import struct
import sys
import time
import zlib
from array import array
from types import SimpleNamespace


class _Lazy:
    """A module imported when something first touches it. The ones below cost
    5-30 ms each, and a cached query needs almost none of them; with hundreds
    of agents asking, imports would be most of what the machine does. The
    first access puts the real module in this file's globals, so nothing after
    it pays for the detour. Writes go through too, or a test patching
    `cairn.subprocess.run` would patch only the stand-in."""

    def __init__(self, name):
        self.__dict__["_name"] = name

    def _load(self):
        module = globals()[self._name] = __import__(self._name)
        return module

    def __getattr__(self, attr):
        return getattr(self._load(), attr)

    def __setattr__(self, attr, value):
        setattr(self._load(), attr, value)

    def __delattr__(self, attr):
        delattr(self._load(), attr)


argparse = _Lazy("argparse")
html = _Lazy("html")
shutil = _Lazy("shutil")
sqlite3 = _Lazy("sqlite3")
subprocess = _Lazy("subprocess")
tempfile = _Lazy("tempfile")


def _project_above(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isdir(os.path.join(d, "research")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _find_root():
    # $CAIRN_ROOT wins; then the project the working directory sits in;
    # then the project THIS FILE sits in, so a copy committed into a repo
    # works from any directory with no launcher and no environment set.
    env = os.environ.get("CAIRN_ROOT")
    if env:
        return os.path.abspath(env)
    here = os.path.dirname(os.path.abspath(__file__))
    return _project_above(os.getcwd()) or _project_above(here) or os.getcwd()


REPO = _find_root()
RESEARCH_DIR = os.path.join(REPO, "research")
NOTES_DIR = os.path.join(REPO, "notes")
STATE_DIR = os.path.join(REPO, ".cairn")
CACHE_DIR = os.path.join(STATE_DIR, "cache")   # per checkout: derived, disposable
SITE_DIR = os.path.join(STATE_DIR, "site")     # per checkout: a build artifact
_SHARED = None


def _lock_publish(path, text):
    """Write a small state file so that no reader, and no crash, ever sees
    half of it. The name is unique per writer: many run at once."""
    tmp = f"{path}.{os.getpid()}.{time.time_ns()}.tmp"
    try:
        with open(tmp, "x", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def shared_dir():
    """Where state that is about the PROGRAM lives, rather than about one
    copy of it: leases and the usage log.

    Workers run in throwaway clones and worktrees. Kept under .cairn/, a
    lease is invisible to every worker it is supposed to warn, and the usage
    log is thrown away with the directory it was written in — which is how a
    project ends up with 83 commits of graph edits and no record that the
    tool was ever run. The git remote is the same string in every copy, so
    it names the program; the root commit does when there is no remote.
    Neither exists in a zip, and a zip has nothing to share with anyway.
    """
    global _SHARED
    if _SHARED:
        return _SHARED
    env = os.environ.get("CAIRN_STATE")
    if env:
        _SHARED = os.path.abspath(env)
        return _SHARED
    stamp = os.path.join(CACHE_DIR, "project-key")   # resolved once per checkout
    try:
        with open(stamp, encoding="utf-8") as f:
            key = f.read()
    except OSError:
        key = ""
    # "No key" is stamped as a bare newline. An empty file is a write that
    # never finished: believing it would put this worker's leases in a
    # directory nobody else looks at.
    if key:
        key = key.strip()
    else:
        r = _git("config", "--get", "remote.origin.url")
        m = re.search(r"([^/:]+)/([^/]+?)(?:\.git)?/?$",
                      r.stdout.strip()) if r.returncode == 0 else None
        if m:  # owner and name both, or two owners of a `docs` repo collide
            key = re.sub(r"[^a-z0-9]+", "-", f"{m[1]}-{m[2]}".lower()).strip("-")
        else:
            r = _git("rev-list", "--max-parents=0", "HEAD")
            if r.returncode == 0 and r.stdout.strip():
                key = r.stdout.split()[-1][:12]
        try:
            # (a clone without files is only read: no folder is made there)
            if os.path.isdir(CACHE_DIR) or os.path.isdir(RESEARCH_DIR):
                os.makedirs(CACHE_DIR, exist_ok=True)
                _lock_publish(stamp, key + "\n")
        except OSError:
            pass
    if not key:
        _SHARED = STATE_DIR      # no git: an isolated copy, nothing to share
        return _SHARED
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "state")
    _SHARED = os.path.join(base, "cairn", key)
    return _SHARED


def lock_dir():
    return os.path.join(shared_dir(), "locks")


def telemetry_path():
    path = os.path.join(shared_dir(), "telemetry.jsonl")
    legacy = os.path.join(STATE_DIR, "telemetry.jsonl")
    if path != legacy and not os.path.exists(path) and os.path.exists(legacy):
        try:  # carry this checkout's history into the shared log, once
            os.makedirs(shared_dir(), exist_ok=True)
            with open(legacy, "rb") as f:
                history = f.read()
            if history and not history.endswith(b"\n"):
                history += b"\n"
            # O_EXCL elects one carrier, and one append cannot overwrite or
            # split the lines other workers are adding at the same moment
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_EXCL, 0o666)
            try:
                os.write(fd, history)
            finally:
                os.close(fd)
        except OSError:
            pass
    return path

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
NON_NODE_FILES = {"README.md", "FRONTIER.md"}
KINDS = ("claim", "route")
CACHE_FORMAT = 3

__version__ = "2.16.0"

EXIT_OK, EXIT_DUP, EXIT_LEASE, EXIT_INVALID, EXIT_USAGE = 0, 2, 3, 4, 64

ALLOWED_KEYS = {
    "claim": {"rg", "id", "kind", "title", "root", "goal",
              "invalidates", "refuted_by", "distinct_from", "artifacts"},
    "route": {"rg", "id", "kind", "title", "target", "requires", "artifacts"},
}


def emit(args, payload, human, code=EXIT_OK):
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=1))
    else:
        print(human)
    return code


# ---------------------------------------------------------------------------
# Restricted-YAML frontmatter parser (scalars, inline/block lists, one
# nested map level). Anything fancier is an error, never a guess.
# ---------------------------------------------------------------------------

class FrontmatterError(Exception):
    def __init__(self, path, line, msg):
        super().__init__(f"{path}:{line}: {msg}")


_WORDS = {"": None, "null": None, "~": None, "true": True, "True": True,
          "false": False, "False": False}
_INT_RE = re.compile(r"-?\d+")
_KEY_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*):(.*)")
# one match per header line, so a count tells whether every line was understood
_LINE_RE = re.compile(r"^(?:([A-Za-z_][A-Za-z0-9_-]*):|[ \t]+- |[ \t]+"
                      r"([A-Za-z_][A-Za-z0-9_-]*):)(.*)$", re.M)


def _scalar(tok):
    tok = tok.strip()
    if tok in _WORDS:
        return _WORDS[tok]
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "\"'":
        return tok[1:-1]
    # \d and isdecimal() agree on every character, ASCII or not
    if tok[-1].isdecimal() and _INT_RE.fullmatch(tok):
        return int(tok)
    return tok


def _inline_list(tok):
    inner = tok.strip()[1:-1].strip()
    if not inner:
        return []
    if '"' not in inner and "'" not in inner:
        return [_scalar(x) for x in inner.split(",")]
    parts, cur, q = [], "", None
    for ch in inner:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q, cur = ch, cur + ch
        elif ch == ",":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [_scalar(x) for x in parts]


def parse_frontmatter(text, path):
    """(meta, body) of one document, or FrontmatterError with its line."""
    # The body is most of the file and the header is a few regular lines, so
    # find the closing fence without splitting the text. Whatever this path
    # does not recognise, including every error, is left to _parse_lines.
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        if end >= 0:
            # An earlier fence, one with whitespace around it, is no header
            # line, so _parse_header would refuse.
            meta = _parse_header(text[4:end])
            if meta is not None:
                return meta, text[end + 5:].strip("\n")
    return _parse_lines(text, path)


def _parse_header(head):
    """Meta of a header made only of `key: value`, `key:` + `  - item` and
    `key:` + `  sub: value` lines; None for anything else."""
    rows = _LINE_RE.findall(head)
    if not head or len(rows) != head.count("\n") + 1:
        return None
    meta, key, block = {}, None, None
    for top, sub, rest in rows:
        rest = rest.strip()
        if top:
            if key is not None:
                meta[key] = block
                key = block = None
            if top in meta:
                return None
            if not rest:
                key = top
                meta[key] = None
            elif rest[0] == "[":
                if rest[-1] != "]":
                    return None
                meta[top] = _inline_list(rest)
            elif rest[0] in "{|>&*":
                return None
            else:
                meta[top] = _scalar(rest)
        elif key is None:
            return None
        elif sub:
            if block is None:
                block = {}
            if (block.__class__ is not dict or sub in block or not rest
                    or (rest[0] == "[" and rest[-1] == "]")):
                return None
            block[sub] = _scalar(rest)
        else:
            if block is None:
                block = []
            if block.__class__ is not list or not rest:
                return None      # a bare dash is an error, not an empty item
            block.append(_scalar(rest))
    if key is not None:
        meta[key] = block
    return meta


def _parse_lines(text, path):
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise FrontmatterError(path, 1, "file must start with '---' frontmatter")
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        raise FrontmatterError(path, 1, "unterminated frontmatter")
    body = "\n".join(lines[end + 1:]).strip("\n")
    meta, i = {}, 1
    while i < end:
        raw, ln = lines[i], i + 1
        if not raw.strip() or raw.lstrip().startswith("#"):
            i += 1
            continue
        if raw.startswith((" ", "\t")):
            raise FrontmatterError(path, ln, f"unexpected indentation: {raw!r}")
        m = _KEY_RE.fullmatch(raw)
        if not m:
            raise FrontmatterError(path, ln, f"expected 'key: value', got {raw!r}")
        key, rest = m.group(1), m.group(2).strip()
        if key in meta:
            raise FrontmatterError(path, ln, f"duplicate key {key!r}")
        if rest:
            if rest.startswith("["):
                while not rest.endswith("]") and i + 1 < end:
                    i += 1
                    rest += " " + lines[i].strip()
                if not rest.endswith("]"):
                    raise FrontmatterError(path, ln, f"unterminated flow list for {key!r}")
                meta[key] = _inline_list(rest)
            elif rest.startswith(("{", "|", ">", "&", "*")):
                raise FrontmatterError(path, ln, f"unsupported YAML syntax: {rest!r}")
            else:
                meta[key] = _scalar(rest)
            i += 1
            continue
        items, sub, mode, j = [], {}, None, i + 1
        while j < end:
            r2, ln2 = lines[j], j + 1
            if not r2.strip():
                j += 1
                continue
            if not r2.startswith((" ", "\t")):
                break
            t = r2.strip()
            if t.startswith("- "):
                if mode == "map":
                    raise FrontmatterError(path, ln2, "mixed list and map")
                mode = "list"
                items.append(_scalar(t[2:]))
            else:
                m2 = _KEY_RE.fullmatch(t)
                if not m2 or mode == "list":
                    raise FrontmatterError(path, ln2, f"expected '- item' or 'sub: value', got {t!r}")
                mode = "map"
                sk, sr = m2.group(1), m2.group(2).strip()
                if sk in sub:
                    raise FrontmatterError(path, ln2, f"duplicate key {sk!r}")
                if sr.startswith("[") and sr.endswith("]"):
                    sub[sk] = _inline_list(sr)
                elif sr == "":
                    raise FrontmatterError(path, ln2, "nesting deeper than two levels")
                else:
                    sub[sk] = _scalar(sr)
            j += 1
        meta[key] = items if mode == "list" else (sub if mode == "map" else None)
        i = j
    return meta, body


# ---------------------------------------------------------------------------
# Loading + linting
# ---------------------------------------------------------------------------

_RELDIR = {}      # (directory, root) -> relative directory


def _relpath(path, root):
    """os.path.relpath, resolving each directory once instead of each file."""
    head, tail = os.path.split(path)
    rel = _RELDIR.get((head, root))
    if rel is None:
        rel = _RELDIR[head, root] = os.path.relpath(head or os.curdir, root)
    return tail if rel == os.curdir else os.path.join(rel, tail)


class Node:
    # Every command builds every node, so one that comes from the compile
    # cache starts with id, kind and title; `__getattr__` runs only for an
    # attribute that is not there yet, fetches it and stores it, after which
    # it is an ordinary attribute.
    _src = None
    _graph = None        # a restored Graph, which derives the two lists below
    status = None
    reachable = False

    def __init__(self, meta, body, path, kind, relroot):
        self.meta = meta
        self.body = body
        self.path = path
        self.relpath = _relpath(path, relroot)
        self.id = meta.get("id")
        self.kind = kind
        self.title = str(meta.get("title") or "(untitled)")
        self.status = None       # status_reasons, blocked_on: __getattr__
        self.reachable = False
        self.sig = None      # (name, mtime_ns, size, ino) of the file read

    def __getattr__(self, name):
        if name in ("status_reasons", "blocked_on"):
            value = ([] if self._graph is None
                     else self._graph._node_list(self.id, name))
        elif self._src is not None and name in ("meta", "body", "sig", "path",
                                                "relpath"):
            value = self._src.fetch(self, name)
        else:
            raise AttributeError(
                f"{type(self).__name__!r} object has no attribute {name!r}")
        setattr(self, name, value)
        return value

    def get_list(self, key):
        v = self.meta.get(key)
        return v if isinstance(v, list) else ([] if v is None else [v])


def prefetch_bodies(nodes):
    """Load many bodies with a few large reads; call before touching them."""
    waiting = {}
    for node in (nodes.values() if isinstance(nodes, dict) else nodes):
        src = getattr(node, "_src", None)
        if src is not None and "body" not in node.__dict__:
            waiting.setdefault(id(src), (src, []))[1].append(node)
    for src, wanted in waiting.values():
        src.load(wanted, "body")


def load_node_text(text, path, nodes, errors, relroot=REPO):
    """Parse and validate one source document (from disk or a git blob)."""
    rel = os.path.relpath(path, relroot)
    try:
        meta, body = parse_frontmatter(text, rel)
    except FrontmatterError as e:
        errors.append(("error", "frontmatter", str(e)))
        return
    kind = meta.get("kind")
    if kind not in KINDS:
        errors.append(("error", "kind", f"{rel}: kind must be claim|route, got {kind!r}"))
        return
    node = Node(meta, body, path, kind, relroot)
    nid = meta.get("id")
    if not isinstance(nid, str) or not ID_RE.match(nid):
        errors.append(("error", "id", f"{rel}: missing or malformed id (want a kebab-case slug), got {nid!r}"))
        return
    if os.path.splitext(os.path.basename(path))[0] != nid:
        errors.append(("error", "filename", f"{rel}: filename must equal id ({nid}.md)"))
        return
    if nid in nodes:
        errors.append(("error", "duplicate-id", f"{rel}: duplicate id {nid} (also {nodes[nid].relpath})"))
        return
    # (a route's title and version decide whether it may count as a proof, so
    # they belong to route_schema_errors)
    if kind != "route" and not meta.get("title"):
        errors.append(("error", "title", f"{rel}: missing title"))
    if kind != "route" and meta.get("rg") != 2:
        errors.append(("error", "schema", f"{rel}: missing or unsupported schema version (want 'rg: 2')"))
    nodes[nid] = node


def _read_source(path):
    """(text, raw bytes, stat) of one source file. The stat is None when the
    file may still differ from what was read without its signature showing
    it: it changed during the read, or so recently that a second write could
    land on the same clock tick."""
    fd = os.open(path, os.O_RDONLY)
    try:
        st, now = os.fstat(fd), time.time_ns()
        parts = [os.read(fd, st.st_size + 1)]
        while parts[-1] and sum(map(len, parts)) != st.st_size:
            parts.append(os.read(fd, 1 << 20))
        end = os.fstat(fd)
    finally:
        os.close(fd)
    raw = b"".join(parts)
    text = raw.decode("utf-8")
    if "\r" in text:      # what open() does to newlines
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    if (_signature("", st) != _signature("", end) or len(raw) != st.st_size
            or not _settled(st.st_mtime_ns, now)):
        st = None
    return text, raw, st


def _signature(name, st):
    return (name, st.st_mtime_ns, st.st_size, st.st_ino)


def _clock_tick(mtime_ns):
    """How far a file's mtime may lag behind the clock. Linux stamps files
    from a clock that ticks every 1-10 ms; a whole number of seconds means a
    filesystem that keeps nothing finer (FAT: two)."""
    return 2_000_000_000 if mtime_ns % 1_000_000_000 == 0 else 12_000_000


def _settled(mtime_ns, now_ns):
    """False while another write could still get this same mtime."""
    return not 0 <= now_ns - mtime_ns < _clock_tick(mtime_ns)


def load_nodes(errors, research_dir=RESEARCH_DIR, relroot=REPO):
    nodes = {}
    if not os.path.isdir(research_dir):
        return nodes
    for fn in sorted(os.listdir(research_dir)):
        if not fn.endswith(".md") or fn in NON_NODE_FILES:
            continue
        path = os.path.join(research_dir, fn)
        text, _, _ = _read_source(path)
        load_node_text(text, path, nodes, errors, relroot)
    return nodes


def existing_git_objects(repo, objects):
    """Return object expressions resolved by one `git cat-file` process."""
    wanted = list(dict.fromkeys(objects))
    if not wanted:
        return set()
    try:
        proc = subprocess.run(
            [_git_program(), "-C", repo, "cat-file", "--batch-check"],
            input="\n".join(wanted) + "\n", capture_output=True, text=True,
            close_fds=False)
    except OSError:
        return set()
    if proc.returncode != 0:
        return set()
    return {obj for obj, line in zip(wanted, proc.stdout.splitlines())
            if not line.endswith(" missing") and len(line.split()) >= 3}


def absent_paths(repo, paths):
    """The subset of `paths` that os.path.exists() denies under repo. Many
    artifacts share a few folders, and listing a folder once is far cheaper
    than one stat for each name in it."""
    folders, absent = {}, set()
    for p in dict.fromkeys(paths):
        folder, _, name = p.rpartition("/")
        folders.setdefault(folder, []).append((name, p))
    for folder, group in folders.items():
        listed = set()
        if len(group) >= 32 and folder:
            # A name that is listed exists, unless it is a link to nowhere. One
            # that is not may still (another case, say), so that one is asked
            # for; hence a listing too long to be worth finishing is no harm.
            try:
                with os.scandir(os.path.join(repo, folder)) as entries:
                    for entry, _ in zip(entries, range(8 * len(group))):
                        if not entry.is_symlink():
                            listed.add(entry.name)
            except (OSError, ValueError):
                pass
        absent.update(p for name, p in group if name not in listed
                      and not os.path.exists(os.path.join(repo, p)))
    return absent


def _route_is_sound(node, claims):
    """True exactly when route_schema_errors() finds nothing, for the price of
    a few lookups: every compile asks this of every route."""
    meta = node.meta
    title, tgt, reqs = meta.get("title"), meta.get("target"), meta.get("requires")
    try:
        return (type(reqs) is list and tgt in claims and meta.get("rg") == 2
                and type(title) is str and bool(title.strip())
                and ALLOWED_KEYS["route"].issuperset(meta)
                and all(q in claims for q in reqs) and tgt not in reqs
                and (len(reqs) < 2 or len(set(reqs)) == len(reqs)))
    except TypeError:            # an unhashable target or premise
        return False


def route_schema_errors(node, nodes):
    """Why a route cannot count as a proof whatever the graph around it says:
    the findings lint reports, and the reasons the solver gives."""
    errors = []

    def fail(rule, message):
        errors.append(("error", rule, f"{node.relpath}: {message}"))

    meta = node.meta
    extra = set(meta) - ALLOWED_KEYS["route"]
    if extra:
        fail("unknown-key", f"unknown keys for route: {sorted(extra)}")
    if not isinstance(meta.get("title"), str) or not meta["title"].strip():
        fail("title", "missing or malformed title (want a nonempty string)")
    if meta.get("rg") != 2:
        fail("schema", "missing or unsupported schema version (want 'rg: 2')")
    tgt, reqs = meta.get("target"), meta.get("requires")
    if not isinstance(tgt, str) or tgt not in nodes or nodes[tgt].kind != "claim":
        fail("target", f"target must name an existing claim, got {tgt!r}")
    if "requires" not in meta:
        fail("requires", "requires is mandatory (requires: [] asserts a complete direct proof)")
    elif not isinstance(reqs, list):
        fail("requires", "requires must be a list (use [] for a complete direct proof)")
    if not isinstance(reqs, list):
        return errors
    seen = set()
    for q in reqs:
        if not isinstance(q, str) or not ID_RE.match(q):
            fail("ref", f"requires: malformed id {q!r}")
            continue
        if q in seen:
            fail("requires", "duplicate entries in requires")
        seen.add(q)
        if q not in nodes:
            fail("ref", f"requires: unknown node {q}")
        elif q == node.id:
            fail("ref", "requires: self-reference")
        elif nodes[q].kind != "claim":
            fail("ref", f"requires: {q} is a {nodes[q].kind}, want a claim")
    if isinstance(tgt, str) and tgt in seen:
        fail("requires", "target appears in its own requires")
    return errors


def _absent_artifacts(nodes, repo):
    """The cited artifacts that are neither there nor pinned."""
    cited = {p for node in nodes.values() if "artifacts" in node.meta
             for p in node.get_list("artifacts") if isinstance(p, str)}
    absent = absent_paths(repo, cited)
    # a <rev>:<path> entry pins a file that left the working tree
    absent -= existing_git_objects(repo, sorted(p for p in absent if ":" in p))
    revs = {p.split(":", 1)[0] for p in absent if ":" in p and "://" not in p} - {""}
    if revs and _is_shallow(repo):
        have = existing_git_objects(repo, [f"{rev}^{{commit}}" for rev in sorted(revs)])
        _LACKING.update(rev for rev in revs if f"{rev}^{{commit}}" not in have)
    return absent


_SHALLOW = {}      # repo -> has it only the latest part of its history?
_LACKING = set()   # commits that artifacts are pinned to and a shallow clone lacks
# The finding for such a pin. It is an error like any other, for what is a proof
# must not depend on how somebody cloned; but it says nothing about the page.
NOT_HERE = re.compile(r"(\S+): (route|claim) not checkable here: artifact ([^:]+):")
NOT_CHECKABLE = "NOT CHECKABLE HERE"


def fetch_pins(messages):
    """How to get the commits that these NOT_HERE findings are about."""
    revs = sorted({NOT_HERE.match(m)[3] for m in messages})
    short = [rev for rev in revs if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", rev)]
    if not short:
        return f"`git fetch --depth 1 origin {' '.join(revs)}` fetches them"
    return ("`git fetch --unshallow` fetches them; one by one git finds commits only by "
            f"their full names, and these are abbreviated: {', '.join(short)}")


def _is_shallow(repo):
    if repo not in _SHALLOW:
        _SHALLOW[repo] = _git("rev-parse", "--is-shallow-repository"
                              ).stdout.strip() == "true"
    return _SHALLOW[repo]


def _artifact_message(node, p, repo=REPO):
    if "://" in p:
        return (f"{node.relpath}: artifact not found: {p} (artifacts takes "
                "paths only: put the web address into the text)")
    if p.split(":", 1)[0] in _LACKING and ":" in p:
        return (f"{node.relpath}: {node.kind} not checkable here: artifact {p} is "
                "of a commit that this shallow clone does not have")
    return (f"{node.relpath}: artifact not found: {p} "
            "(want a working-tree path or a <rev>:<path> pin)")


def _artifact_errors(node, absent):
    for p in node.get_list("artifacts") if "artifacts" in node.meta else ():
        if not isinstance(p, str):
            yield "error", "artifact", f"{node.relpath}: malformed artifact entry: {p!r}"
        elif p in absent:
            yield "error", "artifact", _artifact_message(node, p)


def lint_nodes(nodes, errors, repo=REPO):
    claims = {nid for nid, node in nodes.items() if node.kind == "claim"}
    absent = _absent_artifacts(nodes, repo)
    title_words = {}

    def words(nid):
        got = title_words.get(nid)
        if got is None:
            got = title_words[nid] = _tokens(nodes[nid].title)
        return got

    def ref(node, key, val, want_kind):
        # an id that names a node is well formed: check that first, it is the
        # answer nearly every time
        if isinstance(val, str) and val in nodes:
            if val == node.id:
                errors.append(("error", "ref", f"{node.relpath}: {key}: self-reference"))
            elif nodes[val].kind != want_kind:
                errors.append(("error", "ref", f"{node.relpath}: {key}: {val} is a {nodes[val].kind}, want a {want_kind}"))
        elif not isinstance(val, str) or not ID_RE.match(val):
            errors.append(("error", "ref", f"{node.relpath}: {key}: malformed id {val!r}"))
        else:
            errors.append(("error", "ref", f"{node.relpath}: {key}: unknown node {val}"))

    for node in nodes.values():
        meta = node.meta
        if node.kind == "claim" and not ALLOWED_KEYS["claim"].issuperset(meta):
            extra = set(meta) - ALLOWED_KEYS[node.kind]
            errors.append(("error", "unknown-key", f"{node.relpath}: unknown keys for {node.kind}: {sorted(extra)}"))
        errors.extend(_artifact_errors(node, absent))
        if node.kind == "claim":
            if meta.get("root") not in (None, True, False):
                errors.append(("error", "flag", f"{node.relpath}: root must be true/false"))
            if meta.get("goal") not in (None, True, False):
                errors.append(("error", "flag", f"{node.relpath}: goal must be true/false"))
            if "invalidates" in meta:
                for r in node.get_list("invalidates"):
                    ref(node, "invalidates", r, "route")
            if "refuted_by" in meta:
                for c in node.get_list("refuted_by"):
                    ref(node, "refuted_by", c, "claim")
            df = meta.get("distinct_from")
            if df is not None:
                if not isinstance(df, dict):
                    errors.append(("error", "distinct-from", f"{node.relpath}: distinct_from must be a map {{claim-id: why}}"))
                else:
                    for k, why in df.items():
                        if k not in nodes or nodes[k].kind != "claim":
                            errors.append(("error", "distinct-from", f"{node.relpath}: distinct_from: unknown claim {k!r}"))
                        if not why:
                            errors.append(("error", "distinct-from", f"{node.relpath}: distinct_from: {k} needs a reason"))
        else:
            if not _route_is_sound(node, claims):
                errors.extend(route_schema_errors(node, nodes))
                continue
            tgt, reqs = meta["target"], meta["requires"]
            # restatement dressed as reduction: a single-prerequisite route
            # whose prerequisite reads like its target renames the problem
            if len(reqs) == 1:
                t, u = words(reqs[0]), words(tgt)
                shared = len(t & u)
                if shared < 3 or shared / len(t | u) < DUP_LEXICAL:
                    continue
                a, b = nodes[reqs[0]], nodes[tgt]
                # same wording gates as the duplicate detector, and the same
                # way to answer once: distinct_from either way settles it
                answered = (tgt in (a.meta.get("distinct_from") or {})
                            or reqs[0] in (b.meta.get("distinct_from") or {}))
                opposite = (_negation_signature(a.title + " " + a.id)
                            != _negation_signature(b.title + " " + b.id))
                if not answered and not opposite:
                    errors.append(("warning", "restatement", f"{node.relpath}: prerequisite {reqs[0]} "
                                   f"reads like a restatement of target {tgt}; "
                                   "if the route only renames the problem, replace the "
                                   "prerequisite with one that can independently fail"))


# ---------------------------------------------------------------------------
# The compiler: Solved(Q) = OR_routes AND_requires, minus invalidated
# routes. Invalidation and refutation activate only from ESTABLISHED claims;
# a refuted target or premise invalidates its routes automatically. Both are
# iterated to one mutually consistent fixpoint.
# ---------------------------------------------------------------------------

class _Solver:
    """The AND/OR graph with claims and routes numbered in file order.

    Built once per graph, because one command may solve many times: every
    counterfactual (`why`, `impact`, necessity) is a solve. A premise listed
    twice is waited for twice, on both sides of the count."""

    def __init__(self, claims, target, premises, refuters, kills, unsound=()):
        self.target = target          # per route: claim, -1 when unknown
        self.premises = premises      # per route: [claims]
        self.refuters = refuters      # [claim, [claims that prove it false]]
        self.kills = kills            # [claim, [routes it invalidates]]
        self.unsound = frozenset(unsound)     # routes that never count
        self.waiting = waiting = [()] * claims      # per claim: [routes]
        for route, reqs in enumerate(premises):
            for claim in reqs:
                if waiting[claim]:
                    waiting[claim].append(route)
                else:
                    waiting[claim] = [route]
        # what a refutation disables: every route into or through the claim
        self.fallout = {c: list(waiting[c]) for c, _ in refuters}
        for route, claim in enumerate(target if refuters else ()):
            if claim in self.fallout:
                self.fallout[claim].append(route)

    def fixpoint(self, given, inv, ref):
        """The claims that follow from `given` through routes outside `inv`
        into claims outside `ref`, and the routes that fired, in order.

        Which of several proofs gets reported is output, and it is the one a
        repeated sweep over all routes in file order meets first. So routes
        fire by (sweep, number): when the last premise falls at (k, i), a
        route behind i is met later in sweep k and any other in sweep k + 1.
        The heap holds both numbers in one integer."""
        from heapq import heappop, heappush
        target, waiting, size = self.target, self.waiting, len(self.target)
        est, fired, missing = set(given), [], list(map(len, self.premises))
        for claim in given:
            for route in waiting[claim]:
                missing[route] -= 1
        heap = [route for route, n in enumerate(missing) if not n]
        while heap:
            key = heappop(heap)
            i = key % size
            claim = target[i]
            if claim < 0 or claim in est or i in inv or claim in ref:
                continue
            est.add(claim)
            fired.append(i)
            for route in waiting[claim]:
                missing[route] -= 1
                if not missing[route]:
                    heappush(heap, key - i + route + (0 if route > i else size))
        return est, fired

    def extend(self, est, given, inv, ref):
        """fixpoint(given)'s claims, when `est` are fixpoint({})'s for the
        same `inv` and `ref`: visits only what the new claims lead to."""
        target, premises = self.target, self.premises
        est, missing, stack = set(est), {}, list(given)
        while stack:
            claim = stack.pop()
            if claim in est:
                continue
            est.add(claim)
            for route in dict.fromkeys(self.waiting[claim]):
                if route in missing:
                    missing[route] -= 1
                else:
                    missing[route] = len({q for q in premises[route]
                                          if q not in est})
                if (not missing[route] and target[route] >= 0
                        and route not in inv and target[route] not in ref):
                    stack.append(target[route])
        return est

    def solve(self, given=frozenset(), known=()):
        """Alternate the fixpoint with the invalidations and refutations it
        implies until they agree: (established, refuted, invalidated, fired
        routes, stable, rounds). `known` are the rounds of the solve with
        nothing given; a round that starts from the same invalidations is
        extended from there, and then no firing order comes back."""
        prev_inv, prev_ref, seen, rounds = set(self.unsound), set(), [], []
        for _ in range(64):
            start = next((e for i, r, e in known
                          if i == prev_inv and r == prev_ref), None)
            if start is None:
                est, fired = self.fixpoint(given - prev_ref, prev_inv, prev_ref)
            else:
                est, fired = self.extend(start, given - prev_ref,
                                         prev_inv, prev_ref), None
            rounds.append((prev_inv, prev_ref, est))
            refuted = {c for c, by in self.refuters if not est.isdisjoint(by)}
            inv = {r for c, routes in self.kills if c in est for r in routes}
            inv |= self.unsound
            for claim in refuted:
                inv.update(self.fallout[claim])
            if inv == prev_inv and refuted == prev_ref:
                return est, refuted, inv, fired, True, rounds
            if (inv, refuted) in seen:
                return est, refuted, inv, fired, False, rounds
            seen.append((prev_inv, prev_ref))
            prev_inv, prev_ref = inv, refuted
        return est, prev_ref, prev_inv, fired, False, rounds


class Graph:
    """The compiled graph. `state` is what export_state() returned for the
    same nodes in the same order: it is restored instead of solving again, and
    the tables most commands never look at are rebuilt on first access. A
    state that does not fit raises ValueError before any node or `errors` has
    been touched, so the caller can still compile from scratch."""

    # The columns of an exported state. It names no node: claims and routes
    # are numbered, each in file order.
    STATE_FORMAT = 2
    STATE_LISTS = ("roots", "goals", "frontier", "internal_open",
                   "unreachable_open", "dead_work", "detached_tops",
                   "_undecomposed")
    STATE_COLUMNS = STATE_LISTS + (
        "flags",            # one letter per node: kind, status, reachability
        "target",           # per route: its claim, -1 when unknown
        "requires",         # per route: its known premises
        "unsound",          # [route, why its file cannot count as a proof]
        "refuted_by",       # [claim, its known refuters], where there are any
        "invalidates",      # [claim, its known routes], where there are any
        "obstructors",      # claims that name anything in either field
        "proven",           # routes in the order they established claims
        "both",             # established AND refuted (unstable graphs only)
        "claim_impact",     # per claim
        "rounds",           # [inv, ref, est less final, final less est]
        "errors")           # what compile() found
    # Statuses of claims, then of routes; upper case means reachable.
    STATE_FLAGS = {"o": "OPEN", "e": "ESTABLISHED", "f": "REFUTED",
                   "p": "OPEN", "c": "COMPLETE", "x": "INVALIDATED"}

    def __init__(self, nodes, errors, repo=REPO, state=None):
        self.nodes = nodes
        self.errors = errors
        self._trees = {}          # claim -> search tree under it (_goal_tree)
        if state is not None:
            self._restore(state)
            return
        self.claims = {i: n for i, n in nodes.items() if n.kind == "claim"}
        self.routes = {i: n for i, n in nodes.items() if n.kind == "route"}
        self.compile()

    def _solve(self, forced=frozenset()):
        """Return (established, refuted, invalidated, provenance, stable)."""
        est, refuted, inv, fired, stable = self._suppose(forced, known=())
        proven = [self._rids[i] for i in fired]
        return est, refuted, inv, {self.route_target[r]: r for r in proven}, stable

    def _suppose(self, forced, known=None):
        """_solve() for a counterfactual, continued from the solved state
        where that is exact. In place of provenance: the routes that fired,
        or None when continued, for then they did not fire in sweep order."""
        cids, rids, forced = self._cids, self._rids, set(forced)
        given = {self._claim_no[c] for c in forced if c in self.claims}
        est, refuted, inv, fired, stable, _ = self._solver.solve(
            given, self._rounds if known is None else known)
        est = {cids[i] for i in est}
        est.update(c for c in forced if c not in self.claims)
        return est, {cids[i] for i in refuted}, {rids[i] for i in inv}, fired, stable

    def compile(self):
        claims, routes = self.claims, self.routes
        self._trees = {}
        self._cids, self._rids = cids, rids = list(claims), list(routes)
        self._claim_no = number = self._derive_claim_no()
        self._route_no = {rid: i for i, rid in enumerate(rids)}
        # Malformed source stays visible but is never evidence: a route whose
        # file has an error of any kind, lint's (an artifact that is gone)
        # included, is invalid from the start. Its shape is checked here as
        # well, because not every caller runs lint first.
        blamed = {}
        for severity, _, message in self.errors:
            if severity == "error":
                blamed.setdefault(message.split(":", 1)[0], []).append(message)
        self.schema_invalid_routes = {}     # route -> [why]
        self.route_target, self.route_requires = {}, {}
        self.routes_into = {}     # claim -> [route ids]
        self.required_by = {}     # claim -> [route ids]
        premises = []             # per route: its premises that are claims
        for rid, r in routes.items():
            tgt = r.meta.get("target")
            if _route_is_sound(r, claims):
                reqs = known = r.meta["requires"]
                why = blamed.get(r.relpath) if blamed else None
            else:
                # All declared premises are kept, for without the unknown ones
                # an unfinished implication reads like a proof.
                reqs = r.get_list("requires")
                known = [q for q in reqs if isinstance(q, str) and q in claims]
                why = blamed.get(r.relpath, [])
                why = why + [m for _, _, m in route_schema_errors(r, self.nodes)
                             if m not in why]
                tgt = tgt if isinstance(tgt, str) else None
            if why:
                self.schema_invalid_routes[rid] = why
            self.route_target[rid], self.route_requires[rid] = tgt, list(reqs)
            premises.append(known)
            if tgt in claims:
                self.routes_into.setdefault(tgt, []).append(rid)
            for q in known:
                self.required_by.setdefault(q, []).append(rid)
        self.invalidates_from, self._refuters = {}, {}
        # claims that could close a route or another claim, were they
        # established; naming an unknown one counts
        self._obstructors = set()
        for cid, c in claims.items():
            closes, by = c.get_list("invalidates"), c.get_list("refuted_by")
            if closes or by:
                self._obstructors.add(cid)
                by = [q for q in by if q in claims]
                if by:
                    self._refuters[cid] = by
            self.invalidates_from[cid] = [r for r in closes if r in routes]
        self.refutes_from = self._derive_refutes_from()
        self._solver = _Solver(
            len(claims),
            [number.get(tgt, -1) for tgt in self.route_target.values()],
            [[number[q] for q in reqs] for reqs in premises],
            [[number[c], [number[q] for q in by]] for c, by in self._refuters.items()],
            [[number[c], [self._route_no[r] for r in closes]]
             for c, closes in self.invalidates_from.items() if closes],
            [self._route_no[rid] for rid in self.schema_invalid_routes])

        est, refuted, inv, fired, stable, rounds = self._solver.solve()
        # A counterfactual almost always leaves these early rounds as they
        # are; a graph that needs more than a few is not worth the memory.
        self._rounds = rounds[:8]
        self._found = found = []   # what this method adds to `errors`
        if not stable:
            found.append(("error", "stratification", "invalidation/refutation is not stratified: "
                          "derived states oscillate; break the cycle between an obstruction "
                          "or refuter claim and a route it depends on"))
        self.established = est = {cids[i] for i in est}
        self.refuted = refuted = {cids[i] for i in refuted}
        self.invalidated = inv = {rids[i] for i in inv}
        self.provenance = {self.route_target[rids[i]]: rids[i] for i in fired}
        self.refuted_by = self._derive_refuted_by()          # claim -> [established refuters]
        self.invalidated_by = self._derive_invalidated_by()  # route -> [established claims]

        for cid, c in claims.items():
            if cid in refuted:
                c.status = "REFUTED"
                c.status_reasons = self._reasons(cid)
            elif cid in est:
                c.status = "ESTABLISHED"
                c.status_reasons = self._reasons(cid)
            else:
                c.status = "OPEN"
        for rid, r in routes.items():
            if rid in inv:
                r.status = "INVALIDATED"
                r.status_reasons = self._reasons(rid)
            else:
                r.blocked_on = self._blocked_on(rid)
                r.status = "COMPLETE" if not r.blocked_on else "OPEN"

        # Refutation must not silently win over a live proof. A route disabled
        # only because its target is refuted is contradictory evidence, while
        # a route already killed by an obstruction or a refuted premise is not.
        for cid in sorted(refuted):
            for rid in self.routes_into.get(cid, []):
                if rid in self.schema_invalid_routes:
                    continue
                reqs = self.route_requires[rid]
                if (not self.invalidated_by.get(rid)
                        and not any(q in refuted for q in reqs)
                        and all(q in est for q in reqs)):
                    found.append((
                        "error", "contradiction",
                        f"{claims[cid].relpath}: {cid} is proved false by "
                        f"{', '.join(self.refuted_by.get(cid, []))}, but live route "
                        f"{rid} also proves it"))

        # reachability from root claims through non-invalidated routes
        self.roots = [c for c, n in claims.items() if n.meta.get("root") is True]
        # human goals: pure metadata, surfaced to agents, no compile effect
        self.goals = sorted(c for c, n in claims.items()
                            if n.meta.get("goal") is True)
        stack, seen = list(self.roots), set()
        while stack:
            q = stack.pop()
            if q in seen:
                continue
            seen.add(q)
            claims[q].reachable = True
            for rid in self.routes_into.get(q, ()):
                if rid not in inv:
                    routes[rid].reachable = True
                    stack.extend(self.route_requires[rid])

        # frontier: reachable open claims with no live decomposition.
        # `_undecomposed` is the same without the reachability.
        self.frontier, self.internal_open, self._undecomposed = [], [], []
        # impact metric: how many live routes need this claim
        self.claim_impact = {
            cid: len([rid for rid in self.required_by.get(cid, ()) if rid not in inv])
            for cid in claims}

        # Unreachable open claims are retained here as derived state.  `check`
        # compares them with HEAD and warns only on newly inactive work; JSON
        # still exposes the complete inventory.  Repeating the historical
        # inventory on every command trains users to ignore the warning:
        #   dead work  every route that needed this claim is invalidated —
        #              the hole stopped being load-bearing, worth a line each
        #   detached   a lane nothing consumes yet, plus everything under it.
        #              True, but it is what an unfinished program looks like:
        #              one aggregate line, detail in check's hint block.
        self.unreachable_open, self.dead_work, self.detached_tops = [], [], []
        for cid in sorted(claims):
            if cid in est or cid in refuted:
                continue
            live_in = any(rid not in inv for rid in self.routes_into.get(cid, ()))
            if not live_in:
                self._undecomposed.append(cid)
            if cid in seen:
                (self.internal_open if live_in else self.frontier).append(cid)
                continue
            self.unreachable_open.append(cid)
            if not self.claim_impact[cid]:
                (self.dead_work if self.required_by.get(cid)
                 else self.detached_tops).append(cid)
        self._cycle_check()
        self.errors.extend(found)

    def switched_off(self, limit):
        """What the errors in route files cost: ([(route, claims with another
        status than if it counted)] for the first `limit` such routes, the
        claims for all of them together, how many routes). None in place of the
        claims when the file does not say which the route leads from and to."""
        off = sorted(set(self.schema_invalid_routes) - self.not_checkable)
        readable, cost = self._says_what_it_proves, self._if_counted
        return ([(rid, cost([rid]) if readable(rid) else None) for rid in off[:limit]],
                cost(filter(readable, off)) if off else [], len(off))

    def _says_what_it_proves(self, rid):
        return (isinstance(self.routes[rid].meta.get("requires"), list)
                and isinstance(self.route_target[rid], str)
                and all(isinstance(q, str) and q in self.claims for q in
                        [self.route_target[rid], *self.route_requires[rid]]))

    def _if_counted(self, rids):
        """The claims with another status if these routes had no error."""
        solver, number, names = self._solver, self._claim_no, self._cids
        est = {number[c] for c in self.established}
        refuted = {number[c] for c in self.refuted}
        kept = solver.unsound
        solver.unsound = kept - {self._route_no[rid] for rid in rids}
        try:
            est2, refuted2 = solver.solve()[:2]
        finally:
            solver.unsound = kept
        return sorted(names[i] for i in (est ^ est2) | (refuted ^ refuted2))

    @property
    def not_checkable(self):
        """Routes that are off only because this shallow clone lacks the commits
        their artifacts are pinned to, and the claims whose status hangs on them."""
        known = self.__dict__.get("_not_checkable")
        if known is None:
            rids = [rid for rid, why in self.schema_invalid_routes.items()
                    if all(map(NOT_HERE.match, why))]
            known = self.__dict__["_not_checkable"] = frozenset(rids).union(
                self._if_counted(filter(self._says_what_it_proves, rids)) if rids else ())
        return known

    def pins_note(self):
        return fetch_pins(m for _, rule, m in self.errors
                          if rule == "artifact" and NOT_HERE.match(m))

    def _blocked_on(self, rid):
        return [q for q in self.route_requires[rid] if q not in self.established]

    def _reasons(self, nid):
        """status_reasons of an established, refuted or invalidated node."""
        if nid in self.refuted:
            return [f"proved false by established claim {q}"
                    for q in self.refuted_by.get(nid, ())]
        if nid in self.established:
            rid = self.provenance.get(nid)
            return [f"via route {rid}"] if rid is not None else []
        if nid in self.schema_invalid_routes:
            return ["schema-invalid route: " + why
                    for why in self.schema_invalid_routes[nid]]
        reasons = [f"invalidated by established claim {c}"
                   for c in self.invalidated_by.get(nid, ())]
        tgt = self.route_target[nid]
        if isinstance(tgt, str) and tgt in self.refuted:
            reasons.append(f"target claim {tgt} is refuted")
        reasons.extend(f"required claim {q} is refuted"
                       for q in self.route_requires[nid] if q in self.refuted)
        return reasons

    def _cycle_check(self):
        # An edge runs from a claim to each premise of its live routes, in
        # file order, so the same graph always reports the same rings.
        edges = {tgt: dict.fromkeys(q for rid in rids if rid not in self.invalidated
                                    for q in self.route_requires[rid])
                 for tgt, rids in self.routes_into.items()}

        unary = {}      # claim -> premises it is equivalent to but for proved ones

        def live_unary(target, req):
            # Established side conditions do not make an equivalence circular,
            # and neither does proving one of its two ends: `blocked_on` then
            # omits that premise, so such a route counts for each of its own.
            if target not in unary:
                found = unary[target] = set()
                for rid in self.routes_into[target]:
                    if rid not in self.invalidated:
                        blocked = self.routes[rid].blocked_on
                        if len(blocked) < 2:
                            found.update(blocked or self.route_requires[rid])
            return req in unary[target]

        # Depth-first with the path held explicitly: a chain of reductions is
        # as deep as the program is long. Every edge back into the path closes
        # one ring, and no two of them close the same one.
        depth = {}      # claim -> its place on the path, None once finished
        for start in self.claims:
            if start in depth or start not in edges:
                continue
            depth[start], path, todo = 0, [start], [iter(edges[start])]
            while path:
                for q in todo[-1]:
                    if q not in depth:
                        if q in edges:
                            depth[q] = len(path)
                            path.append(q)
                            todo.append(iter(edges[q]))
                            break
                    elif depth[q] is not None:
                        ring, a = path[depth[q]:], path[-1]
                        if len(ring) == 2 and live_unary(a, q) and live_unary(q, a):
                            continue
                        if len(ring) > 100:     # one line, not the program
                            ring[10:-10] = [f"({len(ring) - 20} more)"]
                        self._found.append((
                            "warning", "cycle", "dependency cycle through claims: "
                            + " -> ".join(ring + [q])))
                else:
                    depth[path.pop()] = None
                    todo.pop()

    def export_state(self):
        """Every field compile() derives, for the caller to keep beside the
        nodes: a plain JSON value that Graph(..., state=) takes back. Columns
        are text so that a command pays only for parsing those it reads."""
        if "_state" in self.__dict__:
            return self._state
        number, solver = self._claim_no, self._solver
        est, refuted, inv = self.established, self.refuted, self.invalidated
        flags = []
        for nid, n in self.nodes.items():
            flag = (("f" if nid in refuted else "e" if nid in est else "o")
                    if nid in self.claims else
                    "x" if nid in inv else "p" if self._blocked_on(nid) else "c")
            flags.append(flag.upper() if n.reachable else flag)
        final = {number[c] for c in est}
        columns = {
            "target": solver.target, "requires": solver.premises,
            "unsound": [[self._route_no[rid], why] for rid, why
                        in self.schema_invalid_routes.items()],
            "refuted_by": solver.refuters, "invalidates": solver.kills,
            "obstructors": sorted(number[c] for c in self._obstructors),
            "proven": [self._route_no[rid] for rid in self.provenance.values()],
            "both": sorted(number[c] for c in est & refuted),
            "claim_impact": list(self.claim_impact.values()),
            "rounds": [[sorted(i), sorted(r), sorted(e - final), sorted(final - e)]
                       for i, r, e in self._rounds],
            "errors": self._found}
        for name in self.STATE_LISTS:
            columns[name] = [number[c] for c in getattr(self, name)]
        columns = {name: json.dumps(value, separators=(",", ":"))
                   for name, value in columns.items()}
        columns["flags"] = "".join(flags)
        return {"format": self.STATE_FORMAT, "columns": columns,
                "sum": self._state_sum(self.nodes, columns)}

    @staticmethod
    def _state_sum(ids, columns):
        """Ties the columns to each other and to the order of the nodes: a
        column is parsed long after the chance to compile instead is gone."""
        import zlib
        text = "\n".join([*ids, *(columns[name] for name in sorted(columns))])
        return zlib.crc32(text.encode("utf-8", "surrogatepass"))

    def _restore(self, state):
        from itertools import compress
        nodes = self.nodes
        columns = state.get("columns") if isinstance(state, dict) else None
        if (not isinstance(columns, dict)
                or state.get("format") != self.STATE_FORMAT
                or set(columns) != set(self.STATE_COLUMNS)
                or not all(isinstance(text, str) for text in columns.values())
                or len(columns["flags"]) != len(nodes)
                or state.get("sum") != self._state_sum(nodes, columns)):
            raise ValueError("solver state does not fit these nodes")
        self._state = state
        self.claims = dict(compress(nodes.items(), self._flagged("oef")))
        self.routes = dict(compress(nodes.items(), self._flagged("pcx")))
        status = {}
        for flag, name in self.STATE_FLAGS.items():
            status[flag] = status[flag.upper()] = name
        for n, name in zip(nodes.values(), map(status.get, columns["flags"])):
            n.status = name
        for n in compress(nodes.values(), self._flagged("OEFPCX", exact=True)):
            n.reachable = True
        # the two lists most nodes are never asked for: a Node that knows its
        # graph fetches them when they are, any other gets them now
        lazy = "_graph" in vars(Node)
        for nid, n in compress(nodes.items(), self._flagged("efpx")):
            if lazy:
                n._graph = self
            elif n.status == "OPEN":
                n.blocked_on = self._blocked_on(nid)
            else:
                n.status_reasons = self._reasons(nid)
        self.errors.extend(self._found)

    def _node_list(self, nid, name):
        """What a restored node's `status_reasons` or `blocked_on` holds."""
        if name == "blocked_on":
            return (self._blocked_on(nid) if nid in self.routes
                    and nid not in self.invalidated else [])
        return (self._reasons(nid) if nid in self.established
                or nid in self.refuted or nid in self.invalidated else [])

    def __getattr__(self, name):
        # Reached only for a field that a restored graph was not asked for yet.
        if "_state" in self.__dict__:
            if name in self.STATE_LISTS:
                value = [self._cids[i] for i in self._column(name)]
            else:
                derive = getattr(type(self), "_derive_" + name.lstrip("_"), None)
                value = derive and derive(self)
            if value is not None:
                self.__dict__[name] = value
                return value
        raise AttributeError(
            f"{type(self).__name__!r} object has no attribute {name!r}")

    def _column(self, name):
        return json.loads(self._state["columns"][name])

    def _flagged(self, letters, exact=False):
        """Per node, 1 when its flag is one of `letters` and otherwise 0."""
        chosen = letters if exact else letters + letters.upper()
        return self._state["columns"]["flags"].encode().translate(
            bytes(chr(i) in chosen for i in range(256)))

    def _names_flagged(self, letter):
        from itertools import compress
        return set(compress(self.nodes, self._flagged(letter)))

    def _derive_cids(self):
        return list(self.claims)

    def _derive_rids(self):
        return list(self.routes)

    def _derive_route_no(self):
        return {rid: i for i, rid in enumerate(self._rids)}

    def _derive_claim_no(self):
        return {cid: i for i, cid in enumerate(self._cids)}

    def _derive_found(self):
        return [tuple(e) for e in self._column("errors")]

    def _derive_established(self):
        both = [self._cids[i] for i in self._column("both")]
        return self._names_flagged("e").union(both)

    def _derive_refuted(self):
        return self._names_flagged("f")

    def _derive_invalidated(self):
        return self._names_flagged("x")

    def _derive_solver(self):
        return _Solver(len(self.claims), *map(self._column, (
            "target", "requires", "refuted_by", "invalidates")),
            [route for route, _ in self._column("unsound")])

    def _derive_rounds(self):
        number = self._claim_no
        final = {number[c] for c in self.established}
        return [(set(inv), set(ref), final.difference(less).union(more))
                for inv, ref, more, less in self._column("rounds")]

    def _derive_route_target(self):
        cids, out = self._cids, {}
        for (rid, r), t in zip(self.routes.items(), self._column("target")):
            tgt = cids[t] if t >= 0 else r.meta.get("target")
            out[rid] = tgt if isinstance(tgt, str) else None
        return out

    def _derive_route_requires(self):
        cids = self._cids
        out = {rid: [cids[q] for q in reqs]
               for rid, reqs in zip(self.routes, self._column("requires"))}
        for rid in self.schema_invalid_routes:      # as declared, not as known
            out[rid] = list(self.routes[rid].get_list("requires"))
        return out

    def _derive_schema_invalid_routes(self):
        return {self._rids[route]: why for route, why in self._column("unsound")}

    def _derive_routes_into(self):
        out, cids = {}, self._cids
        for rid, t in zip(self.routes, self._column("target")):
            if t >= 0:
                out.setdefault(cids[t], []).append(rid)
        return out

    def _derive_required_by(self):
        out, cids = {}, self._cids
        for rid, reqs in zip(self.routes, self._column("requires")):
            for q in reqs:
                out.setdefault(cids[q], []).append(rid)
        return out

    def _derive_invalidates_from(self):
        cids, rids = self._cids, self._rids
        out = {cid: [] for cid in cids}
        for c, closes in self._column("invalidates"):
            out[cids[c]] = [rids[r] for r in closes]
        return out

    def _derive_refuters(self):
        cids = self._cids
        return {cids[c]: [cids[q] for q in by]
                for c, by in self._column("refuted_by")}

    def _derive_provenance(self):
        rids, target = self._rids, self.route_target
        return {target[rids[i]]: rids[i] for i in self._column("proven")}

    def _derive_claim_impact(self):
        return dict(zip(self.claims, self._column("claim_impact")))

    def _derive_obstructors(self):
        return {self._cids[i] for i in self._column("obstructors")}

    # compile() uses these three too: they follow from the fields above

    def _derive_refutes_from(self):
        out = {}
        for cid, by in self._refuters.items():
            for q in by:
                out.setdefault(q, []).append(cid)
        return out

    def _derive_refuted_by(self):
        proved = {cid: [q for q in by if q in self.established]
                  for cid, by in self._refuters.items()}
        return {cid: by for cid, by in proved.items() if by}

    def _derive_invalidated_by(self):
        out = {}
        for cid, closes in self.invalidates_from.items():
            if closes and cid in self.established:
                for rid in closes:
                    out.setdefault(rid, []).append(cid)
        return out

    def to_json(self, source_manifest=None):
        out = {"generated_by": "cairn build", "rg": 2, "nodes": {}, "derived": {}}
        for i, n in sorted(self.nodes.items()):
            out["nodes"][i] = {"kind": n.kind, "title": n.title, "path": n.relpath,
                               "status": n.status, "status_reasons": n.status_reasons,
                               "blocked_on": n.blocked_on, "reachable": n.reachable,
                               "meta": n.meta}
        out["derived"] = {"roots": self.roots, "goals": self.goals,
                          "refuted": sorted(self.refuted),
                          "frontier": self.frontier,
                          "internal_open": self.internal_open,
                          "claim_impact": self.claim_impact,
                          "provenance": self.provenance}
        out["cache"] = {"format": CACHE_FORMAT, "cairn": __version__,
                        "sources": source_manifest}
        return out


# ---------------------------------------------------------------------------
# The compile cache. Every command needs the whole graph, and few commands
# follow an edit to more than a file or two. So:
#
#   nodes.idx     replaced atomically: names, kinds, titles, signatures, lint
#                 findings and the solved state — what every command reads,
#                 laid out in flat sections so a hit parses no JSON per node.
#   nodes-*.dat   append-only log of each parsed file's frontmatter (JSON) and
#                 body, read on demand. Records never change in place, so a
#                 process holding an older index still reads the version that
#                 index was made from.
#   nodes.scan    the directory listing behind the index, as raw bytes:
#                 comparing it whole is the cheapest way to see that nothing
#                 changed.
#
# <shared>/graph/ holds an index and log of the same form with only blobs git
# vouches for, so a fresh clone starts from another clone's parses.
#
# Nothing here may change an answer. Whatever goes wrong — no cache, a corrupt
# or foreign one, a full disk, a read-only directory — ends in a plain compile.
# ---------------------------------------------------------------------------

SEED_MIN = 200          # files to parse before asking git and <shared>/graph
BULK_STAT_MIN = 3000    # files before one bulk stat pays for loading ctypes
SPILL_BYTES = 8 << 20   # of parsed text to hold before it goes into a log
LOCK_PATIENCE = 60.0    # seconds without a sign of life from a refresher
LOCK_LIMIT = 300.0      # seconds to wait for one that is alive but slow
# Per-file integer columns. m* and b* locate frontmatter and body in a log.
_INTS = (("mtime", "q"), ("size", "Q"), ("ino", "Q"),
         ("moff", "Q"), ("boff", "Q"), ("mlen", "I"), ("blen", "I"),
         ("mcrc", "I"), ("bcrc", "I"), ("log", "B"))
_NO_LOG = 255
_KINDS = {"c": "claim", "r": "route"}      # "-": the file yields no node
_dumps = json.JSONEncoder(separators=(",", ":")).encode


def _cache_key():
    """Derived state is only as good as the code that derived it, and the
    file's checksum catches an edit that did not bump the version."""
    try:
        with open(__file__, "rb") as f:
            own = zlib.crc32(f.read())
    except (OSError, NameError):
        own = 0
    return [CACHE_FORMAT, __version__, own, sys.byteorder]


def _digest(*parts):
    from hashlib import blake2b
    h = blake2b(digest_size=16)
    for part in parts:
        h.update(part)
    return h.hexdigest()


class _Irregular(Exception):
    """research/ holds a .md that is not a readable regular file."""


class _Scan:
    """What research/ holds right now. `raw` identifies the listing byte for
    byte; rows(), sorted (name, mtime_ns, size, ino), is worked out only
    when `raw` is not already known."""

    def __init__(self, directory, bulk=True):
        self.began = time.time_ns()
        self._rows, self.directory = None, directory
        if (bulk and sys.platform == "darwin"
                and os.stat(directory).st_nlink >= BULK_STAT_MIN):
            self.raw = _bulk_stat(directory)
            if self.raw is not None:
                return
        rows = []
        fd = os.open(directory, os.O_RDONLY)   # relative stats: shorter walks
        try:
            with os.scandir(fd) as entries:
                for entry in entries:
                    name = entry.name
                    if not name.endswith(".md") or name in NON_NODE_FILES:
                        continue
                    if not entry.is_file():
                        raise _Irregular(name)
                    rows.append(_signature(name, entry.stat()))
        finally:
            os.close(fd)
        self.raw = b"stat" + _pack_rows(rows)
        rows.sort()
        self._rows = rows

    def rows(self):
        if self._rows is None:
            self._rows = _unpack_bulk(self.raw)
            if self._rows is None:       # links, or an odd filesystem
                self.__init__(self.directory, bulk=False)
        return self._rows


def _pack_rows(rows):
    names, mtimes, sizes, inos = zip(*rows) if rows else ((), (), (), ())
    return b"".join((os.fsencode("\0".join(names)), b"\0",
                     array("q", mtimes), array("Q", sizes), array("Q", inos)))


_BULK_BUFFER = 1 << 20
_BULK_WANT = 0x80000000 | 0x1 | 0x8 | 0x400 | 0x02000000
#            returned set | name | type | mtime | file id


def _bulk_stat(directory):
    """macOS: names and stats of a whole directory in a handful of system
    calls, for a third of the CPU of one stat per file — which is otherwise
    most of what a command costs. None when unavailable."""
    raw = bytearray(b"bulk")
    try:
        import ctypes
        call = ctypes.CDLL(None, use_errno=True).getattrlistbulk
        want = struct.pack("=HHIIIII", 5, 0, _BULK_WANT, 0, 0, 0x200, 0)
        fd = os.open(directory, os.O_RDONLY)
        try:
            buf = ctypes.create_string_buffer(_BULK_BUFFER)
            while True:
                got = call(fd, want, buf, ctypes.c_size_t(_BULK_BUFFER),
                           ctypes.c_uint64(0))
                if got < 0:
                    return None
                if got == 0:
                    break
                raw += buf
                # what follows the last record must not depend on history
                ctypes.memset(buf, 0, _BULK_BUFFER)
        finally:
            os.close(fd)
    except (ImportError, OSError, AttributeError, ValueError):
        return None
    for name in NON_NODE_FILES:          # generated by us: not a source
        at = raw.find(b"\0" + name.encode() + b"\0")
        # a file's record is 68 fixed bytes and the name: blank the last 32
        # of those, its time, id and size
        if at >= 71 and raw[at - 43:at - 39] == struct.pack("=i", 44):
            raw[at - 31:at + 1] = bytes(32)
    return raw


def _unpack_bulk(raw):
    unpack = struct.Struct("=II16xiIIqqQQ").unpack_from
    names, stats, skip = [], [], {name.encode() for name in NON_NODE_FILES}
    for start in range(4, len(raw), _BULK_BUFFER):
        at, stop = start, start + _BULK_BUFFER - 68
        while at <= stop:
            length, found, where, size, kind, sec, nsec, ino, data = unpack(raw, at)
            if not length:
                break
            if found != _BULK_WANT:
                return None
            name = bytes(raw[at + 24 + where:at + 23 + where + size])
            at += length
            if name[-3:] == b".md" and name not in skip:
                if kind != 1:
                    return None
                names.append(name)
                stats.append((sec * 1_000_000_000 + nsec, data, ino))
    names = os.fsdecode(b"\0".join(names)).split("\0") if names else []
    return sorted((name, *stat) for name, stat in zip(names, stats))


class _Log:
    """An open nodes-*.dat. It stays open as long as the index that names it,
    so its records outlive the file being replaced."""

    def __init__(self, path, end=0):
        self.fd, self.path = -1, path
        self.fd = os.open(path, os.O_RDONLY)
        if os.fstat(self.fd).st_size < end:
            raise ValueError("truncated log")

    def __del__(self):
        if self.fd >= 0:
            os.close(self.fd)


class _Index:
    """A parsed research/ directory, read from an index file or assembled by a
    refresh. Rows are in filename order, the order the compiler sees."""

    def __init__(self, path=None):
        self.logs, self.live, self.reads, self.file_id = [], {}, 0, None
        self.lint, self.solve, self.watch, self.derived = [], [], None, False
        self.scan = None     # the listing this is a picture of, if exact
        self.fresh = {}      # row -> (frontmatter, body) not in any log yet
        self.committed = set()   # rows just parsed that are exactly git blobs
        self.made = None     # a log nobody but this index knows of yet
        if path is None:
            return
        self.directory = os.path.dirname(path)
        with open(path, "rb") as f:
            self.file_id = os.fstat(f.fileno()).st_ino
            data = f.read()
        cut = data.index(b"\n") + 1
        head = json.loads(data[:cut])
        if head["key"] != _cache_key():
            raise ValueError("written by different code")
        view = memoryview(data)
        if zlib.crc32(view[cut:]) != head["crc"]:
            raise ValueError("corrupt index")
        self.parts = {}
        for name, size in head["parts"]:
            self.parts[name] = view[cut:cut + size]
            cut += size
        self.manifest, self.content = head["manifest"], head["content"]
        self.derived = head["derived"]
        self.kinds = str(self.parts["kinds"], "ascii")
        self.names = (os.fsdecode(bytes(self.parts["names"])).split("\0")
                      if self.kinds else [])
        self.titles = (str(self.parts["titles"], "utf-8").split("\n")
                       if self.kinds else [])
        info = json.loads(bytes(self.parts["info"]))
        for row, title in info["odd"]:
            self.titles[row] = title
        self.errors = {row: _tuples(errs) for row, errs in info["errors"]}
        self.lint, self.solve = _tuples(info["lint"]), _tuples(info["solve"])
        self.watch = info["watch"]
        # Opened now rather than when first read: from here on nothing another
        # process does can take these records away.
        self.logs = [_Log(os.path.join(self.directory, name), end)
                     for name, end in head["logs"]]

    def __deepcopy__(self, memo):
        return self

    def assemble(self, rows, records):
        """Fill the table from sorted scan rows and one record per row:
        (moff, boff, mlen, blen, mcrc, bcrc, log, digest, kind, title,
        errors, sha)."""
        self.names = [row[0] for row in rows]
        columns = list(zip(*records)) if records else [()] * 12
        stats = list(zip(*rows))[1:] if rows else [(), (), ()]
        for (name, code), column in zip(_INTS, stats + columns[:7]):
            setattr(self, "_" + name, array(code, column))
        self.kinds, self.titles = "".join(columns[8]), list(columns[9])
        self.errors = {i: errs for i, errs in enumerate(columns[10]) if errs}
        odd = [(i, t) for i, t in enumerate(self.titles)
               if type(t) is not str or "\n" in t]
        flat = self.titles
        if odd:
            flat, bad = list(flat), {i for i, _ in odd}
            flat = ["" if i in bad else t for i, t in enumerate(flat)]
        self.odd = odd
        self.parts = {
            "names": os.fsencode("\0".join(self.names)),
            "kinds": self.kinds.encode(), "digests": b"".join(columns[7]),
            "titles": "\n".join(flat).encode("utf-8"),
            "shas": "\n".join(columns[11]).encode(), "state": b""}
        self.manifest = _digest(_pack_rows(rows))
        # What lint and the solver see: everything but bodies, signatures and
        # the working tree's artifacts.
        self.content = _digest(
            _dumps(_cache_key()).encode(), self.parts["names"], b"\0",
            self.parts["kinds"], self.parts["digests"],
            _dumps(sorted(self.errors.items())).encode())

    def ints(self, name):
        got = self.__dict__.get("_" + name)
        if got is None:
            got = array(dict(_INTS)[name])
            got.frombytes(self.parts[name])
            setattr(self, "_" + name, got)
        return got

    def signatures(self):
        return list(zip(self.names, self.ints("mtime"), self.ints("size"),
                        self.ints("ino")))

    def shas(self):
        return str(self.parts["shas"], "ascii").split("\n")

    def records(self):
        digests, n = bytes(self.parts["digests"]), len(self.names)
        errors = self.errors
        return list(zip(*(self.ints(name) for name, _ in _INTS[3:]),
                        [digests[i:i + 16] for i in range(0, 16 * n, 16)],
                        self.kinds, self.titles,
                        [errors.get(i, []) for i in range(n)], self.shas()))

    def matches(self, scan):
        """Is this index a picture of exactly what `scan` found?"""
        known = os.path.join(self.directory, "nodes.scan")
        want = self.manifest.encode() + scan.raw
        try:
            if os.path.getsize(known) == len(want):
                with open(known, "rb") as f:
                    if f.read() == want:
                        return True
        except OSError:
            pass
        rows = scan.rows()
        if (len(rows) != len(self.names)
                or _digest(_pack_rows(rows)) != self.manifest):
            return False
        self.remember(scan)       # same files, new listing
        return True

    def remember(self, scan):
        try:
            _replace_file(os.path.join(self.directory, "nodes.scan"),
                          self.manifest.encode() + scan.raw)
        except OSError:
            pass

    # -- nodes ------------------------------------------------------------

    def nodes(self, research_dir, repo, parsed=None):
        """{id: Node} in filename order; `parsed` {row: Node} is just read."""
        self.research_dir, self.repo = research_dir, repo
        nodes, new, parsed = {}, Node.__new__, parsed or {}
        for row, (name, kind, title) in enumerate(
                zip(self.names, self.kinds, self.titles)):
            if kind == "-":
                continue
            node = parsed.get(row)
            if node is None:
                node = new(Node)
                node._src, node._row = self, row
                node.id, node.kind, node.title = name[:-3], _KINDS[kind], title
            nodes[name[:-3]] = node
        self.live = nodes
        return nodes

    def load_errors(self):
        return [e for row in sorted(self.errors) for e in self.errors[row]]

    def fetch(self, node, name):
        """The value of an attribute `node` does not have yet."""
        if name == "path":
            return os.path.join(self.research_dir, node.id + ".md")
        if name == "relpath":
            return _relpath(node.path, self.repo)
        if name == "sig":           # whoever wants one wants them all
            sigs = self.signatures()
            for other in self.live.values():
                if other._src is self and "sig" not in other.__dict__:
                    other.sig = sigs[other._row]
            return sigs[node._row]
        # likewise, once a command has asked for this many frontmatters
        self.reads += name == "meta"
        self.load(self.live.values() if self.reads == 64 else [node], name)
        if name not in node.__dict__:      # a copy, not one of `live`
            self.load([node], name)
        return node.__dict__[name]

    def load(self, nodes, name):
        """Read `name`, meta or body, for every node of ours lacking it."""
        waiting = {n._row: n for n in nodes
                   if n._src is self and name not in n.__dict__}
        for row, data in self.read(waiting, name[0]):
            node = waiting[row]
            if data is None:
                self.reread(node)
            elif name == "meta":
                node.meta = json.loads(data)
            else:
                node.body = data.decode("utf-8")

    def read(self, rows, column):
        """(row, bytes) of many records with few reads; None if damaged."""
        offs, lens, crcs = (self.ints(column + c) for c in ("off", "len", "crc"))
        logs, by_log = self.ints("log"), {}
        for row in rows:
            by_log.setdefault(logs[row], []).append(row)
        for log, group in by_log.items():
            group.sort(key=offs.__getitem__)
            at = 0
            while at < len(group):
                # one read across neighbours, small gaps included
                start, last = offs[group[at]], at
                stop = start
                while (last < len(group)
                       and offs[group[last]] - stop <= 1 << 16
                       and (last == at or offs[group[last]] + lens[group[last]]
                            - start <= 1 << 26)):
                    stop = max(stop, offs[group[last]] + lens[group[last]])
                    last += 1
                data = os.pread(self.logs[log].fd, stop - start, start)
                for row in group[at:last]:
                    piece = data[offs[row] - start:offs[row] - start + lens[row]]
                    yield row, (piece if zlib.crc32(piece) == crcs[row]
                                else None)
                at = last

    def reread(self, node):
        """Its log is damaged. Go back to the file, if that is still the
        version that was parsed, and make sure nobody meets this log again."""
        log = self.logs[self.ints("log")[node._row]].path
        for directory in {os.path.dirname(log), CACHE_DIR}:
            try:
                os.unlink(os.path.join(directory, "nodes.idx"))
            except OSError:
                pass
        found = {}
        try:
            text, _, st = _read_source(node.path)
            if st and _signature(node.id + ".md", st) == node.sig:
                load_node_text(text, node.path, found, [], self.repo)
        except (OSError, ValueError):
            pass
        if node.id not in found:
            raise SystemExit(f"{node.relpath}: changed while this command was "
                             "reading it — run the command again")
        for name in ("meta", "body"):
            node.__dict__.setdefault(name, getattr(found[node.id], name))

    # -- writing ----------------------------------------------------------

    def derive(self, graph, base):
        """Keep what lint and the solver concluded."""
        self.derived = True
        if base is not None and base.parts["state"]:
            self.parts["state"] = base.parts["state"]
        elif hasattr(graph, "export_state"):
            self.parts["state"] = _dumps(graph.export_state()).encode()

    def append(self, directory, pairs, log=None):
        """Write {row: (frontmatter, body)} to the end of log number `log`, or
        to a new log. Returns (its number, {row: the first seven fields of its
        record}). Appends land whole, whoever else is appending."""
        path, flags = None, os.O_WRONLY | os.O_APPEND
        if log is None:
            path = os.path.join(directory,
                                f"nodes-{os.getpid():x}-{time.time_ns():x}.dat")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        # frontmatter first: it is what gets read in bulk
        blob = b"".join([m for m, _ in pairs.values()]
                        + [b for _, b in pairs.values()])
        fd = os.open(path or self.logs[log].path, flags, 0o666)
        try:
            left = memoryview(blob)
            while left:
                left = left[os.write(fd, left):]
            at = os.lseek(fd, 0, os.SEEK_CUR) - len(blob)
        except OSError:              # a full disk needs no half a log
            if path:
                os.unlink(path)
            raise
        finally:
            os.close(fd)
        if path:
            log, self.made = len(self.logs), path
            self.logs.append(_Log(path))
        spots = []
        for which in (0, 1):
            for pair in pairs.values():
                data = pair[which]
                spots.append((at, len(data), zlib.crc32(data)))
                at += len(data)
        return log, {row: (*(x for both in zip(m, b) for x in both), log)
                     for row, m, b in zip(pairs, spots, spots[len(pairs):])}

    def own_log(self, directory):
        return next((i for i, log in enumerate(self.logs)
                     if os.path.dirname(log.path) == directory), None)

    def spill(self, directory, records, parsed):
        """Log what has been parsed so far and let go of the text. Otherwise a
        first compile holds the whole project in memory, three times over."""
        _, spots = self.append(directory, self.fresh, self.own_log(directory))
        for row, spot in spots.items():
            records[row] = spot + records[row][7:]
            node = parsed[row]
            node._src, node._row = self, row
            del node.body            # read back from the log when asked for
        self.fresh = {}

    def keep(self, directory, pairs, log):
        """append(), for rows already in the table."""
        log, spots = self.append(directory, pairs, log)
        columns = [self.ints(name) for name, _ in _INTS[3:]]
        for row, spot in spots.items():
            for column, value in zip(columns, spot):
                column[row] = value
        return log

    def in_parts(self, rows):
        """{row: (frontmatter, body)} of logged rows, some at a time."""
        mlen, blen, part, size = self.ints("mlen"), self.ints("blen"), [], 0
        for n, row in enumerate(rows, 1):
            part.append(row)
            size += mlen[row] + blen[row]
            if size > SPILL_BYTES or n == len(rows):
                metas, bodies = dict(self.read(part, "m")), dict(self.read(part, "b"))
                if None in metas.values() or None in bodies.values():
                    raise ValueError("damaged log")
                yield {row: (metas[row], bodies[row]) for row in part}
                part, size = [], 0

    def abandon(self):
        """This index was not saved, so nobody will look for its log."""
        if self.made:
            try:
                os.unlink(self.made)
            except OSError:
                pass

    def save(self, directory, spare_age):
        """Log what is fresh, then point a new index at it. Safe against any
        number of processes doing the same: appends land whole, records are
        checksummed, and the index changes hands in one rename."""
        self.directory = directory
        logs, sizes = self.ints("log"), (self.ints("mlen"), self.ints("blen"))
        mine, retired = self.own_log(directory), None
        if mine is not None:
            rows = [row for row, log in enumerate(logs) if log == mine]
            live = sum(sizes[0][row] + sizes[1][row] for row in rows)
            if os.fstat(self.logs[mine].fd).st_size > 2 * live + (16 << 20):
                retired, mine = self.logs[mine].path, None   # mostly dead: rewrite
                try:
                    for pairs in self.in_parts(rows):
                        mine = self.keep(directory, pairs, mine)
                except ValueError:
                    os.unlink(os.path.join(directory, "nodes.idx"))
                    raise
        if self.fresh:
            self.keep(directory, self.fresh, mine)
            self.fresh = {}
        used = sorted(set(logs) - {_NO_LOG})
        renumber = bytearray(range(256))
        for i, log in enumerate(used):
            renumber[log] = i
        parts = dict(self.parts)
        parts.update((name, self.ints(name).tobytes()) for name, _ in _INTS)
        parts["log"] = parts["log"].translate(renumber)
        parts["info"] = _dumps({
            "odd": self.odd if "info" not in parts
                   else json.loads(bytes(parts["info"]))["odd"],
            "errors": sorted(self.errors.items()), "lint": self.lint,
            "solve": self.solve, "watch": self.watch}).encode()
        crc = 0
        for part in parts.values():
            crc = zlib.crc32(part, crc)
        head = {"key": _cache_key(), "manifest": self.manifest,
                "content": self.content, "derived": self.derived, "crc": crc,
                "parts": [(name, len(part)) for name, part in parts.items()],
                "logs": [(os.path.basename(self.logs[i].path)
                          if os.path.dirname(self.logs[i].path) == directory
                          else self.logs[i].path,
                          os.fstat(self.logs[i].fd).st_size) for i in used]}
        _replace_file(os.path.join(directory, "nodes.idx"),
                      b"".join([_dumps(head).encode(), b"\n", *parts.values()]))
        self.made = None
        keep = {os.path.basename(self.logs[i].path) for i in used}
        _sweep(directory, keep, spare_age, retired)


def _tuples(rows):
    return [tuple(row) for row in rows]


def _open_index(directory):
    path = os.path.join(directory, "nodes.idx")
    for _ in range(3):
        try:
            return _Index(path)
        except FileNotFoundError:    # no index, or it moved on to a new log
            if not os.path.exists(path):
                return None
        except Exception:            # unreadable, corrupt, another version
            return None
    return None


def _sweep(directory, keep, spare_age, retired=None):
    """Remove what killed processes and older versions left behind."""
    now = time.time()
    for name in os.listdir(directory):
        path = os.path.join(directory, name)
        litter = (name.endswith(".tmp") or name == "nodes.sqlite3"
                  or name.startswith("nodes-") and name.endswith(".dat")
                  and name not in keep)
        try:
            if litter and (path == retired and spare_age < 3600
                           or now - os.path.getmtime(path) > spare_age):
                os.unlink(path)
        except OSError:
            pass


def _say(message):
    print("cairn: " + message, file=sys.stderr, flush=True)


class _RefreshLock:
    """Keeps a crowd that finds the cache stale from all doing the same work.
    Only a courtesy: every write is safe without it, the kernel drops it when
    its holder dies, and nobody waits for one that shows no sign of life."""

    def __init__(self, directory, above=None):
        self.fd, self.held, self.busy, self.above = -1, False, False, above
        self.directory = directory
        try:
            os.makedirs(directory, exist_ok=True)
            self.fd = os.open(os.path.join(directory, "refresh.lock"),
                              os.O_RDWR | os.O_CREAT, 0o666)
        except OSError:              # read-only: refresh without telling
            pass

    def take(self):
        """False when somebody else is refreshing right now."""
        self.busy = False
        if self.fd >= 0:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.held = True
                self.beat()
            except BlockingIOError:
                self.busy = True
            except OSError:          # a filesystem without locks
                pass
        return not self.busy

    def wait(self):
        """Until the holder is done: True. False when it seems to be hung or
        stopped, or takes longer than anybody should be kept waiting; in the
        second case it is still `busy`, and what we find is ours alone."""
        started, told = time.monotonic(), False
        while True:
            time.sleep(0.02)
            self.beat()
            try:       # shared: a released crowd must not queue for it again
                fcntl.flock(self.fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                fcntl.flock(self.fd, fcntl.LOCK_UN)
                return True
            except OSError:
                pass
            waited = time.monotonic() - started
            quiet = time.time() - os.fstat(self.fd).st_mtime
            if waited > 1 and not -1 < quiet < LOCK_PATIENCE:
                self.busy = False
                return False
            if waited > LOCK_LIMIT:
                _say(f"it is not done after {LOCK_LIMIT:.0f} s; going on "
                     "without the shared index")
                return False
            if waited > 2 and not told:
                told = True
                _say("another process is indexing this project; waiting for "
                     f"its result (at most {LOCK_LIMIT:.0f} s)")

    def beat(self):
        if self.held:
            try:
                os.utime(self.fd)
            except OSError:
                pass
        if self.above:
            self.above.beat()

    def release(self):
        if self.fd >= 0:
            os.close(self.fd)
        self.fd, self.held = -1, False

    __del__ = release


def _shared_graph_dir():
    """Where clones of this project leave parses for each other, or None when
    this copy has nobody to share with. One directory per version of this
    file, or two versions in use would keep replacing each other's."""
    try:
        shared = shared_dir()
    except OSError:                  # no git to ask
        return None
    return None if shared == STATE_DIR else os.path.join(
        shared, "graph", f"{zlib.crc32(_dumps(_cache_key()).encode()):08x}")


def _git_blobs():
    """{filename: blob sha} from git's index, for plainly tracked files: not
    assume-unchanged or sparse, and with no attribute that makes the file on
    disk something other than its blob. {} without git."""
    where = os.path.relpath(RESEARCH_DIR, REPO)
    try:
        r = subprocess.run(
            ["git", "-C", REPO, "ls-files", "-s", "-v", "-z", "--",
             f":(attr:!filter !ident !working-tree-encoding){where}"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return {}
    out = {}
    if r.returncode == 0:
        for entry in os.fsdecode(r.stdout).split("\0"):
            head, _, path = entry.partition("\t")
            head, name = head.split(" "), path[len(where) + 1:]
            if (len(head) == 4 and head[0] == "H" and head[3] == "0"
                    and head[1] in ("100644", "100755") and "/" not in name):
                out[name] = head[2]
    return out


def _git_modified():
    """Tracked filenames whose content is not the index's, or None. The
    settings that let git answer without looking are switched off."""
    where = os.path.relpath(RESEARCH_DIR, REPO)
    r = subprocess.run(
        ["git", "-C", REPO, "-c", "core.fsmonitor=false",
         "-c", "core.checkStat=default", "ls-files", "-m", "-z", "--", where],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if r.returncode != 0:
        return None
    return {p[len(where) + 1:] for p in os.fsdecode(r.stdout).split("\0")}


def _is_blob(raw, sha):
    import hashlib
    h = hashlib.sha1 if len(sha) == 40 else hashlib.sha256
    return h(b"blob %d\0" % len(raw) + raw).hexdigest() == sha


def _seed(scan, todo, blobs, lock):
    """(shared index, {row: its row there}, lock) for files that are, right
    now, blobs some clone has parsed already. With much left to parse, the
    lock is the one under which to do it and publish the result."""
    directory = _shared_graph_dir()
    if directory is None:
        return None, {}, None
    rows, building = scan.rows(), None
    for attempt in range(2):
        shared, seeds = _open_index(directory), {}
        known = {pair: i for i, pair in enumerate(
            zip(shared.names, shared.shas()))} if shared else {}
        for row in todo if known else ():
            name, mtime, size, _ = rows[row]
            at = known.get((name, blobs.get(name)))
            if (at is not None and shared.ints("size")[at] == size
                    and _settled(mtime, scan.began)):
                seeds[row] = at
        if len(todo) - len(seeds) < SEED_MIN:
            break
        # A fleet of clones starting together should parse the project once
        # between them, not once each.
        building = building or _RefreshLock(directory, above=lock)
        if building.take() or attempt:
            break
        if not building.wait():
            break
    if seeds:
        # git has to vouch for the very version that was scanned: the
        # signature must be the same before it looked and after.
        modified = _git_modified()
        after = {row[0]: row for row in _Scan(scan.directory).rows()}
        seeds = {} if modified is None else {
            row: at for row, at in seeds.items()
            if rows[row][0] not in modified
            and after.get(rows[row][0]) == rows[row]}
    return shared, seeds, building


def _publish(index, shared, building):
    """Leave this clone's parses of committed files for the next clone."""
    records, sizes = index.records(), index.ints("size")
    mine = [i for i, r in enumerate(records) if r[-1]]
    if not mine:                           # no git, or too small to bother
        return
    whole = len(mine) == len(records)      # nothing here but committed files
    added = sum(1 for i in mine if i in index.committed)
    if added < SEED_MIN and not (whole and (
            shared is None or shared.content != index.content)):
        return
    if building is None:
        building = _RefreshLock(_shared_graph_dir())
        if not building.take():
            return
    rows, recs, copied = [], [], {}        # copied: row here -> row there
    logs = shared.logs if shared else []
    where = {id(log): i for i, log in enumerate(logs)}
    for i in mine:
        r = records[i]
        if i in index.committed:
            copied[i] = len(rows)
            r = r[:6] + (_NO_LOG,) + r[7:]
        else:
            r = r[:6] + ((where[id(index.logs[r[6]])] if r[6] != _NO_LOG
                          else _NO_LOG),) + r[7:]
        rows.append((index.names[i], 0, sizes[i], 0))
        recs.append(r)
    if shared and len(shared.names) < 2 * len(rows):
        # other branches' versions, until they outnumber ours
        have = {(row[0], r[-1]) for row, r in zip(rows, recs)}
        for name, size, r in zip(shared.names, shared.ints("size"),
                                 shared.records()):
            if (name, r[-1]) not in have:
                rows.append((name, 0, size, 0))
                recs.append(r)
    out = _Index()
    out.logs = list(logs)
    out.assemble(rows, recs)
    log = out.own_log(building.directory)
    for pairs in index.in_parts(list(copied)):
        log = out.keep(building.directory,
                       {copied[i]: pair for i, pair in pairs.items()}, log)
        building.beat()
    base = index if whole else shared
    if base:
        out.content, out.derived = base.content, base.derived
        out.lint, out.solve = base.lint, base.solve
        out.parts["state"] = base.parts["state"]
    # clones hold the old log by name; give them a day to move on
    out.save(building.directory, 86400)
    parent, now = os.path.dirname(building.directory), time.time()
    for name in os.listdir(parent):      # left by versions nobody runs now
        other = os.path.join(parent, name)
        if other != building.directory and now - os.path.getmtime(other) > 7 * 86400:
            shutil.rmtree(other, ignore_errors=True)


def _watch_artifacts(nodes, lint, repo):
    """What the artifact findings rest on besides the sources: [paths cited
    but missing, paths cited and there]. None when a finding cannot be traced
    to its path: then lint always reruns."""
    reported = {m for _, rule, m in lint
                if rule == "artifact" and ": malformed artifact entry: " not in m}
    missing, there, explained = set(), set(), set()
    for node in nodes.values():
        for p in node.get_list("artifacts"):
            if not isinstance(p, str):
                continue
            message = _artifact_message(node, p)
            if message in reported:
                missing.add(p)
                explained.add(message)
            else:
                there.add(p)
    return None if reported - explained else [sorted(missing), sorted(there)]


def _artifacts_as_cached(index, repo, edited):
    """Would lint say the same about artifacts now? That one has appeared is
    always checked, or its error would outlive it; that one has gone, only
    when sources changed too — `check` is what looks for that."""
    if index.watch is None:
        return False

    def found(paths):
        absent = [p for p in paths if not os.path.exists(os.path.join(repo, p))]
        return len(paths) - len(absent) + len(
            existing_git_objects(repo, [p for p in absent if ":" in p]))

    missing, there = index.watch
    return not found(missing) and (not edited or found(there) == len(there))


def _restore(index, nodes, errors, repo):
    """The Graph a solve would give, from what `index` recorded of one."""
    graph = None
    if index.parts["state"] and hasattr(Graph, "export_state"):
        try:
            graph = Graph(nodes, [], repo,
                          state=json.loads(bytes(index.parts["state"])))
        except Exception as e:       # not a state this solver understands
            TELEMETRY_EXTRA["cache_error"] = repr(e)[:200]
            for node in nodes.values():
                node.status, node.reachable = None, False
                node.status_reasons, node.blocked_on = [], []
    if graph is None:            # with what lint found: it disables routes
        graph = Graph(nodes, list(errors), repo)
    graph.errors[:] = errors + index.solve
    return graph


def _finish(graph, index, hit, started, **phases):
    graph.compile_errors = list(graph.errors)
    # identifies everything graph.json is made from; None when not known
    graph.source_manifest = index.content if index else None
    graph._index = index         # which version of each file that was
    graph.cache_hit = hit
    TELEMETRY_EXTRA.update({
        "cache_hit": hit, "nodes": len(graph.nodes),
        "claims": len(graph.claims), "routes": len(graph.routes),
        "phases_ms": {name: round(ns / 1_000_000, 2)
                      for name, ns in phases.items()}})
    return graph, graph.errors


def _read_changed(scan, old, repo, lock):
    """The table for what `scan` found, reading only files that neither `old`
    nor another clone has parsed in that very version. Returns (index,
    {row: Node just parsed}, shared index, lock to publish under)."""
    rows = scan.rows()
    known = dict(zip(old.signatures(), old.records())) if old else {}
    found = [known.get(row) for row in rows]
    todo = [i for i, r in enumerate(found) if r is None]
    index = _Index()
    index.logs = list(old.logs) if old else []
    shared = building = None
    blobs = _git_blobs() if len(todo) >= SEED_MIN else {}
    if blobs:
        shared, seeds, building = _seed(scan, todo, blobs, lock)
        theirs = shared.records() if seeds else []
        for i, j in seeds.items():
            r = theirs[j]
            found[i] = r if r[6] == _NO_LOG else (
                r[:6] + (r[6] + len(index.logs),) + r[7:])
        index.logs += shared.logs if seeds else []

    from hashlib import blake2b
    kept, records, parsed, held = [], [], {}, 0
    for row, record in zip(rows, found):
        if record is None:
            name, errs, one = row[0], [], {}
            path = os.path.join(scan.directory, name)
            try:
                text, raw, st = _read_source(path)
            except FileNotFoundError:         # deleted since the scan
                continue
            load_node_text(text, path, one, errs, repo)
            node, meta, sha = one.get(name[:-3]), b"", blobs.get(name, "")
            if not (sha and st and _is_blob(raw, sha)):
                sha = ""
            # A version that may still change goes in under a signature no
            # file has, so the next command reads it again.
            row = _signature(name, st) if st else (name, 0, 0, 0)
            if node is not None:
                node.sig = row if st else None
                meta = _dumps(node.meta).encode()
                parsed[len(kept)] = node
                index.fresh[len(kept)] = (meta, node.body.encode("utf-8"))
                held += len(raw)
                if sha:
                    index.committed.add(len(kept))
                if len(parsed) % 64 == 0 and (building or lock):
                    (building or lock).beat()
            record = (0, 0, 0, 0, 0, 0, _NO_LOG,
                      blake2b(meta, digest_size=16).digest(),
                      node.kind[0] if node else "-",
                      node.title if node else "", errs, sha)
        kept.append(row)
        records.append(record)
        if held > SPILL_BYTES:
            try:
                index.spill(CACHE_DIR, records, parsed)
                held = 0
            except OSError:      # a full or read-only disk: hold on to it all
                held = float("-inf")
    index.assemble(kept, records)
    if kept == rows:
        index.scan = scan
    return index, parsed, shared, building


def _compile_cached(research_dir, repo, use_cache, started):
    """compile_graph for this checkout's own research/, reusing what it can.
    Raises whatever goes wrong; the caller then compiles from scratch."""
    clock, lock = time.perf_counter_ns, None
    for attempt in range(3):
        old, scan = _open_index(CACHE_DIR), _Scan(research_dir)
        same = old is not None and old.matches(scan)
        if same:
            old.scan = scan
        if same and use_cache and _artifacts_as_cached(old, repo, False):
            graph = _restore(old, old.nodes(research_dir, repo),
                             old.load_errors() + old.lint, repo)
            return _finish(graph, old, True, started, cache=clock() - started)
        if same or attempt == 2:
            break
        lock = lock or _RefreshLock(CACHE_DIR)
        if lock.take():
            try:
                current = os.stat(os.path.join(CACHE_DIR, "nodes.idx")).st_ino
            except OSError:
                current = None
            if current == (old.file_id if old else None):
                break
        else:                # someone is on it: their result is ours too
            if not lock.wait():
                break

    index, parsed, shared, building = (
        (old, {}, None, None) if same else _read_changed(scan, old, repo, lock))
    before = (old.lint, old.solve) if same else None
    nodes = index.nodes(research_dir, repo, parsed)
    loaded = clock()

    # Lint and the solver read frontmatter and never bodies, so when every
    # file's frontmatter is what it was, so is all that follows from it.
    base = old if old and old.derived and old.content == index.content else None
    errors = index.load_errors()
    if base and use_cache and _artifacts_as_cached(base, repo, not same):
        lint, watch = base.lint, base.watch
    else:
        if lock:
            lock.beat()
        index.load(nodes.values(), "meta")
        lint = list(errors)
        lint_nodes(nodes, lint, repo)
        del lint[:len(errors)]
        watch = _watch_artifacts(nodes, lint, repo)
    errors += lint
    linted = clock()
    if lock:
        lock.beat()
    if not base and shared and shared.derived and shared.content == index.content:
        base = shared
    if base and base.lint != lint:   # an artifact came or went: routes that
        base = None                  # cite it change sides with it
    if base and use_cache:
        solve = base.solve
        graph = _restore(base, nodes, errors, repo)
    else:
        index.load(nodes.values(), "meta")
        graph = Graph(nodes, list(errors), repo)
        solve = graph.errors[len(errors):]
    solved = clock()

    index.lint, index.watch, index.solve = lint, watch, solve
    # Someone else refreshing right now will leave as good a cache.
    if not (lock and lock.busy) and before != (lint, solve):
        try:
            index.derive(graph, base if use_cache else None)
            index.save(CACHE_DIR, 600)
            if index.scan:
                index.remember(index.scan)
            if old is None and not (building and building.busy):
                _publish(index, shared, building)
        except Exception as e:       # costs speed, nothing else
            TELEMETRY_EXTRA["cache_error"] = repr(e)[:200]
    index.abandon()
    for held in (building, lock):
        if held:
            held.release()
    return _finish(graph, index, False, started, load=loaded - started,
                   lint=linted - loaded, solve=solved - linted,
                   total=clock() - started)


def compile_graph(research_dir=RESEARCH_DIR, repo=REPO, use_cache=True,
                  reuse_parses=True):
    """(graph, errors). `use_cache=False` lints and solves afresh but still
    reuses the parses of unchanged files; `reuse_parses=False` as well reads
    and writes no cache at all."""
    import gc
    started = time.perf_counter_ns()
    # Tens of thousands of objects that all survive: collecting while they are
    # made only walks them again and again.
    collecting = gc.isenabled()
    gc.disable()
    try:
        if (reuse_parses
                and os.path.abspath(research_dir) == os.path.abspath(RESEARCH_DIR)
                and os.path.abspath(repo) == os.path.abspath(REPO)):
            try:
                return _compile_cached(research_dir, repo, use_cache, started)
            except (_Irregular, FileNotFoundError):
                pass                 # for load_nodes to accept or complain
            except Exception as e:
                TELEMETRY_EXTRA["cache_error"] = repr(e)[:200]
        errors = []
        nodes = load_nodes(errors, research_dir, repo)
        loaded = time.perf_counter_ns()
        lint_nodes(nodes, errors, repo)
        linted = time.perf_counter_ns()
        graph = Graph(nodes, errors, repo)
        solved = time.perf_counter_ns()
        return _finish(graph, None, False, started, load=loaded - started,
                       lint=linted - loaded, solve=solved - linted,
                       total=solved - started)
    finally:
        if collecting:
            gc.enable()


LINT_COUNTS = {}  # rule -> times fired this run, for telemetry


def report_errors(errors, fail_on_warning=False, brief=False, first=None):
    # brief (query commands): errors in full, warnings collapsed to one
    # line. Re-printing every warning on every invocation trains agents
    # to append 2>/dev/null, which then swallows real errors too.
    # first (check): the ids that changed. Whatever fails is printed in full;
    # of each kind of warning only the first few, those about a changed page
    # before the others, and then how many there are.
    n = 0
    warnings = [m for s, _, m in errors if s == "warning"]
    collapse = brief and not fail_on_warning
    shown, left = {}, {}
    if first is not None and not fail_on_warning:
        def foreign(error):
            head = error[2].split("\n", 1)[0]
            return error[0] == "warning" and first.isdisjoint(
                re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]*", head))
        errors = sorted(errors, key=foreign)
    lacking = [m for _, rule, m in errors if rule == "artifact" and NOT_HERE.match(m)]
    if lacking:
        pages = {NOT_HERE.match(m).group(1, 2) for m in lacking}
        routes = sum(kind == "route" for _, kind in pages)
        print(f"ERROR: {routes} route(s) and {len(pages) - routes} claim page(s) cannot be "
              "checked in this shallow clone: it lacks commits their artifacts are pinned "
              "to. Such a route does not count here, whatever it is worth; "
              + fetch_pins(lacking), file=sys.stderr)
    for sev, rule, msg in errors:
        LINT_COUNTS[rule] = LINT_COUNTS.get(rule, 0) + 1
        if lacking and rule == "artifact" and NOT_HERE.match(msg):
            n += 1
            continue
        if sev == "warning" and collapse:
            continue
        if sev == "warning" and first is not None and not fail_on_warning:
            shown[rule] = shown.get(rule, 0) + 1
            if shown[rule] > HINT_LIMIT:
                left[rule] = left.get(rule, 0) + 1
                continue
        print(f"{sev.upper()}: {msg}", file=sys.stderr)
        n += sev == "error" or (fail_on_warning and sev == "warning")
    if collapse and warnings:
        print(f"({len(warnings)} graph warning(s) — `cairn check` for details)",
              file=sys.stderr)
    if left:
        print(f"... and {sum(left.values())} more warning(s): " + ", ".join(
            f"{count} {rule}" for rule, count in sorted(left.items()))
            + " (`cairn check --json` lists all)", file=sys.stderr)
    return n


# ---------------------------------------------------------------------------
# Similarity / search — transparent token overlap, no magic
# ---------------------------------------------------------------------------

TEXT_STOPWORDS = {"the", "and", "for", "with", "from", "into", "are",
                  "its", "this", "that", "one", "two", "via", "under", "over"}
_ALNUM = "abcdefghijklmnopqrstuvwxyz0123456789"
# every word the index ignores: stopwords, and one or two characters but "no"
_DROPPED = frozenset(TEXT_STOPWORDS | set(_ALNUM)
                     | {a + b for a in _ALNUM for b in _ALNUM}) - {"no"}
# ASCII capitals to lower case, letters and digits to themselves, the rest blank
_WORD_BYTES = bytes(ord(chr(c).lower()) if chr(c).lower() in _ALNUM else 32
                    for c in range(128)) + b" " * 128


def _ascii_lower(text):
    """UTF-8 of `text`, lower-cased as far as [a-z0-9] can tell."""
    # The dotted capital I and the Kelvin sign are the only characters outside
    # ASCII whose lower case contains ASCII letters.
    if "İ" in text or "K" in text:
        text = text.lower()
    return text.encode("utf-8", "surrogatepass").lower()


def _words(text):
    """re.findall(r"[a-z0-9]+", text.lower()), at memory speed."""
    return _ascii_lower(text).translate(_WORD_BYTES).decode("ascii").split()


def _tokens(text):
    return set(_words(text)) - _DROPPED


def _contained(text, words):
    """The members of `words` (as `_tokens` makes them) that occur in `text`.

    Answers a few questions about a document without tokenizing it.
    """
    data, found = _ascii_lower(text), set()
    for word in words:
        needle = word.encode("ascii")
        at = data.find(needle)
        while at >= 0:
            end = at + len(needle)
            if (_WORD_BYTES[data[at - 1]] == 32 if at else True) and (
                    end == len(data) or _WORD_BYTES[data[end]] == 32):
                found.add(word)
                break
            at = data.find(needle, at + 1)
    return found


# The text index. A corpus is a list of documents in key order, each with a
# stamp that identifies its text. A segment is one immutable file of posting
# lists over the documents it was built from; a document is answered from a
# segment only while key and stamp both still match, and read directly
# otherwise, so an edit costs one document and nothing can go stale. The stamp
# of a committed node is its git blob, the same in every checkout, so a base
# file goes to <shared>/graph/, and the first checkout builds it for all. Files are
# replaced whole and never written in place: readers take no lock, and an
# unreadable, foreign or missing file only means more direct reading.
#
#   titles   words of title + id                  similar_nodes
#   nodes    words of title + id, and of the body search
#   notes    words of file name, and of the text  search --notes, context
#   claims   words and adjacent word pairs        duplicates, compose hints
#
# Each corpus has a base file and a small "-recent" one for what changed since.
TEXT_FORMAT = 2
TEXT_SCAN = 256  # documents read directly before indexing them pays off
# A file edited twice within one clock tick keeps its stamp, so text this fresh
# is never stored; two seconds covers the coarsest file systems.
_TEXT_SETTLED = time.time_ns() - 2_000_000_000
_TEXT_ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, IndexError,
                KeyError, OverflowError, MemoryError)


_TEXT_DAMAGED = set()  # index files this process found unreadable


class _DamagedIndex(Exception):
    """An index file opened well and failed in the middle of a question."""


def _despite_damage(ask):
    """`ask()`, once more without each index file that turns out damaged."""
    while True:
        try:
            return ask()
        except _DamagedIndex as e:
            _TEXT_DAMAGED.add(e.args[0])


def _text_version():
    return f"{TEXT_FORMAT} {__version__} {sys.byteorder}"


def _text_path(name, directory=None):
    return os.path.join(directory or CACHE_DIR, f"text-{name}.sqlite3")


def _popcount(bits):
    return bits.bit_count() if hasattr(bits, "bit_count") else bin(bits).count("1")


def _flags(bits, size):
    """The bitmap as a string of "0" and "1", document 0 first."""
    return bin(bits | 1 << size)[:2:-1]


def _ones(bits, limit=-1):
    """Positions of the set bits, lowest first; at most `limit` when >= 0."""
    out = []
    if 0 <= limit < 32:
        while bits and len(out) < limit:
            low = bits & -bits
            out.append(low.bit_length() - 1)
            bits ^= low
        return out
    text = bin(bits)[:1:-1]
    at = text.find("1")
    while at >= 0 and len(out) != limit:
        out.append(at)
        at = text.find("1", at + 1)
    return out


def _counters(bitmaps):
    """Add up bitmaps column by column: the binary digits of every document's
    count, as one bitmap per digit."""
    planes = []
    for carry in bitmaps:
        for i, plane in enumerate(planes):
            if not carry:
                break
            planes[i], carry = plane ^ carry, plane & carry
        if carry:
            planes.append(carry)
    return planes


def _counted(planes, count, among):
    """Documents in `among` whose count is exactly `count`."""
    if count >> len(planes):
        return 0
    for i, plane in enumerate(planes):
        among &= plane if count >> i & 1 else ~plane
        if not among:
            break
    return among


class _Segment:
    """Posting lists over numbered documents, in memory or in one file.

    A list is stored as document numbers while that is shorter than a bitmap
    of the corpus, and as the bitmap from there on.
    """

    def __init__(self, keys, stamps, db=None, name=None):
        self.keys, self.stamps, self.db, self.name = keys, stamps, db, name
        self.rows = {}
        self.size = (len(keys) + 7) // 8
        self.code = "H" if len(keys) <= 1 << 16 else "I"
        self.pair_code = "H"  # width of the word ids in pair lists
        self._bits, self._holders, self._pairs = {}, {}, {}

    def __del__(self):
        if self.db is not None:
            self.db.close()

    @classmethod
    def open(cls, name, directory=None):
        file = path = _text_path(name, directory)
        if file in _TEXT_DAMAGED:
            return None
        for char, escape in (("%", "%25"), ("?", "%3f"), ("#", "%23")):
            path = path.replace(char, escape)
        db = None
        try:
            # immutable: the file is only ever replaced, so skip all locking
            db = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
            meta = dict(db.execute("SELECT key, value FROM meta"))
            if meta["version"] != _text_version():
                raise ValueError("another version's index")
            keys = meta["keys"].decode("utf-8", "surrogatepass").split("\0")
            stamps = meta["stamps"].decode("utf-8", "surrogatepass").split("\0")
            if len(keys) != len(stamps):
                raise ValueError("damaged index")
            segment = cls(keys, stamps, db, file)
            segment.pair_code = meta["pair_code"]
            return segment
        except _TEXT_ERRORS:
            if db is not None:
                db.close()
            return None

    def write(self, name, directory=None):
        fd, tmp = tempfile.mkstemp(prefix=f"text-{name}-", suffix=".tmp",
                                   dir=directory or CACHE_DIR)
        db = None
        try:
            db = sqlite3.connect(tmp)
            db.executescript("""
                PRAGMA journal_mode=OFF;
                PRAGMA synchronous=OFF;
                CREATE TABLE meta (key TEXT PRIMARY KEY, value BLOB NOT NULL);
                CREATE TABLE words (word TEXT PRIMARY KEY, id INTEGER,
                                    a BLOB, b BLOB) WITHOUT ROWID;
            """)
            db.executemany("INSERT INTO meta VALUES (?, ?)", [
                ("version", _text_version()), ("pair_code", self.pair_code),
                ("keys", "\0".join(self.keys).encode("utf-8", "surrogatepass")),
                ("stamps", "\0".join(self.stamps).encode("utf-8", "surrogatepass"))])
            db.executemany("INSERT INTO words VALUES (?, ?, ?, ?)", (
                (word, *self.rows[word]) for word in sorted(self.rows)))
            db.commit()
            db.close()
            db = None
            os.fsync(fd)  # a crash must not leave a renamed but empty file
            os.replace(tmp, _text_path(name, directory))
            _TEXT_DAMAGED.discard(_text_path(name, directory))
        finally:
            os.close(fd)
            if db is not None:
                db.close()
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass

    def pack(self, numbers):
        from array import array
        if len(numbers) * array(self.code).itemsize < self.size:
            return array(self.code, numbers).tobytes()
        bits = bytearray(self.size)
        for i in numbers:
            bits[i >> 3] |= 1 << (i & 7)
        return bytes(bits)

    def row(self, word):
        """(id, a, b) of a word; blobs are None when it has no such list."""
        row = self.rows.get(word)
        if row is None:
            if self.db is not None:
                try:
                    row = self.db.execute(
                        "SELECT id, a, b FROM words WHERE word = ?",
                        (word,)).fetchone()
                except sqlite3.Error:
                    raise _DamagedIndex(self.name) from None
            row = self.rows[word] = row or (None, None, None)
        return row

    def numbers(self, blob):
        """The document numbers in a stored list."""
        if not blob:
            return ()
        if len(blob) == self.size:
            return _ones(int.from_bytes(blob, "little"))
        from array import array
        out = array(self.code)
        out.frombytes(blob)
        return out

    def bits(self, word, column=1):
        """The documents containing `word`, as a bitmap."""
        bits = self._bits.get((word, column))
        if bits is None:
            blob = self.row(word)[column] or b""
            if len(blob) != self.size:
                data = bytearray(self.size)
                for i in self.numbers(blob):
                    data[i >> 3] |= 1 << (i & 7)
                blob = data
            bits = self._bits[word, column] = int.from_bytes(blob, "little")
        return bits

    def key_bit(self, key):
        """Bitmap of the one document with this key, or 0."""
        from bisect import bisect_left
        i = bisect_left(self.keys, key)
        return 1 << i if i < len(self.keys) and self.keys[i] == key else 0

    def holders(self, feature):
        """Numbers of the documents with a word, or a (word, next word) pair."""
        found = self._holders.get(feature)
        if found is None:
            if isinstance(feature, str):
                found = self.numbers(self.row(feature)[1])
            else:
                found = self.pair(*feature)
            self._holders[feature] = found
        return found

    def pair(self, first, second):
        from array import array
        from bisect import bisect_left, bisect_right
        want, blob = self.row(second)[0], self.row(first)[2]
        if want is None or not blob:
            return ()
        table = self._pairs.get(first)
        if table is None:
            split = len(blob) // (array(self.pair_code).itemsize
                                  + array(self.code).itemsize)
            split *= array(self.pair_code).itemsize
            blob = memoryview(blob)
            table = self._pairs[first] = (blob[:split].cast(self.pair_code),
                                          blob[split:].cast(self.code))
        words, numbers = table
        at = bisect_left(words, want)
        return numbers[at:bisect_right(words, want, at)]

    def align(self, keys, stamps, wanted):
        """Which of documents `wanted` this segment knows in their current
        version: (bitmap over the segment, the rest of `wanted`)."""
        if (len(wanted) == len(self.keys) == len(keys) and keys == self.keys
                and stamps == self.stamps):
            return (1 << len(keys)) - 1, []
        at = dict(zip(self.keys, range(len(self.keys))))
        live, rest = bytearray(b"0") * len(self.keys), []
        for i in wanted:
            k = at.get(keys[i])
            if k is not None and self.stamps[k] == stamps[i]:
                live[~k] = 49  # "1", counted from the right as int() reads it
            else:
                rest.append(i)
        return int(live or b"0", 2), rest


def _text_segments(name, keys, stamps, build, settled=None, otherwise="scan",
                   portable=None):
    """Segments that between them know the current version of the corpus:
    ([(segment, bitmap of its live documents)], indices nobody knows).

    `build(indices)` indexes documents; `settled(i)` says a stamp can be
    trusted later, `portable(i)` that it means the same in every checkout. One
    process builds while the others do as `otherwise` says: "scan" the unknown
    documents, "build" a private index because that is cheap, or "wait" for
    the builder because everything else is dearer.
    """
    shared = _shared_graph_dir() if portable else None
    places = [(name, None), (name + "-recent", None)]
    if shared:
        places.append((name, shared))

    def covered():
        parts, rest = [], range(len(keys))
        for tier, directory in places:
            segment = _Segment.open(tier, directory) if rest else None
            if segment is not None:
                live, rest = segment.align(keys, stamps, rest)
                if live:
                    parts.append((segment, live, tier))
        return parts, rest

    def outdated():
        return [i for i in rest if stamps[i] and (settled is None or settled(i))]

    def base_files():
        """What the full indexes know, and the documents they do not."""
        base, known = [], range(len(keys))
        for segment, _, tier in parts:
            if tier == name:
                live, known = segment.align(keys, stamps, known)
                base.append((segment, live, tier))
        return base, list(known)

    def needs_base():
        return not base or len(unknown) > len(keys) // 8 + TEXT_SCAN

    parts, rest = covered()
    fresh = outdated()
    if len(fresh) > TEXT_SCAN:
        lock = _text_lock(name, 60.0 if otherwise == "wait" else 0.0)
        above = None
        try:
            if lock is not None:
                parts, rest = covered()  # somebody may just have finished
                fresh = outdated()
            base, unknown = base_files()
            if (shared and lock is not None and len(fresh) > TEXT_SCAN
                    and needs_base()):
                # another checkout may be at it: one build does for all
                above = _text_lock(name, 60.0, shared)
                parts, rest = covered()
                fresh = outdated()
                base, unknown = base_files()
            if len(fresh) > TEXT_SCAN and (lock is not None or otherwise != "scan"):
                tier, wanted, where = name + "-recent", set(unknown), None
                if needs_base():
                    base, tier, wanted = [], name, set(range(len(keys)))
                skip = set(rest).difference(fresh)
                chosen = [i for i in range(len(keys)) if i in wanted and i not in skip]
                if above is not None and tier == name:
                    # Not over a young one: checkouts of two distant branches
                    # would keep replacing each other's.
                    if (2 * sum(map(portable, chosen)) >= len(chosen)
                            and not _young_text(name, shared)):
                        where = shared
                segment = build(chosen)
                if lock is not None:
                    try:
                        segment.write(tier, where)
                    except _TEXT_ERRORS:
                        pass  # a full or read-only disk: this run still has it
                parts = base + [(segment, (1 << len(chosen)) - 1, tier)]
                rest = sorted(skip)
        finally:
            for held in (above, lock):
                if held is not None:
                    held.close()
    return [(segment, live) for segment, live, _ in parts], list(rest)


def _young_text(name, directory):
    try:
        age = time.time() - os.path.getmtime(_text_path(name, directory))
    except OSError:
        return False
    return age < 3600 and _Segment.open(name, directory) is not None


def _text_lock(name, patience, directory=None):
    """The right to build one index, or None when it cannot be had in time."""
    directory = directory or CACHE_DIR
    try:
        os.makedirs(directory, exist_ok=True)
        lock = open(os.path.join(directory, f"text-{name}.lock"), "a")
    except OSError:
        return None
    started, told = time.monotonic(), False
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            waited = time.monotonic() - started
            if waited >= patience:
                lock.close()
                return None
            if waited > 2 and not told:
                told = True
                _say(f"another process is indexing the text of this project; "
                     f"waiting for its result (at most {patience:.0f} s)")
            time.sleep(0.05)
    for fn in os.listdir(directory):  # left by a builder that was killed
        if fn.startswith((f"text-{name}-", f"text-{name}.")) and fn.endswith(".tmp"):
            try:
                os.unlink(os.path.join(directory, fn))
            except OSError:
                pass
    return lock


def _index_words(keys, stamps, texts):
    """A segment over (heading, body) texts: the documents with a word in the
    heading, and those with it anywhere. With body None only headings are
    indexed, along with how many words each has."""
    from array import array
    segment = _Segment(keys, stamps)
    heads, fulls, sizes = {}, {}, {}     # arrays: a list takes ten times as much
    for i, (heading, body) in enumerate(texts):
        head = _tokens(heading)
        for word in head:
            heads.setdefault(word, []).append(i)
        if body is None:
            sizes.setdefault(f"#{len(head)}", []).append(i)
            continue
        for word in head | _tokens(body):
            if word in fulls:
                fulls[word].append(i)
            else:
                fulls[word] = array("I", (i,))
    for word in fulls or heads:
        segment.rows[word] = (None,
                              segment.pack(heads[word]) if word in heads else None,
                              segment.pack(fulls[word]) if fulls else None)
    for size, numbers in sizes.items():
        segment.rows[size] = (None, segment.pack(numbers), None)
    return segment


def _index_pairs(keys, stamps, texts):
    """A segment over plain texts: the documents with a word, and for each word
    every (following word, document), sorted, as two parallel arrays."""
    from array import array
    segment = _Segment(keys, stamps)
    ids, holders, following = {}, [], []
    shift = len(keys).bit_length()
    for i, text in enumerate(texts):
        words = [word for word in _words(text) if word not in _DROPPED]
        for word in set(words):
            if word not in ids:
                ids[word] = len(ids)
                holders.append(array("I"))
                following.append(array("Q"))
            holders[ids[word]].append(i)
        numbers = [ids[word] for word in words]
        for a, b in set(zip(numbers, numbers[1:])):
            following[a].append(b << shift | i)
    segment.pair_code = "H" if len(ids) <= 1 << 16 else "I"
    mask = (1 << shift) - 1
    for word, n in ids.items():
        entries = sorted(following[n])
        following[n] = None
        segment.rows[word] = (
            n, segment.pack(holders[n]),
            array(segment.pair_code, [e >> shift for e in entries]).tobytes()
            + array(segment.code, [e & mask for e in entries]).tobytes())
        holders[n] = None
    return segment


def _node_stamps(graph, nodes):
    """What identifies the text of each node: its git blob where the compile
    cache vouches for one, else the file version it was read from; "" when that
    is not known, or when the node does not come from the working tree."""
    if not nodes or os.path.dirname(nodes[0].path) != RESEARCH_DIR:
        return [""] * len(nodes)
    if hasattr(nodes[0], "sig"):
        index = getattr(graph, "_index", None)
        blobs = dict(zip(index.names, index.shas())) if index else {}
        return [blobs.get(n.id + ".md")
                or ("%d %d %d" % n.sig[1:] if n.sig else "") for n in nodes]
    # the manifest is only kept when it was the same before and after loading
    manifest = {e[0]: "%d %d %d" % tuple(e[1:])
                for e in getattr(graph, "source_manifest", None) or ()}
    return [manifest.get(n.id + ".md", "") for n in nodes]


def _is_blob_stamp(stamp):
    return bool(stamp) and " " not in stamp


def _text_settled(stamp):
    return _is_blob_stamp(stamp) or int(stamp.split(" ", 1)[0]) < _TEXT_SETTLED


def _load_bodies(nodes):
    prefetch = globals().get("prefetch_bodies")
    if prefetch is not None:
        prefetch(nodes)


def _with_bodies(nodes):
    """The nodes in turn, few of their bodies in memory at any time."""
    for at in range(0, len(nodes), 512):
        part = nodes[at:at + 512]
        borrowed = [n for n in part if "body" not in n.__dict__]
        _load_bodies(part)
        yield from part
        for n in borrowed:
            n.__dict__.pop("body", None)


class TitleIndex:
    """`nodes` prepared for many `similar_nodes` calls: pass it in their place.

    It describes the nodes as they were at the first call."""

    def __init__(self, nodes):
        self.nodes = nodes
        self._views = {}

    def view(self, kinds):
        """(segments, [(node, title words)] outside them, nodes by id)"""
        key = None if not kinds else tuple(kinds)
        if key not in self._views:
            nodes = [n for n in self.nodes.values() if not kinds or n.kind in kinds]
            parts, rest = [], nodes
            if len(nodes) > TEXT_SCAN:
                nodes.sort(key=lambda n: n.id)
                ids = [n.id for n in nodes]
                # keyed on the title itself, so any graph's nodes will do
                stamps = [n.title.replace("\0", " ") for n in nodes]

                def build(chosen):
                    return _index_words(
                        [ids[i] for i in chosen], [stamps[i] for i in chosen],
                        ((stamps[i] + " " + ids[i], None) for i in chosen))
                parts, rest = _text_segments("titles", ids, stamps, build,
                                             otherwise="build",
                                             portable=lambda i: True)
                rest = [nodes[i] for i in rest]
            self._views[key] = (
                parts, [(n, _tokens(n.title + " " + n.id)) for n in rest],
                {n.id: n for n in nodes} if parts else {})
        return self._views[key]

    def forget_damaged(self):
        self._views = {key: view for key, view in self._views.items() if not any(
            segment.name in _TEXT_DAMAGED for segment, _ in view[0])}


def similar_nodes(text, nodes, kinds=None, limit=5, threshold=0.5, exclude=(),
                  min_overlap=2):
    t = _tokens(text)
    if not t:
        return []
    index = nodes if isinstance(nodes, TitleIndex) else TitleIndex(nodes)

    def ask():
        if _TEXT_DAMAGED:
            index.forget_damaged()
        return _similar_nodes(t, index.view(kinds), limit, threshold, exclude,
                              min_overlap)
    return _despite_damage(ask)


def _similar_nodes(t, view, limit, threshold, exclude, min_overlap):
    parts, rest, by_id = view
    out = []
    for n, u in rest:
        if not u or n.id in exclude:
            continue
        inter = len(t & u)
        score = inter / min(len(t), len(u))
        if inter >= min_overlap and score >= threshold:
            out.append((round(score, 2), n))
    for segment, live in parts:
        # The same scores for a whole segment at once: the documents that share
        # exactly k words, cut by title length, form one bitmap per score.
        for nid in exclude:
            live &= ~segment.key_bit(nid)
        sizes = {}
        for m in range(1, len(t)):
            sizes[m] = segment.bits(f"#{m}") & live
        sizes[len(t)] = live & ~segment.bits("#0")
        for m in range(1, len(t)):
            sizes[len(t)] &= ~sizes[m]
        planes = _counters([segment.bits(word) for word in t])
        ranked = {}
        for inter in range(max(0, min_overlap), len(t) + 1):
            among = _counted(planes, inter, live)
            if not among:
                continue
            for m, sized in sizes.items():
                score = inter / m
                if inter <= m and score >= threshold and among & sized:
                    score = round(score, 2)
                    ranked[score] = ranked.get(score, 0) | among & sized
        found = []
        for score in sorted(ranked, reverse=True):
            # numbered in id order, so the lowest bits win a tie
            found += [(score, by_id[segment.keys[i]]) for i in _ones(
                ranked[score], limit - len(found) if limit >= 0 else -1)]
            if len(found) >= limit >= 0:
                break
        out += found
    return sorted(out, key=lambda x: (-x[0], x[1].id))[:limit]


def semantic_vectors(claims, only_ids=None, titles_only=False):
    """TF-IDF vectors over titles or complete claim text.

    Validation and theorem-neighbor hints use full text. The site's invisible
    layout links use titles: bodies make a large graph's transient vector
    index much larger while mostly clustering shared proof vocabulary.
    """
    import math
    from collections import Counter

    def feats(claim):
        words = [w for w in _words(claim.title if titles_only else
                                   claim.title + " " + claim.body)
                 if w not in _DROPPED]
        return set(words) | {a + "_" + b for a, b in zip(words, words[1:])}

    if not titles_only:
        _load_bodies(claims.values())
    selected = claims if only_ids is None else set(only_ids)
    docs = {cid: feats(claims[cid]) for cid in selected}
    df = Counter()
    for toks in docs.values():
        df.update(toks)
    if len(docs) < len(claims):
        relevant = set(df)
        for cid, claim in claims.items():
            if cid not in docs:
                df.update(feats(claim) & relevant)
    N = max(1, len(claims))
    # program-wide jargon carries no signal — but on a young graph a
    # proportional cutoff discards everything (in five claims, any word used
    # twice is "program-wide"), and two identical claims share every word by
    # definition, so the floor is what keeps the geometry alive early on.
    cutoff = max(3.0, 0.35 * N)
    # smoothed idf: log(N/df) is exactly 0 for a token every document has,
    # so an unsmoothed weighting gives two identical claims a zero vector
    # and a cosine of 0 — the one pair it most needs to score 1
    weight = {n: math.log(1 + N / n) for n in set(df.values()) if n <= cutoff}
    vectors = {}
    for cid in list(docs):
        toks = docs.pop(cid)
        vectors[cid] = {t: weight[df[t]] for t in toks if df[t] in weight}
    return vectors


class _ClaimText:
    """`semantic_vectors` of single claims, without reading all the others.

    How many claims contain a word or a pair of adjacent words comes from the
    index, corrected for the claims that changed since it was built. Pairs are
    tuples here and "a_b" in `semantic_vectors`; the weights are the same.
    """

    def __init__(self, graph):
        from collections import Counter
        self.claims = graph.claims
        self.total = max(1, len(self.claims))
        self.cutoff = max(3.0, 0.35 * self.total)
        ids = sorted(self.claims)
        nodes = [self.claims[cid] for cid in ids]
        stamps = _node_stamps(graph, nodes)

        def build(chosen):
            return _index_pairs(
                [ids[i] for i in chosen], [stamps[i] for i in chosen],
                (n.title + " " + n.body
                 for n in _with_bodies([nodes[i] for i in chosen])))
        parts, rest = _text_segments("claims", ids, stamps, build,
                                     lambda i: _text_settled(stamps[i]), "wait",
                                     lambda i: _is_blob_stamp(stamps[i]))
        self.parts = [(segment, live,
                       frozenset(_ones(live ^ (1 << len(segment.keys)) - 1)))
                      for segment, live in parts]
        _load_bodies([nodes[i] for i in rest])
        self.rest = {}
        self.rest = {ids[i]: self.features(ids[i]) for i in rest}
        self.changed = Counter()
        for features in self.rest.values():
            self.changed.update(features)
        self._df, self._vectors = {}, {}

    def features(self, cid):
        if cid in self.rest:
            return self.rest[cid]
        claim = self.claims[cid]
        words = [w for w in _words(claim.title + " " + claim.body)
                 if w not in _DROPPED]
        return set(words) | set(zip(words, words[1:]))

    def df(self, feature):
        n = self._df.get(feature)
        if n is None:
            n = self.changed.get(feature, 0)
            for segment, live, dead in self.parts:
                numbers = segment.holders(feature)
                n += len(numbers)
                if dead:
                    n -= sum(1 for i in numbers if i in dead)
            self._df[feature] = n
        return n

    def vector(self, cid):
        import math
        vector = self._vectors.get(cid)
        if vector is None:
            vector = self._vectors[cid] = {
                f: math.log(1 + self.total / self.df(f))
                for f in self.features(cid) if self.df(f) <= self.cutoff}
        return vector

    def may_reach(self, cid, mine, length, enough):
        """False once enough of the claim's own words are counted to know that
        its cosine with `mine` stays below `enough`."""
        import math
        if enough <= 0:
            return True
        features = self.features(cid)
        dot = sum(mine[f] ** 2 for f in features if f in mine)
        room = (dot / (length * enough)) ** 2 * (1 + 1e-9) - dot
        for feature in features:
            if room < 0:
                return False
            if feature not in mine:
                n = self.df(feature)
                if n <= self.cutoff:
                    room -= math.log(1 + self.total / n) ** 2
        return room >= 0


def nearest_established(graph, new_ids, limit=3, floor=0.12):
    """{id: [(cosine, established id), ...]}, best first, for claims `new_ids`:
    the established claims whose complete text is most like theirs."""
    return _despite_damage(lambda: _nearest_established(graph, new_ids, limit, floor))


def _nearest_established(graph, new_ids, limit, floor):
    import math
    out = {}
    text = _ClaimText(graph) if new_ids else None
    for cid in new_ids:
        mine = text.vector(cid)
        total = math.fsum(w * w for w in mine.values())
        length = math.sqrt(total) or 1.0
        # Both vectors weigh a shared word alike, so another claim is at least
        # as long as what it shares: cosine <= sqrt(dot) / length. The commonest
        # words together cannot lift anybody over the floor; leave their long
        # lists alone and give everybody the benefit of the doubt.
        skipped, counted = 0.0, []
        for feature, weight in sorted(mine.items(), key=lambda item: item[1]):
            weight *= weight
            if not counted and skipped + weight <= max(0.0, floor) ** 2 * total / 2:
                skipped += weight
            else:
                counted.append((feature, weight))
        near = []  # (dot product of the counted words, established id)
        for segment, live, _ in text.parts:
            dots = [0.0] * len(segment.keys)
            for feature, weight in counted:
                for i in segment.holders(feature):
                    dots[i] += weight
            near += [(dot, oid) for dot, oid, flag in zip(
                         dots, segment.keys, _flags(live, len(dots)))
                     if (dot or floor <= 0) and flag == "1"
                     and oid in graph.established]
        for oid, features in text.rest.items():
            if oid in graph.established:
                near.append((sum(w for f, w in counted if f in features), oid))
        near.sort(reverse=True)
        best = []
        for dot, oid in near:
            enough = best[-1][0] if len(best) == limit else floor
            if math.sqrt(dot + skipped) / length + 1e-9 < enough:
                break  # nor can anybody further down
            if oid != cid and text.may_reach(oid, mine, length, enough):
                score = cosine(mine, text.vector(oid))
                if score >= floor:
                    best = sorted(best + [(score, oid)], reverse=True)[:limit]
        out[cid] = best
    return out


def cosine(u, v):
    import math
    if len(v) < len(u):
        u, v = v, u
    # fsum rounds once, whatever the order: a plain sum follows the set order of
    # the words, which would let the hash seed pick between equal neighbours
    num = math.fsum(w * v[t] for t, w in u.items() if t in v)
    du = math.sqrt(math.fsum(w * w for w in u.values()))
    dv = math.sqrt(math.fsum(w * w for w in v.values()))
    return num / (du * dv) if du and dv else 0.0


def semantic_affinity(vecs, threshold=0.16, per_node=3,
                      candidate_features=8, candidate_limit=32,
                      candidate_posting=64):
    """Bounded approximate neighbors for the site's invisible layout links.

    Rare features nominate a small candidate pool, then the final weights use
    exact cosine over the complete vectors. Common vocabulary is deliberately
    ineligible to nominate a pair: it creates quadratic work and poor layout
    signal, while still contributing to the score of a pair nominated by a
    more discriminating feature.
    """
    import math
    postings = {}
    norms = {}
    for cid, vector in vecs.items():
        norms[cid] = math.sqrt(sum(weight * weight for weight in vector.values()))
        for token in vector:
            postings.setdefault(token, []).append(cid)
    pairs = []
    for cid, vector in vecs.items():
        votes = {}
        rare = [token for token in vector
                if 1 < len(postings[token]) <= candidate_posting]
        rare.sort(key=lambda token: len(postings[token]))
        for token in rare[:candidate_features]:
            peers = postings[token]
            weight = vector[token]
            for other in peers:
                if other > cid:
                    votes[other] = votes.get(other, 0.0) + weight * vecs[other][token]
        candidates = votes
        if len(votes) > candidate_limit:
            candidates = sorted(votes, key=lambda other: (votes[other], other),
                                reverse=True)[:candidate_limit]
        length = norms[cid]
        for other in candidates:
            # shared features cannot outweigh the shorter vector
            if (min(length, norms[other]) + 1e-9
                    < threshold * max(length, norms[other])):
                continue
            left, right = vector, vecs[other]
            if len(right) < len(left):
                left, right = right, left
            dot = sum(weight * right.get(token, 0.0)
                      for token, weight in left.items())
            denom = norms[cid] * norms[other]
            score = dot / denom if denom else 0.0
            if score >= threshold:
                pairs.append((score, cid, other))
    pairs.sort(reverse=True)
    counts, affinity = {}, []
    for score, left, right in pairs:
        if counts.get(left, 0) < per_node and counts.get(right, 0) < per_node:
            affinity.append({"a": left, "b": right,
                             "w": round(min(1.0, score), 2)})
            counts[left] = counts.get(left, 0) + 1
            counts[right] = counts.get(right, 0) + 1
    return affinity


NEGATIONS = {"no", "not", "non", "never", "cannot", "neither", "nor",
             "fails", "failure", "without", "false", "counterexample",
             "refuted", "impossible", "obstruction"}

# Numerals and enumerator words name parameters, cases, and bounds rather than
# disposable prose.  A title-only signature is intentionally conservative:
# two claims about different ranks, indices, or enumerated cases are different
# propositions even when every other word is identical.  Bodies and ids are
# not used here, so an incidental citation or a copy-number suffix cannot hide
# a genuine duplicate.
PARAMETER_WORDS = {
    "zero", "one", "two", "three", "four", "five", "six", "seven",
    "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
    "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
    "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
    "hundred", "thousand", "million", "billion",
    "first", "second", "third", "fourth", "fifth", "sixth", "seventh",
    "eighth", "ninth", "tenth", "middle", "last",
}


def _parameter_signature(text):
    return tuple(sorted(tok for tok in re.findall(r"[a-z0-9]+", text.lower())
                        if tok.isdigit() or tok in PARAMETER_WORDS))


def _negation_signature(text):
    """Logical-negation markers, with multiplicity.

    A boolean is not enough: ``non-hyperlinear`` and ``no non-hyperlinear``
    both contain a negative-looking token, but the second adds a genuine
    proposition-level negation. Duplicate/restatement checks must preserve
    that difference rather than normalising it away.
    """
    norm = re.sub(r"n['’]t\b", " not", text.lower())
    counts = {}
    for tok in re.findall(r"[a-z0-9]+", norm):
        if tok in NEGATIONS:
            counts[tok] = counts.get(tok, 0) + 1
    return tuple(sorted(counts.items()))


# Both gates must fire. Calibrated against a 449-claim program: every
# false positive there scored below 0.10 on the meaning gate, while the
# two pairs authors had actually annotated as confusable scored 0.37 and
# 0.45 — a clean separation with room on both sides.
DUP_LEXICAL, DUP_MEANING = 0.6, 0.25

HINT_LIMIT = 10  # a wall of hints is read as one hint and then skipped
BATCH_LIMIT = 200  # more changed files than this are an import, not an edit


def _similar_titles(claims, only_ids):
    """(cid, oid) with title words overlapping by DUP_LEXICAL or more, each
    unordered pair once, in claim order.

    Order the words of every title from rare to common, and look at the first
    one a pair has in common, at place i of k words and j of m: what they share
    is at most min(k - i, m - j) words, and sets that similar share at least
    `needed(k, m)`. So only the rare end of a title is worth looking up, and
    whole groups of equally long titles can be passed over.
    """
    import math
    from collections import Counter
    toks = {cid: _tokens(c.title) for cid, c in claims.items()}
    seen, need = Counter(), {}
    for words in toks.values():
        seen.update(words)

    def needed(k, m):
        if (k, m) not in need:
            share = DUP_LEXICAL / (1 + DUP_LEXICAL) * (k + m)
            need[k, m] = max(2, math.ceil(share - 1e-9))
        return need[k, m]

    def rarest(words):
        k = len(words)
        # no partner can be shorter than this, nor share fewer words
        keep = k - needed(k, math.ceil(DUP_LEXICAL * k - 1e-9)) + 1
        return sorted(words, key=lambda word: (seen[word], word))[:max(0, keep)]

    probes = {cid: rarest(toks[cid]) for cid in claims
              if only_ids is None or cid in only_ids}
    wanted = {word for words in probes.values() for word in words}
    postings = {}  # word -> {(title length, place of the word): claims}
    for cid, words in toks.items():
        for j, word in (enumerate(probes[cid]) if only_ids is None else
                        ((0, word) for word in words & wanted)):
            postings.setdefault(word, {}).setdefault((len(words), j), []).append(cid)
    for cid, words in probes.items():
        mine, found = toks[cid], set()
        k = len(mine)
        for i, word in enumerate(words):
            for (m, j), group in postings[word].items():
                if min(k - i, m - j) >= needed(k, m):
                    found.update(group)
        for oid in sorted(found):
            if oid == cid or (oid < cid and oid in probes):
                continue  # report each unordered pair once
            shared = len(mine & toks[oid])
            if shared >= 2 and not (shared / (k + len(toks[oid]) - shared)
                                    < DUP_LEXICAL):
                yield cid, oid


def duplicate_findings(graph, only_ids=None, vecs=None):
    """(claim, candidate, score) triples not answered by distinct_from."""
    candidates, signatures = [], {}

    def signature(cid):  # a family of n variants meets in n^2 pairs
        if cid not in signatures:
            c = graph.claims[cid]
            signatures[cid] = (_parameter_signature(c.title),
                               _negation_signature(c.title + " " + c.id))
        return signatures[cid]

    for cid, oid in _similar_titles(graph.claims, only_ids):
        if (signature(cid) == signature(oid)
                and oid not in (graph.claims[cid].meta.get("distinct_from") or {})
                and cid not in (graph.claims[oid].meta.get("distinct_from") or {})):
            candidates.append((cid, oid))
    if not candidates:
        return []
    if vecs is None:
        def ask():
            text = _ClaimText(graph)
            return {cid: text.vector(cid) for pair in candidates for cid in pair}
        vecs = _despite_damage(ask)
    out = []
    for cid, oid in candidates:
        score = cosine(vecs.get(cid, {}), vecs.get(oid, {}))
        score = round(score, 2) if score >= DUP_MEANING else None
        if score is not None:
            out.append((cid, oid, score))
    return out


def all_duplicates(graph):
    """`duplicate_findings` of every claim. It is the dear half of a full check
    and depends on the claims alone, so whoever has the same ones, in this
    checkout or another, takes the result of the first.

    A result is found by a hash over the claims' git blobs. It lies in one of
    16 files, chosen by that hash, each with its lock: the same question is
    worked out once, and different ones seldom wait for each other.
    """
    claims = list(graph.claims.values())
    if len(claims) <= TEXT_SCAN:
        return duplicate_findings(graph)
    import hashlib
    stamps = _node_stamps(graph, claims)
    edited = [i for i, stamp in enumerate(stamps) if not _is_blob_stamp(stamp)]
    for i, claim in zip(edited, _with_bodies([claims[i] for i in edited])):
        distinct = claim.meta.get("distinct_from")
        stamps[i] = "text " + hashlib.sha256(repr((
            claim.title, claim.body, sorted(map(str, distinct or ())))).encode(
                "utf-8", "surrogatepass")).hexdigest()
    key = hashlib.sha256("\0".join(
        [_text_version()] + [f"{claim.id} {stamp}" for claim, stamp in zip(
            claims, stamps)]).encode("utf-8", "surrogatepass")).hexdigest()
    directory = _shared_graph_dir() or CACHE_DIR
    path = os.path.join(directory, f"text-duplicates-{key[0]}.json")

    def known():
        try:
            with open(path, encoding="utf-8") as f:
                held = json.load(f)
            found = [(a, b, score) for a, b, score in held["found"]]
            if (held["key"] == key and held["crc"] == zlib.crc32(
                    repr(found).encode()) and all(
                    a in graph.claims and b in graph.claims for a, b, _ in found)):
                return found
        except (OSError, ValueError, KeyError, TypeError):
            pass    # none yet, somebody else's, or damaged: work it out
        return None
    found = known()
    if found is not None:
        return found
    lock = _text_lock(f"duplicates-{key[0]}", 60.0, directory)
    try:
        found = known() if lock is not None else None
        if found is None:
            found = duplicate_findings(graph)
            if lock is not None:
                try:
                    _lock_publish(path, json.dumps({
                        "key": key, "crc": zlib.crc32(repr(found).encode()),
                        "found": found}))
                except OSError:
                    pass    # a full or read-only disk: this run still has it
    finally:
        if lock is not None:
            lock.close()
    return found


# ---------------------------------------------------------------------------
# TTL work locks. Scheduler state — never committed, never in the DSL.
# Filesystem backend here; the interface is the contract, the backend can
# become SQLite/service for distributed agents without touching semantics.
# ---------------------------------------------------------------------------

def _lock_path(nid):
    if not isinstance(nid, str) or ID_RE.fullmatch(nid) is None:
        raise SystemExit(f"malformed node id {nid!r}")
    return os.path.join(lock_dir(), f"{nid}.json")


def parse_ttl(s):
    m = re.fullmatch(r"(\d+)\s*([smhd])", s.strip())
    if not m:
        raise SystemExit(f"ambiguous ttl {s!r} — give a unit: 900s, 45m, 2h, 1d")
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def _load_lock(nid):
    try:
        with open(_lock_path(nid), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _expired(lock):
    return lock.get("expires_at", 0) <= time.time()


def _lock_mutex(flags=0):
    """Held until closed. A lock file may only be removed or replaced under
    it: the file a process judged expired can be somebody's fresh claim by
    the time it acts, and deleting that gives one hole two owners."""
    mtx = open(os.path.join(lock_dir(), ".mutex"), "a")
    try:
        fcntl.flock(mtx, fcntl.LOCK_EX | flags)
    except BaseException:
        mtx.close()
        raise
    return mtx


def read_lock(nid):
    lock = _load_lock(nid)
    return None if lock is None or _expired(lock) else lock


def _sweep_locks(nids):
    """Tidy up expired files. Never waits: if the mutex is busy or the
    directory is not ours to write, a later reader will do it."""
    try:
        with _lock_mutex(fcntl.LOCK_NB):
            for nid in nids:
                lock = _load_lock(nid)
                if lock is not None and _expired(lock):
                    os.unlink(_lock_path(nid))
    except OSError:
        pass


def all_locks():
    try:
        names = sorted(os.listdir(lock_dir()))
    except (FileNotFoundError, NotADirectoryError):
        return {}
    out, stale = {}, []
    for fn in names:
        nid = fn[:-5] if fn.endswith(".json") else ""
        if ID_RE.fullmatch(nid) is not None:
            lock = _load_lock(nid)
            if lock is None:
                continue
            if _expired(lock):
                stale.append(nid)
            else:
                out[nid] = lock
    if stale:
        _sweep_locks(stale)
    return out


def acquire_lock(nid, ttl_seconds):
    # Claims are identity-free and advisory: one team; TTL handles crashes.
    existing = read_lock(nid)
    if existing:     # the losers of a race need not queue for the mutex
        return None, existing
    os.makedirs(lock_dir(), exist_ok=True)
    with _lock_mutex():
        existing = read_lock(nid)
        if existing:
            return None, existing
        now = time.time()    # after the wait, or the wait eats into the ttl
        payload = {"node": nid, "acquired_at": now,
                   "ttl_seconds": ttl_seconds, "expires_at": now + ttl_seconds}
        # One fixed name, safe under the mutex: what a crash leaves here no
        # reader looks at, and the next claim on this node overwrites it.
        tmp = _lock_path(nid) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(payload, indent=1))
        os.replace(tmp, _lock_path(nid))
    return payload, None


def release_lock(nid):
    """Drop the active lock; False if there was none to drop."""
    held = read_lock(nid)
    if held is None:
        return False
    with _lock_mutex():
        if read_lock(nid) != held:
            return False     # it ended meanwhile; what is there now is new
        try:
            os.unlink(_lock_path(nid))
        except FileNotFoundError:
            return False
    return True


def fmt_remaining(lock):
    rem = int(lock["expires_at"] - time.time())
    return "expired" if rem < 0 else f"{rem // 60}m{rem % 60:02d}s remaining"


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

MARK = {"OPEN": "OPEN", "ESTABLISHED": "✓", "COMPLETE": "✓",
        "REFUTED": "REFUTED", "INVALIDATED": "✗"}


def status_of(graph, node):
    """The status to show a reader. The compiled one stands, but where only this
    clone's missing history makes a claim open, "open" would send somebody to
    prove it again."""
    return NOT_CHECKABLE if node.id in graph.not_checkable else node.status


def mark_of(graph, node):
    status = status_of(graph, node)
    return MARK.get(status, status)


def render_tree(graph, cid, locks, depth=0, seen=None, lines=None, max_depth=6):
    if lines is None:
        lines, seen = [], set()

    def show(cid, depth):
        """Add this claim and its routes, yielding each premise as (claim,
        depth) at the point where its own lines belong."""
        c = graph.claims[cid]
        ind = "  " * depth
        lockmark = " 🔒" if cid in locks else ""
        lines.append(f"{ind}{cid} [{mark_of(graph, c)}]{lockmark} {c.title}")
        if c.status == "REFUTED":
            lines.extend(f"{ind}  {reason}" for reason in c.status_reasons)
        if cid in seen or depth >= max_depth:
            if cid in seen:
                lines.append(f"{ind}  (…already shown)")
            return
        seen.add(cid)
        for rid in graph.routes_into.get(cid, ()):
            r = graph.routes[rid]
            lines.append(f"{ind}  ├ {rid} [{mark_of(graph, r)}] {r.title}")
            if r.status == "INVALIDATED":
                for reason in r.status_reasons:
                    lines.append(f"{ind}      {reason}")
            else:
                for q in graph.route_requires[rid]:
                    yield q, depth + 2

    # suspended generators instead of recursion: the caller picks max_depth
    stack = [show(cid, depth)]
    while stack:
        nested = next(stack[-1], None)
        if nested is None:
            stack.pop()
        else:
            stack.append(show(*nested))
    return lines


def last_missing_for(graph, cid):
    """Live routes for which this claim is the single open prerequisite."""
    return [rid for rid in graph.required_by.get(cid, [])
            if graph.routes[rid].status != "INVALIDATED"
            and graph.routes[rid].blocked_on == [cid]]


def claim_line(c, graph, locks, width=52):
    lock = locks.get(c.id)
    lockmark = f"  🔒 {fmt_remaining(lock)}" if lock else ""
    last = last_missing_for(graph, c.id) if c.status == "OPEN" else []
    lastmark = ""
    if last:
        more = f" +{len(last) - 1}" if len(last) > 1 else ""
        lastmark = f"  ⚑ last missing for {last[0]}{more}"
    title = c.title if len(c.title) <= width else c.title[:width - 1] + "…"
    return (f"{c.id:<36}  {title:<{width}}  "
            f"{mark_of(graph, c)}{lastmark}{lockmark}")


def why_chain(graph, cid, limit=8):
    anchors = sorted(set(graph.roots) | set(graph.goals))
    prev, queue = {a: None for a in anchors}, list(anchors)
    for u in queue:     # grows while it is walked: breadth first
        if cid in prev:
            break
        for rid in graph.routes_into.get(u, ()):
            if rid in graph.invalidated:
                continue
            for v in graph.route_requires[rid]:
                if v not in prev:
                    prev[v] = (u, rid)
                    queue.append(v)
    if cid not in prev:
        return None
    chain, cur = [], cid
    while prev.get(cur):
        parent, rid = prev[cur]
        chain.append((parent, rid, cur))
        cur = parent
    chain.reverse()
    return chain[:limit]


def derivation_lines(graph, cid, depth=0, seen=None):
    """`why established` tree, premises indented under what they prove."""
    if seen is None:
        seen = set()
    out, stack = [], [(cid, depth)]
    while stack:
        cid, depth = stack.pop()
        # indenting a chain of n steps costs n^2 characters, so past any depth
        # a person could read by eye the depth is written as a number
        ind = "  " * depth if depth < 1000 else f"[depth {depth}] "
        c = graph.claims[cid]
        if c.status != "ESTABLISHED":
            out.append(f"{ind}{cid} {status_of(graph, c)}")
            continue
        rid = graph.provenance.get(cid)
        if rid is None:
            out.append(f"{ind}{cid} ✓ (assumed)")
            continue
        reqs = graph.route_requires[rid]
        out.append(f"{ind}{cid} ✓ via {rid}" + ("" if reqs else "  (direct proof)"))
        if cid not in seen:
            seen.add(cid)
            stack.extend((q, depth + 1) for q in reversed(reqs))
    return out


def basis(graph, cid):
    """What `cid` rests on, down to the ends, each claim once and before what
    uses it, `cid` itself last: [(claim, [routes])]. A proved claim rests on the
    route that proves it, an open one on every live route into it."""
    def routes(c):
        if c in graph.refuted:
            return []
        if c in graph.established:
            return [graph.provenance[c]] if graph.provenance.get(c) else []
        return [r for r in graph.routes_into.get(c, ()) if r not in graph.invalidated]

    def visit(c):
        used = routes(c)
        return c, used, iter([q for r in used for q in graph.route_requires[r]])
    out, seen, stack = [], {cid}, [visit(cid)]
    while stack:                # no recursion: a chain can be thousands long
        c, used, premises = stack[-1]
        for q in premises:
            if q not in seen:   # routes of open claims may run in a circle
                seen.add(q)
                stack.append(visit(q))
                break
        else:
            stack.pop()
            out.append((c, used))
    return out


REVIEWS = "research-reviews/"
REVIEWS_DIR = os.path.join(REPO, "research-reviews")


def review_of(rid):
    """What the top of research-reviews/<route>.md says (see _verdict), or None
    without such a file."""
    try:
        with open(os.path.join(REVIEWS_DIR, f"{rid}.md"), encoding="utf-8") as f:
            return _verdict(f.read(4000))
    except (OSError, UnicodeDecodeError):
        return None


def basis_view(graph, cid, tree=None):
    """(lines, JSON rows, unproved ends) of `why CID --basis`; the reviews come
    from the working tree, or from the commit whose files `tree` lists."""
    items = basis(graph, cid)
    review = review_of
    if tree is not None:
        files = _reviews_in(tree, graph)
        texts = _texts(tree[path] for _, used in items for rid in used
                       for path in files.get(rid, ()))

        def review(rid):
            return "; ".join(_verdict(texts[tree[path]]) for path in files.get(rid, ())
                             if tree[path] in texts) or None
    number = {c: i for i, (c, _) in enumerate(items, 1)}
    rows, L = [], []
    reviewed = os.path.isdir(REVIEWS_DIR) if tree is None else REVIEWS[:-1] in tree
    ends = [c for c, used in items if not used and c not in graph.established]
    counts = {}
    for c, _ in items[:-1]:
        status = status_of(graph, graph.claims[c]).lower()
        counts[status] = counts.get(status, 0) + 1
    L.append(f"rests on {len(items) - 1} claim(s)" + (": " + ", ".join(
        f"{n} {status}" for status, n in sorted(counts.items())) if counts else ""))
    if ends:
        L.append(f"unproved ends ({len(ends)}): " + ", ".join(ends))
    unread = 0
    for c, used in items:
        claim, routes = graph.claims[c], []
        L.append(f"{number[c]:>4}. {c} [{mark_of(graph, claim)}] {claim.title}")
        for rid in used:
            requires = graph.route_requires[rid]
            line = f"      {rid}: " + ("needs " + ", ".join(
                str(number[q]) for q in requires) if requires else "direct proof")
            routes.append({"id": rid, "requires": list(requires)})
            if reviewed:
                verdict = routes[-1]["review"] = review(rid)
                unread += verdict is None
                line += f" · review: {verdict or 'none'}"
            L.append(line)
        if not used:
            L.append("      " + ("assumed" if c in graph.established else
                                 "proved false" if c in graph.refuted else
                                 "unproved end: no live route into it"))
        rows.append({"id": c, "node_status": claim.status, "title": claim.title,
                     "routes": routes})
    if unread:
        L.insert(1, f"routes without a review: {unread}")
    return L, rows, ends


def _goal_tree(graph, gid):
    """Breadth-first search under `gid` through live routes, as {claim: the
    claim it was reached from}, in the order reached. The keys are the cone of
    `gid`, and following the values from any of them is its shortest path up,
    so one search answers for every hole. Kept per compiled graph."""
    tree = graph._trees.get(gid)
    if tree is None:
        into, requires = graph.routes_into, graph.route_requires
        dead, queue = graph.invalidated, [gid]
        tree = graph._trees[gid] = {gid: None}
        for u in queue:     # grows while it is walked
            for rid in into.get(u, ()):
                if rid not in dead:
                    for q in requires[rid]:
                        if q not in tree:
                            tree[q] = u
                            queue.append(q)
    return tree


def goal_cone(graph, gid):
    """Claims on some live route-tree under `gid` — the set whose
    resolution can move `gid` through the routes recorded so far."""
    return set(_goal_tree(graph, gid))


def chain_to(graph, gid, cid):
    """Shortest live-route claim path cid -> ... -> gid, or None."""
    tree = _goal_tree(graph, gid)
    if cid not in tree:
        return None
    path = [cid]
    while tree[path[-1]] is not None:
        path.append(tree[path[-1]])
    return path


def chain_ends(graph, gid, cid):
    """chain_to for a reader: past six claims, the first five and the last."""
    tree, path = _goal_tree(graph, gid), [cid]
    while tree[path[-1]] is not None:
        path.append(tree[path[-1]])
        if len(path) > 6:
            return path[:5] + ["…", gid]
    return path


def undecomposed_open(graph):
    """Open claims with no live route into them — holes, independent of
    root-reachability (a goal's cone may extend past the root cover)."""
    return list(graph._undecomposed)


def actionable_frontier(graph):
    """Root frontier plus undecomposed holes in every open goal cone."""
    holes, undecomposed = set(graph.frontier), set(graph._undecomposed)
    for gid in graph.goals:
        if graph.claims[gid].status == "OPEN":
            holes.update(undecomposed.intersection(_goal_tree(graph, gid)))
    return sorted(holes, key=lambda h: (-graph.claim_impact[h], h))


def monotone_frontier_necessity(graph, gid, holes):
    """Return (connected, necessary, stable) for one obstruction-free cone.

    The old implementation solved the entire graph once per omitted hole.
    Necessity in a monotone AND/OR graph is a dataflow property: requirements
    combine by union and alternative routes combine by intersection. Integer
    bitsets compute every hole together after one connectivity solve.
    """
    if not holes:
        return None, set(), True
    positions = {h: i for i, h in enumerate(holes)}
    universe = (1 << len(holes)) - 1
    established, _, _, _, stable = graph._suppose(holes)
    if not stable:
        return None, set(), False
    connected = established.intersection(_goal_tree(graph, gid))
    if gid not in connected:
        return False, set(), True

    must = {h: 1 << i for h, i in positions.items()}
    plans = {}      # claim -> premises still to prove, per complete live route

    def expand(cid):
        """Record the plans of `cid`; its premises that have plans too."""
        plans[cid] = [
            [q for q in graph.route_requires[rid]
             if q in positions or q not in graph.established]
            for rid in graph.routes_into.get(cid, ())
            if rid not in graph.invalidated
            and all(q in connected for q in graph.route_requires[rid])]
        must[cid] = universe
        return iter([q for plan in plans[cid] for q in plan if q not in positions])

    # Settle premises before what they prove, so that without a cycle every
    # claim is computed once.
    order, stack = [], []
    if gid in graph.established:
        must.setdefault(gid, 0)
    elif gid not in positions:
        stack.append((gid, expand(gid)))
    while stack:
        cid, below = stack[-1]
        q = next((q for q in below if q not in plans), None)
        if q is None:
            order.append(cid)
            stack.pop()
        else:
            stack.append((q, expand(q)))

    # Bits are only ever lost, so the order cannot change the answer: a claim
    # is computed again when a premise changes after it, which takes a cycle.
    from heapq import heappop, heappush
    rank, users = {cid: i for i, cid in enumerate(order)}, {}
    for cid in order:
        for plan in plans[cid]:
            for q in plan:
                if q in rank:
                    users.setdefault(q, []).append(rank[cid])
    todo, queued = list(range(len(order))), set(range(len(order)))
    while todo:
        i = heappop(todo)
        queued.discard(i)
        cid, bits = order[i], universe
        for plan in plans[cid]:
            needs = 0
            for q in plan:
                needs |= must[q]
            bits &= needs
        if bits != must[cid]:
            must[cid] = bits
            for user in users.get(cid, ()):
                if user not in queued:
                    queued.add(user)
                    heappush(todo, user)

    necessary = {h for h, i in positions.items() if must[gid] & (1 << i)}
    return True, necessary, True


def frontier_view(graph, only_goal=None, with_necessity=True):
    """Group open holes by the goals they can serve.

    Necessity is an all-other-holes counterfactual only for monotone cones.
    If a live cone contains an invalidating claim, forcing every leaf can itself
    close a route; in that case Cairn lists the holes but deliberately does not
    label them necessary or claim that the mapped goal is disconnected.
    """
    holes = set(graph._undecomposed)
    gids = [only_goal] if only_goal else graph.goals
    goals, covered = [], set()
    for gid in gids:
        c = graph.claims[gid]
        g = {"id": gid, "node_status": c.status, "holes": [],
             "necessary": set(), "connected": None,
             "obstruction_sensitive": False,
             "counterfactual_unstable": False}
        covered.add(gid)
        if c.status == "OPEN":
            cone = _goal_tree(graph, gid)
            cone_holes = sorted(h for h in holes.intersection(cone) if h != gid)
            covered.update(cone_holes)
            g["holes"] = sorted(cone_holes,
                                key=lambda h: (-graph.claim_impact[h], h))
            g["obstruction_sensitive"] = not graph._obstructors.isdisjoint(cone)
            if cone_holes and with_necessity and not g["obstruction_sensitive"]:
                connected, necessary, stable = monotone_frontier_necessity(
                    graph, gid, cone_holes)
                if not stable:
                    g["counterfactual_unstable"] = True
                else:
                    g["connected"] = connected
                    g["necessary"] = necessary
                g["holes"] = sorted(
                    cone_holes,
                    key=lambda h: (h not in g["necessary"],
                                   -graph.claim_impact[h], h))
        goals.append(g)
    elsewhere = sorted((h for h in graph.frontier if h not in covered),
                       key=lambda h: (-graph.claim_impact[h], h))
    return goals, elsewhere


def _locked_node(line):
    """The node a telemetry line records a successful lock on, else None."""
    try:
        e = json.loads(line)
    except ValueError:
        return None
    if not isinstance(e, dict) or e.get("cmd") != "lock" or e.get("exit") != 0:
        return None
    argv, i = e.get("argv", []), 1
    while i < len(argv):
        a = argv[i]
        if a == "--ttl":
            i += 2
            continue
        if isinstance(a, str) and not a.startswith("-"):
            return a
        i += 1
    return None


def _count_locks(block, counts):
    at = block.find(b'"lock"')      # parse only lines that can matter
    while at >= 0:
        end = block.find(b"\n", at)
        end = len(block) if end < 0 else end
        nid = _locked_node(block[block.rfind(b"\n", 0, at) + 1:end])
        if nid:
            counts[nid] = counts.get(nid, 0) + 1
        at = block.find(b'"lock"', end)


ATTEMPTS_MARK = 256    # bytes before the resume point that must still match
ATTEMPTS_SAVE = 1 << 16


def lock_attempts():
    """Successful lock acquisitions per node id, from telemetry. Advisory
    color only — telemetry is uncommitted machine state and must never
    affect compiled status.

    The log only grows, and with hundreds of agents it grows fast, so the
    counts so far are kept beside it with the offset they cover, and a call
    reads what was appended since. The inode and the bytes just before that
    offset say whether it is still the same log; if not, count afresh. Every
    saved (offset, counts) pair is true on its own, so writers need no lock.
    """
    memo = os.path.join(shared_dir(), "lock-attempts.json")
    counts, start = {}, 0
    try:
        log = open(telemetry_path(), "rb")
    except FileNotFoundError:
        return counts
    with log:
        inode = os.fstat(log.fileno()).st_ino

        def mark(offset):
            log.seek(max(0, offset - ATTEMPTS_MARK))
            return log.read(min(offset, ATTEMPTS_MARK)).decode("latin-1")

        try:
            with open(memo, encoding="utf-8") as f:
                saved = json.load(f)
            if (saved["offset"] > 0 and saved["inode"] == inode
                    and saved["mark"] == mark(saved["offset"])):
                counts, start = dict(saved["counts"]), saved["offset"]
        except (OSError, ValueError, KeyError, TypeError):
            pass     # absent or damaged: it is only a shortcut
        log.seek(start)
        done, rest = start, b""
        while True:
            block = log.read(1 << 22)
            if not block:
                break
            block = rest + block
            whole = block.rfind(b"\n") + 1
            _count_locks(block[:whole], counts)
            done += whole
            rest = block[whole:]
        if done - start >= ATTEMPTS_SAVE:
            try:
                _lock_publish(memo, json.dumps({"inode": inode, "offset": done,
                                                "mark": mark(done), "counts": counts}))
            except OSError:
                pass
        _count_locks(rest, counts)     # a line still missing its newline
    return counts


def _note_files():
    """(path from the root, absolute path, stamp) of every searchable note, in
    path order."""
    out, root = [], os.path.relpath(NOTES_DIR, REPO)
    for base, _, files in os.walk(NOTES_DIR):
        for fn in files:
            if not fn.endswith((".md", ".txt")):
                continue
            path = os.path.join(base, fn)
            try:
                st = os.stat(path)
            except OSError:
                continue
            out.append((root + path[len(NOTES_DIR):], path,
                        f"{st.st_mtime_ns} {st.st_size} {st.st_ino}"))
    return sorted(out)


def _note_text(path):
    """The text of a note, "" when it cannot be read."""
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "ignore")
    except OSError:
        return ""


def _note_segments(notes):
    def build(chosen):
        return _index_words(
            [notes[i][0] for i in chosen], [notes[i][2] for i in chosen],
            ((os.path.basename(notes[i][1]), _note_text(notes[i][1]))
             for i in chosen))
    return _text_segments("notes", [note[0] for note in notes],
                          [note[2] for note in notes], build,
                          lambda i: _text_settled(notes[i][2]))


def notes_mentioning(nid, limit=5):
    """Notes whose text contains `nid`, even inside a longer name."""
    return _despite_damage(lambda: _notes_mentioning(nid, limit))


def _notes_mentioning(nid, limit):
    notes = _note_files()
    parts, rest = _note_segments(notes) if len(notes) > TEXT_SCAN else (
        [], range(len(notes)))
    maybe = {notes[i][0] for i in rest}
    # A part of the id with a hyphen on both sides is a whole word of any note
    # that mentions it. The outer two may run on into a longer word, and parts
    # too short or too common to be indexed say nothing.
    inner = [word for word in nid.split("-")[1:-1] if word and word not in _DROPPED]
    for segment, live in parts:
        for word in inner:
            live &= segment.bits(word, 2)
        maybe.update(segment.keys[i] for i in _ones(live))
    hits = []
    for rel, path, _ in notes:
        if len(hits) == limit:
            break
        if rel in maybe and nid in _note_text(path):
            hits.append(rel)
    return hits


def unknown_node(graph, nid):
    """Exit with near-miss suggestions instead of a bare 'unknown node'."""
    sugg = [n.id for _, n in similar_nodes(nid.replace("-", " "), graph.nodes,
                                           limit=3, threshold=0.25, min_overlap=1)]
    msg = f"unknown node {nid!r}"
    if sugg:
        msg += " — nearest: " + ", ".join(sugg)
    raise SystemExit(msg)


def context_packet(graph, nid, locks, budget_tokens=8000):
    n = graph.nodes.get(nid)
    if n is None:
        unknown_node(graph, nid)
    budget = budget_tokens * 4  # rough chars
    sections = []

    def sec(title, lines):
        if lines:
            sections.append((title, lines))

    head = [f"=== CONTEXT: {nid} ===",
            f"KIND: {n.kind}   STATUS: {status_of(graph, n)}"
            + (f"   ({'; '.join(n.status_reasons)})" if n.status_reasons else "")]
    if nid in graph.not_checkable:
        head.append("NOT CHECKABLE HERE: this shallow clone lacks commits that pages behind "
                    "it are pinned to; " + graph.pins_note())
    if n.meta.get("goal") is True:
        head.append("GOAL: this claim is a top-level human goal of the program")
    lock = locks.get(nid)
    if lock:
        head.append(f"LOCK: 🔒 claimed ({fmt_remaining(lock)}) — someone is on this")
    sec("", head)
    sec("STATEMENT", [n.body or "(no body)"])

    if n.kind == "claim":
        if n.status == "ESTABLISHED":
            sec("DERIVATION", derivation_lines(graph, nid))
        elif n.status == "REFUTED":
            sec("PROVED FALSE BY", n.status_reasons)
        chain = why_chain(graph, nid)
        if chain:
            sec("WHY THIS MATTERS", [" -> ".join([chain[0][0]] + [c for _, _, c in chain])])
        rin = []
        for rid in graph.routes_into.get(nid, []):
            r = graph.routes[rid]
            rin.append(f"{rid} [{status_of(graph, r)}] {r.title}")
            if r.status == "INVALIDATED":
                rin += [f"    {x}" for x in r.status_reasons]
            else:
                for q in r.get_list("requires"):
                    rin.append(f"    requires {q} [{status_of(graph, graph.claims[q])}]")
        sec("ROUTES INTO THIS CLAIM", rin)
        rneed = [f"{rid} -> {graph.routes[rid].meta.get('target')} "
                 f"[{status_of(graph, graph.routes[rid])}] {graph.routes[rid].title}"
                 for rid in graph.required_by.get(nid, [])]
        sec("ROUTES THAT NEED THIS CLAIM", rneed)
        reusable = [f"{c.id}  {c.title}" for _, c in
                    similar_nodes(n.title + " " + n.body[:400], graph.claims,
                                  kinds=("claim",), threshold=0.34, exclude={nid})
                    if c.status == "ESTABLISHED"]
        sec("REUSABLE ESTABLISHED CLAIMS (similarity)", reusable)
        dead = []
        for rid in graph.routes_into.get(nid, []):
            r = graph.routes[rid]
            if r.status == "INVALIDATED" and rid not in graph.not_checkable:
                dead.append(f"{rid}: {'; '.join(r.status_reasons)}")
        sec("NEARBY FAILED SPACE (do not redo)", dead)
    else:
        tgt = graph.route_target[nid]
        body = [f"target {tgt} [{status_of(graph, graph.claims[tgt])}]"] if tgt in graph.claims else []
        body += [f"requires {q} [{status_of(graph, graph.claims[q])}]"
                 for q in n.get_list("requires") if q in graph.claims]
        sec("IMPLICATION", body)
        if n.status == "INVALIDATED":
            sec("INVALIDATED", n.status_reasons)

    files = [n.relpath] + [str(p) for p in n.get_list("artifacts")]
    if n.kind == "claim":
        files += [graph.routes[rid].relpath for rid in graph.routes_into.get(nid, [])
                  if graph.routes[rid].status != "INVALIDATED"]
    sec("CANONICAL MATERIAL TO READ", files)
    sec("OPTIONAL OLD NOTES", notes_mentioning(nid))

    out, used = [], 0
    for title, lines in sections:
        chunk = ("\n" + title + "\n" if title else "") + "\n".join(lines)
        if used + len(chunk) > budget and out:
            out.append(f"\n[... truncated to --budget {budget_tokens} tokens]")
            break
        out.append(chunk)
        used += len(chunk)
    return "\n".join(out)


def generate_frontier_md(graph, locks):
    L = ["# Research frontier", "",
         "<!-- GENERATED by `bin/cairn check` — do not edit by hand. -->",
         "<!-- Source of truth: research/*.md -->", ""]
    est, ref = len(graph.established - graph.refuted), len(graph.refuted)
    display_frontier = actionable_frontier(graph)
    L.append(f"{len(graph.claims)} claims ({est} established, {ref} refuted) · "
             f"{len(graph.routes)} routes "
             f"({len(graph.invalidated)} invalidated) · "
             f"{len(display_frontier)} frontier holes")
    L.append("")
    if graph.goals:
        L += ["## Goals (top-level human goals)", ""]
        for gid in graph.goals:
            c = graph.claims[gid]
            L.append(f"- **{gid}** [{c.status}] [{c.title}]({gid}.md)")
        L.append("")
    roots = set(graph.roots)
    for root in graph.roots + [g for g in graph.goals if g not in roots]:
        c = graph.claims[root]
        label = "root" if root in roots else "goal"
        L += [f"## {root} — {c.title}   [{c.status}] ({label})", "", "```text"]
        L += render_tree(graph, root, locks)
        L += ["```", ""]
    views, _ = frontier_view(graph)
    serves = {}
    for g in views:
        for h in g["holes"]:
            serves.setdefault(h, []).append((g["id"], h in g["necessary"]))
    L += ["## Frontier holes (open, undecomposed; roots + goal cones)", ""]
    if not display_frontier:
        L.append("*(none)*")
    for cid in sorted(display_frontier,
                      key=lambda q: (q not in serves, -graph.claim_impact[q], q)):
        c = graph.claims[cid]
        lock = locks.get(cid)
        who = f" — 🔒 claimed ({fmt_remaining(lock)})" if lock else " — unclaimed"
        if cid in serves:
            toward = "; toward: " + ", ".join(
                gid + (" **(necessary)**" if nec else "") for gid, nec in serves[cid])
        elif cid in graph.goals:
            toward = "; a goal with no routes yet — needs decomposition"
        else:
            toward = "; on no live path to a goal"
        last = last_missing_for(graph, cid)
        flag = "".join(
            f" — ⚑ last missing for {rid} → {graph.routes[rid].meta.get('target')}"
            for rid in last[:2])
        L.append(f"- **{cid}** [{graph.claim_impact[cid]} live route(s) need it"
                 f"{toward}] [{c.title}]({cid}.md){flag}{who}")
    internal = set(graph.internal_open)
    settled = graph.established | graph.refuted | set(graph._undecomposed)
    for gid in graph.goals:
        if graph.claims[gid].status == "OPEN":
            internal.update(q for q in _goal_tree(graph, gid) if q not in settled)
    L += ["", "## Open internal claims (live decompositions exist)", ""]
    L += [f"- {cid} [{graph.claims[cid].title}]({cid}.md)" for cid in sorted(internal)]
    L += ["", "## Recently touched", ""]
    for day, n in recently_touched(graph):
        L.append(f"- {day} · {n.id} [{n.status}] {n.title}")
    L += ["", "## Active claims", ""]
    L += [f"- 🔒 {nid} — {fmt_remaining(lk)}"
          for nid, lk in locks.items()] or ["*(none)*"]
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# Static site (human display is downstream of the kernel)
# ---------------------------------------------------------------------------

# The name the generated site carries: its <title>, and the prefix of the
# secondary pages.  Consumers set $CAIRN_SITE_TITLE to their own project
# name; unset, the site is titled after the tool.
SITE_TITLE = os.environ.get("CAIRN_SITE_TITLE") or "Cairn"

STATUS_COLOR = {"OPEN": "#c08a00", "ESTABLISHED": "#178a5e",
                "COMPLETE": "#178a5e", "REFUTED": "#8f2738",
                "INVALIDATED": "#c43c2e"}
GOAL_COLOR = "#4f46e5"
SANS = 'Arial,Helvetica,ui-sans-serif,system-ui,sans-serif'
MONO = 'ui-monospace,SFMono-Regular,Menlo,Consolas,monospace'
# One ink on pure paper: every non-status colour in the site is this hue at
# some alpha, which is what keeps a dense graph from turning into confetti.
INK = "#171714"
PALETTE = """--paper:#fff;--ink:#171714;--panel:#fcfcfb;
--line:#17171426;--line2:#17171433;--rule:#1717144d;
--mut:#171714a8;--mut2:#17171473;--accent:#a33a1c;
--est:#178a5e;--open:#c08a00;--dead:#c43c2e;--goal:#4f46e5;--edge:#17171459"""
SITE_CSS = """
:root{PALETTE;color-scheme:light}
html{background:var(--paper)}
body{font:15px/1.6 SANS;max-width:52em;margin:0 auto;padding:2.6em 1.4em 6em;
color:var(--ink);background:var(--paper);font-synthesis:none;
text-rendering:geometricPrecision;-webkit-font-smoothing:antialiased}
a{color:var(--ink);text-decoration:none;border-bottom:1px solid var(--rule)}
a:hover{color:var(--accent);border-bottom-color:var(--accent)}
code,pre{font:12.5px/1.5 MONO;background:var(--panel)}
code{border:1px solid var(--line);padding:.05em .3em}
pre{padding:.9em 1.1em;overflow-x:auto;border:1px solid var(--line)}
pre code{border:0;padding:0;background:none}
.badge{display:inline-block;padding:.15em .6em;color:#fff;font:700 10px SANS;
letter-spacing:.08em}
.node{font:12.5px MONO}
h1{font-size:clamp(1.7rem,3.4vw,2.5rem);font-weight:500;letter-spacing:-.035em;
line-height:1.06;margin:0 0 .5em;max-width:22ch}
h1 .node{display:block;font-size:.5em;letter-spacing:0;color:var(--mut);
margin-bottom:.5em}
h2{font-size:.72rem;font-weight:700;letter-spacing:.14em;text-transform:uppercase;
color:var(--mut2);margin:2.6em 0 .6em;padding-bottom:.4em;
border-bottom:1px solid var(--line)}
h3,h4{font-size:1rem;font-weight:700;letter-spacing:-.01em;margin:1.8em 0 .4em}
p{max-width:78ch;text-wrap:pretty}
ul.rel{list-style:none;padding-left:0}ul.rel li{margin:.45em 0;max-width:78ch}
.muted{color:var(--mut)}
.tree{white-space:pre;font:12.5px/1.55 MONO;background:var(--panel);
border:1px solid var(--line);padding:1.1em;overflow-x:auto}
table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid var(--line);padding:.45em .7em;font-size:.88em;
text-align:left}
th{font-size:.68rem;letter-spacing:.12em;text-transform:uppercase;color:var(--mut2)}
tr:hover td{background:var(--panel)}
nav.top{display:flex;gap:1.4em;align-items:baseline;margin-bottom:3em;
font-size:.72rem;letter-spacing:.14em;text-transform:uppercase}
nav.top a{border:0;color:var(--mut2)}nav.top a:hover{color:var(--accent)}
.art{font:12.5px MONO;word-break:break-all}
.katex{font-size:1.03em}
.katex-display{overflow-x:auto;overflow-y:hidden;padding:.25em 0;margin:.5em 0;
text-align:left}
.katex-display>.katex{text-align:left}
.mathblock{overflow-x:auto;margin:1.2em 0;padding:.7em 1.1em;
background:var(--panel);border:1px solid var(--line)}
.texd{display:block}
.texfail{font:12.5px MONO;background:var(--panel);border:1px solid var(--line);
padding:.05em .3em}
a.srclink{display:inline-flex;align-items:center;gap:.45em;border:0;
color:var(--mut);text-decoration:none;font-size:.82rem}
a.srclink:hover{color:var(--accent)}
a.srclink svg{flex:none}
a.fileref{color:var(--ink);border-bottom:1px solid var(--rule);
text-decoration:none;word-break:break-word}
a.fileref:hover{color:var(--accent);border-bottom-color:var(--accent)}
code a{color:inherit;border-bottom:1px solid var(--rule)}
code a:hover{color:var(--accent)}
pre.src{font:12px/1.55 MONO;background:var(--panel);border:1px solid var(--line);
padding:1em 0;overflow-x:auto;counter-reset:none}
pre.src .ln{display:inline-block;width:4.2em;padding-right:1.1em;text-align:right;
color:var(--mut2);user-select:none}
pre.src .ln:target{color:var(--accent);font-weight:700}
""".replace("SANS", SANS).replace("MONO", MONO).replace("PALETTE", PALETTE)
# Typeset on demand: `cairnTypeset(el)` is safe to call before KaTeX has
# loaded (it re-runs on the script's load event) and never throws on a bad
# expression -- a malformed formula in one node must not blank the page.
KATEX_OPTS_JS = """
window.CAIRN_MATH_MACROS=window.CAIRN_MATH_MACROS||{};
window.KATEX_DELIMS=[{left:"$$",right:"$$",display:true},
 {left:"\\\\[",right:"\\\\]",display:true},
 {left:"\\\\(",right:"\\\\)",display:false},
 {left:"$",right:"$",display:false}];
window.cairnTypeset=function(el){
 if(!el)return;
 // Pre-translated shorthand: each span carries TeX, and its original text in
 // data-src so a refusal degrades to exactly what the author typed.
 if(typeof katex!=='undefined'){
  var ns=el.querySelectorAll('.tex,.texd');
  for(var i=0;i<ns.length;i++){
   var n=ns[i];
   if(n.getAttribute('data-done'))continue;
   n.setAttribute('data-done','1');
   try{katex.render(n.textContent,n,{displayMode:n.classList.contains('texd'),
    throwOnError:true,strict:false,trust:false,
    macros:Object.assign({},window.CAIRN_MATH_MACROS)});}
   catch(e){n.textContent=n.getAttribute('data-src')||n.textContent;
    n.className='texfail';}
  }
 }
 // Anyone who does write real TeX delimiters still gets them rendered.
 if(typeof renderMathInElement==='function'){
  try{renderMathInElement(el,{delimiters:window.KATEX_DELIMS,throwOnError:false,
   ignoredTags:["script","noscript","style","textarea","pre","code","option"],
   errorColor:"#a33a1c",macros:Object.assign({},window.CAIRN_MATH_MACROS)});}catch(e){}
 }
};
window.addEventListener('DOMContentLoaded',function(){
 var go=function(){cairnTypeset(document.body)};
 if(typeof renderMathInElement==='function')go();else window.addEventListener('load',go);
});
"""
# Search is over ids, titles and rendered statements at once, ranked so that
# an exact id beats a prefix beats a title hit beats a body hit -- typing a
# slug goes straight there, typing a phrase finds the node that argues it.
# Statements are read only when ids and titles leave room in the list, since
# no statement hit can outrank one of those: in shards, as they arrive, a few
# milliseconds at a time, so that typing never waits for the corpus.
SEARCH_JS = r"""
(function(){
var $=function(i){return document.getElementById(i)};
var pal=$('pal'),q=$('palq'),hits=$('palhits'),scrim=$('scrim'),cnt=$('palcount');
var CORPUS=null,ROW={},TEXT=[],rows=[],cur=0,search=0,LIMIT=40;
var idOrder=new Intl.Collator().compare;
function corpus(){
 if(CORPUS)return CORPUS;
 CORPUS=[];
 var add=function(id,kind,status,goal,title){CORPUS.push(ROW[id]={id:id,
  kind:kind,status:status,goal:goal,title:title,text:'',lid:id.toLowerCase(),
  lti:title.toLowerCase()})};
 for(var i=0;i<DATA.claims.length;i++){var c=DATA.claims[i];
  add(c.id,'claim',c.status,c.goal,c.title)}
 var R=DATA.routes||{};
 for(var k in R)add(k,'route',R[k].status||'',false,R[k].title||k);
 return CORPUS;
}
// One shard of statements: a promise of its rows, or of none if unreadable.
function texts(k){
 if(k<DATA.texts&&!TEXT[k])TEXT[k]=fetch('data/search-'+k+'.json').then(function(r){
  if(!r.ok)throw new Error('search index unavailable');return r.json()})
  .then(function(x){
   var out=[];
   for(var id in x)if(ROW[id]){ROW[id].text=x[id];out.push(ROW[id])}
   return out})
  .catch(function(){return []});
 return TEXT[k];
}
function score(o,ql,ws){
 var id=o.lid,ti=o.lti,s=0,i;
 if(id===ql)return 1000;
 if(id.indexOf(ql)===0)s=Math.max(s,600);
 else if((i=id.indexOf(ql))>=0)s=Math.max(s,420-i);
 if(ti.indexOf(ql)===0)s=Math.max(s,500);
 else if((i=ti.indexOf(ql))>=0)s=Math.max(s,360-Math.min(i,120));
 if(ws.length>1){
  var all=true;for(i=0;i<ws.length;i++)if(ti.indexOf(ws[i])<0){all=false;break}
  if(all)s=Math.max(s,300);
 }
 return bonus(o,s);
}
function scoreText(o,ql,ws){
 var t=o.text.toLowerCase(),j=t.indexOf(ql),i;
 if(j>=0)return bonus(o,150-Math.min(j/60,60));
 if(ws.length<2)return 0;
 for(i=0;i<ws.length;i++)if(t.indexOf(ws[i])<0)return 0;
 return bonus(o,80);
}
function bonus(o,s){
 if(s){if(o.goal)s+=45;if(o.kind==='claim')s+=12}
 return s;
}
function mark(str,ql){
 var out=esc(str),i=str.toLowerCase().indexOf(ql);
 if(i<0||!ql)return out;
 return esc(str.slice(0,i))+'<mark>'+esc(str.slice(i,i+ql.length))+'</mark>'
  +esc(str.slice(i+ql.length));
}
function snippet(o,ql){
 if(!o.text)return '';
 var i=o.text.toLowerCase().indexOf(ql);
 if(i<0)return '';
 var a=Math.max(0,i-60),b=Math.min(o.text.length,i+ql.length+90);
 return (a?'…':'')+mark(o.text.slice(a,b),ql)+(b<o.text.length?'…':'');
}
function render(){
 var ql=q.value.trim().toLowerCase(),mine=++search;
 rows=[];cur=0;
 if(!ql){hits.innerHTML='';cnt.textContent='';return}
 var ws=ql.split(/\s+/).filter(Boolean),C=corpus(),scored=[],rest=new Set();
 for(var i=0;i<C.length;i++){var s=score(C[i],ql,ws);
  if(s>0)scored.push([s,C[i]]);else rest.add(C[i])}
 if(scored.length>=LIMIT||!DATA.texts){show_(scored,ql,true);return}
 show_(scored,ql,false);
 var k=0,shown=scored.length,painted=Date.now();
 (function next(){
  if(mine!==search)return;
  if(k>=DATA.texts){show_(scored,ql,true);return}
  for(var ahead=1;ahead<6;ahead++)texts(k+ahead);
  texts(k++).then(function(part){
   var at=0;
   (function slice(){
    if(mine!==search)return;
    var stop=Date.now()+8;
    while(at<part.length&&Date.now()<stop){
     var o=part[at++];
     if(rest.has(o)){var s=scoreText(o,ql,ws);if(s>0)scored.push([s,o])}
    }
    if(scored.length>shown&&Date.now()>painted+200){
     show_(scored,ql,false);shown=scored.length;painted=Date.now()}
    if(at<part.length)setTimeout(slice,0);else if(k%8)next();else setTimeout(next,0);
   })();
  });
 })();
}
// Draw the best hits so far; a selection already moved stays on its row.
function show_(scored,ql,done){
 var kept=cur&&rows[cur];
 scored.sort(function(a,b){return b[0]-a[0]||idOrder(a[1].id,b[1].id)});
 rows=scored.slice(0,LIMIT).map(function(p){return p[1]});
 cur=Math.max(0,kept?rows.indexOf(kept):0);
 if(!rows.length){
  hits.innerHTML='<li class="sel"><span class="ttl">'+(done?'No match for &ldquo;'
   +esc(q.value.trim())+'&rdquo;':'Reading statements&hellip;')+'</span></li>';
  cnt.textContent=done?'0 results':'';return}
 hits.innerHTML=rows.map(function(o,i){
  var chip=o.kind==='route'
   ?'<span class="chip route">'+(o.status==='INVALIDATED'?'failed':'route')+'</span>'
   :'<span class="chip '+o.status+'">'+o.status+'</span>';
  var sn=snippet(o,ql);
  return '<li class="'+(i===cur?'sel':'')+'" data-i="'+i+'">'+chip
   +'<span class="ttl">'+mark(o.title,ql)+'<span class="sub">'+mark(o.id,ql)
   +'</span>'+(sn?'<span class="snip">'+sn+'</span>':'')+'</span></li>'}).join('');
 cnt.textContent=rows.length+(rows.length===LIMIT?'+ results':' results')
  +(done?'':', reading statements\u2026');
 Array.prototype.forEach.call(hits.children,function(li){
  li.onmouseenter=function(){sel(+li.dataset.i)};
  li.onclick=function(){go(+li.dataset.i)}});
}
function sel(i){
 if(!rows.length)return;
 cur=(i+rows.length)%rows.length;
 Array.prototype.forEach.call(hits.children,function(li,j){
  li.classList.toggle('sel',j===cur)});
 var el=hits.children[cur];if(el&&el.scrollIntoView)el.scrollIntoView({block:'nearest'});
}
function go(i){
 if(!rows.length)return;
 var o=rows[i===undefined?cur:i];
 close();
 if(typeof d3==='undefined'){location.href=o.id+'.html';return}
 selectById(o.id);
}
function open_(){pal.classList.add('on');scrim.classList.add('on');
 q.value='';render();setTimeout(function(){q.focus()},20)}
function close(){pal.classList.remove('on');scrim.classList.remove('on');q.blur()}
$('openSearch').onclick=open_;
scrim.onclick=close;
q.addEventListener('input',render);
q.addEventListener('keydown',function(e){
 if(e.key==='ArrowDown'){e.preventDefault();sel(cur+1)}
 else if(e.key==='ArrowUp'){e.preventDefault();sel(cur-1)}
 else if(e.key==='Enter'){e.preventDefault();go()}
 else if(e.key==='Escape'){e.preventDefault();close()}});
document.addEventListener('keydown',function(e){
 var t=e.target,tag=t&&t.tagName;
 if(tag==='INPUT'||tag==='TEXTAREA')return;
 if(e.key==='/'||((e.metaKey||e.ctrlKey)&&e.key==='k')){e.preventDefault();open_()}
 else if(e.key==='Escape')close()});
if(location.hash==='#search')open_();
})();
"""
# KaTeX renders to real glyphs and boxes rather than to a font-substituted
# approximation, and it is fast enough to typeset a panel on every click.
KATEX = (
    '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/'
    'dist/katex.min.css" crossorigin="anonymous">'
    '<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/'
    'katex.min.js" crossorigin="anonymous"></script>'
    '<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/'
    'contrib/auto-render.min.js" crossorigin="anonymous"></script>')
# A project may keep these beside its copy of cairn.py: macros for the notation
# of its own papers (a script that sets window.CAIRN_MATH_MACROS), and a script
# that explains typeset formulas to readers, with its style. The site carries
# each file once and every page refers to it: in a graph of tens of thousands
# of nodes, a copy in each page would outweigh all the rest.
MATH_EXTRAS = ("math_explainer.css", "math_macros.js", "math_explainer.js")
_MATH_HEAD = None


def math_extras():
    """Those of MATH_EXTRAS that this project has, as {name: path}."""
    folder = os.path.dirname(os.path.abspath(__file__))
    paths = {name: os.path.join(folder, name) for name in MATH_EXTRAS}
    return {name: path for name, path in paths.items() if os.path.isfile(path)}


def math_head():
    """What a page needs in its head to typeset mathematics."""
    global _MATH_HEAD
    if _MATH_HEAD is None:
        there = math_extras()
        style, macros, explainer = (
            "" if name not in there else
            f'<link rel="stylesheet" href="{name}">' if name.endswith(".css") else
            f'<script src="{name}"></script>' for name in MATH_EXTRAS)
        # in this order, and none of them deferred: the macros have to be
        # there before the first formula, the explainer looks at the results
        _MATH_HEAD = (style + KATEX + macros + "<script>" + KATEX_OPTS_JS
                      + "</script>" + explainer)
    return _MATH_HEAD


# ---------------------------------------------------------------------------
# Math as people actually write it
#
# Notes are written with the mathematics inside ordinary backticks and plain
# fenced blocks, in a mixed ASCII/Unicode shorthand -- `L_1 = t L t^{-1}`,
# `A^(X) semidirect H`, `‖pi(s) - I‖₂ <= eps`.  Almost nobody writes LaTeX and
# nobody should have to, so the site translates that shorthand into TeX and
# renders it, rather than asking authors to adopt a delimiter.
#
# The translation is deliberately closed: it emits only commands from the
# tables below and builds its own groups, so the output cannot fail to parse.
# Anything it does not recognise makes it decline (return None) and the span
# stays exactly as written, as code.  Declining is always safe; guessing is
# not, which is why the classifier below is a wall of exclusions -- ids, paths,
# identifiers and command lines vastly outnumber the formulas in some notes and
# must never be italicised into nonsense.
# ---------------------------------------------------------------------------
TEX_UNICODE = {
    "‖": r"\Vert", "|": r"\vert", "⟨": r"\langle", "⟩": r"\rangle",
    "≤": r"\le", "≥": r"\ge", "≠": r"\ne", "≅": r"\cong", "≃": r"\simeq",
    "≈": r"\approx", "≡": r"\equiv", "≔": r":=", "∼": r"\sim",
    "⊗": r"\otimes", "⊕": r"\oplus", "⊞": r"\boxplus", "⋊": r"\rtimes",
    "⋉": r"\ltimes", "≀": r"\wr", "∗": r"*", "×": r"\times", "·": r"\cdot",
    "∘": r"\circ", "±": r"\pm", "∓": r"\mp",
    "⊆": r"\subseteq", "⊂": r"\subset", "⊇": r"\supseteq", "⊃": r"\supset",
    "∈": r"\in", "∉": r"\notin", "∅": r"\emptyset",
    "∩": r"\cap", "∪": r"\cup", "∧": r"\wedge", "∨": r"\vee", "¬": r"\neg",
    "∀": r"\forall", "∃": r"\exists", "∑": r"\sum", "∏": r"\prod",
    "∫": r"\int", "√": r"\surd", "∞": r"\infty", "∂": r"\partial",
    "→": r"\to", "←": r"\leftarrow", "↦": r"\mapsto", "⟶": r"\longrightarrow",
    "⟹": r"\implies", "⟸": r"\impliedby", "⇒": r"\Rightarrow",
    "⇔": r"\iff", "↔": r"\leftrightarrow", "↷": r"\curvearrowright",
    "↪": r"\hookrightarrow", "↠": r"\twoheadrightarrow", "⇉": r"\rightrightarrows",
    "≪": r"\ll", "≫": r"\gg", "≺": r"\prec", "≻": r"\succ",
    "⊴": r"\trianglelefteq", "◁": r"\triangleleft", "⊥": r"\perp", "⊤": r"\top",
    "ℓ": r"\ell", "ℂ": r"\mathbb{C}", "ℝ": r"\mathbb{R}", "ℤ": r"\mathbb{Z}",
    "ℕ": r"\mathbb{N}", "ℚ": r"\mathbb{Q}", "𝔽": r"\mathbb{F}",
    "†": r"\dagger", "′": r"'", "″": r"''", "…": r"\ldots", "⋯": r"\cdots",
    "−": "-", "–": "-", "—": "-", "⁄": "/", "≟": r"\overset{?}{=}",
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta",
    "ε": r"\varepsilon", "ϵ": r"\epsilon", "ζ": r"\zeta", "η": r"\eta",
    "θ": r"\theta", "ι": r"\iota", "κ": r"\kappa", "λ": r"\lambda",
    "μ": r"\mu", "ν": r"\nu", "ξ": r"\xi", "π": r"\pi", "ρ": r"\rho",
    "σ": r"\sigma", "τ": r"\tau", "υ": r"\upsilon", "φ": r"\varphi",
    "ϕ": r"\phi", "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega",
    "Γ": r"\Gamma", "Δ": r"\Delta", "Θ": r"\Theta", "Λ": r"\Lambda",
    "Ξ": r"\Xi", "Π": r"\Pi", "Σ": r"\Sigma", "Φ": r"\Phi", "Ψ": r"\Psi",
    "Ω": r"\Omega", "ℵ": r"\aleph",
}
SUB_DIGITS = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5",
              "₆": "6", "₇": "7", "₈": "8", "₉": "9", "₊": "+", "₋": "-",
              "ₙ": "n", "ᵢ": "i", "ⱼ": "j", "ₖ": "k", "ₘ": "m", "ₚ": "p"}
SUP_DIGITS = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
              "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁺": "+", "⁻": "-",
              "ⁿ": "n", "ᵀ": "T", "ᵃ": "a"}
GREEK_WORDS = {w: "\\" + w for w in (
    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi "
    "rho sigma tau upsilon phi chi psi omega Gamma Delta Theta Lambda Xi Pi "
    "Sigma Phi Psi Omega".split())}
GREEK_WORDS["pi"] = r"\pi"
GREEK_WORDS["varepsilon"] = r"\varepsilon"
GREEK_WORDS["eps"] = r"\varepsilon"
OP_WORDS = {
    "tensor": r"\otimes", "otimes": r"\otimes", "oplus": r"\oplus",
    "semidirect": r"\rtimes", "rtimes": r"\rtimes", "ltimes": r"\ltimes",
    "directSum": r"\bigoplus", "bigoplus": r"\bigoplus", "wr": r"\wr",
    "in": r"\in", "notin": r"\notin", "subset": r"\subset",
    "subseteq": r"\subseteq", "supset": r"\supset", "cap": r"\cap",
    "cup": r"\cup", "circ": r"\circ", "times": r"\times", "cdot": r"\cdot",
    "iff": r"\iff", "implies": r"\implies", "forall": r"\forall",
    "exists": r"\exists", "infty": r"\infty", "emptyset": r"\emptyset",
    "to": r"\to", "mapsto": r"\mapsto", "cong": r"\cong", "sim": r"\sim",
    "leq": r"\le", "geq": r"\ge", "neq": r"\ne", "pm": r"\pm", "mp": r"\mp",
    "sqrt": r"\sqrt", "sum": r"\sum", "prod": r"\prod", "int": r"\int",
    "ker": r"\ker", "dim": r"\dim", "deg": r"\deg", "det": r"\det",
    "exp": r"\exp", "log": r"\log", "inf": r"\inf", "sup": r"\sup",
    "lim": r"\lim", "max": r"\max", "min": r"\min", "gcd": r"\gcd",
    "mod": r"\bmod", "tr": r"\operatorname{tr}", "Tr": r"\operatorname{Tr}",
    "im": r"\operatorname{im}", "coker": r"\operatorname{coker}",
    "rank": r"\operatorname{rank}", "span": r"\operatorname{span}",
    "supp": r"\operatorname{supp}", "id": r"\operatorname{id}",
    "Aut": r"\operatorname{Aut}", "End": r"\operatorname{End}",
    "Hom": r"\operatorname{Hom}", "Ind": r"\operatorname{Ind}",
    "Res": r"\operatorname{Res}", "Ad": r"\operatorname{Ad}",
}
ASCII_OPS = sorted(
    [("<->", r"\leftrightarrow"), ("|->", r"\mapsto"),
     ("|-->", r"\longmapsto"), ("==>", r"\implies"), ("<=>", r"\iff"),
     ("<==", r"\impliedby"), ("-->", r"\longrightarrow"),
     ("<=", r"\le"), (">=", r"\ge"), ("!=", r"\ne"), ("~=", r"\cong"), ("=~", r"\cong"),
     ("->", r"\to"), ("=>", r"\Rightarrow"), ("<<", r"\ll"),
     (">>", r"\gg"), ("::", r"::"), (":=", r":="), ("||", r"\Vert")],
    key=lambda kv: -len(kv[0]))
MATH_STOPWORDS = set(
    "a an and are as at be been but by can does do each every for from has "
    "have if in into is it its no not of on or over so some that the then "
    "there these this to under up was were where which while with without "
    "iff only if_and_only_if all any".split()) - {"in", "iff", "to"}
_MATH_UNI = set(TEX_UNICODE) | set(SUB_DIGITS) | set(SUP_DIGITS)


class _Pattern:
    """A regex compiled when it is first used.  Only `site` needs the ones
    below; compiled on import, they would double the start-up time of every
    other command."""

    def __init__(self, pattern, flags=0):
        self._source = pattern, flags

    def __getattr__(self, name):    # reached once per method, then it is ours
        method = getattr(re.compile(*self._source), name)
        setattr(self, name, method)
        return method


_SLUGRE = _Pattern(r"^[a-z0-9]+(?:-[a-z0-9]+){2,}$")
_PATHRE = _Pattern(r"[\w./-]+\.(?:md|py|lean|tex|json|ya?ml|sh|toml|txt|cff|g)\b")
_LEANRE = _Pattern(r"^[A-Za-z][\w']*(?:\.[A-Za-z][\w']*)+$")


# What one character becomes, precomputed: the translator visits every character
# of every formula, so its common cases are a dict probe, not a chain of tests.
_OPS_AT = {}      # first character -> the ASCII operators it can begin
for _a, _t in ASCII_OPS:
    _OPS_AT.setdefault(_a[0], []).append((_a, len(_a), ("rel", _t)))
_CHAR_ATOM = {ch: ("rel" if ch in "=<>" else "punct", ch)
              for ch in "+-*/=<>()[]|,.:;!?'"}
_CHAR_ATOM.update((ch, ("punct", "\\" + ch)) for ch in "{}%#&$")
_CHAR_ATOM["~"] = ("op", r"\sim")
_CHAR_ATOM.update((ch, ("op", t)) for ch, t in TEX_UNICODE.items())
_CHAR_ATOM[" "] = ("sp", " ")
_TOKEN_ATOM = {}  # token -> atom, filled as tokens are met (bounded below)
# Longest first where one can begin another, as the parser below takes them.
_TEX_TOKEN = _Pattern("|".join([
    r"[a-z]+(?:-[a-z]+)+", r"[A-Za-z]+", r"[0-9]+(?:\.[0-9]+)?", " ",
    *(re.escape(a) for a, _ in ASCII_OPS),
    r"[_^](?:\([^()]*\)|\{[^{}]*\}|[-+]?[A-Za-z0-9]+|[*'])",
    "[" + "".join(SUB_DIGITS) + "]+", "[" + "".join(SUP_DIGITS) + "]+", "."]),
    re.S)
_TEX_WORD = _Pattern(r"[A-Za-z]+")
_TEX_NUMBER = _Pattern(r"[0-9]+(?:\.[0-9]+)?")
_TEX_SCRIPT = _Pattern(r"[-+]?[A-Za-z0-9]+|[*']")
_TEX_HYPHENATED = _Pattern(r"[a-z]+(?:-[a-z]+)+")
_TEX_COMMAND_END = _Pattern(r"\\[A-Za-z]+$")


def _word_atom(w):
    if w in GREEK_WORDS:
        return ("var", GREEK_WORDS[w])
    if w in OP_WORDS:
        return ("op", OP_WORDS[w])
    if len(w) == 1:
        return ("var", w)
    if w.lower() in MATH_STOPWORDS:
        return ("word", r"\text{" + w + "}")
    return ("var", r"\mathrm{" + w + "}")


def _tex_atoms(src):
    """Translate the shorthand into (kind, tex) atoms, or None to decline."""
    atoms = []
    for tok in _TEX_TOKEN.findall(src):
        atom = _TOKEN_ATOM.get(tok)
        if atom is None:
            parsed = _parse_tex_atoms(tok)
            # False: nothing containing this can be translated.  Empty: the
            # token is not one atom by itself, so read it in its surroundings.
            atom = (False if parsed is None and tok not in "_^" else
                    parsed[0] if parsed and len(parsed) == 1 else ())
            if len(_TOKEN_ATOM) < 100_000:
                _TOKEN_ATOM[tok] = atom
        if not atom:
            return None if atom is False else _parse_tex_atoms(src)
        atoms.append(atom)
    return atoms


def _parse_tex_atoms(src):
    """_tex_atoms, one character after another."""
    atoms, i, n = [], 0, len(src)
    while i < n:
        ch = src[i]
        if ch in _OPS_AT:
            for a, size, atom in _OPS_AT[ch]:
                if src.startswith(a, i):
                    atoms.append(atom)
                    i += size
                    break
            else:
                atoms.append(_CHAR_ATOM[ch])
                i += 1
            continue
        atom = _CHAR_ATOM.get(ch)
        if atom:
            atoms.append(atom)
            i += 1
            continue
        m = _TEX_WORD.match(src, i)
        if m:
            w, end = m.group(0), m.end()
            # a hyphenated lowercase phrase is English, not a product
            if end < n and src[end] == "-":
                hy = _TEX_HYPHENATED.match(src, i)
                if hy and not any(p in GREEK_WORDS or p in OP_WORDS
                                  for p in hy.group(0).split("-")):
                    atoms.append(("word", r"\text{" + hy.group(0) + "}"))
                    i = hy.end()
                    continue
            atoms.append(_word_atom(w))
            i = end
            continue
        if ch == "_" or ch == "^":
            j = i + 1
            if j < n and src[j] in "({":
                close = ")" if src[j] == "(" else "}"
                depth, k = 1, j + 1
                while k < n and depth:
                    if src[k] == src[j]:
                        depth += 1
                    elif src[k] == close:
                        depth -= 1
                    k += 1
                if depth:
                    return None
                inner = _tex_atoms(src[j + 1:k - 1])
                if inner is None:
                    return None
                atoms.append(("script", ch + "{" + _join_atoms(inner) + "}"))
                i = k
                continue
            m = _TEX_SCRIPT.match(src, j)
            if not m:
                return None
            tok = m.group(0)
            if len(tok) > 1 and tok.isalpha():
                tok = GREEK_WORDS.get(tok) or r"\mathrm{" + tok + "}"
            atoms.append(("script", ch + "{" + tok + "}"))
            i = m.end()
            continue
        if ch.isspace():
            atoms.append(("sp", " "))
            i += 1
            continue
        for mark, digits in (("_{", SUB_DIGITS), ("^{", SUP_DIGITS)):
            if ch in digits:
                run = ""
                while i < n and src[i] in digits:
                    run += digits[src[i]]
                    i += 1
                atoms.append(("script", mark + run + "}"))
                break
        else:
            if ch == "̄":  # combining macron: bar the previous atom
                for k in range(len(atoms) - 1, -1, -1):
                    if atoms[k][0] in ("var", "word"):
                        atoms[k] = (atoms[k][0], r"\bar{" + atoms[k][1] + "}")
                        break
                i += 1
                continue
            m = _TEX_NUMBER.match(src, i)
            if not m:
                return None  # no translation: stay verbatim
            atoms.append(("num", m.group(0)))
            i = m.end()
    return atoms


def _join_atoms(atoms):
    # `\to R` not `\toR`: a command that runs into a letter is a different,
    # undefined command.  Done at token boundaries, where the split is known --
    # a regex over the joined string backtracks into `\thet`+`a`.
    out, prev, last, gap = [], None, "", 0
    for kind, tex in atoms:
        if kind == "sp":
            gap += 1
            continue
        if gap:
            if prev in _SPACED and kind in _SPACED:
                out.append(r"\ " * gap)
                last = r"\ "
            gap = 0
        if tex[:1].isalpha() and _TEX_COMMAND_END.search(last):
            out.append(" ")
        out.append(tex)
        prev, last = kind, tex
    return "".join(out)


_SPACED = frozenset(("word", "var", "num"))


def house_to_tex(src):
    """TeX for a shorthand formula, or None if it should stay verbatim."""
    if not src.strip() or len(src) > 400:
        return None
    atoms = _tex_atoms(src)
    if atoms is None:
        return None
    tex = _join_atoms(atoms).strip()
    return tex or None


_COMMAND_LINE = _Pattern(
    r"(?:bin/|\./|python3?\s|git\s|lake\s|grep\s|cairn\s|msi\s|"
    r"sed\s|awk\s|rsync\s|gh\s)")
_CONSTANT = _Pattern(r"[A-Z][A-Z0-9_]{3,}$")
_YAML_KEY = _Pattern(r"[a-z_]+:\s*($|\[|\{)")
_GLOB = _Pattern(r"(?:[A-Za-z0-9_]{3,}|/)\*")
_WORD_SLASH = _Pattern(r"[A-Za-z0-9_]{3,}/[A-Za-z0-9_]{3,}")
_ID_LIKE = _Pattern(r"[a-z0-9][a-z0-9-]{3,}")
_MATH_CHAR = _Pattern("[" + "".join(map(re.escape, sorted(_MATH_UNI))) + "]")
_MATH_SIGN = _Pattern(r"[=<>]|[_^][({A-Za-z0-9]")
_MATH_NAMES = frozenset(GREEK_WORDS) | frozenset(OP_WORDS)
_WORD_RUN = _Pattern(r"\w+")
_SHORT_NAME = _Pattern(r"[A-Za-z][A-Za-z0-9_^{}()'-]{0,3}")
_FRACTION = _Pattern(r"[0-9]+(?:[/^][0-9]+)+")


def is_math_source(s, ids=()):
    """Should this verbatim span be typeset as mathematics?"""
    t = s.strip()
    if not t or t in ids or len(t) > 400:
        return False
    if "." in t and (_PATHRE.search(t) or _LEANRE.match(t)):
        return False
    if "-" in t and _SLUGRE.match(t):
        return False
    if ":" in t and (t[-1] == ":" or "doi:" in t or _YAML_KEY.match(t)):
        return False
    if "*" in t and _GLOB.search(t):
        return False
    if _COMMAND_LINE.match(t) or _CONSTANT.match(t) or "arXiv" in t:
        return False
    special = _MATH_CHAR.search(t)
    if not special and "/" in t and _WORD_SLASH.search(t):
        return False
    signal = (special or _MATH_SIGN.search(t)
              or not _MATH_NAMES.isdisjoint(_WORD_RUN.findall(t))
              or _SHORT_NAME.fullmatch(t) or _FRACTION.fullmatch(t))
    return bool(signal) and not any(w in ids for w in _ID_LIKE.findall(t))


def tex_span(src, ids=(), display=False):
    """Rendered element for a formula, or None to keep it verbatim."""
    if not is_math_source(src, ids):
        return None
    tex = house_to_tex(src)
    if not tex:
        return None
    cls = "texd" if display else "tex"
    return (f'<span class="{cls}" data-src="{html.escape(src, quote=True)}">'
            f"{html.escape(tex)}</span>")


_NOT_FORMULA = _Pattern(
    r"[│├└┌┬┴┼─┐╭╰•]|\[(?:OPEN|REFUTED|✓|✗)\]|^\s*[-*+]\s|\]\(|^#|"
    r"^\s{0,3}\w[\w .]{0,40}:\s*$")


def math_block(body, ids=()):
    """Display math for a fenced block, or None to keep it preformatted."""
    lines = [ln for ln in body.split("\n")]
    live = [ln for ln in lines if ln.strip()]
    if not live or len(live) > 24:
        return None
    for ln in live:
        # drawings, listings, tables and prose are not formulas
        if len(ln) > 200 or _NOT_FORMULA.search(ln):
            return None
        if not is_math_source(ln, ids):
            return None
    out = []
    for ln in live:
        tex = house_to_tex(ln)
        if not tex:
            return None
        out.append(f'<span class="texd" data-src="{html.escape(ln, quote=True)}">'
                   f"{html.escape(tex)}</span>")
    return '<div class="mathblock">' + "".join(out) + "</div>"


# Every repository file the text rendered since the last clear() asked about,
# and whether it was there.  A page depends on both answers: a file that
# appears turns a mention into a link, one that vanishes turns it back.
FILE_PROBES = {}
_REPO_HAS = {}    # path -> _repo_has(path), for the length of one build
_FILE_MENTION = _Pattern(
    r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.(?:md|lean|py|tex|json|ya?ml|toml|sh|txt|cff|g))"
    r"((?::\d+(?:[-–]\d+)?)?)")
_URL = _Pattern(r"(?<![\w\"'=])(https?://[^\s<>\"')\]]+)")


def file_page_name(path):
    return "f_" + re.sub(r"[^A-Za-z0-9._-]", "-", path.strip("/")) + ".html"


def _repo_has(path):
    try:
        full = os.path.join(REPO, path)
        return os.path.isfile(full) and os.path.getsize(full) <= 4_000_000
    except OSError:
        return False


def _file_there(path):
    has = _REPO_HAS.get(path)
    if has is None:
        has = _REPO_HAS[path] = _repo_has(path)
    return has


def _probe_file(path):
    has = FILE_PROBES[path] = _file_there(path)
    return has


_TAG = _Pattern(r"(<[^>]+>)")
_FILE_EXT = _Pattern(r"\.(?:md|lean|py|tex|json|ya?ml|toml|sh|txt|cff|g)")
_PIN_RANGE = _Pattern(r"[-–]")


def linkify_prose(html_str):
    """Make URLs and file mentions clickable in already-escaped HTML.

    File mentions resolve to this site's own rendered page for the file, not
    to the source host: a reader following a reference should land where the
    mathematics is typeset, and should not need an account to read it."""
    # Most prose names neither, and then nothing below can change a byte.
    urls = "http" in html_str
    if not urls and not ("." in html_str and _FILE_EXT.search(html_str)):
        return html_str
    parts = _TAG.split(html_str)
    out, in_a = [], 0
    for part in parts:
        if part.startswith("<"):
            if part.startswith("<a"):
                in_a += 1
            elif part.startswith("</a"):
                in_a = max(0, in_a - 1)
            out.append(part)
            continue
        if in_a:
            out.append(part)
            continue
        if urls and "http" in part:
            part = _URL.sub(r'<a href="\1" target="_blank" rel="noopener">\1</a>',
                            part)
        if "." in part and _FILE_EXT.search(part):
            part = _FILE_MENTION.sub(_file_link, part)
        out.append(part)
    return "".join(out)


def _file_link(m):
    path, pin = m.group(1), m.group(2)
    if not _probe_file(path):
        return m.group(0)
    frag = "#L" + _PIN_RANGE.split(pin[1:])[0] if pin else ""
    return (f'<a class="fileref" href="{file_page_name(path)}{frag}">'
            f"{path}{pin}</a>")


_CODE_SPAN = _Pattern(r"`([^`]+)`")
_BOLD = _Pattern(r"\*\*([^*]+)\*\*")
_EMPHASIS = _Pattern(r"(?<![\w*])\*([^*]+)\*(?![\w*])")
_MD_LINK = _Pattern(r"\[([^\]]+)\]\(([^)]+)\)")
_HELD = _Pattern(r"\x00(\d+)\x00")
_HEADING = _Pattern(r"(#{1,4})\s+(.*)$")
_BULLET = _Pattern(r"\s*[-*]\s+")


def md_to_html(md, ids=(), tex_cache=None):
    out, in_code, in_list, para = [], False, False, []
    fence = [False]  # is the open fence a math fence?
    fence_buf = []

    def inline(s):
        # Verbatim spans come out before escaping: a formula must keep its
        # own `<`, `&` and braces to be translatable at all.
        held = []

        def hold(m):
            raw = m.group(1)
            if tex_cache is not None and raw in tex_cache:
                el = tex_cache[raw]
            else:
                el = tex_span(raw, ids)
                if tex_cache is not None:
                    tex_cache[raw] = el
            held.append(el or "<code>"
                        + linkify_prose(html.escape(raw, quote=False))
                        + "</code>")
            return "\x00%d\x00" % (len(held) - 1)

        if "`" in s:
            s = _CODE_SPAN.sub(hold, s)
        s = html.escape(s, quote=False)
        if "*" in s:
            s = _BOLD.sub(r"<strong>\1</strong>", s)
            s = _EMPHASIS.sub(r"<em>\1</em>", s)
        if "](" in s:
            s = _MD_LINK.sub(r'<a href="\2">\1</a>', s)
        s = linkify_prose(s)
        if "\x00" in s:
            s = _HELD.sub(lambda m: held[int(m.group(1))], s)
        return s

    def flush_para():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()

    def flush_list():
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in md.split("\n"):
        text = line.strip()
        if text.startswith("```"):
            flush_para()
            flush_list()
            if not in_code:
                in_code = True
                fence[0] = text[3:].strip().lower() in ("math", "latex", "tex")
                fence_buf.clear()
            else:
                in_code = False
                body = "\n".join(fence_buf)
                blk = math_block(body, ids)
                if blk is None and fence[0]:
                    # an explicit math fence is trusted even when the
                    # shorthand translator declines it
                    blk = ('<div class="mathblock"><span class="texd">'
                           + html.escape(body.strip()) + "</span></div>")
                out.append(blk or "<pre>" + html.escape(body) + "</pre>")
                fence_buf.clear()
                fence[0] = False
            continue
        if in_code:
            fence_buf.append(line)
            continue
        m = _HEADING.match(line) if line[:1] == "#" else None
        if m:
            flush_para()
            flush_list()
            lvl = len(m.group(1)) + 1
            out.append(f"<h{lvl}>{inline(m.group(2))}</h{lvl}>")
            continue
        m = _BULLET.match(line) if text[:1] in ("-", "*") else None
        if m:
            flush_para()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + inline(line[m.end():]) + "</li>")
            continue
        if not text:
            flush_para()
            flush_list()
            continue
        para.append(text)
    flush_para()
    flush_list()
    if in_code:
        out.append("<pre>" + html.escape("\n".join(fence_buf)) + "</pre>")
    return "\n".join(out)


def badge(status):
    return (f'<span class="badge" style="background:'
            f'{STATUS_COLOR.get(status, "#888")}">{html.escape(str(status))}</span>')


def node_link(graph, nid):
    n = graph.nodes.get(nid)
    if not n:
        return html.escape(str(nid))
    return f'<a class="node" href="{nid}.html">{nid}</a> {badge(n.status)} {html.escape(n.title)}'


PAGE_START = ("<!doctype html><meta charset='utf-8'>"
              "<meta name='viewport' content='width=device-width,initial-scale=1'>"
              "<title>")
PAGE_STYLE = f"</title><style>{SITE_CSS}</style>"
PAGE_BODY = ('<body><nav class="top"><a href="index.html">graph</a>'
             '<a href="nodes.html">all nodes</a>'
             '<a href="index.html#search">search</a></nav>')
PAGE_END = "</body>"


def page(title, body_html):
    return (PAGE_START + html.escape(title) + PAGE_STYLE + math_head() + PAGE_BODY
            + body_html + PAGE_END)


INDEX_TMPL = r"""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
__KATEX__
<script src="https://cdn.jsdelivr.net/npm/d3@7"></script>
<style>
:root{__PALETTE__;color-scheme:light}
html,body{height:100%;margin:0}
body{background:var(--paper);color:var(--ink);font:14px/1.55 __SANS__;
display:flex;flex-direction:column;
font-synthesis:none;text-rendering:geometricPrecision;
-webkit-font-smoothing:antialiased}
header{display:flex;align-items:center;gap:1.4em;padding:.7em 1.3em;
border-bottom:1px solid var(--line);background:var(--paper);flex:none;flex-wrap:wrap}
.stats{color:var(--mut2);font-size:11px;font-variant-numeric:tabular-nums;
letter-spacing:.02em}
#openSearch{margin-left:auto;display:flex;align-items:center;gap:.7em;
border:1px solid var(--line);background:var(--paper);color:var(--mut2);
font:inherit;font-size:12px;padding:.4em .8em .4em 1em;cursor:pointer;
min-width:15em;text-align:left}
#openSearch:hover{border-color:var(--rule);color:var(--ink)}
#openSearch kbd{margin-left:auto;font:10px __MONO__;color:var(--mut2);
border:1px solid var(--line);padding:.1em .4em}
header label{color:var(--mut2);font-size:11px;cursor:pointer;user-select:none;
letter-spacing:.02em}
header button.lnk{border:0;background:none;color:var(--mut2);font:inherit;
font-size:11px;letter-spacing:.14em;text-transform:uppercase;cursor:pointer;
padding:0}
header button.lnk:hover{color:var(--accent)}
header a{color:var(--mut2);text-decoration:none;font-size:11px;
letter-spacing:.14em;text-transform:uppercase}
header a:hover{color:var(--accent)}
#goalpick{max-width:18em}
header .viewctl{flex-wrap:wrap;display:flex;align-items:center;gap:.65em;color:var(--mut2);
font-size:11px;white-space:nowrap}
header select,header input[type=range]{accent-color:var(--accent)}
header select{border:1px solid var(--line);background:var(--paper);color:var(--ink);
font:11px __SANS__;padding:.3em .45em}
header input[type=range]{width:5.5em;vertical-align:middle}
#scopeCount{font:10px __MONO__;color:var(--mut2);min-width:7em}
main{position:relative;flex:1;min-height:0;overflow:hidden}
#overview{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
#view{position:relative;display:block;width:100%;height:100%;cursor:default;background:transparent}
#view:active{cursor:grabbing}
aside{position:absolute;top:0;right:0;bottom:0;width:27em;max-width:92vw;
background:var(--paper);border-left:1px solid var(--line);
padding:1.4em 1.6em 3em;overflow-y:auto;box-sizing:border-box;
transform:translateX(103%);transition:transform .18s ease}
aside.open{transform:none}
aside .x{position:absolute;top:.6em;right:.8em;border:0;background:none;
color:var(--mut2);font-size:20px;cursor:pointer;line-height:1}
aside h2{font-size:1.32rem;font-weight:500;letter-spacing:-.025em;
line-height:1.15;margin:.5em 1.2em .55em 0;max-width:24ch}
.chip{display:inline-block;padding:.2em .7em;color:#fff;font-size:9.5px;
font-weight:700;letter-spacing:.1em}
.chip.ESTABLISHED{background:var(--est)}.chip.OPEN{background:var(--open)}
.chip.REFUTED{background:#8f2738}
.chip.INVALIDATED{background:var(--dead)}
.chip.route{background:var(--paper);color:var(--mut);border:1px solid var(--rule)}
.chip.goal{background:var(--goal)}
aside code{font:11.5px __MONO__;color:var(--mut)}
.stmt{font-size:13px;line-height:1.6;background:var(--panel);
border:1px solid var(--line);padding:.9em 1.1em;max-height:42vh;overflow-y:auto}
.stmt code{font:11px __MONO__;background:var(--paper);border:1px solid var(--line);
padding:.03em .28em}
.stmt pre{font:11px/1.5 __MONO__;background:var(--paper);
border:1px solid var(--line);padding:.7em;overflow-x:auto}
.stmt a{color:var(--ink);border-bottom:1px solid var(--rule);text-decoration:none}
.stmt a:hover{color:var(--accent);border-bottom-color:var(--accent)}
.stmt p{margin:.55em 0}
.stmt .mathblock{overflow-x:auto;margin:.9em 0;padding:.5em .7em;
background:var(--paper);border:1px solid var(--line)}
.stmt .katex{font-size:1em}
.stmt .texd{display:block}
.stmt .texfail{font:11px __MONO__;background:var(--paper);
border:1px solid var(--line);padding:.03em .28em}
.stmt a.fileref{color:var(--ink);border-bottom:1px solid var(--rule)}
h3.sec{font-size:10px;font-weight:700;letter-spacing:.16em;color:var(--mut2);
text-transform:uppercase;margin:1.9em 0 .4em}
.fr{list-style:none;padding:0;margin:.3em 0}
.fr li{padding:.5em 0;border-bottom:1px solid var(--line);font-size:13px;
cursor:pointer;line-height:1.4}
.fr li:hover{color:var(--accent)}
.fr .imp{color:var(--mut2);font:10.5px __MONO__}
.fr.ctx{margin:.45em 0 0}
.fr.ctx li{cursor:default;display:block;padding:.55em 0 .6em .85em;
border-left:2px solid var(--line);border-bottom:0;margin-bottom:.4em;
line-height:1.45}
.fr.ctx li:hover{color:inherit;border-left-color:var(--rule)}
.fr.ctx .mk{margin-right:.5em;vertical-align:.05em}
.fr.ctx a{color:var(--ink);border-bottom:1px solid var(--rule);text-decoration:none;
cursor:pointer}
.fr.ctx a:hover{color:var(--accent);border-bottom-color:var(--accent)}
.fr.ctx .sub{display:block;color:var(--mut2);font-size:11.5px;margin-top:.28em;
line-height:1.4;padding-left:.1em}
.fr.ctx .sub:before{content:"\21B3\A0";color:var(--rule)}
h3.sec .ct{margin-left:.6em;color:var(--mut2);font-weight:400;
letter-spacing:0;font-family:__MONO__;font-size:10px}
.mk{flex:none;font-size:9.5px;font-weight:700;letter-spacing:.08em;
text-transform:uppercase;padding:.15em .5em;border:1px solid var(--line)}
.mk.ok{color:var(--est);border-color:#178a5e55}
.mk.open{color:var(--open);border-color:#c08a0055}
.mk.dead{color:var(--dead);border-color:#c43c2e55}
.hint{color:var(--mut);font-size:12px}
.flow{font:11px __MONO__;color:var(--mut);letter-spacing:.02em;margin:.5em 0 0}
.flow b{color:var(--ink);font-weight:700}
details summary{cursor:pointer;font-size:10px;font-weight:700;letter-spacing:.16em;
text-transform:uppercase;margin:1.9em 0 .4em;color:var(--mut2)}
svg text{font:10px __MONO__;fill:var(--mut);pointer-events:none;
paint-order:stroke;stroke:var(--paper);stroke-width:3.5px;stroke-linejoin:round}
svg text.goalcap{fill:var(--goal);stroke-width:4px}
.lk{stroke:var(--edge);stroke-width:1.5}
/* Direction is drawn, not inferred: a premise arrives thin with a hollow
   head, the one edge OUT of a route leaves heavy with a solid one. */
.lk.in:not(.dead){stroke-width:1.1}
.lk.out:not(.dead){stroke-width:2.1;stroke:#171714a8}
.lk.kill,.lk.dead{stroke:var(--dead);stroke-dasharray:5 3;stroke-width:1.2;
opacity:.75}
g.deadbit,line.dead{visibility:hidden}
.showdead g.deadbit,.showdead line.dead{visibility:visible}
.dim{opacity:.13}
/* `.lk.dead` is two classes and `.dim` is one, so without these the red
   obstruction edges kept their own opacity while everything else dimmed --
   which read as every red edge lighting up whenever anything was focused.
   Out of focus they fade harder than live edges: an obstruction elsewhere in
   the graph is noise, not context. */
.lk.dim,.lk.kill.dim,.lk.dead.dim{opacity:.06}
g.n,line.lk{transition:opacity .1s ease}
g.labels text{font:10px __MONO__;fill:var(--mut);paint-order:stroke;
stroke:var(--paper);stroke-width:3.5px;stroke-linejoin:round}
g.labels text.hot{fill:var(--ink);font-weight:700}
g.n.hot circle{stroke-width:3}
line.lk.hot{stroke:var(--ink);stroke-width:1.9;opacity:1}
line.lk.kill.hot,line.lk.dead.hot{stroke:var(--dead);stroke-width:1.7;opacity:1}
a.open-page{color:var(--ink);font-size:12.5px;letter-spacing:.02em;
border-bottom:1px solid var(--rule);text-decoration:none}
a.open-page:hover{color:var(--accent);border-bottom-color:var(--accent)}
ul.arts{list-style:none;padding:0;margin:.3em 0}
ul.arts li{padding:.3em 0;font:11.5px __MONO__;word-break:break-all}
ul.arts a{color:var(--ink);text-decoration:none;
border-bottom:1px solid var(--rule)}
ul.arts a:hover{color:var(--accent);border-bottom-color:var(--accent)}
#key{position:absolute;left:16px;bottom:14px;display:flex;flex-direction:column;
gap:.3em;font-size:10.5px;color:var(--mut2);pointer-events:none}
#key svg{vertical-align:-3px;margin-right:.45em}
#scrim{position:absolute;inset:0;background:#17171412;opacity:0;
pointer-events:none;transition:opacity .14s}
#scrim.on{opacity:1;pointer-events:auto}
#pal{position:absolute;top:9vh;left:50%;transform:translateX(-50%) scale(.985);
width:min(46em,92vw);background:var(--paper);border:1px solid var(--ink);
display:none;flex-direction:column;max-height:74vh;opacity:0;
transition:opacity .14s,transform .14s}
#pal.on{display:flex;opacity:1;transform:translateX(-50%) scale(1)}
#pal input{border:0;border-bottom:1px solid var(--line);background:none;
font:400 1.35rem/1.2 __SANS__;letter-spacing:-.02em;color:var(--ink);
padding:.85em 1em;outline:none;width:100%;box-sizing:border-box}
#pal input::placeholder{color:var(--mut2)}
#palhits{overflow-y:auto;margin:0;padding:0;list-style:none}
#palhits li{padding:.7em 1.15em;border-bottom:1px solid var(--line);
cursor:pointer;display:flex;gap:.9em;align-items:baseline}
#palhits li:last-child{border-bottom:0}
#palhits li.sel{background:var(--panel);box-shadow:inset 3px 0 0 var(--accent)}
#palhits .ttl{font-size:13.5px;line-height:1.35;flex:1;min-width:0}
#palhits .sub{display:block;color:var(--mut2);font:10.5px __MONO__;
margin-top:.25em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#palhits mark{background:#a33a1c1f;color:var(--accent);font-weight:700}
#palhits .snip{display:block;color:var(--mut);font-size:11.5px;margin-top:.3em;
line-height:1.4}
#palfoot{border-top:1px solid var(--line);padding:.5em 1.15em;
color:var(--mut2);font-size:10.5px;display:flex;gap:1.4em}
#palfoot b{font-weight:400;color:var(--ink);font-family:__MONO__}
</style>
<body>
<header><span class="stats">__STATS__</span>
<button id="openSearch">search the graph<kbd>/</kbd></button>
<span class="viewctl">show
<select id="viewmode" aria-label="Graph view">
<option value="focus">one claim</option>
<option value="goal">whole goal</option>
<option value="all">everything</option>
</select>
<label id="depthbox">levels <input id="focusdepth" type="range" min="1" max="5" value="3"><output id="depthout">3</output></label>
<label id="routebox">ways per claim <input id="routecap" type="range" min="1" max="10" value="4"><output id="routeout">4</output></label>
<label>order <select id="routesort" aria-label="Order ways to prove each claim">
<option value="recent">recent</option>
<option value="missing">fewest missing</option>
<option value="complete">completed first</option>
</select></label>
<label>goal <select id="goalpick" aria-label="Choose a goal"></select></label>
<button id="fitview">fit view</button>
<span id="scopeCount" role="status"></span></span>
<label><input type="checkbox" id="showdead" checked> failed routes</label>
<label id="foldbox"><input type="checkbox" id="fold"> fold proven</label>
<button class="lnk" id="frontierbtn">frontier</button>
<a href="nodes.html">all nodes</a></header>
<main><canvas id="overview" aria-hidden="true"></canvas><svg id="view" aria-label="Research graph"></svg>
<div id="key">
<span><svg width="22" height="16"><circle cx="9" cy="8" r="7.6" fill="none" stroke="#4f46e5" stroke-width="1.8"/><circle cx="9" cy="8" r="4.6" fill="#fff" stroke="#c08a00" stroke-width="2"/></svg>goal</span>
<span><svg width="22" height="16"><circle cx="9" cy="8" r="6" fill="#178a5e"/></svg>established</span>
<span><svg width="22" height="16"><circle cx="9" cy="8" r="6" fill="#fff" stroke="#c08a00" stroke-width="2.2"/></svg>open</span>
<span><svg width="22" height="16"><circle cx="9" cy="8" r="6" fill="#8f2738" stroke="#6f1728" stroke-width="2.2"/></svg>refuted / proved false</span>
<span><svg width="24" height="16"><path d="M2.5,2.5 L8,2.5 L13.5,8 L8,13.5 L2.5,13.5 Z" fill="#fff" stroke="#171714" stroke-width="1.3" stroke-linejoin="round"/><path d="M4.4,10.4 L6.6,6.2 L8.8,10.4" fill="none" stroke="#171714" stroke-width="1.5" stroke-linejoin="miter"/></svg>&and; gate &mdash; nose points at what it proves</span>
<span><svg width="30" height="16"><line x1="1" y1="8" x2="21" y2="8" stroke="#17171459" stroke-width="1.1"/><path d="M20.6,4.9L26,8L20.6,11.1z" fill="#fff" stroke="#171714a8" stroke-width="1.1"/></svg>premise &#8594; gate (input)</span>
<span><svg width="30" height="16"><line x1="1" y1="8" x2="20" y2="8" stroke="#171714a8" stroke-width="2.1"/><path d="M19,3.9L27,8L19,12.1z" fill="#171714a8"/></svg>gate &#8594; claim (output)</span>
<span><svg width="30" height="16"><rect x="2" y="3.5" width="25" height="9" rx="3" fill="#178a5e1f" stroke="#178a5e" stroke-width="1.5"/></svg>folded proven region</span>
<span><svg width="27" height="16"><line x1="1" y1="8" x2="20" y2="8" stroke="#c43c2e" stroke-width="1.3" stroke-dasharray="5,3"/><path d="M19,4.5L25,8L19,11.5z" fill="#c43c2e"/></svg>failed / invalidated</span>
</div>
<div id="scrim"></div>
<div id="pal" role="dialog" aria-label="Search the graph">
<input id="palq" type="text" autocomplete="off" spellcheck="false"
 placeholder="Search titles, ids and statements&hellip;">
<ul id="palhits"></ul>
<div id="palfoot"><span><b>&uarr;&darr;</b> move</span><span><b>&crarr;</b> open</span>
<span><b>esc</b> close</span><span id="palcount"></span></div>
</div>
<aside id="panel"><button class="x" id="closepanel">&times;</button><div id="panelbody"></div></aside></main>
<script type="application/json" id="graphdata">__DATA__</script>
<script>
// The page carries each fact once; what the rest of this script reads --
// which routes enter or need a claim, how a route draws -- is derived here.
function unpack(d){
 const routes={},links=[],junctions=[],dead=[];
 for(const c of d.claims){
  c.impact=c.impact||0;c.into=[];c.needs=[];
  for(const k of ['refuted_by','refuters','kills'])c[k]=c[k]||[];
 }
 const id=i=>d.claims[i].id;
 for(const r of d.routes){
  const route=r.id,target=id(r.target),title=r.title;
  d.claims[r.target].into.push(route);
  for(const i of r.requires)d.claims[i].needs.push(route);
  const requires=r.requires.map(id),killers=r.killers||[];
  const failed=r.status==='INVALIDATED';
  routes[route]={title,target,requires,dead:failed,killers,status:r.status,
   touched:r.touched,blocked:(r.blocked||[]).map(id)};
  if(requires.length===1)links.push({route,target,title,dead:failed,source:requires[0]});
  else if(requires.length)junctions.push({route,target,title,dead:failed,requires});
  else if(failed)dead.push({route,target,title,killers});
 }
 return Object.assign(d,{routes,links,junctions,dead});
}
const DATA=unpack(JSON.parse(document.getElementById('graphdata').textContent));
const panel=document.getElementById('panel');
const pbody=document.getElementById('panelbody');
const ESC={'&':'&amp;','<':'&lt;','>':'&gt;'};
const esc=t=>t==null?'':String(t).replace(/[&<>]/g,c=>ESC[c]);
let panelLoad=0;
const openPanel=()=>panel.classList.add('open');
const closePanel=()=>{panelLoad++;panel.classList.remove('open')};
document.getElementById('closepanel').onclick=closePanel;
const DETAIL={},DETAIL_LOAD={};
// CRC-32 of the id: the generator files statements by the same number.
function shardOf(id,count){
 let h=-1;
 for(let i=0;i<id.length;i++){
  h^=id.charCodeAt(i);
  for(let k=0;k<8;k++)h=h&1?(h>>>1)^0xEDB88320:h>>>1;
 }
 return (~h>>>0)%count;
}
function detailFor(id){
 if(DETAIL[id])return Promise.resolve(DETAIL[id]);
 const key=shardOf(id,DATA.shards);
 if(!DETAIL_LOAD[key])DETAIL_LOAD[key]=fetch('data/details-'+key+'.json')
  .then(r=>{if(!r.ok)throw new Error('detail unavailable');return r.json()})
  .then(rows=>{Object.assign(DETAIL,rows);return rows});
 return DETAIL_LOAD[key].then(()=>DETAIL[id]||{}).catch(()=>({}));
}
function frontierHome(){
 panelLoad++;
 let h='';
 const goals=DATA.claims.filter(c=>c.goal);
 if(goals.length){
  h+='<h3 class="sec">Goals</h3><ul class="fr">';
  for(const c of goals)
   h+=`<li data-id="${c.id}"><span class="chip ${c.status}">${c.status}</span> ${esc(c.title)}<br><span class="imp">${c.id}</span></li>`;
  h+='</ul>';
 }
 h+='<h3 class="sec">Frontier</h3><ul class="fr">';
 h+='</ul>';
 const holes=DATA.claims.filter(c=>c.frontier).sort((a,b)=>b.impact-a.impact);
 const lib=DATA.claims.filter(c=>c.status==='ESTABLISHED');
 h+=`<details><summary>Library &mdash; ${lib.length} established</summary><ul class="fr"></ul></details>`;
 pbody.innerHTML=h;
 pbody.querySelectorAll('li').forEach(li=>li.onclick=()=>selectById(li.dataset.id));
 if(window.cairnTypeset)cairnTypeset(pbody);
 const lists=pbody.querySelectorAll('ul'),library=pbody.querySelector('details');
 longList(lists[lists.length-2],holes,c=>`${esc(c.title)}<br><span class="imp">${c.id} &middot; ${c.impact} live route(s)${c.lock?' &middot; claimed ('+esc(c.lock)+')':''}</span>`);
 library.ontoggle=()=>{library.ontoggle=null;
  lib.sort((a,b)=>a.title.localeCompare(b.title));
  longList(lists[lists.length-1],lib,c=>`${esc(c.title)}<br><span class="imp">${c.id}</span>`)};
 openPanel();
}
// A list of claims, a screenful or two at a time: ten thousand entries built
// and typeset at once is seconds of a frozen page, for a list nobody scrolls.
function longList(ul,claims,label){
 let shown=0;
 const more=()=>{
  const first=ul.children.length;
  ul.insertAdjacentHTML('beforeend',claims.slice(shown,shown+100)
   .map(c=>`<li data-id="${c.id}">${label(c)}</li>`).join(''));
  shown=Math.min(claims.length,shown+100);
  Array.prototype.slice.call(ul.children,first).forEach(li=>{
   li.onclick=()=>selectById(li.dataset.id);
   if(window.cairnTypeset)cairnTypeset(li)});
  if(shown===claims.length)return;
  const li=document.createElement('li'),button=document.createElement('button');
  button.textContent='show more ('+(claims.length-shown)+' remaining)';
  button.onclick=()=>{li.remove();more()};
  li.append(button);ul.append(li);
 };
 more();
}
document.getElementById('frontierbtn').onclick=frontierHome;
let selectById=id=>{};
if(typeof d3==='undefined'){
 document.getElementById('view').outerHTML='<div style="padding:2em">d3 CDN unreachable &mdash; use <a href="nodes.html">all nodes</a>.</div>';
 frontierHome();
}else{
const nodes=[],links=[],byId={};
for(const c of DATA.claims){c.type='claim';nodes.push(c);byId[c.id]=c}
for(const l of DATA.links)links.push({source:l.source,target:l.target,kind:'arrow',route:l.route,dead:l.dead});
for(const j of DATA.junctions){
 const jn={id:'j:'+j.route,type:'junction',route:j.route,rtitle:j.title,
  requires:j.requires,tgt:j.target,dead:j.dead};
 nodes.push(jn);byId[jn.id]=jn;
 for(const q of j.requires)links.push({source:q,target:jn.id,kind:'in',
  route:j.route,title:j.title,dead:j.dead});
 links.push({source:jn.id,target:j.target,kind:'arrow',out:true,
  route:j.route,title:j.title,dead:j.dead});
}
for(const d of DATA.dead){
 const st={id:'x:'+d.route,type:'stub',route:d.route,rtitle:d.title,
  tgt:d.target,killers:d.killers,dead:true};
 nodes.push(st);byId[st.id]=st;
 links.push({source:st.id,target:d.target,kind:'arrow',
  route:d.route,title:d.title,dead:true});
 for(const k of d.killers)if(byId[k])links.push({source:k,target:st.id,
  kind:'kill',route:d.route,title:d.title,dead:true});
}
// Refutation is a directed relation, independent of proof routes.
for(const c of DATA.claims)for(const id of c.refuters||[])
 if(byId[id])links.push({source:id,target:c.id,kind:'refute',
  title:((c.refuted_by||[]).includes(id)?'refutes ':'would refute ')+c.title});
// Obstructions must remain attached to the failed route they explain.
for(const [rid,r] of Object.entries(DATA.routes))if(r.dead){
 const hub=byId['j:'+rid]||byId['x:'+rid];
 if(hub&&hub.type==='stub')continue;
 for(const id of r.killers||[])if(byId[id])
  links.push({source:id,target:hub?hub.id:r.target,kind:'kill',route:rid,dead:true});
}
for(const a of DATA.affinity)links.push({source:a.a,target:a.b,kind:'aff',w:a.w});
// ---- proven regions -------------------------------------------------------
// Most of a working graph is settled interior, and none of it is a decision:
// it is the part you have already finished, drawn at the same weight as the
// part you have not.  A region FOLDS when it is a connected block of
// established claims that nothing live still reads from.  Four kinds of
// claim stay explicit however proved they are, because they are what a
// reader navigates by: goals, roots, the obstructions that killed a route,
// and the established claims a live route into an OPEN target requires --
// the supply layer of the frontier.  Folding is a view.  It touches no
// status, no route and no file; one click puts a region back.
const MINFOLD=5;
const killerIds=new Set();
for(const d of DATA.dead)for(const k of d.killers||[])killerIds.add(k);
const supplies=new Set();
const allRoutes=DATA.junctions.concat(
 DATA.links.map(l=>({route:l.route,target:l.target,dead:l.dead,requires:[l.source]})));
for(const r of allRoutes){
 if(r.dead)continue;
 const t=byId[r.target];
 if(t&&t.status==='ESTABLISHED')continue;
 for(const q of r.requires)supplies.add(q);
}
const explicit=c=>c.goal||c.root||killerIds.has(c.id)||supplies.has(c.id);
// union-find over every established claim, along the routes that are proved
// end to end: this is the shape of the settled part
const uf={};
for(const c of DATA.claims)if(c.status==='ESTABLISHED')uf[c.id]=c.id;
const find=x=>{while(uf[x]!==x)x=uf[x]=uf[uf[x]];return x};
for(const r of allRoutes){
 if(r.dead||uf[r.target]===undefined)continue;
 if(!r.requires.every(q=>uf[q]!==undefined))continue;
 for(const q of r.requires){const a=find(q),b=find(r.target);if(a!==b)uf[a]=b}
}
const bucket={},groups=[];
for(const id in uf){const k=find(id);(bucket[k]=bucket[k]||[]).push(id)}
for(const k in bucket){
 const mem=bucket[k].filter(id=>!explicit(byId[id]));
 if(mem.length<MINFOLD)continue;
 const gid='region:'+(groups.length+1);
 let ds=0,dn=0;
 for(const m of mem){const dp=byId[m].depth;if(dp!=null){ds+=dp;dn++}}
 const gn={id:gid,type:'group',n:mem.length,open:false,
  gw:44+Math.min(18,Math.round(mem.length/7)),gh:15,
  members:mem.slice().sort((a,b)=>byId[a].title.localeCompare(byId[b].title)),
  depth:dn?ds/dn:null};
 for(const m of mem)byId[m].region=gid;
 groups.push(gn);nodes.push(gn);byId[gid]=gn;
}
// a gate is inside a region only when the whole route it carries is
for(const n of nodes)if(n.type==='junction'&&!n.dead){
 const t=byId[n.tgt];
 if(t&&t.region&&n.requires.every(q=>byId[q]&&byId[q].region===t.region))
  n.region=t.region;
}
// Every relation that CROSSES a fold is kept and re-pointed at the block, so
// a folded region still shows what it feeds and what feeds it.  A proxy that
// merges several relations carries no route id: it would have to pick one.
const rgOf=id=>{const n=byId[id];return n&&n.region?n.region:null};
const px={};
for(const l of links){
 if(l.kind==='aff')continue;
 const ra=rgOf(l.source),rb=rgOf(l.target);
 if((!ra&&!rb)||(ra&&ra===rb))continue;
 const s=ra||l.source,t=rb||l.target;
 const key=s+'|'+t+'|'+l.kind+(l.dead?'|x':'');
 if(px[key]){px[key].n++;continue}
 px[key]={source:s,target:t,kind:l.kind,dead:l.dead,route:l.route,
  title:l.title,out:l.out,proxy:true,n:1};
}
for(const key in px){const e=px[key];
 if(e.n>1){e.route=null;e.title=e.n+' relations'}
 links.push(e)}
// hierarchy: goals at depth 0, each claim at its derivation distance;
// junctions and dead stubs sit mid-band, obstructions beside their kill,
// anything unreachable parks in the bottom band
const maxD=DATA.maxDepth||0;
for(const n of nodes)
 if(n.type==='junction'||n.type==='stub')
  n.depth=(byId[n.tgt]&&byId[n.tgt].depth!=null?byId[n.tgt].depth:maxD)+0.5;
for(const n of nodes)if(n.type==='stub')
 for(const k of n.killers||[])if(byId[k]&&byId[k].depth==null)byId[k].depth=n.depth+0.5;
for(const n of nodes)if(n.depth==null)n.depth=maxD+1;
const GAP=20;   // breathing room between footprints
const real=l=>l.kind!=='aff';
const REAL=links.filter(real);
const svg=d3.select('#view'),W=svg.node().clientWidth;
// The graph is a derivation, so the layout should read as one: an integer
// layer per node (half-steps for the junctions and stubs that sit between a
// claim and its premises), with real vertical separation between layers.

const LGAP=105;
// Vertical band per layer: this is the hierarchy, and it is a force pull, not
// a pin -- the simulation is free to bend it where the structure demands.
const bandY=d=>80+d.layer*LGAP;
// Three heads, and the difference between them IS the direction: an input
// is hollow and small, an output is solid and full size, a failure is red.
// Before this, inputs had no head at all and the reader was asked to read
// direction off an absence.
svg.append('defs').html('<marker id="m" viewBox="0 0 8 8" refX="7.6" refY="4" markerWidth="8.5" markerHeight="8.5" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0L8,4L0,8z" fill="#171714a8"/></marker><marker id="mi" viewBox="0 0 8 8" refX="7.4" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto"><path d="M0.7,0.9L7.4,4L0.7,7.1z" fill="#fff" stroke="#171714a8" stroke-width="1.2" stroke-linejoin="round"/></marker><marker id="mr" viewBox="0 0 8 8" refX="7.5" refY="4" markerWidth="8.5" markerHeight="8.5" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0L8,4L0,8z" fill="#c43c2e"/></marker>');
const g=svg.append('g');
const zoom=d3.zoom().scaleExtent([.00001,3.5])
 .on('zoom',e=>{g.attr('transform',e.transform);scheduleOverview()});
svg.call(zoom).on('dblclick.zoom',null);
// These constants are the layout: strong repulsion and a weak pull to the
// centre line are what open the derivation bands out into a readable shape.
// Do not tighten them to make the graph narrower -- that collapses it into a
// ball with no structure.  Width is handled after settling, by fitting the
// view to the graph rather than by squeezing the graph into the view.
// The layout resolves text collisions by MOVING NODES.  Every node carries
// its real rectangles -- the disc, and the title at wherever the placement
// pass currently puts it -- and the force separates disc/disc, disc/title and
// title/title alike, pushing the nodes themselves apart along the axis of
// least penetration.  A circular collide cannot see a title at all, which is
// why text kept colliding however cleverly it was placed.
function setRects(d){
 if(d.type==='group'){
  d.rects=[[-d.gw-5,-d.gh-5,d.gw+5,d.gh+5]];
  d.mx=d.gw+5+GAP;d.my=d.gh+5+GAP;return;
 }
 const rad=(d.type==='claim'?(d.goal?23:12):(d.type==='junction'?11:8))+3;
 // a goal also carries its GOAL caption above the ring, which a title
 // flipped overhead would otherwise land on top of
 const r=[[-rad,-rad,rad,rad]];
 const L=d.lbl;
 if(L){
  const hw=L.w/2+3,t=L.top+L.dy-3;
  r.push([L.dx-hw,t,L.dx+hw,t+L.h+6]);
 }
 d.rects=r;
 let mx=0,my=0;
 for(const b of r){mx=Math.max(mx,-b[0],b[2]);my=Math.max(my,-b[1],b[3])}
 d.mx=mx+GAP;d.my=my+GAP;
}
function rectCollide(){
 let ns=[],MX=0,MY=0;
 function force(alpha){
  const q=d3.quadtree(ns,d=>d.x,d=>d.y),k=alpha*0.9;
  for(const d of ns){
   q.visit((quad,x0,y0,x1,y1)=>{
    if(!quad.length){
     let n=quad;
     do{
      const o=n.data;
      // a hidden node has no footprint: folded interiors must not go on
      // shoving the graph around from behind display:none
      if(o&&o!==d&&o.index>d.index&&!d.gone&&!o.gone){
       for(const A of d.rects)for(const B of o.rects){
        const ax1=d.x+A[0]-GAP/2,ay1=d.y+A[1]-GAP/2;
        const ax2=d.x+A[2]+GAP/2,ay2=d.y+A[3]+GAP/2;
        const bx1=o.x+B[0]-GAP/2,by1=o.y+B[1]-GAP/2;
        const bx2=o.x+B[2]+GAP/2,by2=o.y+B[3]+GAP/2;
        const ox=Math.min(ax2,bx2)-Math.max(ax1,bx1);
        if(ox<=0)continue;
        const oy=Math.min(ay2,by2)-Math.max(ay1,by1);
        if(oy<=0)continue;
        if(ox<oy){
         const s=ox*k*.5*(((bx1+bx2)-(ax1+ax2))<0?-1:1);
         d.x-=s;o.x+=s;
        }else{
         const s=oy*k*.5*(((by1+by2)-(ay1+ay2))<0?-1:1);
         d.y-=s;o.y+=s;
        }
       }
      }
      n=n.next;
     }while(n);
    }
    return x0>d.x+d.mx+MX||x1<d.x-d.mx-MX||y0>d.y+d.my+MY||y1<d.y-d.my-MY;
   });
  }
 }
 force.initialize=n=>{ns=n;MX=MY=0;
  for(const d of ns){if(!d.rects)setRects(d);
   MX=Math.max(MX,d.mx);MY=Math.max(MY,d.my)}};
 return force;
}
// links stretch to make room for the titles hanging off their endpoints
const linkDist=l=>{
 if(l.kind==='aff')return 190;
 const room=((l.source.lbl?l.source.lbl.h:0)+(l.target.lbl?l.target.lbl.h:0))*0.55;
 return (l.kind==='in'?86:150)+room;
};
links.forEach((l,i)=>{l.key=i;l.source=byId[l.source];l.target=byId[l.target]});
const linkForce=d3.forceLink([]).id(d=>d.id)
 .distance(linkDist)
 .strength(l=>l.kind==='aff'?.03+.1*l.w:.55);
const sim=d3.forceSimulation([]).stop()
 .force('link',linkForce)
 .force('charge',d3.forceManyBody().strength(-430))
 .force('x',d3.forceX(W/2).strength(.05))
 .force('y',d3.forceY(bandY).strength(.5))
 .force('collide',rectCollide())
 .alphaDecay(.03);
// Where an edge STOPS is half of what makes it directional: every line is
// cut back to the outline of the shape it points at, so the head lands on
// paper instead of under a disc that is drawn over it.
const shapeR=d=>d.type==='claim'?(d.goal?24:11+Math.min(d.impact*1.5,4))
 :d.type==='junction'?10.5:7.5;
function edgeOff(d,dx,dy){
 if(d.type!=='group')return shapeR(d);
 const ax=Math.abs(dx),ay=Math.abs(dy);
 return Math.min(ax>1e-6?(d.gw+2)/ax:1e9,ay>1e-6?(d.gh+2)/ay:1e9);
}
function trimEdge(l){
 const s=l.source,t=l.target;
 let dx=t.x-s.x,dy=t.y-s.y;
 const len=Math.hypot(dx,dy)||1;dx/=len;dy/=len;
 // the head is what carries the direction, so a crowded short edge gives up
 // its tail and keeps its head on the outline it points at
 let b=edgeOff(t,dx,dy)+(l.kind==='in'?2:1);
 if(b>len-1)b=Math.max(0,len-1);
 let a=edgeOff(s,dx,dy)+1;
 if(a>len-1-b)a=Math.max(0,len-1-b);
 l.ex1=s.x+dx*a;l.ey1=s.y+dy*a;
 l.ex2=t.x-dx*b;l.ey2=t.y-dy*b;
}
const gateAim=d=>{
 const t=byId[d.tgt];
 if(!t||!isFinite(t.x))return null;
 return 'rotate('+(Math.atan2(t.y-d.y,t.x-d.x)*180/Math.PI).toFixed(1)+')';
};
// Labels are the real estate that runs out first, so they are placed by
// priority and any that would collide with one already placed is dropped:
// the graph stays readable at every zoom instead of turning into a hedge.
const LBL=[];
const prio=d=>(d.goal?1e6:0)+(d.frontier?1e4:0)+(d.impact||0)*10
 +(d.status==='ESTABLISHED'?1:0);
// Wrap to as many lines as the title needs, up to a budget; only titles that
// genuinely overflow it are elided.  The old two-line cap cut most titles.
// Measured against the corpus: 34 columns over 4 lines shows every claim
// title in full, so the ellipsis is a genuine last resort rather than the
// normal case.  Lines are then balanced -- the narrowest width that still
// fits the same number of lines -- so a label is a tidy block instead of one
// long line followed by a stray word.
const MAXW=34,MAXL=4;
function wrapAt(words,W){
 const ls=[];let cur='';
 for(const w of words){
  const t=cur?cur+' '+w:w;
  if(t.length<=W||!cur){cur=t;continue}
  ls.push(cur);cur=w;
 }
 if(cur)ls.push(cur);
 return ls;
}
function wrapTitle(title){
 const words=title.split(' ');
 let ls=wrapAt(words,MAXW);
 if(ls.length>1){                       // balance: keep the line count, trim width
  const n=ls.length;
  for(let W=Math.ceil(title.length/n);W<MAXW;W++){
   const t=wrapAt(words,W);
   if(t.length<=n){ls=t;break}
  }
 }
 if(ls.length<=MAXL)return ls;
 ls=ls.slice(0,MAXL);
 let last=ls[MAXL-1];
 if(last.length>MAXW-1)last=last.slice(0,MAXW-1).replace(/\s+\S*$/,'');
 ls[MAXL-1]=last+'\u2026';
 return ls;
}
// Labels live in their own layer, created after the node groups so they draw
// ON TOP: a title half-covered by a neighbouring disc is unreadable, and DOM
// order is the only z-order SVG has.
let node,lab,line,gate;
const labelLayer=g.append('g').attr('class','labels');
function renderScope(renderNodes,activeLinks){
 LBL.length=0;
line=g.selectAll('line').data(activeLinks.filter(real),l=>l.key).join('line')
 .attr('class',l=>'lk'+(l.kind==='kill'||l.kind==='refute'?' kill':'')+(l.dead?' dead':'')
  +(l.kind==='in'?' in':l.out?' out':''))
 .attr('marker-end',l=>(l.dead||l.kind==='kill'||l.kind==='refute')?'url(#mr)'
  :l.kind==='in'?'url(#mi)':'url(#m)')
 .style('cursor',l=>l.route?'pointer':null)
 .on('click',(e,l)=>{if(l.route){e.stopPropagation();showRoute(l.route)}});
line.selectAll('title').remove();
line.append('title').text(l=>l.title||l.route||'');
node=g.selectAll('g.n').data(renderNodes,d=>d.id).join('g')
 .attr('class',d=>'n'+(d.dead?' deadbit':''))
 .style('cursor','pointer')
 .call(d3.drag()
   .on('start',(e,d)=>{dragging=true;
     if(!e.active)sim.alphaTarget(.12).restart();d.fx=d.x;d.fy=d.y})
   .on('drag',(e,d)=>{d.fx=e.x;d.fy=e.y})
   .on('end',(e,d)=>{dragging=false;
     if(!e.active)sim.alphaTarget(0);d.fx=null;d.fy=null;scheduleRelabel()}));
node.each(function(){this.replaceChildren()});
node.filter(d=>d.type==='claim'&&d.goal).append('circle')
 .attr('r',23).attr('fill','none').attr('stroke','var(--goal)').attr('stroke-width',2.2);
node.filter(d=>d.type==='claim').append('circle')
 .attr('r',d=>d.goal?15:10+Math.min(d.impact*1.5,4))
 .attr('fill',d=>d.status==='ESTABLISHED'?'var(--est)':d.status==='REFUTED'?'#8f2738':'#fff')
 .attr('stroke',d=>d.status==='ESTABLISHED'?'#0f6b47':d.status==='REFUTED'?'#6f1728':'var(--open)')
 .attr('stroke-width',2.2);
// no GOAL caption: it is a second label on the same node and always fought
// the title for the space above the ring.  The double ring and the legend
// carry the meaning.
// A square carrying the conjunction sign: edges meet a box cleanly, the
// filled face is a real hit target, and the sign is geometry rather than a
// 9px text glyph -- as text it inherited the label halo, a paper-coloured
// stroke around a tiny character, i.e. a blob at any zoom.
const jn=node.filter(d=>d.type==='junction');
// The gate is a DIRECTIONAL glyph.  A square says nothing about which way a
// route fires, so the shell is a D: premises land on the flat back, and the
// nose is aimed, every tick, at the claim the route would establish.  You
// can read the direction off the shape before you look for an arrowhead.
gate=jn.append('g').attr('class','gate');
gate.append('path')
 .attr('d','M-8.5,-8.5 L0.5,-8.5 L10,0 L0.5,8.5 L-8.5,8.5 Z')
 .attr('fill','var(--paper)')
 .attr('stroke',d=>d.dead?'var(--dead)':'var(--ink)')
 .attr('stroke-width',1.6).attr('stroke-linejoin','round');
// the conjunction sign stays UPRIGHT in the node group -- rotated with the
// shell it stops reading as a sign and becomes a stray tick
jn.append('path')
 .attr('d','M-4.4,3.2 L0,-4 L4.4,3.2')
 .attr('fill','none')
 .attr('stroke',d=>d.dead?'var(--dead)':'var(--ink)')
 .attr('stroke-width',2)
 .attr('stroke-linejoin','miter').attr('stroke-linecap','butt')
 .attr('pointer-events','none')
 .attr('shape-rendering','geometricPrecision');
node.filter(d=>d.type==='stub').append('circle')
 .attr('r',6.5).attr('fill','#fff').attr('stroke','var(--dead)')
 .attr('stroke-width',1.7).attr('stroke-dasharray','3 2');
// A folded region is one block carrying one number, because the whole point
// of the block is that there is nothing left to decide inside it.
const grp=node.filter(d=>d.type==='group');
grp.append('rect')
 .attr('x',d=>-d.gw).attr('y',d=>-d.gh)
 .attr('width',d=>d.gw*2).attr('height',d=>d.gh*2).attr('rx',7)
 .attr('fill','#178a5e1f').attr('stroke','var(--est)').attr('stroke-width',1.8);
grp.append('text')
 .attr('text-anchor','middle').attr('y',4.5)
 .attr('font-size',12).attr('fill','#0f6b47').attr('font-weight',700)
 .attr('pointer-events','none')
 .text(d=>'\u2713 '+d.n+' proven');

const claimNodes=renderNodes.filter(d=>d.type==='claim');
lab=labelLayer.selectAll('text').data(claimNodes,d=>d.id).join('text')
 .attr('text-anchor','middle')
 .style('cursor','pointer')
 .on('click',(e,d)=>{e.stopPropagation();selected=d;highlight(d);show(d)})
 .on('mouseenter',(e,d)=>{if(!dragging&&!selected)highlight(d)})
 .on('mouseleave',()=>{if(!dragging&&!selected)highlight(null)});
lab.each(function(d){
 this.replaceChildren();
 const title=(d.title||'').replace(/\s+/g,' ').trim();
 const lines=title?wrapTitle(title):[''];
 const txt=d3.select(this);
 lines.forEach((ln,i)=>txt.append('tspan').attr('x',0)
  .attr('dy',i?11:(d.goal?40:31)).text(ln));
 const rad=d.goal?23:(10+Math.min(d.impact*1.5,4));
 const w=Math.max.apply(null,lines.map(l=>l.length))*5.9+8;
 const h=lines.length*11+4,top=d.goal?32:23;
 // the node's real footprint, disc plus title, is what the layout must keep
 // apart -- separating circles alone is what let the text collide
 const rec={d:d,el:this,dx:0,dy:0,rad:rad,w:w,h:h,top:top};
 d.lbl=rec;LBL.push(rec);
});
for(const n of renderNodes)setRects(n);
linkForce.distance(linkDist);
sim.force('collide',rectCollide());

node.append('title').text(d=>d.type==='claim'?`${d.id} [${d.status}]`
 :d.type==='group'?`${d.n} established claims — folded`
 :d.type==='junction'?`${d.rtitle||d.route} — ${d.requires.length} inputs, 1 output`
 :(d.rtitle||d.route));
node.on('mouseenter',(e,d)=>{
  if(dragging||selected||hoverId===d.id)return;
  hoverId=d.id;highlight(d)})
 .on('mouseleave',(e,d)=>{
  if(dragging||selected||hoverId!==d.id)return;
  hoverId=null;highlight(null)});
node.on('click',(e,d)=>{e.stopPropagation();selected=d;highlight(d);show(d)});

 LBL.sort((a,b)=>prio(b.d)-prio(a.d));
 activeLabels=LBL;
 labelLayer.raise();
}
// ---- hierarchy ------------------------------------------------------------
// Layers alone are not structure: what makes a derivation readable is the
// ORDER within each layer, so premises sit under the thing they prove and
// edges stop crossing.  Three passes, all standard layered-DAG practice:
//   components  -- disjoint regions are laid side by side, so a tangle stays
//                  a local tangle instead of threading through everything;
//   barycentre  -- sweep down and up, putting each node at the average
//                  position of its neighbours in the adjacent layers, which
//                  is what actually removes crossings;
//   slots       -- x by accumulated label width, so a row cannot self-overlap.
// The result anchors the simulation rather than replacing it: the force still
// resolves label collisions, but it starts from, and is held near, a shape
// that reflects the dependency structure.
function layout(layoutNodes,layoutLinks){
 const par={},find=x=>{while(par[x]!==x)x=par[x]=par[par[x]];return x};
 for(const n of layoutNodes)par[n.id]=n.id;
 const adj={};for(const n of layoutNodes)adj[n.id]=[];
 for(const l of layoutLinks){
  const a=l.source.id||l.source,b=l.target.id||l.target;
  if(adj[a]&&adj[b]){adj[a].push(b);adj[b].push(a);
   const ra=find(a),rb=find(b);if(ra!==rb)par[ra]=rb;}
 }
 const bucket={};
 for(const n of layoutNodes)(bucket[find(n.id)]=bucket[find(n.id)]||[]).push(n);
 const comps=Object.keys(bucket).sort((a,b)=>bucket[b].length-bucket[a].length);
 comps.forEach((r,i)=>bucket[r].forEach(n=>{n.comp=i}));

 const LAY={};
 for(const n of layoutNodes)(LAY[n.layer]=LAY[n.layer]||[]).push(n);
 const layers=Object.keys(LAY).map(Number).sort((a,b)=>a-b);
 const norm=n=>{const row=LAY[n.layer];return row.length>1?n.ord/(row.length-1):.5};
 for(const L of layers){
  LAY[L].sort((a,b)=>a.comp-b.comp||(a.title||a.id).localeCompare(b.title||b.id));
  LAY[L].forEach((n,i)=>{n.ord=i});
 }
 for(let it=0;it<8;it++){
  const seq=(it%2)?layers.slice().reverse():layers;
  for(const L of seq){
   for(const n of LAY[L]){
    let sum=0,c=0;
    for(const m of adj[n.id]){
     const o=byId[m];
     if(o&&o.layer!==L&&o.ord!=null){sum+=norm(o);c++}
    }
    n.bary=c?sum/c:norm(n);
   }
   LAY[L].sort((a,b)=>a.comp-b.comp||a.bary-b.bary);
   LAY[L].forEach((n,i)=>{n.ord=i});
  }
 }
 // Hierarchy INFORMS the layout, it does not replace it.  Pinning nodes to
 // computed slots produced rigid 200-wide rows and was unreadable; the force
 // layout packs 2D far better.  So the ordering above is used only to seed
 // positions -- premises start near the things they prove, in an order that
 // already has few crossings -- and then the ordinary forces take over and
 // find the shape.
 const SEED=250;
 for(const L of layers){
  const row=LAY[L];
  row.forEach((n,i)=>{
   n.x=W/2+(i-(row.length-1)/2)*SEED;
   n.y=bandY(n)+(i%2?12:-12);
  });
 }
}
let activeLayoutNodes=[],activeLabels=[],activeLayoutLinks=[],overviewFrame=0;
const LPAD=3;
// LABELS ARE NEVER HIDDEN.  A node without its name is useless, so placement
// only ever CHOOSES A POSITION: each label is tried under the node, above it,
// pushed further out, and offset left/right, and the candidate with the least
// overlap against the labels already placed and the node discs wins.  Overlap
// is minimised, never traded for a disappearing title.
let relabelPending=0;
function scheduleRelabel(){
 if(relabelPending)return;
 relabelPending=setTimeout(()=>{relabelPending=0;relabel()},260);
}
function setPos(o,dx,dy){o.dx=dx;o.dy=dy}
function ovl(a,b){
 const x=Math.min(a[2],b[2])-Math.max(a[0],b[0]);
 if(x<=0)return 0;
 const y=Math.min(a[3],b[3])-Math.max(a[1],b[1]);
 return y>0?x*y:0;
}
function boxIndex(){
 const cells=new Map(),size=180;
 function keys(b,visit){
  for(let x=Math.floor(b[0]/size);x<=Math.floor(b[2]/size);x++)
   for(let y=Math.floor(b[1]/size);y<=Math.floor(b[3]/size);y++)visit(x+','+y);
 }
 return {add(b){keys(b,k=>{if(!cells.has(k))cells.set(k,[]);cells.get(k).push(b)})},
  near(b){const found=new Set();keys(b,k=>{for(const v of cells.get(k)||[])found.add(v)});return found}};
}
function relabel(){
 const sd=document.getElementById('showdead').checked;
 const placed=boxIndex(),discs=boxIndex();
 for(const n of activeLayoutNodes){
  if(n.gone||(n.dead&&!sd)||!isFinite(n.x))continue;
  const r=(n.type==='claim'?(n.goal?23:12):9)+2;
  discs.add([n.x-r,n.y-r,n.x+r,n.y+r,n]);
 }
 for(const o of activeLabels){
  const d=o.d;
  if(d.gone||!isFinite(d.x))continue;
  const w=o.w+LPAD*2,h=o.h+LPAD*2;
  const x0=d.x-w/2,below=d.y+o.top-LPAD;   // absolute box of the default spot
  const up=(d.y-o.rad-6-o.h-LPAD)-below;   // flip above the disc
  // ONLY directly under or directly over the node.  Sliding a title sideways
  // to dodge a collision silently reassigns it to whichever node it lands
  // near, and leaves its own node looking untitled.  Horizontal separation is
  // the layout's job -- the collide force moves NODES apart -- not the
  // label placer's.
  const cands=[[0,0],[0,up]];
  let best=null,bestScore=Infinity;
  for(const c of cands){
   const b=[x0+c[0],below+c[1],x0+c[0]+w,below+c[1]+h];
   let sc=0;
   for(const other of placed.near(b))sc+=ovl(b,other);
   for(const other of discs.near(b))if(other[4]!==d)sc+=ovl(b,other)*1.6;
   if(sc<bestScore){bestScore=sc;best=[c,b];if(sc===0)break}
  }
  setPos(o,best[0][0],best[0][1]);
  setRects(d);
  placed.add(best[1]);
 }
 placeLabels();
}
// Focus: hover previews, a click sticks, clicking the background clears.
// A route is highlighted whole -- reaching a junction or a stub pulls in its
// other endpoints, so a multi-premise route never lights up half-drawn.
let selected=null;
const _ends=l=>[l.source.id||l.source,l.target.id||l.target];
// Focus is defined by ROUTE MEMBERSHIP, not by walking the graph.  Expanding
// through neighbours pulled in whole unrelated routes: a hub is adjacent to
// its premises, its premises are adjacent to their own other routes, and the
// obstruction edges of every dead route sharing a killer came along too --
// which is why unrelated red edges lit up.  An edge belongs to exactly one
// route, so the set is exactly the edges of the routes that touch this node.
let edgesAt=null,edgesOf=null;   // edges by endpoint and by route
function indexEdges(){
 edgesAt=new Map();edgesOf=new Map();
 const file=(map,key,l)=>{const seen=map.get(key);if(seen)seen.push(l);else map.set(key,[l])};
 for(const l of REAL){
  const[a,b]=_ends(l);
  file(edgesAt,a,l);if(b!==a)file(edgesAt,b,l);
  if(l.route)file(edgesOf,l.route,l);
 }
}
function focusSet(d){
 if(!edgesAt)indexEdges();   // once: hovering must not read every edge
 const routes=new Set(),keep=new Set([d.id]),edges=new Set();
 const touching=edgesAt.get(d.id)||[];
 if(d.type==='claim'){for(const l of touching)if(l.route)routes.add(l.route)}
 else if(d.route)routes.add(d.route);
 const add=l=>{edges.add(l);for(const id of _ends(l))keep.add(id)};
 touching.forEach(add);
 for(const rid of routes)(edgesOf.get(rid)||[]).forEach(add);
 return {keep,edges};
}
function highlight(d){
 if(!d){g.classed('focus',false);
  node.classed('dim',false).classed('hot',false);
  lab.classed('dim',false).classed('hot',false);
  line.classed('dim',false).classed('hot',false);return}
 const {keep,edges}=focusSet(d);
 g.classed('focus',true);
 node.classed('dim',n=>!keep.has(n.id)).classed('hot',n=>n.id===d.id);
 lab.classed('dim',n=>!keep.has(n.id)).classed('hot',n=>n.id===d.id);
 line.classed('dim',l=>!edges.has(l))
     .classed('hot',l=>{const[a,b]=_ends(l);return a===d.id||b===d.id});
}
// Guards, because the layout moves under a still cursor: without them the
// graph fires enter/leave at itself while you drag or while it settles, and
// each one rewrites classes on every node and edge.
let dragging=false,hoverId=null;
// Every id in a panel is a link into the graph, and every artifact is a link
// out to the file it names -- nothing in the panel is a dead end.
const artlist=arts=>!arts||!arts.length?''
 :'<h3 class="sec">Artifacts</h3><ul class="arts">'+arts.map(a=>
   a[1]?`<li><a href="${esc(a[1])}" target="_blank" rel="noopener">${esc(a[0])}</a></li>`
       :`<li>${esc(a[0])}</li>`).join('')+'</ul>';
function showRoute(rid){
 const base=(DATA.routes||{})[rid];
 if(!base){location.href=rid+'.html';return}
 const request=++panelLoad;
 pbody.innerHTML='<p class="hint">Loading route\u2026</p>';openPanel();
 detailFor(rid).then(extra=>{if(request===panelLoad)
  renderRoute(rid,Object.assign({},base,extra))});
}
function renderRoute(rid,r){
 const blocked=new Set(r.blocked||[]);
 const nq=(r.requires||[]).length;
 let h=`<span class="chip route">route${r.dead?' &middot; failed':''}</span>
  <h2>${esc(r.title||rid)}</h2><code>${esc(rid)}</code>`;
 if(r.touched)h+=`<p class="hint">${r.touched==='9999'?'changed in this checkout'
  :'last changed '+esc(r.touched.slice(0,10))}</p>`;
 // the panel says the same thing the glyph does: what goes in, what comes out
 h+=`<p class="flow">${nq>1?`${nq} inputs &#8594; <b>AND</b> &#8594; 1 output`
  :nq===1?'1 input &#8594; 1 output':'no input (direct proof) &#8594; 1 output'}</p>`;
 h+='<h3 class="sec">Inputs &mdash; all of them required</h3><ul class="fr ctx">';
 if(!nq)
  h+='<li><span class="mk ok">nothing</span> a complete direct proof</li>';
 else for(const q of r.requires)
  h+=`<li>${blocked.has(q)?'<span class="mk open">open</span>':'<span class="mk ok">have it</span>'} ${clink(q)}</li>`;
 h+='</ul>';
 h+=`<h3 class="sec">Output &mdash; ${r.dead?'invalid target':'would establish'}</h3><ul class="fr ctx"><li>${clink(r.target)}</li></ul>`;
 if(r.dead&&((r.killers||[]).length||(r.reasons||[]).length)){
  h+='<h3 class="sec">Why it failed</h3><ul class="fr ctx">';
  for(const k of r.killers)h+=`<li><span class="mk dead">ruled out by</span> ${clink(k)}</li>`;
  if(!(r.killers||[]).length)
   for(const reason of r.reasons||[])h+=`<li><span class="mk dead">invalid</span> ${esc(reason)}</li>`;
  h+='</ul>';
 }
 if(r.html)h+='<details id="statement"><summary>Argument</summary><div class="stmt"></div></details>';
 h+=artlist(r.arts)+`<p><a href="#" data-focus="${esc(rid)}">focus this route &#8594;</a></p><p><a class="open-page" href="${esc(rid)}.html">open page &#8594;</a></p>`;
 pbody.innerHTML=h;
 bindStatement(r.html);afterPanel();
}
function bindStatement(html){
 const statement=pbody.querySelector('#statement');if(!statement)return;
 statement.ontoggle=()=>{if(statement.open){statement.ontoggle=null;
  statement.querySelector('.stmt').innerHTML=html||'(no statement)';afterPanel()}};
}
function afterPanel(){
 pbody.querySelectorAll('button[data-counterfactual]').forEach(button=>button.onclick=()=>{
  const id=button.dataset.counterfactual;button.disabled=true;button.textContent='Calculating…';
  setTimeout(()=>{if(button.isConnected){button.outerHTML=counterfactualPanel(id);afterPanel()}},0);
 });
 pbody.querySelectorAll('button[data-more]').forEach(button=>button.onclick=()=>{
  const section=panelSections[+button.dataset.more];
  const more=section.rows.slice(section.shown,section.shown+20);section.shown+=more.length;
  button.parentElement.insertAdjacentHTML('beforebegin',more.join(''));
  if(section.shown===section.rows.length)button.parentElement.remove();
  else button.textContent='show more ('+(section.rows.length-section.shown)+' remaining)';
  afterPanel();
 });
 pbody.querySelectorAll('a[data-goto]').forEach(a=>a.onclick=e=>{
  e.preventDefault();selectById(a.dataset.goto)});
 pbody.querySelectorAll('a[data-route]').forEach(a=>a.onclick=e=>{
  e.preventDefault();const rid=a.dataset.route;
  const hub=byId['j:'+rid]||byId['x:'+rid];
  if(hub){selected=hub;highlight(hub)}
  showRoute(rid);pbody.scrollTop=0});
 pbody.querySelectorAll('a[data-focus]').forEach(a=>a.onclick=e=>{
  e.preventDefault();if(window.focusProof)window.focusProof(a.dataset.focus)});
 openPanel();
 if(window.cairnTypeset)cairnTypeset(pbody);
}
// A node means little alone: what matters is how it was reached, what has
// been tried against it, what waits on it, and what it would buy.  The panel
// answers those before it shows the statement.
const RT=id=>(DATA.routes||{})[id]||{};
const claimById={};for(const c of DATA.claims)claimById[c.id]=c;
const routeEntries=Object.entries(DATA.routes||{});
const baseEstablished=new Set(DATA.claims.filter(c=>c.status==='ESTABLISHED').map(c=>c.id));
const baseInvalidated=new Set(routeEntries.filter(x=>x[1].dead).map(x=>x[0]));
function sameSet(a,b){
 if(a.size!==b.size)return false;for(const x of a)if(!b.has(x))return false;return true;
}
function counterfactual(id){
 let prevInv=new Set(),prevRef=new Set(),seen=new Set(['|']);
 for(let step=0;step<64;step++){
  // Forward chaining: a route fires when its last missing premise arrives.
  const est=new Set(prevRef.has(id)?[]:[id]),missing=new Map(),queue=[...est];
  const fire=(rid,r)=>{
   if(prevInv.has(rid)||prevRef.has(r.target)||est.has(r.target))return;
   est.add(r.target);queue.push(r.target)};
  for(const [rid,r] of routeEntries)if(!r.requires.length)fire(rid,r);
  for(let i=0;i<queue.length;i++)for(const rid of claimById[queue[i]].needs){
   const r=DATA.routes[rid];
   const left=(missing.has(rid)?missing.get(rid):r.requires.length)-1;
   missing.set(rid,left);if(!left)fire(rid,r)}
  const ref=new Set();
  for(const c of DATA.claims)if((c.refuters||[]).some(q=>est.has(q)))ref.add(c.id);
  const inv=new Set();
  for(const c of DATA.claims)if(est.has(c.id))for(const rid of c.kills||[])inv.add(rid);
  for(const [rid,r] of routeEntries)
   if(ref.has(r.target)||r.requires.some(q=>ref.has(q)))inv.add(rid);
  if(sameSet(inv,prevInv)&&sameSet(ref,prevRef))return {est,inv,stable:true};
  const key=[...inv].sort().join(',')+'|'+[...ref].sort().join(',');
  if(seen.has(key))return {est,inv,stable:false};
  seen.add(key);prevInv=inv;prevRef=ref;
 }
 return {est:new Set(),inv:new Set(),stable:false};
}
function givesFor(id){
 const x=counterfactual(id);
 return {unstable:!x.stable,
  claims:[...x.est].filter(c=>c!==id&&!baseEstablished.has(c)).sort(),
  lost:[...baseEstablished].filter(c=>!x.est.has(c)).sort(),
  routes:[...x.inv].filter(r=>!baseInvalidated.has(r)).sort(),
  reopened:[...baseInvalidated].filter(r=>!x.inv.has(r)).sort()};
}
const rlink=rid=>`<a href="#" data-route="${esc(rid)}">${esc(RT(rid).title||rid)}</a>`;
const clink=cid=>{const c=claimById[cid];
 return `<a href="#" data-goto="${esc(cid)}">${esc(c?c.title:cid)}</a>`};
function routeMark(rid){
 const r=RT(rid);
 if(r.dead)return '<span class="mk dead">failed</span>';
 if(r.status==='COMPLETE')return '<span class="mk ok">proves it</span>';
 return `<span class="mk open">needs ${(r.blocked||[]).length}</span>`;
}
const panelSections=[];
function sec(label,n,rows){
 if(!rows.length)return '';
 const key=panelSections.push({rows,shown:20})-1;
 return `<h3 class="sec">${label}<span class="ct">${n}</span></h3>`
  +'<ul class="fr ctx">'+rows.slice(0,20).join('')
  +(rows.length>20?`<li><button data-more="${key}">show more (${rows.length-20} remaining)</button></li>`:'')+'</ul>';
}
function routeRow(rid,note){
 const r=RT(rid),k=r.killers||[],bl=r.blocked||[],why=r.reasons||[];
 let sub='';
 if(note)sub+=`<span class="sub">${note}</span>`;
 if(k.length)sub+=`<span class="sub">ruled out by ${k.map(clink).join(', ')}</span>`;
 else if(r.dead&&why.length)sub+=`<span class="sub">${esc(why.join('; '))}</span>`;
 else if(bl.length)sub+=`<span class="sub">still needs ${bl.map(clink).join(', ')}</span>`;
 return `<li>${routeMark(rid)}${rlink(rid)}${sub}</li>`;
}
function ctx(d){
 let h='';
 const into=d.into||[],needs=d.needs||[],kills=d.kills||[];
 if(d.status==='ESTABLISHED'&&d.via)
  h+=sec('Established by',1,[routeRow(d.via)]);
 if(d.status==='REFUTED')
  h+=sec('Proved false by',(d.refuted_by||[]).length,
         (d.refuted_by||[]).map(c=>`<li><span class="mk dead">refuter</span>${clink(c)}</li>`));
 const live=into.filter(r=>r!==d.via&&!RT(r).dead);
 const dead=into.filter(r=>r!==d.via&&RT(r).dead);
 h+=sec(d.status==='ESTABLISHED'?'Other routes':d.status==='REFUTED'?'Invalid routes':'Routes open',live.length,
        live.map(r=>routeRow(r)));
 if(!into.length&&d.status==='OPEN')
  h+='<h3 class="sec">Routes</h3><p class="hint">None — nothing in the graph yet proposes how to get this.</p>';
 h+=sec('Needed by',needs.length,needs.map(r=>
   routeRow(r,'establishes '+clink(RT(r).target))));
 if(d.status==='OPEN')h+=`<p><button data-counterfactual="${d.id}">explore what establishing this claim changes</button></p>`;
 const disproves=refutes[d.id]||[];
 h+=sec(d.status==='ESTABLISHED'?'Refutes':'Would refute',disproves.length,
  disproves.map(id=>`<li><span class="mk dead">refutes</span>${clink(id)}</li>`));
 h+=sec('Rules out',kills.length,kills.map(r=>
   routeRow(r,'a route to '+clink(RT(r).target))));
 // failed attempts last: history, not the way forward
 h+=sec('Failed attempts',dead.length,dead.map(r=>routeRow(r)));
 return h;
}
function counterfactualPanel(id){
 const g=givesFor(id);
  const rows=[];
  if(g.unstable)
   rows.push('<li class="hint">no stable invalidation fixpoint for this counterfactual</li>');
  for(const c of g.claims.slice(0,12))
   rows.push(`<li><span class="mk ok">unlocks</span>${clink(c)}</li>`);
  if(g.claims.length>12)
   rows.push(`<li class="hint">\u2026and ${g.claims.length-12} more unlocked</li>`);
  for(const c of g.lost.slice(0,12))
   rows.push(`<li><span class="mk dead">retracts</span>${clink(c)}</li>`);
  for(const r of g.routes.slice(0,8))
   rows.push(`<li><span class="mk dead">closes</span>${rlink(r)}</li>`);
  for(const r of g.reopened.slice(0,8))
   rows.push(`<li><span class="mk ok">reopens</span>${rlink(r)}</li>`);
 return sec('If established',rows.length,rows)||'<p class="hint">No other claims or routes change.</p>';
}
function showRegion(gn){
 panelLoad++;
 pbody.innerHTML=`<span class="chip ESTABLISHED">${gn.open?'EXPANDED':'FOLDED'}</span>
  <h2>${gn.n} established claims</h2>
  <p class="hint">${gn.open
   ?'Back on the canvas as ' +gn.n+' separate claims.'
   :'A settled interior &mdash; every claim in here is proved, and no open route reads from one of them directly.'}
  Nothing about the graph changed: folding is a way of looking at it.</p>
  <p>${gn.open?`<a href="#" data-fold="${gn.id}">fold it back &#8594;</a>`
              :`<a href="#" data-expand="${gn.id}">expand this region &#8594;</a>`}</p>
  <h3 class="sec">Contains</h3><ul class="fr">`
  +gn.members.map(m=>`<li data-id="${m}">${esc(byId[m].title)}<br><span class="imp">${m}</span></li>`).join('')
  +'</ul>';
 afterPanel();
 pbody.querySelectorAll('li[data-id]').forEach(li=>
  li.onclick=()=>selectById(li.dataset.id));
 pbody.querySelectorAll('a[data-expand]').forEach(a=>a.onclick=e=>{
  e.preventDefault();expandRegion(a.dataset.expand);showRegion(byId[a.dataset.expand])});
 pbody.querySelectorAll('a[data-fold]').forEach(a=>a.onclick=e=>{
  e.preventDefault();foldRegion(a.dataset.fold);showRegion(byId[a.dataset.fold])});
 openPanel();
}
// Expanding removes the very node the focus was built around, so the focus
// goes with it -- otherwise the graph stays dimmed around nothing.
function setOpen(gid,v){
 const gn=byId[gid];
 if(!gn||gn.open===v)return;
 gn.open=v;
 if(selected&&(selected===gn||selected.region===gid)){selected=null;highlight(null)}
 refreshVis();
}
function expandRegion(gid){setOpen(gid,true)}
function foldRegion(gid){setOpen(gid,false)}
function show(d){
 if(d.type==='group'){showRegion(d);return}
 if(d.type==='claim'){
  const request=++panelLoad;
  pbody.innerHTML='<p class="hint">Loading claim\u2026</p>';openPanel();
  detailFor(d.id).then(extra=>{if(request===panelLoad)renderClaim(d,extra)});
 }else{
  showRoute(d.route);
 }
}
function renderClaim(d,extra){
  panelSections.length=0;
  pbody.innerHTML=`${d.goal?'<span class="chip goal">GOAL</span> ':''}<span class="chip ${d.status}">${d.status}</span>
   <h2>${esc(d.title)}</h2><code>${d.id}</code>
   ${d.lock?`<p class="hint">claimed (${esc(d.lock)})</p>`:''}
   ${ctx(d)}
   <details id="statement"><summary>Statement</summary><div class="stmt"></div></details>
   ${artlist(extra.arts)}
   <p><a href="#" data-focus="${d.id}">focus this claim &#8594;</a></p>
   <p><a class="open-page" href="${d.id}.html">open page &#8594;</a></p>`;
  bindStatement(extra.html);afterPanel();
}
selectById=id=>window.focusProof(id);
svg.on('click',e=>{
 if(activeLayoutNodes.length>400){
  const t=d3.zoomTransform(svg.node()),[px,py]=d3.pointer(e,svg.node());
  const [x,y]=t.invert([px,py]);
  const d=d3.least(activeLayoutNodes,n=>Math.hypot(n.x-x,n.y-y));
  if(d&&Math.hypot(d.x-x,d.y-y)<Math.max(24,14/t.k)){
   if(d.type==='group'){selected=d;show(d)}else selectById(d.route||d.id);
   return;
  }
 }
 selected=null;highlight(null);closePanel();
});
const foldBox=document.getElementById('fold');
const viewMode=document.getElementById('viewmode');
const focusDepth=document.getElementById('focusdepth');
const routeCap=document.getElementById('routecap');
const routeSort=document.getElementById('routesort');
const depthOut=document.getElementById('depthout');
const routeOut=document.getElementById('routeout');
const scopeCount=document.getElementById('scopeCount');
let focusAnchor=(DATA.claims.find(c=>c.goal)||DATA.claims.find(c=>c.root)
 ||DATA.claims[0]||{}).id,focusRoute=null;
const goalPick=document.getElementById('goalpick');
for(const c of DATA.claims.filter(c=>c.goal)){const option=new Option(c.title,c.id);goalPick.add(option)}
goalPick.value=focusAnchor;
goalPick.onchange=()=>window.focusProof(goalPick.value);
function routeOrder(a,b){
 const x=a[1],y=b[1];
 const mode=routeSort.value;
 const score=mode==='recent'
  ?(y.touched||'').localeCompare(x.touched||'')
    ||(x.blocked||[]).length-(y.blocked||[]).length
    ||(+x.dead)-(+y.dead)
  :mode==='missing'
  ?(x.blocked||[]).length-(y.blocked||[]).length
    ||(+x.dead)-(+y.dead)
    ||(y.touched||'').localeCompare(x.touched||'')
  :(x.status==='COMPLETE'?0:1)-(y.status==='COMPLETE'?0:1)
    ||(+x.dead)-(+y.dead)
    ||(y.touched||'').localeCompare(x.touched||'');
 return score||a[0].localeCompare(b[0]);
}
const focusInto={};
for(const rid in DATA.routes){const r=DATA.routes[rid];
 (focusInto[r.target]=focusInto[r.target]||[]).push([rid,r])}
function sortWays(){for(const id in focusInto)focusInto[id].sort(routeOrder)}
sortWays();
const refutes={};
for(const c of DATA.claims)for(const id of c.refuters||[])
 (refutes[id]=refutes[id]||[]).push(c.id);
function currentScope(includeDead=true){
 const claims=new Set(),routes=new Set(),depths=new Map(),mode=viewMode.value;
 const addClaim=(id,depth)=>{if(!byId[id])return;claims.add(id);
  if(!depths.has(id))depths.set(id,depth)};
 const addRoute=(rid,depth)=>{const r=DATA.routes[rid];if(!r)return;
  routes.add(rid);addClaim(r.target,depth);
  for(const q of r.requires)addClaim(q,depth+1);
  for(const q of r.killers||[])addClaim(q,depth+1);
 };
 if(mode==='all'){
  for(const c of DATA.claims)addClaim(c.id,c.depth||0);
  for(const rid in DATA.routes)if(includeDead||!DATA.routes[rid].dead)addRoute(rid,0);
 }else{
  addClaim(focusAnchor,0);
  // The anchor's effects are part of its meaning, including negative effects.
  for(const id of refutes[focusAnchor]||[])addClaim(id,1);
  for(const id of byId[focusAnchor]?.refuted_by||[])addClaim(id,1);
  if(includeDead)for(const rid of byId[focusAnchor]?.kills||[])addRoute(rid,0);
  if(focusRoute)addRoute(focusRoute,0);
  let front=[...claims],visited=new Set();
  const levels=mode==='goal'?Infinity:+focusDepth.value;
  for(let level=0;front.length&&level<levels;level++){
   const next=[];
   for(const cid of front){
    if(visited.has(cid))continue;visited.add(cid);
    const choices=(focusInto[cid]||[]).filter(x=>includeDead||!x[1].dead);
    for(const [rid,r] of mode==='goal'?choices:choices.slice(0,+routeCap.value)){
     addRoute(rid,depths.get(cid)||0);
     for(const q of r.requires)if(!visited.has(q))next.push(q);
    }
   }
   front=next;
  }
 }
 // Show the established refuters of every false claim in the selected proof.
 for(const id of [...claims])for(const q of byId[id]?.refuted_by||[])
  addClaim(q,(depths.get(id)||0)+1);
 return {claims,routes,depths};
}
window.focusProof=id=>{
 const route=DATA.routes[id],d=route?byId[route.target]:byId[id];
 if(!d||d.type!=='claim')return;
 focusAnchor=d.id;focusRoute=route?id:null;viewMode.value='focus';
 goalPick.value=d.goal?d.id:'';
 if(route?.dead)document.getElementById('showdead').checked=true;
 refreshVis();selected=route?(byId['j:'+id]||byId['x:'+id]||d):d;
 highlight(selected);if(route)showRoute(id);else show(d);
 pbody.scrollTop=0;history.replaceState(null,'','#node='+encodeURIComponent(id));
 goHome();
};
viewMode.onchange=refreshVis;
focusDepth.oninput=()=>{depthOut.value=focusDepth.value;refreshVis()};
routeCap.oninput=()=>{routeOut.value=routeCap.value;refreshVis()};
routeSort.onchange=()=>{sortWays();refreshVis()};
if(groups.length){
 const hid=groups.reduce((a,gn)=>a+gn.n,0);
 // default to folded only when the settled part is genuinely in the way
 foldBox.checked=hid>=25;
 document.getElementById('foldbox').title=
  hid+' established claims fold into '+groups.length+' block'+(groups.length>1?'s':'');
}else document.getElementById('foldbox').style.display='none';
foldBox.onchange=()=>{
 if(foldBox.checked)for(const gn of groups)gn.open=false;
 refreshVis();
};
function refreshVis(){
 sim.stop();clearTimeout(relabelPending);relabelPending=0;
 const sd=document.getElementById('showdead').checked;
 const fold=foldBox.checked&&viewMode.value!=='focus';
 const scope=currentScope(sd);
 for(const d of nodes){const inside=d.type==='claim'?scope.claims.has(d.id)
  :(d.type==='junction'||d.type==='stub')?scope.routes.has(d.route)
  :d.members.some(id=>scope.claims.has(id));
  d.gone=!inside||(d.type==='group'?(!fold||d.open)
   :d.region?(fold&&!byId[d.region].open):false)||!!(d.dead&&!sd);
  const depth=scope.depths.get(d.type==='claim'?d.id:d.tgt);
  d.layer=depth==null?Math.round(d.depth*2):depth*2+(d.type==='claim'?0:1);
 }
 const activeNodes=nodes.filter(d=>!d.gone);
 const activeIds=new Set(activeNodes.map(d=>d.id));
 const activeLinks=links.filter(l=>activeIds.has(l.source.id)&&activeIds.has(l.target.id)
  &&(!l.route||scope.routes.has(l.route))&&(!l.dead||sd));
 activeLayoutNodes=activeNodes;
 // Detach old links before reinitializing the simulation's smaller node set.
 linkForce.links([]);sim.nodes(activeNodes);linkForce.links(activeLinks);
 activeLayoutLinks=activeLinks.filter(real);
 renderScope(activeNodes.length<=400?activeNodes:[],activeNodes.length<=400?activeLinks:[]);
 for(const d of activeNodes)setRects(d);
 layout(activeNodes,activeLayoutLinks);
 g.classed('showdead',sd);
 scopeCount.textContent=activeNodes.length+' shown / '+DATA.claims.length+' claims';
 document.getElementById('depthbox').hidden=viewMode.value!=='focus';
 document.getElementById('routebox').hidden=viewMode.value!=='focus';
 selected=null;highlight(null);relabel();drawFrame();
 // Small scopes settle interactively; large overviews use the layered layout.
 // No full-corpus simulation runs during navigation or overview rendering.
 if(activeNodes.length<=400)sim.alpha(.5).restart();
 goHome();
}
document.getElementById('showdead').onchange=refreshVis;
function placeLabels(){
 for(const o of activeLabels)
  o.el.setAttribute('transform',
   'translate('+(o.d.x+o.dx)+','+(o.d.y+o.dy)+')');
}
function drawFrame(){
 scheduleOverview();
 line.each(trimEdge)
     .attr('x1',l=>l.ex1).attr('y1',l=>l.ey1)
     .attr('x2',l=>l.ex2).attr('y2',l=>l.ey2);
 node.attr('transform',d=>`translate(${d.x},${d.y})`);
 gate.attr('transform',gateAim);
 placeLabels();
}
sim.on('tick',()=>{drawFrame();scheduleRelabel()});
const overview=document.getElementById('overview'),brush=overview.getContext('2d');
function scheduleOverview(){
 if(overviewFrame)return;
 overviewFrame=requestAnimationFrame(()=>{overviewFrame=0;drawOverview()});
}
function drawOverview(){
 const width=svg.node().clientWidth,height=svg.node().clientHeight,dpr=devicePixelRatio||1;
 if(overview.width!==Math.round(width*dpr)||overview.height!==Math.round(height*dpr)){
  overview.width=Math.round(width*dpr);overview.height=Math.round(height*dpr);
 }
 brush.setTransform(dpr,0,0,dpr,0,0);brush.clearRect(0,0,width,height);
 if(activeLayoutNodes.length<=400)return;
 const t=d3.zoomTransform(svg.node());
 brush.translate(t.x,t.y);brush.scale(t.k,t.k);
 const x0=-t.x/t.k-300,x1=(width-t.x)/t.k+300;
 const y0=-t.y/t.k-100,y1=(height-t.y)/t.k+100;
 for(const l of activeLayoutLinks){
  const a=l.source,b=l.target;
  if(Math.max(a.x,b.x)<x0||Math.min(a.x,b.x)>x1||Math.max(a.y,b.y)<y0||Math.min(a.y,b.y)>y1)continue;
  trimEdge(l);const dead=l.dead||l.kind==='kill'||l.kind==='refute';
  brush.strokeStyle=dead?'#c43c2e':'#17171466';brush.lineWidth=(l.out?2:1)/Math.max(.5,t.k);
  brush.setLineDash(dead?[5,3]:[]);brush.beginPath();brush.moveTo(l.ex1,l.ey1);brush.lineTo(l.ex2,l.ey2);brush.stroke();
  if(t.k>.3){const angle=Math.atan2(b.y-a.y,b.x-a.x),r=7;
   brush.setLineDash([]);brush.beginPath();brush.moveTo(l.ex2,l.ey2);
   brush.lineTo(l.ex2-r*Math.cos(angle-.45),l.ey2-r*Math.sin(angle-.45));
   brush.lineTo(l.ex2-r*Math.cos(angle+.45),l.ey2-r*Math.sin(angle+.45));
   brush.closePath();brush.fillStyle=dead?'#c43c2e':'#17171499';brush.fill();
  }
 }
 brush.setLineDash([]);brush.font='10px monospace';brush.textAlign='center';
 for(const d of activeLayoutNodes){
  if(d.x<x0||d.x>x1||d.y<y0||d.y>y1)continue;
  brush.fillStyle=d.status==='ESTABLISHED'?'#178a5e':d.status==='REFUTED'?'#8f2738':'#fff';
  brush.strokeStyle=d.dead?'#c43c2e':d.goal?'#4f46e5':'#c08a00';brush.lineWidth=2;
  brush.beginPath();
  if(d.type==='claim')brush.arc(d.x,d.y,d.goal?15:11,0,2*Math.PI);
  else brush.rect(d.x-9,d.y-9,18,18);
  brush.fill();brush.stroke();
  if(d.goal){brush.beginPath();brush.arc(d.x,d.y,23,0,2*Math.PI);brush.stroke()}
  if(t.k>=.4&&d.type==='claim'){
   brush.fillStyle='#555';const lines=wrapTitle(d.title);
   lines.forEach((line,i)=>brush.fillText(line,d.x,d.y+34+i*11));
  }
 }
}
new ResizeObserver(()=>{scheduleOverview()}).observe(svg.node());
window.goHome=goHome;
function goHome(){
 const target=byId[focusAnchor];
 if(!target||!isFinite(target.x))return;
 const width=svg.node().clientWidth-(panel.classList.contains('open')?panel.clientWidth:0);
 const k=.85;
 svg.interrupt().call(zoom.transform,
  d3.zoomIdentity.translate(width/2-k*target.x,90-k*target.y).scale(k));
}
function fitView(){
 if(!activeLayoutNodes.length)return;
 const width=svg.node().clientWidth-(panel.classList.contains('open')?panel.clientWidth:0);
 const height=svg.node().clientHeight;
 const x0=d3.min(activeLayoutNodes,d=>d.x-d.mx),x1=d3.max(activeLayoutNodes,d=>d.x+d.mx);
 const y0=d3.min(activeLayoutNodes,d=>d.y-d.my),y1=d3.max(activeLayoutNodes,d=>d.y+d.my);
 const k=Math.min(1,Math.max(.00001,Math.min(width/(x1-x0+80),height/(y1-y0+80))));
 svg.interrupt().call(zoom.transform,d3.zoomIdentity
  .translate(width/2-k*(x0+x1)/2,height/2-k*(y0+y1)/2).scale(k));
}
document.getElementById('fitview').onclick=fitView;
sim.on('end',()=>{clearTimeout(relabelPending);relabelPending=0;relabel()});

refreshVis();
function readFocus(){if(location.hash.startsWith('#node='))
 window.focusProof(decodeURIComponent(location.hash.slice(6)))}
window.addEventListener('hashchange',readFocus);readFocus();
}
__SEARCH_JS__
</script>
"""


_ID_TOKEN = _Pattern(r"[a-z0-9][a-z0-9-]{1,63}")


def autolink(html_str, ids):
    """Hyperlink every mention of a known node id in already-rendered HTML."""
    known = {t for t in set(_ID_TOKEN.findall(html_str)) if t in ids}
    return _autolink_known(html_str, known) if known else html_str


def _autolink_known(html_str, known):
    """autolink, given exactly which of the text's tokens are node ids."""
    # Anchors and typeset formulas never span lines of generated HTML, so a
    # line naming no node can be left alone without being looked into.
    return "\n".join(
        _autolink_line(line, known) if any(k in line for k in known) else line
        for line in html_str.split("\n"))


def _autolink_line(line, known):
    parts = _TAG.split(line)
    in_a, in_math = 0, False
    link = lambda m: (f'<a href="{m.group(0)}.html">{m.group(0)}</a>'
                      if m.group(0) in known else m.group(0))
    for i, part in enumerate(parts):
        if part.startswith("<"):
            if part.startswith("<a"):
                in_a += 1
            elif part.startswith("</a"):
                in_a = max(0, in_a - 1)
            elif 'class="mathblock"' in part:
                in_math = True
            elif part.startswith("</div") and in_math:
                in_math = False
        # an anchor inside a formula would split the text node KaTeX needs
        elif not in_a and not in_math and any(k in part for k in known):
            parts[i] = _ID_TOKEN.sub(link, part)
    return "".join(parts)


def goal_depths(graph):
    """Derivation distance of each claim from the goal/root anchors,
    through live routes only — the vertical hierarchy of the site."""
    anchors = sorted(set(graph.goals) | set(graph.roots))
    depth = {a: 0 for a in anchors}
    for q in anchors:       # grows while it is walked: breadth first
        for rid in graph.routes_into.get(q, ()):
            if rid not in graph.invalidated:
                for req in graph.route_requires[rid]:
                    if req not in depth:
                        depth[req] = depth[q] + 1
                        anchors.append(req)
    return depth


def _web_root():
    """`https://host/owner/repo` for the origin remote, or None.

    Artifacts name files in the repository, so on a published site they should
    be one click from the node that cites them.  Derived from the remote rather
    than configured, so it is right by default and absent when there is no
    remote to be right about."""
    r = _git("remote", "get-url", "origin")
    if r.returncode != 0:
        return None
    url = r.stdout.strip()
    m = re.match(r"^(?:git@|ssh://git@)([^:/]+)[:/](.+?)(?:\.git)?$", url)
    if not m:
        m = re.match(r"^https?://(?:[^@/]+@)?([^/]+)/(.+?)(?:\.git)?$", url)
    if not m:
        return None
    return f"https://{m.group(1)}/{m.group(2)}"


def _web_ref():
    r = _git("rev-parse", "--abbrev-ref", "HEAD")
    ref = r.stdout.strip() if r.returncode == 0 else ""
    return ref if ref and ref != "HEAD" else "main"


def artifact_links(paths, root, ref):
    """[(label, href|None)] for an `artifacts:` list.

    Prefer this site's own rendered page for the file, so a reader stays where
    the mathematics is typeset; fall back to the source host only for files that are
    not in the working tree (revision pins) or too large to publish."""
    out = []
    for p in paths:
        p = str(p)
        if p.startswith(("http://", "https://")):
            out.append((p, p))
        elif ":" in p and not os.path.exists(os.path.join(REPO, p)):
            rev, _, path = p.partition(":")
            out.append((p, f"{root}/blob/{rev}/{path}" if root else None))
        elif (p.startswith("research/") and p.endswith(".md")
              and ID_RE.match(os.path.basename(p)[:-3])):
            # Canonical research files already have a richer node page.  The
            # old site rendered each one a second time as a generic source
            # page, doubling a large graph's page count and markdown work.
            out.append((p, os.path.basename(p)[:-3] + ".html"))
        elif _probe_file(p):
            out.append((p, file_page_name(p)))
        else:
            out.append((p, f"{root}/blob/{ref}/{p}" if root else None))
    return out


FILE_PAGE_CAP = 5000
GITHUB_MARK = (
    '<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true" '
    'fill="currentColor"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 '
    '5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49'
    '-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 '
    '1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2'
    '-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 '
    '.67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 '
    '2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07'
    '-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 '
    '.21.15.46.55.38A8.012 8.012 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/></svg>')


def source_link(web, ref, path):
    """`View source` pointing at wherever the repository is hosted."""
    if not web:
        return ""
    host = re.sub(r"^https?://", "", web).split("/")[0]
    mark = GITHUB_MARK if host == "github.com" else ""
    name = "GitHub" if host == "github.com" else host
    return (f'<a class="srclink" href="{web}/blob/{ref}/{path}" target="_blank" '
            f'rel="noopener">{mark}<span>View source on {name}</span></a>')


# ---- building only what changed --------------------------------------------
#
# A page is a function of its text, of which words in that text are node ids,
# of which files it mentions exist, of the heading above it (title, statuses,
# relations, artifacts), and of this program.  The build records exactly those
# inputs per page in .cairn/cache/site.json and renders a page only when one
# of them differs, or when the file on disk is not the one that was written.
# The record holds digests, never HTML: the site itself is the HTML cache.
#
# Rendering is split into jobs that share nothing and report everything they
# depended on, so whether they run here or in worker processes, and in which
# order they finish, cannot reach the output.

SITE_STATE_FORMAT = 1
# fields of one page's record
P_HEAD, P_TEXT, P_SIZE, P_SIG, P_WORDS, P_FILES, P_ABSENT = range(7)
I_CURRENT = 6     # in a render job's item: the page needs no writing

# Words the renderer itself can put into a page: a page's record names the
# others it generated, and an id equal to one of THESE re-renders everything.
_MARKUP_WORDS = frozenset()


def _markup_words():
    global _MARKUP_WORDS
    if not _MARKUP_WORDS:
        _MARKUP_WORDS = frozenset(_ID_TOKEN.findall(" ".join([
            *TEX_UNICODE.values(), *GREEK_WORDS.values(), *OP_WORDS.values(),
            *(t for _, t in ASCII_OPS),
            r"\mathrm \text \bar amp lt gt quot x27 h1 h2 h3 h4 h5 ul li em pre "
            "code strong span div class tex texd data-src mathblock href html "
            "fileref target blank rel noopener"])))
    return _MARKUP_WORDS


def _site_digest(data):
    import hashlib
    if isinstance(data, str):
        data = data.encode("utf-8", "surrogatepass")
    return hashlib.blake2b(data, digest_size=12).hexdigest()


def _file_sig(st):
    return [st.st_mtime_ns, st.st_size, st.st_ino]


def _site_publish(path, text):
    """Put `text` at `path` and return the file's identity.

    A reader or a second build sees the old file or the new one, never part
    of one; and a file that already says this is left alone, so its timestamp
    keeps meaning "last changed" to whatever syncs or serves the site.  The
    identity is taken before the rename: afterwards the path may already
    belong to somebody else's build."""
    data = text.encode("utf-8")
    try:
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            if st.st_size == len(data) and f.read() == data:
                return _file_sig(st)
    except OSError:
        pass
    tmp = os.path.join(os.path.dirname(path), f".{os.urandom(8).hex()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        sig = _file_sig(os.stat(tmp))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return sig


def _published_text(path, size, sig):
    """The rendered text at the end of a page this site already holds."""
    try:
        with open(path, "rb") as f:
            if _file_sig(os.fstat(f.fileno())) != sig:
                return None
            f.seek(-size - len(PAGE_END), os.SEEK_END)
            return f.read(size).decode("utf-8")
    except (OSError, ValueError):
        return None


_TEX_CACHE = {}


def _render_text(text, ids):
    """(html, words): a rendered body, and the id-shaped words in the HTML
    that are neither in the text nor in _markup_words() -- `n - 1` typesets as
    `n-1`, and a node of that name would be linked there."""
    if len(_TEX_CACHE) > 200_000:
        _TEX_CACHE.clear()
    out = md_to_html(text, ids, _TEX_CACHE)
    words = set(_ID_TOKEN.findall(out))
    known = words & ids
    if known:
        out = _autolink_known(out, known)
    words -= _markup_words()
    words.difference_update(_ID_TOKEN.findall(text))
    return out, " ".join(sorted(words))


def _render_source(text):
    return '<pre class="src">' + "\n".join(
        f'<span class="ln" id="L{k}">{k}</span>'
        + linkify_prose(html.escape(ln, quote=False))
        for k, ln in enumerate(text.split("\n"), 1)) + "</pre>"


def _render_site_job(job, ids):
    """Bring one job's pages, and the data shards made of them, up to date.

    An item is [file, title, head, text, verbatim, (size, sig) of a page that
    already ends in this text's HTML or None, whether that page is itself
    current, JSON before the HTML in the shard, JSON after it].  Returns, per
    item, None for a page left alone or [size, sig, dependencies or None if
    they were not derived again], and each shard's identity.  job["shards"]
    lists [n, file, digest of its inputs]: the items since the last one, up to
    the n-th, make up `file`."""
    rows, shards, shard = [], [], []
    ends = {end: name for end, name, _ in job["shards"]}
    for name, title, head, text, verbatim, have, current, before, after in job["items"]:
        path, deps = os.path.join(SITE_DIR, name), None
        body = _published_text(path, *have) if have else None
        if body is None:
            current = False
            FILE_PROBES.clear()
            if verbatim:
                body, words = _render_source(text), None
            else:
                body, words = _render_text(text, ids)
            probed = sorted(FILE_PROBES.items())
            deps = [words, [p for p, has in probed if has],
                    [p for p, has in probed if not has]]
        if before is not None:
            shard.append(before + json.dumps(body) + after)
        rows.append(None if current else [
            len(body.encode("utf-8")),
            _site_publish(path, page(title, head + body)), deps])
        if len(rows) in ends:
            shards.append(_site_publish(os.path.join(SITE_DIR, ends[len(rows)]),
                                   "{" + ",".join(shard) + "}"))
            shard = []
    return {"rows": rows, "shards": shards}


# The worker is this file, run as source from wherever it is and whatever it
# is called.  Not multiprocessing: that differs by platform and Python version
# (fork, spawn, forkserver), re-imports the main program, and needs semaphores
# that sandboxes withhold.
_WORKER_BOOT = """import sys
with open(sys.argv[1], "rb") as f: code = compile(f.read(), sys.argv[1], "exec")
module = {"__name__": "cairn_site_worker", "__file__": sys.argv[1]}
exec(code, module)
module["_site_worker"]()"""


def _site_worker():
    """Render jobs from stdin until it closes; one JSON line in, one out."""
    global REPO, SITE_DIR
    config = json.loads(sys.stdin.buffer.readline())
    REPO, SITE_DIR = config["repo"], config["site"]
    ids = set(config["ids"].split())
    for line in sys.stdin.buffer:
        out = json.dumps(_render_site_job(json.loads(line), ids))
        sys.stdout.buffer.write(out.encode("ascii") + b"\n")
        sys.stdout.buffer.flush()


def site_workers(size):
    """How many processes should render `size` characters of text.

    $CAIRN_JOBS decides if set (1: render in this process).  Otherwise a
    share of the cores that are idle right now: the machine usually belongs
    to a crowd of agents, and a site build is never the urgent thing on it."""
    try:
        return max(1, int(os.environ["CAIRN_JOBS"]))
    except (KeyError, ValueError):
        pass
    try:
        cores = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cores = os.cpu_count() or 1
    try:
        idle = cores - os.getloadavg()[0]
    except (AttributeError, OSError):
        idle = cores
    # a worker costs a fifth of a second to start and renders megabytes in one
    return int(min(6, max(2, idle / 2), cores, 1 + size // 3_000_000))


class _SiteRenderer:
    """Runs render jobs, in worker processes when there is enough to do.

    Workers only ever make it faster: a job whose worker cannot start, dies
    or answers nonsense is done here instead, so a real rendering error is
    raised by the caller's process as it always was."""

    def __init__(self, ids):
        self.ids = ids
        self.workers = []

    def start(self, count):
        program = globals().get("__file__")
        if count < 2 or self.workers or not program or not sys.executable:
            return
        config = json.dumps({"repo": os.path.abspath(REPO),
                             "site": os.path.abspath(SITE_DIR),
                             "ids": " ".join(self.ids)}).encode("ascii") + b"\n"
        try:
            for _ in range(count):
                self.workers.append(subprocess.Popen(
                    [sys.executable, "-I", "-S", "-c", _WORKER_BOOT,
                     os.path.abspath(program)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL))
        except OSError:
            pass
        for worker in list(self.workers):
            self._send(worker, config)

    def _send(self, worker, line):
        try:
            worker.stdin.write(line)
            worker.stdin.flush()
            return True
        except OSError:
            self._drop(worker)
            return False

    def _drop(self, worker):
        self.workers.remove(worker)
        worker.kill()
        for pipe in (worker.stdin, worker.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        worker.wait()

    def close(self):
        for worker in list(self.workers):
            self._drop(worker)

    def run(self, jobs):
        """Yield (job, result) for every job, in whatever order they finish.
        `jobs` is drawn from only as there is somebody free to take one."""
        import selectors
        jobs = iter(jobs)
        with selectors.DefaultSelector() as busy:
            def feed(worker):
                for job in jobs:
                    if self._send(worker, json.dumps(job).encode("ascii") + b"\n"):
                        busy.register(worker.stdout, selectors.EVENT_READ,
                                      (worker, job))
                        return None
                    return job   # its worker is gone, the job is still to do
                return None

            orphans = [feed(worker) for worker in list(self.workers)]
            while busy.get_map():
                for key, _ in busy.select():
                    worker, job = key.data
                    busy.unregister(key.fileobj)
                    try:
                        result = json.loads(worker.stdout.readline())
                        if (len(result["rows"]) != len(job["items"]) or
                                len(result["shards"]) != len(job["shards"])):
                            raise ValueError("not an answer to this job")
                    except (OSError, ValueError, TypeError, LookupError):
                        self._drop(worker)
                        orphans.append(job)
                        continue
                    orphans.append(feed(worker))
                    yield job, result
        for job in filter(None, orphans):
            yield job, _render_site_job(job, self.ids)
        for job in jobs:
            yield job, _render_site_job(job, self.ids)


def _generator_id():
    """Digest of everything that shapes a page without being in the graph."""
    try:
        with open(__file__, "rb") as f:
            program = _site_digest(f.read())
    except (OSError, NameError):
        program = __version__
    return _site_digest(repr((SITE_STATE_FORMAT, sys.version, program,
                              sorted(math_extras()))))


def _site_state_path():
    return os.path.join(CACHE_DIR, "site.json")


def _read_site_state(generator):
    """What the last build recorded; empty if that is unusable for any reason.
    The first line is a digest of the rest, so damage reads as absence."""
    try:
        with open(_site_state_path(), encoding="utf-8") as f:
            digest, text = f.readline().strip(), f.read()
        if digest == _site_digest(text):
            state = json.loads(text)
            if state["generator"] == generator:
                return state
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"generator": generator, "ids": "", "pages": {}, "shards": {}}


def _write_site_state(state):
    text = json.dumps(state, separators=(",", ":"))
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        _site_publish(_site_state_path(), _site_digest(text) + "\n" + text)
    except OSError:
        pass   # only the next build's speed depends on it


class _SiteBuild:
    """One run of the generator: decides what is stale, has it rendered, and
    collects the record the next run will compare against."""

    def __init__(self, ids):
        _REPO_HAS.clear()
        FILE_PROBES.clear()
        self.ids = ids
        self.old = _read_site_state(_generator_id())
        self.new = {"generator": self.old["generator"],
                    "ids": " ".join(ids), "pages": {}, "shards": {}}
        self.moved = ids ^ set(self.old["ids"].split())
        if self.moved & _markup_words():
            self.old["pages"] = {}
        self.files = {}       # site-relative name -> identity, as found
        for sub_dir in ("", "data/"):
            with os.scandir(os.path.join(SITE_DIR, sub_dir)) as scan:
                for entry in scan:
                    try:
                        st = entry.stat()
                        if (entry.name.startswith(".") and entry.name.endswith(".tmp")
                                and st.st_mtime < time.time() - 3600):
                            os.unlink(entry.path)   # a killed build's
                        else:
                            self.files[sub_dir + entry.name] = _file_sig(st)
                    except OSError:
                        pass   # another build is at work here too
        self.renderer = _SiteRenderer(ids)

    def _text_current(self, row, text, digest):
        """Would this text render to the HTML it rendered to last time?"""
        if row[P_TEXT] != digest:
            return False
        if (not all(map(_file_there, row[P_FILES]))
                or any(map(_file_there, row[P_ABSENT]))):
            return False
        moved = self.moved
        if not moved or row[P_WORDS] is None:
            return True
        if not moved.isdisjoint(row[P_WORDS].split()):
            return False
        # a word of the text can only be an id that occurs in the text
        if len(moved) <= 40:
            return not any(nid in text for nid in moved)
        return moved.isdisjoint(_ID_TOKEN.findall(text))

    def item(self, name, title, head, text, verbatim=False,
             before=None, after=None):
        """(job item, its digests, the work it is, in characters to render)"""
        digests = [_site_digest(title + "\0" + head), _site_digest(text)]
        row = self.old["pages"].get(name)
        have, current = None, False
        if row and self._text_current(row, text, digests[1]):
            on_disk = self.files.get(name)
            if on_disk == row[P_SIG]:
                have = [row[P_SIZE], row[P_SIG]]
                current = row[P_HEAD] == digests[0]
        return ([name, title, head, text, verbatim, have, current, before, after],
                digests, len(text) // 3 if have else len(text))

    def shard_current(self, name, digest):
        """Is this data file already the one these inputs make?  Then keep it."""
        old = self.old["shards"].get(name)
        if not old or old != [digest, self.files.get(name)]:
            return False
        self.new["shards"][name] = old
        return True

    def sweep(self):
        """Remove data files of an earlier layout or a larger graph."""
        for name in self.files:
            if (name.startswith(("data/details-", "data/search"))
                    and name.endswith(".json") and name not in self.new["shards"]):
                try:
                    os.unlink(os.path.join(SITE_DIR, name))
                except OSError:
                    pass

    def keep(self, name):
        row = self.new["pages"][name] = self.old["pages"][name]
        return row

    def render(self, jobs):
        """Run the jobs, yielding the record of every page as it is current
        again."""
        for job, result in self.renderer.run(jobs):
            for (_, name, digest), sig in zip(job["shards"], result["shards"]):
                self.new["shards"][name] = [digest, sig]
            for item, digests, row in zip(job["items"], job["digests"],
                                          result["rows"]):
                name = item[0]
                if row is None:
                    yield self.keep(name)
                    continue
                size, sig, deps = row
                if deps is None:
                    deps = self.old["pages"][name][P_WORDS:]
                self.new["pages"][name] = [*digests, size, sig, *deps]
                yield self.new["pages"][name]


def write_file_pages(build, web, ref, referenced):
    """Render every referenced repository file as a page on this site.

    Markdown is rendered, so a note reached from a claim gets the same typeset
    mathematics as the claim did; everything else is shown verbatim with a
    line anchor per line, so a `file.ext:123` mention can land on the line."""
    written, seen = 0, set()
    referenced = set(referenced)

    def stale_pages(todo, names, late):
        """Jobs for this round's pages that need work; the rest are kept."""
        nonlocal written
        items, digests, size = [], [], 0
        for path in todo:
            seen.add(path)
            if written >= FILE_PAGE_CAP:
                continue
            try:
                with open(os.path.join(REPO, path), encoding="utf-8",
                          errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            written += 1
            head = (f"<h1><span class='node'>file</span>{html.escape(path)}</h1>"
                    f"<p class='muted'>{source_link(web, ref, path)}</p>")
            verbatim = not path.lower().endswith(".md")
            if not verbatim and text.startswith("---"):
                text = text.split("---", 2)[-1]
            name = file_page_name(path)
            item, digest, cost = build.item(name, path, head, text, verbatim)
            if name in names:   # two paths, one page: the later path has it
                late.append((item, digest))
                continue
            names.add(name)
            if item[I_CURRENT]:
                referenced.update(build.keep(name)[P_FILES])
                continue
            items.append(item)
            digests.append(digest)
            size += cost
            if size > 400_000 or len(items) >= 100:
                yield {"items": items, "digests": digests, "shards": []}
                items, digests, size = [], [], 0
        if items:
            yield {"items": items, "digests": digests, "shards": []}

    while True:
        todo = sorted(referenced - seen)
        if not todo:
            break
        late = []
        unseen = [os.path.join(REPO, path) for path in todo
                  if file_page_name(path) not in build.old["pages"]]
        build.renderer.start(site_workers(
            sum(os.path.getsize(path) for path in unseen if os.path.isfile(path))))
        for row in build.render(stale_pages(todo, set(), late)):
            referenced.update(row[P_FILES])
        if late:
            for row in build.render([{"items": [item for item, _ in late],
                                      "digests": [digest for _, digest in late],
                                      "shards": []}]):
                referenced.update(row[P_FILES])
    dropped = len(referenced) - written
    if dropped > 0:
        print(f"note: {dropped} referenced file(s) not published "
              f"(cap {FILE_PAGE_CAP} or unreadable); those links fall back "
              f"to the source host")
    return written


def data_shards(count):
    """(statement shards, search shards) for a graph of this many nodes.

    An id's shard is its CRC-32 modulo the count, not its first letter: ids
    share prefixes, and one letter's shard was tens of megabytes to open one
    panel.  Powers of two, so a shard holds 16-32 statements at any size and
    the files move only when the graph doubles."""
    shards = 1
    while shards * 32 < count:
        shards *= 2
    return shards, max(1, shards // 16)


def _shard_of(nid, count):
    import zlib
    return zlib.crc32(nid.encode("utf-8")) % count


def _node_heads(graph, locks, web, ref):
    """(id, page heading, artifacts) for every node: all of a node's page
    above its rendered statement."""
    links = {}

    def related(nid):
        link = links.get(nid)
        if link is None:
            link = links[nid] = node_link(graph, nid)
        return link

    def rel(title_, ids):
        ids = [i for i in ids if i in graph.nodes]
        if ids:
            B.append(f"<h2>{title_}</h2><ul class='rel'>")
            B.extend(f"<li>{related(i)}</li>" for i in ids)
            B.append("</ul>")

    for nid, n in graph.nodes.items():
        goalmark = (f'<span class="badge" style="background:{GOAL_COLOR}">GOAL</span> '
                    if n.meta.get("goal") else "")
        src = html.escape(n.relpath)
        if web:
            srclink = (f"<a href='{web}/blob/{ref}/{src}' target='_blank' "
                       f"rel='noopener'>{src}</a>")
        else:
            srclink = src
        B = [f"<h1><span class='node'>{nid}</span> {html.escape(n.title)}</h1>",
             f"<p>{goalmark}{badge(n.status)} <span class='muted'>{n.kind} · "
             f"<span class='art'>{srclink}</span></span></p>"]
        if n.status_reasons:
            B.append("<p class='muted'>" + html.escape("; ".join(n.status_reasons)) + "</p>")
        lock = locks.get(nid)
        if lock:
            B.append(f"<p>🔒 claimed ({fmt_remaining(lock)})</p>")
        if n.kind == "claim":
            rel("Routes into this claim", graph.routes_into.get(nid, []))
            rel("Needed by routes", graph.required_by.get(nid, []))
            rel("Invalidates", n.get_list("invalidates"))
            rel("Proved false by", n.get_list("refuted_by"))
            df = n.meta.get("distinct_from") or {}
            if df:
                B.append("<h2>Distinct from</h2><ul class='rel'>")
                for k, why in df.items():
                    B.append(f"<li>{related(k)}<br>"
                             f"<span class='muted'>{html.escape(str(why))}</span></li>")
                B.append("</ul>")
        else:
            rel("Target", [graph.route_target[nid]])
            rel("Requires", n.get_list("requires"))
            rel("Invalidated by", graph.invalidated_by.get(nid, []))
        arts = artifact_links(n.get_list("artifacts"), web, ref)
        if arts:
            B.append("<h2>Artifacts</h2><ul class='rel'>")
            for label, href in arts:
                lab = html.escape(label)
                B.append(f"<li class='art'><a href='{html.escape(href)}' "
                         f"target='_blank' rel='noopener'>{lab}</a></li>"
                         if href else f"<li class='art'>{lab}</li>")
            B.append("</ul>")
        B.append("<h2>Statement</h2>\n" if n.body
                 else "<h2>Statement</h2>\n<p class='muted'>(no body)</p>")
        yield nid, "\n".join(B), arts


def write_node_pages(build, graph, locks, web, ref):
    """Write every node's page and the data shards the graph page fetches
    statements from.  Returns the repository files those pages link to."""
    FILE_PROBES.clear()
    details, texts = data_shards(len(graph.nodes))
    items, sizes, inputs, reachable = {}, {}, {}, set()
    dumps = json.JSONEncoder(separators=(",", ":")).encode
    for nid, head, arts in _node_heads(graph, locks, web, ref):
        n = graph.nodes[nid]
        if n.kind == "claim":
            before, after = f'{dumps(nid)}:{{"html":', f',"arts":{dumps(arts)}}}'
        elif graph.route_target[nid] in graph.claims:
            before, after = (f'{dumps(nid)}:{{"reasons":{dumps(list(n.status_reasons))},'
                             f'"arts":{dumps(arts)},"html":', "}")
        else:
            before = after = None   # nothing on the graph page opens it
        item, digests, sizes[nid] = build.item(
            f"{nid}.html", nid, head, n.body, False, before, after)
        items[nid] = item, digests
        if before is not None:
            reachable.add(nid)
            inputs[nid] = f"{before}{digests[P_TEXT]}{after}"
    referenced = {path for path, has in FILE_PROBES.items() if has}
    shards, corpus = {}, {}
    for nid in (*graph.claims, *graph.routes):
        key = _shard_of(nid, details) if nid in reachable else None
        shards.setdefault(key, []).append(nid)
        if key is not None:
            corpus.setdefault(key % texts, []).append(nid)
    _write_search_shards(build, graph, corpus,
                         {nid: items[nid][1][P_TEXT] for nid in items})
    jobs, job, size = [], None, 0
    for key in sorted(shards, key=lambda k: -1 if k is None else k):
        members = shards[key]
        name = None if key is None else f"data/details-{key}.json"
        digest = name and _site_digest("\n".join(inputs[nid] for nid in members))
        if all(items[nid][0][I_CURRENT] for nid in members) and (
                not name or build.shard_current(name, digest)):
            for nid in members:
                referenced.update(build.keep(f"{nid}.html")[P_FILES])
            continue
        # jobs of a few tenths of a second: long enough to be worth handing
        # over, short enough that no worker is left with a big one at the end
        if job is None or size > 200_000:
            job, size = {"items": [], "digests": [], "shards": []}, 0
            jobs.append(job)
        for nid in members:
            job["items"].append(items[nid][0])
            job["digests"].append(items[nid][1])
            size += sizes[nid]
        if name:
            job["shards"].append([len(job["items"]), name, digest])
    build.renderer.start(site_workers(sum(sizes[item[1]] for job in jobs
                                          for item in job["items"])))
    for row in build.render(jobs):
        referenced.update(row[P_FILES])
    return referenced


def _write_search_shards(build, graph, corpus, digests):
    """The statements as the palette searches them: {id: text} per shard."""
    for key, members in corpus.items():
        name = f"data/search-{key}.json"
        digest = _site_digest(" ".join(f"{nid} {digests[nid]}" for nid in members))
        if build.shard_current(name, digest):
            continue
        build.new["shards"][name] = [digest, _site_publish(
            os.path.join(SITE_DIR, name), json.dumps(
                {nid: " ".join(graph.nodes[nid].body.split()) for nid in members},
                separators=(",", ":")))]


def generate_site(graph, locks):
    os.makedirs(os.path.join(SITE_DIR, "data"), exist_ok=True)
    web, ref = _web_root(), _web_ref()
    prefetch = globals().get("prefetch_bodies")
    if prefetch:
        prefetch(graph.nodes)
    build = _SiteBuild(set(graph.nodes))
    try:
        _write_index(build, graph, locks)
        referenced = write_node_pages(build, graph, locks, web, ref)
        write_file_pages(build, web, ref, referenced)
        for name, path in math_extras().items():
            with open(path, encoding="utf-8") as f:
                _site_publish(os.path.join(SITE_DIR, name), f.read())
        build.sweep()
    finally:
        build.renderer.close()
    if build.new != build.old:
        _write_site_state(build.new)
    return SITE_DIR


def _write_index(build, graph, locks):
    """index.html, the graph at full viewport, and nodes.html, the listing."""
    depths = goal_depths(graph)
    details, texts = data_shards(len(graph.nodes))
    data = {"claims": [], "routes": [], "affinity": [], "shards": details,
            "texts": texts, "maxDepth": max(depths.values(), default=0)}
    display_frontier = set(actionable_frontier(graph))
    number = {}     # claims refer to each other by position: ids are long

    def told(record, **optional):
        """The record with those optional fields that say something; the
        page's unpack() supplies the rest."""
        record.update((k, v) for k, v in optional.items() if v)
        return record

    for cid, c in graph.claims.items():
        number[cid] = len(number)
        data["claims"].append(told(
            {"id": cid, "status": c.status, "title": c.title,
             "depth": depths.get(cid)},
            root=bool(c.meta.get("root")), goal=bool(c.meta.get("goal")),
            impact=graph.claim_impact.get(cid, 0),
            frontier=cid in display_frontier,
            lock=fmt_remaining(locks[cid]) if cid in locks else None,
            via=graph.provenance.get(cid),
            refuted_by=graph.refuted_by.get(cid, []),
            refuters=c.get_list("refuted_by"),
            kills=[r for r in c.get_list("invalidates") if r in graph.routes]))
    touched = recent_touch_stamps(graph)
    for rid, r in graph.routes.items():
        tgt = graph.route_target[rid]
        if tgt not in graph.claims:
            continue
        # every route is panel-renderable by id, whether it draws as an edge,
        # a junction or a stub
        data["routes"].append(told(
            {"id": rid, "title": r.title, "target": number[tgt],
             "requires": [number[q] for q in r.get_list("requires") if q in number],
             "status": r.status},
            killers=graph.invalidated_by.get(rid, []), touched=touched.get(rid),
            blocked=[number[q] for q in getattr(r, "blocked_on", None) or []
                     if q in number]))
    # semantic affinity: TF-IDF cosine over statements -> invisible
    # attraction links, so conceptually close claims sit close on screen
    titles = _site_digest(json.dumps([(cid, c.title) for cid, c in graph.claims.items()]))
    affinity = build.old.get("affinity")
    if not affinity or affinity[0] != titles:
        affinity = [titles, semantic_affinity(
            semantic_vectors(graph.claims, titles_only=True), threshold=0.45)]
    build.new["affinity"] = affinity
    data["affinity"] = affinity[1]
    est = sum(1 for c in graph.claims.values() if c.status == "ESTABLISHED")
    ref = sum(1 for c in graph.claims.values() if c.status == "REFUTED")
    stats = (f"{len(graph.claims)} claims · {est} established · {ref} refuted · "
             f"{len(graph.routes)} routes · {len(display_frontier)} frontier holes")
    idx = (INDEX_TMPL.replace("__KATEX__", math_head())
                     .replace("__PALETTE__", PALETTE)
                     .replace("__SANS__", SANS).replace("__MONO__", MONO)
                     .replace("__SEARCH_JS__", SEARCH_JS)
                     .replace("__DATA__", json.dumps(
                         data, separators=(",", ":")).replace("<", "\\u003c"))
                     .replace("__STATS__", html.escape(stats))
                     .replace("__TITLE__", html.escape(SITE_TITLE)))
    # a node may be called `index` or `nodes`, and then the page is the node's
    if "index" not in graph.nodes:
        _site_publish(os.path.join(SITE_DIR, "index.html"), idx)
    # secondary: plain listing
    B = ["<h1>All nodes</h1>",
         "<table><tr><th>id</th><th>kind</th><th>status</th><th>title</th></tr>"]
    for nid, n in sorted(graph.nodes.items()):
        B.append(f"<tr><td class='art'><a href='{nid}.html'>{nid}</a></td>"
                 f"<td>{n.kind}</td><td>{badge(n.status)}</td>"
                 f"<td><a href='{nid}.html'>{html.escape(n.title)}</a></td></tr>")
    B.append("</table>")
    if "nodes" not in graph.nodes:
        _site_publish(os.path.join(SITE_DIR, "nodes.html"),
                 page(f"{SITE_TITLE} — all nodes", "\n".join(B)))


# ---------------------------------------------------------------------------
# git helpers (for check/preview --changed)
# ---------------------------------------------------------------------------

_GIT = None


def _git_program():
    """git by full path, which with close_fds=False lets Python start it by
    posix_spawn instead of forking a process that may hold a whole graph."""
    global _GIT
    if _GIT is None:
        _GIT = next((path for path in (os.path.join(d, "git")
                                       for d in os.get_exec_path())
                     if os.path.isfile(path) and os.access(path, os.X_OK)), "git")
    return _GIT


def _git_env():
    # Every git call here only reads. `status` would also take index.lock to
    # save a refreshed index, and make some other agent's commit fail.
    return dict(os.environ, GIT_OPTIONAL_LOCKS="0")


def _git(*argv):
    command = [_git_program(), "-C", REPO] + list(argv)
    try:
        return subprocess.run(command, capture_output=True, text=True,
                              close_fds=False, env=_git_env())
    except OSError as e:          # no git on this machine
        return subprocess.CompletedProcess(command, 127, "", str(e))


class GitStatus:
    """One `git status` of research/: which nodes differ from HEAD, and which
    commit HEAD was. It runs beside whatever its caller does until the result
    is first asked for."""

    def __init__(self):
        self.began = time.time_ns()
        # A rename is one id gone and another new, so ask for it in that form.
        self._proc = self._start("--porcelain=v2", "--branch", "--no-ahead-behind",
                                 "--no-renames")
        self._read = False

    @staticmethod
    def _start(*flags):
        try:
            return subprocess.Popen(
                [_git_program(), "-C", REPO, "status", *flags, "-z",
                 "--untracked-files=all", "--", "research"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                close_fds=False, env=_git_env())
        except OSError:
            return None

    def _collect(self):
        if self._read:
            return
        self._read = True
        self._head = self._changed = None    # commit; ids. None: no git here
        self._before = {}    # id -> where git keeps the file HEAD has of it
        proc, self._proc = self._proc, None
        out = proc.communicate()[0] if proc else b""
        if proc and proc.returncode == 129:       # git older than 2.18
            proc = self._start("--porcelain")
            out = b"\0".join(_status_as_v2(proc.communicate()[0].split(b"\0")))
        if proc is None or proc.returncode != 0:
            return
        self._changed = set()
        for record in out.split(b"\0"):
            kind = record[:2]
            if kind == b"# ":
                if record.startswith(b"# branch.oid ") and b"(" not in record:
                    self._head = record[13:].decode()
            elif kind == b"? ":
                self._note(record[2:])
            elif kind == b"1 ":
                parts = record.split(b" ", 8)
                self._note(parts[8], parts[6].decode())
            elif kind == b"u ":
                self._note(record.split(b" ", 10)[10], "")

    def _note(self, path, blob=None):
        nid = _node_file(path)
        if nid is None:
            return
        self._changed.add(nid)
        if blob == "":           # HEAD has a version, but this is not its name
            blob = f"{self._head or 'HEAD'}:research/{nid}.md"
        if blob and blob.strip("0"):
            self._before[nid] = blob

    def __getattr__(self, name):
        if name not in ("head", "changed", "before"):
            raise AttributeError(name)
        self._collect()
        return getattr(self, "_" + name)


def _node_file(path):
    """The id a file in the repository would define, None if it is no node."""
    path = os.fsdecode(path)
    name = path[9:]
    if (path.startswith("research/") and name.endswith(".md")
            and "/" not in name and name not in NON_NODE_FILES):
        return name[:-3]
    return None


def _status_as_v2(records):
    """`status --porcelain -z` in the shape of v2, for as much as we read."""
    records = iter(records)
    for record in records:
        code, path = record[:2], record[3:]
        if code == b"??":
            yield b"? " + path
        elif record:
            yield b"u " + b"- " * 9 + path
            if b"R" in code or b"C" in code:
                source = next(records)
                if b"R" in code:
                    yield b"u " + b"- " * 9 + source


def _log_groups(window, *revisions):
    """[[commit time, [paths]], ...] newest first for the latest `window`
    commits that touched research/, or None when git has no answer."""
    r = _git("log", "-n", str(window), "--format=%x01%cI",
             "--name-only", *revisions, "--", "research")
    if r.returncode != 0:
        return None
    groups = []
    for line in r.stdout.splitlines():
        if line.startswith("\x01"):
            groups.append([line[1:], []])
        elif line and groups:
            groups[-1][1].append(line)
    return groups


def _shallow_mark():
    """Changes when `git fetch` deepens the history behind an unchanged HEAD.
    None when this checkout's git directory is not where we can see it."""
    if os.environ.get("GIT_DIR") or os.environ.get("GIT_COMMON_DIR"):
        return None
    top = REPO
    while not os.path.lexists(os.path.join(top, ".git")):
        if os.path.dirname(top) == top:
            return None
        top = os.path.dirname(top)
    folder = os.path.join(top, ".git")
    try:
        if not os.path.isdir(folder):         # a linked worktree or submodule
            with open(folder, encoding="utf-8") as f:
                folder = os.path.join(top, f.read().partition("gitdir: ")[2].strip())
        try:
            with open(os.path.join(folder, "commondir"), encoding="utf-8") as f:
                folder = os.path.join(folder, f.read().strip())
        except FileNotFoundError:
            pass
        try:
            st = os.stat(os.path.join(folder, "shallow"))
        except FileNotFoundError:
            return [] if os.path.isdir(folder) else None
        return [st.st_mtime_ns, st.st_size, st.st_ino]
    except (OSError, ValueError):
        return None


def _history(head, window):
    """_log_groups() of commit `head`, remembered for the next command.

    The log compares two complete listings of research/ per commit, seconds of
    work once that folder holds tens of thousands of files. It only changes
    with HEAD, and a HEAD that merely moved forward in a straight line needs
    just the new commits put in front of the old."""
    path = os.path.join(CACHE_DIR, "history.json")
    mark, old, groups = _shallow_mark(), None, None
    if mark is not None:
        try:
            with open(path, encoding="utf-8") as f:
                key, old, groups = json.load(f)
            if key != [1, window, mark]:
                old = groups = None
        except (OSError, ValueError, TypeError):
            old = groups = None
    if old == head:
        return groups
    if groups is not None:
        chain = _git("rev-list", "--parents", "-n", str(window + 1), f"{old}..{head}")
        links = [line.split() for line in chain.stdout.splitlines()]
        after = [link[1:] for link in links]
        if (chain.returncode == 0 and 0 < len(links) <= window
                and after == [[link[0]] for link in links[1:]] + [[old]]):
            new = _log_groups(window, f"{old}..{head}")
            groups = None if new is None else (new + groups)[:window]
        else:
            groups = None
    if groups is None:
        groups = _log_groups(window, head)
    if groups is not None and mark is not None:
        tmp = None
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix="history-", suffix=".tmp", dir=CACHE_DIR)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps([[1, window, mark], head, groups],
                                   separators=(",", ":")))
            os.replace(tmp, path)
        except OSError:              # a read-only checkout still gets its answer
            if tmp is not None and os.path.exists(tmp):
                os.unlink(tmp)
    return groups


def _touched_paths(graph, window):
    """(ids with uncommitted changes, {path: stamp} or None outside git)."""
    status = getattr(graph, "git_status", None) or GitStatus()
    groups = (_history(status.head, window)
              if status.head and status.changed is not None else None)
    if groups is None:
        return status.changed or set(), None
    hist = {}
    for stamp, paths in groups:
        for path in paths:
            hist.setdefault(path, stamp)
    return status.changed, hist


def recent_touch_stamps(graph, window=300):
    """Node id -> comparable history timestamp for recently touched nodes.

    The bounded history window makes this cheap on a large repository. Nodes
    older than the window intentionally have no stamp and sort behind recent
    work. Uncommitted nodes sort first. Filesystem mtimes are used only outside
    a git checkout, where there is no portable history to consult.
    """
    return _touch_stamps(graph, *_touched_paths(graph, window))


def _touch_stamps(graph, pending, hist):
    out = {}
    for n in graph.nodes.values():
        if n.id in pending:
            out[n.id] = "9999"
        elif hist is not None:
            if n.relpath in hist:
                out[n.id] = hist[n.relpath]
        else:
            try:
                out[n.id] = time.strftime("%Y-%m-%dT%H:%M:%S",
                                          time.localtime(os.path.getmtime(n.path)))
            except OSError:
                pass
    return out


def recently_touched(graph, limit=8):
    """(day, node) newest first — by when each node last changed in HISTORY,
    not on disk. FRONTIER.md is a committed file and mtime is not committed:
    a fresh clone stamps every path with the checkout time, so ordering this
    section by mtime made the generated file disagree with itself on every
    machine that regenerated it — a diff nobody wrote, in every checkout.
    An uncommitted edit is the most recent thing there is, so it sorts first.
    A node the log window does not reach is the opposite of that — older than
    every stamp we hold — and the two must not share a sentinel. Once a graph
    grows past the window most of it misses, and one sentinel for both cases
    ties nearly every node at "newest", where the tiebreak is the id: the
    section then prints the alphabetically-last nodes as the latest work, in
    every checkout, and nothing about it looks wrong.
    """
    import heapq
    today, nodes = time.strftime("%Y-%m-%d"), graph.nodes
    pending, hist = _touched_paths(graph, 300)
    some = next(iter(nodes.values()), None)
    if hist is None or some is None or some.relpath != f"research/{some.id}.md":
        by_stamp = {}
        for nid, stamp in _touch_stamps(graph, pending, hist).items():
            by_stamp.setdefault(stamp, []).append(nid)
    else:
        # `limit` nodes are wanted out of all of them, so look up the few
        # paths the history names rather than every node in the history
        by_stamp = {"9999": [nid for nid in pending if nid in nodes]}
        for path, stamp in hist.items():
            if path.endswith(".md"):
                nid = path[9:-3]
                if nid in nodes and nid not in pending:
                    by_stamp.setdefault(stamp, []).append(nid)
    newest = []
    for stamp in sorted(by_stamp, reverse=True):
        newest += [(today if stamp == "9999" else stamp[:10], nodes[nid]) for nid
                   in heapq.nlargest(limit - len(newest), by_stamp[stamp])]
        if len(newest) >= limit:
            break
    return newest


def changed_research_files():
    """Ids of research/*.md changed vs HEAD (staged, unstaged, untracked)."""
    return GitStatus().changed


# What Graph derives anything from. A claim whose other lines changed — title,
# body, artifacts — leaves every status in the graph as it was.
SOLVED_KEYS = ("kind", "target", "requires", "invalidates", "refuted_by",
               "root", "goal")


def _well_formed(route):
    """The rest of what decides whether a route may count as a proof."""
    title = route.meta.get("title")
    return (isinstance(title, str) and bool(title.strip()), route.meta.get("rg") == 2,
            ALLOWED_KEYS["route"].issuperset(route.meta),
            repr(route.meta.get("artifacts")))


def _same_relations(a, b):
    # repr, because 1 == True but only one of them marks a root
    return (b is not None and all(
        repr(a.meta.get(k)) == repr(b.meta.get(k)) for k in SOLVED_KEYS)
        and (a.kind != "route" or _well_formed(a) == _well_formed(b)))


def _unsolved(node):
    """A copy sharing the parse, for a second Graph to write its results on."""
    node.meta           # if that is yet to be read, once will do for both
    twin = Node.__new__(Node)
    twin.__dict__.update(node.__dict__)
    twin.status, twin.reachable = None, False
    twin.status_reasons, twin.blocked_on = [], []
    return twin


def _baseline(current, kept, fetched):
    """The graph of `current`'s nodes named in `kept` plus the nodes `fetched`
    from HEAD: `current` itself when the two are bound to solve alike, so only
    statuses and relations may be read from it, not titles or bodies."""
    if (len(kept) + len(fetched) == len(current.nodes)
            and all(_same_relations(node, current.nodes.get(nid))
                    for nid, node in fetched.items())):
        return current
    nodes = {nid: _unsolved(current.nodes[nid]) for nid in kept}
    nodes.update(fetched)
    # The order of the files, not of the ids ("a-b.md" < "a.md"): the first
    # route to establish a claim is the one that gets the credit.
    nodes = dict(sorted(nodes.items(), key=lambda item: item[0] + ".md"))
    # The solver sees a route's shape for itself; a missing artifact it has to
    # be told. Of the nodes kept, lint has already said so.
    absent, kept = _absent_artifacts(fetched, REPO), set(kept)
    errors = [e for node in fetched.values() for e in _artifact_errors(node, absent)]
    errors += [e for nid, whys in current.schema_invalid_routes.items() if nid in kept
               for e in current.compile_errors if e[1] == "artifact" and e[2] in whys]
    graph = Graph(nodes, errors, REPO)
    graph.compile_errors, graph.source_manifest = list(errors), None
    graph.cache_hit = False
    return graph


def _parse_blobs(objects):
    """{id: Node} for {id: object name}, of those that parse. Git just named
    these objects: one it cannot produce is an error, not a smaller graph."""
    nodes, missing = {}, set(objects)
    for nid, blob in _cat_file_batch(list(objects.values()), list(objects)):
        missing.discard(nid)
        text = blob.decode("utf-8")
        if "\r" in text:         # as open() reads the working tree
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        load_node_text(text, os.path.join(RESEARCH_DIR, nid + ".md"), nodes, [], REPO)
    if missing:
        raise RuntimeError("incomplete Cairn baseline: git cannot read HEAD's "
                           + ", ".join(sorted(missing)[:5]))
    return nodes


def _moved(current, status):
    """(ids whose file may be another version in `current` than it was when
    git looked, whether files may have come or gone in between). Somebody else
    may be editing the same checkout, and git runs beside the compile."""
    status.changed               # from here on git is done looking
    index = getattr(current, "_index", None)
    if index is None or index.scan is None:
        return set(current.nodes), True
    now, moved = _Scan(RESEARCH_DIR), set()
    if now.raw != index.scan.raw:
        rows = set(now.rows())
        moved = {row[0][:-3] for row in index.signatures() if row not in rows}
    dated, began = index.ints("mtime"), status.began
    if max(dated, default=0) > began - 2_000_000_000:
        moved.update(name[:-3] for name, mtime in zip(index.names, dated)
                     if mtime > began - _clock_tick(mtime))
    folder = os.stat(RESEARCH_DIR).st_mtime_ns
    return moved, bool(moved) or folder > began - _clock_tick(folder)


def head_graph(current=None, status=None):
    """The graph as of HEAD (empty if research/ is not committed yet), or
    `current` where it would solve alike: see _baseline."""
    if current is None:
        current, _ = compile_graph(use_cache=False)
    status = status or GitStatus()
    return _head_graph(current, status, _moved(current, status)[0])


def _head_graph(current, status, moved):
    tree = next(_cat_file_batch([f"{status.head}:research"], ["tree"], b"tree"),
                None) if status.head else None
    if tree is None and status.head and _git(
            "rev-parse", "-q", "--verify", f"{status.head}:research").returncode == 0:
        raise RuntimeError("incomplete Cairn baseline: git cannot read HEAD's research/")
    kept, wanted = [], {}
    if tree is not None:
        # raw tree: "<mode> <name>\0" and the object's name in binary
        width = len(status.head) // 2
        entry = re.compile(rb"(\d+) ([^\0]+)\0(.{%d})" % width, re.S)
        dirty = status.changed | moved
        for mode, name, blob in entry.findall(tree[1]):
            nid = _node_file(b"research/" + name)
            if nid is None or mode in (b"40000", b"160000"):
                continue
            # (what HEAD has of a link is its target's name, not the text)
            if nid in current.nodes and nid not in dirty and mode != b"120000":
                kept.append(nid)
            else:
                wanted[nid] = blob.hex()
    return _baseline(current, kept, _parse_blobs(wanted))


def _cat_file_batch(revs, paths, kind=b"blob"):
    """(path, bytes) for each rev, over a single git process. The batch
    protocol is `<sha> <type> <size>\\n<size bytes>\\n` per request, or a
    single line ending in `missing` when the object is not there."""
    if not revs:
        return
    try:
        proc = subprocess.run([_git_program(), "-C", REPO, "cat-file", "--batch"],
                              input="\n".join(revs).encode() + b"\n",
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              close_fds=False, env=_git_env())
    except OSError:
        return
    if proc.returncode != 0:
        raise RuntimeError(f"git cat-file failed in {REPO}")
    out, at = proc.stdout, 0
    for path in paths:
        nl = out.find(b"\n", at)
        if nl < 0:
            return
        header = out[at:nl].split()
        at = nl + 1
        if len(header) < 3 or not header[2].isdigit():      # "<rev> missing"
            continue
        size = int(header[2])
        if header[1] == kind:
            yield path, out[at:at + size]
        at += size + 1           # trailing newline git adds after each blob


def previous_graph(changed_ids, current=None, status=None):
    """The graph before the uncommitted changes: None when `changed_ids` is,
    for git is unavailable; `current` itself when there are none, or where it
    would solve alike (see _baseline). Otherwise head_graph(), short of having
    git list all of HEAD when the changes alone say what that was."""
    if changed_ids is None:
        return None
    if current is None:
        current, _ = compile_graph(use_cache=False)
    if not changed_ids:
        return current
    status = status or GitStatus()
    if status.changed is None:
        return None
    moved, unsure = _moved(current, status)
    if unsure or status.head is None:
        return _head_graph(current, status, moved)
    return _baseline(current, [nid for nid in current.nodes if nid not in status.changed],
                     _parse_blobs(dict(sorted(status.before.items()))))


def remaining_cost(graph, assume=frozenset()):
    """Open holes on the cheapest MAPPED plan for each claim.

    Established (or assumed) claims cost 0; an open claim with no live
    routes into it is itself one hole; a decomposed claim costs its best
    route's sum. None = no finite mapped plan (route-finding needed, not
    lemma-proving). This measures the mapped decomposition only — any
    claim can still be attacked directly, but that is not a plan the
    graph knows about."""
    # Cheapest first, as in Dijkstra: a plan costs at least as much as any
    # premise in it, so the cheapest claim not settled yet is final, and a
    # claim that only a cycle supports is never settled at all.
    from heapq import heappop, heappush
    done = graph.established | set(assume)
    cost = {c: 0 if c in done else None for c in graph.claims}
    planned, users, heap = set(), {}, []
    for tgt, rids in graph.routes_into.items():
        if tgt in done:
            continue
        for rid in rids:
            if rid in graph.invalidated:
                continue
            planned.add(tgt)
            open_reqs = [q for q in graph.route_requires[rid] if q not in done]
            plan = [len(open_reqs), 0, tgt]     # premises unsettled, cost so far
            for q in open_reqs:
                users.setdefault(q, []).append(plan)
            if not open_reqs:
                heap.append((0, tgt))
    heap += [(1, c) for c in users
             if c not in planned and c not in graph.refuted]
    heap.sort()
    for c in cost:
        if cost[c] is None and c not in planned and c not in graph.refuted:
            cost[c] = 1
    settled = set()
    while heap:
        price, c = heappop(heap)
        if c in settled:
            continue
        settled.add(c)
        cost[c] = price
        for plan in users.get(c, ()):
            plan[0] -= 1
            plan[1] += price
            if not plan[0]:
                heappush(heap, (plan[1], plan[2]))
    return cost


def kinetic_delta(old, new):
    """What the working tree changed in derived state, phrased forward:
    establishments, routes now one prerequisite from complete, fresh
    invalidations, and plan-cost movement at the goals and roots. This
    is the build-system moment — 'three targets just became buildable' —
    printed while the author's context is still loaded."""
    d = {"established": sorted(new.established - old.established),
         "refuted": sorted(new.refuted - old.refuted),
         "last_missing": [], "invalidated": [], "plan_cost": []}
    if old is new:
        return d
    for rid, r in sorted((rid, r) for rid, r in new.routes.items()
                         if r.status == "OPEN" and len(r.blocked_on) == 1):
        o = old.routes.get(rid)
        if o is None:
            d["last_missing"].append(
                (rid, r.meta.get("target"), r.blocked_on[0], None))
        elif o.status == "OPEN" and len(o.blocked_on) > 1:
            d["last_missing"].append(
                (rid, r.meta.get("target"), r.blocked_on[0], len(o.blocked_on)))
    for rid in sorted(new.invalidated - old.invalidated):
        if rid in old.routes:
            d["invalidated"].append(
                (rid, ", ".join(new.invalidated_by.get(rid, ()))))
    anchors = sorted(set(new.goals) | set(new.roots))
    obstruction_sensitive = any(c.get_list("invalidates") or c.get_list("refuted_by")
                                for c in new.claims.values())
    if anchors and not obstruction_sensitive:
        oc, nc = remaining_cost(old), remaining_cost(new)
        for gid in anchors:
            if gid not in old.claims:
                continue
            a, b = oc.get(gid), nc.get(gid)
            if a != b and b is not None:
                kind = "goal" if gid in new.goals else "root"
                d["plan_cost"].append((kind, gid, a, b))
    return d


ATTEMPTS_HEADING = re.compile(r"^\s{0,3}#{2,6}\s*(attempts?|attack log)\b.*$",
                              re.I | re.M)
ANY_HEADING = re.compile(r"^\s{0,3}#{1,6}\s", re.M)


def missing_attempts(body):
    """True when the body has no nonempty '## Attempts' section."""
    m = ATTEMPTS_HEADING.search(body)
    if not m:
        return True
    rest = body[m.end():]
    nxt = ANY_HEADING.search(rest)
    content = rest[:nxt.start()] if nxt else rest
    return not content.strip()


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def _replace_file(path, data, spare=None):
    """Put `data` at `path` in one step, through a temp file in `spare` (or
    beside it). A crash leaves the old file and at worst a *.tmp."""
    directory = spare or os.path.dirname(path)
    tmp = os.path.join(directory, f"{os.path.basename(path)}-{os.getpid():x}"
                                  f"-{time.time_ns():x}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    try:
        try:
            left = memoryview(data)
            while left:
                left = left[os.write(fd, left):]
        finally:
            os.close(fd)
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        except FileNotFoundError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_atomic(path, text):
    """Write a generated file so that no reader sees half of it, and not at
    all when it already says this. True if it changed."""
    import errno
    data = text.encode("utf-8") if isinstance(text, str) else text
    path = os.path.realpath(path)        # through a link, as open() would
    try:
        if os.path.getsize(path) == len(data):
            with open(path, "rb") as f:
                if f.read() == data:
                    return False
    except OSError:
        pass
    # Temp files go to the cache directory, which is swept: one left in
    # research/ by a killed process would turn up in git status.
    for spare in (CACHE_DIR, None):
        try:
            _replace_file(path, data, spare)
            return True
        except OSError as e:             # another filesystem, no directory
            if e.errno in (errno.ENOSPC, errno.EDQUOT):
                raise                    # and the old file is still whole
    with open(path, "wb") as f:          # a directory we may not add to
        f.write(data)
    return True


def write_outputs(graph):
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, "graph.json")
    # graph.json is a function of its `cache` entry, which comes last: when
    # the file already ends in ours, making it again would change nothing.
    tail = (',"cache":' + _dumps({"format": CACHE_FORMAT, "cairn": __version__,
                                  "sources": graph.source_manifest}) + "}").encode()
    current = b""
    if graph.source_manifest:
        try:
            with open(path, "rb") as f:
                f.seek(-len(tail), os.SEEK_END)
                current = f.read()
        except OSError:
            pass
    if current != tail:
        write_atomic(path, _dumps(graph.to_json(graph.source_manifest)))
    write_atomic(os.path.join(RESEARCH_DIR, "FRONTIER.md"),
                 generate_frontier_md(graph, all_locks()))


def nearest_reachable(graph, ids):
    """[{id, nearest_reachable}] for lane tops that no live path reaches."""
    index = globals().get("TitleIndex")       # one index for all the lookups
    claims = index(graph.claims) if index and ids else graph.claims
    return [{"id": cid, "nearest_reachable": [m.id for _, m in similar_nodes(
                graph.claims[cid].title, claims, limit=4, threshold=0.2,
                exclude={cid}, min_overlap=1) if m.reachable][:2]}
            for cid in ids]


def cmd_check(args):
    status = GitStatus()         # runs while the graph compiles
    graph, errors = compile_graph(use_cache=False)
    graph.git_status = status    # the same answer for FRONTIER.md
    graph_valid = not any(sev == "error" for sev, _, _ in errors)
    changed = status.changed
    only = None
    git_warning = False
    if args.changed:
        only = changed
        if only is None:
            git_warning = True
    dups = ([] if not graph_valid else all_duplicates(graph) if only is None
            else duplicate_findings(graph, only_ids=only))
    # An error in a route's file does more than fail this check: the route
    # stops counting, and claims far from the file change status. Say so here,
    # or the first to notice is whoever reads a settled claim as open.
    if graph.schema_invalid_routes:
        def cost(claims):
            return (", ".join(claims[:3]) + (", ..." if len(claims) > 3 else ""))
        each, together, n_off = graph.switched_off(HINT_LIMIT)
        for rid, claims in each:
            errors.append(("warning", "switched-off", (
                f"{graph.routes[rid].relpath}: the error in this file switches the "
                "route off, it does not count as a proof")
                + ("" if claims is None else
                   "; no claim changes status by that" if not claims else
                   f"; {len(claims)} claim(s) change status by that: {cost(claims)}")))
        more = n_off - len(each)
        if more:
            errors.append(("warning", "switched-off", (
                f"research/: errors switch off {more} more route(s); all of them "
                f"together change the status of {len(together)} claim(s)")))
    policy_sev = "error" if args.changed else "warning"
    for cid, cand, score in dups:
        errors.append((policy_sev, "duplicate", f"possible duplicate claim: {cid} vs {cand} "
                       f"(similarity {score}); if genuinely distinct, add to {cid}:\n"
                       f"  distinct_from:\n    {cand}: <why this is not that>"))
    # naming a hole is not finishing it: a NEW open claim must record at
    # least one attack (or say why the attack is deferred) before parking
    # An empty research diff means the working graph is its own baseline.
    # Unlike git being unavailable, that case has a known exact baseline.
    prev = previous_graph(changed, graph, status) if graph_valid else None
    previous_dead = set(prev.dead_work) if prev is not None else set()
    newly_dead = sorted(set(graph.dead_work) - previous_dead)
    for cid in newly_dead:
        errors.append(("warning", "dead-work", f"{graph.claims[cid].relpath}: every "
                       f"route that needs {cid} is invalidated — the hole is no "
                       "longer load-bearing; retarget it or let it stand as "
                       "recorded dead space"))
    previous_tops = set(prev.detached_tops) if prev is not None else set()
    newly_detached = sorted(set(graph.detached_tops) - previous_tops)
    if newly_detached:
        errors.append((
            "warning", "detached",
            f"{len(newly_detached)} open lane top(s) newly sit on no live path "
            "to a root claim — reconnect each top or mark it root: true if it "
            "is a genuine program target (`cairn check --json` lists them)"))
    new_open = []
    if prev is not None:
        new_open = sorted(cid for cid in graph.claims
                          if cid not in prev.nodes
                          and graph.claims[cid].status == "OPEN")
    parked = [cid for cid in new_open
              if not graph.claims[cid].meta.get("goal")
              and missing_attempts(graph.claims[cid].body)]
    for cid in parked:
        errors.append((policy_sev, "parked",
                       f"{graph.claims[cid].relpath}: new open claim {cid} parks a "
                       "hole with no recorded attack — add an '## Attempts' section: "
                       "at least one approach and where it dies, or one line on why "
                       "the attack is deferred. Writing down where the obvious "
                       "attack fails is where the next one usually comes from"))

    # Only the lane tops: reconnecting one carries its dependents with it, so
    # listing the dependents too is the same fix printed several times.
    # Finding neighbours is the expensive part, so only for tops that will be
    # printed: every one under --json, else the first few new ones.
    n_detached = len(newly_detached) if graph_valid else 0
    detached_hints = nearest_reachable(graph, (
        graph.detached_tops if args.json else newly_detached[:HINT_LIMIT])
        if graph_valid else ())

    # momentum, printed while the author's context is still loaded
    delta = kinetic_delta(prev, graph) if graph_valid and prev is not None else None
    n_unlocked = sum(len(v) for v in delta.values()) if delta else 0

    # the compose check: a fresh hole next to established claims is often
    # already decided by them — the author is the one person positioned
    # to notice, right now. Each new hole is held against every established
    # claim, so a batch gets a few lookups and an import none.
    batch = len(changed or ()) > BATCH_LIMIT
    asked = (new_open if args.all_hints else [] if batch
             else new_open[:HINT_LIMIT])
    n_unasked = len(new_open) - len(asked)
    compose_hints = []
    if asked:
        search = globals().get("nearest_established")
        if search is not None:
            found = search(graph, asked, limit=3, floor=0.12)
        else:
            vecs, found = semantic_vectors(graph.claims), {}
            for cid in asked:
                near = sorted(((cosine(vecs[cid], vecs[oid]), oid)
                               for oid in graph.established if oid != cid),
                              reverse=True)[:3]
                found[cid] = [(s, o) for s, o in near if s >= 0.12]
        for cid in asked:
            near = found.get(cid)
            if near:
                compose_hints.append({
                    "id": cid,
                    "near_established": [
                        {"id": oid, "similarity": round(score, 2)}
                        for score, oid in near],
                })
    TELEMETRY_EXTRA.update({"unlocked": n_unlocked, "parked": len(parked),
                            "hints": len(compose_hints)})
    if graph_valid:
        write_outputs(graph)

    nerr = sum(sev == "error" or (args.strict and sev == "warning")
               for sev, _, _ in errors)
    if not nerr:
        code = EXIT_OK
    else:
        n_policy = ((len(dups) + len(parked))
                    if (args.changed or args.strict) else 0)
        code = EXIT_INVALID if nerr - n_policy > 0 else EXIT_DUP

    if args.json:
        for _, rule, _ in errors:
            LINT_COUNTS[rule] = LINT_COUNTS.get(rule, 0) + 1
        payload = {
            "status": "ok" if code == EXIT_OK else "invalid",
            "findings": [
                {"severity": sev, "rule": rule, "message": msg}
                for sev, rule, msg in errors],
            "claims": len(graph.claims),
            "routes": len(graph.routes),
            "dead_work": sorted(graph.dead_work),
            "detached_tops": detached_hints,
            "newly_dead": newly_dead,
            "newly_detached": newly_detached,
            "unlocked": {
                "established": delta["established"] if delta else [],
                "refuted": delta["refuted"] if delta else [],
                "last_missing": delta["last_missing"] if delta else [],
                "invalidated": delta["invalidated"] if delta else [],
                "plan_cost": delta["plan_cost"] if delta else [],
            },
            "compose_hints": compose_hints,
            "compose_hints_omitted": n_unasked,
            "outputs_written": graph_valid,
        }
        if git_warning:
            payload["changed_scope"] = "all (git unavailable)"
        print(json.dumps(payload, indent=1))
        return code

    if git_warning:
        print("WARNING: git unavailable; checking everything", file=sys.stderr)
    report_errors(errors, fail_on_warning=args.strict, first=changed or set())
    if n_detached:
        print("to reconnect a lane: add a route from a reachable claim to its "
              "top, or mark the top root: true if it is a genuine program "
              "target. nearest reachable claims by similarity:", file=sys.stderr)
        for hint in detached_hints:
            near = hint["nearest_reachable"]
            print(f"  {hint['id']}" +
                  (f" ~ {', '.join(near)}" if near else " ~ (none)"),
                  file=sys.stderr)
        if n_detached > HINT_LIMIT:
            print(f"  ... and {n_detached - HINT_LIMIT} more "
                  "(`cairn check --json` for all)", file=sys.stderr)
    if delta and any(delta.values()):
        print("unlocked by this change:")
        if delta["established"]:
            print("  established: " + ", ".join(delta["established"]))
        if delta["refuted"]:
            print("  refuted: " + ", ".join(delta["refuted"]))
        for rid, tgt, miss, was in delta["last_missing"]:
            tail = "(new route)" if was is None else f"(was {was} open)"
            print(f"  route {rid} -> {tgt}: missing only {miss} {tail}")
        for rid, by in delta["invalidated"]:
            print(f"  route {rid}: invalidated" + (f" by {by}" if by else ""))
        for kind, gid, a, b in delta["plan_cost"]:
            was_s = "no finite mapped plan" if a is None else str(a)
            print(f"  {kind} {gid}: cheapest mapped plan {was_s} -> {b} open hole(s)")
    for hint in compose_hints:
        print(f"note: {hint['id']} is near established "
              + ", ".join(f"{row['id']} ({row['similarity']:.2f})"
                          for row in hint["near_established"])
              + " — check whether they already decide it")
    if n_unasked:
        print((f"note: {len(changed)} files changed, so {n_unasked}" if batch
               else f"  ... and {n_unasked} more")
              + " new open claim(s) were not compared with the established "
              "ones (`cairn check --all-hints` compares every one)")
    if graph_valid:
        print(f"compiled {len(graph.claims)} claims + {len(graph.routes)} routes -> "
              f".cairn/cache/graph.json, research/FRONTIER.md"
              + ("" if errors else " — check clean"))
    else:
        print("compile failed; derived outputs left untouched")
    return code


def cmd_preview(args):
    status = GitStatus()         # runs while the graph compiles
    new, errors = compile_graph(use_cache=False)
    old = head_graph(new, status)
    L = ["PROPOSED GRAPH CHANGE (working tree vs HEAD)", ""]
    delta = {"added": [], "removed": [], "status_changed": [], "dup_warnings": [],
             "direct_proof_assertions": [], "frontier_added": [], "frontier_removed": []}
    for nid in sorted(set(new.nodes) - set(old.nodes)):
        n = new.nodes[nid]
        delta["added"].append(nid)
        L.append(f"+ {nid}  [{n.kind}] {n.title}")
        if n.kind == "route" and not n.get_list("requires"):
            delta["direct_proof_assertions"].append(nid)
            L.append(f"    NOTE: requires: [] — asserts a COMPLETE PROOF of {n.meta.get('target')}")
        elif (n.kind == "claim" and n.status == "OPEN"
                and not n.meta.get("goal") and missing_attempts(n.body)):
            L.append("    NOTE: parks a hole with no '## Attempts' section "
                     "(an approach and where it dies)")
    for nid in sorted(set(old.nodes) - set(new.nodes)):
        delta["removed"].append(nid)
        L.append(f"- {nid}  [{old.nodes[nid].kind}] {old.nodes[nid].title}")
    L += ["", "Derived consequences:"]
    moved = [] if old is new else [
        (nid, old.nodes[nid].status, n.status) for nid, n in new.nodes.items()
        if nid in old.nodes and old.nodes[nid].status != n.status]
    for nid, a, b in sorted(moved):
        delta["status_changed"].append({"id": nid, "from": a, "to": b})
        L.append(f"  {nid}: {a} -> {b}")
    delta["frontier_added"] = sorted(set(new.frontier) - set(old.frontier))
    delta["frontier_removed"] = sorted(set(old.frontier) - set(new.frontier))
    L += [f"  new frontier hole: {c}" for c in delta["frontier_added"]]
    L += [f"  frontier hole resolved/absorbed: {c}" for c in delta["frontier_removed"]]
    if not (delta["status_changed"] or delta["frontier_added"] or delta["frontier_removed"]):
        L.append("  (no derived state changes)")
    dups = duplicate_findings(new, only_ids=set(delta["added"]))
    if dups:
        L += ["", "Potential duplicates:"]
        for cid, cand, score in dups:
            delta["dup_warnings"].append({"new": cid, "existing": cand, "score": score})
            L.append(f"  {cid} strongly overlaps {cand} (similarity {score})")
    errs = [m for s, _, m in errors if s == "error"]
    if errs:
        delta["errors"] = errs
        L += ["", "Errors in working tree:"] + [f"  {e}" for e in errs]
    if not old.nodes:
        # unconditional before, so a project with 449 committed claims was
        # told on every preview that it had committed nothing
        L += ["", "No canonical state committed yet — everything above is new."]
    return emit(args, {"status": "ok", **delta}, "\n".join(L),
                EXIT_INVALID if errs else (EXIT_DUP if dups else EXIT_OK))


# ---------------------------------------------------------------------------
# What changed between two commits (`cairn changed`). Everything comes from git
# objects: no checkout, no fetch, and nothing is written, so it also works in
# a clone that has no files at all.
# ---------------------------------------------------------------------------

def _commit(name, within=None):
    """The full name of the commit called `name`. A date stands for the last
    commit before it among the ancestors of `within`."""
    if not name.startswith("-"):
        r = _git("rev-parse", "-q", "--verify", name + "^{commit}")
        if r.returncode == 0:
            return r.stdout.strip()
    hint = (" (this clone is shallow: it has only the latest part of the history)"
            if _is_shallow(REPO) else "")
    if within and re.match(r"\d{4}-\d\d-\d\d", name):
        # a day without a time would mean that day at the present time
        when = name if ":" in name else name[:10] + " 00:00"
        found = _git("rev-list", "-1", f"--before={when}", within).stdout.strip()
        if found:
            return found
        raise SystemExit(f"no commit before {when} here{hint}")
    raise SystemExit(f"no commit {name!r} here{hint}")


def _tree(rev):
    """{path: blob} of all files committed at `rev`; "" for a folder."""
    r = subprocess.run([_git_program(), "-C", REPO, "ls-tree", "-r", "-t", "-z",
                        "--full-tree", rev], stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, close_fds=False, env=_git_env())
    if r.returncode != 0:
        raise SystemExit(f"git cannot list the files of commit {rev[:9]} here")
    tree = {}
    for entry in r.stdout.split(b"\0")[:-1]:
        head, _, path = entry.partition(b"\t")
        mode, kind, name = head.split()
        # (what git has of a link is its target's name, not a page)
        # (two commits have nearly all paths and blobs in common: keep them once)
        tree[sys.intern(os.fsdecode(path))] = sys.intern(
            name.decode() if kind == b"blob" and mode != b"120000" else "")
    return tree


def _shared_parses(wanted):
    """{(id, blob): Node} for those of `wanted` that a clone of this project
    has parsed already; None where the file turned out to be no valid page."""
    directory = _shared_graph_dir()
    index = _open_index(directory) if directory else None
    if index is None:
        return {}
    index.research_dir, index.repo, found = RESEARCH_DIR, REPO, {}
    for row, (name, blob) in enumerate(zip(index.names, index.shas())):
        if (name[:-3], blob) not in wanted:
            continue
        node = None
        if index.kinds[row] != "-":
            node = Node.__new__(Node)
            node._src, node._row = index, row
            node.id, node.kind = name[:-3], _KINDS[index.kinds[row]]
            node.title = index.titles[row]
        found[name[:-3], blob] = node
    index.load([node for node in found.values() if node], "meta")
    return found


def _tree_errors(nodes, tree):
    """What `check` would say about artifacts in a checkout of `tree`."""
    citing = [node for node in nodes.values() if "artifacts" in node.meta]
    absent = {p for node in citing for p in node.get_list("artifacts")
              if isinstance(p, str) and os.path.normpath(p) not in tree}
    pins = {}
    for p in absent:
        rev, _, path = p.partition(":")
        if rev and path and not path.startswith("//") and not rev.startswith("-"):
            pins.setdefault(rev, {})[path] = p
    for rev, cited in pins.items():
        # by name and not by content, which a partial clone may lack
        r = _git("ls-tree", "-z", "--full-tree", "--name-only", rev, "--", *cited)
        absent.difference_update(cited[path] for path in r.stdout.split("\0")
                                 if path in cited)
        if r.returncode != 0 and _is_shallow(REPO):
            _LACKING.add(rev)
    return [e for node in citing for e in _artifact_errors(node, absent)]


def committed_graphs(*revs):
    """[(graph, {path: blob})] as committed at each of `revs`. The nodes have
    no body: a command that wants one reads it from git."""
    trees = [_tree(rev) for rev in revs]
    pages = [{nid: blob for nid, blob in zip(map(_node_file, tree), tree.values())
              if nid and blob} for tree in trees]
    parsed = _shared_parses({pair for page in pages for pair in page.items()})
    out = []
    for rev, tree, page in zip(revs, trees, pages):
        rest = [pair for pair in page.items() if pair not in parsed]
        for at in range(0, len(rest), 1000):     # a part at a time, for memory
            part = dict(rest[at:at + 1000])
            try:
                read = _parse_blobs(part)
            except RuntimeError:
                raise SystemExit(
                    f"this clone lacks pages of commit {rev[:9]}, and `changed` does "
                    f"not fetch; `git diff --shortstat {revs[0][:9]} {revs[-1][:9]} -- "
                    "research` fetches those that differ, all at once") from None
            for pair in part.items():
                node = parsed[pair] = read.get(pair[0])
                if node:
                    del node.body
        nodes = {pair[0]: _unsolved(parsed[pair]) for pair in page.items()
                 if parsed[pair]}               # in the order of the files
        out.append((Graph(nodes, _tree_errors(nodes, tree), REPO), tree))
    return out


def _reviews_in(tree, graph):
    """{page: [review file, ...]}: research-reviews/<page>.md, and further
    ones as <page>-2.md, <page>-second.md or <page>-ref-2.md."""
    found = {}
    for path in tree:
        if path.startswith(REVIEWS) and path.endswith(".md"):
            page = path[len(REVIEWS):-3]
            if page not in graph.nodes:
                page = re.sub(r"(-ref)?-(\d+|second|third|fourth)$", "", page)
            found.setdefault(page, []).append(path)
    for paths in found.values():
        paths.sort(key=lambda path: (len(path), path))      # the first review first
    return found


def _verdict(text):
    """The lines VERDICT, REVIEWER and PROVER at the top of a review, as one."""
    said = {}
    for key, value in re.findall(r"^(VERDICT|REVIEWER|PROVER):[ \t]*(\S.*)$",
                                 text[:4000], re.M):
        said.setdefault(key, value.strip()[:60])
    return ", ".join([said.get("VERDICT", "no verdict in its review")]
                     + [f"{word} {said[key]}" for key, word in
                        (("REVIEWER", "reader"), ("PROVER", "prover")) if key in said])


def _texts(blobs):
    """{blob: text} of files git has."""
    blobs = [blob for blob in dict.fromkeys(blobs) if blob]
    return {blob: data.decode("utf-8", "replace")
            for blob, data in _cat_file_batch(blobs, blobs)}


_ID_IN_TEXT = re.compile(r"(?<![A-Za-z0-9])[a-z0-9][a-z0-9-]{1,63}")


def changes(before, after, only=None):
    """[row] for each claim that differs between two results of
    committed_graphs(): a dict with id, title, was and now (statuses; None: no
    such claim), change (see CHANGES), why, files (what differs, the cause
    first). `only`: just these claims, and new ones that name one of them."""
    (old, old_tree), (new, new_tree) = before, after
    reviews = [_reviews_in(tree, graph) for graph, tree in (before, after)]

    def differs(path):
        return old_tree.get(path) != new_tree.get(path)

    def page(nid):
        return f"research/{nid}.md"

    def review_files(side, *pages):
        return [path for p in pages for path in reviews[side].get(p, ())]

    named = {}
    if only is not None:
        fresh = [c for c in new.claims if c not in old.claims and c not in only]
        pages = {c: [c, *new.routes_into.get(c, ())] for c in fresh}
        texts = _texts(new_tree[page(p)] for ps in pages.values() for p in ps)
        for c, ps in pages.items():
            said = {word.rstrip("-") for p in ps for word in
                    _ID_IN_TEXT.findall(texts.get(new_tree[page(p)], ""))}
            if not only.isdisjoint(said):
                named[c] = sorted(only & said)

    rows = []
    for cid in sorted(old.claims.keys() | new.claims.keys()):
        if only is not None and cid not in only and cid not in named:
            continue
        a, b = old.claims.get(cid), new.claims.get(cid)
        was, now = a and status_of(old, a), b and status_of(new, b)
        proof = new.provenance.get(cid) if now == "ESTABLISHED" else None
        files, routes = [], []
        mine, theirs = new.routes_into.get(cid, ()), old.routes_into.get(cid, ())
        for rid in sorted({*mine, *theirs}, key=lambda r: (r != proof, r)):
            r, s = new.routes.get(rid), old.routes.get(rid)
            here = [path for path in dict.fromkeys(
                [page(rid), *review_files(0, rid), *review_files(1, rid)])
                if differs(path)]
            said = [status_of(g, n).lower() if n and rid in listed else None
                    for g, n, listed in ((old, s, theirs), (new, r, mine))]
            if not here and said[0] == said[1]:
                continue
            files += here
            routes.append({"id": rid, "was": said[0], "now": said[1],
                           "reviewed": any(path.startswith(REVIEWS) for path in here),
                           "needs": list(r.blocked_on) if r and said[1] == "open" else []})
        own = [path for path in dict.fromkeys(
            [page(cid), *review_files(0, cid), *review_files(1, cid)]) if differs(path)]
        files += own
        row = {"id": cid, "title": (b or a).title, "was": was, "now": now,
               "change": None, "proof": proof, "routes": routes, "files": files,
               "reviews": [new_tree[p] for p in
                           review_files(1, *([proof] if proof else []), cid)]}
        if a and b and a.title != b.title:
            row["old_title"] = a.title
        if cid in named:
            row["names"] = named[cid]
        if was != now:
            row["change"] = ("lost" if was in ("ESTABLISHED", "REFUTED") else
                             "gone" if now is None else
                             "other" if was == NOT_CHECKABLE else
                             "proved" if now == "ESTABLISHED" else
                             "refuted" if now == "REFUTED" else
                             "new" if was is None else "other")
            row["why"] = _why_moved(old, new, cid, was, now, proof)
            if a and b:     # not some other edit: the page that did it, if one did
                lead = proof or old.provenance.get(cid) or cid
                row["files"] = [page(lead)] if differs(page(lead)) else []
                if lead not in (proof, cid):
                    row["old_proof"] = lead
        elif routes or any(path.startswith(REVIEWS) for path in own):
            row["change"] = "routes"
        elif "old_title" in row:
            row["change"] = "title"
        elif own:
            row["change"] = "text"
        rows.append(row)
    return rows


def _why_moved(old, new, cid, was, now, proof):
    """What the files of the claim itself do not say about its new status."""
    if was == "ESTABLISHED" and now != "ESTABLISHED":
        rid = old.provenance.get(cid)
        route = new.routes.get(rid)
        if now == "REFUTED":
            return new.claims[cid].status_reasons[0]
        if now is None:
            return "the page is gone"
        if route is None:
            return f"its proof {rid} is gone"
        if new.route_target.get(rid) != cid:
            return f"its proof {rid} now leads to {new.route_target.get(rid)}"
        if route.status == "INVALIDATED":
            return f"{rid}: {'; '.join(route.status_reasons)[:200]}"
        return f"{rid} needs " + ", ".join(route.blocked_on[:4])
    if was == "REFUTED" and now != "REFUTED":
        return "before: " + "; ".join(old.claims[cid].status_reasons)[:200]
    if now == "REFUTED":
        return "; ".join(new.claims[cid].status_reasons)[:200]
    gained = [q for q in new.route_requires[proof] if q not in old.established
              ] if proof in old.routes else []      # what the route had to wait for
    return "once these were proved: " + ", ".join(gained[:4]) if gained else ""


# "open" is also a word of topology, so it counts only as something said of a claim.
_CALLED_OPEN = re.compile(
    r"\b(?:is|are|was|stays?|remains?|still|left|currently|status:?)\s+(?:\w+\s+)?open\b"
    r"(?!\s+(?:and\s+\w+\s+)?(?:sub)?(?:sets?|groups?|covers?|balls?|maps?|manifolds?|"
    r"neighbou?rhoods?|intervals?|dense|in\b))"
    r"|[(\[|]\s*open\s*[)\]|]|\bunprove[dn]\b|\bunsettled\b"
    r"|\bnot\s+(?:yet\s+)?(?:been\s+)?(?:proved|proven|settled|decided)\b", re.I)
# each match of it contains one of these, and to find them is quick
_OPEN_WORDS = (b"open", b"unprove", b"unsettled", b"not yet", b"not been", b"not proved",
               b"not proven", b"not settled", b"not decided")
_SENTENCE_ENDS = re.compile(r"(?<=[.;!?])\s+|\n\s*\n|\n(?=\s*(?:[-*+|#]|\d+\.)\s)")


def stale_quotes(graph, tree):
    """[(claim, path, sentence)] for each sentence in a committed page or note
    that names a settled claim and calls it open: the claim named last before
    those words, or first after them."""
    paths = [path for path, blob in tree.items() if blob and path.endswith(".md")
             and (path.startswith(("research/", "notes/")) or "/" not in path)
             and os.path.basename(path) not in NON_NODE_FILES - {"README.md"}]
    found = []
    for at in range(0, len(paths), 1000):        # a part at a time, for memory
        part = paths[at:at + 1000]
        for path, data in _cat_file_batch([tree[path] for path in part], part):
            if len(data) > 1 << 18:              # a transcript or a log, not a page
                continue
            # a line may break between two words; the length stays the same
            small, spots, end = data.lower().replace(b"\n", b" "), [], 0
            for word in _OPEN_WORDS:
                i = small.find(word)
                while i >= 0:
                    spots.append(i)
                    i = small.find(word, i + 1)
            for i in sorted(spots):
                if i < end:                      # in the paragraph just looked at
                    continue
                start, end = data.rfind(b"\n\n", 0, i) + 1, data.find(b"\n\n", i)
                end = end if end >= 0 else len(data)
                found += [(nid, path, said) for nid, said in _called_open(
                    graph, data[start:end].decode("utf-8", "replace"))]

    def place(quote):           # pages, then notes, then the files of some work
        path = quote[1]
        return path.count("/") > 1, not path.startswith("research/"), quote[0], path
    return sorted(found, key=place)


def _called_open(graph, paragraph):
    """(claim, sentence) for the sentences of `paragraph` that stale_quotes() is after."""
    for sentence in _SENTENCE_ENDS.split(paragraph) if "-" in paragraph else ():
        said = _CALLED_OPEN.search(sentence)
        if not said:
            continue
        names = [(m.start(), m[0].rstrip("-")) for m in _ID_IN_TEXT.finditer(sentence)]
        names = [(i, nid) for i, nid in names if nid in graph.claims and "-" in nid]
        near = ([nid for i, nid in names if i < said.start()][-1:]
                or [nid for i, nid in names if i >= said.start()][:1])
        if near and graph.claims[near[0]].status in ("ESTABLISHED", "REFUTED"):
            yield near[0], " ".join(sentence.split())


CHANGES = (("proved", "PROVED"), ("refuted", "PROVED FALSE"), ("new", "NEW, NOT PROVED"),
           ("routes", "SAME STATUS, OTHER ROUTES OR REVIEWS"), ("other", "OTHER"),
           ("lost", "LOST THEIR STATUS"), ("gone", "PAGE GONE"))


def cmd_changed(args):
    # git fetches a missing object of a partial clone by itself, one at a time
    os.environ["GIT_NO_LAZY_FETCH"] = "1"
    to = _commit(args.to)
    since = _commit(args.since, to)
    log = subprocess.Popen(          # runs while the graphs compile
        [_git_program(), "-C", REPO, "log", "--first-parent", "-m", "--no-renames",
         "--format=%x01%h", "--name-only", f"{since}..{to}", "--", "research",
         REVIEWS],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, close_fds=False,
        env=_git_env())
    before, after = committed_graphs(since, to)
    (old, _), (new, tree) = before, after
    wanted, source = list(args.ids or ()), getattr(args, "named_in", None)
    for nid in wanted:
        if nid not in new.nodes and nid not in old.nodes:
            unknown_node(new, nid)
    if source:
        try:
            if source == "-":
                text = sys.stdin.read()
            else:
                with open(source, encoding="utf-8") as f:
                    text = f.read()
        except OSError:                # not on disk: as committed, then
            blob = tree.get(os.path.normpath(source))
            if not blob:
                raise SystemExit(f"no file {source} here or in commit {to[:9]}")
            text = _texts([blob])[blob]
        said = {word.rstrip("-") for word in _ID_IN_TEXT.findall(text)}
        wanted += [nid for nid in said if nid in new.nodes or nid in old.nodes]
    only = None
    if args.ids or source:
        only = {g.route_target.get(nid, nid) for nid in wanted
                for g in (new, old) if nid in g.nodes}
        only = {nid for nid in only if nid in new.claims or nid in old.claims}
    rows = changes(before, after, only)

    commits, last, count = "", {}, 0
    for line in os.fsdecode(log.communicate()[0]).splitlines():
        if line.startswith("\x01"):
            commits, count = line[1:], count + 1
        elif line:
            last.setdefault(line, commits)
    routes = {r["id"] for row in rows for r in row["routes"]}
    reviews = _reviews_in(tree, new)
    verdicts = {blob: _verdict(text) for blob, text in _texts(
        [blob for row in rows for blob in row["reviews"]]
        + [tree[path] for rid in routes for path in reviews.get(rid, ())]).items()}

    def read(blobs):
        said = [verdicts[blob] for blob in blobs if blob in verdicts]
        return "; ".join(said[:3]) + (f"; {len(said) - 3} more" if len(said) > 3 else "")

    limit = args.limit if args.limit > 0 and not getattr(args, "json", False) else None
    for row in rows:
        row["commit"] = next((last[path] for path in row.pop("files") if path in last), None)
        row["review"] = read(row.pop("reviews")) or None
        for r in row["routes"]:
            r["review"] = read(tree[path] for path in reviews.get(r["id"], ())) or None

    def line(row):
        moved = " -> ".join(dict.fromkeys(
            (status or word).lower() for status, word in
            ((row["was"], "new"), (row["now"], "gone"))))
        why = []
        if row["proof"]:
            why.append(f"by {row['proof']}: {row['review'] or 'no review'}")
        elif row["review"]:
            why.append(row["review"])
        if row.get("why"):
            why.append(row["why"])
        told = {row["proof"], row.get("old_proof")} if row["was"] != row["now"] else ()
        rest = [r for r in row["routes"] if r["id"] not in told]
        for r in rest[:3]:
            say = (f"new route {r['id']}" if r["was"] is None else
                   f"route {r['id']} gone" if r["now"] is None else
                   f"route {r['id']} {r['was']} -> {r['now']}" if r["was"] != r["now"] else
                   f"route {r['id']} {'has another review' if r['reviewed'] else 'edited'}")
            if r["needs"]:
                say += " needs " + ", ".join(r["needs"][:3]) + (
                    f" and {len(r['needs']) - 3} more" if len(r["needs"]) > 3 else "")
            if r["now"] is not None and r["id"] != row["proof"]:
                say += f": {r['review'] or 'no review'}"
            why.append(say)
        if len(rest) > 3:
            why.append(f"{len(rest) - 3} more route(s)")
        if row.get("names"):
            why.append("names " + ", ".join(row["names"][:4]))
        return "  " + " | ".join([row["id"], row["title"], moved, "; ".join(why) or "-",
                                  row["commit"] or "-"])

    def section(title, lines):
        if lines:
            L.extend(["", f"{title} ({len(lines)})", *lines[:limit]])
            if limit and len(lines) > limit:
                L.append(f"  ... and {len(lines) - limit} more (`--limit 0` lists all)")

    def dated(rev):
        return _git("log", "-1", "--format=%h (%cd)", "--date=format-local:%Y-%m-%d %H:%M",
                    rev).stdout.strip()

    totals = [(name, len([c for c in old.claims.values() if status_of(old, c) == name]),
               len([c for c in new.claims.values() if status_of(new, c) == name]))
              for name in ("ESTABLISHED", "OPEN", "REFUTED", NOT_CHECKABLE)]
    L = [f"from {dated(since)} to {dated(to)}: {count} commit(s) with pages",
         "all claims: " + ", ".join(f"{name.lower()} {a} -> {b}"
                                    for name, a, b in totals if a or b)]
    if only is not None:
        L.append(f"looking at {len(only)} claim(s), and new claims that name one of them")
    for key, title in CHANGES:
        section(title, [line(row) for row in rows if row["change"] == key])
    section("OTHER TITLE", [f"  {row['id']} | {row['old_title']} -> {row['title']} | "
                            f"{row['commit'] or '-'}" for row in rows if "old_title" in row])
    text = [row["id"] for row in rows if row["change"] == "text"]
    if text:
        L += ["", f"ONLY TEXT ({len(text)})", "  " + ", ".join(text[:limit])
              + (f", and {len(text) - limit} more" if limit and len(text) > limit else "")]
    same = [row for row in rows if row["change"] is None]
    if args.all and only is not None:
        section("UNCHANGED", [line(row) for row in same])
    elif only is not None and len(same) == len(rows):
        L.append("nothing changed for them")
    elif len(same) == len(rows):
        L.append("no claim changed")
    if new.not_checkable or old.not_checkable:
        L += ["", "not checkable here: this clone is shallow and lacks commits that artifacts "
                  "are pinned to; " + (new if new.not_checkable else old).pins_note()]
    stale = []
    if args.stale:
        settled = {row["id"] for row in rows if args.all or row["was"] != row["now"]}
        stale = [quote for quote in stale_quotes(new, tree)
                 if quote[0] in settled or (args.all and only is None)]

        def shorten(said, nid):
            at = max(0, said.find(nid) - 60)
            return ("…" if at else "") + said[at:at + 200] + ("…" if len(said) > at + 200 else "")
        section("STILL CALLED OPEN", [
            f"  {nid} | {new.claims[nid].status.lower()} | {path} | {shorten(said, nid)}"
            for nid, path, said in stale])
        if not stale:
            L += ["", "no page calls one of them open"]
    keep = rows if args.all else [row for row in rows if row["change"]]
    return emit(args, {"status": "ok", "since": since, "to": to, "commits": count,
                       "totals": {name.lower(): [a, b] for name, a, b in totals},
                       **({"called_open": [{"id": nid, "file": path, "sentence": said}
                                           for nid, path, said in stale]} if args.stale else {}),
                       "changes": keep}, "\n".join(L))


def cmd_frontier(args):
    graph, errors = compile_graph()
    report_errors(errors, brief=True)
    locks = all_locks()
    only_goal = getattr(args, "goal", None)
    if only_goal and only_goal not in graph.claims:
        unknown_node(graph, only_goal)
    flat_holes = sorted(graph.frontier, key=lambda q: -graph.claim_impact[q])
    payload = {"status": "ok", "frontier": [
        {"id": q, "title": graph.claims[q].title, "impact": graph.claim_impact[q],
         "claimed": q in locks} for q in flat_holes]}
    as_json = getattr(args, "json", False)
    # A list of thousands is read by nobody, and it is ranked: print its head
    # and say how long it is. --json always has every hole.
    limit = getattr(args, "limit", 0)
    limit = limit if limit > 0 and not as_json else None

    def rest(holes, how="--limit 0"):
        more = len(holes) - (limit or len(holes))
        return [f"  ... and {more} more, ranked lower (`cairn frontier {how}` "
                "lists all)"] if more > 0 else []
    if getattr(args, "flat", False) or (not graph.goals and not only_goal):
        human = "\n".join([claim_line(graph.claims[q], graph, locks)
                           for q in flat_holes[:limit]]
                          + rest(flat_holes, "--flat --limit 0"))
        return emit(args, payload, human or "(no open holes)")

    attempts = lock_attempts()
    goals, elsewhere = frontier_view(graph, only_goal=only_goal)
    L, payload["goals"] = [], []
    for g in goals:
        gid = g["id"]
        c = graph.claims[gid]
        L.append(f"TOWARD {gid} [{status_of(graph, c)}] — {c.title}")
        gp = {"id": gid, "node_status": c.status, "connected": g["connected"],
              "obstruction_sensitive": g.get("obstruction_sensitive", False),
              "counterfactual_unstable": g.get("counterfactual_unstable", False),
              "holes": []}
        if c.status == "ESTABLISHED":
            L.append("  ✓ established — nothing further needed")
        elif c.status == "REFUTED":
            L.append("  REFUTED — proved false; " + "; ".join(c.status_reasons))
        elif not g["holes"]:
            L += [f"  no live route-tree under it — no known path exists yet.",
                  f"  The needed work is route-finding, not lemma-proving: "
                  f"decompose it (`cairn why {gid}`)."]
        else:
            if g.get("obstruction_sensitive"):
                L.append("  (obstruction-sensitive cone: ★ necessity is not inferred "
                         "by forcing every hole at once)")
            elif g.get("counterfactual_unstable"):
                L.append("  (necessity counterfactual has no stable invalidation fixpoint)")
            elif g["connected"] is False:
                L.append("  (no complete route-tree yet: resolving every hole below "
                         "still doesn't reach the goal — a route is missing somewhere)")
            for h in g["holes"][:limit]:
                L.append("  " + claim_line(graph.claims[h], graph, locks))
                notes = []
                if h in g["necessary"]:
                    notes.append(f"★ on every live path to {gid}")
                # the whole path is as long as the cone is deep; only --json
                # prints it
                path = chain_to(graph, gid, h) if as_json else None
                notes.append("path: " + " -> ".join(chain_ends(graph, gid, h)))
                prior = attempts.get(h, 0) - (1 if h in locks else 0)
                if prior > 0:
                    notes.append(f"{prior} prior attempt(s)"
                                 + (" — consider decomposing instead of another "
                                    "direct attack" if prior >= 2 else ""))
                L += ["      " + x for x in notes]
                gp["holes"].append({
                    "id": h, "title": graph.claims[h].title,
                    "impact": graph.claim_impact[h], "claimed": h in locks,
                    "necessary": h in g["necessary"], "path_to_goal": path,
                    "prior_attempts": max(prior, 0)})
            L += rest(g["holes"], f"--goal {gid} --limit 0")
        payload["goals"].append(gp)
        L.append("")
    if elsewhere and not only_goal:
        L.append("ELSEWHERE (on no live path to any goal)")
        L += ["  " + claim_line(graph.claims[h], graph, locks)
              for h in elsewhere[:limit]] + rest(elsewhere)
        payload["elsewhere"] = [
            {"id": h, "title": graph.claims[h].title,
             "impact": graph.claim_impact[h], "claimed": h in locks}
            for h in elsewhere]
    return emit(args, payload, "\n".join(L).rstrip() or "(no open holes)")


def cmd_context(args):
    graph, errors = compile_graph()
    report_errors(errors, brief=True)
    packet = context_packet(graph, args.id, all_locks(), args.budget)
    n = graph.nodes[args.id]
    return emit(args, {"status": "ok", "id": args.id, "kind": n.kind,
                       "node_status": n.status, "packet": packet}, packet)


def _haystack(graph, with_notes, words):
    """Everything searchable, for questions made of `words`: indexed corpora as
    (segment, live documents, describe), and a row (key, kind, status, title,
    words in the heading, words anywhere) per document read directly.

    A sweep asks several questions of the same corpus, so the corpus is
    consulted one time per invocation rather than one time per question. Title
    and status always come from the compiled graph, never from the index.
    """
    corpora, rows = [], []
    nodes = sorted(graph.nodes.values(), key=lambda n: n.id)
    parts, rest = [], range(len(nodes))
    if len(nodes) > TEXT_SCAN:
        ids, stamps = [n.id for n in nodes], _node_stamps(graph, nodes)

        def build(chosen):
            return _index_words(
                [ids[i] for i in chosen], [stamps[i] for i in chosen],
                ((n.title + " " + n.id, n.body)
                 for n in _with_bodies([nodes[i] for i in chosen])))
        parts, rest = _text_segments("nodes", ids, stamps, build,
                                     lambda i: _text_settled(stamps[i]),
                                     portable=lambda i: _is_blob_stamp(stamps[i]))

    def node(nid):
        n = graph.nodes[nid]
        return n.kind, n.status, n.title
    corpora += [(segment, live, node) for segment, live in parts]
    rest = [nodes[i] for i in rest]
    _load_bodies(rest)
    for n in rest:
        head = _tokens(n.title + " " + n.id) & words
        rows.append((n.id, n.kind, n.status, n.title, head,
                     head | _contained(n.body, words - head)))
    if with_notes:
        notes = _note_files()
        parts, rest = _note_segments(notes)
        corpora += [(segment, live, lambda key: ("note", "-", os.path.basename(key)))
                    for segment, live in parts]
        for i in rest:
            key, path, _ = notes[i]
            head = _tokens(os.path.basename(path)) & words
            rows.append((key, "note", "-", os.path.basename(path), head,
                         head | _contained(_note_text(path), words - head)))
    return corpora, rows


def _hit_rows(hits, hidden):
    return [f"{key:<44} [{kind}/{NOT_CHECKABLE if key in hidden else status}] {title}"
            for _, key, kind, status, title in hits]


def _lexical_hits(query, hay, limit):
    """Rank by how much of the query landed, and where.

    One incidental word shared with a long body is not a match — on a real
    graph that alone returns a page of unrelated claims for a query about
    nothing, and a search that always answers teaches an agent to stop
    reading the answer. So a multi-word query needs either a word in the
    title/id or two words anywhere, and a title match outweighs a body one.
    """
    q = _tokens(query)
    if not q:
        return []
    corpora, rows = hay
    scored = []
    for key, kind, status, title, head, full in rows:
        inhead, infull = len(q & head), len(q & full)
        if not infull:
            continue
        if len(q) > 1 and not inhead and infull < 2:
            continue
        scored.append(((inhead + infull) / (2 * len(q)), key, kind, status, title))
    for segment, live, describe in corpora:
        heads = [segment.bits(word, 1) & live for word in q]
        fulls = [segment.bits(word, 2) & live for word in q]
        once = twice = 0
        for bits in fulls:
            twice |= once & bits
            once |= bits
        matches = once if len(q) == 1 else twice
        for bits in heads:
            matches |= bits
        planes, found = _counters(heads + fulls), []
        for landed in range(2 * len(q), 0, -1):
            if len(found) >= limit >= 0:
                break
            # numbered in key order, so the lowest bits win a tie
            found += [(landed / (2 * len(q)), segment.keys[i]) for i in _ones(
                _counted(planes, landed, matches), limit)]
        scored += [(score, key, *describe(key)) for score, key in found]
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored[:limit]


def _search(graph, queries, limit, with_notes):
    hay = _haystack(graph, with_notes, _tokens(" ".join(queries)))
    return [(query, _lexical_hits(query, hay, limit)) for query in queries]


def cmd_search(args):
    graph, errors = compile_graph()
    report_errors(errors, brief=True)
    similar = args.cmd == "relevant" or args.similar
    # Recorded usage: agents probe several concepts back to back — runs of up
    # to nine consecutive searches from one agent — because one question per
    # invocation is all the CLI offered. A sweep is one call now: one compile,
    # one pass over notes/, and one answer that says which probes found
    # nothing. What `grep` cannot do, and the reason this command exists, is
    # the [kind/status] column: status is compiled, never stored.
    queries = list(dict.fromkeys(args.query))
    groups = []
    if similar:
        titles = TitleIndex(graph.nodes)
        for query in queries:
            n = graph.nodes.get(query)
            text = (n.title + " " + n.body[:400]) if n else query
            groups.append((query, [
                (score, m.id, m.kind, m.status, m.title) for score, m in
                similar_nodes(text, titles, limit=args.limit,
                              threshold=0.2, exclude={query}, min_overlap=1)]))
    else:
        groups = _despite_damage(
            lambda: _search(graph, queries, args.limit, args.notes))

    empty = "(nothing similar)" if similar else "(no matches)"
    hidden = graph.not_checkable
    if len(groups) == 1:
        human = "\n".join(_hit_rows(groups[0][1], hidden)) or empty
    else:
        blank = [query for query, hits in groups if not hits]
        total = sum(len(h) for _, h in groups)
        head = f"{len(groups)} probes · {total} hit{'' if total == 1 else 's'}"
        if blank:
            head += " · nothing for: " + ", ".join(blank)
        L = [head]
        for query, hits in groups:
            L.append(f"── {query}")
            L += ["  " + r for r in _hit_rows(hits, hidden)] or ["  " + empty]
        human = "\n".join(L)

    payload = {"status": "ok", "queries": queries, "results": [
        {"query": query, "id": key, "kind": kind, "node_status": status,
         "title": title, "score": round(score, 2),
         **({"not_checkable_here": True} if key in hidden else {})}
        for query, hits in groups
        for score, key, kind, status, title in hits]}
    return emit(args, payload, human)


def cmd_impact(args):
    graph, errors = compile_graph()
    report_errors(errors, brief=True)
    n = graph.nodes.get(args.id)
    if n is None:
        unknown_node(graph, args.id)
    if n.kind != "claim":
        raise SystemExit(f"{args.id!r} is a route; impact takes a claim")
    if n.status == "REFUTED":
        human = (f"{args.id} [REFUTED] — " + "; ".join(n.status_reasons)
                 + "\nA refuted claim cannot be assumed established for impact analysis.")
        return emit(args, {"status": "ok", "id": args.id,
                           "node_status": "REFUTED", "would_establish": [],
                           "would_unestablish": [], "would_invalidate": [],
                           "would_reactivate": [], "directly_needed_by": []}, human)
    est1, _, inv1, _, stable = graph._suppose([args.id])
    if not stable:
        raise SystemExit(f"forcing {args.id!r} has no stable invalidation fixpoint")
    newly = sorted(est1 - graph.established - {args.id})
    lost = sorted(graph.established - est1)
    newly_dead = sorted(inv1 - graph.invalidated)
    reopened = sorted(graph.invalidated - inv1)
    direct = [rid for rid in graph.required_by.get(args.id, [])
              if graph.routes[rid].status != "INVALIDATED"]
    L = [f"IF {args.id} WERE ESTABLISHED:"]
    L += [f"  claim flips OPEN -> ESTABLISHED: {c}" for c in newly] or ["  no claims establish downstream"]
    L += [f"  claim flips ESTABLISHED -> OPEN: {c}" for c in lost]
    L += [f"  route becomes INVALIDATED: {r}" for r in newly_dead]
    L += [f"  route becomes LIVE again: {r}" for r in reopened]
    L.append("  live routes directly waiting on it: " + (", ".join(direct) or "(none)"))
    payload = {"status": "ok", "id": args.id, "would_establish": newly,
               "would_unestablish": lost, "would_invalidate": newly_dead,
               "would_reactivate": reopened, "directly_needed_by": direct}
    return emit(args, payload, "\n".join(L))


def cmd_lock(args):
    graph, errors = compile_graph()
    report_errors(errors, brief=True)
    n = graph.nodes.get(args.id)
    if n is None:
        unknown_node(graph, args.id)
    if n.kind != "claim":
        raise SystemExit(f"{args.id!r} is a route; lock claims an open claim")
    if n.status != "OPEN":
        state = "already established" if n.status == "ESTABLISHED" else "proved false"
        raise SystemExit(f"{args.id!r} is {state}; lock claims an open claim")
    if args.id in graph.not_checkable:
        raise SystemExit(f"{args.id!r} is not checkable here, so it may well be settled: this "
                         "shallow clone lacks commits that pages behind it are pinned to; "
                         + graph.pins_note())
    lock, holder = acquire_lock(args.id, parse_ttl(args.ttl))
    locks = all_locks()
    held = [{"id": nid, "expires_at": lk["expires_at"]}
            for nid, lk in locks.items()]
    others = len(set(locks) - {args.id})
    roster = (f"{others} other hole(s) claimed (`cairn status` lists them)" if others
              else "no other hole is claimed")
    if lock is None:
        return emit(args, {"status": "claimed", "id": args.id,
                           "expires_at": holder["expires_at"], "locks": held},
                    f"CLAIMED {args.id} — {fmt_remaining(holder)}\n"
                    f"(locks are identity-free; if this is your own earlier "
                    f"lock it is still active)\n" + roster,
                    EXIT_LEASE)
    return emit(args, {"status": "locked", "id": args.id,
                       "expires_at": lock["expires_at"], "locks": held},
                f"LOCKED {args.id} "
                f"expires={time.strftime('%H:%M:%S', time.localtime(lock['expires_at']))}"
                f"\n" + roster)


def cmd_unlock(args):
    if not release_lock(args.id):
        return emit(args, {"status": "unlocked", "id": args.id}, f"no active lock on {args.id}")
    return emit(args, {"status": "unlocked", "id": args.id}, f"UNLOCKED {args.id}")


def cmd_site(args):
    graph, errors = compile_graph()
    report_errors(errors, brief=True)
    out = generate_site(graph, all_locks())
    print(f"site -> {os.path.relpath(out, REPO)}/index.html")
    if args.serve:
        import functools
        from http.server import HTTPServer, SimpleHTTPRequestHandler
        handler = functools.partial(SimpleHTTPRequestHandler, directory=out)
        srv = HTTPServer(("127.0.0.1", args.port), handler)
        print(f"serving http://127.0.0.1:{args.port}/  (Ctrl-C to stop)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    return EXIT_OK


def cmd_status(args):
    graph, errors = compile_graph()
    report_errors(errors, brief=True)
    locks = all_locks()
    est, ref = len(graph.established - graph.refuted), len(graph.refuted)
    actionable = actionable_frontier(graph)
    L = [f"{len(graph.claims)} claims ({est} established, {ref} refuted) · "
         f"{len(graph.routes)} routes ({len(graph.invalidated)} invalidated) · "
         f"{len(actionable)} frontier holes · {len(locks)} active claims"]
    hidden = sorted(graph.not_checkable.intersection(graph.claims))
    if hidden:
        L.append(f"{len(hidden)} claim(s) not checkable in this shallow clone, so not known to "
                 f"be open: {', '.join(hidden[:3])}{', ...' if len(hidden) > 3 else ''}")
    if graph.goals:
        L.append("goals:")
        L += [f"  {gid} [{status_of(graph, graph.claims[gid])}] {graph.claims[gid].title}"
              for gid in graph.goals]
    views, _ = frontier_view(graph, with_necessity=False)
    toward_set = {h for g in views for h in g["holes"]}
    toward = sorted(toward_set, key=lambda q: (-graph.claim_impact[q], q))
    pool = toward or graph.frontier
    top = sorted(pool, key=lambda q: (-graph.claim_impact[q], q))[:5]
    if top:
        L.append("frontier (toward goals — `cairn frontier` for the full view):"
                 if toward else "frontier (top impact):")
        L += ["  " + claim_line(graph.claims[q], graph, locks) for q in top]
    if graph.goals and not toward and any(
            graph.claims[g].status == "OPEN" for g in graph.goals):
        L.append("no frontier hole sits on a live path to any open goal — "
                 "route-finding needed (`cairn frontier`)")
    if locks:
        L.append("active locks:")
        L += [f"  🔒 {nid} — {fmt_remaining(lk)}" for nid, lk in locks.items()]
    payload = {"status": "ok", "claims": len(graph.claims), "established": est,
               "refuted": ref,
               "cache_hit": graph.cache_hit,
               "routes": len(graph.routes), "invalidated": len(graph.invalidated),
               "frontier": len(actionable), "root_frontier": len(graph.frontier),
               "toward_goals": len(toward),
               "goals": [{"id": g, "node_status": graph.claims[g].status}
                         for g in graph.goals],
               "locks": sorted(locks)}
    if hidden:
        payload["not_checkable_here"] = hidden
    return emit(args, payload, "\n".join(L))


def stakes_lines(graph, cid, waiting):
    """Consequences of granting an open claim under the real solver."""
    est2, _, inv2, _, stable = graph._suppose([cid])
    if not stable:
        return ["if established: counterfactual has no stable invalidation fixpoint"]
    completes = [rid for rid in waiting
                 if graph.routes[rid].blocked_on == [cid] and rid not in inv2]
    comp_tgts = {graph.routes[rid].meta.get("target") for rid in completes}
    cascade = sorted(est2 - graph.established - {cid} - comp_tgts)
    lost = sorted(graph.established - est2)
    newly_dead = sorted(inv2 - graph.invalidated)
    reopened = sorted(graph.invalidated - inv2)
    gains = []
    if completes:
        gains.append("completes " + ", ".join(
            f"{rid} -> {graph.routes[rid].meta.get('target')}" for rid in completes))
    if cascade:
        gains.append("cascade also establishes: " + ", ".join(cascade))
    if lost:
        gains.append("retracts established: " + ", ".join(lost))
    if newly_dead:
        gains.append("invalidates routes: " + ", ".join(newly_dead))
    if reopened:
        gains.append("reactivates routes: " + ", ".join(reopened))
    if not graph._obstructors:
        base = remaining_cost(graph)
        bumped = remaining_cost(graph, assume={cid})
        for gid in sorted(set(graph.goals) | set(graph.roots)):
            if gid == cid:
                continue
            a, b = base.get(gid), bumped.get(gid)
            if a != b and b is not None:
                kind = "goal" if gid in graph.goals else "root"
                was = "no finite mapped plan" if a is None else str(a)
                gains.append(f"{kind} {gid}: cheapest mapped plan {was} -> {b}")
    L = ["if established: " + "; ".join(gains)] if gains else []
    if waiting:
        parts, live = [], {}
        for rid in waiting:     # each is itself one of its target's live routes
            tgt = graph.route_target[rid]
            if tgt not in live:
                live[tgt] = sum(r2 not in graph.invalidated
                                for r2 in graph.routes_into.get(tgt, ()))
            parts.append(f"{rid} ({tgt} keeps {max(live[tgt] - 1, 0)} other live route(s))")
        L.append("if refuted (establish the negation): dead-ends "
                 + ", ".join(parts))
    return L


def cmd_why(args):
    # Line 1 is always self-identifying (`<id> [STATUS] — …`): agents
    # habitually pipe this through `head -1` and must learn something.
    tree = None
    if getattr(args, "at", None):
        os.environ["GIT_NO_LAZY_FETCH"] = "1"
        (graph, tree), = committed_graphs(_commit(args.at))
        errors = graph.errors
    else:
        graph, errors = compile_graph()
    report_errors(errors, brief=True)
    n = graph.nodes.get(args.id)
    if n is None:
        unknown_node(graph, args.id)
    L = []
    if getattr(args, "basis", False):
        if n.kind != "claim":
            raise SystemExit(f"{args.id!r} is a route; --basis takes a claim "
                             f"(its target is {n.meta.get('target')})")
        lines, rows, ends = basis_view(graph, args.id, tree)
        L = [f"{args.id} [{status_of(graph, n)}] — {n.title}", *lines]
        return emit(args, {"status": "ok", "id": args.id, "kind": n.kind,
                           "node_status": n.status, "unproved_ends": ends,
                           "basis": rows}, "\n".join(L))
    if n.kind == "route":
        reqs = n.get_list("requires")
        L.append(f"{args.id} [{status_of(graph, n)}] route — {n.title}")
        L.append(f"  {' AND '.join(map(str, reqs)) if reqs else '(direct proof)'} "
                 f"=> {n.meta.get('target')}")
        L += ["  " + r for r in n.status_reasons]
    else:
        if n.status == "ESTABLISHED":
            rid = graph.provenance.get(args.id)
            L.append(f"{args.id} [ESTABLISHED"
                     + (f" via {rid}" if rid else "") + f"] — {n.title}")
            L += ["derivation:"] + ["  " + x for x in derivation_lines(graph, args.id)]
        elif n.status == "REFUTED":
            L.append(f"{args.id} [REFUTED — PROVED FALSE] — {n.title}")
            L += ["  " + reason for reason in n.status_reasons]
            for rid in graph.routes_into.get(args.id, []):
                r = graph.routes[rid]
                L.append(f"  invalid route: {rid} — {'; '.join(r.status_reasons)}")
        else:
            L.append(f"{args.id} [{status_of(graph, n)}] — {n.title}")
            hidden = args.id in graph.not_checkable
            if hidden:
                L.append("not known to be open: this shallow clone lacks commits that pages "
                         "behind it are pinned to; " + graph.pins_note())
            locks = all_locks()
            live = [rid for rid in graph.routes_into.get(args.id, [])
                    if graph.routes[rid].status != "INVALIDATED"]
            if live:
                L.append("decomposition (routes into it; ✓ = already in hand):")
                L += ["  " + x for x in
                      render_tree(graph, args.id, locks, max_depth=4)[1:]]
            else:
                L += [] if hidden else [
                    "frontier hole: no live routes into it — prove it directly "
                    "(a route with requires: []) or decompose it with a new route"]
                for rid in graph.routes_into.get(args.id, []):
                    r = graph.routes[rid]
                    if r.status == "INVALIDATED":
                        L.append(f"  {'not checkable here' if rid in graph.not_checkable else 'dead'}"
                                 f": {rid} — {'; '.join(r.status_reasons)}")
        chain = why_chain(graph, args.id)
        if chain:
            L.append("why it matters: "
                     + " -> ".join([chain[0][0]] + [c for _, _, c in chain]))
        waiting = [rid for rid in graph.required_by.get(args.id, [])
                   if graph.routes[rid].status != "INVALIDATED"]
        if waiting:
            L.append("live routes waiting on it: " + ", ".join(waiting))
        if n.status == "OPEN":
            L += stakes_lines(graph, args.id, waiting)
    payload = {"status": "ok", "id": args.id, "kind": n.kind,
               "node_status": n.status, "why": L,
               **({"not_checkable_here": True} if args.id in graph.not_checkable else {})}
    return emit(args, payload, "\n".join(L))




# ---------------------------------------------------------------------------
# Telemetry: every invocation appends one JSONL record. Observability
# state (like locks) — lives in .cairn/, never committed, never able to
# affect research state. Purpose: see how agents actually use the tool
# (and which commands they never touch) to drive design changes.
# ---------------------------------------------------------------------------

TELEMETRY_EXTRA = {}  # commands may deposit counters (e.g. banner sizes)


def record_telemetry(cmd, argv, code, ms, cpu_ms):
    try:
        path = telemetry_path()
        usage = resource.getrusage(resource.RUSAGE_SELF)
        rss_divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "cmd": cmd,
                 "argv": argv, "exit": code, "ms": ms, "cpu_ms": cpu_ms,
                 "max_rss_mb": round(usage.ru_maxrss / rss_divisor, 2),
                 "version": __version__,
                 # which copy of the program ran this. The log is shared
                 # across clones now, so without it "who is stuck" has no
                 # answer; unlike an agent name it costs nobody anything.
                 "from": os.path.basename(REPO)}
        if os.environ.get("CAIRN_AGENT"):
            entry["agent"] = os.environ["CAIRN_AGENT"]
        extra = dict(TELEMETRY_EXTRA)
        if LINT_COUNTS:
            # WHICH rule fired, not just that something did: a 38% failure
            # rate over `check` is unactionable until it names a rule
            extra["lint"] = dict(sorted(LINT_COUNTS.items()))
        if extra:
            entry["extra"] = extra
        # One write() on an O_APPEND descriptor: lines from simultaneous
        # commands follow one another, they never interleave.
        line = (json.dumps(entry) + "\n").encode("utf-8")
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        try:
            fd = os.open(path, flags, 0o666)
        except FileNotFoundError:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, flags, 0o666)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)
    except OSError:
        pass  # telemetry must never break a command


def _telemetry_rows():
    try:
        with open(telemetry_path(), encoding="utf-8") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    pass
    except FileNotFoundError:
        pass


def read_telemetry():
    return list(_telemetry_rows())


def _last_telemetry(n):
    """The last n rows, read from the end: the log can be very long."""
    try:
        log = open(telemetry_path(), "rb")
    except FileNotFoundError:
        return []
    with log:
        size, span = os.fstat(log.fileno()).st_size, 1 << 16
        while True:
            start = max(0, size - span)
            log.seek(start)
            lines = log.read(size - start).split(b"\n")
            rows = []
            for line in lines[1 if start else 0:]:  # the first is likely cut
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
            if len(rows) >= n or start == 0:
                return rows[-n:]
            span *= 4


def cmd_telemetry(args):
    if args.tail:
        tail = (_last_telemetry(args.tail) if args.tail > 0
                else read_telemetry()[-args.tail:])
        payload = {"status": "ok", "entries": tail}
        human = "\n".join(
            f"{e['ts']}  {e['cmd']:<10} "
            f"exit={e['exit']} {e['ms']}ms  {' '.join(map(str, e.get('argv', [])))}"
            for e in tail) or "(no telemetry)"
        return emit(args, payload, human)
    per_cmd, per_exit, per_rule, per_repo = {}, {}, {}, {}
    total, first, last = 0, None, None
    for e in _telemetry_rows():     # one at a time: never the whole log in memory
        total, first, last = total + 1, first or e, e
        c = per_cmd.setdefault(e["cmd"], {
            "n": 0, "errors": 0, "ms": [], "cpu_ms": [], "rss_mb": [],
            "cache_hits": 0, "cache_misses": 0, "phases": {}})
        c["n"] += 1
        c["errors"] += e["exit"] != 0
        c["ms"].append(e.get("ms", 0))
        if "cpu_ms" in e:
            c["cpu_ms"].append(e["cpu_ms"])
        if "max_rss_mb" in e:
            c["rss_mb"].append(e["max_rss_mb"])
        extra = e.get("extra", {})
        if "cache_hit" in extra:
            c["cache_hits" if extra["cache_hit"] else "cache_misses"] += 1
        for phase, ms in (extra.get("phases_ms") or {}).items():
            c["phases"].setdefault(phase, []).append(ms)
        per_exit[str(e["exit"])] = per_exit.get(str(e["exit"]), 0) + 1
        who = e.get("agent") or e.get("from")
        if who:
            per_repo[who] = per_repo.get(who, 0) + 1
        for rule, n in (extra.get("lint") or {}).items():
            per_rule[rule] = per_rule.get(rule, 0) + n
    if not total:
        return emit(args, {"status": "ok", "total": 0}, "(no telemetry yet)")
    unused = sorted(set(COMMANDS) - {"telemetry", "build", "relevant"} - set(per_cmd))

    def percentile(values, fraction):
        if not values:
            return None
        ordered = sorted(values)
        return round(ordered[int((len(ordered) - 1) * fraction)], 2)

    L = [f"{total} invocations, {first['ts']} .. {last['ts']}", "",
         f"{'command':<12} {'n':>5} {'errs':>5} {'p50':>8} {'p90':>8} {'p99':>8} {'cache':>11}"]
    stats = {}
    for cmd in sorted(per_cmd, key=lambda c: -per_cmd[c]["n"]):
        c = per_cmd[cmd]
        p50, p90, p99 = (percentile(c["ms"], q) for q in (0.5, 0.9, 0.99))
        cache_n = c["cache_hits"] + c["cache_misses"]
        cache = f"{c['cache_hits']}/{cache_n}" if cache_n else "-"
        row = {"n": c["n"], "errors": c["errors"], "p50_ms": p50,
               "p90_ms": p90, "p99_ms": p99,
               "p50_cpu_ms": percentile(c["cpu_ms"], 0.5),
               "p90_rss_mb": percentile(c["rss_mb"], 0.9),
               "cache_hits": c["cache_hits"], "cache_misses": c["cache_misses"],
               "phase_p50_ms": {phase: percentile(values, 0.5)
                                for phase, values in sorted(c["phases"].items())}}
        stats[cmd] = row
        L.append(f"{cmd:<12} {c['n']:>5} {c['errors']:>5} "
                 f"{p50:>8} {p90:>8} {p99:>8} {cache:>11}")
    L += ["", "exit codes: " + ", ".join(f"{k}: {v}" for k, v in sorted(per_exit.items()))]
    if per_rule:
        L += ["", "lint findings by rule — what the graph actually trips on:"]
        L += [f"  {r:<16} {n:>6}" for r, n in
              sorted(per_rule.items(), key=lambda kv: -kv[1])]
    if len(per_repo) > 1:
        L += ["", "by worker: " + ", ".join(
            f"{w} {n}" for w, n in sorted(per_repo.items(), key=lambda kv: -kv[1]))]
    if unused:
        L += ["", "never used (candidates to rethink or cut): " + ", ".join(unused)]
    payload = {"status": "ok", "total": total, "per_command": stats,
               "per_exit": per_exit, "per_rule": per_rule, "per_worker": per_repo,
               "never_used": unused, "log": telemetry_path()}
    return emit(args, payload, "\n".join(L))


COMMANDS = {}

_FLAG = {"action": "store_true"}
_JSON = ("--json", _FLAG)
_ID = ("id", {})

# (name, aliases, help, arguments): the whole command line, read by both
# parsers below. Options are long, and either store_true or take one value.
COMMAND_LINE = (
    ("check", ("build",),
     "compile + lint + duplicate detection; refresh FRONTIER.md",
     (_JSON,
      ("--changed", dict(_FLAG, help="duplicates and unattacked new holes are errors "
                                     "for files changed vs HEAD")),
      ("--all-hints", dict(_FLAG, help="look for similar established claims for every "
                                       "new open claim, however many (slow)")),
      ("--strict", dict(_FLAG, help="fail on warnings")))),
    ("preview", (), "research-state delta of the working tree vs HEAD", (_JSON,)),
    ("changed", (), "what is new, proved, refuted or lost between two commits, one "
     "line per claim with its route, verdict and commit; reads git alone, no checkout",
     (_JSON,
      ("ids", {"nargs": "*", "metavar": "ID",
               "help": "only these claims (or the targets of these routes), and new "
                       "claims that name one of them"}),
      ("--since", {"required": True, "metavar": "COMMIT",
                   "help": "a commit, or a date: the last commit before it"}),
      ("--to", {"default": "HEAD", "metavar": "COMMIT", "help": "default HEAD"}),
      ("--named-in", {"metavar": "FILE",
                      "help": "only claims that this file names (- for stdin)"}),
      ("--all", dict(_FLAG, help="with ids or --named-in: the unchanged ones too")),
      ("--stale", dict(_FLAG, help="also the sentences, in pages and notes, that still call "
                                   "a claim open which was settled since (with --all: any "
                                   "settled claim)")),
      ("--limit", {"type": int, "default": 50, "metavar": "N",
                   "help": "print N lines of each kind (default 50; 0: all)"}))),
    ("status", (), "one-screen program state: goals, frontier, locks", (_JSON,)),
    ("frontier", (), "open holes grouped by the goals they serve "
     "(necessity-ranked, with the path each hole unblocks)",
     (_JSON,
      ("--goal", {"metavar": "ID",
                  "help": "restrict to holes on live paths into this claim"}),
      ("--flat", dict(_FLAG, help="ungrouped impact-ranked list (the pre-2.3 view)")),
      ("--limit", {"type": int, "default": 20, "metavar": "N",
                   "help": "print the first N holes of each list (default 20; 0: all)"}))),
    ("why", (), "derivation if established; decomposition, why-it-matters and "
     "stakes-both-ways if open",
     (_JSON, _ID,
      ("--basis", dict(_FLAG, help="everything the claim rests on, down to the unproved "
                                   "ends, in reading order, with status and review")),
      ("--at", {"metavar": "COMMIT", "help": "as committed there; reads git alone"}))),
    ("context", (), "bounded context packet (statement, derivation, routes, "
     "reusable claims, dead space)",
     (_JSON, _ID,
      ("--budget", {"type": int, "default": 8000, "help": "approx token budget"}))),
    ("search", ("relevant",),
     "lexical search over the graph (and notes/), reporting "
     "each hit's compiled status; several queries sweep in one pass; "
     "--similar ranks by similarity to a node id or free text",
     (_JSON,
      ("query", {"nargs": "+",
                 "help": "one or more quoted queries; each is probed separately"}),
      ("--limit", {"type": int, "default": 10}),
      ("--notes", _FLAG),
      ("--similar", dict(_FLAG, help="similarity mode (what `relevant` implies)")))),
    ("impact", (), "what would change if this claim were established", (_JSON, _ID)),
    ("lock", (), "claim a hole for --ttl (advisory; everyone is one team)",
     (_JSON, _ID, ("--ttl", {"default": "45m"}))),
    ("unlock", (), "release a claim", (_JSON, _ID)),
    ("site", (), "generate the static HTML site",
     (("--serve", dict(_FLAG, help="serve the generated site locally")),
      ("--port", {"type": int, "default": 8000}))),
    ("telemetry", (), "usage summary: what agents actually run",
     (_JSON, ("--tail", {"type": int, "help": "show the last N raw entries"}))),
)


def _plain_args(argv):
    """What argparse would return for a plainly spelled command, or None for
    anything else: help, mistakes, abbreviations, `--opt=value`. Importing
    argparse and building its parsers costs 10-40 ms by Python version, and
    nearly every call an agent makes is a plain one."""
    spec = next((arguments for name, aliases, _, arguments in COMMAND_LINE
                 if argv and (argv[0] == name or argv[0] in aliases)), None)
    if spec is None:
        return None
    values, options, slot = {"cmd": argv[0]}, {}, None

    def key(option):             # where argparse puts it
        return option[2:].replace("-", "_")
    for name, how in spec:
        if name.startswith("--"):
            options[name] = how
            values[key(name)] = False if how.get("action") else how.get("default")
        else:
            slot = (name, how.get("nargs"))
    words, i, last = [], 1, 0
    while i < len(argv):
        a = argv[i]
        if a in options:
            how = options[a]
            if how.get("action"):
                values[key(a)] = True
            else:
                i += 1
                if i == len(argv) or argv[i].startswith("-"):
                    return None
                try:
                    values[key(a)] = how.get("type", str)(argv[i])
                except ValueError:
                    return None
        elif a.startswith("-") or (words and last != i - 1):
            return None     # not ours, or positionals split by an option
        else:
            words.append(a)
            last = i
        i += 1
    if any(how.get("required") and values[key(name)] is None
           for name, how in options.items()):
        return None
    if slot is None or slot[1] is None:
        if len(words) != (slot is not None):
            return None
        if slot:
            values[slot[0]] = words[0]
    elif words:
        values[slot[0]] = words
    else:
        return None
    return SimpleNamespace(**values)


def _full_args(argv):
    class Parser(argparse.ArgumentParser):
        def error(self, message):  # usage errors must not collide with exit 2
            self.print_usage(sys.stderr)
            self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")

    p = Parser(prog="cairn", description=__doc__.split("\n")[0],
               epilog="exit codes: 0 ok · 2 policy findings (duplicates, "
                      "unattacked new holes) · 3 already claimed · 4 invalid "
                      "graph · 64 usage · 1 runtime error. Env: CAIRN_ROOT "
                      "overrides project-root discovery; CAIRN_SITE_TITLE "
                      "names the generated site; CAIRN_STATE overrides where "
                      "leases and the usage log live; CAIRN_AGENT labels this "
                      "worker in the log.")
    p.add_argument("--version", action="version", version=f"cairn {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, aliases, help_, arguments in COMMAND_LINE:
        sp = sub.add_parser(name, help=help_, aliases=list(aliases))
        for arg, how in arguments:
            sp.add_argument(arg, **how)
    if not argv:
        p.print_help()
        sys.exit(EXIT_USAGE)
    return p.parse_args(argv)


def _without_files(args):
    # an empty graph would be a wrong answer: the claims are all in git
    raise SystemExit(f"no files are checked out in {REPO}. `cairn changed --since <commit>` and "
                     "`cairn why <id> --at <commit>` read git alone; the others need a checkout")


def main():
    COMMANDS.update({
        "check": cmd_check, "build": cmd_check, "preview": cmd_preview,
        "changed": cmd_changed,
        "status": cmd_status, "frontier": cmd_frontier, "why": cmd_why,
        "context": cmd_context, "search": cmd_search, "relevant": cmd_search,
        "impact": cmd_impact, "lock": cmd_lock, "unlock": cmd_unlock,
        "site": cmd_site, "telemetry": cmd_telemetry})
    if sys.argv[1:] == ["--version"]:
        print(f"cairn {__version__}")
        sys.exit(EXIT_OK)
    args = _plain_args(sys.argv[1:]) or _full_args(sys.argv[1:])
    if not getattr(args, "serve", False):
        # The process ends with this command and the graph lives as long as
        # it does: on a large one, collector passes that free nothing (the
        # last of them at exit) cost as much as loading it.
        gc.disable()
    fn = COMMANDS[args.cmd]
    if (args.cmd not in ("changed", "telemetry", "unlock") and not getattr(args, "at", None)
            and not os.path.isdir(RESEARCH_DIR)
            and _git("cat-file", "-e", "HEAD:research").returncode == 0):
        fn = _without_files
    t0 = time.perf_counter_ns()
    cpu0 = time.process_time_ns()
    try:
        code = fn(args)
    except BaseException as e:
        code = e.code if isinstance(e, SystemExit) and isinstance(e.code, int) else 1
        if args.cmd != "telemetry":
            record_telemetry(
                args.cmd, sys.argv[1:], code,
                round((time.perf_counter_ns() - t0) / 1_000_000, 2),
                round((time.process_time_ns() - cpu0) / 1_000_000, 2))
        if (isinstance(e, SystemExit) and isinstance(e.code, str)
                and getattr(args, "json", False)):
            print(json.dumps({"status": "error", "error": e.code}, indent=1))
            print(e.code, file=sys.stderr)
            sys.exit(1)
        raise
    if args.cmd != "telemetry":
        record_telemetry(
            args.cmd, sys.argv[1:], code,
            round((time.perf_counter_ns() - t0) / 1_000_000, 2),
            round((time.process_time_ns() - cpu0) / 1_000_000, 2))
    sys.exit(code)


if __name__ == "__main__":
    main()
