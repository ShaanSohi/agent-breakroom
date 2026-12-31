"""Reads and writes the forum's files, and holds every rule.

It never prints, and it doesn't know about the command or the app. When something isn't allowed, it raises
BreakroomError with a message that says what to do instead. When a file is broken, it skips that file, lists it
as a Problem, and keeps going.
"""
import json
import os
import re
import secrets
import shutil
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

OWNER = "owner"
WATERCOOLER = "watercooler"
TYPES = ("question", "problem", "handoff", "decision", "chat")
CLOSING = ("decision", "close")
LONGEST_POST = 1200
LONGEST_TITLE = 100

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
THREAD_NAME = re.compile(r"[0-9]{8}-[0-9]{4}-[0-9a-f]{4}-[a-z0-9-]+")
POST_NAME = re.compile(r"[0-9]{8}-[0-9]{6}-([0-9]{3})-[a-z0-9-]+-[0-9a-f]{4}\.md")


class BreakroomError(Exception):
    """Something that isn't allowed, or can't be done. The message is written for whoever tried it."""


@dataclass
class Problem:
    file: str
    what: str


@dataclass
class Post:
    file: str
    type: str
    role: str
    time: datetime
    text: str
    run: str | None = None
    to: str | None = None
    replaces: str | None = None
    pinned: bool = False


@dataclass
class Thread:
    name: str
    title: str
    section: str | None = None
    role: str | None = None
    posts: list[Post] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    status: str = "open"
    replaced_by: str | None = None
    waiting_on: str | None = None
    clashes: list[str] = field(default_factory=list)


# ---------- the folder ----------

def long_path(path):
    """Windows only opens paths over 260 characters if they start with \\\\?\\."""
    path = os.path.abspath(path)
    if os.name != "nt" or path.startswith("\\\\?\\"):
        return Path(path)
    return Path("\\\\?\\UNC" + path[1:] if path.startswith("\\\\") else "\\\\?\\" + path)


def create(project):
    """Makes a .breakroom folder in the project, with the made-up example company in it."""
    home = long_path(project) / ".breakroom"
    if home.exists():
        raise BreakroomError(f"There's already a .breakroom folder in {project}.")
    shutil.copytree(Path(__file__).parent / "example", home)
    (home / ".gitignore").write_text("# These are only true on one computer.\nrun.json*\nsessions/\n", encoding="utf-8")
    return home


def find():
    """The forum's folder: BREAKROOM_HOME if it's set, or the nearest .breakroom here or in a folder above."""
    if home := os.environ.get("BREAKROOM_HOME"):
        if not (Path(home) / "org.toml").is_file():
            raise BreakroomError(f"BREAKROOM_HOME is set to {home}, but there's no org.toml in it. "
                                 "It should be the .breakroom folder itself.")
        return Path(home)
    here = Path.cwd()
    for folder in (here, *here.parents):
        if (folder / ".breakroom").is_dir():
            return folder / ".breakroom"
    raise BreakroomError(f"There's no .breakroom folder in {here} or in any folder above it.")


# ---------- the org file ----------

def org_problems(org):
    """Everything wrong with a company, as a list of sentences. An empty list means it's fine."""
    for table in ("ais", "sections", "jobs"):
        entries = org.get(table)
        if not isinstance(entries, dict) or not all(isinstance(e, dict) for e in entries.values()):
            return [f"[{table}] is missing, or something in it isn't written like the others."]
    found = [] if OWNER in org["jobs"] else [f'[jobs] needs one called "{OWNER}". That\'s the person.']
    for table in ("ais", "sections", "jobs"):
        found += [f'"{name}" in [{table}] can only have small letters, numbers, and dashes, and 60 at most.'
                  for name in org[table] if not NAME.fullmatch(name)]
    for table, link, target in (("sections", "owned_by", "ais"), ("jobs", "ai", "ais"),
                                ("jobs", "section", "sections"), ("jobs", "reports_to", "jobs")):
        found += [f'"{name}" in [{table}] has {link} = "{entry[link]}", but that isn\'t in [{target}].'
                  for name, entry in org[table].items() if link in entry and str(entry[link]) not in org[target]]
    return found


