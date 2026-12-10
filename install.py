"""Install the public Limited Media Server and its web UI on Windows or Linux."""

import argparse
import os
from pathlib import Path
import re
from shlex import quote
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile


REPOSITORIES = {"server": "LimitedMediaServer", "site": "LimitedMediaServerSite"}
GITHUB = "https://github.com/mgatelabs"

CONFIGURE_SERVER = """\
from pathlib import Path
import sys

from constants import (
    PROPERTY_SERVER_PORT_KEY,
    PROPERTY_SERVER_MEDIA_PRIMARY_FOLDER, PROPERTY_SERVER_MEDIA_ARCHIVE_FOLDER,
    PROPERTY_SERVER_MEDIA_TEMP_FOLDER, PROPERTY_SERVER_VOLUME_FOLDER,
)
from db import AppProperties, db
from inout import validate_database_schema
from server import app

media = Path(sys.argv[1])
with app.app_context():
    if not validate_database_schema():
        raise SystemExit("The public server could not initialize its database schema.")

    settings = {
        PROPERTY_SERVER_PORT_KEY: (sys.argv[2], "Server HTTP port"),
        PROPERTY_SERVER_MEDIA_PRIMARY_FOLDER: (media / "primary", "Primary media folder"),
        PROPERTY_SERVER_MEDIA_ARCHIVE_FOLDER: (media / "archive", "Archived media folder"),
        PROPERTY_SERVER_MEDIA_TEMP_FOLDER: (media / "temp", "Temporary media folder"),
        PROPERTY_SERVER_VOLUME_FOLDER: (media / "volumes", "Volume folder"),
    }
    for key, (value, comment) in settings.items():
        if isinstance(value, Path):
            value.mkdir(parents=True, exist_ok=True)
        db.session.add(AppProperties(id=key, value=str(value), comment=comment))
    db.session.commit()
"""

