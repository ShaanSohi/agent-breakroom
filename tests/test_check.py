import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

from breakroom import core
from tests.helpers import ForumCase

ROOT = Path(__file__).resolve().parent.parent
TOP = "type: question\nfrom: news-reporter\ntime: 2030-05-06T12:30:00-06:00\n"


class Check(ForumCase):
    def found(self):
        return {p.file: p.what for p in self.forum.check()}

    def test_a_healthy_forum_has_no_problems(self):
        old, new = self.start(role="chief-editor", to="owner"), self.start()
        self.forum.decide("chief-editor", new, "The parade.", replaces=old)
        self.assertEqual(self.found(), {})

    def test_names_each_broken_post_and_still_reads_the_rest(self):
        thread = self.start()
        broken = {
            "empty": "",
            "no empty line": TOP,
            "no message": TOP + "\n \n",
            "junk": bytes(range(256)),
            "no from": TOP.replace("from: news-reporter\n", "") + "\nhi\n",
            "bad from": TOP.replace("news-reporter", "../../x") + "\nhi\n",
            "bad to": TOP + "to: a b\n\nhi\n",
            "bad type": TOP.replace("question", "gossip") + "\nhi\n",
            "bad time": TOP.replace("2030-05-06T12:30:00-06:00", "noon") + "\nhi\n",
            "no time zone": TOP.replace("-06:00", "") + "\nhi\n",
            "half a line": TOP + "ru\n\nhi\n",
        }
        names = {}
        for n, (why, text) in enumerate(broken.items()):
            names[f"threads/{thread}/" + self.write(thread, f"20300506-123000-{n:03}-news-reporter-aaaa.md", text).name] = why
        (self.home / "threads" / thread / "20300506-123000-900-news-reporter-aaaa.md").mkdir()
        names[f"threads/{thread}/20300506-123000-900-news-reporter-aaaa.md"] = "a folder"
        self.write(thread, "a copy.md", TOP + "\nhi\n")
        names[f"threads/{thread}/a copy.md"] = "bad name"
        found = self.found()
        self.assertEqual(found.keys(), names.keys())
        self.assertTrue(all(found.values()))
        self.assertEqual([found[name] for name, why in names.items() if why == "empty"], ["It's empty."])
        self.assertEqual([p.text for p in self.forum.thread(thread).posts], ["The bridge or the parade?"])
        self.assertEqual(len(self.forum.thread(thread).problems), len(names))
        self.forum.reply("fact-checker", thread, "Posting still works.")

    def test_names_a_missing_or_broken_thread_file(self):
        a, b = self.start(), self.start()
        (self.home / "threads" / a / "thread.txt").unlink()
        (self.home / "threads" / b / "thread.txt").write_text("title\n", encoding="utf-8")
        self.assertEqual(self.found().keys(), {f"threads/{a}/thread.txt", f"threads/{b}/thread.txt"})
        self.assertEqual(len(self.forum.thread(a).posts), 1)

    def test_names_folders_that_arent_threads_and_threads_with_no_posts(self):
        (self.home / "threads" / "my stuff").mkdir(parents=True)
        thread = self.start()
        self.files(thread)[0].unlink()
        self.assertEqual(self.found().keys(), {"threads/my stuff", f"threads/{thread}"})

    def test_names_anything_that_would_be_skipped(self):
        thread = self.start()
        post, = self.files(thread)
        names = {f"threads/{thread}/{name}" for name in (post.name + ".txt", post.stem + ".txt", post.stem)}
        for name in names:
            (self.home / name).write_bytes(post.read_bytes())
        for name in (f"threads/{post.name}", "threads/20300506-1200-aaaa-not-a-folder"):
            (self.home / name).write_bytes(post.read_bytes())
            names.add(name)
        for name in ("threads/.DS_Store", f"threads/{thread}/.DS_Store"):  # A Mac adds these by itself.
            (self.home / name).write_bytes(b"")
        self.assertEqual(self.found().keys(), names)

    def test_names_a_threads_file_where_the_folder_should_be(self):
        (self.home / "threads").write_bytes(b"")
        self.assertEqual(self.found().keys(), {"threads"})

    def test_names_roles_and_sections_missing_from_the_org_file(self):
        thread = self.start()
        org = self.home / "org.toml"
        org.write_text(org.read_text(encoding="utf-8").replace("news-reporter", "cartoonist")
                       .replace("front-page", "page-one"), encoding="utf-8")
        found = self.found()
        self.assertIn("news-reporter", found[f"threads/{thread}/{self.files(thread)[0].name}"])
        self.assertIn("front-page", found[f"threads/{thread}/thread.txt"])

    def test_names_a_decision_that_replaces_something_missing_or_goes_in_a_circle(self):
        a, b, c = self.start(), self.start(), self.start()
        for here, there in ((a, "20300101-0000-aaaa-gone"), (b, c), (c, b)):
            self.write(here, "20300506-130000-000-chief-editor-aaaa.md",
                       f"type: decision\nfrom: chief-editor\ntime: 2030-05-06T13:00:00-06:00\nreplaces: {there}\n\nx\n")
        found = self.found()
        self.assertIn("20300101-0000-aaaa-gone", found[f"threads/{a}/20300506-130000-000-chief-editor-aaaa.md"])
        self.assertIn("circle", found[f"threads/{b}"])
        self.assertIn("circle", found[f"threads/{c}"])

    def test_names_broken_settings_and_still_checks_the_posts(self):
        thread = self.start()
        self.write(thread, "20300506-123000-000-news-reporter-aaaa.md", "")
        (self.home / "org.toml").write_text("[jobs", encoding="utf-8")
        (self.home / "settings.toml").write_text('longest_post = "long"', encoding="utf-8")
        (self.home / "run.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.found().keys(), {"org.toml", "settings.toml", "run.json",
                                               f"threads/{thread}/20300506-123000-000-news-reporter-aaaa.md"})

    def test_names_a_save_that_never_finished_but_not_one_in_progress(self):
        thread = self.start()
        post = self.write(thread, "20300506-123000-000-news-reporter-aaaa.md.tmp", "half")
        folder = self.home / "threads" / "20300506-1200-aaaa-half.tmp"
        folder.mkdir()
        self.assertEqual(self.found(), {})
        for path in (post, folder):
            os.utime(path, (time.time() - 120,) * 2)
        self.assertEqual(self.found().keys(), {f"threads/{thread}/{post.name}", f"threads/{folder.name}"})