# ---------- reading ----------

def _read(path):
    """A file's text, however Notepad saved it. Raises ValueError if it can't be read."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ValueError("It's missing.") from None
    except UnicodeDecodeError:
        raise ValueError("It isn't plain text.") from None
    except OSError as error:
        raise ValueError(f"It can't be opened: {error.strerror}.") from None
    if not text.strip():
        raise ValueError("It's empty.")
    return text


def _lines(text, needed):
    """Turns "name: value" lines into a dictionary."""
    facts = {}
    for line in text.split("\n"):
        name, colon, value = line.partition(":")
        if not colon:
            raise ValueError(f'This line should look like "name: value": {line[:60]!r}')
        facts[name.strip()] = value.strip()
    for name in needed:
        if not facts.get(name):
            raise ValueError(f'The "{name}:" line is missing.')
    return facts


def _read_post(path):
    named = POST_NAME.fullmatch(path.name)
    if not named:
        raise ValueError("The file's name isn't a post's name, so it's skipped. A post's name ends in .md.")
    top, gap, text = _read(path).partition("\n\n")
    facts = _lines(top, ("type", "from", "time"))
    if not gap or not text.strip():
        raise ValueError("There's no message. It goes after an empty line.")
    if facts["type"] not in (*TYPES, "reply", "close"):
        raise ValueError(f'"{facts["type"]}" isn\'t a type of post.')
    for line in ("from", "to"):
        if line in facts and not NAME.fullmatch(facts[line]):
            raise ValueError(f'The "{line}:" line isn\'t a role\'s name.')
    try:
        when = datetime.fromisoformat(facts["time"])
    except ValueError:
        raise ValueError('The "time:" line isn\'t a time.') from None
    if when.tzinfo is None:
        raise ValueError('The "time:" line needs a time zone at the end, such as -06:00.')
    # The time line stops at seconds, so the rest comes from the file's name.
    when = when.replace(microsecond=int(named[1]) * 1000)
    return Post(path.name, facts["type"], facts["from"], when, text.strip("\n"), facts.get("run"), facts.get("to"),
                facts.get("replaces"), facts.get("pinned") == "yes")


def _ignored(path):
    """Files that Macs and Windows add to folders by themselves."""
    return path.name.startswith(".") or path.name.lower() == "desktop.ini"


def _read_thread(folder):
    thread = Thread(folder.name, title=folder.name)
    where = f"threads/{folder.name}"
    try:
        facts = _lines(_read(folder / "thread.txt").strip(), ("title", "section", "from"))
        thread.title, thread.section, thread.role = facts["title"], facts["section"], facts["from"]
    except ValueError as error:
        thread.problems.append(Problem(f"{where}/thread.txt", str(error)))
    # Anything else in here might be a post that got renamed, so it's named and not ignored.
    paths = sorted(p for p in folder.glob("*") if p.name != "thread.txt" and not _ignored(p)
                   and not p.name.endswith(".tmp"))
    for path in paths:
        try:
            thread.posts.append(_read_post(path))
        except ValueError as error:
            thread.problems.append(Problem(f"{where}/{path.name}", str(error)))
    if not paths:
        thread.problems.append(Problem(where, "There are no posts in it."))
    thread.posts.sort(key=lambda post: (post.time, post.file))
    return thread


# ---------- status ----------

def _asker(posts):
    """Who the Owner is answering: the last one to message him, or else the last agent who posted."""
    agents = [p for p in posts if p.role != OWNER]
    asked = [p for p in agents if p.to == OWNER] or agents
    if asked:
        return asked[-1].role
    return next((p.to for p in reversed(posts) if p.to), None)


def _waiting_on(posts):
    his = [n for n, p in enumerate(posts) if p.role == OWNER]
    if any(p.to == OWNER for p in posts[his[-1] + 1 if his else 0:]):
        return OWNER
    for n in reversed(range(len(posts))):
        if posts[n].role != OWNER:
            return None
        if not posts[n].pinned:
            return posts[n].to or _asker(posts[:n]) or "anyone"
    return None


def _unanswered(posts):
    """What the Owner wrote since an agent last posted. Pinned posts don't need an answer."""
    since = max((n + 1 for n, p in enumerate(posts) if p.role != OWNER), default=0)
    return [p for p in posts[since:] if not p.pinned]