LAUNCHER = """\
from pathlib import Path
import os
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parent
site = root / "site"
server = root / "server"
if not (server / "server.py").is_file():
    server = root / "LimitedMediaServer"
    site = root / "LimitedMediaServerSite"
venv = server / ".venv"
if not venv.is_dir() and (root / ".venv").is_dir():
    venv = root / ".venv"
bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
python = str(bin_dir / ("python.exe" if os.name == "nt" else "python"))
requirements_revision = venv / "server-revision"
site_build_revision = venv / "site-build-revision"
npm = "npm.cmd" if os.name == "nt" else "npm"

# The public server takes its host from the database and has no host CLI override.
LOCAL_SERVER = '''
import runpy
from flask import Flask

run = Flask.run

def run_on_loopback(app, *args, **kwargs):
    kwargs["host"] = "127.0.0.1"
    return run(app, *args, **kwargs)

Flask.run = run_on_loopback
runpy.run_path("server.py", run_name="__main__")
'''


def run(command, cwd):
    print(f"Running {subprocess.list2cmdline(command)}", flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def manage_windows_service(action):
    import ctypes
    from hashlib import sha256
    import xml.etree.ElementTree as xml

    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise OSError("Open PowerShell as Administrator and run this command again.")

    wrapper = root / "LimitedMediaServerService.exe"
    config = wrapper.with_suffix(".xml")
    if not wrapper.is_file():
        raise OSError(f"Place the WinSW executable at {wrapper}.")
    if action == "-service":
        if not config.is_file():
            raise OSError("This installation has no Windows service configuration.")
        run([str(wrapper), "stop"], root)
        run([str(wrapper), "uninstall"], root)
        return

    tool_dirs = []
    for tool in ("git.exe", "node.exe", "npm.cmd"):
        executable = shutil.which(tool)
        if not executable:
            raise OSError(f"Install {tool} for all users and add it to PATH.")
        tool_dirs.append(str(Path(executable).parent))

    suffix = sha256(os.fsencode(os.path.normcase(root))).hexdigest()[:12]
    logs = root / "service-logs"
    logs.mkdir(exist_ok=True)
    service = xml.Element("service")
    for tag, value in {
        "id": f"LimitedMediaServer{suffix}",
        "name": f"Limited Media Server ({suffix})",
        "executable": python,
        "arguments": subprocess.list2cmdline(["-u", str(root / "start.py")]),
        "workingdirectory": str(root),
        "startmode": "Automatic",
        "delayedAutoStart": "true",
        "logpath": str(logs),
    }.items():
        xml.SubElement(service, tag).text = value
    xml.SubElement(service, "log", mode="roll")
    account = xml.SubElement(service, "serviceaccount")
    xml.SubElement(account, "domain").text = "NT AUTHORITY"
    xml.SubElement(account, "user").text = "NetworkService"
    for name, value in {
        "PATH": ";".join([*dict.fromkeys(tool_dirs), "%PATH%"]),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": site.as_posix(),
        "GIT_CONFIG_KEY_1": "safe.directory",
        "GIT_CONFIG_VALUE_1": server.as_posix(),
    }.items():
        xml.SubElement(service, "env", name=name, value=value)

    # Network Service has a stable SID across Windows display languages.
    run(["icacls.exe", str(root), "/grant", "*S-1-5-20:(OI)(CI)RX"], root)
    for folder in (site, server, root / "media", logs):
        run(["icacls.exe", str(folder), "/grant", "*S-1-5-20:(OI)(CI)M"], root)

    xml.ElementTree(service).write(config, encoding="utf-8", xml_declaration=True)
    run([str(wrapper), "install"], root)
    run([str(wrapper), "start"], root)


def manage_linux_service(action):
    from hashlib import sha256
    import json

    if os.geteuid() != 0:
        raise OSError(f"Run this command with sudo: sudo python3 start.py {action}")
    if not shutil.which("systemctl"):
        raise OSError("Linux service commands require systemd.")

    suffix = sha256(os.fsencode(root)).hexdigest()[:12]
    unit = Path("/etc/systemd/system") / f"lms-{suffix}.service"
    if action == "-service":
        if not unit.is_file():
            raise OSError("This installation has no systemd service.")
        run(["systemctl", "disable", "--now", unit.name], root)
        unit.unlink()
        run(["systemctl", "daemon-reload"], root)
        print(f"Removed {unit.name}", flush=True)
        return

    owner = root.stat().st_uid
    if owner == 0:
        raise OSError("The installation must be owned by a non-root user.")
    if not Path(python).is_file():
        raise OSError(f"The server virtual environment is missing: {python}")
    command = " ".join(
        json.dumps(arg.replace("%", "%%"), ensure_ascii=False)
        for arg in (python, "-u", str(root / "start.py"))
    )
    unit.write_text(
        "[Unit]\\n"
        "Description=Limited Media Server\\n"
        "Wants=network-online.target\\n"
        "After=network-online.target\\n\\n"
        "[Service]\\n"
        f"User={owner}\\n"
        f"ExecStart=:{command}\\n"
        "Environment=GIT_TERMINAL_PROMPT=0\\n\\n"
        "[Install]\\n"
        "WantedBy=multi-user.target\\n",
        encoding="utf-8",
    )
    run(["systemctl", "daemon-reload"], root)
    run(["systemctl", "enable", "--now", unit.name], root)
    print(f"Enabled {unit.name}. View logs with journalctl -u {unit.name}", flush=True)


def manage_service(action):
    if os.name == "nt":
        manage_windows_service(action)
    elif sys.platform.startswith("linux"):
        manage_linux_service(action)
    else:
        raise OSError("Service commands are available on Windows and systemd-based Linux.")


def prepare(pull):
    if pull:
        run(["git", "pull", "--ff-only"], site)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=site, text=True)
    if (not site_build_revision.exists()
            or site_build_revision.read_text(encoding="ascii") != revision):
        if pull:
            run([npm, "install", "--include=dev", "--no-save"], site)
        else:
            run([npm, "ci", "--include=dev"], site)
        run([npm, "run", "build", "--", "--output-path", f"../{server.name}/bin"], site)
        browser = server / "bin" / "browser"
        if not (browser / "index.html").is_file():
            raise OSError("The site build did not produce bin/browser/index.html.")
        shutil.copytree(browser, server / "static" / "browser", dirs_exist_ok=True)
        site_build_revision.write_text(revision, encoding="ascii")

    if pull:
        run(["git", "pull", "--ff-only"], server)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=server, text=True)
    if (not requirements_revision.exists()
            or requirements_revision.read_text(encoding="ascii") != revision):
        run([python, "-m", "pip", "install", "-r", "requirements.txt"], server)
        requirements_revision.write_text(revision, encoding="ascii")


def report_media_tools():
    tools = ["ffmpeg", "ffprobe", "yt-dlp"]
    if sys.platform.startswith("linux"):
        tools.append("curl-impersonate" if shutil.which("curl-impersonate") else "curl_chrome116")
    elif os.name == "nt":
        tools.append("curl-impersonate.exe")
    for tool in tools:
        location = shutil.which(tool)
        if location:
            print(f"{tool}: {location}", flush=True)
        else:
            print(f"{tool} is missing from PATH. Plugins that use it may be unavailable.",
                  file=sys.stderr, flush=True)


def main():
    args = sys.argv[1:]
    if args in (["+service"], ["-service"]):
        manage_service(args[0])
        return 0
    os.environ["PATH"] = os.pathsep.join(
        (str(bin_dir), str(root / "tools"), os.environ.get("PATH", ""))
    )
    if args == ["--prepare-only"]:
        prepare(pull=False)
        report_media_tools()
        return 0

    entrypoint = ["server.py"]
    if "-localonly" in args:
        args.remove("-localonly")
        entrypoint = ["-c", LOCAL_SERVER]
    while True:
        prepare(pull=True)
        report_media_tools()
        result = subprocess.call([python, *entrypoint, *args], cwd=server)
        if result != 69:
            return result
        print("Server requested a restart. Checking for updates.", flush=True)


try:
    sys.exit(main())
except KeyboardInterrupt:
    sys.exit(130)
except (OSError, subprocess.CalledProcessError) as error:
    sys.exit(f"Startup failed: {error}")
"""