class CheckCommand(ForumCase):
    def run_check(self, *more, home=None, cwd=ROOT):
        env = {**os.environ, "PYTHONPATH": str(ROOT)}
        env.pop("BREAKROOM_HOME", None)
        if home:
            env["BREAKROOM_HOME"] = str(home)
        return subprocess.run([sys.executable, "-m", "breakroom", "check", *more], cwd=cwd, env=env,
                              capture_output=True, text=True, encoding="utf-8")

    def test_says_ok(self):
        self.start()
        done = self.run_check(home=self.home)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("Threads: 1. Posts: 1.", done.stdout)

    def test_names_the_broken_file_and_exits_with_an_error(self):
        thread = self.start()
        for name in ("20300506-123000-000-news-reporter-aaaa.md", "日本 🎈.md"):
            self.write(thread, name, "")
        done = self.run_check(home=self.home)
        self.assertEqual((done.returncode, done.stderr), (1, ""))
        self.assertIn(f"threads/{thread}/20300506-123000-000-news-reporter-aaaa.md", done.stdout)
        self.assertNotIn("still works", done.stdout)
        done = self.run_check("--json", home=self.home)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(json.loads(done.stdout)["problems"]), 2)

    def test_finds_the_folder_from_inside_the_project(self):
        inside = self.project / "a" / "b"
        inside.mkdir(parents=True)
        self.assertEqual(self.run_check(cwd=inside).returncode, 0)

    def test_the_setting_wins_over_the_current_folder(self):
        other = self.project / "copy"
        other.mkdir()
        core.create(other)
        (other / ".breakroom" / "org.toml").unlink()
        self.assertEqual(self.run_check(cwd=other).returncode, 1)
        self.assertEqual(self.run_check(home=self.home, cwd=other).returncode, 0)

    def test_explains_when_there_is_no_forum(self):
        for done in (self.run_check(cwd=self.project.parent), self.run_check(home=self.project)):
            self.assertEqual(done.returncode, 1)
            self.assertIn(".breakroom", done.stderr)
            self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
