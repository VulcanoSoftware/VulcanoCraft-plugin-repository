"""Appearance preferences per account, and the filters of the admin plugin list."""
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import mongomock
from bson import Decimal128

mongo_patcher = patch('pymongo.MongoClient', mongomock.MongoClient)
mongo_patcher.start()

import webserver  # noqa: E402
from webserver import app, db  # noqa: E402

ROOT = Path(__file__).parent
LANGUAGES = ['nl', 'en', 'de', 'fr', 'el', 'es', 'it', 'pt', 'pl', 'tr']


class Base(unittest.TestCase):
    def setUp(self):
        self.app = app.test_client()
        db.users.delete_many({})
        db.plugins.delete_many({})
        db.users.insert_many([
            {'username': 'admin', 'password': 'x', 'role': 'admin'},
            {'username': 'bob', 'password': 'x', 'role': 'user'},
        ])
        self.addCleanup(db.users.delete_many, {})
        self.addCleanup(db.plugins.delete_many, {})

    def login(self, username):
        with self.app.session_transaction() as sess:
            sess['user'] = username
            sess['uid'] = webserver.account_id(db.users.find_one({'username': username}))


class TestPreferences(Base):
    def save(self, prefs, user='bob', **extra):
        account = db.users.find_one({'username': user})
        return self.app.post('/api/user/preferences', json={
            'account_id': webserver.account_id(account) if account else None, 'preferences': prefs, **extra})

    def test_saved_per_account(self):
        self.login('bob')
        self.assertIsNone(self.app.get('/auth-status').get_json()['preferences'])
        self.assertEqual(self.save({'theme': 'nether', 'font_size': 120}).status_code, 200)
        self.assertEqual(self.save({'animations': False}).status_code, 200)
        prefs = self.app.get('/auth-status').get_json()['preferences']
        self.assertEqual((prefs['theme'], prefs['font_size'], prefs['animations']), ('nether', 120, False))
        self.assertEqual(prefs['font'], 'default')
        self.login('admin')
        self.assertIsNone(self.app.get('/auth-status').get_json()['preferences'])

    def test_requires_login(self):
        self.assertEqual(self.save({'theme': 'nether'}).status_code, 401)

    def test_invalid_values_change_nothing(self):
        self.login('bob')
        for bad in [{}, [], 'x', {'theme': 'nope'}, {'theme': {'$ne': 1}}, {'font_size': 1000},
                    {'font_size': '100'}, {'animations': 1}, {'role': 'admin'}, {'$set': {}},
                    {'theme': 'nether', 'font': '"; }'}]:
            self.assertEqual(self.save(bad).status_code, 400, bad)
        bob = db.users.find_one({'username': 'bob'})
        self.assertNotIn('preferences', bob)
        self.assertEqual(bob['role'], 'user')

    def test_only_for_the_account_that_chose(self):
        self.login('admin')
        self.assertEqual(self.save({'theme': 'nether'}, user='bob').status_code, 409)
        self.assertEqual(self.save({'theme': 'nether'}, user=None).status_code, 409)
        self.assertEqual(db.users.count_documents({'preferences': {'$exists': True}}), 0)

    def test_first_save_does_not_overwrite(self):
        self.login('bob')
        self.assertEqual(self.save({'theme': 'end'}, only_if_empty=True).status_code, 200)
        self.assertEqual(self.save({'theme': 'light'}, only_if_empty=True).status_code, 409)
        self.assertEqual(db.users.find_one({'username': 'bob'})['preferences'], {'theme': 'end'})

    def test_unknown_stored_values_fall_back(self):
        prefs = webserver.clean_preferences({'theme': 'removed', 'font': 'inter', 'other': 1})
        self.assertEqual((prefs['theme'], prefs['font']), ('vulcano', 'inter'))
        self.assertEqual(set(prefs), set(webserver.PREFERENCE_CHOICES))

    def test_front_end_knows_the_same_choices(self):
        css = (ROOT / 'css/appearance.css').read_text(encoding='utf-8')
        core = (ROOT / 'js/appearance-init.js').read_text(encoding='utf-8')
        panel = (ROOT / 'js/app/appearance.js').read_text(encoding='utf-8')
        choices = webserver.PREFERENCE_CHOICES
        self.assertEqual(set(re.findall(r'html\[data-theme="([\w-]+)"\] \{\n  --ap-page', css)), set(choices['theme'][1:]))
        self.assertEqual(set(re.findall(r'html\[data-accent="([\w-]+)"\] \{', css)), set(choices['accent'][1:]))
        self.assertEqual(set(re.findall(r"'([\w-]+)': \{ family", core)), set(choices['font'][1:]))
        self.assertEqual(set(re.findall(r"\{ id: '([\w-]+)'", panel)), set(choices['theme']))
        admin = (ROOT / 'components/admin/admin.html').read_text(encoding='utf-8')
        sort_list = admin.split('id="pluginSort"')[1].split('</select>')[0]
        self.assertEqual(set(re.findall(r'value="(\w+)"', sort_list)), set(choices['admin_plugins_sort']))

    def test_all_languages_have_the_new_texts(self):
        texts = {lang: json.loads((ROOT / f'lang/{lang}.json').read_text(encoding='utf-8')) for lang in LANGUAGES}
        keys = {k for k in texts['nl'] if k.startswith(('appearance.', 'admin.filter_', 'admin.sort_', 'admin.all_'))}
        self.assertGreater(len(keys), 40)
        for lang, items in texts.items():
            self.assertEqual({k for k in keys if not items.get(k)}, set(), lang)


