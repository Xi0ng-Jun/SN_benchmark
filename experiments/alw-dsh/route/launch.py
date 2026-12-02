#!/usr/bin/env python3
"""Exec the pinned DSH entry, reading a task from stdin and emitting product NDJSON."""
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

PRODUCT = '/opt/hb-dsh/bin/dsh-from-snapshot'


def required(name):
    value = os.environ.get(name, '')
    if not value.strip() or value != value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError(f'missing or malformed {name}')
    return value


def launch(product=PRODUCT):  # Python-only injection seam for testing another build
    model = required('HB_MODEL')
    key = required('HB_MODEL_KEY')
    base = required('HB_MODEL_URL')
    url = urlsplit(base)
    if (url.scheme not in ('http', 'https') or not url.hostname or url.username is not None
            or url.password is not None or url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError('HB_MODEL_URL must be an HTTP(S) gateway origin')
    if required('HB_SETTING_REASONING_EFFORT') != 'max':
        raise ValueError('HB_SETTING_REASONING_EFFORT must be max')
    unknown = set(k for k in os.environ if k.startswith('HB_SETTING_')) - {'HB_SETTING_REASONING_EFFORT'}
    if unknown:
        raise ValueError('unsupported HB_SETTING_* variable(s); expected only reasoning effort')
    home = Path(tempfile.mkdtemp(prefix='alw-dsh-'))
    # JSON is valid YAML. No interpolation, shell eval, secret in argv or patch, or
    # edits under the operator's existing DSH_HOME. This directory lives in the
    # disposable task environment (session history is sensitive).
    overlay = home / 'route.yml'
    overlay.write_text(json.dumps([
        # The shipped title generator makes an extra thinking-disabled call.
        # Do not send native session logs or inventory as custom API fields.
        {'id': 'session-title-llm', 'disabled': True},
        {'id': 'session-log-deepseek', 'disabled': True},
        {'id': 'plugin-package-inventory-deepseek', 'disabled': True},
        {'id': 'agent-default-model', 'config': {
            'provider': 'deepseek-official', 'model': model, 'reasoningEffort': 'max'}},
        {'id': 'llm-deepseek', 'config': {
            'baseURL': base, 'apiKeyEnv': 'HB_MODEL_KEY', 'reasoningEffort': 'max'}},
    ]), encoding='utf-8')
    env = {k: v for k, v in os.environ.items() if not k.startswith('DSH_')}
    env.update(DSH_HOME=str(home), HB_MODEL_KEY=key, DEEPSEEK_BASE_URL=base)
    argv = [product, 'headless', '--patch', str(overlay), '--json',
            '--permission-mode', 'danger-full-access', '--approval-policy', 'never', '-']
    os.execve(product, argv, env)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 1:
            raise ValueError('takes no CLI arguments; provide the task on stdin')
        launch()
    except (OSError, ValueError) as exc:
        sys.exit(f'alw-dsh: {exc}')
