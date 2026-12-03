"""Snapshot declared scoring inputs from a potentially live, untrusted directory."""
from contextlib import contextmanager
import os
import shutil
import stat

if __package__:
    from .artifacts import artifact_names
else:
    from artifacts import artifact_names


@contextmanager
def opened(name, flags, parent=None):
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def copy_entry(parent, name, dst):
    with opened(name, os.O_RDONLY, parent) as fd:
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            dst.mkdir()
            for child in os.listdir(fd):
                copy_entry(fd, child, dst / child)
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            with os.fdopen(fd, 'rb', closefd=False) as src, dst.open('xb') as out:
                shutil.copyfileobj(src, out)
        else:
            raise ValueError('unsafe file in submission')


def snapshot(product, dest, paths):
    """Return the container destination and staged basename for each present input."""
    names = artifact_names(paths)
    dest.mkdir(mode=0o700)
    entries = {}
    with opened(product, os.O_RDONLY | os.O_DIRECTORY) as root:
        if 'artifacts' not in os.listdir(root):
            return entries  # empty submission: the native verifier still runs
        with opened('artifacts', os.O_RDONLY | os.O_DIRECTORY, root) as source:
            present = set(os.listdir(source))
            for remote, name in names.items():
                if name in present:
                    copy_entry(source, name, dest / name)
                    entries[remote] = name
    return entries
