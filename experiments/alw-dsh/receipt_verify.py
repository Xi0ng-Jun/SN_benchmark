"""Check the receipt from a finished ALW paper-v1 verify directory (not solver out/).

The trusted OTA verifier's tests/tools/eda/evaluate.py freezes submission/layout.gds
into evaluation/snapshot/submission, records its SHA-256 in metrics.json, and
passes that frozen file to the stages. ALW runner.py collects /logs/verifier.
"""
import hashlib
import json
from pathlib import Path
import stat


def _read_evidence(path: Path, limit: int) -> bytes:
    """Read fixed paths in a private, quiescent audit directory after ALW exits."""
    try:
        if path.resolve(strict=True) != path.absolute():
            raise ValueError('receipt path must not traverse links')
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError('unexpected receipt file type or size')
        with path.open('rb') as f:
            data = f.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError('receipt changed while being read')
        return data
    except (OSError, RuntimeError) as error:
        raise ValueError('missing or unreadable verifier receipt evidence') from error


def verify_receipt(private_verify_dir: Path, expected_bytes: bytes) -> dict:
    """Return only byte count, SHA-256, and confirmations; raise ValueError on failure.

    private_verify_dir is the directory passed to `alw verify --out` (under
    HB_PRIVATE_SCORE), *not* the public projected copy. Caller is responsible
    for using a fresh output directory and separately checking scoring status.
    No score threshold or GDS geometry/filename search is used here.
    """
    if not isinstance(expected_bytes, bytes) or not expected_bytes:
        raise ValueError('expected a nonempty byte fixture')
    evaluation = private_verify_dir / 'verifier/evaluation'
    frozen = _read_evidence(evaluation / 'snapshot/submission/layout.gds', len(expected_bytes))
    if frozen != expected_bytes:
        raise ValueError('verifier snapshot differs from the expected GDS')
    digest = hashlib.sha256(expected_bytes).hexdigest()
    try:
        metrics = json.loads(_read_evidence(evaluation / 'metrics.json', 16 * 1024 * 1024))
        declared = metrics['snapshot_hashes']['submission']['layout.gds']
        present = metrics['submission_present']
    except (TypeError, KeyError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError('malformed verifier snapshot metadata') from error
    if present is not True or declared != digest:
        raise ValueError('verifier did not report receiving the expected GDS digest')
    return {'verifier_snapshot_matches': True, 'verifier_digest_matches': True,
            'gds_bytes': len(expected_bytes), 'sha256': digest}
