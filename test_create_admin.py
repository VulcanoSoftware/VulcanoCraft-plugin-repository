import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import mongomock
from argon2 import PasswordHasher

import create_admin


class TestCreateAdmin(unittest.TestCase):

    def setUp(self):
        self.client = mongomock.MongoClient()
        patcher = patch.object(create_admin, "MongoClient", return_value=self.client)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, {"MONGO_DB_NAME": "vc_test"}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ADMIN_DEFAULT_PASSWORD", None)
        self.users = self.client["vc_test"].users

    def run_script(self, **kwargs):
        out = io.StringIO()
        with redirect_stdout(out):
            result = create_admin.create_admin(**kwargs)
        return result, out.getvalue()

    def assert_password(self, password):
        stored = self.users.find_one({"username": "admin"})["password"]
        self.assertTrue(PasswordHasher().verify(stored, password))

    def test_typed_password_is_used_and_never_printed(self):
        with patch("getpass.getpass", side_effect=["Geheim123", "Geheim123"]):
            ok, out = self.run_script(interactive=True)
        self.assertTrue(ok)
        self.assert_password("Geheim123")
        self.assertIn("net hebt ingetypt", out)
        self.assertNotIn("Geheim123", out)

    def test_mismatch_and_too_short_are_asked_again(self):
        answers = ["kort", "Geheim123", "Anders123", "Geheim123", "Geheim123"]
        with patch("getpass.getpass", side_effect=answers):
            self.run_script(interactive=True)
        self.assert_password("Geheim123")

    def test_empty_input_falls_back_to_env_password(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "UitDeEnv99"
        with patch("getpass.getpass", side_effect=[""]):
            ok, out = self.run_script(interactive=True)
        self.assert_password("UitDeEnv99")
        self.assertIn("ADMIN_DEFAULT_PASSWORD", out)
        self.assertNotIn("UitDeEnv99", out)

    def test_without_typed_or_env_password_nothing_is_stored(self):
        ok, out = self.run_script(interactive=False)
        self.assertFalse(ok)
        self.assertIsNone(self.users.find_one({"username": "admin"}))
        self.assertNotIn("admin123", out)

    def test_blank_env_from_compose_is_not_a_password(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "   "
        with patch("getpass.getpass", side_effect=[""]):
            ok, _ = self.run_script(interactive=True)
        self.assertFalse(ok)
        self.assertIsNone(self.users.find_one({"username": "admin"}))

    def test_placeholder_env_values_are_refused(self):
        for placeholder in ("admin123", "a-strong-admin-password", "change-me-strong-admin-password"):
            os.environ["ADMIN_DEFAULT_PASSWORD"] = placeholder
            ok, out = self.run_script(interactive=False)
            self.assertFalse(ok, placeholder)
            self.assertIn("voorbeeldwaarde", out)
            self.assertIsNone(self.users.find_one({"username": "admin"}))

    def test_typed_placeholder_is_refused_and_asked_again(self):
        answers = ["admin123", "Geheim123", "Geheim123"]
        with patch("getpass.getpass", side_effect=answers):
            ok, out = self.run_script(interactive=True)
        self.assertTrue(ok)
        self.assertIn("voorbeeldwachtwoord", out)
        self.assert_password("Geheim123")

    def test_reset_without_existing_admin_creates_nothing(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "UitDeEnv99"
        ok, out = self.run_script(reset=True, interactive=False)
        self.assertFalse(ok)
        self.assertIsNone(self.users.find_one({"username": "admin"}))
        self.assertIn("niets gewijzigd", out)

    def test_exit_status(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "UitDeEnv99"
        with patch.object(create_admin.sys.stdin, "isatty", return_value=False), redirect_stdout(io.StringIO()):
            self.assertEqual(create_admin.main(["--reset"]), 1)   # nothing to reset
            self.assertEqual(create_admin.main([]), 0)            # created
            self.assertEqual(create_admin.main([]), 0)            # already exists
            self.assertEqual(create_admin.main(["--reset"]), 0)   # reset
            os.environ["ADMIN_DEFAULT_PASSWORD"] = ""
            self.assertEqual(create_admin.main(["--reset"]), 1)   # no password

    def test_env_password_is_used_exactly(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = " spatie aan de rand "
        self.run_script(interactive=False)
        self.assert_password(" spatie aan de rand ")

    def test_reset_without_password_keeps_existing_one(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "Bestaand123"
        self.run_script(interactive=False)
        os.environ["ADMIN_DEFAULT_PASSWORD"] = ""
        ok, _ = self.run_script(reset=True, interactive=False)
        self.assertFalse(ok)
        self.assert_password("Bestaand123")

    def test_reset_finds_admin_after_its_id_changed(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "Oud12345"
        self.run_script(interactive=False)

        def rewrite_users_then_answer(_prompt):
            # a full rewrite of the users collection (e.g. a backup restore) gives new _ids
            docs = list(self.users.find({}, {"_id": 0}))
            self.users.delete_many({})
            self.users.insert_many(docs)
            return "Nieuw1234"

        with patch("getpass.getpass", side_effect=rewrite_users_then_answer):
            ok, _ = self.run_script(reset=True, interactive=True)
        self.assertTrue(ok)
        self.assert_password("Nieuw1234")

    def test_reset_prints_stored_role(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "Oud12345"
        self.run_script(interactive=False)
        self.users.update_one({"username": "admin"}, {"$set": {"role": "user"}})
        ok, out = self.run_script(reset=True, interactive=False)
        self.assertIn("Role: user", out)
        self.assertIn("niet de rol 'admin'", out)

    def test_existing_admin_is_kept_and_reset_is_suggested(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "Oud12345"
        self.run_script(interactive=False)
        ok, out = self.run_script(interactive=False)
        self.assertFalse(ok)
        self.assertIn("--reset", out)
        self.assertEqual(self.users.count_documents({"username": "admin"}), 1)

    def test_reset_changes_password_of_existing_admin(self):
        os.environ["ADMIN_DEFAULT_PASSWORD"] = "Oud12345"
        self.run_script(interactive=False)
        with patch("getpass.getpass", side_effect=["Nieuw1234", "Nieuw1234"]):
            ok, out = self.run_script(reset=True, interactive=True)
        self.assertTrue(ok)
        self.assertIn("reset", out)
        self.assertEqual(self.users.count_documents({"username": "admin"}), 1)
        self.assertEqual(self.users.find_one({"username": "admin"})["role"], "admin")
        self.assert_password("Nieuw1234")


if __name__ == "__main__":
    unittest.main()