def _pins(thread):
    """The Owner's pinned posts that still count. A pin comes down when its thread is closed after it, or replaced."""
    if thread.status == "replaced":
        return []
    closed = max((n for n, p in enumerate(thread.posts) if p.type in CLOSING), default=0)
    return [p for p in thread.posts[closed:] if p.pinned and p.role == OWNER]


def _decisions(thread):
    return [p for p in thread.posts if p.type == "decision"]


def _work_out_status(threads):
    """Fills in the status of every thread. It's never saved, so it can't get out of date."""
    replacing = {}
    for thread in threads.values():
        for post in _decisions(thread):
            if post.replaces and post.replaces != thread.name:
                replacing.setdefault(post.replaces, []).append((post.time, thread.name))
    for thread in threads.values():
        newest, seen = thread.name, {thread.name}
        while newest in replacing and max(replacing[newest])[1] not in seen:
            newest = max(replacing[newest])[1]
            seen.add(newest)
        closed = any(post.type in CLOSING for post in thread.posts)
        # An open thread can't be replaced, so a reply only has to read its own thread. If one of its files is
        # damaged, that might be the decision, so then it can.
        if newest != thread.name and (closed or thread.problems):
            thread.status, thread.replaced_by = "replaced", newest
        elif closed:
            thread.status = "closed"
        else:
            thread.waiting_on = _waiting_on(thread.posts)
    _find_clashes(threads, replacing)


def _find_clashes(threads, replacing):
    """There are no locks, so two agents can decide at the same moment. Both decisions count until one is replaced."""
    for thread in threads.values():
        count = len(_decisions(thread))
        if thread.status == "closed" and count > 1:
            thread.clashes.append(f"It has {count} decisions, because agents decided at the same time.")
    for old, by in replacing.items():
        current = sorted({name for _, name in by if threads[name].status == "closed"})
        for name in current if len(current) > 1 else ():
            others = " and ".join(other for other in current if other != name)
            threads[name].clashes.append(f"{others} replaced {old} too, so both count.")


# ---------- writing ----------

def _one_line(text):
    return " ".join(text.split())


def _save(path, text):
    """Writes a new file under a temporary name, then renames it. Returns False if the name was taken.

    Only one program can hold the temporary name, so two can't end up with the same file.
    """
    temp = path.with_name(path.name + ".tmp")
    try:
        file = open(temp, "xb")
    except FileExistsError:
        return False
    with file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    if path.exists():
        temp.unlink()
        return False
    _retry(os.rename, temp, path)
    return True


def _retry(action, *args):
    """Windows can refuse for a moment while a virus scanner has the file open, so this tries for about 5 seconds."""
    for tries in range(9):
        try:
            return action(*args)
        except PermissionError:
            time.sleep(0.01 * 2 ** tries)
    return action(*args)


def _newest_first(threads):
    return sorted(threads, key=lambda t: t.posts[-1].time.timestamp() if t.posts else 0, reverse=True)


