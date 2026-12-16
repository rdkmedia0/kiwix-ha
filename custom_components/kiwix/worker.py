"""The helper process that does all libzim work.

python-libzim keeps Python's global lock while it opens, searches and reads an archive. In Home Assistant's own
process that stops everything else (the frontend, other integrations) for as long as the disk takes, even from
an executor thread. Here it only stops this process.

Run as a script by `backend.py`, never imported by Home Assistant. Messages both ways are a 4-byte length and a
pickle: requests are (number, method, arguments), replies (number, succeeded, result or exception). A scan also
sends (number, None, (files done, files in all, the book just read or None)) as it goes.
"""

from __future__ import annotations

import importlib.util
import os
import pickle
import struct
import sys
import threading
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, BinaryIO

HEADER = struct.Struct(">I")
METHODS = ("rescan", "warm", "books", "search", "get_article", "get_resource", "documents", "delete")


def _load_library(name: str) -> types.ModuleType:
    """library.py under the name Home Assistant knows it by, so that its dataclasses unpickle there.

    The parent packages are empty stand-ins: the real ones would import all of Home Assistant.
    """
    parts = name.split(".")
    for end in range(1, len(parts)):
        package = types.ModuleType(".".join(parts[:end]))
        package.__path__ = []
        sys.modules[package.__name__] = package
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("library.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _read(stream: BinaryIO) -> Any:
    header = stream.read(HEADER.size)
    if len(header) < HEADER.size:
        return None  # Home Assistant closed the pipe, or is gone
    return pickle.loads(stream.read(HEADER.unpack(header)[0]))


def main(module_name: str, folders: list[str]) -> None:
    requests = sys.stdin.buffer
    replies = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # anything a library prints must not end up among the replies
    library = _load_library(module_name).ZimLibrary(folders)
    lock = threading.Lock()

    def send(data: bytes) -> None:
        with lock:
            replies.write(HEADER.pack(len(data)) + data)
            replies.flush()

    def answer(number: int, method: str, args: tuple) -> None:
        if method == "rescan":
            args = (*args, lambda *step: send(pickle.dumps((number, None, step))))
        try:
            if method not in METHODS:
                raise ValueError(method)
            ok, result = True, getattr(library, method)(*args)
        except Exception as err:  # noqa: BLE001 - it is raised again in Home Assistant
            ok, result = False, err
        try:
            data = pickle.dumps((number, ok, result))
        except Exception:  # noqa: BLE001 - an exception that cannot travel
            data = pickle.dumps((number, False, RuntimeError(repr(result))))
        send(data)

    # a long search must not make a page wait
    pool = ThreadPoolExecutor(max_workers=4)
    while (request := _read(requests)) is not None:
        pool.submit(answer, *request)
    os._exit(0)  # do not wait for a read that may be stuck on a disk


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
