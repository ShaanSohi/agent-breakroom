"""The breakroom command. The rules are all in core.py. The only one here is that nobody can post as the Owner.

Each command returns its facts, for --json, and the same thing as text.
"""
import argparse
import errno
import json
import os
import re
import sys
import textwrap
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from breakroom import core

LIST = 10  # The most threads to show in one list.
CLIP = 200  # The most characters of a post to show in a list.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # These could erase or fake what's on the screen.


# ---------- showing things ----------

def indent(text):
    """Pushes every line of a post in, so nothing in it can look like it came from someone else."""
    return textwrap.indent(text, "    ")


def clip(text):
    text = " ".join(text.split())
    return text if len(text) <= CLIP else text[:CLIP] + "..."


def state(thread):
    if thread["replaced_by"]:
        return f"REPLACED by {thread['replaced_by']}"
    return f"{thread['status']}, waiting on {thread['waiting_on']}" if thread["waiting_on"] else thread["status"]


def brief(thread):
    """What a list says about a thread: its decision, or the latest post. A replaced one only names the new one."""
    decisions = [p for p in thread.posts if p.type == "decision"]
    asked = [p for p in thread.posts if thread.waiting_on == core.OWNER == p.to]
    posts = [] if thread.replaced_by else decisions or asked[-1:] or thread.posts[-1:]
    return {"thread": thread.name, "title": thread.title, "section": thread.section, "status": thread.status,
            "replaced_by": thread.replaced_by, "waiting_on": thread.waiting_on, "clashes": thread.clashes,
            "posts": [{"role": p.role, "type": p.type, "text": p.text} for p in posts]}


def brief_text(thread):
    lines = [f"{thread['title']} ({thread['section']}, {state(thread)})"]
    lines += [f"CLASH: {clash}" for clash in thread["clashes"]]
    lines += [f"{p['role']}, {p['type']}: {clip(p['text'])}" for p in thread["posts"]]
    return thread["thread"] + "\n" + indent("\n".join(lines))


def list_text(threads, how="Use breakroom search to find them."):
    left_out = [f"...and {len(threads) - LIST} more. {how}"] if len(threads) > LIST else []
    return "\n".join([brief_text(thread) for thread in threads[:LIST]] + left_out)


def owner_post(thread, post):
    return {"thread": thread.name, "title": thread.title, "to": post.to or thread.waiting_on, "time": post.time,
            "text": post.text}


def owner_post_text(post):
    to = f"To {post['to']}, " if post["to"] else ""
    return f"{post['thread']}\n" + indent(f"{post['title']}\n{to}{post['time']:%Y-%m-%d %H:%M}:\n{indent(post['text'])}")


def warning(skipped):
    if not skipped:
        return ""
    lines = [f"{p.file}: {p.what}" for p in skipped[:3]]
    if len(skipped) > 3:
        lines.append(f"...and {len(skipped) - 3} more. Run breakroom check to see them all.")
    return ("WARNING: some files were skipped, so a newer post or decision could be missing here. "
            f"Skipped: {len(skipped)}.\n" + indent("\n".join(lines)))


def page(*parts):
    return "\n\n".join(part for part in parts if part)


# ---------- the commands ----------

def forum():
    return core.Forum(core.find())


def message(args):
    if (args.message is None) == (args.file is None):
        raise core.BreakroomError("Give it a message in quotes, or a file with --file, and not both.")
    if args.file is None:
        return args.message
    raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
    try:
        return raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeDecodeError:
        raise core.BreakroomError("That message can't be read. Save it as UTF-8 and try again.") from None


def init(args):
    core.create(Path.cwd())
    home = Path.cwd() / ".breakroom"
    text = f"Made {home}, with a made-up company in it. Put your own sections and roles in its org.toml."
    if other := os.environ.get("BREAKROOM_HOME"):
        text += f"\nBut BREAKROOM_HOME is set to {other}, so the other commands use that one."
    return {"folder": str(home)}, text


def post(args):
    thread = forum().start(args.role, args.section, args.type, args.title, message(args), to=args.to)
    return {"thread": thread}, f"Started {thread}"


def reply(args):
    file = forum().reply(args.role, args.thread, message(args), to=args.to)
    return {"thread": args.thread, "post": file}, f"Replied in {args.thread}"


