import unittest

from tests.helpers import ForumCase


class Status(ForumCase):
    def look(self, thread):
        found = self.forum.thread(thread)
        return found.status, found.replaced_by, found.waiting_on

    def test_open_until_a_decision(self):
        thread = self.start()
        self.assertEqual(self.look(thread), ("open", None, None))
        self.forum.reply("fact-checker", thread, "The bridge photo is blurry.")
        self.assertEqual(self.look(thread), ("open", None, None))
        self.forum.decide("chief-editor", thread, "The parade.")
        self.assertEqual(self.look(thread), ("closed", None, None))

    def test_close_closes(self):
        thread = self.start()
        self.forum.close("news-reporter", thread, "Found it myself.")
        self.assertEqual(self.look(thread), ("closed", None, None))

    def test_a_thread_can_start_with_a_decision(self):
        self.assertEqual(self.look(self.start(type="decision")), ("closed", None, None))

    def test_replaced_points_to_the_newest(self):
        first, second, third = self.start(), self.start(), self.start()
        self.forum.decide("chief-editor", first, "The bridge.")
        self.forum.decide("chief-editor", second, "The parade.", replaces=first)
        self.assertEqual(self.look(first), ("replaced", second, None))
        self.assertEqual(self.look(second), ("closed", None, None))
        self.forum.decide("chief-editor", third, "No photo.", replaces=second)
        self.assertEqual(self.look(first), ("replaced", third, None))
        self.assertEqual(self.look(second), ("replaced", third, None))

    def test_an_open_thread_doesnt_count_as_replaced(self):
        # The forum refuses to save this, so it only happens by hand. Reading one thread or all of them has to agree.
        old, new = self.start(), self.start()
        self.write(new, "20300506-130000-000-chief-editor-aaaa.md",
                   f"type: decision\nfrom: chief-editor\ntime: 2030-05-06T13:00:00-06:00\nreplaces: {old}\n\nx\n")
        self.assertEqual(self.look(old), ("open", None, None))
        self.assertEqual([t.status for t in self.forum.threads() if t.name == old], ["open"])
        self.assertIn("still open", str(self.forum.check()))

    def test_a_replaced_thread_stays_replaced_when_its_own_decision_is_damaged(self):
        old, new = self.decided(), self.start()
        self.forum.decide("chief-editor", new, "The parade.", replaces=old)
        self.files(old)[1].write_bytes(b"")
        self.assertEqual(self.look(old), ("replaced", new, None))
        self.refused(new, self.forum.reply, "fact-checker", old, "One more thing")

    def test_a_circle_doesnt_hang_and_nothing_in_it_looks_current(self):
        a, b = self.start(), self.start()
        for here, there in ((a, b), (b, a)):
            self.write(here, "20300506-130000-000-chief-editor-aaaa.md",
                       f"type: decision\nfrom: chief-editor\ntime: 2030-05-06T13:00:00-06:00\nreplaces: {there}\n\nx\n")
        self.assertEqual((self.look(a)[:2], self.look(b)[:2]), (("replaced", b), ("replaced", a)))

    def test_only_a_decision_in_another_thread_replaces(self):
        a, b = self.start(), self.start()
        for type, there in (("decision", a), ("reply", b)):
            self.write(a, f"20300506-130000-000-chief-editor-{'aaaa' if type == 'reply' else 'bbbb'}.md",
                       f"type: {type}\nfrom: chief-editor\ntime: 2030-05-06T13:00:00-06:00\nreplaces: {there}\n\nx\n")
        self.assertEqual((self.look(a)[0], self.look(b)[0]), ("closed", "open"))

    def test_a_decision_still_replaces_when_its_thread_file_is_broken(self):
        old, new = self.decided(), self.start()
        self.forum.decide("chief-editor", new, "The parade.", replaces=old)
        (self.home / "threads" / new / "thread.txt").write_bytes(b"\xff\xfe\x00")
        self.assertEqual(self.look(old), ("replaced", new, None))

    def second_decision(self, thread, replaces=""):
        """What a second agent saves when it decides in the same moment as the first."""
        self.write(thread, "20300506-130000-000-news-reporter-bbbb.md",
                   "type: decision\nfrom: news-reporter\ntime: 2030-05-06T13:00:00-06:00\n"
                   + (f"replaces: {replaces}\n" if replaces else "") + "\nThe bridge.\n")

    def clashes(self):
        return {t.name: " ".join(t.clashes) for t in self.forum.threads() if t.clashes}

    def test_two_decisions_in_one_thread_clash_until_a_new_one_replaces_them(self):
        thread, new = self.decided(), self.start()
        self.assertEqual(self.clashes(), {})
        self.second_decision(thread)
        self.assertIn("2 decisions", self.clashes()[thread])
        self.assertEqual([p.file for p in self.forum.check()], [f"threads/{thread}"])
        self.forum.decide("chief-editor", new, "The bridge, for real.", replaces=thread)
        self.assertEqual((self.clashes(), self.forum.check()), ({}, []))

    def test_two_threads_that_replace_the_same_one_clash_until_one_is_replaced(self):
        old, first, second, new = self.decided(), self.start(), self.start(), self.start()
        self.forum.decide("chief-editor", first, "The parade.", replaces=old)
        self.assertEqual(self.clashes(), {})
        self.second_decision(second, replaces=old)
        found = self.clashes()
        self.assertEqual(found.keys(), {first, second})
        self.assertIn(second, found[first])
        self.assertIn(first, found[second])
        self.assertEqual({p.file for p in self.forum.check()}, {f"threads/{first}", f"threads/{second}"})
        self.forum.decide("chief-editor", new, "The parade it is.", replaces=second)
        self.assertEqual((self.clashes(), self.forum.check()), ({}, []))


