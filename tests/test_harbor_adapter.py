"""Offline contract tests. No Harbor, Docker, external service or model required."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import stat
import threading

import pytest

from harness_builder.harbor.files.bridge import bridge_for, gateway_port
from harness_builder.harbor.files.container.forward import Handler, Server


@pytest.mark.parametrize('url', ['https://external:80', 'http://host.docker.internal:0',
                                 'http://host.docker.internal:65536', 'http://127.0.0.1:80',
                                 'http://host.docker.internal:8080/other'])
def test_gateway_destination_is_fixed(url):
    with pytest.raises(ValueError):
        gateway_port(url)


def test_both_relays_and_key_lifetime():
    class Gateway(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(200 if self.headers['x-api-key'] == 'test-run-key' else 403)
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(('127.0.0.1', 0), Gateway) as gateway:
        threading.Thread(target=gateway.serve_forever, daemon=True).start()
        try:
            with pytest.raises(RuntimeError, match='end attempt'):
                with bridge_for(f'http://host.docker.internal:{gateway.server_port}', 'test-run-key') as root:
                    cred = root / 'credential'
                    assert stat.S_IMODE(cred.stat().st_mode) == 0o600
                    with Server(('127.0.0.1', 0), Handler) as local:
                        local.target = str(root / 'gateway.sock')
                        threading.Thread(target=local.serve_forever, daemon=True).start()
                        client = HTTPConnection(*local.server_address, timeout=3)
                        try:
                            data = '题目\n'.encode() + b'x' * 140000
                            client.request('POST', '/v1/messages', body=data,
                                           headers={'x-api-key': cred.read_text()})
                            response = client.getresponse()
                            assert response.status == 200 and response.read() == data
                        finally:
                            client.close()
                            local.shutdown()
                    raise RuntimeError('end attempt')
            assert not root.exists()
        finally:
            gateway.shutdown()
