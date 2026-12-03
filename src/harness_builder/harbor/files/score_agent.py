"""Harbor scoring agent. Restore the host's immutable snapshot, then yield to the verifier."""
import json
from pathlib import Path, PurePosixPath
import shlex

from harbor.agents.base import BaseAgent
from isolation import audit


class SubmissionAgent(BaseAgent):
    @staticmethod
    def name():
        return 'hb-submission'

    def version(self):
        return None

    async def setup(self, environment):
        self.checked = None
        audit(self.logs_dir, 'score')
        self.checked = environment

    async def run(self, instruction, environment, context):
        if environment is not getattr(self, 'checked', None) or environment is None:
            raise RuntimeError('submission environment not audited')
        # Host-only files, outside the mounted trial logs. The candidate cannot
        # supply its own destination map or select the host paths to upload.
        trial = Path(self.logs_dir).resolve().parent
        job = trial.parent
        if not job.name.startswith('hb-score-') or job.parent.name != 'harbor':
            raise ValueError('unexpected scoring trial directory')
        hb = job.parent.parent / 'hb'
        entries = json.loads((hb / 'submission.json').read_bytes())
        for remote, name in entries.items():
            dst = PurePosixPath(remote)
            if not dst.is_absolute() or '..' in dst.parts or dst.name != name or not name:
                raise ValueError('invalid submission map')
            src = hb / 'inputs' / name
            if src.is_dir():
                # Upload each regular file to its exact name, including when
                # the image already contains the declared directory.
                folders = [src, *(p for p in src.rglob('*') if p.is_dir())]
                files = [p for p in src.rglob('*') if p.is_file()]
            else:
                folders, files = [], [src]
            for folder in folders or [src.parent]:
                target = dst / folder.relative_to(src) if folders else dst.parent
                result = await environment.exec('mkdir -p -- ' + shlex.quote(str(target)))
                if result.return_code != 0:
                    raise RuntimeError('cannot create submission directory')
            for path in files:
                await environment.upload_file(path, str(dst / path.relative_to(src)) if folders else remote)
        context.metadata = {'restored': len(entries)}
