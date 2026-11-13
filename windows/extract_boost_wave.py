"""Extract the pinned Boost.Wave archive with Unicode-safe Windows file APIs.

The CMake/libarchive extractor can fail on the utf8-test directory on Japanese
Windows. Keep every upstream file, including that directory, and verify the
original vcpkg SHA512 before writing anything. This helper is specific to 1.84.0.
"""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import shutil
import tarfile

SHA512 = ('eb39127042795c21ccfb6e92edde0feaeea1e5cc79305a5993104fadba02dc61f841d9ea'
          '7b1dbc6e0ea702377e6f563ee623c0ddd99eb5dd729105866b03e766')
SOURCE_ROOT = 'wave-boost-1.84.0'


def validate_members(members, destination):
    """Validate the whole archive before extracting; never follow archive links."""
    for member in members:
        path = PurePosixPath(member.name)
        if (not path.parts or path.parts[0] != SOURCE_ROOT or path.is_absolute()
                or '..' in path.parts or '\\' in member.name
                or any(':' in part for part in path.parts)
                or not (member.isdir() or member.isfile())):
            raise ValueError('Unexpected Boost.Wave archive entry: '+member.name)
        if not (destination.joinpath(*path.parts).resolve().is_relative_to(destination)):
            raise ValueError('Archive entry escapes the destination: '+member.name)


def extract(archive, destination):
    archive = Path(archive).resolve()
    destination = Path(destination).resolve()
    digest = hashlib.sha512(archive.read_bytes()).hexdigest()
    if digest != SHA512:
        raise ValueError('Boost.Wave SHA512 mismatch; the archive has not been extracted.')
    with tarfile.open(archive, mode='r:gz', encoding='utf-8') as source:
        members = source.getmembers()
        validate_members(members, destination)
        destination.mkdir(parents=True, exist_ok=True)
        for member in members:
            target = destination.joinpath(*PurePosixPath(member.name).parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(member) as reader, target.open('wb') as writer:
                    shutil.copyfileobj(reader, writer)
    if not (destination/SOURCE_ROOT/'build/Jamfile.v2').is_file():
        raise ValueError('The extracted Boost.Wave source is incomplete.')
    print(f'Boost.Wave 1.84.0: SHA512 verified; {len(members)} entries extracted with Unicode filenames.', flush=True)
    return destination/SOURCE_ROOT


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    extract(args.archive, args.destination)
