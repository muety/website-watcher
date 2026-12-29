import json
import os
import runpy
import shutil
import subprocess
import tempfile
import uuid
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import watcher
from adapters import SendAdapter


class NoopAdapter(SendAdapter):
    def __init__(self):
        self.calls = {
            'send': []
        }

    def send(self, data):
        self.calls['send'].append(data)
        return True

    @classmethod
    def get_parser(cls):
        pass

    @classmethod
    def get_name(cls):
        pass

    @classmethod
    def get_description(cls):
        pass


class Args:
    def __init__(self, url=None, adapter='noop', user_agent='firefox', xpath='//body', tolerance=0, jsonpath=None, ignore='', json=False):
        self.url = url if url is not None else f'https://{uuid.uuid4()}.org'
        self.adapter = adapter
        self.user_agent = user_agent
        self.xpath = xpath
        self.tolerance = tolerance
        self.jsonpath = jsonpath
        self.ignore = ignore
        self.json = json


doc1 = '''
<html>
<body>
    <div id="d1">Some text including umlauts äöü.</div>
    <div id="d2">Not changing</div>
</body>
</html>
'''

doc2 = '''
<html>
<body>
    <div id="d1">Some text including umlauts äöü (changed)</div>
    <div id="d2">Not changing</div>
</body>
</html>
'''

json_doc1 = '''
[
  {
    "userId": 1,
    "id": 1,
    "title": "sunt aut facere repellat provident occaecati excepturi optio reprehenderit",
    "body": "original body content"
  },
  {
    "userId": 1,
    "id": 2,
    "title": "qui est esse",
    "body": "this body will not change"
  }
]
'''

json_doc2 = '''
[
  {
    "userId": 1,
    "id": 1,
    "title": "sunt aut facere repellat provident occaecati excepturi optio reprehenderit",
    "body": "changed body content"
  },
  {
    "userId": 1,
    "id": 2,
    "title": "qui est esse",
    "body": "this body will not change"
  }
]
'''


