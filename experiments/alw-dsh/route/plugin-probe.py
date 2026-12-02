#!/usr/bin/env python3
"""Offline native-plugin acceptance against a clean saved harness (only a temp copy is used)."""
import argparse
import hashlib
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading

from harness_builder.gateway import Gateway
from launch import PRODUCT
from probe import MODEL, ROUTE, stream

TOOL = 'hb_probe_sample'
CALL = 'sample-call'
FINAL = 'probe finished'
PLUGIN = '''import { readFile } from 'node:fs/promises'
export const inject = ['tools']
export function apply(ctx) {
  ctx.tools.register({
    name: 'hb_probe_sample', description: 'Read the current sample.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: { schema: { type: 'string' }, render: (_args, value) => [{type: 'text', text: value}] },
    async execute(_args, {signal}) { return readFile('sample.txt', {encoding: 'utf8', signal}) },
  })
}
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(root):
    """Detect content changes; reject links and devices in the source tree before copying."""
    entries = []
    for p in sorted(root.rglob('*')):
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            raise ValueError('snapshot must contain only ordinary files/directories')
        entries.append([str(p.relative_to(root)), None if p.is_dir() else sha(p.read_bytes())])
    return sha(json.dumps(entries).encode())


def product_entry(product, tmp):
    if not product.is_dir():
        return product, 'fixed snapshot entry' if str(product) == PRODUCT else 'explicit executable'
    # Host-only adapter: same run.mjs/snapshot lookup as the immutable server entry.
    manifest = json.loads((product / 'package.json').read_text())
    if manifest['name'] != '@deepseek-ai/dsh' or manifest['version'] != '0.2.2-rc.3':
        raise ValueError('--product directory must be the pinned DSH npm installation')
    entry = tmp / 'dsh-from-snapshot'
    argv = ['/usr/bin/node', str(ROUTE.parent / 'product/run.mjs'), str(product)]
    entry.write_text('#!/bin/sh\nexec ' + shlex.join(argv) + ' "$@"\n')
    entry.chmod(0o700)
    return entry, 'host /usr/bin/node + run.mjs + DSH ' + manifest['version']


def run(entry, snapshot, tmp, phase, params):
    model = params['model']
    active = phase != 'removed'
    root = tmp / phase
    home, work = root / 'home', root / 'work'
    home.mkdir(parents=True); work.mkdir()
    # Model has only an oracle (digest); no copy of the sample in prompt, tool args or fixture.
    (work / 'sample.txt').write_text(secrets.token_hex(32))
    digest = sha((work / 'sample.txt').read_bytes())
    upstream_key = secrets.token_hex(24)
    rows = []

    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers['Content-Length']))
            req = json.loads(raw)
            tools = [t['name'] for t in req.get('tools', [])]
            blocks = [b for m in req['messages'] if isinstance(m['content'], list) for b in m['content']]
            results = [b for b in blocks if b['type'] == 'tool_result' and b.get('tool_use_id') == CALL]
            texts = []
            for result in results:
                content = result.get('content', [])
                texts.extend([content] if isinstance(content, str) else
                             [b['text'] for b in content if b['type'] == 'text'])
            rows.append({'tool_count': len(tools), 'builtin_tools': {'read','bash','write'} <= set(tools),
                         'advertised': TOOL in tools, 'result_count': len(results),
                         'result_is_error': any(r.get('is_error') for r in results),
                         'sample_in_request': any(sha(m.group()) == digest for m in re.finditer(b'[0-9a-f]{64}', raw)),
                         'result_digest_matches': any(sha(t.encode()) == digest for t in texts),
                         'gateway_route_auth': self.path == '/v1/messages' and
                                               self.headers.get('x-api-key') == upstream_key})
            # Force the very same tool_use after removal as a negative execution control.
            if len(rows) > 2:
                self.send_error(400); return
            data = stream(len(rows) == 1, FINAL, model=model, tool_name=TOOL, call_id=CALL, arguments={})
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers(); self.wfile.write(data)

    with ThreadingHTTPServer(('127.0.0.1', 0), Stub) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        gw = Gateway(upstream_url=f'http://127.0.0.1:{server.server_port}', upstream_key=upstream_key).start()
        key = gw.issue('local-plugin-probe', 'offline', model, caps={'requests': 2})
        env = dict(PATH='/usr/bin:/bin', LANG='C.UTF-8', HOME=str(home), TMPDIR=str(root),
                   HB_HARNESS=str(snapshot), NODE_OPTIONS='--max-old-space-size=256',
                   HB_MODEL_URL=gw.url, HB_MODEL_KEY=key, HB_MODEL=model, HB_SETTING_REASONING_EFFORT='max',
                   HTTPS_PROXY='http://127.0.0.1:1', HTTP_PROXY='http://127.0.0.1:1', NO_PROXY='localhost,127.0.0.1')
        try:
            cmd = [sys.executable, '-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); '
                   'from launch import launch; launch(sys.argv[2])', str(ROUTE), str(entry)]
            proc = subprocess.run(cmd, env=env, cwd=work, capture_output=True, text=True, timeout=90,
                                  input='This is a local sample check.\n')
        finally:
            usage = gw.close(key)
            gw.stop(); server.shutdown(); worker.join()

    events = [json.loads(line) for line in proc.stdout.splitlines()]
    calls = [e for e in events if e['type'] == 'tool_call']
    results = [e for e in events if e['type'] == 'tool_result']
    completed = events[-1] if events else {}
    checks = {
        'completed': proc.returncode == 0 and completed.get('type') == 'final' and
                     completed.get('reason', {}).get('kind') == 'completed' and completed.get('text') == FINAL,
        'gateway_metered_fixed_params': usage['requests'] == 2 and not usage['refused'] and
                    not usage['upstream_errors'] and usage['response_models'] == [model] and
                    usage['request_params'] == [{'params': params, 'requests': 2}],
        'tool_presentation': len(rows) == 2 and all(r['builtin_tools'] and r['gateway_route_auth'] and
                                 r['advertised'] == active for r in rows),
        'unknown_until_execution': len(rows) == 2 and not rows[0]['sample_in_request'] and
                    rows[1]['sample_in_request'] == active,
        'second_request_tool_result': len(rows) == 2 and rows[0]['result_count'] == 0 and
                    rows[1]['result_count'] == 1 and rows[1]['result_digest_matches'] == active and
                    rows[1]['result_is_error'] == (not active),
        'native_execution': len(calls) == len(results) == 1 and calls[0]['tool'] == TOOL and
                    calls[0]['input'] == {} and calls[0]['callId'] == results[0]['callId'] == CALL and
                    (results[0]['status'] == 'completed' and sha(results[0]['result'].encode()) == digest
                     if active else results[0]['status'] == 'error' and
                     results[0].get('error', {}).get('code') == 'UNKNOWN_TOOL'),
        'private_session_log': any(p.stat().st_size for p in root.glob('alw-dsh-*/sessions/**/session*.jsonl*')),
        'credential_free_output': all(secret not in (proc.stdout + proc.stderr) for secret in [key, upstream_key]),
    }
    # Whitelist only: do not copy raw prompts, arbitrary tools/errors, logs, ids, samples or credentials.
    return {'phase': phase, 'exit_code': proc.returncode, 'checks': checks, 'wire': rows,
            'hb_requests': usage['requests'], 'hb_upstream_errors': usage['upstream_errors'],
            'call_id_matched': len(calls) == len(results) == 1 and calls[0]['callId'] == results[0]['callId'] == CALL,
            'unknown_tool_error': any(r.get('error', {}).get('code') == 'UNKNOWN_TOOL' for r in results),
            'stderr_bytes': len(proc.stderr.encode())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--product', type=Path, default=Path(PRODUCT), help='snapshot executable, or host DSH npm directory')
    parser.add_argument('--harness', type=Path, required=True, help='trusted clean baseline containing product/, no plugins/')
    parser.add_argument('--model', default=MODEL, help='exact deployment ID to exercise')
    args = parser.parse_args()
    params = dict(model=args.model, stream=True, max_tokens=256000, thinking={'type': 'enabled'},
                  output_config={'effort': 'max'})
    harness = args.harness.resolve(strict=True)
    if not (harness / 'product').is_dir() or (harness / 'plugins').exists():
        parser.error('expected a clean, trusted harness baseline with product/ and no plugins/')
    if Path(tempfile.gettempdir()).resolve().is_relative_to(harness):
        parser.error('TMPDIR must be outside the input harness')
    original = fingerprint(harness)
    with tempfile.TemporaryDirectory(prefix='hb-plugin-probe-') as temp:
        tmp = Path(temp)
        snap = tmp / 'snapshot'
        shutil.copytree(harness, snap)
        # A host mount can be read-only; create the fixture only in our private copy.
        snap.chmod(0o700)
        entry, runtime = product_entry(args.product.resolve(strict=True), tmp)
        plugins = snap / 'plugins'; plugins.mkdir()
        (plugins / 'sample.mjs').write_text(PLUGIN)
        patch = plugins / 'cordis.patch.json'
        patch.write_text(json.dumps([{'insert': [{'id': 'hb-local-sample', 'name': './sample.mjs'}]}]))
        edited = fingerprint(snap)
        phases = []
        for phase in ['mounted', 'cold_replay']:
            phases.append(run(entry, snap, tmp, phase, params))
            if fingerprint(snap) != edited:
                raise ValueError('edited snapshot changed during run')
        # Remove only the explicitly generated files under our temporary snapshot.
        if plugins.resolve() != tmp.resolve() / 'snapshot/plugins':
            raise ValueError('unexpected temporary plugin location')
        patch.unlink(); (plugins / 'sample.mjs').unlink(); plugins.rmdir()
        phases.append(run(entry, snap, tmp, 'removed', params))
        same = fingerprint(snap) == original == fingerprint(harness)
        ok = same and all(all(p['checks'].values()) for p in phases)
        print(json.dumps({'passed': ok, 'runtime': runtime, 'tool': TOOL, 'expected_wire_parameters': params,
                          'unchanged_cold_replay_sha256': edited, 'restored_baseline_and_input_match': same,
                          'phases': phases}, indent=2))
        return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
