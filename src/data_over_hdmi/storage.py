"""Publish files only after successful encoding or verification."""

import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def staged_output(destination: Path, overwrite: bool):
    if not overwrite and destination.exists():
        raise FileExistsError(
            f"{destination} already exists. Use --overwrite to replace"
        )
    with TemporaryDirectory(dir=destination.parent) as tmp:
        # Only the video writer needs a container suffix.
        suffix = destination.suffix
        if suffix.lower() not in (".avi", ".mkv", ".mp4"):
            suffix = ".part"
        path = Path(tmp) / ("partial" + suffix)
        yield path
        if overwrite:
            os.replace(path, destination)
        else:
            # Linking creates the name atomically, even if a competing writer won.
            os.link(path, destination)


def destination_for(name, output_file, source):
    default_name = "received_" + name
    if len(default_name.encode("utf-8")) > 255:
        default_name = "received_file"
    dest = Path(output_file) if output_file is not None else Path(default_name)
    if source is not None and dest.resolve() == Path(source).resolve():
        raise ValueError("Input and output must be different files")
    return dest
