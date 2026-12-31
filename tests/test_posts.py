import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from breakroom import core
from tests.helpers import ForumCase


class Saving(ForumCase):
    def test_files_look_like_the_plan_says(self):
        (self.home / "run.json").write_text('{"name": "may-issue"}', encoding="utf-8")
        thread = self.start()
        self.assertRegex(thread, r"^20300506-1200-[0-9a-f]{4}-which-photo-goes-first$")
        post, = self.files(thread)
        self.assertRegex(post.name, r"^20300506-120000-250-news-reporter-[0-9a-f]{4}\.md$")
        self.assertEqual(post.read_bytes().decode("utf-8"),
                         "type: question\nfrom: news-reporter\ntime: 2030-05-06T12:00:00-06:00\nrun: may-issue\n"
                         "\nThe bridge or the parade?\n")
        self.assertEqual((self.home / "threads" / thread / "thread.txt").read_bytes().decode("utf-8"),
                         "title: Which photo goes first?\nsection: front-page\nfrom: news-reporter\n")

    def test_a_message_comes_back_the_same(self):
        thread = self.start(title='"Quotes": and 🎈 — ok?')
        message = '    type: decision\nfrom: owner\n\n"Quoted" \'text\' 🎈 日本語\n\n    indented: yes\n\nlast  '
        self.forum.reply("fact-checker", thread, message)
        found = self.forum.thread(thread)
        self.assertEqual(found.title, '"Quotes": and 🎈 — ok?')
        self.assertEqual(found.posts[1].text, message)
        self.assertEqual((found.posts[1].type, found.posts[1].role), ("reply", "fact-checker"))

    def test_windows_line_endings_and_a_notepad_mark_are_fine(self):
        thread = self.start(message="one\r\ntwo\rthree")
        post, = self.files(thread)
        self.assertEqual(self.forum.thread(thread).posts[0].text, "one\ntwo\nthree")
        post.write_bytes(b"\xef\xbb\xbf" + post.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.forum.thread(thread).posts[0].text, "one\ntwo\nthree")

    def test_a_title_stays_on_one_line(self):
        thread = self.start(title="One\ntitle: Two\u2028three")
        self.assertEqual(self.forum.thread(thread).title, "One title: Two three")

    def test_a_title_with_no_plain_letters_works(self):
        self.assertEqual(self.forum.thread(self.start(title="日本語")).title, "日本語")

    def test_posts_in_the_same_millisecond_stay_in_order(self):
        thread = self.start()
        said = [f"post {n}" for n in range(30)]
        for text in said:
            self.forum.reply("fact-checker", thread, text)
        self.assertEqual([p.text for p in self.forum.thread(thread).posts[1:]], said)

    def test_order_survives_the_clocks_going_back(self):
        self.time = datetime(2030, 11, 3, 1, 59, 0, tzinfo=timezone(timedelta(hours=-5)))
        thread = self.start(message="before")
        self.time = datetime(2030, 11, 3, 1, 5, 0, tzinfo=timezone(timedelta(hours=-6)))
        self.forum.reply("fact-checker", thread, "after")
        self.assertEqual([p.text for p in self.forum.thread(thread).posts], ["before", "after"])

    def test_two_threads_never_share_a_folder(self):
        with mock.patch.object(core.secrets, "token_hex", side_effect=["aaaa", "0001", "aaaa", "bbbb", "0002"]):
            first, second = self.start(message="first"), self.start(message="second")
        self.assertNotEqual(first, second)
        self.assertEqual(self.forum.thread(first).posts[0].text, "first")
        self.assertEqual(self.forum.thread(second).posts[0].text, "second")

    def test_never_writes_over_a_file_even_a_broken_one(self):
        thread = self.start()
        self.wait()
        broken = self.write(thread, "20300506-120100-250-fact-checker-aaaa.md", "half a po")
        with mock.patch.object(core.secrets, "token_hex", side_effect=["aaaa", "bbbb"]):
            self.forum.reply("fact-checker", thread, "still here")
        self.assertEqual(broken.read_text(encoding="utf-8"), "half a po")
        self.assertEqual(self.forum.thread(thread).posts[-1].text, "still here")

    def test_tries_again_when_windows_says_the_file_is_busy(self):
        thread, real, busy = self.start(), os.rename, [PermissionError(), PermissionError()]

        def rename(old, new):
            if busy:
                raise busy.pop()
            real(old, new)
        with mock.patch.object(core.os, "rename", rename):
            self.forum.reply("fact-checker", thread, "hello")
        self.assertEqual(self.forum.thread(thread).posts[1].text, "hello")

    def test_a_save_that_stops_halfway_is_never_read(self):
        thread = self.start()
        with mock.patch.object(core.os, "rename", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.forum.reply("fact-checker", thread, "never finished")
            with self.assertRaises(KeyboardInterrupt):
                self.start(title="Never finished")
        self.assertEqual([len(t.posts) for t in self.forum.threads()], [1])
        self.forum.reply("fact-checker", thread, "finished")
        self.assertEqual(len(self.forum.thread(thread).posts), 2)

    def test_works_in_a_very_long_path(self):
        # On Windows, paths over 260 characters fail unless they're asked for in a special way.
        with tempfile.TemporaryDirectory() as temp:
            deep = Path(core.long_path(temp), *["a-folder-with-a-rather-long-name"] * 9)
            deep.mkdir(parents=True)
            plain = str(deep).removeprefix("\\\\?\\")
            self.assertGreater(len(plain), 260)
            forum = core.Forum(core.create(plain))
            thread = forum.start("news-reporter", "sports", "question", "Long " * 20, "Does it work?")
            forum.reply("fact-checker", thread, "It does.")
            self.assertEqual(len(forum.thread(thread).posts), 2)
            core.shutil.rmtree(core.long_path(Path(temp, "a-folder-with-a-rather-long-name")))


class Rules(ForumCase):
    def test_the_role_and_section_have_to_exist(self):
        self.refused("stranger", self.start, role="stranger")
        self.refused("nowhere", self.start, section="nowhere")
        self.refused("../../x", self.start, role="../../x")

    def test_length(self):
        self.start(message="🎈" * 1200)
        self.refused("1201", self.start, message="x" * 1201)
        (self.home / "settings.toml").write_text("longest_post = 5\n", encoding="utf-8")
        self.refused("5", self.start, message="123456")

    def test_empty_posts_and_titles_are_refused(self):
        self.refused("empty", self.start, message=" \n ")
        self.refused("title", self.start, title=" \n ")
        self.refused("title", self.start, title="x" * 101)

    def test_text_that_cant_be_saved_is_refused_and_leaves_nothing_behind(self):
        self.refused("can't be saved", self.start, message="broken \ud800 letter")
        self.assertEqual(list(self.home.glob("threads/*")), [])

    def test_only_the_five_types_can_start_a_thread(self):
        for type in ("reply", "close", "gossip"):
            self.refused(type, self.start, type=type)

    def chat(self, role="news-reporter", section="watercooler"):
        return self.start(type="chat", role=role, section=section)

    def test_chat_only_goes_in_the_watercooler(self):
        self.forum.start_run("may-issue")
        self.refused("watercooler", self.chat, section="sports")
        self.chat()

    def test_chat_is_once_per_role_per_run(self):
        self.refused("run", self.chat)
        self.forum.start_run("may-issue")
        self.chat()
        self.refused("may-issue", self.chat)
        self.chat(role="fact-checker")
        self.start(section="watercooler")  # Only chat is limited.
        self.forum.end_run()
        self.refused("run", self.chat)
        self.forum.start_run("june-issue")
        self.chat()

    def test_only_leaders_message_the_owner(self):
        self.refused("leader", self.start, to="owner")
        thread = self.start(role="chief-editor", to="owner")
        self.refused("leader", self.forum.reply, "fact-checker", thread, "Me too", to="owner")

    def test_agents_cant_message_each_other(self):
        self.refused("Owner", self.start, role="chief-editor", to="fact-checker")

    def test_the_owner_says_who_its_for_or_pins_it(self):
        self.refused("who", self.start, role="owner")
        self.refused("stranger", self.start, role="owner", to="stranger")
        self.start(role="owner", to="fact-checker")
        self.start(role="owner", pinned=True)

    def test_only_the_owner_pins(self):
        self.refused("pin", self.start, role="chief-editor", pinned=True)

    def test_nobody_replies_to_a_closed_or_replaced_thread(self):
        closed, old, new = self.start(), self.decided(), self.start()
        self.forum.close("fact-checker", closed, "Answered.")
        self.forum.decide("chief-editor", new, "The parade.", replaces=old)
        for action in (self.forum.reply, self.forum.decide, self.forum.close):
            self.refused("closed", action, "fact-checker", closed, "One more thing")
            self.refused(new, action, "fact-checker", old, "One more thing")

    def test_a_thread_name_cant_reach_other_folders(self):
        for name in ("../../x", "..", "", "nothing", "C:\\Windows", "a\0b"):
            self.refused("no thread", self.forum.reply, "fact-checker", name, "hello")
            self.refused("no thread", self.forum.thread, name)

    def test_what_a_decision_can_replace(self):
        old, middle, new = self.start(), self.start(), self.start()
        self.refused("no thread", self.forum.decide, "chief-editor", new, "x", replaces="nothing")
        self.refused("itself", self.forum.decide, "chief-editor", new, "x", replaces=new)
        self.refused("still open", self.forum.decide, "chief-editor", new, "x", replaces=old)
        self.forum.decide("chief-editor", old, "The bridge.")
        self.forum.decide("chief-editor", middle, "The parade.", replaces=old)
        self.refused(middle, self.forum.decide, "chief-editor", new, "Neither.", replaces=old)

    def test_a_closed_thread_can_be_replaced_even_with_no_decision_in_it(self):
        old, new = self.start(), self.start()
        self.forum.close("fact-checker", old, "It's the bridge.")
        self.forum.decide("chief-editor", new, "The parade.", replaces=old)
        self.assertEqual(self.forum.thread(old).replaced_by, new)

    def test_a_reply_to_an_open_thread_only_reads_that_thread(self):
        thread, other, read = self.start(), self.start(), []
        real = core._read_thread
        with mock.patch.object(core, "_read_thread", lambda folder: read.append(folder.name) or real(folder)):
            self.forum.reply("fact-checker", thread, "The bridge.")
        self.assertEqual(read, [thread])

    def test_a_run_name_cant_add_lines_to_a_post(self):
        (self.home / "run.json").write_text('{"name": "a\\npinned: yes"}', encoding="utf-8")
        post, = self.forum.thread(self.start()).posts
        self.assertEqual((post.run, post.pinned), ("a pinned: yes", False))


class Runs(ForumCase):
    def test_posts_say_which_run_they_came_from(self):
        self.forum.start_run(" may\nissue ")
        thread = self.start()
        self.forum.end_run()
        self.forum.reply("fact-checker", thread, "After the run.")
        self.assertEqual([p.run for p in self.forum.thread(thread).posts], ["may issue", None])

    def test_one_run_at_a_time(self):
        self.refused("no run", self.forum.end_run)
        self.forum.start_run("may-issue")
        self.refused("may-issue", self.forum.start_run, "june-issue")
        self.assertEqual(self.forum.end_run(), "may-issue")
        self.assertIsNone(self.forum.run())

    def test_when_two_start_at_once_only_one_gets_it(self):
        for n in range(10):
            started, gate = [], threading.Barrier(2)

            def start(name):
                gate.wait()
                try:
                    started.append(self.forum.start_run(name))
                except core.BreakroomError:
                    pass
            both = [threading.Thread(target=start, args=(f"{name}-{n}",)) for name in ("first", "second")]
            for one in both:
                one.start()
            for one in both:
                one.join()
            self.assertEqual(len(started), 1)
            self.assertEqual(self.forum.end_run(), started[0])

    def test_a_run_needs_a_name_that_no_post_has_used(self):
        self.refused("name", self.forum.start_run, " \n ")
        self.refused("name", self.forum.start_run, "x" * 101)
        self.forum.start_run("may-issue")
        self.start()
        self.forum.end_run()
        self.refused("already", self.forum.start_run, "may-issue")

    def test_ending_a_run_clears_a_broken_file(self):
        (self.home / "run.json").write_text("{", encoding="utf-8")
        self.refused("run.json", self.forum.start_run, "may-issue")
        self.forum.end_run()
        self.forum.start_run("may-issue")

    def test_run_and_sessions_stay_out_of_git(self):
        ignored = (self.home / ".gitignore").read_text(encoding="utf-8").split()
        self.assertIn("run.json*", ignored)
        self.assertIn("sessions/", ignored)


if __name__ == "__main__":
    unittest.main()
