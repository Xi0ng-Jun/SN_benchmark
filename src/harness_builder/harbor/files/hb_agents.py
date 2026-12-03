"""Harbor host-side adapter: the staged harness, not Harbor, launches the solver."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from harbor.agents.base import BaseAgent

if __package__:
    from .isolation import audit
else:  # imported as hb_agents:SolverAgent by the staged scenario
    from isolation import audit


class SolverAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return 'hb-solver'

    def version(self):
        return None

    async def setup(self, environment):
        self._checked = None
        audit(self.logs_dir)
        result = await environment.exec('test -x /opt/hb-harness/start && '
                                        'test -r /opt/hb/bin/entry.py && '
                                        'test -r /opt/hb/launch.py && test -d /opt/hb/product')
        if result.return_code:
            raise RuntimeError('solver runtime or harness is missing')
        self._checked = environment

    async def run(self, instruction, environment, context):
        if environment is not getattr(self, '_checked', None) or environment is None:
            raise RuntimeError('solver environment has not passed setup')
        remote = f'/tmp/hb-instruction-{uuid4().hex}'
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'instruction'
            path.write_bytes(instruction.encode('utf-8'))
            await environment.upload_file(path, remote)
        result = await environment.exec(f'exec python3 -B /opt/hb/bin/entry.py < {remote}')
        if result.return_code:
            raise RuntimeError(f'solver entry failed (exit {result.return_code})')
        context.metadata = {'transport': self.name(), 'record': 'hb/run.json'}
