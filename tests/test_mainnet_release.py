import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nee_core.protocol import CoreError
from nee_client import discovery, model
from nee_client.game_catalogue import visible_games
from nee_client.game_packages import PreviewPackages

ROOT = Path(__file__).resolve().parents[1]


class MainnetReleaseTests(unittest.TestCase):
    def test_mainnet_admits_only_the_version_named_by_the_web_catalogue(self):
        import copy
        import json
        from nee_client.game_packages import BASE_URL
        signed = json.loads((ROOT / 'tests/fixtures/mainnet-build2-manifests.json').read_bytes())['8']
        newer = copy.deepcopy(signed)
        newer['body']['version'] = '1.0.4'
        catalogue_url = BASE_URL + 'mainnet-releases.json'
        version_url = BASE_URL + 'g08/1.0.3.json'
        docs = {catalogue_url: {'8': '1.0.3'}, version_url: signed}
        with tempfile.TemporaryDirectory() as directory, patch('nee_client.game_packages.time.time', return_value=1797336000):
            prod = PreviewPackages(ROOT, base=Path(directory), environment='production')
            with patch.object(prod, 'fetch_document', side_effect=lambda url, cancel: docs[url]) as fetch:
                self.assertEqual(prod.check('8'), signed['body'])
                self.assertEqual([c.args[0] for c in fetch.call_args_list], [catalogue_url, version_url])
                prod.validate_manifest(signed['body'])
                with self.assertRaises(CoreError):
                    prod.validate_manifest(newer['body'])
                for bad_list in ({}, {'8': '../latest'}, {'8': 104}, []):
                    docs[catalogue_url] = bad_list
                    with self.assertRaises(CoreError):
                        prod.check('8')
                docs[catalogue_url] = {'8': '1.0.3'}
                docs[version_url] = newer
                with self.assertRaises(CoreError):
                    prod.check('8')
                docs[version_url] = dict(signed, signature='0'*128)
                with self.assertRaises(CoreError):
                    prod.check('8')
                self.assertEqual(prod.state('8')['manifest'], signed)

    def test_edit_one_version_to_promote_a_signed_game(self):
        import json
        import httpx
        from nee_client.game_packages import BASE_URL
        fixture = ROOT / 'tests/fixtures/blank083'
        files = {}
        for name in ('initial', 'update'):
            group = fixture / name / 'g02'
            raw = (group / 'latest.json').read_bytes()
            version = json.loads(raw)['body']['version']
            files[f'g02/{version}.json'] = raw
            files[f'g02/{version}.zip'] = (group / (version + '.zip')).read_bytes()
        files['g02/latest.json'] = raw
        files['mainnet-releases.json'] = b'{"2":"0.1.0"}'
        def serve(request):
            data = files.get(str(request.url).removeprefix(BASE_URL))
            return httpx.Response(404 if data is None else 200, content=data or b'')
        real = httpx.Client
        with tempfile.TemporaryDirectory() as directory, patch('nee_client.game_packages.time.time', return_value=1797336000), patch(
                'nee_client.game_packages.httpx.Client', side_effect=lambda **kw: real(transport=httpx.MockTransport(serve), **kw)):
            prod = PreviewPackages(ROOT, base=Path(directory)/'main', environment='production')
            test = PreviewPackages(ROOT, base=Path(directory)/'test', environment='test')
            self.assertEqual(test.check('2')['version'], '0.1.1')
            self.assertEqual(prod.check('2')['version'], '0.1.0')
            prod.install('2', prod.state('2')['manifest'])
            files['mainnet-releases.json'] = b'{"2":"0.1.1"}'
            self.assertEqual(prod.check('2')['version'], '0.1.1')
            self.assertEqual(prod.installed('2')['version'], '0.1.0')
            prod.install('2', prod.state('2')['manifest'])
            self.assertEqual(prod.installed('2')['version'], '0.1.1')
            files['mainnet-releases.json'] = b'{"2":"0.1.0"}'
            with self.assertRaises(CoreError) as error:
                prod.check('2')
            self.assertEqual(error.exception.code, 'GAME_MANIFEST_ROLLBACK')

    def test_both_pinned_bootstraps_and_confirmed_mainnet_games(self):
        pins = discovery.config()['bootstrap']
        self.assertEqual(model.defaults()['selected'], 'production')
        main = pins['production']['chain_id']
        self.assertEqual(main, 'nee-production-312b77802a6d4c06')
        self.assertEqual(pins['production']['endpoints'], ['https://neelightchain.2jp.org/main'])
        test = pins['test']['chain_id']
        self.assertNotEqual(main, test)
        settings = model.defaults()
        settings['networks']['production']['chain_id'] = main
        state = dict(environment='production', settings=settings, games=[])
        self.assertEqual(visible_games(state), [])
        def game(n, chain=main, enabled=True):
            return dict(game_id=str(n), environment='production', chain_id=chain, enabled=enabled, namespace='app')
        state['games'] = [game(1), game(2, test), game(3, enabled=False), game(8)]
        self.assertEqual([g['app_id'] for g in visible_games(state)], ['1','8'])
