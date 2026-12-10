# Install Limited Media Server

Install Git 2.x, Python 3.11 or 3.12, and Node.js 20.19 or later with npm 7 or later. Node.js 22 works with the published site. On Linux, install your distribution's Python venv package if it is packaged separately.

The installer checks the tools before downloading either project. It clones the repositories into `server` and `site` and creates a Python virtual environment in `server/.venv`. The runner builds the site into `server/bin` and copies the browser files into `server/static/browser`, where the published server serves them.

The commands below use the installer URL it will have once `install.py` is published at the root of the public LimitedMediaServer repository's `main` branch. To try it from a local checkout, skip the download and run the local file.

## Media tools

After installing LMS, run the optional helper from the installation folder:

```powershell
python ./server/additional.py
```

On Linux, use `python3`. Run it as the regular LMS user. On Raspberry Pi OS and other apt-based Linux distributions, it uses `sudo` for FFmpeg if needed. On x64 Windows, it downloads a portable FFmpeg build into `tools`. It installs or updates `yt-dlp[default]` inside the server's virtual environment. On supported Windows and Linux architectures, it downloads the checksum-verified Lexiforest curl-impersonate release into `tools`. Older LMS installs can use `./LimitedMediaServer/additional.py`.

- FFmpeg provides both `ffmpeg` and `ffprobe`. Install them on the system PATH or place both executables in `tools` beside `start.py`.
- The server requirements install `yt-dlp` in the Python virtual environment. The runner puts that environment's executables on PATH.
- LMS uses the `chrome116` profile from the native curl-impersonate executable. On Windows, set `SERVER.WINDOWS.CURL116.ENABLED` to `1` in **Management → Property Listing** and restart LMS. The default is `0`. On Linux, LMS can also use an existing `curl_chrome116` wrapper. [Lexiforest curl-impersonate releases](https://github.com/lexiforest/curl-impersonate/releases)

The runner adds `tools` to PATH for foreground and service launches and logs which executables it finds. Missing tools are reported at startup so basic server setup can continue. For service launches, the service account needs permission to read and execute the tools.

## Windows PowerShell

```powershell
Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/mgatelabs/LimitedMediaServer/main/install.py' -OutFile install.py
python .\install.py
python "$HOME\lms\start.py" -localonly
```

## Linux

```bash
wget -O install.py https://raw.githubusercontent.com/mgatelabs/LimitedMediaServer/main/install.py
python3 install.py
python3 "$HOME/lms/start.py" -localonly
```

## Starting and restarting

The installer places `start.py` beside the two checkouts. The runner pulls the site and checks its revision against the last successful build. If that revision has changed, it runs `npm install`, builds the site, and copies the browser files. It then pulls the server, refreshes Python requirements if the server revision has changed, and runs `server.py` from its virtual environment. Both pulls require fast-forward updates.

The server's **Restart Server** action exits with code 69. The runner repeats the update and launch sequence on that code, keeping `-localonly` if you used it. Any other server exit stops the runner. An update or build failure also stops it and reports the failed command. Run the same `start.py` command again after resolving the error.

## Updating the runner

Once the server checkout has pulled the latest `install.py`, run this from the installation folder:

```powershell
python ./server/install.py --update
```

On Linux, use `python3`. For older installs, use `./LimitedMediaServer/install.py` instead. The command replaces the existing `start.py` in the base folder. You can also use a downloaded installer with `--update --directory /path/to/lms`. Restart the runner or service to load the replacement.

## Optional Windows service

Use machine-wide installations of Git, Node.js, and Python for service mode. Install Limited Media Server on a local drive in a directory the service can access, such as `C:\ProgramData\lms`. You can use `python .\install.py --directory 'C:\ProgramData\lms'` to select that path.

Download the executable for your machine from the [WinSW 2.12.0 release](https://github.com/winsw/winsw/releases/tag/v2.12.0). Save it beside `start.py` as `LimitedMediaServerService.exe`. Stop any foreground instance, then open PowerShell **as Administrator** in the installation directory and run:

```powershell
python .\start.py +service
```

This registers and starts the service under Windows **Network Service** and configures delayed automatic startup. The service uses the same runner and server settings, including the configured bind address. Its output goes to `service-logs`. Find it in Windows Services under **Limited Media Server** followed by an installation-specific ID.

To stop and unregister it, run this from the same elevated PowerShell:

```powershell
python .\start.py -service
```

Keep the WinSW executable and generated XML in place until the service is removed. The server files, media, logs, and installation directory access grants are kept when unregistering the service.

## Optional Linux service

On Raspberry Pi OS and other systemd-based distributions, install LMS as your regular user. Use the Python version listed above for installation, even if your distribution ships a newer default. Make sure Git, Node.js, and npm are on the system service's PATH. Finish the local login setup and stop the foreground server before enabling the service.

From the installation directory, run:

```bash
sudo python3 ./start.py +service
```

This starts LMS and enables it at boot. The service runs as the installation directory's owner and uses the server's configured host and port. The command prints the unit name and the `journalctl` command for its logs.

To stop the service and remove its startup registration:

```bash
sudo python3 ./start.py -service
```

## First login

Start with `-localonly`, open [http://127.0.0.1:5000/](http://127.0.0.1:5000/) on the server machine, and sign in with username `admin` and password `admin`. This flag binds the current run to localhost without saving a host setting. The installer prepares primary, archive, temporary, and volume folders under `media`.

For access from other devices on your private network, first create a new administrator in **Management → User Listing**. Sign in as that administrator and delete the default account. Set `SERVER.HOST` in **Property Listing** to the server's private LAN IP, stop the local setup run, and launch `start.py` without the flag. Normal and service launches use the configured host, which defaults to `0.0.0.0` on a fresh installation.

Use `--directory` to choose a new installation path or `--port` to choose another port. Run `install.py --help` through Python for details. The installer creates a fresh installation from both public repositories. It stops if the destination exists. If setup fails after creating the directory, correct the error and retry with a new directory.
