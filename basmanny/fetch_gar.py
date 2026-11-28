"""Download just the Moscow members needed to rebuild the Basmanny GAR index."""

import argparse
import io
import shutil
import struct
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile


MEMBERS = {
    "77/AS_ADDR_OBJ_": "AS_ADDR_OBJ",
    "77/AS_HOUSES_": "AS_HOUSES",
    "77/AS_MUN_HIERARCHY_": "AS_MUN_HIERARCHY",
    "AS_HOUSE_TYPES_": "AS_HOUSE_TYPES",
    "AS_ADDHOUSE_TYPES_": "AS_ADDHOUSE_TYPES",
}


class ZipTail(io.BytesIO):
    def __init__(self, tail, archive_size):
        super().__init__(tail)
        self.start = archive_size - len(tail)

    def seek(self, offset, whence=0):
        super().seek(offset - self.start if whence == 0 else offset, whence)
        return self.tell()

    def tell(self):
        return super().tell() + self.start


def request_range(url, selection):
    response = urlopen(Request(url, headers={"Range": f"bytes={selection}"}), timeout=60)
    if response.status != 206:
        response.close()
        raise ValueError("The GAR server did not return a partial response")
    return response


def fetch_member(url, member, output):
    if output.exists() and output.stat().st_size == member.compress_size:
        return
    offset = member.header_offset
    with request_range(url, f"{offset}-{offset + 29}") as response:
        header = response.read()
    if header[:4] != b"PK\x03\x04" or member.compress_type != 8:
        raise ValueError(f"Unexpected ZIP member {member.filename}")
    name_size, extra_size = struct.unpack_from("<HH", header, 26)
    start = offset + 30 + name_size + extra_size
    end = start + member.compress_size - 1
    staging = output.with_suffix(".part")
    with request_range(url, f"{start}-{end}") as response, staging.open("wb") as stream:
        if response.headers["Content-Range"].split("/")[0] != f"bytes {start}-{end}":
            raise ValueError(f"Unexpected range for {member.filename}")
        shutil.copyfileobj(response, stream, length=256 * 1024)
    if staging.stat().st_size != member.compress_size:
        raise ValueError(f"Incomplete ZIP member {member.filename}")
    staging.replace(output)
    print(f"{output.name} ({member.compress_size} bytes)", flush=True)


def download(snapshot, directory):
    url = f"https://fias-file.nalog.ru/downloads/{snapshot:%Y.%m.%d}/gar_xml.zip"
    with request_range(url, "-1048576") as response:
        archive_size = int(response.headers["Content-Range"].split("/")[-1])
        tail = response.read(1048577)
    if len(tail) > 1048576:
        raise ValueError("Unexpected length of ZIP tail")
    with ZipFile(ZipTail(tail, archive_size)) as archive:
        entries = archive.infolist()
    directory.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as executor:
        jobs = []
        for prefix, name in MEMBERS.items():
            member, = [
                entry for entry in entries
                if entry.filename.startswith(prefix) and entry.filename[len(prefix):].split("_")[0].isdigit()
            ]
            jobs.append(executor.submit(fetch_member, url, member, directory / f"{name}.deflate"))
        for job in jobs:
            job.result()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=date.fromisoformat)
    parser.add_argument("source_dir", type=Path)
    args = parser.parse_args()
    download(args.snapshot, args.source_dir)
