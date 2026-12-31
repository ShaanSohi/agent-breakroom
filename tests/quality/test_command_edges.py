"""What happens around the command: a reader that stops early, a replaced thread that's newer than a
current one, and a second round with the Owner."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests.helpers import ForumCase

ROOT = Path(__file__).resolve().parent.parent.parent


class CommandEdges(ForumCase):
    def test_a_replaced_thread_comes_last_even_when_its_newer(self):
        quiet = self.start()
        self.wait()
        old = self.decided()
        self.wait()
        new = self.start()
        self.forum.decide("chief-editor", new, "The parade.", replaces=old)
        self.assertEqual([t.name for t in self.forum.search("photo")["threads"]], [new, quiet, old])

    def test_the_inbox_leaves_out_what_was_already_answered(self):
        thread = self.start(role="chief-editor", to="owner")
        self.forum.reply("owner", thread, "The parade.")
        self.forum.reply("chief-editor", thread, "Cropped or not?", to="owner")
        self.forum.reply("owner", thread, "Cropped.")
        self.assertEqual([post.text for _, post in self.forum.inbox()], ["Cropped."])

    def test_no_raw_error_when_the_reader_stops_early(self):
        """Such as: breakroom search photo --json | head -1"""
        for n in range(100):
            self.start(message="long " * 200)
        env = {**os.environ, "PYTHONPATH": str(ROOT), "BREAKROOM_HOME": str(self.home)}
        program = subprocess.Popen([sys.executable, "-m", "breakroom", "search", "photo", "--json"], cwd=ROOT, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with program.stderr:
            program.stdout.readline()
            program.stdout.close()
            said = program.stderr.read().decode("utf-8", "replace")
        program.wait()
        self.assertNotIn("Traceback", said)
        self.assertNotIn("Exception ignored", said)


if __name__ == "__main__":
    unittest.main()
