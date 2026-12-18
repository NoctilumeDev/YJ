"""Verify a downloaded evidence release; optionally restore its original relative tree.

Usage: python restore_evidence.py RELEASE_DIRECTORY [--output NEW_DIRECTORY]
No third-party dependencies. Refuses path traversal or overwriting different files.
"""
import argparse, gzip, hashlib, json, os, pathlib, zipfile

def native(path):
    absolute = os.path.abspath(str(path))
    return ('\\\\?\\' + absolute) if os.name == 'nt' and not absolute.startswith('\\\\?\\') else absolute

def safe_member(value):
    path = pathlib.PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or any(':' in part for part in path.parts):
        raise ValueError('Unsafe archive member: ' + value)
    return path

def verify(directory, output=None, manifest_name='evidence-manifest.json'):
    path = directory / manifest_name
    if not path.exists() and path.with_name(path.name + '.gz').exists():
        path = path.with_name(path.name + '.gz')
    raw = gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes()
    manifest = json.loads(raw)
    archives, checked = {}, {}
    try:
        for row in manifest['files']:
            asset = directory / safe_member(row['asset'])
            key = (row['asset'], row['member'])
            if key not in checked or output is not None:
                if row['member'] is None:
                    data = asset.read_bytes()
                else:
                    safe_member(row['member'])
                    if row['asset'] not in archives:
                        archives[row['asset']] = zipfile.ZipFile(asset)
                    data = archives[row['asset']].read(row['member'])
                actual = (len(data), hashlib.sha256(data).hexdigest())
                if actual != (row['bytes'], row['sha256']):
                    raise ValueError('Content mismatch: ' + row['path'])
                checked[key] = actual
                if output is not None:
                    relative = safe_member(row.get('original_member', row['member']))
                    target = output.joinpath(*relative.parts)
                    os.makedirs(native(target.parent), exist_ok=True)
                    if os.path.exists(native(target)):
                        with open(native(target), 'rb') as f:
                            if hashlib.sha256(f.read()).hexdigest() != row['sha256']:
                                raise ValueError('Refusing to overwrite: ' + str(target))
                    else:
                        with open(native(target), 'xb') as f:
                            f.write(data)
            if checked[key] != (row['bytes'], row['sha256']):
                raise ValueError('Conflicting manifest mapping: ' + row['path'])
        return {'files': len(manifest['files']), 'unique_members': len(checked), 'verified': True}
    finally:
        for archive in archives.values():
            archive.close()

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=pathlib.Path)
    parser.add_argument('--output', type=pathlib.Path)
    parser.add_argument('--manifest', default='evidence-manifest.json')
    args = parser.parse_args()
    print(json.dumps(verify(args.directory, args.output, args.manifest)))
