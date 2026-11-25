"""Contact resolution, validation and persistence."""

import os
import tempfile
import unittest
from pathlib import Path

from crecredit import contact, errors


MESSAGE = contact.MESSAGE


class ContactTests(unittest.TestCase):
    def test_env_wins_over_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".config" / "cre-credit").mkdir(parents=True)
            (home / ".config" / "cre-credit" / "contact.txt").write_text(
                "File User <file@example.org>", encoding="utf-8"
            )
            env = {"SEC_CONTACT": "Env User <env@example.org>"}
            self.assertEqual(
                contact.resolve(env=env, home=home), "Env User <env@example.org>"
            )

    def test_placeholders_refused(self):
        for value in [
            "Your Name <you@example.com>",
            "a <test@test>",
            "",
            "   ",
        ]:
            with self.subTest(value=value):
                with self.assertRaises(errors.UserStop) as ctx:
                    contact.resolve(env={"SEC_CONTACT": value})
                self.assertEqual(ctx.exception.message, MESSAGE)

    def test_name_space_email_accepted(self):
        self.assertEqual(
            contact.resolve(env={"SEC_CONTACT": "Sample Co admin@sample.co"}),
            "Sample Co admin@sample.co",
        )
        self.assertEqual(
            contact.resolve(env={"SEC_CONTACT": "Jo Doe <jo@doe.io>"}),
            "Jo Doe <jo@doe.io>",
        )
        with self.assertRaises(errors.UserStop):
            contact.resolve(env={"SEC_CONTACT": "admin@sample.co"})

    def test_canary_accepted(self):
        self.assertEqual(
            contact.resolve(env={"SEC_CONTACT": "Canary User <canary@example.org>"}),
            "Canary User <canary@example.org>",
        )

    def test_contact_file_whitespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".config" / "cre-credit").mkdir(parents=True)
            path = home / ".config" / "cre-credit" / "contact.txt"
            path.write_text("Jo Doe <jo@doe.io>\r\n", encoding="utf-8")
            self.assertEqual(
                contact.resolve(home=home), "Jo Doe <jo@doe.io>"
            )
            path.write_text("  \n", encoding="utf-8")
            with self.assertRaises(errors.UserStop):
                contact.resolve(home=home)

    def test_save_writes_mode_0600(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            contact.save("Canary User <canary@example.org>", home)
            path = home / ".config" / "cre-credit" / "contact.txt"
            self.assertTrue(path.exists())
            self.assertEqual(
                path.read_text(encoding="utf-8"), "Canary User <canary@example.org>"
            )
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_save_creates_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            contact.save("Jo Doe <jo@doe.io>", home)
            directory = home / ".config" / "cre-credit"
            self.assertTrue(directory.is_dir())
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            path = directory / "contact.txt"
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_save_refuses_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with self.assertRaises(errors.UserStop):
                contact.save("Your Name <you@example.com>", home)


if __name__ == "__main__":
    unittest.main()
