"""Fail closed on unexpected release members and credential/path-shaped contents."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import zipfile

SECRET = re.compile(rb'(?:gsk_[A-Za-z0-9]{20,}|sk-proj-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|/home/[^\s/]+/|/Users/[^\s/]+/|[A-Za-z]:\\Users\\)')
ROOT_FILES = {'pyproject.toml','README.md','LICENSE','THIRD_PARTY_NOTICES.md','CHANGELOG.md','SECURITY.md','CONTRIBUTING.md','MANIFEST.in','PKG-INFO','setup.cfg'}


def inspect(path):
    wheel = path.suffix == '.whl'
    if wheel:
        with zipfile.ZipFile(path) as archive:
            entries = [(n, archive.read(n)) for n in archive.namelist() if not n.endswith('/')]
    else:
        with tarfile.open(path) as archive:
            entries = []
            for member in archive.getmembers():
                if member.isdir():
                    continue
                assert member.isfile(), 'non-regular source member'
                entries.append((member.name, archive.extractfile(member).read()))
    for name, content in entries:
        parts = PurePosixPath(name).parts
        assert '..' not in parts and not name.startswith('/'), 'unsafe member'
        relative = name if wheel else '/'.join(parts[1:])
        if wheel:
            allowed = (relative.startswith('postmortem_copilot/') and relative.endswith('.py')) or (
                parts[0].endswith('.dist-info') and (len(parts)==2 or (len(parts)==3 and parts[1]=='licenses')))
        else:
            allowed = relative in ROOT_FILES or (
                relative.startswith('src/postmortem_copilot/') and relative.endswith('.py')) or (
                relative.startswith('src/postmortem_copilot.egg-info/') and PurePosixPath(relative).name in {'PKG-INFO','SOURCES.txt','dependency_links.txt','entry_points.txt','requires.txt','top_level.txt'}) or (
                relative.startswith('docs/sdk/') and relative.endswith('.md')) or (
                relative.startswith('examples/standalone/') and relative.endswith(('.py','.md')))
        assert allowed, 'unexpected member: ' + relative
        assert not SECRET.search(content), 'credential or machine path candidate in: ' + relative
    return {'file':path.name,'bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'members':len(entries),'allowlist_passed':True,'credential_path_scan_passed':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifacts',nargs='+',type=Path)
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    result=[inspect(path) for path in args.artifacts]
    encoded=json.dumps(result,indent=2)+'\n'
    if args.report:
        with args.report.open('x') as out:out.write(encoded)
    print(encoded)


if __name__=='__main__':main()
