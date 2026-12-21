"""User changes in the webserver touch only the user they are about, so a
password set elsewhere at the same time (create_admin.py --reset) survives."""
import unittest
from unittest.mock import patch

import os

import mongomock
from bson import ObjectId, Int64

# Set TEST_MONGO_URI (and MONGO_URI to the same throwaway server) to run these
# tests against a real MongoDB, e.g. mongo:4.4.18 as in docker-compose.yml.
REAL_MONGO = bool(os.getenv("TEST_MONGO_URI"))
if not REAL_MONGO:
    mongo_patcher = patch('pymongo.MongoClient', mongomock.MongoClient)
    mongo_patcher.start()
# mongomock does not store Int64 as a BSON long, so the long cases need a real
# server.
LONG_IDS = [Int64(42), Int64(2**40)] if REAL_MONGO else []
LONG_PAIRS = [(Int64(42), 42), (42, Int64(42)), (Int64(42), 42.0)] if REAL_MONGO else []

import webserver  # noqa: E402
from webserver import app, db, hash_password, verify_password  # noqa: E402


class TestTargetedUserWrites(unittest.TestCase):

    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        webserver.limiter.reset()
        db.users.delete_many({"username": {"$in": ["admin", "w_user", "w_other"]}})
        db.users.insert_one({"username": "admin", "password": hash_password("Admin123!"), "role": "admin"})
        self.addCleanup(db.users.delete_many, {"username": {"$in": ["admin", "w_user", "w_other"]}})

    def admin_session(self):
        with self.app.session_transaction() as sess:
            sess['user'] = 'admin'

    def assert_admin_password(self, password):
        ok, _ = verify_password(db.users.find_one({"username": "admin"})["password"], password)
        self.assertTrue(ok)

    def test_register_keeps_a_password_changed_meanwhile(self):
        stale = webserver.load_users()
        db.users.update_one({"username": "admin"}, {"$set": {"password": hash_password("Nieuw123!")}})
        with patch.object(webserver, "load_users", return_value=stale):
            resp = self.app.post('/register', json={'username': 'w_user', 'password': 'Password123!'})
        self.assertEqual(resp.status_code, 200)
        self.assert_admin_password("Nieuw123!")
        self.assertIsNotNone(db.users.find_one({"username": "w_user"}))

    def test_register_duplicate_is_refused(self):
        self.app.post('/register', json={'username': 'w_user', 'password': 'Password123!'})
        resp = self.app.post('/register', json={'username': 'w_user', 'password': 'Other123!'})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(db.users.count_documents({"username": "w_user"}), 1)

    def user_id(self, username):
        users = self.app.get('/admin/users').get_json()
        users = users['users'] if isinstance(users, dict) else users
        return next(u['id'] for u in users if u['username'] == username)

    def test_admin_delete_user_only_removes_that_user(self):
        db.users.insert_many([{"username": "w_user", "password": "x", "role": "user"},
                              {"username": "w_other", "password": "y", "role": "user"}])
        self.admin_session()
        resp = self.app.delete('/admin/users/w_user', query_string={'id': self.user_id("w_user")})
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(db.users.find_one({"username": "w_user"}))
        self.assertIsNotNone(db.users.find_one({"username": "w_other"}))
        self.assert_admin_password("Admin123!")

    def test_admin_change_role(self):
        db.users.insert_one({"username": "w_user", "password": "x", "role": "user"})
        self.admin_session()
        resp = self.app.post('/admin/users/w_user/role', json={'role': 'co-admin', 'id': self.user_id("w_user")})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(db.users.find_one({"username": "w_user"})["role"], "co-admin")

    def test_admin_actions_need_a_valid_id(self):
        db.users.insert_one({"username": "w_user", "password": "x", "role": "user"})
        self.admin_session()
        self.assertEqual(self.app.post('/admin/users/w_user/role', json={'role': 'admin'}).status_code, 400)
        self.assertEqual(self.app.post('/admin/users/w_user/role', json={'role': 'admin', 'id': 'nope'}).status_code, 400)
        # No query operators or regexes in place of an id.
        for bad in ['{"$ne": null}', '{"$regex": ".*"}', '["x"]', 'true', 'null']:
            resp = self.app.post('/admin/users/w_user/role', json={'role': 'admin', 'id': bad})
            self.assertEqual(resp.status_code, 400, bad)
            self.assertEqual(self.app.delete('/admin/users/w_user', query_string={'id': bad}).status_code, 400, bad)
        self.assertEqual(self.app.delete('/admin/users/w_user').status_code, 400)
        self.assertEqual(db.users.find_one({"username": "w_user"})["role"], "user")

    def test_restored_accounts_keep_their_id_type(self):
        # Older backups can hold string or number ids, also ones that look
        # like an ObjectId; restore keeps them as they are.
        for stored in ["legacy-user", "0123456789abcdef01234567", 42, 42.5] + LONG_IDS:
            with self.subTest(stored=stored):
                db.users.delete_many({"username": "w_user"})
                db.users.insert_one({"_id": stored, "username": "w_user", "password": "x", "role": "user"})
                self.admin_session()
                selected = self.user_id("w_user")
                resp = self.app.post('/admin/users/w_user/role', json={'role': 'co-admin', 'id': selected})
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(db.users.find_one({"_id": stored})["role"], "co-admin")
                resp = self.app.delete('/admin/users/w_user', query_string={'id': selected})
                self.assertEqual(resp.status_code, 200)
                self.assertIsNone(db.users.find_one({"_id": stored}))

    def test_stale_selection_across_id_types(self):
        # A restored string id that looks like an ObjectId must not hit a
        # new account whose ObjectId has the same hex value, and the other
        # way round. MongoDB compares numbers by value, so 42 and 42.0 must
        # not be taken for the same account either.
        hex_id = "0123456789abcdef01234567"
        for old_id, new_id in [(hex_id, ObjectId(hex_id)), (ObjectId(hex_id), hex_id), (42, "42"), (42, 42.0), (42.0, 42)] + LONG_PAIRS:
            with self.subTest(old=old_id, new=new_id):
                db.users.delete_many({"username": "w_user"})
                db.users.insert_one({"_id": old_id, "username": "w_user", "password": "x", "role": "user"})
                self.admin_session()
                stale_id = self.user_id("w_user")
                db.users.delete_one({"_id": old_id})
                db.users.insert_one({"_id": new_id, "username": "w_user", "password": "x", "role": "user"})
                resp = self.app.post('/admin/users/w_user/role', json={'role': 'admin', 'id': stale_id})
                self.assertEqual(resp.status_code, 409)
                resp = self.app.delete('/admin/users/w_user', query_string={'id': stale_id})
                self.assertEqual(resp.status_code, 409)
                self.assertEqual(db.users.find_one({"_id": new_id})["role"], "user")

    def test_stale_selection_does_not_touch_a_new_account_with_that_name(self):
        db.users.insert_one({"username": "w_user", "password": "x", "role": "user"})
        self.admin_session()
        stale_id = self.user_id("w_user")
        # The account is deleted and someone registers the same name again.
        db.users.delete_one({"username": "w_user"})
        self.app.post('/register', json={'username': 'w_user', 'password': 'Password123!'})
        resp = self.app.post('/admin/users/w_user/role', json={'role': 'admin', 'id': stale_id})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(db.users.find_one({"username": "w_user"})["role"], "user")
        resp = self.app.delete('/admin/users/w_user', query_string={'id': stale_id})
        self.assertEqual(resp.status_code, 409)
        self.assertIsNotNone(db.users.find_one({"username": "w_user"}))

    def test_change_password_does_not_overwrite_a_newer_password(self):
        old_hash = hash_password("Oud12345!")
        db.users.insert_one({"username": "w_user", "password": old_hash, "role": "user"})
        with self.app.session_transaction() as sess:
            sess['user'] = 'w_user'
        # The request read the user before a reset elsewhere replaced the hash.
        stale = [{"username": "w_user", "password": old_hash, "role": "user"}]
        db.users.update_one({"username": "w_user"}, {"$set": {"password": hash_password("Reset123!")}})
        with patch.object(webserver, "load_users", return_value=stale):
            resp = self.app.post('/api/change-password',
                                 json={'old_password': 'Oud12345!', 'new_password': 'Nieuw12345!'})
        self.assertEqual(resp.status_code, 409)
        ok, _ = verify_password(db.users.find_one({"username": "w_user"})["password"], "Reset123!")
        self.assertTrue(ok)


if __name__ == '__main__':
    unittest.main()
