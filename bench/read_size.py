"""Measure Python allocations and I/O on one generated 38 KiB file, never a user's file."""
from __future__ import annotations

import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import tracemalloc

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/jarvis-io/scripts'))
from local_files import MIB,read_local


def run():
    content=b'JarvisIO'*(38*1024//8)
    with TemporaryDirectory(prefix='jarvis-size-test-') as tmp:
        sample=Path(tmp)/'generated.dat'
        sample.write_bytes(content)
        def large():
            with sample.open('rb') as stream:return stream.read(32*MIB+1)
        def small():
            with sample.open('rb') as stream:return stream.read(sample.stat().st_size+1)
        def checked():return read_local(sample,{'.dat'})
        readers={'maxRequest':large,'sized':small,'checked':checked}
        measurements={k:[] for k in readers}
        peaks={}
        for name,read in readers.items():
            tracemalloc.start(1)
            data=read()
            peaks[name]=tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            if data!=content:raise ValueError('Unexpected bytes')
        for j in range(18):
            order=list(readers)
            if j%2:order.reverse()
            for key in order:
                t=perf_counter_ns()
                data=readers[key]()
                elapsed=perf_counter_ns()-t
                if data!=content:raise ValueError('Unexpected bytes')
                measurements[key].append(round(elapsed/1e6,4))
        return dict(generatedBytes=len(content),sameBytes=True,peakPythonBytes=peaks,
                    medianMs={k:median(v) for k,v in measurements.items()},milliseconds=measurements)


if __name__=='__main__':print(json.dumps(run(),indent=2))