class WatcherTests(unittest.TestCase):
    @patch('watcher.requests.get', autospec=True)
    @patch('adapters.SendAdapterFactory.get', autospec=True)
    def test_repeated_ignore_options(self, adapter_factory_mock, request_mock):
        adapter = adapter_factory_mock.return_value = NoopAdapter()
        request_mock.return_value.status_code = 200
        argv = ['watcher.py', '-u', 'https://example.org', '-x', '//div[@id="content"]',
                '--ignore', '//script', '//style', '-i', '//div[@class="live clock"]']
        page = ('<div id="content">Before<script>{0}</script><style>{0}</style>'
                '<div class="live clock">{0}</div>{1}</div>')

        with tempfile.TemporaryDirectory() as cache, patch('sys.argv', argv), \
                patch('tempfile.gettempdir', return_value=cache):
            for ignored, watched, count in [('1', 'After', 1), ('2', 'After', 1), ('2', 'Updated', 2)]:
                request_mock.return_value.text = page.format(ignored, watched)
                runpy.run_module('watcher', run_name='__main__')
                self.assertEqual(len(adapter.calls['send']), count)
            self.assertEqual(adapter.calls['send'][0].diff, len('BeforeAfter'))

    @unittest.skipUnless(all(shutil.which(cmd) for cmd in ('bash', 'jq', 'bc')), 'batch.sh needs bash, jq and bc')
    def test_batch_ignore_options(self):
        batch = Path(__file__).resolve().with_name('batch.sh')
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Path(tmp, 'watcher.py')
            recorder.write_text('#!/bin/bash\nprintf "%s\\n" "$@" >> args\necho >> args\n')
            recorder.chmod(0o755)
            job = {'url': 'https://example.org', 'tolerance': 0, 'xpath': '//body'}
            common = ['--ignore', '//span[@id="common clock"]']
            legacy = ['-i', '//script', '-i', '//style']
            cases = [
                ('//script;//style;', legacy),
                ('//script //style', legacy),
                (['//script', '//div[@class="live  clock"]'], ['-i', '//script', '-i', '//div[@class="live  clock"]']),
                ([], []),
            ]
            jobs = [dict(job, ignore=config) for config, _ in cases]
            Path(tmp, 'jobs.json').write_text(json.dumps(jobs))
            subprocess.run(['bash', batch, 'jobs.json', *common], cwd=tmp, check=True, capture_output=True)

            base = ['-u', job['url'], '-t', '0', '-x', '//body']
            calls = Path(tmp, 'args').read_text().strip().split('\n\n')
            self.assertEqual(len(calls), len(cases))
            for call, (config, expected) in zip(calls, cases):
                with self.subTest(config=config):
                    self.assertEqual(call.splitlines(), base + expected + common)

    @patch('watcher.requests.get', autospec=True)
    @patch('adapters.SendAdapterFactory.get', autospec=True)
    def test_ignore_change_in_different_xpath(self, adapter_factory_mock, request_mock):
        noop_adapter = NoopAdapter()

        # Set up mocks
        adapter_factory_mock.return_value = noop_adapter
        request_mock.return_value.status_code = 200
        request_mock.return_value.text = doc1

        args = Args(xpath='//div[@id="d2"]')

        # First call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)
        self.assertEqual(noop_adapter.calls['send'][0].diff, 12)  # 'A'
        self.assertEqual(noop_adapter.calls['send'][0].url, args.url)

        request_mock.return_value.text = doc2

        # Second call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)  # same as before

    @patch('watcher.requests.get', autospec=True)
    @patch('adapters.SendAdapterFactory.get', autospec=True)
    def test_detect_change_in_same_xpath(self, adapter_factory_mock, request_mock):
        noop_adapter = NoopAdapter()

        # Set up mocks
        adapter_factory_mock.return_value = noop_adapter
        request_mock.return_value.status_code = 200
        request_mock.return_value.text = doc1

        args = Args(xpath='//div[@id="d1"]')

        # First call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)
        self.assertEqual(noop_adapter.calls['send'][0].diff, 32)
        self.assertEqual(noop_adapter.calls['send'][0].url, args.url)

        request_mock.return_value.text = doc2

        # Second call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 2)
        self.assertEqual(noop_adapter.calls['send'][1].diff, 11)  # 9 new chars, minus '.', plus ' '
        self.assertEqual(noop_adapter.calls['send'][1].url, args.url)

    @patch('watcher.requests.get', autospec=True)
    @patch('adapters.SendAdapterFactory.get', autospec=True)
    def test_ignore_changes_below_tolerance(self, adapter_factory_mock, request_mock):
        noop_adapter = NoopAdapter()

        # Set up mocks
        adapter_factory_mock.return_value = noop_adapter
        request_mock.return_value.status_code = 200
        request_mock.return_value.text = doc1

        args = Args(xpath='/*', tolerance=12)

        # First call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)
        self.assertEqual(noop_adapter.calls['send'][0].url, args.url)

        request_mock.return_value.text = doc2

        # Second call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)

    def test_get_json_nodes(self):
        nodes = watcher.get_json_nodes('$[0].body', json_doc1)
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0].value, 'original body content')

    @patch('builtins.print')
    def test_get_json_nodes_invalid_json(self, print_mock):
        nodes = watcher.get_json_nodes('$.*', '{ not valid json }')
        self.assertEqual(nodes, [])
        print_mock.assert_called_once()
        self.assertIn('Invalid JSON content', print_mock.call_args[0][0])

    def test_filter_json(self):
        nodes = watcher.get_json_nodes('$[*].body', json_doc1)
        text = watcher.filter_json(nodes)
        self.assertEqual(text, 'original body contentthis body will not change')

    @patch('watcher.requests.get', autospec=True)
    @patch('adapters.SendAdapterFactory.get', autospec=True)
    def test_detect_change_in_jsonpath(self, adapter_factory_mock, request_mock):
        noop_adapter = NoopAdapter()

        # Set up mocks
        adapter_factory_mock.return_value = noop_adapter
        request_mock.return_value.status_code = 200
        request_mock.return_value.text = json_doc1

        args = Args(xpath='//body', jsonpath='$[0].body')

        # First call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)
        self.assertEqual(noop_adapter.calls['send'][0].diff, 21)
        self.assertEqual(noop_adapter.calls['send'][0].url, args.url)

        request_mock.return_value.text = json_doc2

        # Second call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 2)
        self.assertEqual(noop_adapter.calls['send'][1].diff, 13)
        self.assertEqual(noop_adapter.calls['send'][1].url, args.url)

    @patch('watcher.requests.get', autospec=True)
    @patch('adapters.SendAdapterFactory.get', autospec=True)
    def test_ignore_change_in_different_jsonpath(self, adapter_factory_mock, request_mock):
        noop_adapter = NoopAdapter()

        # Set up mocks
        adapter_factory_mock.return_value = noop_adapter
        request_mock.return_value.status_code = 200
        request_mock.return_value.text = json_doc1

        args = Args(xpath='//body', jsonpath='$[1].body')

        # First call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)
        self.assertEqual(noop_adapter.calls['send'][0].diff, 25)
        self.assertEqual(noop_adapter.calls['send'][0].url, args.url)

        request_mock.return_value.text = json_doc2

        # Second call
        watcher.main(args, None)
        self.assertEqual(len(noop_adapter.calls['send']), 1)  # same as before