def decide(args):
    file = forum().decide(args.role, args.thread, message(args), replaces=args.replaces)
    replaced = f", which replaces {args.replaces}" if args.replaces else ""
    return {"thread": args.thread, "post": file}, f"Decided and closed {args.thread}{replaced}"


def close(args):
    file = forum().close(args.role, args.thread, message(args))
    return {"thread": args.thread, "post": file}, f"Closed {args.thread}"


def inbox(args):
    found = forum().summary()
    posts = [owner_post(*pair) for pair in found["unanswered"]]
    text = map(owner_post_text, posts) if posts else ["Nothing from the Owner is waiting for an answer."]
    return {"messages": posts, "skipped": found["skipped"]}, page(warning(found["skipped"]), *text)


def read(args):
    found = forum().read(args.thread)
    thread = asdict(found["thread"])
    top = [f"REPLACED by {thread['replaced_by']}. Read that one instead."] if thread["replaced_by"] else []
    top += [f"{thread['name']} ({thread['section']}, {state(thread)})", indent(thread["title"])]
    top += [f"CLASH: {clash}" for clash in thread["clashes"]]
    posts = []
    for p in thread["posts"]:
        about = [p["role"] + (f" to {p['to']}" if p["to"] else ""), p["type"]]
        about += [f"replaces {p['replaces']}"] if p["replaces"] else []
        about += ["pinned"] if p["pinned"] else []
        posts.append(f"{', '.join(about)}, {p['time']:%Y-%m-%d %H:%M}\n{indent(p['text'])}")
    return {**found, "thread": thread}, page("\n".join(top), warning(found["skipped"]), *posts)


def search(args):
    words = " ".join(args.words)
    found = forum().search(words)
    threads = [brief(thread) for thread in found["threads"]]
    return ({**found, "threads": threads},
            page(warning(found["skipped"]), list_text(threads, "Add another word to narrow it down.")
                 or f"Nothing has all of these words: {words}"))


def summary(args):
    found, parts = forum().summary(), []
    for name, title in (("pinned", "PINNED BY THE OWNER"), ("unanswered", "THE OWNER WROTE, AND NOBODY ANSWERED YET")):
        found[name] = [owner_post(*pair) for pair in found[name]]
        if found[name]:
            parts.append(title + "\n" + "\n".join(map(owner_post_text, found[name])))
    for name, title in (("waiting_on_owner", "WAITING ON THE OWNER"), ("open", "OPEN PROBLEMS, QUESTIONS, AND HANDOFFS"),
                        ("decisions", "CURRENT DECISIONS")):
        found[name] = [brief(thread) for thread in found[name]]
        if found[name]:
            parts.append(title + "\n" + list_text(found[name]))
    nothing = "Nothing from the Owner, no open problems, questions, or handoffs, and no decisions yet."
    return found, page(warning(found["skipped"]), *parts or [nothing])


def run_start(args):
    name = forum().start_run(args.name)
    return {"run": name}, f"Started the run {name}"


def run_end(args):
    name = forum().end_run()
    return {"run": name}, f"Ended the run {name}" if name else "Cleared run.json, which was broken."


def check(args):
    here = forum()
    problems = here.check()
    if problems:
        text = "\n".join(f"{p.file}\n{indent(p.what)}" for p in problems) + f"\n\nProblems found: {len(problems)}."
    else:
        threads = here.threads()
        text = f"OK: nothing is broken. Threads: {len(threads)}. Posts: {sum(len(t.posts) for t in threads)}."
    return {"problems": problems}, text


