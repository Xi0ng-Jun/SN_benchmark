import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from harness_builder.products.claude_code import launch as claude
from harness_builder.products.dsh import launch as dsh


@pytest.mark.parametrize('adapter', [claude, dsh])
def test_product_process(tmp_path, adapter):
    root = Path(adapter.__file__).parent
    product = json.loads((root / 'product.json').read_bytes())
    harness = root / product['harness']
    assert os.access(harness / 'start', os.X_OK) and (harness / 'MANIFEST.md').stat().st_size
    fake = tmp_path / 'product'
    fake.write_text(f'#!{sys.executable}\n' + '''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
assert 'unit-key' not in args
if args[0] == 'headless':
    patch = Path(args[args.index('--patch') + 1])
    assert patch.parent == Path(os.environ['DSH_HOME']) and 'unit-key' not in patch.read_text()
    rows = {r['id']: r for r in json.loads(patch.read_bytes())}
    config = rows['agent-default-model']['config']
    assert config['model'] == 'unit-model' and config['reasoningEffort'] == 'high'
    cfg = rows['llm-deepseek']['config']
    assert cfg['baseURL'] == 'http://127.0.0.1:12345' and os.environ[cfg['apiKeyEnv']] == 'unit-key'
    assert args[-1] == '-'
else:
    assert '-p' in args and args[args.index('--model') + 1] == 'unit-model'
    assert args[args.index('--effort') + 1] == 'high'
    assert os.environ['CLAUDE_CODE_MAX_OUTPUT_TOKENS'] == '2048'
    assert os.environ['ANTHROPIC_BASE_URL'] == 'http://127.0.0.1:12345'
    assert os.environ['ANTHROPIC_API_KEY'] == 'unit-key'
sys.stdout.buffer.write(sys.stdin.buffer.read())
''')
    fake.chmod(0o755)
    settings = {'reasoning_effort': 'high'}
    if adapter is claude:
        settings['max_output_tokens'] = '2048'
    fixed = json.dumps({'model': 'unit-model', 'settings': settings})
    command = 'import sys,json,launch;launch.launch(json.loads(sys.argv[1]),sys.argv[2])'
    env = dict(PATH=os.environ['PATH'], HB_MODEL_URL='http://127.0.0.1:12345', HB_MODEL_KEY='unit-key',
               HB_HARNESS=str(harness), HB_MODEL='ignore-me', TMPDIR=str(tmp_path))
    prompt = b'literal task: $(text)\n'
    result = subprocess.run([sys.executable, '-B', '-c', command, fixed, str(fake)], cwd=root,
                            env=env, input=prompt, capture_output=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert result.stdout == prompt


@pytest.mark.parametrize('adapter', [claude, dsh])
def test_unknown_product_setting_rejected(adapter):
    with pytest.raises(ValueError, match='unsupported'):
        adapter.launch({'settings': {'typo': 'high'}})