class Forum:
    def __init__(self, home, now=lambda: datetime.now().astimezone()):
        self.home = long_path(home)
        self.folder = self.home / "threads"
        self.now = now

    # ---------- settings ----------

    def org(self):
        org = self._toml("org.toml")
        if problems := org_problems(org):
            raise BreakroomError(f"org.toml has a problem. {problems[0]}")
        return org

    def longest_post(self):
        if not (self.home / "settings.toml").exists():
            return LONGEST_POST
        longest = self._toml("settings.toml").get("longest_post", LONGEST_POST)
        if type(longest) is not int or longest < 1:
            raise BreakroomError("settings.toml has a problem. longest_post should be a whole number, such as 1200.")
        return longest

    def run(self):
        """The current run's name, or None between runs."""
        if not (self.home / "run.json").exists():
            return None
        try:
            return _one_line(json.loads(_read(self.home / "run.json"))["name"]) or None
        except (ValueError, KeyError, TypeError, AttributeError):
            raise BreakroomError('run.json has a problem. It should look like {"name": "the run"}.') from None

    def start_run(self, name):
        """Names the run that new posts belong to. A name only works once, so two runs can't get mixed up."""
        name = _one_line(name)
        if not name or len(name) > LONGEST_TITLE:
            raise BreakroomError(f"The run's name needs 1 to {LONGEST_TITLE} characters. This one has {len(name)}.")
        if current := self.run():
            raise BreakroomError(f"The run {current!r} is still open. End it first.")
        if any(post.run == name for thread in self.threads() for post in thread.posts):
            raise BreakroomError(f"There was already a run called {name!r}. Pick a new name.")
        if not _save(self.home / "run.json", _encode(json.dumps({"name": name}))):
            raise BreakroomError("Another run is starting right now. If none is, a start stopped halfway, so delete "
                                 f"run.json and run.json.tmp in {self.home}.")
        return name

    def end_run(self):
        """Ends the run, and returns its name. It clears a broken run.json too, because that stops every post."""
        if not (self.home / "run.json").exists():
            raise BreakroomError("There's no run open.")
        try:
            name = self.run()
        except BreakroomError:
            name = None
        _retry(os.unlink, self.home / "run.json")
        return name

    def _toml(self, name):
        try:
            return tomllib.loads(_read(self.home / name))
        except ValueError as error:
            raise BreakroomError(f"{name} has a problem. {error}") from None

    # ---------- reading ----------

    def threads(self):
        """Every thread with its status, in order of its folder's name, which starts with the minute it began."""
        if not self.folder.is_dir():
            return []
        found = {f.name: _read_thread(f) for f in sorted(self.folder.iterdir())
                 if THREAD_NAME.fullmatch(f.name) and f.is_dir()}
        _work_out_status(found)
        return list(found.values())

    def thread(self, name):
        """One thread. The others only get read if one of them might replace it."""
        if THREAD_NAME.fullmatch(name) and (self.folder / name).is_dir():
            thread = _read_thread(self.folder / name)
            _work_out_status({name: thread})
            if thread.status == "open" and not thread.problems:
                return thread
        return self.read(name)["thread"]

    # Each of these also names the skipped files, because a newer decision might be in one of them.

    def read(self, name):
        threads = self.threads()
        for thread in threads:
            if thread.name == name:
                return {"thread": thread, "skipped": self.skipped(threads)}
        raise BreakroomError(f"There's no thread called {name!r}.")

    def search(self, words):
        """Threads with every one of these words in the title or a post. The replaced ones come last."""
        wanted, threads = words.casefold().split(), self.threads()
        if not wanted:
            raise BreakroomError("Say what to look for.")
        found = []
        for thread in _newest_first(threads):
            text = "\n".join([thread.title, *(post.text for post in thread.posts)]).casefold()
            if all(word in text for word in wanted):
                found.append(thread)
        return {"threads": sorted(found, key=lambda t: t.status == "replaced"), "skipped": self.skipped(threads)}

    def summary(self):
        """What someone new needs first. Pins and unanswered messages are pairs of a thread and a post."""
        threads = self.threads()
        newest = _newest_first(threads)
        opened = [t for t in newest if t.status == "open"]
        decisions = [t for t in newest if t.status == "closed" and _decisions(t)]
        return {
            "pinned": [(t, post) for t in newest for post in _pins(t)],
            "unanswered": self.inbox(newest),
            "waiting_on_owner": [t for t in opened if t.waiting_on == OWNER],
            "open": [t for t in opened if not t.waiting_on and t.posts and t.posts[0].type != "chat"],
            "decisions": sorted(decisions, key=lambda t: not t.clashes),
            "skipped": self.skipped(threads),
        }

    def inbox(self, threads=None):
        """What the Owner wrote that no agent has answered yet, as pairs of a thread and a post."""
        threads = _newest_first(self.threads()) if threads is None else threads
        return [(t, post) for t in threads if t.waiting_on not in (None, OWNER) for post in _unanswered(t.posts)]

    def skipped(self, threads):
        """Every file that couldn't be read, and anything else that isn't where a post should be."""
        return [problem for thread in threads for problem in thread.problems] + self._strays(threads)

    # ---------- posting ----------

    def start(self, role, section, type, title, message, to=None, pinned=False):
        """Starts a thread, and returns its name."""
        org, title = self.org(), _one_line(title)
        if section not in org["sections"]:
            raise BreakroomError(f"There's no section called {section!r}. Pick from: {', '.join(org['sections'])}.")
        if type not in TYPES:
            raise BreakroomError(f"A thread can't start with {type!r}. Pick from: {', '.join(TYPES)}.")
        if type == "chat" and section != WATERCOOLER:
            raise BreakroomError(f"chat only goes in the {WATERCOOLER} section.")
        if type == "chat":
            self._one_chat(role)
        if not title or len(title) > LONGEST_TITLE:
            raise BreakroomError(f"The title needs 1 to {LONGEST_TITLE} characters. This one has {len(title)}.")
        if role == OWNER and not to and not pinned:
            raise BreakroomError("Say who it's for, or pin it so everyone sees it.")
        when = self.now()
        post = self._post_text(org, role, type, message, when, to=to, pinned=pinned)
        top = _encode(f"title: {title}\nsection: {section}\nfrom: {role}\n")
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower())[:40].strip("-") or "thread"
        self.folder.mkdir(exist_ok=True)
        while True:
            folder = self.folder / f"{when:%Y%m%d-%H%M}-{secrets.token_hex(2)}-{slug}"
            temp = folder.with_name(folder.name + ".tmp")
            try:
                temp.mkdir()
            except FileExistsError:
                continue
            if not folder.exists():
                break
            temp.rmdir()
        _save(temp / "thread.txt", top)
        _save(temp / _post_name(role, when), post)
        _retry(os.rename, temp, folder)
        return folder.name

    def _one_chat(self, role):
        run = self.run()
        if not run:
            raise BreakroomError("chat is once per run, and there's no run open.")
        if any(post.type == "chat" and post.role == role and post.run == run
               for thread in self.threads() for post in thread.posts):
            raise BreakroomError(f"{role} already used its one chat for the run {run!r}.")

    def reply(self, role, thread, message, to=None, pinned=False):
        """Each of these three adds a post to an open thread, and returns the post's file name."""
        return self._add(role, thread, "reply", message, to=to, pinned=pinned)

    def decide(self, role, thread, message, replaces=None):
        return self._add(role, thread, "decision", message, replaces=replaces)

    def close(self, role, thread, reason):
        return self._add(role, thread, "close", reason)

    def _add(self, role, name, type, message, to=None, replaces=None, pinned=False):
        org, thread = self.org(), self.thread(name)
        if thread.status == "replaced":
            raise BreakroomError(f"That thread was replaced by {thread.replaced_by}. Read that one.")
        if thread.status == "closed":
            raise BreakroomError("That thread is closed. To bring it back up, start a new one.")
        if replaces == name:
            raise BreakroomError("A thread can't replace itself.")
        old = self.thread(replaces) if replaces is not None else None
        if old and old.replaced_by:
            raise BreakroomError(f"{replaces} was already replaced by {old.replaced_by}. "
                                 "Read that one, and replace it instead if it's wrong.")
        if old and old.status == "open":
            raise BreakroomError(f"{replaces} is still open, so there's nothing to replace. Decide or close it there.")
        if role == OWNER and type == "reply" and not to and not pinned:
            to = _asker(thread.posts)
            if not to:
                raise BreakroomError("Say who it's for, or pin it so everyone sees it.")
        when = self.now()
        if thread.posts:  # The clock can stand still or go back, but the new post still goes last.
            when = max(when, thread.posts[-1].time + timedelta(milliseconds=1))
        post = self._post_text(org, role, type, message, when, to=to, replaces=replaces, pinned=pinned)
        while True:
            path = self.folder / name / _post_name(role, when)
            if _save(path, post):
                return path.name

    def _post_text(self, org, role, type, message, when, to=None, replaces=None, pinned=False):
        """Checks the rules every post has to follow, and returns what goes in the file."""
        jobs, longest = org["jobs"], self.longest_post()
        if role not in jobs:
            raise BreakroomError(f"There's no role called {role!r} in org.toml.")
        message = message.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        if not message.strip():
            raise BreakroomError("The message is empty.")
        if len(message) > longest:
            raise BreakroomError(f"That's {len(message)} characters, and a post can have {longest} at most.")
        if pinned and role != OWNER:
            raise BreakroomError("Only the Owner can pin a post.")
        if to and role == OWNER and (to == OWNER or to not in jobs):
            raise BreakroomError(f"The Owner can't message {to!r}. It isn't one of the roles in org.toml.")
        if to and role != OWNER:
            if to != OWNER:
                raise BreakroomError("Agents can only message the Owner. Everyone can already read this thread.")
            if org["ais"].get(jobs[role].get("ai"), {}).get("kind") != "leader":
                raise BreakroomError("Only a leader can message the Owner. Tell your leader instead.")
        lines = {"type": type, "from": role, "time": when.isoformat(timespec="seconds"), "run": self.run(),
                 "to": to, "replaces": replaces, "pinned": "yes" if pinned else None}
        top = "".join(f"{name}: {value}\n" for name, value in lines.items() if value)
        return _encode(f"{top}\n{message}\n")

    # ---------- checking ----------

    def check(self):
        """Every problem in the forum, as a list. An empty list means nothing is broken."""
        problems, org = [], None
        for name, look in (("org.toml", self.org), ("settings.toml", self.longest_post), ("run.json", self.run)):
            try:
                found = look()
                org = found if name == "org.toml" else org
            except BreakroomError as error:
                problems.append(Problem(name, str(error)))
        threads = self.threads()
        names = {t.name: t for t in threads}
        for thread in threads:
            where = f"threads/{thread.name}"
            problems += thread.problems
            if org and thread.section and thread.section not in org["sections"]:
                problems.append(Problem(f"{where}/thread.txt", f"{thread.section!r} isn't a section in org.toml."))
            if thread.replaced_by and names[thread.replaced_by].replaced_by:
                problems.append(Problem(where, "It was replaced by a thread that it also replaces, in a circle, "
                                               "so none of them count as current."))
            problems += [Problem(where, f"{clash} To settle it, replace one with a new decision.")
                         for clash in thread.clashes]
            for post in thread.posts:
                for role in (post.role, post.to):
                    if org and role and role not in org["jobs"]:
                        problems.append(Problem(f"{where}/{post.file}", f"{role!r} isn't a role in org.toml."))
                if post.replaces and post.replaces not in names:
                    problems.append(Problem(f"{where}/{post.file}", f"It replaces {post.replaces!r}, which isn't here."))
                elif post.replaces and names[post.replaces].status == "open":
                    problems.append(Problem(f"{where}/{post.file}", f"It replaces {post.replaces}, which is still open, "
                                                                    "so it doesn't count."))
        return problems + self._strays(threads)

    def _strays(self, threads):
        """Anything that isn't a thread, and saves that never finished."""
        if self.folder.exists() and not self.folder.is_dir():
            return [Problem("threads", "It should be a folder, and it's a file.")]
        found = []
        for path in [*self.folder.glob("*"), *(p for t in threads for p in (self.folder / t.name).glob("*.tmp"))]:
            where = path.relative_to(self.home).as_posix()
            try:
                if path.name.endswith(".tmp"):
                    if time.time() - path.stat().st_mtime > 60:
                        found.append(Problem(where, "A save stopped halfway, so this was never posted. "
                                                    "Post it again if it matters, and delete this."))
                elif not _ignored(path) and not (THREAD_NAME.fullmatch(path.name) and path.is_dir()):
                    found.append(Problem(where, "It isn't a thread's folder, so it's skipped."))
            except FileNotFoundError:
                pass  # That save just finished.
        return found


def _encode(text):
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise BreakroomError("There's a broken character in it that can't be saved. Type it again.") from None


def _post_name(role, when):
    return f"{when:%Y%m%d-%H%M%S}-{when.microsecond // 1000:03}-{role}-{secrets.token_hex(2)}.md"
