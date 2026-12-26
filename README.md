# OpenLP Toolbox

Community plugins for OpenLP 3.1.x, not made by the OpenLP team. They install next to an official OpenLP build: nothing
in OpenLP is modified or rebuilt. This project was called *OpenLP Plugins* before.

| Plugin | What it does |
|--------|--------------|
| [SongSelect in Your Browser](songselect/README.md) | Imports songs from CCLI SongSelect through your normal browser, as signing in no longer works in OpenLP 3.1.x's own window. Also helps to find the CCLI numbers your songs do not have yet. |
| [Interactive Editor](interactive-editor/README.md) | Adds a mode to the editors of songs and custom slides with all text at once, next to the slides it makes. Each slide can have a background of its own. |
| [SongSync](songsync/README.md) | Keeps the song libraries of several computers in step, through a [server](songsync/server/README.md). |
| [WPS Office](wps-office/README.md) | Shows presentations with WPS Office, on computers without PowerPoint. Windows only. |
| [Service Automation](service-automation/README.md) | Starts items of the service by itself: at a time of the day, or when another one ends, such as a welcome image after a video. With a countdown. |
| [Tweaks](tweaks/README.md) | Small corrections of OpenLP, to choose from: no black screen when a theme's background video loops, or between songs with the same one; that video comes back after a hidden screen, and edited songs and custom slides change in the service. |
| [Toolbox Updates](toolbox-updates/README.md) | Offers updates of these plugins when OpenLP starts. Comes with any of them. |

## Install

OpenLP **3.1.7 or a later 3.1.x** is needed, with the Songs plugin enabled (for Interactive Editor, Songs or Custom Slides).

