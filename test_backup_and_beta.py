import io
import json
import unittest
from unittest.mock import patch, MagicMock

import mongomock  # noqa: E402
from bson.json_util import dumps as bson_dumps  # noqa: E402
from bson.objectid import ObjectId  # noqa: E402

mongo_patcher = patch('pymongo.MongoClient', mongomock.MongoClient)
mongo_patcher.start()

import webserver  # noqa: E402
from webserver import app, db  # noqa: E402


class TestBackupEndpoints(unittest.TestCase):

    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        webserver.limiter.reset()
        db.users.delete_many({})
        db.users.insert_one({'username': 'admin_backup', 'password': 'x', 'role': 'admin'})
        db.plugins.insert_one({'title': 'TestPlugin', 'url': 'https://example.com/plugin'})
        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_backup'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_backup'}))

    def tearDown(self):
        db.users.delete_many({})
        db.plugins.delete_many({})
        db.settings.delete_many({})
        db.server_categories.delete_many({})

    def test_backup_download_contains_collections_and_version(self):
        pass
        resp = self.app.get('/admin/backup/download')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('attachment', resp.headers.get('Content-Disposition', ''))
        payload = json.loads(resp.data.decode('utf-8'))
        self.assertEqual(payload['type'], 'vulcanocraft_backup')
        self.assertIn('users', payload['collections'])
        self.assertIn('plugins', payload['collections'])
        usernames = [u['username'] for u in payload['collections']['users']]
        self.assertIn('admin_backup', usernames)
        self.assertIn('software_version', payload)

    def test_backup_upload_restores_collections(self):
        pass
        backup = {
            'type': 'vulcanocraft_backup',
            'exported_at': '2026-01-01T00:00:00Z',
            'database': 'vulcanocraft',
            'software_version': {'commit': '', 'short': '', 'message': '', 'date': ''},
            'collections': {
                'plugins': [{'title': 'RestoredPlugin', 'url': 'https://example.com/restored'}],
                'settings': [{'_id': 'app_settings', 'registration_enabled': False}],
            }
        }
        db.plugins.delete_many({})
        resp = self.app.post('/admin/backup/upload', data={
            'backup_file': (io.BytesIO(json.dumps(backup).encode('utf-8')), 'backup.json'),
            'restore_version': 'false',
        }, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data['success'])
        self.assertFalse(data['version_restored'])
        self.assertEqual(data['restored_collections'].get('plugins'), 1)
        restored = db.plugins.find_one({'title': 'RestoredPlugin'})
        self.assertIsNotNone(restored)
        settings = db.settings.find_one({'_id': 'app_settings'})
        self.assertIsNotNone(settings)
        self.assertEqual(settings.get('registration_enabled'), False)

    def test_backup_upload_keeps_objectids(self):
        pass
        oid = ObjectId()
        backup = {
            'type': 'vulcanocraft_backup',
            'collections': {
                'plugins': [{'_id': oid, 'title': 'OidPlugin'}],
            }
        }
        resp = self.app.post('/admin/backup/upload', data={
            'backup_file': (io.BytesIO(bson_dumps(backup).encode('utf-8')), 'backup.json'),
            'restore_version': 'false',
        }, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        restored = db.plugins.find_one({'title': 'OidPlugin'})
        self.assertIsNotNone(restored)
        self.assertEqual(restored['_id'], oid)

    def test_backup_upload_rejects_invalid_file(self):
        pass
        resp = self.app.post('/admin/backup/upload', data={
            'backup_file': (io.BytesIO(b'{"not": "a backup"}'), 'backup.json'),
        }, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 400)

    def test_backup_upload_requires_file(self):
        pass
        resp = self.app.post('/admin/backup/upload', data={}, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 400)

    def test_backup_requires_admin(self):
        fresh_client = app.test_client()
        fresh_client.testing = True
        resp = fresh_client.get('/admin/backup/download')
        self.assertIn(resp.status_code, (401, 403))


if __name__ == '__main__':
    unittest.main()


class TestBetaEndpoints(unittest.TestCase):

    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True
        webserver.limiter.reset()
        db.users.delete_many({})
        db.users.insert_one({'username': 'admin_beta', 'password': 'x', 'role': 'admin'})
        with self.app.session_transaction() as sess:
            sess['user'] = 'admin_beta'
            sess['uid'] = webserver.account_id(db.users.find_one({'username': 'admin_beta'}))

    def tearDown(self):
        db.users.delete_many({})

    def test_beta_prs_list(self):
        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.json.return_value = [{
            'number': 150,
            'title': 'Some feature',
            'user': {'login': 'someone'},
            'head': {'label': 'someone:branch', 'sha': 'abc123def4567890'},
            'updated_at': '2026-01-01T00:00:00Z',
        }]
        with patch.object(webserver.requests, 'get', return_value=fake_response) as mock_get:
            resp = self.app.get('/admin/beta/prs')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(len(data['prs']), 1)
        self.assertEqual(data['prs'][0]['number'], 150)
        self.assertEqual(data['prs'][0]['head_sha'], 'abc123def4567890')
        self.assertIn('/pulls', mock_get.call_args[0][0])

    def test_beta_pr_commits_list(self):
        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.json.return_value = [{
            'sha': 'def456abc7890123',
            'commit': {
                'message': 'Add feature\n\nLong description',
                'author': {'name': 'Someone', 'date': '2026-01-01T00:00:00Z'},
                'committer': {'name': 'Someone', 'date': '2026-01-01T00:00:00Z'},
            },
        }]
        with patch.object(webserver.requests, 'get', return_value=fake_response) as mock_get:
            resp = self.app.get('/admin/beta/prs/150/commits')
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(len(data['commits']), 1)
        self.assertEqual(data['commits'][0]['sha'], 'def456abc7890123')
        self.assertEqual(data['commits'][0]['message'], 'Add feature')
        self.assertIn('/pulls/150/commits', mock_get.call_args[0][0])

    def test_beta_prs_handles_github_error(self):
        fake_response = MagicMock()
        fake_response.status_code = 500
        with patch.object(webserver.requests, 'get', return_value=fake_response):
            resp = self.app.get('/admin/beta/prs')
        self.assertEqual(resp.status_code, 502)
