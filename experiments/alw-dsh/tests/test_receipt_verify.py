"""Offline verifier-side receipt fixtures. No Docker or model calls."""
import hashlib
import json
from pathlib import Path
import runpy

import pytest

verify = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'receipt_verify.py'))['verify_receipt']
GDS = b'controlled receipt fixture'
DIGEST = hashlib.sha256(GDS).hexdigest()


@pytest.mark.parametrize('case', ['success', 'different_bytes', 'wrong_hash', 'missing', 'empty',
                                  'public_only', 'wrong_present', 'symlink'])
def test_receipt(tmp_path, case):
    evaluation = tmp_path / 'verifier/evaluation'
    gds = evaluation / 'snapshot/submission/layout.gds'
    gds.parent.mkdir(parents=True)
    m = {'submission_present': case != 'wrong_present', 'score': 0.0,
         'snapshot_hashes': {'submission': {'layout.gds': 'F' * 64 if case == 'wrong_hash' else DIGEST}}}
    (evaluation / 'metrics.json').write_text(json.dumps(m))
    if case == 'symlink':
        (tmp_path / 'other').write_bytes(GDS)
        gds.symlink_to(tmp_path / 'other')
    elif case == 'public_only':
        # A positive metrics hash and solver copy do not prove the private snapshot exists.
        (tmp_path / 'layout.gds').write_bytes(GDS)
    elif case != 'missing':
        gds.write_bytes((b'X' + GDS[1:]) if case == 'different_bytes' else GDS)
    if case == 'success':
        assert verify(tmp_path, GDS) == {'verifier_snapshot_matches': True, 'verifier_digest_matches': True,
                                          'gds_bytes': len(GDS), 'sha256': DIGEST}
    else:
        with pytest.raises(ValueError):
            verify(tmp_path, b'' if case == 'empty' else GDS)
