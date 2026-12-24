import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.join(ROOT, 'js', 'app', 'pin-versions.js')

VERSIONS = [
    '2.0.0-beta.2 (1.21.4)',
    '2.0.0 (1.21.4)',
    '2.0.0 (1.21.10)',
    '1.10.0 (1.20.1)',
    '1.9.0 (1.8.8)',
    '1.9.0 (1.20.1)',
    '1.9.0 (1.19)',
    '0.5',
]


@unittest.skipUnless(shutil.which('node'), 'node is niet geinstalleerd')
class PinVersionFiltersTestCase(unittest.TestCase):
    """Zoeken, filteren en sorteren in de pin version modal (js/app/pin-versions.js)."""

    def run_js(self, expression):
        with open(MODULE, encoding='utf-8') as f:
            source = f.read()
        script = f'{source}\nconst groups = groupVersions({json.dumps(VERSIONS)});\nconsole.log(JSON.stringify({expression}));'
        result = subprocess.run(['node', '--input-type=module', '-'], input=script,
                                capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def names(self, **filters):
        return self.run_js(f'filterAndSortGroups(groups, {json.dumps(filters)}).map(g => g.pluginVersion)')

    def test_default_is_newest_first_and_release_above_its_beta(self):
        self.assertEqual(self.names(), ['2.0.0', '2.0.0-beta.2', '1.10.0', '1.9.0', '0.5'])

    def test_number_with_attached_suffix_is_compared_as_number(self):
        names = ['1.9', '1.10b', '1.10', '1.10-beta', '1.11a', '1.0b3', '1.0b12']
        self.assertEqual(self.run_js(f'groupVersions({json.dumps(names)}).map(g => g.pluginVersion)'),
                         ['1.11a', '1.10', '1.10-beta', '1.10b', '1.9', '1.0b12', '1.0b3'])

    def test_game_versions_are_sorted_as_versions(self):
        self.assertEqual(self.run_js('listGameVersions(groups)'), ['1.21.10', '1.21.4', '1.20.1', '1.19', '1.8.8'])

    def test_search_matches_plugin_and_game_version(self):
        self.assertEqual(self.names(search='1.20.1'), ['1.10.0', '1.9.0'])
        self.assertEqual(self.names(search='1.9 1.20'), ['1.9.0'])
        self.assertEqual(self.names(search='1.9.0 (1.20.1)'), ['1.9.0'])
        self.assertEqual(self.names(search='BETA'), ['2.0.0-beta.2'])
        self.assertEqual(self.names(search='nope'), [])

    def test_game_version_filter_is_exact(self):
        self.assertEqual(self.names(gameVersion='1.21.4'), ['2.0.0', '2.0.0-beta.2'])
        self.assertEqual(self.names(gameVersion='1.21'), [])

    def test_release_filter(self):
        self.assertEqual(self.names(release='pre'), ['2.0.0-beta.2'])
        self.assertEqual(self.names(release='stable', gameVersion='1.21.4'), ['2.0.0'])

    def test_pre_release_names(self):
        names = ['1.0-SNAPSHOT', '1.0-rc1', '1.0b-dev', '2.0 Alpha', '1.0-pre-release', '1.0', '1.0-bukkit', 'Presto-1.0']
        self.assertEqual(self.run_js(f'{json.dumps(names)}.map(isPreRelease)'), [True] * 5 + [False] * 3)

    def test_sorting(self):
        self.assertEqual(self.names(sort='version_asc'), ['0.5', '1.9.0', '1.10.0', '2.0.0-beta.2', '2.0.0'])
        self.assertEqual(self.names(sort='game_desc'), ['2.0.0', '2.0.0-beta.2', '1.10.0', '1.9.0', '0.5'])
        self.assertEqual(self.names(sort='game_count_desc')[:2], ['1.9.0', '2.0.0'])


if __name__ == '__main__':
    unittest.main()
