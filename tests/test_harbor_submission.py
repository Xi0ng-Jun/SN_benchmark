import os

import pytest

from harness_builder.harbor.files.submission import snapshot


def test_select_declared_inputs(tmp_path):
    product = tmp_path / 'product'
    answer = product / 'artifacts' / 'answer'
    answer.mkdir(parents=True)
    (answer / 'layout').write_bytes(b'\x00layout')
    (answer.parent / 'extra').write_text('not declared')
    dest = tmp_path / 'snapshot'
    paths = ['/work/answer', '/other/missing']
    assert snapshot(product, dest, paths) == {'/work/answer': 'answer'}
    assert list(dest.iterdir()) == [dest / 'answer']
    assert (dest / 'answer/layout').read_bytes() == b'\x00layout'
    assert (answer / 'layout').is_file() and (answer.parent / 'extra').is_file()


def test_missing_submission_is_empty(tmp_path):
    product = tmp_path / 'product'; product.mkdir()
    dest = tmp_path / 'snapshot'
    assert snapshot(product, dest, ['/work/answer']) == {}
    assert not list(dest.iterdir())


@pytest.mark.parametrize('bad', ['symlink', 'dirlink', 'hardlink', 'fifo'])
def test_unsafe_inputs_are_not_copied(tmp_path, bad):
    product = tmp_path / 'product'
    root = product / 'artifacts'; root.mkdir(parents=True)
    src = root / 'answer'
    target = tmp_path / 'hidden'; target.write_text('private')
    if bad == 'symlink':
        src.symlink_to(target)
    elif bad == 'dirlink':
        src.mkdir(); (src / 'link').symlink_to(tmp_path)
    elif bad == 'hardlink':
        os.link(target, src)
    else:
        os.mkfifo(src)
    dest = tmp_path / 'snapshot'
    with pytest.raises((ValueError, OSError)):
        snapshot(product, dest, ['/work/answer'])
    assert all(not f.is_file() for f in dest.rglob('*'))