class WaitingOn(ForumCase):
    def waiting(self, thread):
        return self.forum.thread(thread).waiting_on

    def test_a_question_and_answer_with_the_owner(self):
        thread = self.start(role="chief-editor", to="owner")
        self.assertEqual(self.waiting(thread), "owner")
        self.forum.reply("fact-checker", thread, "For what it's worth, the bridge.")
        self.assertEqual(self.waiting(thread), "owner")
        answer = self.forum.reply("owner", thread, "The parade.")
        self.assertEqual(self.waiting(thread), "chief-editor")
        self.assertIn("to: chief-editor\n", (self.home / "threads" / thread / answer).read_text(encoding="utf-8"))
        self.forum.reply("chief-editor", thread, "On it.")
        self.assertIsNone(self.waiting(thread))

    def test_it_can_go_back_and_forth(self):
        thread = self.start(role="chief-editor", to="owner")
        self.forum.reply("owner", thread, "The parade.")
        self.forum.reply("chief-editor", thread, "Which one?", to="owner")
        self.assertEqual(self.waiting(thread), "owner")

    def test_the_owner_starts_it(self):
        thread = self.start(role="owner", to="fact-checker")
        self.assertEqual(self.waiting(thread), "fact-checker")
        self.forum.reply("owner", thread, "By Friday, please.")
        self.assertEqual(self.waiting(thread), "fact-checker")
        self.forum.reply("owner", thread, "Or you.", to="news-reporter")
        self.assertEqual(self.waiting(thread), "news-reporter")

    def test_closing_it_ends_the_wait(self):
        for role, to in (("chief-editor", "owner"), ("owner", "fact-checker")):
            thread = self.start(role=role, to=to)
            self.forum.close("chief-editor", thread, "Done.")
            self.assertIsNone(self.waiting(thread))

    def test_pinned_posts_wait_on_nobody(self):
        thread = self.start(role="owner", pinned=True)
        self.assertIsNone(self.waiting(thread))
        thread = self.start(role="owner", to="fact-checker")
        self.forum.reply("owner", thread, "Everyone, read this.", pinned=True)
        self.assertEqual(self.waiting(thread), "fact-checker")

    def test_a_handwritten_owner_post_with_no_name_on_it_still_waits(self):
        thread = self.start()
        self.write(thread, "20300506-130000-000-owner-aaaa.md",
                   "type: reply\nfrom: owner\ntime: 2030-05-06T13:00:00-06:00\n\nThe parade.\n")
        self.assertEqual(self.waiting(thread), "news-reporter")


if __name__ == "__main__":
    unittest.main()
