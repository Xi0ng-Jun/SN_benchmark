"""Start Claude Code directly; stdin carries the task, not command-line text."""
import json
import os
from pathlib import Path
import sys
import tempfile


def launch(fixed, binary='/opt/hb/product/bin/claude'):
    settings = fixed['settings']
    if settings.keys() - {'reasoning_effort', 'max_output_tokens'}:
        raise ValueError('unsupported Claude Code solver setting')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('ANTHROPIC_', 'CLAUDE_'))}
    env.update(ANTHROPIC_BASE_URL=os.environ['HB_MODEL_URL'], ANTHROPIC_API_KEY=os.environ['HB_MODEL_KEY'],
               CLAUDE_CONFIG_DIR=tempfile.mkdtemp(prefix='hb-claude-'),
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1')
    args = [binary, '-p', '--model', fixed['model'], '--permission-mode', 'bypassPermissions']
    effort = settings.get('reasoning_effort')
    if effort is not None:
        if effort not in ('low', 'medium', 'high', 'max'):
            raise ValueError('unsupported Claude Code reasoning effort')
        args += ['--effort', effort]
        env['CLAUDE_CODE_EFFORT_LEVEL'] = effort
    cap = settings.get('max_output_tokens')
    if cap is not None:
        if not str(cap).isascii() or not str(cap).isdecimal() or int(cap) <= 0:
            raise ValueError('expected positive max_output_tokens')
        env['CLAUDE_CODE_MAX_OUTPUT_TOKENS'] = str(cap)
    harness = Path(os.environ['HB_HARNESS'])
    guidance = harness / 'CLAUDE.md'
    if guidance.is_file() and guidance.stat().st_size:
        args += ['--append-system-prompt', guidance.read_text()]
    os.execve(binary, args, env)


if __name__ == '__main__':
    if len(sys.argv) != 1:
        sys.exit('takes the task on stdin only')
    launch(json.loads(Path('/opt/hb/fixed.json').read_bytes()))
