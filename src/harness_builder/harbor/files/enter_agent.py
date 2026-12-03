"""Run one argv in the audited exchange directory, without a model or verifier."""
import json
from pathlib import Path
import shlex

from harbor.agents.base import BaseAgent
from isolation import audit


class CommandAgent(BaseAgent):
    @staticmethod
    def name():
        return 'hb-command'

    def version(self):
        return None

    async def setup(self, environment):
        audit(self.logs_dir, 'enter')
        self.checked = environment

    async def run(self, instruction, environment, context):
        if environment is not getattr(self, 'checked', None) or environment is None:
            raise RuntimeError('command environment not audited')
        trial = Path(self.logs_dir).resolve().parent
        hb = trial.parent.parent.parent / 'hb'
        argv = json.loads((hb / 'argv.json').read_bytes())
        # Harbor's text ExecResult cannot carry arbitrary bytes. Its log channel can.
        cmd = 'exec ' + shlex.join(argv) + ' > /logs/agent/command.stdout 2> /logs/agent/command.stderr'
        result = await environment.exec(cmd, cwd='/hb-work')
        (hb / 'command-result.json').write_text(json.dumps({'trial': trial.name, 'code': result.return_code}))
        context.metadata = {'return_code': result.return_code}
