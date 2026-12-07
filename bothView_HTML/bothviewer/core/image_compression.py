"""Verified, atomic, lossless post-recording compression of Bayer PGM files."""
import gzip
import errno
import shutil
import hashlib
import os
from pathlib import Path
import tempfile
import time


def _digest(stream):
    digest = hashlib.sha256()
    size = 0
    while True:
        block = stream.read(1024 * 1024)
        if not block:
            break
        digest.update(block)
        size += len(block)
    return size, digest.digest()


def compress_pgm(path):
    """Remove the original only after verifying a smaller durable gzip copy.

    Existing destinations are never overwritten. A crash may leave both copies;
    readers prefer the original and a later retry safely verifies the gzip copy.
    """
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.suffix != ".pgm":
        raise ValueError("Expected a regular PGM file")
    destination = path.with_name(path.name + ".gz")
    temporary = None
    try:
        with path.open("rb") as source:
            original = _digest(source)
        if not destination.exists():
            fd, temporary = tempfile.mkstemp(prefix=".pgm-compress-", dir=path.parent)
            with os.fdopen(fd, "wb") as output:
                with gzip.GzipFile(filename="", mode="wb", fileobj=output,
                                   compresslevel=6, mtime=0) as compressed:
                    with path.open("rb") as source:
                        while True:
                            block = source.read(1024 * 1024)
                            if not block:
                                break
                            compressed.write(block)
                output.flush()
                os.fsync(output.fileno())
            candidate = Path(temporary)
        else:
            candidate = destination
        if candidate.is_symlink():
            raise ValueError("Compressed destination must not be a symlink")
        with gzip.open(candidate, "rb") as restored:
            if _digest(restored) != original:
                raise ValueError("Lossless compression verification failed")
        with path.open("rb") as source:
            if _digest(source) != original:
                raise ValueError("Original changed during compression")
        compressed_size = candidate.stat().st_size
        if compressed_size >= original[0]:
            return dict(compressed=False, original_bytes=original[0], stored_bytes=original[0])
        if temporary:
            # Exclusive creation prevents overwriting a destination created meanwhile.
            try:
                os.link(temporary, destination)
            except OSError as exc:
                if exc.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV):
                    raise
                # exFAT USB disks do not support hard links. Exclusive creation
                # protects existing files; readers still prefer the original.
                created = False
                try:
                    with destination.open("xb") as output:
                        created = True
                        with open(temporary, "rb") as source:
                            shutil.copyfileobj(source, output, 1024 * 1024)
                        output.flush()
                        os.fsync(output.fileno())
                    with gzip.open(destination, "rb") as restored:
                        if _digest(restored) != original:
                            raise ValueError("Published gzip verification failed")
                except Exception:
                    if created:
                        destination.unlink(missing_ok=True)
                    raise
            os.unlink(temporary)
            temporary = None
        path.unlink()
        return dict(compressed=True, original_bytes=original[0], stored_bytes=compressed_size)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def compress_recording_images(images_path):
    started = time.monotonic()
    result = dict(format="pgm.gz", verification="SHA-256 of full restored PGM",
                  compressed_frames=0, unchanged_frames=0, failed_frames=0,
                  original_bytes=0, stored_bytes=0, errors=[])
    for path in sorted(Path(images_path).glob("*.pgm")):
        try:
            item = compress_pgm(path)
            result["compressed_frames" if item["compressed"] else "unchanged_frames"] += 1
            result["original_bytes"] += item["original_bytes"]
            result["stored_bytes"] += item["stored_bytes"]
        except Exception as exc:
            result["failed_frames"] += 1
            if len(result["errors"]) < 20:
                result["errors"].append(dict(filename=path.name, error=str(exc)))
    result["saved_bytes"] = result["original_bytes"] - result["stored_bytes"]
    result["duration_seconds"] = round(time.monotonic() - started, 3)
    return result


def stored_image_path(path):
    """Resolve the original audit filename without rewriting immutable CSV logs."""
    path = os.fspath(path)
    if os.path.isfile(path):
        return path
    if path.endswith(".pgm") and os.path.isfile(path + ".gz"):
        return path + ".gz"
    if path.endswith(".pgm") and os.path.isfile(path[:-4] + ".jpg"):
        return path[:-4] + ".jpg"
    return path
