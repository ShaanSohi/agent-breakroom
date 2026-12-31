import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from breakroom import core

ROOT = Path(__file__).resolve().parent.parent
NOON = datetime(2030, 5, 6, 12, 0, 0, 250000, tzinfo=timezone(timedelta(hours=-6)))


class ForumCase(unittest.TestCase):
    """Gives each test its own forum, with the example company and a clock that only moves when told to."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.home = core.create(self.project)
        self.time = NOON
        self.forum = core.Forum(self.home, now=lambda: self.time)

    def start(self, role="news-reporter", title="Which photo goes first?", message="The bridge or the parade?",
              section="front-page", type="question", **more):
        return self.forum.start(role, section, type, title, message, **more)

    def decided(self, message="The bridge.", **more):
        """A thread that chief-editor already decided."""
        thread = self.start(**more)
        self.forum.decide("chief-editor", thread, message)
        return thread

    def wait(self, **time):
        self.time += timedelta(**(time or {"minutes": 1}))

    def files(self, thread):
        return sorted((self.home / "threads" / thread).glob("*.md"))

    def write(self, thread, name, text):
        """Puts a file in a thread by hand, the way a person or a broken program would."""
        path = self.home / "threads" / thread / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def refused(self, words, action, *args, **more):
        with self.assertRaises(core.BreakroomError) as caught:
            action(*args, **more)
        self.assertIn(words, str(caught.exception))

    def command(self, *args, home="this one", cwd=ROOT, stdin=None, stdout=subprocess.PIPE):
        """Runs the real command in its own program. home=None makes it find the forum by itself."""
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        env.pop("BREAKROOM_HOME", None)
        if home:
            env["BREAKROOM_HOME"] = str(self.home if home == "this one" else home)
        return subprocess.run([sys.executable, "-m", "breakroom", *args], cwd=cwd, env=env, input=stdin,
                              stdout=stdout, stderr=subprocess.PIPE, text=True, encoding="utf-8")
