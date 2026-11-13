import csv
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from bothviewer.cameras.frame import ImageWriterThread

class StorageFailureTests(unittest.TestCase):
    def test_image_write_failure_is_counted_and_worker_keeps_consuming(self):
        with tempfile.TemporaryDirectory() as folder:
            q=queue.Queue()
            writer=ImageWriterThread(q, folder, str(Path(folder)/'saved.csv'),'test')
            q.put({'sequence':0,'filename':'0.pgm','image':np.zeros((2,2),dtype=np.uint8)})
            q.put({'sequence':1,'filename':'1.pgm','image':np.zeros((2,2),dtype=np.uint8)})
            q.put(None)
            with patch.object(writer,'write_bayer_pgm',side_effect=OSError('disk full')):
                writer.start(); writer.join(2)
            self.assertFalse(writer.is_alive())
            self.assertEqual(writer.failed_count,2)
            self.assertEqual(writer.saved_count,0)
            with open(Path(folder)/'saved.csv') as file:
                rows=list(csv.DictReader(file))
            self.assertEqual([r['write_ok'] for r in rows],['0','0'])

    def test_audit_file_open_failure_is_exposed(self):
        with tempfile.TemporaryDirectory() as folder:
            writer=ImageWriterThread(queue.Queue(),folder,str(Path(folder)/'missing/saved.csv'),'test')
            writer.start(); writer.join(2)
            self.assertFalse(writer.is_alive())
            self.assertTrue(writer.fatal_error)