**Windows:** close OpenLP, download and run [OpenLP-Toolbox-Setup.exe](https://github.com/almiraquinojr/openlp-toolbox/releases/latest/download/OpenLP-Toolbox-Setup.exe)
and tick the plugins you want. It needs no administrator rights. Windows may show *Windows protected your PC*, because the installer
is not code-signed: choose *More info* > *Run anyway*.

OpenLP then [offers updates](toolbox-updates/README.md) of the plugins by itself. Run the installer again to change your choice: the installed plugins are ticked, and
unticking one removes it. A plugin that is already newer than the one in the installer is kept. Songs and settings are always kept. If you used the separate SongSync or Interactive Song Editor
installers before, this one takes over from them.

Before changing anything, the installer backs up the song databases to
`%APPDATA%\openlp\songsync-backups\<date-time>\` and keeps the newest 5 backups. It finds a data folder moved in
*Settings > Advanced*, but not that of a portable OpenLP: give that with `/DATADIR="<folder>"`. To restore a backup,
close OpenLP and copy its `songsync` and `songs` folders back over the ones in the data folder.

For unattended installs, add `/VERYSILENT /COMPONENTS="songselect,interactiveeditor,songsync,wpsoffice,serviceautomation,tweaks"` with the plugins to
have; without `/COMPONENTS` the plugins already installed are updated.

**macOS and Linux:** close OpenLP, and run this in a terminal. It downloads the installer to the folder the terminal is
in, and replaces an earlier download there:

```sh
curl -fLO https://github.com/almiraquinojr/openlp-toolbox/releases/latest/download/OpenLP-Toolbox.tar.gz
rm -rf OpenLP-Toolbox
tar -xzf OpenLP-Toolbox.tar.gz
bash OpenLP-Toolbox/install.sh
```

It asks which plugins you want, and does the same as the Windows installer: run it again to change your choice. Do not use `sudo`. `install.sh --uninstall` removes the plugins, `--show` shows the folders it
uses, and `--help` lists the other options, such as `--data-dir` for a portable OpenLP. For unattended installs, use
`--unattended`, or `--plugins songselect,interactiveeditor,songsync,serviceautomation,tweaks` with the plugins to have.

The backups are in `~/Library/Application Support/openlp/songsync-backups/` on macOS and
`~/.local/share/openlp/songsync-backups/` on Linux. OpenLP's Flatpak is found when it is the only OpenLP; otherwise add
`--flatpak`. The OpenLP that Debian or Ubuntu comes with can be older than the 3.1.7 the plugins need.

**By hand:** close OpenLP and copy the plugin's folder (`songselect/songselect`,
`interactive-editor/interactiveeditor`, `songsync/songsync`, `wps-office/wpsoffice`, `service-automation/serviceautomation`, `tweaks/tweaks` or
`toolbox-updates/toolboxupdates`) into OpenLP's community plugins folder:

| OS      | Folder                                                       |
|---------|--------------------------------------------------------------|
| Windows | `%APPDATA%\openlp\data\contrib\plugins\`                     |
| macOS   | `~/Library/Application Support/openlp/Data/contrib/plugins/` |
| Linux   | `~/.local/share/openlp/contrib/plugins/`                     |
| Flatpak | `~/.var/app/<OpenLP's ID>/data/openlp/contrib/plugins/`      |

This is always the OS data folder, even when the data location was moved in *Settings > Advanced* or OpenLP runs in
portable mode.

## Development

The plugins share one Python environment and one OpenLP source checkout, in `.openlp` (or the folder named by
`OPENLP_SRC`):

```powershell
git clone --depth 1 --branch 3.1.7 https://gitlab.com/openlp/openlp.git .openlp
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
```

Each plugin has its own tests, run from its folder:

```powershell
$env:QT_QPA_PLATFORM='offscreen'
foreach ($plugin in 'songselect', 'interactive-editor', 'songsync', 'wps-office', 'service-automation', 'tweaks', 'toolbox-updates') { Push-Location $plugin; ..\.venv\Scripts\python -m pytest; Pop-Location }
$env:QT_QPA_PLATFORM=$null
.venv\Scripts\flake8
```

With OpenLP closed:

- `.venv\Scripts\python tests\openlp_session.py` starts a real OpenLP with the first three plugins, in a temporary folder, and
  imports a song. `interactive-editor\tests\openlp_session.py` does the same for editing one, and custom slides.
- `.venv\Scripts\python wps-office\tests\openlp_session.py <presentation>` does so for showing a presentation with WPS
  Office, which must be installed and closed. The show is on the screen for some seconds.
- `.venv\Scripts\python service-automation\tests\openlp_session.py <video> <OpenLP.exe>` plays a service that goes on by itself in an
  installed OpenLP on Windows, with a video of 3 to 4 seconds.
- `.venv\Scripts\python tweaks\tests\openlp_session.py <video> <OpenLP.exe>` plays a short video in an installed OpenLP on
  Windows, as a theme's background and from the Media library, and looks at the screen for black in between.
  `tweaks\tests\service_session.py` edits songs and custom slides that are in the service, in an OpenLP from source.
- `.venv\Scripts\python toolbox-updates\tests\openlp_session.py` delivers an update to OpenLP from a server on this computer.
  With the path of an installed `OpenLP.exe`, it uses that one.
- `pwsh installer\installer-test.ps1` checks the Windows installer in a temporary folder.
- `bash installer/install-test.sh` does so for the macOS and Linux installer. It needs one of those, or WSL.
  GitHub only runs it on Linux: after changing `install.sh`, run it on a Mac too.
- `.venv\Scripts\python installer\release_info_test.py` checks when a release is made.

To build the Windows installer, install [Inno Setup 6](https://jrsoftware.org/isinfo.php)
(`winget install JRSoftware.InnoSetup`) and run `ISCC installer\openlp-toolbox.iss`, which writes it to `dist\`.
`bash installer/build-tar.sh` builds the archive for macOS and Linux there.

### Releasing

Changes are collected on the `develop` branch and released together:

1. Pull requests go into `develop`, where they are squashed. Nothing is published. Work that is not ready for users stays
   on a branch of its own, as all of `develop` goes out with the next release.
2. Raise `__version__` (`<name>plugin.py`) of each plugin that changed since the last release, once per release.
3. To release, open a pull request from `develop` into `main` and merge it with a merge commit:

   ```powershell
   gh pr create --base main --head develop --title "Release" --body "The changes since the last release."
   ```

When a version was raised, GitHub then tests the plugins, tests and builds the installers
(`.github/workflows/installer.yml`) and publishes them, and Toolbox Updates offers the new versions. `main` only takes pull
requests from `develop`, also for urgent corrections.

The installers have no version, only the date they were built. It is also the release's tag: `2026.12.23`, and
`2026.12.23.1` for a second release on that day. To release a change of the installers alone, run the *Installers*
workflow by hand on `main` with *release* ticked:

```powershell
gh workflow run installer.yml --ref main -f release=true
```

The history of the two older plugins, from when they had their own repositories, is part of this one.
