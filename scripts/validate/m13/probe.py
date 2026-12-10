"""The Workstation service's telemetry path alone, for the M13 overhead benchmark: the real hub (loopback UDP 8139, so
agents' inference_request receipts land here) and the real inference sampler at 5 Hz, watched as if a window were
open, with one subscriber draining every event and serializing it as the service's event stream would. Runs until
SIGTERM, then prints one JSON object: reads, failures, events by kind, bytes serialized, its own CPU time, and the
receipts it received (numbers only).

    PYTHONPATH=src python3 -B scripts/validate/m13/probe.py [ENDPOINT]
"""
import collections
import json
import os
import queue
import resource
import signal
import sys
import threading
import time

from dsq4.telemetry.hub import Hub
from dsq4.telemetry.inference import Sampler


def main(endpoint="http://127.0.0.1:8130/v1"):
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    hub = Hub(record=False)
    hub.start()
    subscriber = hub.subscribe()
    kinds, size, receipts = collections.Counter(), [0], []

    def drain():
        while not stop.is_set():
            try:
                event = subscriber.queue.get(timeout=0.2)
            except queue.Empty:
                continue
            size[0] += len(("data: " + json.dumps(event, separators=(",", ":")) + "\n\n").encode())
            kinds[event["kind"]] += 1
            if event["kind"] == "inference_request":
                receipts.append(event)

    threading.Thread(target=drain, daemon=True).start()
    # M13_PROBE_NO_SAMPLER=1: the hub alone (attribution test: is a cost the sampling or the process?).
    sampler = Sampler(hub.inference, lambda: endpoint, lambda: os.environ.get("M13_PROBE_NO_SAMPLER") != "1")
    started, wall = time.time(), time.monotonic()
    sampler.start()
    print("ready", flush=True)
    stop.wait()
    sampler.stop()
    hub.stop()
    usage = resource.getrusage(resource.RUSAGE_SELF)
    elapsed = time.monotonic() - wall
    print(json.dumps({"wall_s": round(elapsed, 3), "cpu_s": round(usage.ru_utime + usage.ru_stime, 3), "reads": sampler.reads,
                      "failures": sampler.failures, "published": sampler.published, "events": dict(kinds), "event_bytes": size[0],
                      "reads_per_s": round(sampler.reads / elapsed, 2) if elapsed else None, "receipts": receipts,
                      "hub_counts": dict(hub.counts), "started": started}), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
