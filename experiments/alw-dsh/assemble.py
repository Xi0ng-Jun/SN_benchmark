#!/usr/bin/env python3
"""Create a fresh, standalone ALW scenario. Never prepare inside the original scenario."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ALW = ROOT / 'scenarios/alw'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path, help='new directory outside the repository')
    parser.add_argument('--product', type=Path, required=True, help='clean exported DSH product directory')
    parser.add_argument('--solver-image', required=True, help='ALW base plus frozen DSH runtime')
    parser.add_argument('--alw-repo', required=True)
    parser.add_argument('--solver-model', default=(HERE / 'solver-deployment.txt').read_text().strip())
    parser.add_argument('--developer-python', help='original developer image interpreter path')
    args = parser.parse_args()
    product, dest = args.product.resolve(strict=True), args.dest.resolve()
    if (not product.is_dir() or not any(product.iterdir()) or dest.is_relative_to(product)
            or dest.is_relative_to(ROOT) or dest.is_relative_to(Path(args.alw_repo).resolve())):
        parser.error('use non-overlapping paths; destination must be new and outside both repositories')
    # The source exporter produces a lightweight directory, never a working checkout or dependency cache.
    expected = json.loads((HERE / 'product/source-lock.json').read_text())
    found = set()
    for folder, dirs, files in os.walk(product):
        for name in dirs + files:
            if name in {'.git', 'node_modules', '.env'} or (Path(folder) / name).is_symlink():
                parser.error(f'not a clean product export: {Path(folder) / name}')
        for name in files:
            p = Path(folder) / name
            rel = p.relative_to(product).as_posix()
            if not p.is_file() or rel not in {*expected, 'LICENSE'}:
                parser.error(f'unexpected product file: {rel}')
            if rel in expected and hashlib.sha256(p.read_bytes()).hexdigest() != expected[rel]:
                parser.error(f'not a clean v0 file: {rel}')
            found.add(rel)
    if found != {*expected, 'LICENSE'}:
        parser.error('incomplete clean product export')
    dest.mkdir(parents=True, exist_ok=False)
    for name in ('common.py', 'prepare.py', 'score.py', 'enter.py', 'facts.json'):
        shutil.copy2(ALW / name, dest / name)
    # enter.py ordinarily tags its Docker build by task alone. Do not retag
    # the original experiment's image when the DSH and Claude scenarios coexist.
    enter = dest / 'enter.py'
    enter_src = enter.read_text()
    if enter_src.count('"hb-alw-env:"') != 1:
        parser.error('unknown ALW enter image naming; review before assembling')
    enter.write_text(enter_src.replace('"hb-alw-env:"', '"hb-alw-dsh-env:"'))
    shutil.copy2(ALW / 'invalid.py', dest / 'alw_invalid.py')
    shutil.copy2(HERE / 'invalid.py', dest / 'invalid.py')
    # Copy only operational code; never include tests, probe results or research notes in v0/materials.
    for item in (HERE / 'transport').glob('*.py'):
        if not item.name.startswith('test'):
            shutil.copy2(item, dest / item.name)
    if not (dest / 'run.py').is_file():
        parser.error('missing DSH transport')
    shutil.copytree(HERE / 'transport/container', dest / 'container', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(HERE / 'route/launch.py', dest / 'container/launch.py')
    shutil.copytree(HERE / 'v0', dest / 'harness')
    shutil.copytree(product, dest / 'harness/product')
    argv = [sys.executable, '-B', str(dest / 'prepare.py'), '--alw-repo', args.alw_repo,
            '--solver-model', args.solver_model]
    if args.developer_python:
        argv.extend(['--developer-python', args.developer_python])
    subprocess.run(argv, check=True)
    # prepare.py resolved the *original* developer image & interpreter above. Change solver/enter only.
    site_path = dest / 'site.json'
    site = json.loads(site_path.read_text())
    site['agent_image'] = args.solver_image
    site_path.write_text(json.dumps(site, indent=2) + '\n')
    print(f'Scenario: {dest}. Use a NEW state directory for check.')


if __name__ == '__main__':
    main()
