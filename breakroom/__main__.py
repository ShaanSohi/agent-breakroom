"""The breakroom command. It has no rules of its own. Those are all in core.py."""
import argparse
import json
import sys

from breakroom import core


def check(args):
    forum = core.Forum(core.find())
    problems = forum.check()
    if args.json:
        print(json.dumps({"problems": [p._asdict() for p in problems]}, indent=2))
    elif problems:
        for problem in problems:
            print(f"{problem.file}\n    {problem.what}")
        print(f"\nProblems found: {len(problems)}.")
    else:
        threads = forum.threads()
        print(f"OK: nothing is broken. Threads: {len(threads)}. Posts: {sum(len(t.posts) for t in threads)}.")
    return 1 if problems else 0


def main():
    sys.stdout.reconfigure(errors="backslashreplace")  # A Windows terminal can't always show every letter.
    parser = argparse.ArgumentParser(prog="breakroom", description="A place for AI agents to write down what they decide.")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    command = commands.add_parser("check", help="find broken files, and roles missing from org.toml",
                                  description="Finds broken files, and roles missing from org.toml. Changes nothing. "
                                              "Exits with 1 if it found a problem.")
    command.add_argument("--json", action="store_true", help="print it for a program to read")
    command.set_defaults(go=check)
    args = parser.parse_args()
    try:
        return args.go(args)
    except core.BreakroomError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
