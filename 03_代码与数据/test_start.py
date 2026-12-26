import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import config as C
import start_dashboard as launcher


class Launcher(unittest.TestCase):
    def test_restore_never_overwrites_local_work(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            custom = target / 'pro-static'
            custom.mkdir()
            marker = custom / 'meta.json'
            marker.write_text('user file', 'utf8')
            launcher.seed_history(C.ROOT.parent, target)
            self.assertEqual(marker.read_text('utf8'), 'user file')
            self.assertEqual(list(custom.glob('*/result.json')), [])
            metadata = json.loads((target / 'pro-full/meta.json').read_text('utf8'))
            self.assertEqual(set(metadata['codes']), set(C.UNIVERSE))
            self.assertEqual(len(list((target / 'pro-stateless').glob('*/result.json'))), 8)

    def test_reuse(self):
        with patch.object(launcher, 'existing_port', return_value=8503), \
                patch('webbrowser.open') as browser, patch('subprocess.run') as run:
            launcher.serve()
            browser.assert_called_once_with('http://127.0.0.1:8503/')
            run.assert_not_called()

    def test_local_only(self):
        with patch.object(launcher, 'existing_port', return_value=None), patch('subprocess.run') as run:
            launcher.serve()
            args = run.call_args.args[0]
            self.assertIn('--server.address=127.0.0.1', args)
            self.assertIn('--server.headless=false', args)
            self.assertIn('--browser.gatherUsageStats=false', args)
            self.assertNotIn('agent.py', args)

    def test_no_first_run_email_prompt(self):
        settings = tomllib.loads((C.ROOT / '.streamlit/config.toml').read_text('utf8'))
        self.assertIs(settings['server'].get('showEmailPrompt'), False)


if __name__ == '__main__':
    unittest.main()