class TestSessionBelongsToOneAccount(Base):
    def setUp(self):
        super().setUp()
        webserver.limiter.reset()

    def register_and_login(self, client):
        account = {'username': 'carol', 'password': 'a-strong-password'}
        self.assertEqual(client.post('/register', json=account).status_code, 200)
        self.assertEqual(client.post('/login', json=account).status_code, 200)

    def test_old_session_does_not_work_on_a_new_account_with_the_same_name(self):
        self.register_and_login(self.app)
        self.assertTrue(self.app.get('/auth-status').get_json()['logged_in'])
        db.users.delete_one({'username': 'carol'})

        other = app.test_client()
        self.register_and_login(other)
        self.assertEqual(self.app.post('/api/user/language', json={'language': 'fr'}).status_code, 401)
        self.assertEqual(self.app.get('/auth-status').get_json(), {
            'logged_in': False, 'username': None, 'account_id': None, 'role': 'user', 'language': 'nl', 'preferences': None})
        self.assertEqual(other.post('/api/user/language', json={'language': 'fr'}).status_code, 200)

    def test_new_admin_does_not_give_an_old_session_rights(self):
        self.login('admin')
        self.assertEqual(self.app.get('/admin/plugins').status_code, 200)
        db.users.delete_one({'username': 'admin'})
        db.users.insert_one({'username': 'admin', 'password': 'x', 'role': 'admin'})
        self.assertEqual(self.app.get('/admin/plugins').status_code, 403)

    def test_write_does_not_reach_an_account_that_replaced_this_one(self):
        self.login('bob')
        checked = webserver.get_current_user

        def replaced_after_check():
            user = checked()
            db.users.delete_one({'username': 'bob'})
            db.users.insert_one({'username': 'bob', 'password': 'x', 'role': 'user'})
            return user

        for path, body in (
                ('/api/user/preferences', {'preferences': {'theme': 'end'}}),
                ('/api/user/language', {'language': 'fr'}),
                ('/api/user/discord_webhook', {'webhook_url': 'https://example.com'})):
            with self.subTest(path), patch.object(webserver, 'get_current_user', replaced_after_check):
                self.login('bob')
                body['account_id'] = webserver.account_id(db.users.find_one({'username': 'bob'}))
                self.assertEqual(self.app.post(path, json=body).status_code, 404)
                self.assertEqual(set(db.users.find_one({'username': 'bob'})), {'_id', 'username', 'password', 'role'})

    def test_account_id_keeps_its_type(self):
        db.users.insert_one({'_id': '42', 'username': 'dave', 'password': 'x', 'role': 'user'})
        self.login('dave')
        self.assertTrue(self.app.get('/auth-status').get_json()['logged_in'])
        db.users.delete_one({'username': 'dave'})
        db.users.insert_one({'_id': 42, 'username': 'dave', 'password': 'x', 'role': 'admin'})
        self.assertFalse(self.app.get('/auth-status').get_json()['logged_in'])

    def test_unusual_restored_account_id_can_save(self):
        db.users.insert_one({'_id': True, 'username': 'dave', 'password': 'x', 'role': 'user'})
        self.login('dave')
        self.assertEqual(self.app.post('/api/user/preferences', json={
            'account_id': 'true', 'preferences': {'theme': 'end'}}).status_code, 200)
        self.assertEqual(self.app.post('/api/user/language', json={'language': 'fr'}).status_code, 200)
        self.assertEqual(db.users.find_one({'username': 'dave'})['language'], 'fr')

    def test_decimal_account_id_is_matched_with_its_type(self):
        # MongoDB finds Decimal128("42") equal to 42, so the type must be in the filter.
        account = {'_id': Decimal128('42'), 'username': 'dave'}
        expected = {'username': 'dave', '_id': {'$eq': Decimal128('42'), '$type': 'decimal'}}
        with app.test_request_context():
            webserver.start_session(account)
            self.assertEqual(webserver.session_user_filter(), expected)
        self.assertEqual(webserver._selected_user_filter('dave', webserver.account_id(account)), expected)

    def test_database_failure_is_not_a_logout(self):
        self.login('bob')
        with patch.object(webserver, 'db') as broken:
            broken.users.find_one.side_effect = ConnectionError('down')
            self.assertEqual(self.app.get('/auth-status').status_code, 503)
            self.assertEqual(self.app.post('/api/user/preferences', json={}).status_code, 503)
        self.assertTrue(self.app.get('/auth-status').get_json()['logged_in'])

    def test_session_without_account_id_must_log_in_again(self):
        with self.app.session_transaction() as sess:
            sess['user'] = 'admin'
        self.assertEqual(self.app.get('/admin/plugins').status_code, 403)
        self.assertFalse(self.app.get('/auth-status').get_json()['logged_in'])


