import plistlib
import unittest
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / 'Open in Google.workflow' / 'Contents'

class ActionTests(unittest.TestCase):
    def test_types_match(self):
        app = plistlib.loads((ROOT / 'src/Info.plist').read_bytes())
        service = plistlib.loads((SERVICE / 'Info.plist').read_bytes())['NSServices'][0]
        types = sum([d['LSItemContentTypes'] for d in app['CFBundleDocumentTypes']], [])
        self.assertEqual(len(set(types)), 7)
        self.assertEqual(service['NSSendFileTypes'], types)
        self.assertEqual(service['NSMenuItem']['default'], 'Open in Google')

    def test_explicit_selection(self):
        flow = plistlib.loads((SERVICE / 'document.wflow').read_bytes())
        params = flow['actions'][0]['action']['ActionParameters']
        self.assertEqual(params['inputMethod'], 1)
        command = params['COMMAND_STRING']
        subprocess.run(['/bin/bash', '-n', '-c', command], check=True)
        self.assertIn('-- "$@"', command)
        self.assertNotIn('--configure', (ROOT/'Install.command').read_text())
        self.assertNotEqual(subprocess.run(['/bin/bash', '-c', command]).returncode, 0)
