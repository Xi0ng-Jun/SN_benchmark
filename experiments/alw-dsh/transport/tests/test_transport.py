"""Linux/stdlib smoke tests; no Harbor install, Docker, model, or provider credentials."""
import contextlib
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

TRANSPORT = Path(__file__).resolve().parents[1]
ALW = TRANSPORT.parents[2] / 'scenarios/alw'
sys.path[:0] = [str(TRANSPORT / 'container'), str(TRANSPORT), str(ALW)]
import entry
spec = importlib.util.spec_from_file_location('alw_dsh_transport_run', TRANSPORT / 'run.py')
run = importlib.util.module_from_spec(spec); spec.loader.exec_module(run)


class Transport(unittest.TestCase):
    def test_custom_agent_preserves_instruction(self):
        # Exercise the adapter contract without claiming a Harbor integration run.
        spec = importlib.util.spec_from_file_location('custom_adapter', TRANSPORT / 'dsh_agent.py')
        adapter = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'harbor.agents.base': SimpleNamespace(BaseAgent=object)}):
            spec.loader.exec_module(adapter)
        calls = []
        class Environment:
            async def upload_file(self, path, target): calls.append((path.read_bytes(), target))
            async def exec(self, cmd, **kwargs):
                calls.append((cmd, kwargs)); return SimpleNamespace(return_code=0)
        agent = adapter.DSHAgent(); ctx = SimpleNamespace(); env = Environment()
        prompt = 'do not interpolate: $(false)\n我的题目\n'
        agent.logs_dir = Path('/unused')
        with patch('isolation.audit') as audit:
            asyncio.run(agent.setup(env))
            audit.assert_called_once_with(agent.logs_dir)
        asyncio.run(agent.run(prompt, env, ctx))
        self.assertEqual(calls[1], (prompt.encode(), '/tmp/hb-task-instruction'))
        self.assertEqual(calls[2], ('exec python3 -B /opt/harness/bin/entry.py < /tmp/hb-task-instruction',
                                    {'cwd': '/alb-workspace'}))
        self.assertEqual(agent.name(), 'deepseek-harness')
        self.assertEqual(ctx.metadata['record'], 'hb/run.json')

    def test_allowed_target(self):
        self.assertEqual(run.gateway_port('http://host.docker.internal:12345'), 12345)
        for url in ['https://external:80', 'http://host.docker.internal:12345/path',
                    'http://host.docker.internal:100000', 'http://127.0.0.1:1080',
                    'http://host.docker.internal:0', 'http://u@host.docker.internal:42']:
            with self.assertRaises(ValueError):
                run.gateway_port(url)

    def test_job_and_time_limit(self):
        for limit, expected in [('1800', 900), ('12000', 10800), ('959', 59)]:
            with self.subTest(limit=limit), tempfile.TemporaryDirectory() as d:
                root = Path(d); out = root / 'out'; out.mkdir()
                task = root / 'tasks/trial'; task.mkdir(parents=True)
                (task / 'task.toml').write_text('[agent]\ntimeout_sec=10800')
                s = {'alw_repo': str(root), 'agent_image': 'test:dsh', 'reserve_seconds': 900,
                     'stop_grace_seconds': 300, 'harbor': '/bin/true'}
                env = {'HB_OUT': str(out), 'HB_TASK': 'trial', 'HB_MODEL': 'test-model',
                       'HB_HARNESS': str(root), 'HB_SETTING_reasoning_effort': 'max',
                       'HB_MODEL_KEY': 'only-a-temporary-token', 'HB_SECONDS': limit,
                       'HB_MODEL_URL': 'http://host.docker.internal:12345'}
                with (patch.dict(os.environ, env, clear=True), patch.object(run.c, 'site', return_value=s),
                      patch.object(run.c, 'HERE', TRANSPORT), patch.object(run.c, 'chown_back'),
                      patch.object(run.c, 'remove_containers'), patch.object(run.signal, 'signal'),
                      contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
                    if expected < 60:
                        with self.assertRaises(SystemExit): run.main()
                    else:
                        self.assertEqual(run.main(), 1)  # no trial from /bin/true
                meta = json.loads((out / 'meta.json').read_bytes())
                self.assertEqual(meta['agent_seconds'], expected)
                if expected < 60:
                    self.assertIn('refused', meta); continue
                job = json.loads((out / 'hb/harbor_job.json').read_bytes())
                self.assertEqual(job['agents'], [{'import_path': 'dsh_agent:DSHAgent',
                                 'model_name': 'test-model', 'override_timeout_sec': expected + 300}])
                self.assertEqual(job['tasks'], [{'path': str(task)}]); self.assertTrue(job['verifier']['disable'])
                service = json.loads((out / 'hb/compose.yaml').read_bytes())['services']['main']
                self.assertEqual(service['network_mode'], 'none'); self.assertNotIn('extra_hosts', service)
                self.assertEqual(service['build']['args']['ALW_BASE_IMAGE'], 'test:dsh')
                self.assertTrue(all(v.endswith(':ro') for v in service['volumes']))
                self.assertNotIn(env['HB_MODEL_KEY'], ''.join(p.read_text() for p in out.rglob('*') if p.is_file()))

    def test_bridge_and_entry(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                received.append((self.path, self.headers['x-api-key'], self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200); self.end_headers(); self.wfile.write(b'ok')

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as gateway:
            threading.Thread(target=gateway.serve_forever, daemon=True).start()
            try:
                with run.bridge_for(gateway.server_port, 'per-run-fake') as bridge:
                    for case in ['complete', 'timeout', 'error']:
                        with self.subTest(case=case), tempfile.TemporaryDirectory() as d:
                            root = Path(d); logs = root / 'logs'; work = root / 'work'; work.mkdir()
                            child = root / 'start'
                            child.write_text(f'''#!{sys.executable}
import sys, json, os, time, urllib.request as u
from pathlib import Path
assert os.environ['HB_SETTING_REASONING_EFFORT'] == 'max'
q = u.Request(os.environ['HB_MODEL_URL']+'/v1/messages', data=sys.stdin.buffer.read(), headers={{'x-api-key':os.environ['HB_MODEL_KEY']}})
assert u.urlopen(q,timeout=2).read()==b'ok'
Path('submission').mkdir(); Path('submission/draft').write_text('partial')
if {case!r} == 'timeout': time.sleep(60)
if {case!r} == 'error': sys.exit(9)
print(json.dumps({{'type':'final','reason':{{'kind':'completed'}}}}))
'''); child.chmod(0o700)
                            prompt = root / 'prompt'; prompt.write_bytes('题目 $variable\n'.encode())
                            fixed = {'model': 'unit-test', 'agent_seconds': .5 if case == 'timeout' else 5}
                            with prompt.open('rb') as f: self.assertEqual(entry.run(fixed, root, logs, work, bridge, f), 0)
                            record = json.loads((logs / 'run.json').read_bytes())
                            self.assertEqual(record['dsh_completed'], case == 'complete')
                            self.assertEqual(record['timed_out'], case == 'timeout')
                            self.assertTrue(record['started']); self.assertGreater(record['seconds'], 0)
                            self.assertEqual((logs / 'workspace/submission/draft').read_text(), 'partial')
                    self.assertEqual(received, [('/v1/messages', 'per-run-fake', '题目 $variable\n'.encode())] * 3)
                self.assertFalse(bridge.exists())
            finally:
                gateway.shutdown()

    def test_collection_prefers_official_then_snapshot(self):
        for success in [True, False]:
            with self.subTest(official=success), tempfile.TemporaryDirectory() as d:
                out = Path(d); trial = out / 'harbor/job/trial'; logs = trial / 'agent/hb'
                snapshot = logs / 'workspace/submission'; snapshot.mkdir(parents=True)
                (snapshot / 'draft').write_text('from snapshot')
                art = trial / 'artifacts/submission'; art.mkdir(parents=True)
                run.dump(art.parent / 'manifest.json', [{'source':'/alb-workspace/submission','status':'ok' if success else 'failed'}])
                if success:
                    (art / 'layout.gds').write_bytes(b'bad layout'); (art / 'link').symlink_to('/etc/hosts')
                run.dump(logs / 'run.json', {'started':True,'dsh_completed':False,'timed_out':True})
                meta = run.collect(out, 'job')
                self.assertEqual(meta['submission_present'], success)
                self.assertTrue(meta['agent_started'] and meta['timed_out']); self.assertFalse(meta['dsh_completed'])
                self.assertFalse((out / 'submission/link').is_symlink())
                self.assertTrue((out / 'submission' / ('layout.gds' if success else 'draft')).is_file())


if __name__ == '__main__': unittest.main()