class TestAdminPluginActions(Base):
    URL = 'https://modrinth.com/plugin/shared'

    def setUp(self):
        super().setUp()
        db.plugins.insert_many([{'url': self.URL, 'title': 'Old', 'author': 'x', **owner}
                                for owner in ({'owner': 'bob'}, {'owner': 'admin'}, {}, {'owner': 5}, {'owner': ['bob']})])
        self.login('admin')

    def titles(self):
        return [(p.get('owner'), p['title']) for p in db.plugins.find({'url': self.URL})]

    def test_edit_only_changes_the_selected_owner(self):
        body = {'title': 'New', 'author': 'y'}
        path = f'/admin/plugins/{quote(self.URL, safe="")}/details'
        self.assertEqual(self.app.post(path, json=body).status_code, 400)
        self.assertEqual(self.app.post(f'{path}?owner=nobody', json=body).status_code, 404)
        self.assertEqual(self.app.post(f'{path}?owner=bob', json=body).status_code, 200)
        self.assertEqual(self.titles(), [('bob', 'New'), ('admin', 'Old'), (None, 'Old'), (5, 'Old'), (['bob'], 'Old')])

    def test_delete_only_removes_the_selected_owner(self):
        path = f'/admin/plugins/{quote(self.URL, safe="")}'
        self.assertEqual(self.app.delete(path).status_code, 400)
        self.assertEqual(self.app.delete(f'{path}?owner=bob').status_code, 200)
        self.assertEqual([owner for owner, _ in self.titles()], ['admin', None, 5, ['bob']])
        # Without a usable owner the list shows none.
        self.assertEqual(self.app.delete(f'{path}?owner=').status_code, 200)
        self.assertEqual([owner for owner, _ in self.titles()], ['admin'])


