"""Store an explicitly attached file without replacing an existing upload."""
import os
import re

_SEQUENCE = re.compile(r"^([0-9]{2,12})_")

async def store_upload(directory, name, incoming, *, first=None):
    """Return the chosen destination and byte count. Numbered names remain readable."""
    if first is None:
        with os.scandir(directory) as entries:
            first = max((int(m[1]) for e in entries if (m := _SEQUENCE.match(e.name))), default=0) + 1
    number = first
    while True:
        dest = os.path.join(directory, f"{number:02d}_{name}")
        try:
            out = open(dest, "xb")
        except FileExistsError:
            number += 1
            continue
        break
    identity = None
    try:
        with out:
            identity = os.fstat(out.fileno())
            size = 0
            while chunk := await incoming.read(1024 * 1024):
                out.write(chunk)
                size += len(chunk)
        return dest, size
    except BaseException:
        # Clean up our partial transfer, not a replacement placed by someone else.
        try:
            if identity is not None and os.path.samestat(identity, os.stat(dest, follow_symlinks=False)):
                os.unlink(dest)
        except OSError:
            pass
        raise
