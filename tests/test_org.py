import tomllib
import unittest

from breakroom import core
from tests.helpers import ForumCase


class OrgFile(ForumCase):
    def org(self):
        return tomllib.loads((self.home / "org.toml").read_text(encoding="utf-8"))

    def test_the_example_company_is_healthy(self):
        self.assertEqual(core.org_problems(self.org()), [])

    def test_names_every_broken_link(self):
        org = self.org()
        org["jobs"]["news-reporter"].update(ai="nobody", section="nowhere", reports_to="ghost")
        org["sections"]["sports"]["owned_by"] = "stranger"
        found = "\n".join(core.org_problems(org))
        for name in ("nobody", "nowhere", "ghost", "stranger"):
            self.assertIn(name, found)

    def test_needs_an_owner(self):
        org = self.org()
        del org["jobs"]["owner"]
        self.assertIn("owner", core.org_problems(org)[0])

    def test_refuses_a_job_name_that_could_reach_other_folders(self):
        org = self.org()
        org["jobs"]["../../x"] = {"name": "Sneaky"}
        self.assertIn("../../x", core.org_problems(org)[0])

    def test_odd_shapes_are_problems_and_not_crashes(self):
        for org in ({}, {"jobs": 5}, {"ais": {}, "sections": {}, "jobs": {"owner": "me"}},
                    {"ais": {}, "sections": {}, "jobs": {"owner": {"section": ["a"]}}}):
            self.assertTrue(core.org_problems(org), org)

    def test_posting_stops_when_the_org_file_is_broken_or_missing(self):
        (self.home / "org.toml").write_text("[jobs", encoding="utf-8")
        self.refused("org.toml", self.start)
        (self.home / "org.toml").unlink()
        self.refused("org.toml", self.start)

    def test_wont_replace_a_forum_that_is_already_there(self):
        self.refused("already", core.create, self.project)


if __name__ == "__main__":
    unittest.main()
