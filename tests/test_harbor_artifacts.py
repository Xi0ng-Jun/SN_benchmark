import json
import os

import pytest

from harness_builder.harbor.files.artifacts import artifact_names, collect_artifacts


@pytest.mark.parametrize('paths', [[], ['relative'], ['/'], ['/work/../file'],
                                   ['/one/out', '/two/out'], ['/work/manifest.json']])
def test_ambiguous_or_invalid_declarations(paths):
    with pytest.raises(ValueError):
        artifact_names(paths)


def test_collect_declared_files_and_directories_only(tmp_path):
    trial = tmp_path / 'trial'
    downloads = trial / 'artifacts'
    nested = downloads / 'submission' / 'nested'
    nested.mkdir(parents=True)
    (nested / 'diagram').write_bytes(b'layout')
    (nested / 'alias').symlink_to(tmp_path)
    os.mkfifo(nested / 'pipe')
    (downloads / 'answer.txt').write_text('answer')
    (downloads / 'failed').write_text('stale')
    (downloads / 'extra').write_text('not declared')
    paths = ['/circuit/submission', '/work/answer.txt', '/work/failed', '/work/missing']
    (downloads / 'manifest.json').write_text(json.dumps([
        {'source': path, 'status': 'failed' if path.endswith('failed') else 'ok'}
        for path in [*paths, '/work/extra']]))
    result = collect_artifacts(trial, tmp_path, paths)
    assert result == {paths[0]: 'artifacts/submission', paths[1]: 'artifacts/answer.txt',
                      paths[2]: None, paths[3]: None}
    target = tmp_path / 'artifacts'
    assert sorted(p.name for p in target.iterdir()) == ['answer.txt', 'submission']
    assert (target / 'answer.txt').read_text() == 'answer'
    children = list((target / 'submission/nested').iterdir())
    assert len(children) == 1 and children[0].read_bytes() == b'layout'


def test_symlinked_download_directory_not_trusted(tmp_path):
    trial = tmp_path / 'trial'
    trial.mkdir()
    external = tmp_path / 'unrelated'
    external.mkdir()
    (external / 'answer').write_text('outside trial')
    (external / 'manifest.json').write_text('[{"source":"/task/answer","status":"ok"}]')
    (trial / 'artifacts').symlink_to(external)
    assert collect_artifacts(trial, tmp_path, ['/task/answer']) == {'/task/answer': None}
    assert not list((tmp_path / 'artifacts').iterdir())
