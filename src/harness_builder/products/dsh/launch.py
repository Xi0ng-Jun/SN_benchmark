"""Start the read-only DSH distribution with an attempt-local headless profile."""
import json
import os
from pathlib import Path
import sys
import tempfile


def launch(fixed, binary='/opt/hb/product/bin/dsh'):
    settings = fixed['settings']
    if settings.keys() - {'reasoning_effort'}:
        raise ValueError('unsupported DSH solver setting')
    effort = settings.get('reasoning_effort')
    if effort is not None and effort not in ('high', 'max'):
        raise ValueError('unsupported DSH reasoning effort')
    base = os.environ['HB_MODEL_URL']
    home = Path(tempfile.mkdtemp(prefix='hb-dsh-'))
    model = {'provider': 'deepseek-official', 'model': fixed['model']}
    provider = {'baseURL': base, 'apiKeyEnv': 'HB_MODEL_KEY'}
    if effort:
        model['reasoningEffort'] = provider['reasoningEffort'] = effort
    overlay = home / 'route.yml'
    overlay.write_text(json.dumps([
        {'id': 'session-title-llm', 'disabled': True},
        {'id': 'session-log-deepseek', 'disabled': True},
        {'id': 'plugin-package-inventory-deepseek', 'disabled': True},
        {'id': 'agent-default-model', 'config': model},
        {'id': 'llm-deepseek', 'config': provider},
    ]))
    env = {k: v for k, v in os.environ.items() if not k.startswith(('DSH_', 'DEEPSEEK_'))}
    env.update(DSH_HOME=str(home), DSH_TELEMETRY_DISABLED='1', DEEPSEEK_BASE_URL=base)
    os.execve(binary, [binary, 'headless', '--patch', str(overlay), '--json', '--permission-mode',
                       'danger-full-access', '--approval-policy', 'never', '-'], env)


if __name__ == '__main__':
    if len(sys.argv) != 1:
        sys.exit('takes the task on stdin only')
    launch(json.loads(Path('/opt/hb/fixed.json').read_bytes()))
