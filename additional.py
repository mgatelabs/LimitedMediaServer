"""Install optional media tools for an existing Limited Media Server setup."""

import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile


CURL_VERSION = "v2.4.1"
CURL_ASSETS = {
    ("linux", "aarch64", 64): ("aarch64-linux-gnu", "2cac36874c8451d38411cf61ff86c5b66c76828380d949c2f2a35c92a0b6e2c5"),
    ("linux", "aarch64", 32): ("arm-linux-gnueabihf", "bbea55b487acc72236b58501d4382cf9e922ff9d7dedec8d9b8b346d7ccd3807"),
    ("linux", "x86_64", 64): ("x86_64-linux-gnu", "cf56b16060d2a1055567e26fe84f566f8239c7a6f82d62e23044a624de98c599"),
    ("win32", "aarch64", 64): ("arm64-win32", "695e33a1d7c97d3d21bb718ac2210f0a73595887baac0b6825b55d18f383c209"),
    ("win32", "x86_64", 32): ("i686-win32", "4c7a70f6a1fa9e11a01079b57afa7f59a68723e635a81493fd16652b35235b1e"),
    ("win32", "x86_64", 64): ("x86_64-win32", "46d0da03c3c408fa40eebdc0358bda98bb1c0e2685d735f144a1bf0eda7c1006"),
}
CURL_EXECUTABLE = "curl-impersonate.exe" if os.name == "nt" else "curl-impersonate"
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"


def fetch(url, destination, checksum):
    print(f"Downloading {url}", flush=True)
    with urlopen(url, timeout=60) as response, destination.open("wb") as output:
        shutil.copyfileobj(response, output)
    with destination.open("rb") as archive:
        actual = hashlib.file_digest(archive, "sha256").hexdigest()
    if actual != checksum.lower():
        raise ValueError(f"SHA-256 verification failed for {url}.")


def install_ffmpeg(tools):
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    if sys.platform.startswith("linux"):
        apt = shutil.which("apt-get")
        if not apt:
            raise ValueError("Install ffmpeg and ffprobe with your distribution's package manager.")
        prefix = [] if os.geteuid() == 0 else ["sudo"]
        subprocess.run([*prefix, apt, "update"], check=True)
        subprocess.run([*prefix, apt, "install", "ffmpeg"], check=True)
        return
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise ValueError(f"Install ffmpeg and ffprobe on PATH or in {tools}.")

    with TemporaryDirectory(dir=tools) as directory:
        stage = Path(directory)
        archive = stage / "ffmpeg.zip"
        with urlopen(FFMPEG_URL + ".sha256", timeout=60) as response:
            checksum = response.read().decode("ascii").strip()
        fetch(FFMPEG_URL, archive, checksum)
        with ZipFile(archive) as package:
            for executable in ("ffmpeg.exe", "ffprobe.exe"):
                member = next((name for name in package.namelist()
                               if name.endswith(f"/bin/{executable}")), None)
                if member is None:
                    raise ValueError(f"The FFmpeg archive is missing {executable}.")
                with package.open(member) as source, (stage / executable).open("wb") as output:
                    shutil.copyfileobj(source, output)
        for executable in ("ffmpeg.exe", "ffprobe.exe"):
            (stage / executable).replace(tools / executable)


def install_curl(tools):
    if shutil.which(CURL_EXECUTABLE):
        return
    machine = platform.machine().lower()
    if machine == "arm64" or machine.startswith(("armv7", "armv8")):
        machine = "aarch64"
    elif machine in ("amd64", "x86", "i386", "i686"):
        machine = "x86_64"
    asset = CURL_ASSETS.get((sys.platform, machine, struct.calcsize("P") * 8))
    if asset is None:
        raise ValueError(f"No bundled curl-impersonate release for {platform.machine()}.")
    target, checksum = asset
    url = (f"https://github.com/lexiforest/curl-impersonate/releases/download/{CURL_VERSION}/"
           f"curl-impersonate-{CURL_VERSION}.{target}.tar.gz")
    with TemporaryDirectory(dir=tools) as directory:
        stage = Path(directory)
        archive = stage / "curl.tar.gz"
        fetch(url, archive, checksum)
        executable = stage / CURL_EXECUTABLE
        with tarfile.open(archive, "r:gz") as package:
            member = next((member for member in package if member.name.removeprefix("./") == CURL_EXECUTABLE
                           and member.isfile()), None)
            if member is None:
                raise ValueError(f"The curl-impersonate archive is missing {CURL_EXECUTABLE}.")
            with package.extractfile(member) as source, executable.open("wb") as output:
                shutil.copyfileobj(source, output)
        executable.chmod(0o755)
        executable.replace(tools / CURL_EXECUTABLE)


def verify(tool, flag):
    path = shutil.which(tool)
    if path is None:
        raise ValueError(f"{tool} is missing from PATH.")
    result = subprocess.check_output([path, flag], text=True, stderr=subprocess.STDOUT)
    print(f"{tool} ({path}): {result.splitlines()[0]}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, help="LMS installation folder")
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent
    root = args.directory or (folder.parent if (folder / "server.py").is_file() else Path.cwd())
    root = root.expanduser().resolve()
    if not (root / "start.py").is_file():
        parser.error(f"No LMS runner found at {root / 'start.py'}. Use --directory to point to LMS.")

    server = root / ("server" if (root / "server" / "server.py").is_file() else "LimitedMediaServer")
    venv = server / ".venv" if (server / ".venv").is_dir() else root / ".venv"
    bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / ("python.exe" if os.name == "nt" else "python")
    if not python.is_file():
        parser.error(f"The LMS virtual environment is missing at {python}.")

    tools = root / "tools"
    tools.mkdir(exist_ok=True)
    os.environ["PATH"] = os.pathsep.join((str(bin_dir), str(tools), os.environ.get("PATH", "")))
    jobs = [
        (lambda: install_ffmpeg(tools), (("ffmpeg", "-version"), ("ffprobe", "-version"))),
        (lambda: subprocess.run([str(python), "-m", "pip", "install", "--upgrade", "yt-dlp[default]"],
                                check=True), (("yt-dlp", "--version"),)),
    ]
    if sys.platform in ("linux", "win32"):
        jobs.append((lambda: install_curl(tools), ((CURL_EXECUTABLE, "--version"),)))
    failed = False
    for install_tool, checks in jobs:
        try:
            install_tool()
            for tool, flag in checks:
                verify(tool, flag)
        except (OSError, ValueError, KeyError, BadZipFile, tarfile.TarError, subprocess.SubprocessError) as error:
            print(f"{checks[0][0]} setup failed: {error}", file=sys.stderr, flush=True)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
