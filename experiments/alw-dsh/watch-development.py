"""One session, no automatic restart. Stop the host once the development pool is spent."""
import json
from pathlib import Path
import signal
import subprocess
import sys
import time


def supervise(b, cmd):
    d = b/'dev-launch'
    # Before the first session, prior requests belong to baseline, never to dev.
    with (b/'state/model-requests.jsonl').open('rb') as stream, (d/'host.out').open('xb') as out, (d/'host.err').open('xb') as err:
        stream.seek(0, 2)
        p = subprocess.Popen([*cmd, 'develop', '--sandbox', 'container'], stdout=out, stderr=err)
        n = 0
        try:
            while p.poll() is None:
                pos = stream.tell(); line = stream.readline()
                if not line.endswith(b'\n'):
                    stream.seek(pos); time.sleep(1); continue
                row = json.loads(line)
                if row.get('pool') == 'dev': n += row.get('requests', 0)
                if n >= 12000:
                    (d/'stop-reason').write_text('development request cap reached\n')
                    p.send_signal(signal.SIGTERM); break
        finally:
            if sys.exc_info()[0] and p.poll() is None: p.terminate()
            rc = p.wait(); (d/'exit').write_text(str(rc)+'\n')
        return rc


if __name__ == '__main__': sys.exit(supervise(Path(sys.argv[1]), sys.argv[2:]))
