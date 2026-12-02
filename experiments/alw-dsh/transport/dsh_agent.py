"""Custom Harbor 0.24.0 agent, imported on the host (not a built-in CLI adapter)."""
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.base import BaseAgent


class DSHAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return 'deepseek-harness'

    def version(self):
        # The specific product build belongs to the pinned agent image.
        return None

    async def setup(self, environment):
        from isolation import audit
        audit(self.logs_dir)  # inspect on the Harbor host; never mount Docker into the task
        result = await environment.exec('test -x /opt/hb-harness/start && '
                                        'test -r /opt/harness/bin/entry.py && '
                                        'test -r /opt/harness/bin/launch.py && '
                                        'test -x /opt/hb-dsh/bin/dsh-from-snapshot')
        if result.return_code:
            raise RuntimeError('DSH harness, launcher or product missing in task environment')

    async def run(self, instruction, environment, context):
        # Upload bytes, not a shell string; never put the prompt or a key in argv.
        with TemporaryDirectory() as directory:
            prompt = Path(directory) / 'instruction'
            prompt.write_bytes(instruction.encode('utf-8'))
            await environment.upload_file(prompt, '/tmp/hb-task-instruction')
        result = await environment.exec('exec python3 -B /opt/harness/bin/entry.py '
                                        '< /tmp/hb-task-instruction', cwd='/alb-workspace')
        if result.return_code:
            raise RuntimeError(f'DSH transport failed (entry exit {result.return_code}): '
                               f'{(result.stdout or "")[-1000:]}')
        context.metadata = {'transport': self.name(), 'record': 'hb/run.json',
                            'product_stream': 'hb/dsh.ndjson'}
