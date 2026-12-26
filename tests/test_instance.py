"""Use unique event names. Never contact an installed copy of DualClicker."""
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import uuid4

from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QSignalSpy

if sys.platform == 'win32':
    from instance import InstanceGuard


@unittest.skipUnless(sys.platform == 'win32', 'Windows event objects')
class InstanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.created_app = QCoreApplication.instance() is None
        cls.app = QCoreApplication.instance() or QCoreApplication(['instance-test'])

    @classmethod
    def tearDownClass(cls):
        if cls.created_app:
            cls.app.shutdown()

    def setUp(self):
        self.name = 'DualClicker.test.' + uuid4().hex
        self.owner = InstanceGuard(self.name)
        self.other = InstanceGuard(self.name)
        self.addCleanup(self.owner.close)
        self.addCleanup(self.other.close)

    def test_repeated_launches_wake_owner(self):
        requests = QSignalSpy(self.owner.requested)
        self.assertTrue(self.owner.acquire())
        self.assertTrue(self.owner.acquire())
        for i in range(3):
            self.assertFalse(self.other.acquire())
            if requests.count() == i:
                self.assertTrue(requests.wait(1000))
            self.assertEqual(requests.count(), i+1)

    def test_close_releases_ownership_and_allows_reuse(self):
        self.assertTrue(self.owner.acquire())
        self.assertFalse(self.other.acquire())
        self.other.close()
        self.owner.close()
        self.owner.close()
        self.assertTrue(self.other.acquire())
        self.assertFalse(self.owner.acquire())
        self.other.close()
        self.assertTrue(self.owner.acquire())

    def test_another_process_only_notifies(self):
        self.assertTrue(self.owner.acquire())
        requests = QSignalSpy(self.owner.requested)
        child = (
            'import sys\n'
            'from PySide6.QtCore import QCoreApplication\n'
            'from instance import InstanceGuard\n'
            'app = QCoreApplication([])\n'
            'guard = InstanceGuard(sys.argv[1])\n'
            'print(guard.acquire())\n'
            'guard.close()\n'
        )
        result = subprocess.run([sys.executable, '-B', '-c', child, self.name],
                                cwd=Path(__file__).resolve().parents[1],
                                check=True, capture_output=True, text=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.stdout.strip(), 'False')
        if not requests.count():
            self.assertTrue(requests.wait(1000))
        self.assertEqual(requests.count(), 1)
