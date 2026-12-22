import unittest
from argon2 import PasswordHasher
import mongomock
import sys
from unittest.mock import patch, MagicMock, call

mongo_patcher = patch('pymongo.MongoClient', mongomock.MongoClient)
mongo_patcher.start()

import webserver
from webserver import app, hash_password, verify_password, db

# Legacy ongezouten SHA-256 van het wachtwoord "password" (vaste fixture).
LEGACY_PASSWORD = "password"
LEGACY_STYLE_HASH = "5e884898da28047151d0e56f8dc6292773603d0d6aabbdd62a11ef721d1542d8"


class TestAuthArgon2(unittest.TestCase):

    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        webserver.limiter.reset()

    def test_argon2_hash_and_verify(self):
        password = "MySecurePassword123!"
        hashed = hash_password(password)

        self.assertTrue(hashed.startswith("$argon2"))

        is_valid, needs_rehash = verify_password(hashed, password)
        self.assertTrue(is_valid)
        self.assertFalse(needs_rehash)

        is_valid_wrong, _ = verify_password(hashed, "WrongPassword")
        self.assertFalse(is_valid_wrong)

    def test_legacy_sha256_hash_is_rejected(self):
        """Ongezouten legacy SHA-256-hashes worden niet meer geaccepteerd, ook niet met het juiste wachtwoord."""
        self.assertEqual(verify_password(LEGACY_STYLE_HASH, LEGACY_PASSWORD), (False, False))
        self.assertEqual(verify_password(LEGACY_STYLE_HASH, "WrongPassword"), (False, False))

    def test_invalid_and_empty_passwords(self):
        self.assertEqual(verify_password(None, "pass"), (False, False))
        self.assertEqual(verify_password("", "pass"), (False, False))
        self.assertEqual(verify_password("some_hash", ""), (False, False))

    def test_register_and_login_argon2(self):
        db.users.delete_many({"username": "testuser_argon2"})

        reg_resp = self.app.post('/register', json={
            'username': 'testuser_argon2',
            'password': 'Password123!'
        })
        self.assertEqual(reg_resp.status_code, 200)

        user = db.users.find_one({"username": "testuser_argon2"})
        self.assertIsNotNone(user)
        self.assertTrue(user['password'].startswith("$argon2"))

        login_resp = self.app.post('/login', json={
            'username': 'testuser_argon2',
            'password': 'Password123!'
        })
        self.assertEqual(login_resp.status_code, 200)

        db.users.delete_many({"username": "testuser_argon2"})

    def test_legacy_user_login_rejected(self):
        db.users.delete_many({"username": "legacy_user"})
        db.users.insert_one({
            'username': 'legacy_user',
            'password': LEGACY_STYLE_HASH,
            'role': 'user'
        })

        login_resp = self.app.post('/login', json={
            'username': 'legacy_user',
            'password': LEGACY_PASSWORD
        })
        self.assertEqual(login_resp.status_code, 401)

        # De opgeslagen hash wordt niet stilletjes aangepast.
        user_after = db.users.find_one({"username": "legacy_user"})
        self.assertEqual(user_after['password'], LEGACY_STYLE_HASH)

        db.users.delete_many({"username": "legacy_user"})

    def test_admin_legacy_login_rejected(self):
        db.users.delete_many({"username": "admin_legacy"})
        db.users.insert_one({
            'username': 'admin_legacy',
            'password': LEGACY_STYLE_HASH,
            'role': 'admin'
        })

        login_resp = self.app.post('/admin/login', json={
            'username': 'admin_legacy',
            'password': LEGACY_PASSWORD
        })
        self.assertEqual(login_resp.status_code, 401)

        # De opgeslagen hash wordt niet stilletjes aangepast.
        user_after = db.users.find_one({"username": "admin_legacy"})
        self.assertEqual(user_after['password'], LEGACY_STYLE_HASH)

        db.users.delete_many({"username": "admin_legacy"})

    def test_change_password(self):
        db.users.delete_many({"username": "change_pass_user"})

        password = "OldPassword123!"
        hashed = hash_password(password)

        db.users.insert_one({
            'username': 'change_pass_user',
            'password': hashed,
            'role': 'user'
        })

        with self.app.session_transaction() as sess:
            sess['user'] = 'change_pass_user'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'change_pass_user'}))

        resp = self.app.post('/api/change-password', json={
            'old_password': 'OldPassword123!',
            'new_password': 'NewPassword456!'
        })
        self.assertEqual(resp.status_code, 200)

        user_after = db.users.find_one({"username": "change_pass_user"})
        self.assertTrue(user_after['password'].startswith("$argon2"))

        is_valid, _ = verify_password(user_after['password'], 'NewPassword456!')
        self.assertTrue(is_valid)

        db.users.delete_many({"username": "change_pass_user"})

    def test_rate_limiting(self):
        # Perform requests to trigger rate limit (10 per minute)
        for i in range(10):
            self.app.post('/login', json={'username': 'nonexistent', 'password': 'wrong'})

        # 11th request should be rate limited
        resp = self.app.post('/login', json={'username': 'nonexistent', 'password': 'wrong'})
        self.assertEqual(resp.status_code, 429)
        data = resp.get_json()
        self.assertIn('Te veel verzoeken', data.get('error', ''))

    def test_nosql_injection_prevention(self):
        # Attempt NoSQL operator injection in username (sanitized to empty string -> 400 Bad Request)
        resp1 = self.app.post('/login', json={
            'username': {'$gt': ''},
            'password': 'somepassword'
        })
        self.assertIn(resp1.status_code, [400, 401])

        # Attempt NoSQL operator injection in password
        resp2 = self.app.post('/login', json={
            'username': 'admin',
            'password': {'$ne': None}
        })
        self.assertIn(resp2.status_code, [400, 401])

    @patch('webserver._restart_server_soon')
    @patch('subprocess.run')
    @patch('os._exit')
    def test_admin_apply_update_executes_pip_install(self, _mock_exit, mock_run, _mock_restart):
        """De apply-update endpoint voert pip install uit en meldt succes."""
        db.users.delete_many({"username": "admin_test"})
        db.users.insert_one({
            'username': 'admin_test',
            'password': hash_password('adminpass'),
            'role': 'admin'
        })

        mock_process = MagicMock()
        mock_process.returncode = 0
        mock_process.stdout = "Already up to date."
        mock_process.stderr = ""
        mock_run.return_value = mock_process

        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_test'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_test'}))

        resp = self.app.post('/admin/update/apply')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get('success'))

        expected_calls = [
            call(['git', 'stash'], capture_output=True, text=True, timeout=60),
            call(['git', 'fetch', 'origin', 'main'], capture_output=True, text=True, timeout=60),
            call(['git', 'checkout', '-B', 'main', 'origin/main'], capture_output=True, text=True, timeout=60),
            call(['git', 'reset', '--hard', 'origin/main'], capture_output=True, text=True, timeout=60),
            call([sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt'], capture_output=True, text=True, timeout=120)
        ]
        mock_run.assert_has_calls(expected_calls, any_order=False)

        db.users.delete_many({"username": "admin_test"})

    @patch('webserver._restart_server_soon')
    @patch('subprocess.run')
    @patch('os._exit')
    def test_admin_apply_beta_commit_uses_resolved_sha(self, _mock_exit, mock_run, _mock_restart):
        """Een beta-install checkt de door git geverifieerde SHA uit en weigert ongeldige invoer."""
        db.users.delete_many({"username": "admin_beta"})
        db.users.insert_one({
            'username': 'admin_beta',
            'password': hash_password('adminpass'),
            'role': 'admin'
        })
        full_sha = "e24c88d5e6489593183622146742bca77ee26aef"
        mock_process = MagicMock()
        mock_process.returncode = 0
        mock_process.stdout = full_sha + "\n"
        mock_process.stderr = ""
        mock_run.return_value = mock_process

        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_beta'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_beta'}))

        resp = self.app.post('/admin/update/apply', json={'commit': 'e24c88d', 'pr': 12})
        self.assertEqual(resp.status_code, 200)
        mock_run.assert_has_calls([
            call(['git', 'stash'], capture_output=True, text=True, timeout=60),
            call(['git', 'fetch', 'origin', 'main'], capture_output=True, text=True, timeout=60),
            call(['git', 'fetch', 'origin', 'pull/12/head'], capture_output=True, text=True, timeout=60),
            call(['git', 'rev-parse', '--verify', 'e24c88d^{commit}'], capture_output=True, text=True),
            call(['git', 'checkout', '-B', 'main', full_sha], capture_output=True, text=True, timeout=60),
            call(['git', 'reset', '--hard', full_sha], capture_output=True, text=True, timeout=60),
        ], any_order=False)

        mock_run.reset_mock()
        bad = self.app.post('/admin/update/apply', json={'commit': '--upload-pack=touch /tmp/x'})
        self.assertEqual(bad.status_code, 400)
        mock_run.assert_not_called()

        db.users.delete_many({"username": "admin_beta"})

    def test_clear_plugins_user(self):
        db.users.delete_many({"username": "user_clear"})
        db.plugins.delete_many({"owner": "user_clear"})

        db.users.insert_one({
            'username': 'user_clear',
            'password': hash_password('clearpass'),
            'role': 'user'
        })
        db.plugins.insert_one({
            'title': 'Plugin 1',
            'url': 'https://spigotmc.org/resources/1',
            'owner': 'user_clear'
        })

        with self.app.session_transaction() as sess:
            sess['user'] = 'user_clear'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'user_clear'}))

        resp = self.app.post('/api/plugins/clear')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('deleted_count'), 1)

        user_plugins = list(db.plugins.find({"owner": "user_clear"}))
        self.assertEqual(len(user_plugins), 0)

        db.users.delete_many({"username": "user_clear"})

    def test_clear_plugins_by_category(self):
        db.users.delete_many({"username": "user_cat_clear"})
        db.plugins.delete_many({"owner": "user_cat_clear"})

        db.users.insert_one({
            'username': 'user_cat_clear',
            'password': hash_password('clearpass'),
            'role': 'user'
        })
        db.plugins.insert_one({
            'title': 'Paper Only Plugin',
            'url': 'https://spigotmc.org/resources/100',
            'owner': 'user_cat_clear',
            'category': 'paper',
            'categories': ['paper']
        })
        db.plugins.insert_one({
            'title': 'Dual Category Plugin',
            'url': 'https://spigotmc.org/resources/101',
            'owner': 'user_cat_clear',
            'category': 'paper',
            'categories': ['paper', 'velocity']
        })
        db.plugins.insert_one({
            'title': 'Velocity Only Plugin',
            'url': 'https://spigotmc.org/resources/102',
            'owner': 'user_cat_clear',
            'category': 'velocity',
            'categories': ['velocity']
        })

        with self.app.session_transaction() as sess:
            sess['user'] = 'user_cat_clear'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'user_cat_clear'}))

        resp = self.app.post('/api/plugins/clear', json={'category': 'paper'})
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('deleted_count'), 2)

        remaining_plugins = list(db.plugins.find({"owner": "user_cat_clear"}))
        self.assertEqual(len(remaining_plugins), 2)
        urls = [p['url'] for p in remaining_plugins]
        self.assertNotIn('https://spigotmc.org/resources/100', urls)
        self.assertIn('https://spigotmc.org/resources/101', urls)
        self.assertIn('https://spigotmc.org/resources/102', urls)

        dual_p = db.plugins.find_one({"owner": "user_cat_clear", "url": "https://spigotmc.org/resources/101"})
        self.assertEqual(dual_p['categories'], ['velocity'])

        db.users.delete_many({"username": "user_cat_clear"})
        db.plugins.delete_many({"owner": "user_cat_clear"})

    @patch('webserver._restart_server_soon')
    @patch('subprocess.run')
    @patch('os._exit')
    def test_admin_rollback_update(self, _mock_exit, mock_run, _mock_restart):
        """De rollback endpoint rolt terug naar ORIG_HEAD/HEAD~1 en meldt succes."""
        db.users.delete_many({"username": "admin_rollback"})
        db.users.insert_one({
            'username': 'admin_rollback',
            'password': hash_password('adminpass'),
            'role': 'admin'
        })

        mock_process = MagicMock()
        mock_process.returncode = 0
        mock_process.stdout = "e24c88d5e6489593183622146742bca77ee26aef\n"
        mock_process.stderr = ""
        mock_run.return_value = mock_process

        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_rollback'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_rollback'}))

        resp = self.app.post('/admin/update/rollback')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get('success'))

        db.users.delete_many({"username": "admin_rollback"})

    def test_public_plugins_category_filtering(self):
        db.plugins.delete_many({})

        db.plugins.insert_one({
            'title': 'Plugin Category A',
            'url': 'https://spigotmc.org/resources/111',
            'category': 'Survival',
            'categories': ['Survival'],
            'versions': '1.20',
            'loaders': ['Paper']
        })
        db.plugins.insert_one({
            'title': 'Plugin Category B',
            'url': 'https://spigotmc.org/resources/222',
            'category': 'Lobby',
            'categories': ['Lobby'],
            'versions': '1.20',
            'loaders': ['Paper']
        })

        # Test filtering by category 'Survival'
        resp = self.app.get('/api/plugins/public?per_page=0&category=Survival')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(len(data['plugins']), 1)
        self.assertEqual(data['plugins'][0]['url'], 'https://spigotmc.org/resources/111')

        # Test fetching all plugins (category='')
        resp_all = self.app.get('/api/plugins/public?per_page=0&category=')
        self.assertEqual(resp_all.status_code, 200)
        data_all = resp_all.get_json()
        self.assertEqual(len(data_all['plugins']), 2)

        db.plugins.delete_many({})

    def test_admin_delete_category_deletes_plugins(self):
        db.users.delete_many({"username": "coadmin_user"})
        db.server_categories.delete_many({})
        db.plugins.delete_many({})

        db.users.insert_one({
            'username': 'coadmin_user',
            'password': hash_password('pass123'),
            'role': 'co-admin'
        })
        db.server_categories.insert_many([
            {'name': 'Survival'},
            {'name': 'Lobby'}
        ])
        db.plugins.insert_one({
            'title': 'Test Plugin 1',
            'url': 'https://spigotmc.org/resources/1111',
            'category': 'Survival',
            'categories': ['Survival', 'Lobby']
        })
        db.plugins.insert_one({
            'title': 'Test Plugin 2',
            'url': 'https://spigotmc.org/resources/2222',
            'category': 'Survival',
            'categories': ['Survival']
        })

        with self.app.session_transaction() as sess:
            sess['user'] = 'coadmin_user'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'coadmin_user'}))

        resp = self.app.delete('/admin/categories/Survival')
        self.assertEqual(resp.status_code, 200)

        p1 = db.plugins.find_one({'url': 'https://spigotmc.org/resources/1111'})
        self.assertIsNone(p1)

        p2 = db.plugins.find_one({'url': 'https://spigotmc.org/resources/2222'})
        self.assertIsNone(p2)

        db.users.delete_many({"username": "coadmin_user"})
        db.server_categories.delete_many({})
        db.plugins.delete_many({})

    def test_admin_update_category_updates_plugins(self):
        db.users.delete_many({"username": "coadmin_user"})
        db.server_categories.delete_many({})
        db.plugins.delete_many({})

        db.users.insert_one({
            'username': 'coadmin_user',
            'password': hash_password('pass123'),
            'role': 'co-admin'
        })
        db.server_categories.insert_one({'name': 'OldName'})
        db.plugins.insert_one({
            'title': 'Test Plugin',
            'url': 'https://spigotmc.org/resources/3333',
            'category': 'OldName',
            'categories': ['OldName', 'Lobby']
        })

        with self.app.session_transaction() as sess:
            sess['user'] = 'coadmin_user'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'coadmin_user'}))

        resp = self.app.put('/admin/categories/OldName', json={'new_name': 'NewName'})
        self.assertEqual(resp.status_code, 200)

        p = db.plugins.find_one({'url': 'https://spigotmc.org/resources/3333'})
        self.assertEqual(p['categories'], ['NewName', 'Lobby'])
        self.assertEqual(p['category'], 'NewName')

        db.users.delete_many({"username": "coadmin_user"})
        db.server_categories.delete_many({})
        db.plugins.delete_many({})

    def test_run_migrations_removes_orphaned_categories(self):
        db.server_categories.delete_many({})
        db.plugins.delete_many({})

        db.server_categories.insert_one({'name': 'ValidCategory'})
        db.plugins.insert_one({
            'title': 'Orphan Plugin',
            'url': 'https://spigotmc.org/resources/4444',
            'category': 'DeletedCategory',
            'categories': ['DeletedCategory', 'ValidCategory']
        })

        webserver.run_migrations()

        p = db.plugins.find_one({'url': 'https://spigotmc.org/resources/4444'})
        self.assertEqual(p['categories'], ['ValidCategory'])
        self.assertEqual(p['category'], 'ValidCategory')

        db.server_categories.delete_many({})
        db.plugins.delete_many({})

    def test_unlimited_pagination_public_and_user_api(self):
        db.plugins.delete_many({})
        db.users.delete_many({"username": "user_unlimited"})

        db.users.insert_one({
            'username': 'user_unlimited',
            'password': hash_password('pass123'),
            'role': 'user'
        })

        plugin_docs = [
            {
                'title': f'Plugin {i}',
                'url': f'https://spigotmc.org/resources/{1000 + i}',
                'owner': 'user_unlimited',
                'category': 'General',
                'categories': ['General']
            } for i in range(25)
        ]
        db.plugins.insert_many(plugin_docs)

        resp_public = self.app.get('/api/plugins/public?per_page=0')
        self.assertEqual(resp_public.status_code, 200)
        data_public = resp_public.get_json()
        self.assertEqual(len(data_public['plugins']), 25)
        self.assertEqual(data_public['total'], 25)
        self.assertEqual(data_public['total_pages'], 1)
        self.assertEqual(data_public['per_page'], 0)

        with self.app.session_transaction() as sess:
            sess['user'] = 'user_unlimited'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'user_unlimited'}))

        resp_user = self.app.get('/api/plugins?per_page=0')
        self.assertEqual(resp_user.status_code, 200)
        data_user = resp_user.get_json()
        self.assertEqual(len(data_user), 25)

        db.users.delete_many({"username": "user_unlimited"})
        db.plugins.delete_many({})

    @patch('subprocess.check_output')
    @patch('requests.get')
    def test_admin_check_update_success(self, mock_requests_get, mock_check_output):
        db.users.delete_many({"username": "admin_check_user"})
        db.users.insert_one({
            'username': 'admin_check_user',
            'password': hash_password('adminpass'),
            'role': 'admin'
        })

        mock_check_output.side_effect = [
            "3788d9e5b571ce8955bc915f29b235e63c6614b8\n", # git rev-parse HEAD
            "3788d9e5b571ce8955bc915f29b235e63c6614b8|3788d9e|Author|2026-10-20T10:00:00Z|Commit msg\n" # git log
        ]

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            'sha': '3788d9e5b571ce8955bc915f29b235e63c6614b8',
            'commit': {
                'message': 'Commit msg',
                'committer': {'date': '2026-10-20T10:00:00Z'}
            }
        }
        mock_requests_get.return_value = mock_resp

        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_check_user'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_check_user'}))

        resp = self.app.get('/admin/update/check')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNone(data.get('github_error'))
        self.assertEqual(data.get('current_commit'), '3788d9e')
        self.assertFalse(data.get('update_available'))
        self.assertIn('history', data)

        db.users.delete_many({"username": "admin_check_user"})

    @patch('subprocess.check_output')
    @patch('requests.get')
    def test_admin_check_update_rate_limit_fallback(self, mock_requests_get, mock_check_output):
        db.users.delete_many({"username": "admin_check_user2"})
        db.users.insert_one({
            'username': 'admin_check_user2',
            'password': hash_password('adminpass'),
            'role': 'admin'
        })

        mock_check_output.side_effect = [
            "3788d9e5b571ce8955bc915f29b235e63c6614b8\n", # git rev-parse HEAD
            "3788d9e5b571ce8955bc915f29b235e63c6614b8|3788d9e|Author|2026-10-20T10:00:00Z|Commit msg\n" # git log
        ]

        mock_resp = MagicMock()
        mock_resp.status_code = 403
        mock_requests_get.return_value = mock_resp

        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_check_user2'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_check_user2'}))

        resp = self.app.get('/admin/update/check')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNotNone(data.get('github_error'))
        self.assertIn('Rate Limit', data.get('github_error'))
        self.assertEqual(data.get('current_commit'), '3788d9e')
        self.assertFalse(data.get('update_available'))
        self.assertIn('history', data)

        db.users.delete_many({"username": "admin_check_user2"})

    @patch('subprocess.check_output')
    @patch('requests.get')
    def test_admin_check_update_network_exception_fallback(self, mock_requests_get, mock_check_output):
        import requests as req_mod
        db.users.delete_many({"username": "admin_check_user3"})
        db.users.insert_one({
            'username': 'admin_check_user3',
            'password': hash_password('adminpass'),
            'role': 'admin'
        })

        mock_check_output.side_effect = [
            "3788d9e5b571ce8955bc915f29b235e63c6614b8\n",
            "3788d9e5b571ce8955bc915f29b235e63c6614b8|3788d9e|Author|2026-10-20T10:00:00Z|Commit msg\n"
        ]

        mock_requests_get.side_effect = req_mod.exceptions.ConnectionError("Failed to connect")

        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_check_user3'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_check_user3'}))

        resp = self.app.get('/admin/update/check')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertIsNotNone(data.get('github_error'))
        self.assertIn('Netwerkfout', data.get('github_error'))
        self.assertEqual(data.get('current_commit'), '3788d9e')
        self.assertFalse(data.get('update_available'))

        db.users.delete_many({"username": "admin_check_user3"})

    @patch('os.getenv')
    @patch('subprocess.check_output')
    @patch('requests.get')
    def test_admin_check_update_uses_github_token(self, mock_requests_get, mock_check_output, mock_getenv):
        db.users.delete_many({"username": "admin_token_user"})
        db.users.insert_one({
            'username': 'admin_token_user',
            'password': hash_password('adminpass'),
            'role': 'admin'
        })

        def getenv_side_effect(key, default=None):
            if key in ('GITHUB_TOKEN', 'GH_TOKEN'):
                return 'ghp_testtoken123456789'
            import os
            return os.environ.get(key, default)

        mock_getenv.side_effect = getenv_side_effect

        mock_check_output.side_effect = [
            "3788d9e5b571ce8955bc915f29b235e63c6614b8\n",
            "3788d9e5b571ce8955bc915f29b235e63c6614b8|3788d9e|Author|2026-10-20T10:00:00Z|Commit msg\n"
        ]

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            'sha': '3788d9e5b571ce8955bc915f29b235e63c6614b8',
            'commit': {'message': 'msg', 'committer': {'date': '2026-10-20'}}
        }
        mock_requests_get.return_value = mock_resp

        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_token_user'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_token_user'}))

        resp = self.app.get('/admin/update/check')
        self.assertEqual(resp.status_code, 200)

        # Check that request.get was called with Bearer token header
        _, kwargs = mock_requests_get.call_args
        self.assertIn('headers', kwargs)
        self.assertEqual(kwargs['headers'].get('Authorization'), 'Bearer ghp_testtoken123456789')

        db.users.delete_many({"username": "admin_token_user"})

    def test_pin_plugin_version(self):
        db.users.delete_many({"username": "pin_owner"})
        db.users.delete_many({"username": "pin_other"})
        db.plugins.delete_many({"url": "https://spigotmc.org/resources/pin_test"})

        db.users.insert_one({
            'username': 'pin_owner',
            'password': hash_password('pass123'),
            'role': 'user'
        })
        db.users.insert_one({
            'username': 'pin_other',
            'password': hash_password('pass123'),
            'role': 'user'
        })
        db.plugins.insert_one({
            'title': 'Pin Test Plugin',
            'url': 'https://spigotmc.org/resources/pin_test',
            'owner': 'pin_owner',
            'versions': '1.18.2 1.19 1.20.1'
        })

        # Test unauthenticated request -> 401
        unauth_resp = self.app.post('/api/plugin/pin_version', json={
            'url': 'https://spigotmc.org/resources/pin_test',
            'pinned_version': '1.19'
        })
        self.assertEqual(unauth_resp.status_code, 401)

        # Test unauthorized user (not owner) -> 404 or 403
        with self.app.session_transaction() as sess:
            sess['user'] = 'pin_other'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'pin_other'}))

        other_resp = self.app.post('/api/plugin/pin_version', json={
            'url': 'https://spigotmc.org/resources/pin_test',
            'pinned_version': '1.19'
        })
        self.assertIn(other_resp.status_code, [403, 404])

        # Test owner pinning a version -> 200
        with self.app.session_transaction() as sess:
            sess['user'] = 'pin_owner'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'pin_owner'}))

        pin_resp = self.app.post('/api/plugin/pin_version', json={
            'url': 'https://spigotmc.org/resources/pin_test',
            'pinned_version': '1.19'
        })
        self.assertEqual(pin_resp.status_code, 200)
        data = pin_resp.get_json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('pinned_version'), '1.19')

        plugin_db = db.plugins.find_one({"url": "https://spigotmc.org/resources/pin_test"})
        self.assertEqual(plugin_db.get('pinned_version'), '1.19')

        # Test unpinning version (pinned_version = None or '')
        unpin_resp = self.app.post('/api/plugin/pin_version', json={
            'url': 'https://spigotmc.org/resources/pin_test',
            'pinned_version': None
        })
        self.assertEqual(unpin_resp.status_code, 200)
        plugin_db_unpinned = db.plugins.find_one({"url": "https://spigotmc.org/resources/pin_test"})
        self.assertNotIn('pinned_version', plugin_db_unpinned)

        db.users.delete_many({"username": "pin_owner"})
        db.users.delete_many({"username": "pin_other"})
        db.plugins.delete_many({"url": "https://spigotmc.org/resources/pin_test"})

if __name__ == '__main__':
    unittest.main()
