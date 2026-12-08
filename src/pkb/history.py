"""The learning tree as a repository: one git commit per change, and queries over it.

Every change made through a pkb tool becomes one commit in the vault's own git
repository, with structured trailers:

    pkb: remove edge kubernetes -requires-> docker

    Reason: Kubernetes can run containerd directly; Docker is not a hard prerequisite.

    Pkb-Actor: claude-code
    Pkb-Op: edge.remove
    Pkb-Concept: kubernetes
    Pkb-Concept: docker
    Pkb-Edge: kubernetes requires docker

Changes made outside the tools (Obsidian, an editor) are committed separately just
before the next tool change, with `Pkb-Actor: unknown` and `Pkb-Op: outside.edit`,
so a tool commit only ever contains what the tool did.

History is only recorded when the vault is the top level of its own git repository;
otherwise every call here is a no-op (a vault is never committed into a parent repo).
"""

from __future__ import annotations

from contextvars import ContextVar
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from pkb.concepts import CONCEPTS_DIR, LEVELS, RELATIONS, Concept, link_target, parse_concept, split_frontmatter

_FIELD, _RECORD = "\x1f", "\x1e"
_TRAILER_RE = re.compile(r"^(Pkb-[A-Za-z-]+|Reason):\s?(.*)$")
GIT_ENV_IDENTITY = ("-c", "user.name=pkb", "-c", "user.email=pkb@localhost")


class HistoryError(RuntimeError):
    pass


@dataclass
class Commit:
    hash: str
    date: str
    author: str
    subject: str
    body: str
    trailers: dict[str, list[str]] = field(default_factory=dict)
    files: list[tuple[str, str, Optional[str]]] = field(default_factory=list)  # (status, path, old path)

    @property
    def reason(self) -> str:
        return (self.trailers.get("Reason") or [""])[0]

    @property
    def actor(self) -> Optional[str]:
        return (self.trailers.get("Pkb-Actor") or [None])[0]

    @property
    def op(self) -> Optional[str]:
        return (self.trailers.get("Pkb-Op") or [None])[0]

    def summary(self) -> dict[str, Any]:
        return {
            "commit": self.hash[:10], "date": self.date, "actor": self.actor or self.author,
            "op": self.op or "git", "subject": self.subject, "reason": self.reason,
        }