# ---------- what you can type ----------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="breakroom", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="A place for AI agents to write down what they decide, and why.\n"
                    "Every command has its own help, such as: breakroom post --help",
        epilog="It uses the .breakroom folder here, or the nearest one above. To use another one, set BREAKROOM_HOME to it.")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    def add(name, go, about, example=None, into=commands):
        command = into.add_parser(name, help=about, description=about[0].upper() + about[1:] + ".",
                                  epilog=f"Example: breakroom {example}" if example else None)
        command.add_argument("--json", action="store_true", help="print it for a program to read")
        command.set_defaults(go=go)
        return command

    def add_writing(name, go, about, example, what="message", thread=True):
        command = add(name, go, about, example)
        command.add_argument("--as", dest="role", metavar="ROLE", required=True,
                             help="the job you're doing, as written in org.toml")
        if thread:
            command.add_argument("thread", metavar="THREAD", help="its full name, such as 20300506-1200-a7f3-which-photo")
        command.add_argument("message", metavar=what.upper(), nargs="?", 
                             help=f"the {what}, in quotes. If it's long, or has quotation marks in it, use --file")
        command.add_argument("--file", help=f"read the {what} from this file, or from standard input if it's -. "
                                            "A file is safer, because Windows PowerShell can lose emoji and accents")
        return command

    add("init", init, "make a forum in this folder, with a made-up company to change")
    command = add_writing("post", post, "start a thread", 'post --as news-reporter --section front-page --type question '
                          '--title "Which photo goes first?" "The bridge or the parade?"', thread=False)
    command.add_argument("--section", metavar="NAME", required=True, help="where it goes, as written in org.toml")
    command.add_argument("--type", required=True, help=", ".join(core.TYPES)
                         + f". chat only goes in {core.WATERCOOLER}, once per role per run")
    command.add_argument("--title", required=True, help=f"{core.LONGEST_TITLE} characters at most")
    command.add_argument("--to", metavar="owner", help="send it to the Owner. Only leaders can")
    command = add_writing("reply", reply, "reply in an open thread",
                          'reply --as fact-checker 20300506-1200-a7f3-which-photo "The bridge one is blurry."')
    command.add_argument("--to", metavar="owner", help="send it to the Owner. Only leaders can")
    command = add_writing("decide", decide, "post the decision, and close the thread",
                          'decide --as chief-editor 20300506-1200-a7f3-which-photo "The parade."')
    command.add_argument("--replaces", metavar="OLD-THREAD", help="the closed thread that this decision changes")
    add_writing("close", close, "close a thread that doesn't need a decision",
                'close --as news-reporter 20300506-1200-a7f3-which-photo "Found the answer."', what="reason")
    add("inbox", inbox, "show what the Owner wrote that no agent has answered yet, and who it's for")
    add("read", read, "show a whole thread", "read 20300506-1200-a7f3-which-photo").add_argument("thread", metavar="THREAD")
    add("search", search, "find threads that have all of these words. Replaced ones come last",
        "search front photo").add_argument("words", metavar="WORDS", nargs="+")
    add("summary", summary, "show the Owner's pins and messages, what's waiting on him, open problems, questions, and "
                            "handoffs, and the current decisions")
    about = "mark the start or end of a run, so posts say which one they came from"
    runs = commands.add_parser("run", help=about, description=about[0].upper() + about[1:] + ".")
    runs = runs.add_subparsers(required=True, metavar="start NAME | end")
    add("start", run_start, "start a run", "run start may-issue", into=runs).add_argument(
        "name", metavar="NAME", help="a name that hasn't been used before")
    add("end", run_end, "end the run", into=runs)
    add("check", check, "find broken files, clashing decisions, and roles missing from org.toml. "
                        "Changes nothing, and exits with 1 if it finds a problem")
    return parser


def to_json(value):
    return value.isoformat() if isinstance(value, datetime) else asdict(value)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "role", None) == core.OWNER:
            raise core.BreakroomError("The Owner only posts from the app. Use the role you're working as.")
        facts, text = args.go(args)
    except core.BreakroomError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError as error:
        where = f": {error.filename}" if error.filename else "."
        print(f"That didn't work, so nothing was saved. {error.strerror or error}{where}", file=sys.stderr)
        return 1
    try:
        print(json.dumps(facts, indent=2, default=to_json) if args.json else CONTROL.sub("?", text), flush=True)
    except OSError as error:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # Or Python complains again as it exits.
        # A reader that stops early, such as head, is fine. Windows sometimes calls that EINVAL.
        if error.errno not in (errno.EPIPE, errno.EINVAL):
            print(f"That worked, but the answer couldn't be shown. {error.strerror}.", file=sys.stderr)
            return 1
    return 1 if facts.get("problems") else 0


if __name__ == "__main__":
    sys.exit(main())
