"""Bounded, changing local input tests. Synthetic file-descriptor operations only."""
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'skills/jarvis-io/scripts'))
import local_files as files
import read_cached


class WatchFile:
    def __init__(self,stream,history,on_read):
        self.stream=stream
        self.history=history
        self.on_read=on_read
    def __enter__(self):return self
    def __exit__(self,*args):self.stream.close()
    def fileno(self):return self.stream.fileno()
    def read(self,n):
        self.history.append(n)
        self.on_read()
        return self.stream.read(n)


class ReadGuards(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source=Path(tmp.name)/'sample.xlsx'
        self.source.write_bytes(b'0123456789')
        self.readers=[lambda:files.read_local(self.source,{'.xlsx'}),
                      lambda:read_cached.snapshot(self.source).getvalue()]

    def test_read_size_has_one_growth_byte(self):
        history=[]
        old=Path.open
        def watch(path,*args,**opts):
            return WatchFile(old(path,*args,**opts),history,lambda:None)
        with patch.object(Path,'open',watch):
            for read in self.readers:self.assertEqual(read(),b'0123456789')
        self.assertEqual(history,[11,11])
        with self.assertRaisesRegex(ValueError,'FILE_TOO_LARGE'):
            files.read_local(self.source,{'.xlsx'},9)
        self.source.write_bytes(b'')
        for read in self.readers:self.assertEqual(read(),b'')

    def test_growth_and_same_size_timestamp_change_abort(self):
        old=Path.open
        for kind in ('append','timestamp'):
            for read in self.readers:
                self.source.write_bytes(b'0123456789')
                def during():
                    if kind=='append':
                        with old(self.source,'ab') as out:out.write(b'+')
                    else:
                        before=self.source.stat()
                        os.utime(self.source,ns=(before.st_atime_ns,before.st_mtime_ns+2_000_000_000))
                def watch(path,*args,**opts):
                    return WatchFile(old(path,*args,**opts),[],during)
                with patch.object(Path,'open',watch):
                    with self.assertRaisesRegex(ValueError,'FILE_CHANGED|File changed'):read()

    def test_different_final_file_identity_aborts(self):
        for read in self.readers:
            with patch('os.path.samestat',side_effect=[True,False]):
                with self.assertRaisesRegex(ValueError,'FILE_CHANGED|File changed'):read()


if __name__=='__main__':unittest.main()
