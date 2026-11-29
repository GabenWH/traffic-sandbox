"""A loaded truck, reserved bay, riders and worker shifts survive the desktop SQLite checkpoint."""
import tempfile
import unittest
from pathlib import Path

from tools.verify_sqlite_checkpoint import verify


class CheckpointResumeTests(unittest.TestCase):
    def test_loaded_delivery_and_riders_resume_once_through_desktop_files(self):
        with tempfile.TemporaryDirectory() as output:
            result = verify(Path(output),'coupled',1,1)
        state = result['start_evidence']
        self.assertTrue(state['riders'])
        self.assertTrue(state['native_walkers'])
        self.assertEqual(result['sqlite_construction_extension']['schema'],'construction.runtime.v1')
        self.assertTrue(state['shift_events'])
        self.assertTrue(state['assignments'])
        truck = result['source']['truck']
        self.assertGreater(result['source']['amount'],0)
        self.assertEqual(state['cargo'][truck]['food'],result['source']['amount'])
        self.assertIn(truck,state['native_cars'])
        self.assertIsNotNone(state['parking'][truck][-1])
        self.assertEqual(result['resumed']['json'],result['resumed']['sqlite3'])
        self.assertEqual(result['resumed']['sqlite3']['deliveries'],state['deliveries']+1)
