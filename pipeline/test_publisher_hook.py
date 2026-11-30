import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import medusa


class PublisherHookTest(unittest.TestCase):
    def test_starts_quota_limited_publisher_in_background(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            python = base / '.venv-firebase' / 'bin' / 'python'
            python.parent.mkdir(parents=True)
            python.touch()
            (base / 'firebase_publisher.py').touch()
            with patch.object(medusa, 'BASE', base), patch.object(medusa, 'LOGS', base), patch.object(medusa.subprocess, 'Popen') as popen:
                self.assertTrue(medusa.start_firebase_publisher())
                args, kwargs = popen.call_args
                self.assertEqual(args[0], [str(python), str(base / 'firebase_publisher.py'), '--apply', '--firebase-cli', '--max-writes', '3000'])
                self.assertTrue(kwargs['start_new_session'])


if __name__ == '__main__':
    unittest.main()
