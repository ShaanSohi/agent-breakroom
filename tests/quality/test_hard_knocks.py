"""Things that go wrong around the forum: programs that die, posts that land together, and files that get renamed."""
import subprocess
import sys
import threading
import unittest
from pathlib import Path

from breakroom import core
from tests.helpers import ForumCase

ROOT = Path(__file__).resolve().parent.parent.parent
ENDLESS = """
import sys
from breakroom import core
forum = core.Forum(sys.argv[1])
while True:
    print(forum.reply("news-reporter", sys.argv[2], "x" * 1000 + " end"), flush=True)
"""


class HardKnocks(ForumCase):
    def test_a_program_killed_while_posting_loses_nothing_it_saved(self):
        thread, saved = self.start(message="first"), []
        for _ in range(5):
            program = subprocess.Popen([sys.executable, "-c", ENDLESS, str(self.home), thread], cwd=ROOT,
                                       stdout=subprocess.PIPE, text=True)
            saved += [program.stdout.readline().strip() for _ in range(3)]
            program.kill()
            saved += program.communicate()[0].split()
        posts = {p.file: p.text for p in self.forum.thread(thread).posts}
        self.assertEqual([name for name in saved if name.endswith(".md") and name not in posts], [])
        self.assertEqual([t for t in posts.values() if t != "first" and not t.endswith(" end")], [])

    def test_posts_that_land_as_a_thread_closes_are_kept_and_it_stays_closed(self):
        for _ in range(10):
            thread, saved, gate = self.start(), [], threading.Barrier(3)

            def act(action):
                gate.wait()
                try:
                    saved.append(action("chief-editor", thread, "now"))
                except core.BreakroomError:
                    pass
            workers = [threading.Thread(target=act, args=(a,))
                       for a in (self.forum.close, self.forum.decide, self.forum.reply)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            found = self.forum.thread(thread)
            self.assertLessEqual(set(saved), {p.file for p in found.posts})
            self.assertEqual(found.status, "closed")
        self.assertEqual(self.forum.check(), [])

    def test_check_names_a_post_whose_file_lost_its_ending(self):
        old, new = self.start(), self.start()
        self.forum.decide("chief-editor", old, "The bridge.")
        name = self.forum.decide("chief-editor", new, "The parade.", replaces=old)
        post = self.home / "threads" / new / name
        post.rename(post.with_name(name + ".txt"))
        self.assertIn(f"threads/{new}/{name}.txt", [p.file for p in self.forum.check()])


if __name__ == "__main__":
    unittest.main()
