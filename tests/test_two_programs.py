"""Two real programs post 500 times each at the same moment, as the same role, which is the easiest way to clash.

This is the slowest test here, at under a minute.
"""
import subprocess
import sys
import unittest
from pathlib import Path

from breakroom import core
from tests.helpers import ForumCase

ROOT = Path(__file__).resolve().parent.parent
EACH = 500
NAMES = ("first", "second")


class TwoPrograms(ForumCase):
    def post_together(self, thread):
        programs = [subprocess.Popen([sys.executable, "-m", "tests.poster", str(self.home), name, str(EACH), thread],
                                     cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                    for name in NAMES]
        for program in programs:
            self.assertEqual(program.stdout.readline(), "ready\n")
        for program in programs:
            program.stdin.write("go\n")
            program.stdin.flush()
        while any(program.poll() is None for program in programs):
            self.assertEqual(self.forum.check(), [], "check complained about a save that was still going")
        for program in programs:
            program.communicate()
        self.assertEqual([program.returncode for program in programs], [0, 0])

    def test_in_one_thread(self):
        thread = self.start()
        self.post_together(thread)
        said = [p.text for p in self.forum.thread(thread).posts[1:]]
        self.assertEqual(len(said), 2 * EACH)
        for name in NAMES:
            self.assertEqual([text for text in said if text.startswith(name)], [f"{name} {n} 🎈" for n in range(EACH)])
        self.assertEqual(self.forum.check(), [])

    def test_in_new_threads(self):
        self.post_together("new")
        said = sorted(t.posts[0].text for t in self.forum.threads())
        self.assertEqual(said, sorted(f"{name} {n} 🎈" for name in NAMES for n in range(EACH)))
        self.assertEqual(self.forum.check(), [])


if __name__ == "__main__":
    unittest.main()