def run(command, cwd=None):
    print(f"Running {subprocess.list2cmdline(command)}", flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def check_version(program, minimum):
    executable = shutil.which(program)
    if not executable:
        raise ValueError(f"Install {program} and make it available on PATH.")
    version = subprocess.check_output([executable, "--version"], text=True).strip()
    print(f"{program}: {version}", flush=True)
    match = re.search(r"(\d+)\.(\d+)", version)
    if not match or tuple(map(int, match.groups())) < minimum:
        raise ValueError(f"{program} requires version {minimum[0]}.{minimum[1]} or later.")
    return executable


def install(root, port):
    print(f"Python: {sys.version.split()[0]}", flush=True)
    if not ((3, 11) <= sys.version_info[:2] <= (3, 12)):
        raise ValueError("Run the installer with Python 3.11 or 3.12.")

    git = check_version("git", (2, 0))
    check_version("node", (20, 19))
    check_version("npm.cmd" if os.name == "nt" else "npm", (7, 0))

    root.mkdir(parents=True)
    (root / "tools").mkdir()
    for folder, name in REPOSITORIES.items():
        run([git, "clone", "--depth", "1", f"{GITHUB}/{name}.git", folder], cwd=root)

    server = root / "server"
    venv = server / ".venv"
    python = str(venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    run([sys.executable, "-m", "venv", str(venv)])
    launcher = root / "start.py"
    launcher.write_text(LAUNCHER, encoding="utf-8")
    run([sys.executable, str(launcher), "--prepare-only"], cwd=root)

    print("Initializing the database and media folders.", flush=True)
    subprocess.run([python, "-", str(root / "media"), str(port)], cwd=server,
                   input=CONFIGURE_SERVER, text=True, check=True)


def update_runner(directory):
    installer_folder = Path(__file__).resolve().parent
    if directory is not None:
        root = directory.expanduser().resolve()
    elif (installer_folder.name in ("server", "LimitedMediaServer")
          and (installer_folder / "server.py").is_file()):
        root = installer_folder.parent
    else:
        root = Path.cwd()

    launcher = root / "start.py"
    if not launcher.is_file():
        raise ValueError(f"No existing runner found at {launcher}.")
    if not any(
        (root / server_folder / "server.py").is_file() and (root / site_folder).is_dir()
        for server_folder, site_folder in (("server", "site"), ("LimitedMediaServer", "LimitedMediaServerSite"))
    ):
        raise ValueError(f"No Limited Media Server checkouts found in {root}.")

    output = NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, suffix=".tmp", delete=False)
    replacement = Path(output.name)
    try:
        with output:
            output.write(LAUNCHER)
        replacement.replace(launcher)
    finally:
        replacement.unlink(missing_ok=True)
    print(f"Updated {launcher}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path,
                        help="installation directory (default for new installs: ~/lms)")
    parser.add_argument("--port", type=int, default=5000, help="local HTTP port (default: 5000)")
    parser.add_argument("--update", action="store_true", help="replace start.py in an existing installation")
    args = parser.parse_args()
    if args.update:
        try:
            update_runner(args.directory)
        except (OSError, ValueError) as error:
            parser.exit(1, f"Runner update failed: {error}\n")
        return

    if not 1024 <= args.port <= 65534:
        parser.error("--port must be between 1024 and 65534")

    root = (args.directory or Path.home() / "lms").expanduser().resolve()
    if root.exists():
        parser.exit(1, f"Install directory already exists: {root}\nChoose a new --directory.\n")
    try:
        install(root, args.port)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Installation failed: {error}\n")

    launcher = root / "start.py"
    if os.name == "nt":
        print(f'\nStart local setup from PowerShell with: python "{launcher}" -localonly')
    else:
        print(f"\nStart local setup with: python3 {quote(str(launcher))} -localonly")
    print(f"Then open http://127.0.0.1:{args.port}/ and sign in with admin / admin.")
    print("Replace the default admin credentials before enabling access from other devices.")


if __name__ == "__main__":
    main()