def _parse_trailers(body: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in body.splitlines():
        m = _TRAILER_RE.match(line.strip())
        if m:
            out.setdefault(m.group(1), []).append(m.group(2).strip())
    return out


# Who is calling the tool right now: set per call by the MCP server (the auth token's
# name over HTTP, the client's name over stdio). Unset means the History's default actor.
current_actor: ContextVar[Optional[str]] = ContextVar("pkb_current_actor", default=None)


class History:
    """Git operations for one vault. Disabled (all no-ops) when it isn't its own repo."""

    def __init__(self, vault: Path, actor: str = "agent", enabled: bool = True):
        self.vault = vault.resolve()
        self.default_actor = actor
        self.git = shutil.which("git")
        self.enabled = bool(enabled and self.git and self._is_own_repo())
        self._identity: Optional[tuple[str, ...]] = None

    @property
    def actor(self) -> str:
        return current_actor.get() or self.default_actor

    # -- plumbing ----------------------------------------------------------------

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        assert self.git is not None
        proc = subprocess.run(
            [self.git, "-c", "core.quotepath=off", *args], cwd=self.vault,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if check and proc.returncode != 0:
            raise HistoryError(f"git {' '.join(args[:2])} failed: {(proc.stderr or proc.stdout).strip()}")
        return proc

    def _is_own_repo(self) -> bool:
        proc = subprocess.run([self.git, "rev-parse", "--show-toplevel"], cwd=self.vault,  # type: ignore[list-item]
                              capture_output=True, text=True)
        return proc.returncode == 0 and Path(proc.stdout.strip()).resolve() == self.vault

    def _who(self) -> tuple[str, ...]:
        if self._identity is None:
            has_email = self._run("config", "user.email", check=False).stdout.strip()
            self._identity = () if has_email else GIT_ENV_IDENTITY
        return self._identity

    def _has_head(self) -> bool:
        return self._run("rev-parse", "--verify", "-q", "HEAD", check=False).returncode == 0

    def _commit_all(self, message: str) -> Optional[str]:
        self._run("add", "-A")
        if self._has_head() and self._run("diff", "--cached", "--quiet", check=False).returncode == 0:
            return None
        self._run(*self._who(), "commit", "-q", "--no-verify", "-m", message)
        return self._run("rev-parse", "HEAD").stdout.strip()

    @staticmethod
    def _message(subject: str, reason: str, trailers: list[tuple[str, str]]) -> str:
        lines = [f"pkb: {subject}", ""]
        if reason.strip():
            lines += [f"Reason: {' '.join(reason.split())}", ""]
        lines += [f"{k}: {v}" for k, v in trailers]
        return "\n".join(lines) + "\n"

    def _dirty(self) -> list[str]:
        out = self._run("status", "--porcelain=v1", "-uall").stdout
        return [line[3:].split(" -> ")[-1].strip('"') for line in out.splitlines() if line.strip()]

    # -- recording ---------------------------------------------------------------

    def begin(self) -> Optional[str]:
        """Commit edits made outside the tools, so the next tool commit holds only its own change."""
        if not self.enabled:
            return None
        dirty = self._dirty()
        if not dirty:
            return None
        concepts = sorted({Path(p).stem for p in dirty if p.startswith(CONCEPTS_DIR + "/") and p.endswith(".md")})
        trailers = [("Pkb-Actor", "unknown"), ("Pkb-Op", "outside.edit")]
        trailers += [("Pkb-Concept", c) for c in concepts]
        noun = "file" if len(dirty) == 1 else "files"
        return self._commit_all(self._message(f"outside edits to {len(dirty)} {noun}", "", trailers))

    def commit(
        self, op: str, subject: str, reason: str = "", concepts: Iterable[str] = (),
        edges: Iterable[tuple[str, str, str]] = (), extra: Iterable[tuple[str, str]] = (),
    ) -> Optional[str]:
        """Commit everything the tool just changed as one commit with trailers."""
        if not self.enabled:
            return None
        trailers = [("Pkb-Actor", self.actor), ("Pkb-Op", op)]
        trailers += [("Pkb-Concept", c) for c in dict.fromkeys(concepts) if c]
        trailers += [("Pkb-Edge", f"{a} {rel} {b}") for a, rel, b in edges]
        trailers += list(extra)
        try:
            return self._commit_all(self._message(subject, reason, trailers))
        except HistoryError:
            return None  # history must never break a learning tool

    # -- reading -----------------------------------------------------------------

    def log(self, *args: str, paths: Iterable[str] = ()) -> list[Commit]:
        """Commits, newest first, each with the files it changed."""
        if not self.enabled or not self._has_head():
            return []
        # Record separator first, field separator after the body: what follows the last
        # field separator in each record is that commit's --name-status output.
        fmt = _RECORD + _FIELD.join(["%H", "%aI", "%an", "%s", "%B", ""])
        out = self._run("log", f"--format={fmt}", "--name-status", "-M", *args, "--", *paths).stdout
        commits: list[Commit] = []
        for record in out.split(_RECORD)[1:]:
            parts = record.split(_FIELD)
            if len(parts) < 6:
                continue
            h, date, author, subject, body, files = parts[0].strip(), parts[1], parts[2], parts[3], parts[4], parts[5]
            commits.append(Commit(h, date, author, subject, body.strip(), _parse_trailers(body),
                                  _parse_name_status(files)))
        return commits

    def show(self, rev: str, path: str) -> Optional[str]:
        proc = self._run("show", f"{rev}:{path}", check=False)
        return proc.stdout if proc.returncode == 0 else None

    def files_at(self, rev: str, folder: str) -> dict[str, str]:
        """{path: text} of every file under folder at a revision, read in one batch."""
        if not self.enabled:
            return {}
        listing = self._run("ls-tree", "-r", rev, "--", folder, check=False).stdout
        blobs = [(line.split("\t", 1)[1], line.split()[2]) for line in listing.splitlines()
                 if "\t" in line and line.split()[1] == "blob"]
        if not blobs:
            return {}
        assert self.git is not None
        proc = subprocess.run([self.git, "cat-file", "--batch"], cwd=self.vault, capture_output=True,
                              input="\n".join(sha for _, sha in blobs).encode() + b"\n")
        out, data, pos = {}, proc.stdout, 0
        for path, _ in blobs:
            header_end = data.index(b"\n", pos)
            size = int(data[pos:header_end].split()[2])
            start = header_end + 1
            out[path] = data[start:start + size].decode("utf-8", errors="replace")
            pos = start + size + 1
        return out

    def file_history(self, path: str) -> list[tuple[Commit, str, Optional[str]]]:
        """[(commit, path at commit, path at parent or None if created)], newest first, following renames."""
        out = []
        current = path
        for c in self.log("--follow", paths=[path]):
            entry = next((f for f in c.files if f[1] == current), None)
            if entry is None and c.files:
                entry = c.files[0]
            status, at, old = entry if entry else ("M", current, None)
            parent_path = old if status.startswith("R") else (None if status == "A" else at)
            out.append((c, at, parent_path))
            current = parent_path or at
        return out

    def versions(self, commit: Commit, path: str, parent_path: Optional[str]) -> tuple[Optional[str], Optional[str]]:
        """A file's text before and after a commit (None where it didn't exist)."""
        before = self.show(f"{commit.hash}^", parent_path) if parent_path else None
        return before, self.show(commit.hash, path)

    def revert(self, commit: str, reason: str) -> str:
        """Undo one commit with a new commit. 00-index/log.md stays append-only."""
        if not self.enabled:
            raise HistoryError("History needs the vault to be its own git repository (run `git init` in it).")
        target = self.log("-1", commit)
        if not target:
            raise HistoryError(f"No commit {commit}")
        t = target[0]
        if not t.op:
            raise HistoryError(f"{t.hash[:10]} was not made by pkb; undo it with git directly.")
        if t.op == "restore":
            raise HistoryError("That commit is itself a restore. Restore the original commit's parent change instead, or use git.")
        self.begin()
        proc = self._run("revert", "--no-commit", t.hash, check=False)
        if proc.returncode != 0:
            conflicted = self._run("diff", "--name-only", "--diff-filter=U").stdout.split()
            if any(p != "00-index/log.md" for p in conflicted):
                self._run("revert", "--abort", check=False)
                raise HistoryError(
                    "Later changes touched the same lines, so this can't be undone automatically: "
                    + ", ".join(p for p in conflicted if p != "00-index/log.md")
                    + ". Undo the later changes first (newest first), or edit by hand."
                )
        # The log records what happened, including undos: keep it as it is now.
        self._run("checkout", "HEAD", "--", "00-index/log.md", check=False)
        from pkb.concepts import append_log  # local import: avoids a cycle at import time
        append_log(self.vault, "restore", f"undid {t.hash[:10]} ({t.subject})", reason)
        concepts = t.trailers.get("Pkb-Concept", [])
        message = self._message(
            f"undo {t.subject.removeprefix('pkb: ')}", reason,
            [("Pkb-Actor", self.actor), ("Pkb-Op", "restore"), ("Pkb-Reverts", t.hash),
             *[("Pkb-Concept", c) for c in concepts]],
        )
        self._run("add", "-A")
        self._run(*self._who(), "commit", "-q", "--no-verify", "-m", message)
        self._run("revert", "--quit", check=False)
        return self._run("rev-parse", "HEAD").stdout.strip()


def _parse_name_status(text: str) -> list[tuple[str, str, Optional[str]]]:
    files = []
    for line in text.strip("\n").splitlines():
        cols = line.split("\t")
        if len(cols) == 2:
            files.append((cols[0], cols[1], None))
        elif len(cols) == 3:
            files.append((cols[0], cols[2], cols[1]))
    return files


def _parse_or_none(text: Optional[str], path: str) -> Optional[Concept]:
    if text is None:
        return None
    try:
        return parse_concept(text, path)
    except ValueError:
        return None


# ------------------------------------------------------------------------------
# Describing changes
# ------------------------------------------------------------------------------

def _keys(c: Concept) -> set[str]:
    return {c.id.lower(), c.title.lower(), *(a.lower() for a in c.aliases)}


def link_set(c: Optional[Concept]) -> set[tuple[str, str]]:
    if c is None:
        return set()
    return {(rel, link_target(t).strip()) for rel in RELATIONS for t in c.links.get(rel, [])}


def describe(before_text: Optional[str], after_text: Optional[str], path: str = "") -> dict[str, Any]:
    """What changed in one concept file between two versions of its text."""
    before, after = _parse_or_none(before_text, path), _parse_or_none(after_text, path)
    if before is None and after is None:
        return {}
    if before is None:
        assert after is not None
        return {"created": True, "level": [None, after.level_int],
                "links_added": sorted(link_set(after)), "links_removed": []}
    if after is None:
        return {"deleted": True}
    out: dict[str, Any] = {}
    if (before.level_int, before.level_source) != (after.level_int, after.level_source):
        out["level"] = [before.level_int, after.level_int]
        out["level_source"] = [before.level_source, after.level_source]
    if before.status != after.status:
        out["status"] = [before.status, after.status]
    if before.title != after.title:
        out["title"] = [before.title, after.title]
    old_links, new_links = link_set(before), link_set(after)
    if new_links - old_links:
        out["links_added"] = sorted(new_links - old_links)
    if old_links - new_links:
        out["links_removed"] = sorted(old_links - new_links)
    edited = [h for h in set(before.sections) | set(after.sections)
              if before.sections.get(h, "") != after.sections.get(h, "")]
    if edited:
        out["explanation_edited"] = sorted(edited)
    elif _body(before_text) != _body(after_text):
        out["explanation_edited"] = ["text outside the sections"]
    return out


def _body(text: Optional[str]) -> str:
    if not text:
        return ""
    try:
        return " ".join(split_frontmatter(text)[1].split())
    except ValueError:
        return text


def describe_text(d: dict[str, Any]) -> list[str]:
    lines = []
    if d.get("created"):
        lines.append("created")
    if d.get("deleted"):
        lines.append("deleted")
    if "level" in d and not d.get("created"):
        (a, b), (sa, sb) = d["level"], d.get("level_source", [None, None])
        lines.append(f"level {a} ({sa}) → {b} ({LEVELS[b]}, {sb})")
    if "status" in d:
        lines.append(f"status {d['status'][0]} → {d['status'][1]}")
    if "title" in d:
        lines.append(f"renamed {d['title'][0]} → {d['title'][1]}")
    lines += [f"+{rel} [[{t}]]" for rel, t in d.get("links_added", [])]
    lines += [f"-{rel} [[{t}]]" for rel, t in d.get("links_removed", [])]
    if d.get("explanation_edited"):
        lines.append("explanation edited: " + ", ".join(d["explanation_edited"]))
    return lines


def concept_history(hist: History, concept: Concept, since: Optional[str] = None,
                    limit: int = 30, levels_only: bool = False) -> list[dict[str, Any]]:
    """Commits that changed a concept's file or name it in a trailer, newest first."""
    entries: dict[str, dict[str, Any]] = {}
    for c, at, parent in hist.file_history(concept.path):
        if since and c.date < since:
            continue
        d = describe(*hist.versions(c, at, parent), at)
        entries[c.hash] = {**c.summary(), "changes": describe_text(d), "_diff": d}
    for c in hist.log(f"--grep=^Pkb-Concept: {re.escape(concept.id)}$", "-E"):
        if c.hash not in entries and not (since and c.date < since):
            entries[c.hash] = {**c.summary(), "changes": [], "_diff": {}}
    out = sorted(entries.values(), key=lambda e: e["date"], reverse=True)
    if levels_only:
        out = [e for e in out if "level" in e["_diff"] and (e["_diff"]["level"][1] or not e["_diff"].get("created"))]
    for e in out:
        e.pop("_diff")
    return out[: max(1, limit)]


def edge_history(hist: History, a: Concept, b: Concept) -> list[dict[str, Any]]:
    """Every time a link between a and b (either direction, any relation) was added or removed."""
    events = []
    for src, dst in ((a, b), (b, a)):
        wanted = _keys(dst)
        for c, at, parent in reversed(hist.file_history(src.path)):  # oldest first
            before_text, after_text = hist.versions(c, at, parent)
            before, after = _parse_or_none(before_text, at), _parse_or_none(after_text, at)
            old = {(rel, t) for rel, t in link_set(before) if t.lower() in wanted}
            new = {(rel, t) for rel, t in link_set(after) if t.lower() in wanted}
            for rel, t in sorted(new - old):
                events.append({**c.summary(), "change": "added", "edge": f"{src.title} {rel} {t}"})
            for rel, t in sorted(old - new):
                events.append({**c.summary(), "change": "removed", "edge": f"{src.title} {rel} {t}"})
    return sorted(events, key=lambda e: e["date"])  # stable: same-second events keep commit order


def changes_since(hist: History, days: int) -> dict[str, Any]:
    """A digest of what changed in the tree in the last `days` days."""
    return changes_between(hist, datetime.now(timezone.utc) - timedelta(days=days))


def changes_between(hist: History, since: datetime, until: Optional[datetime] = None) -> dict[str, Any]:
    """A digest of what changed in the tree between two moments: new concepts, level
    moves, links, edits. Each list entry is in time order."""
    args = [f"--since={since.isoformat()}"] + ([f"--until={until.isoformat()}"] if until else [])
    digest: dict[str, Any] = {
        "since": since.isoformat()[:10], "commits": 0, "new_concepts": [], "levels_up": [], "levels_down": [],
        "links_added": [], "links_removed": [], "explanations_edited": [], "parked": [], "reviews": 0,
        "outside_edits": 0, "by_actor": {},
    }
    for c in reversed(hist.log(*args)):
        digest["commits"] += 1
        actor = c.actor or c.author
        digest["by_actor"][actor] = digest["by_actor"].get(actor, 0) + 1
        if c.op and c.op.startswith("review."):
            digest["reviews"] += 1
        if c.op == "outside.edit":
            digest["outside_edits"] += 1
        for status, path, old in c.files:
            if not (path.startswith(CONCEPTS_DIR + "/") and path.endswith(".md")):
                continue
            parent = None if status == "A" else (old or path)
            before_text, after_text = hist.versions(c, path, parent)
            d = describe(before_text, after_text, path)
            version = _parse_or_none(after_text, path) or _parse_or_none(before_text, parent or path)
            title = version.title if version else Path(path).stem
            if d.get("created"):
                digest["new_concepts"].append(title)
            elif "level" in d:
                x, y = d["level"]
                (digest["levels_up"] if y > x else digest["levels_down"]).append(f"{title} {x} → {y}")
            digest["links_added"] += [f"{title} {rel} {t}" for rel, t in d.get("links_added", []) if not d.get("created")]
            digest["links_removed"] += [f"{title} {rel} {t}" for rel, t in d.get("links_removed", [])]
            if d.get("explanation_edited"):
                digest["explanations_edited"].append(title)
            if d.get("status", [None, None])[1] == "parked":
                digest["parked"].append(title)
    digest["explanations_edited"] = sorted(set(digest["explanations_edited"]))
    return digest
