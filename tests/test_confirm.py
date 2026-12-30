from unittest import TestCase
from pathlib import Path
import sys
import tempfile
from docx import Document
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts'),str(Path(__file__).resolve().parent)]
from test_grid_check import mock_archive
import confirm

class Confirm(TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.paths=[Path(directory.name)/('자료.'+suffix) for suffix in ('xlsx','docx','txt')]
        self.paths[0].write_bytes(mock_archive())
        d=Document()
        d.add_paragraph('다른 문구')
        d.add_paragraph('합').add_run('창')
        d.save(self.paths[1])
        self.paths[2].write_bytes('이전 기록\r\n합창\r\n'.encode('utf-8-sig'))
        self.plan=dict(sheet='표',cell='C3',paragraph=2,line=2,expected='합창')

    def test_one_shot_no_private_echo(self):
        d=confirm.confirm(self.plan,*self.paths)
        self.assertTrue(d['verified'] and d['read_only'])
        self.assertEqual(set(d['files'].values()),{'match'})
        for label in ('합창','다른 문구','자료','이전 기록'):
            self.assertNotIn(label,str(d))

    def test_missing_or_different_not_partial_success(self):
        self.paths[2].write_text('첫째\n합창 ',encoding='utf8')
        d=confirm.confirm(self.plan|dict(paragraph=3),*self.paths)
        self.assertFalse(d['verified'])
        self.assertEqual(list(d['files'].values()),['match','missing','different'])
        self.assertEqual(confirm.confirm(self.plan|dict(cell='E3'),*self.paths)['files']['xlsx'],
                         'LITERAL_CELL_REQUIRED')

    def test_bad_selection_rejected_before_reading(self):
        for change in [dict(line=0),dict(line=True),dict(expected=''),dict(expected='A\nB'),
                       dict(cell='A1:B1'),dict(cell='A0'),dict(cell='XFE1'),dict(sheet=''),dict(other=1)]:
            with self.assertRaises(ValueError):confirm.confirm(self.plan|change,*self.paths)

    def test_hidden_or_missing_is_reported(self):
        self.paths[0].write_bytes(mock_archive(hidden='state="hidden"'))
        self.paths[2].unlink()
        d=confirm.confirm(self.plan,*self.paths)
        self.assertEqual(list(d['files'].values()),['CHECK_SHEET','match','FILE_NOT_FOUND'])
        self.assertFalse(d['verified'])
