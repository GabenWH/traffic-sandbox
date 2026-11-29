#!/usr/bin/env python3
"""Pair an unpaced ordinary ownership run with the same run serving local inspector reads."""
import argparse
import json
from math import isfinite
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from live_sql_viewer import request


def measure(households, seconds, seed, interval, endpoint, enabled):
    command = [sys.executable, str(ROOT/'tools/run_live_city.py'), 'owned', '--households', str(households),
               '--seconds', str(seconds), '--report-every', str(seconds+1), '--speed','0','--seed',str(seed)]
    command += ['--socket', str(endpoint)] if enabled else ['--no-viewer']
    done = Event()
    latencies = []
    failures = []
    def read_clock():
        from time import perf_counter
        while not done.is_set():
            start = perf_counter()
            try:
                request(endpoint, 'row', table='event_clock', key=[1])
            except (ConnectionError, FileNotFoundError, OSError, ValueError) as error:
                # An unpaced runner may finish with the last request still in transit.
                if not done.wait(.2):
                    failures.append(str(error))
                return
            latencies.append(perf_counter()-start)
            if done.wait(interval):
                return
    thread = Thread(target=read_clock)
    info = final = None
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as game:
        try:
            for line in game.stdout:
                data = json.loads(line)
                if data['stage'] == 'ready':
                    info = data
                    if enabled:
                        thread.start()
                elif data['stage'] == 'finished':
                    final = data
                    done.set()
        finally:
            done.set()
            if thread.ident is not None:
                thread.join()
        if game.wait() or info is None or final is None:
            raise RuntimeError('Runner did not finish')
    if failures or (enabled and not latencies):
        raise RuntimeError(f'Client did not finish its reads: {failures}')
    return dict(viewer=enabled, households=info['households'],cars=info['owned_cars'],
                stalls=info['distinct_home_stalls'], first_leave=info['first_leave'],
                completed_client_reads=len(latencies),
                median_client_ms=round(1000*median(latencies),3) if latencies else None, **final)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--households',type=int,default=16000)
    parser.add_argument('--seconds',type=float,default=900)
    parser.add_argument('--pairs',type=int,default=3)
    parser.add_argument('--interval',type=float,default=.25, help='wall seconds between client reads')
    parser.add_argument('--seed',type=int,default=42)
    a = parser.parse_args()
    if min(a.households,a.pairs) < 1 or any(not isfinite(x) or x <= 0 for x in (a.seconds,a.interval)):
        parser.error('population, duration, pairs and interval must be positive')
    results = []
    with TemporaryDirectory(prefix='traffic-viewer-benchmark-') as directory:
        for pair in range(a.pairs):
            for enabled in ((False,True) if pair%2 == 0 else (True,False)):
                result = measure(a.households,a.seconds,a.seed,a.interval,Path(directory)/'inspector',enabled)
                result['pair'] = pair+1
                print(json.dumps(result),flush=True)
                results.append(result)
    if len({(r['households'],r['cars'],r['stalls'],r['first_leave'],r['ticks']) for r in results}) != 1:
        raise RuntimeError('Starting cohorts or update counts differ')
    baseline = median(r['wall_seconds'] for r in results if not r['viewer'])
    enabled = median(r['wall_seconds'] for r in results if r['viewer'])
    print(json.dumps(dict(pairs=a.pairs,median_off_seconds=baseline,median_on_seconds=enabled,
        observed_wall_difference_pct=round(100*(enabled/baseline-1),2),
        median_owner_poll_seconds=median(r['viewer_seconds'] for r in results if r['viewer']),
        maximum_observed_poll_ms=max(r['max_poll_ms'] for r in results if r['viewer']))))


if __name__ == '__main__':
    main()
