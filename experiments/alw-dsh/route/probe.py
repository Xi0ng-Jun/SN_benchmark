#!/usr/bin/env python3
"""Offline transport acceptance check. Test DSH, not a Python replica of the client."""
import argparse
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from launch import PRODUCT

MODEL = 'deepseek-v4-1-flash'
KEY = 'local-probe-' + secrets.token_hex(12)
PROMPT = 'Read probe.txt with the read tool. This is a local routing test.\n'
ROUTE = Path(__file__).resolve().parent


def stream(tool, text, *, model=MODEL, tool_name='read', call_id='probe-read', arguments=None):
    def event(kind, **fields):
        obj = {'type': kind, **fields}
        return f'event: {kind}\ndata: {json.dumps(obj)}\n\n'

    content = ({'type': 'tool_use', 'id': call_id, 'name': tool_name, 'input': {}}
               if tool else {'type': 'text', 'text': ''})
    delta = ({'type': 'input_json_delta', 'partial_json': json.dumps(
        {'file_path': 'probe.txt'} if arguments is None else arguments)}
             if tool else {'type': 'text_delta', 'text': text})
    return ''.join([
        event('message_start', message={'id': 'probe-msg', 'role': 'assistant', 'model': model,
              'type': 'message', 'content': [], 'usage': {'input_tokens': 1, 'output_tokens': 1}}),
        event('content_block_start', index=0, content_block=content),
        event('content_block_delta', index=0, delta=delta), event('content_block_stop', index=0),
        event('message_delta', delta={'stop_reason': 'tool_use' if tool else 'end_turn'},
              usage={'output_tokens': 2}), event('message_stop'),
    ]).encode()


def check(product, harness=None, hb_gateway=False, model=MODEL):
    requests = []
    nonce = secrets.token_hex(16)

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            tools = [t['name'] for t in body.get('tools', [])]
            messages = body['messages']
            blocks = [b for m in messages if isinstance(m['content'], list) for b in m['content']]
            has_result = any(b['type'] == 'tool_result' and b.get('tool_use_id') == 'probe-read'
                             and nonce in json.dumps(b) for b in blocks)
            requests.append({'path': self.path, 'x_api_key_matches': self.headers.get('x-api-key') == KEY,
                             'params': {k: body[k] for k in ('model', 'stream', 'max_tokens', 'thinking', 'output_config') if k in body},
                             'extra_fields': sorted(set(body) - {'system','messages','tools','model','stream','max_tokens','thinking','output_config'}),
                             'anthropic_version': self.headers.get('anthropic-version'),
                             'tool_names': tools, 'prompt': any(PROMPT in json.dumps(m, ensure_ascii=False).replace('\\n', '\n') for m in messages),
                             'matching_tool_result': has_result})
            # Emit only one known, read-only tool call in this clean test workspace.
            if len(requests) > 5 or self.path != '/v1/messages':
                self.send_error(400)
                return
            data = stream(bool(tools) and not has_result, 'route-probe-completed', model=model)
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with tempfile.TemporaryDirectory(prefix='alw-route-probe-') as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Upstream) as server:
        work = Path(tmp) / 'work'
        work.mkdir()
        (work / 'probe.txt').write_text(nonce, encoding='utf-8')
        home = Path(tmp) / 'home'
        home.mkdir()
        env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(home), 'TMPDIR': tmp,
               'PYTHONDONTWRITEBYTECODE': '1', 'NODE_OPTIONS': '--max-old-space-size=256', 'LANG': 'C.UTF-8',
               'HB_MODEL_URL': f'http://127.0.0.1:{server.server_port}', 'HB_MODEL_KEY': KEY,
               'HB_MODEL': model, 'HB_SETTING_REASONING_EFFORT': 'max',
               # Do not use operator proxies for loopback; fail any proxy-aware external request.
               'HTTPS_PROXY': 'http://127.0.0.1:1', 'HTTP_PROXY': 'http://127.0.0.1:1',
               'NO_PROXY': 'localhost,127.0.0.1'}
        if harness:
            env['HB_HARNESS'] = str(Path(harness).resolve(strict=True))
        gw = None
        usage = None
        if hb_gateway:
            from harness_builder.gateway import Gateway
            gw = Gateway(upstream_url=env['HB_MODEL_URL'], upstream_key=KEY).start()
            env['HB_MODEL_URL'] = gw.url
            env['HB_MODEL_KEY'] = gw.issue('offline-probe', 'offline', model)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            cmd = [sys.executable, '-B', '-c',
                   'import sys; sys.path.insert(0, sys.argv[1]); from launch import launch; launch(sys.argv[2])',
                   str(ROUTE), product]
            proc = subprocess.run(cmd, cwd=work, env=env, input=PROMPT, capture_output=True,
                                  text=True, timeout=90)
        finally:
            if gw is not None:
                usage = gw.close(env['HB_MODEL_KEY'])
                gw.stop()
            server.shutdown()
            worker.join()
        events = [json.loads(line) for line in proc.stdout.splitlines()]
        logs = list(Path(tmp).glob('alw-dsh-*/sessions/**/session*.jsonl*'))
        secret_free = KEY not in proc.stdout and KEY not in proc.stderr
        tool_rows = [r for r in requests if r['tool_names']]
        checks = {
            'exit_zero': proc.returncode == 0,
            'expected_route_auth_model_effort_all_requests': bool(requests) and all(
                r['path'] == '/v1/messages' and r['x_api_key_matches'] and r['params']['model'] == model
                and r['params'].get('output_config') == {'effort': 'max'}
                and r['params'].get('thinking') == {'type': 'enabled'}
                and r['params'].get('max_tokens') == 256000 and r['params'].get('stream') is True
                for r in requests),
            'two_solver_turns': len(tool_rows) == 2 and tool_rows[0]['prompt'] and tool_rows[1]['matching_tool_result'],
            'agent_tools': bool(tool_rows) and {'read','write','bash'} <= set(tool_rows[0]['tool_names']),
            'tool_events': {'tool_call','tool_result'} <= {e['type'] for e in events},
            'completed': bool(events) and events[-1]['type'] == 'final' and events[-1]['reason']['kind'] == 'completed',
            'no_extra_fields_or_title_calls': len(requests) == len(tool_rows) and all(not r['extra_fields'] for r in requests),
            'session_log_materialized': any(p.stat().st_size > 0 for p in logs),
            'no_probe_credential_in_ndjson_stderr': secret_free,
        }
        if usage is not None:
            checks['hb_accounting'] = (usage['requests'] == 2 and usage['upstream_errors'] == 0
                                      and usage['response_models'] == [model] and not usage['refused']
                                      and usage['request_params'] == [{'params': requests[0]['params'], 'requests': 2}])
        print(json.dumps({'product': product, 'hb_usage': usage, 'checks': checks, 'requests': requests,
                          'event_types': [e['type'] for e in events], 'exit_code': proc.returncode,
                          'session_jsonl_files': len(logs), 'stderr': proc.stderr.replace(KEY, '[redacted]')[:2000]}, indent=2))
        return all(checks.values())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--product', default=PRODUCT, help='absolute installed or snapshot DSH executable')
    parser.add_argument('--harness', help='harness directory containing exported product/')
    parser.add_argument('--hb-gateway', action='store_true', help='insert real HB gateway before offline stub')
    parser.add_argument('--model', default=MODEL, help='exact deployment ID to exercise')
    args = parser.parse_args()
    sys.exit(0 if check(str(Path(args.product).resolve(strict=True)), args.harness, args.hb_gateway, args.model) else 1)
