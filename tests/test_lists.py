"""What agents see when they look for something: search, the inbox, and the summary."""
import unittest

from tests.helpers import ForumCase


class Lists(ForumCase):
    def names(self, threads):
        return [t.name for t in threads]

    def replace(self, old, message="The parade.", **more):
        self.wait()
        new = self.start(**more)
        self.forum.decide("chief-editor", new, message, replaces=old)
        return new


class Search(Lists):
    def search(self, words):
        return self.names(self.forum.search(words)["threads"])

    def test_finds_every_word_in_titles_and_posts_in_any_order(self):
        thread = self.start(title="Front photo", message="The BRIDGE?")
        self.start(title="Front photo", message="The parade?")
        self.forum.reply("fact-checker", thread, "Too blurry. Straße")
        for words in ("bridge", "photo blurry", "BLUR front", "strasse"):
            self.assertEqual(self.search(words), [thread], words)
        self.assertEqual(self.search("bridge parade"), [])
        self.refused("look for", self.search, "  ")

    def test_newest_first_and_replaced_ones_last(self):
        old = self.decided()
        self.wait()
        quiet = self.start()
        new = self.replace(old)
        self.assertEqual(self.search("photo"), [new, quiet, old])
        self.forum.reply("fact-checker", quiet, "Still here.")
        self.wait()
        self.forum.reply("fact-checker", quiet, "Still here.")
        self.assertEqual(self.search("photo"), [quiet, new, old])


class Inbox(Lists):
    def inbox(self):
        return [(thread.name, post.to, post.text) for thread, post in self.forum.inbox()]

    def test_shows_what_he_wrote_until_an_agent_answers(self):
        thread = self.start(role="chief-editor", to="owner")
        self.assertEqual(self.inbox(), [])
        self.forum.reply("owner", thread, "The parade.")
        self.forum.reply("owner", thread, "Crop it.")
        self.assertEqual(self.inbox(), [(thread, "chief-editor", "The parade."), (thread, "chief-editor", "Crop it.")])
        self.forum.reply("chief-editor", thread, "On it.")
        self.assertEqual(self.inbox(), [])

    def test_closing_answers_it_and_pins_never_wait(self):
        thread = self.start(role="owner", to="fact-checker")
        self.forum.reply("owner", thread, "Read this, everyone.", pinned=True)
        self.start(role="owner", pinned=True)
        self.assertEqual(self.inbox(), [(thread, "fact-checker", "The bridge or the parade?")])
        self.forum.close("fact-checker", thread, "Done.")
        self.assertEqual(self.inbox(), [])


class Summary(Lists):
    def summary(self):
        found = self.forum.summary()
        for name in ("pinned", "unanswered"):
            found[name] = [post.text for _, post in found[name]]
        for name in ("waiting_on_owner", "open", "decisions"):
            found[name] = self.names(found[name])
        return {name: value for name, value in found.items() if value}

    def test_an_empty_forum(self):
        self.assertEqual(self.summary(), {})

    def test_each_thread_goes_where_it_belongs(self):
        question, problem = self.start(), self.start(type="problem")
        handoff = self.start(type="handoff")
        self.forum.start_run("may-issue")
        self.start(type="chat", section="watercooler")
        self.forum.close("fact-checker", self.start(), "Never mind.")
        decision = self.decided()
        asked = self.start(role="chief-editor", type="handoff", to="owner")
        told = self.start(role="owner", to="fact-checker", message="Check the caption.")
        pinned = self.start(role="owner", pinned=True, type="handoff", message="No clowns.")
        found = self.summary()
        self.assertEqual(set(found.pop("open")), {question, problem, handoff, pinned})
        self.assertEqual(found, {"pinned": ["No clowns."], "unanswered": ["Check the caption."],
                                 "waiting_on_owner": [asked], "decisions": [decision]})
        self.forum.reply("fact-checker", told, "Fixed it.")
        self.assertEqual(set(self.summary()["open"]), {question, problem, handoff, pinned, told})

    def test_a_replaced_decision_is_never_current(self):
        old = self.decided()
        new = self.replace(old)
        self.assertEqual(self.summary(), {"decisions": [new]})
        newest = self.replace(new)
        self.assertEqual(self.summary(), {"decisions": [newest]})

    def test_a_pin_stays_until_its_thread_is_closed_after_it_or_replaced(self):
        thread = self.start(role="owner", pinned=True, message="No clowns.")
        self.forum.reply("fact-checker", thread, "Got it.")
        self.assertEqual(self.summary()["pinned"], ["No clowns."])
        self.forum.close("fact-checker", thread, "The clown left.")
        self.assertNotIn("pinned", self.summary())
        decision = self.start(role="owner", type="decision", pinned=True, message="Never clowns.")
        self.assertEqual(self.summary()["pinned"], ["Never clowns."])
        self.replace(decision)
        self.assertNotIn("pinned", self.summary())

    def test_an_agent_cant_pin_by_writing_the_file_itself(self):
        thread = self.start()
        post, = self.files(thread)
        post.write_text(post.read_text(encoding="utf-8").replace("\n\n", "\npinned: yes\n\n", 1), encoding="utf-8")
        self.assertNotIn("pinned", self.summary())


class Skipped(Lists):
    def test_a_damaged_decision_is_named_everywhere_the_old_one_could_look_current(self):
        old = self.decided()
        new = self.replace(old)
        looks = (self.forum.summary, lambda: self.forum.search("photo"), lambda: self.forum.read(old))
        for look in looks:
            self.assertEqual(look()["skipped"], [])
        post = self.files(new)[1]
        for damage in (lambda: post.write_bytes(b""), lambda: post.rename(post.with_name(post.name + ".txt"))):
            damage()
            for look in looks:
                self.assertIn(post.name, str(look()["skipped"]))

    def test_a_renamed_thread_is_named_too(self):
        thread = self.home / "threads" / self.decided()
        thread.rename(thread.with_name("old " + thread.name))
        self.assertEqual([p.file for p in self.forum.summary()["skipped"]], [f"threads/old {thread.name}"])


if __name__ == "__main__":
    unittest.main()