class TestAdminPluginFilters(Base):
    def setUp(self):
        super().setUp()
        db.plugins.insert_many([
            {'title': 'Beta', 'author': 'zed', 'owner': 'bob', 'url': 'https://modrinth.com/plugin/beta',
             'category': 'Lobby', 'categories': ['Lobby', 'Survival'], 'loaders': ['paper'], 'versions': '1.20 1.21',
             'pinned_entries': [{'category': 'Lobby', 'version': '2.0 (1.20)'}]},
            {'title': 'alpha', 'author': 'Amy', 'owner': 'admin', 'url': 'https://github.com/a/alpha',
             'category': 'Survival', 'loaders': [], 'versions': '1.21', 'pinned_version': '1.0 (1.21)'},
            {'title': 'Gamma', 'author': 'amy', 'owner': 'bob', 'url': 'https://example.com/g', 'versions': None},
        ])
        self.login('admin')

    def titles(self, **params):
        resp = self.app.get('/admin/plugins', query_string=params)
        self.assertEqual(resp.status_code, 200)
        return [p['title'] for p in resp.get_json()['plugins']]

    def test_filters(self):
        cases = [
            ({'category': 'Survival'}, ['alpha', 'Beta']),
            ({'no_category': '1'}, ['Gamma']),
            ({'owner': 'bob'}, ['Beta', 'Gamma']),
            ({'platform': 'github'}, ['alpha']),
            ({'platform': 'unknown'}, ['Gamma']),
            ({'loader': 'paper'}, ['Beta']),
            ({'no_loader': '1'}, ['alpha', 'Gamma']),
            ({'version': '1.21'}, ['alpha', 'Beta']),
            ({'version': '1.2'}, []),
            ({'status': 'pinned'}, ['alpha', 'Beta']),
            ({'status': 'unpinned'}, ['Gamma']),
            ({'status': 'update'}, ['Beta']),
            ({'search': 'bob MODRINTH'}, ['Beta']),
            ({'search': 'amy', 'owner': 'bob'}, ['Gamma']),
        ]
        for params, expected in cases:
            with self.subTest(params=params):
                self.assertEqual(self.titles(sort='name_asc', **params), expected)

    def test_sorting(self):
        self.assertEqual(self.titles(sort='name_desc'), ['Gamma', 'Beta', 'alpha'])
        self.assertEqual(self.titles(sort='author_asc'), ['alpha', 'Gamma', 'Beta'])
        self.assertEqual(self.titles(sort='owner_asc'), ['alpha', 'Beta', 'Gamma'])
        # Without a category: last in both directions.
        self.assertEqual(self.titles(sort='category_asc'), ['Beta', 'alpha', 'Gamma'])
        self.assertEqual(self.titles(sort='category_desc'), ['alpha', 'Beta', 'Gamma'])

    def test_counts_cover_all_plugins(self):
        data = self.app.get('/admin/plugins', query_string={'owner': 'admin', 'per_page': 1, 'page': 9}).get_json()
        self.assertEqual((data['total'], data['total_all'], data['page']), (1, 3, 1))
        self.assertEqual(data['facets']['categories'], {'Lobby': 1, 'Survival': 2})
        self.assertEqual((data['facets']['no_category'], data['facets']['no_loader']), (1, 2))
        self.assertEqual(data['facets']['owners'], {'admin': 1, 'bob': 2})

    def test_one_broken_plugin_does_not_block_the_list(self):
        db.plugins.insert_one({
            'title': 5, 'author': ['x'], 'owner': 'bob', 'url': 'https://example.com/broken', 'versions': 1.2,
            'category': {'a': 1}, 'categories': [{'b': 2}, 'Lobby'], 'loaders': [{'c': 3}, 'paper'],
            'pinned_version': {'d': 4}, 'pinned_entries': 'x'})
        for sort in ('name_asc', 'author_asc', 'category_desc'):
            self.assertEqual(len(self.titles(sort=sort, search='')), 4)
        self.assertEqual(self.titles(loader='paper', category='Lobby', sort='name_asc'), ['', 'Beta'])

    def test_absurd_version_does_not_block_the_list(self):
        db.plugins.insert_one({'title': 'Huge', 'owner': 'bob', 'url': 'https://example.com/huge',
                               'versions': '9' * 5000, 'pinned_version': f"1.0 ({'8' * 5000})"})
        self.assertIn('Huge', self.titles(status='update', sort='name_asc'))

    def test_add_plugin_keeps_only_text_loaders(self):
        self.app.post('/add_plugin', json={'plugin_data': {
            'url': 'https://example.com/new', 'title': 'New', 'loaders': [{'x': 1}, 'paper', None]}})
        self.assertEqual(db.plugins.find_one({'url': 'https://example.com/new'})['loaders'], ['paper'])
        self.assertEqual(self.app.get('/api/plugins/public').status_code, 200)

    def test_plain_list_and_rights_stay_the_same(self):
        self.assertEqual(len(self.app.get('/admin/plugins').get_json()), 3)
        self.login('bob')
        self.assertEqual(self.app.get('/admin/plugins?search=a').status_code, 403)


if __name__ == '__main__':
    unittest.main()
