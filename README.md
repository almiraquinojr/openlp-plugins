# OpenLP plugins

Community plugins for OpenLP 3.1.x. They install next to an official OpenLP build: nothing in OpenLP is modified or
rebuilt.

| Plugin | What it does |
|--------|--------------|
| [SongSelect in Your Browser](songselect/README.md) | Imports songs from CCLI SongSelect through your normal browser, as signing in no longer works in OpenLP 3.1.x's own window. |
| [Interactive Song Editor](interactive-editor/README.md) | Adds a mode to the song editor with all lyrics as text, next to the slides they make. |
| [SongSync](songsync/README.md) | Keeps the song libraries of several computers in step, through a [server](songsync/server/README.md). |

## Install

OpenLP **3.1.7 or a later 3.1.x** is needed, with the Songs plugin enabled.

**Windows:** close OpenLP, run `OpenLP-Plugins-Setup-<version>.exe` from this repository's Releases page and tick the
plugins you want. It needs no administrator rights. Windows may show *Windows protected your PC*, because the installer
is not code-signed: choose *More info* > *Run anyway*.

Run a newer installer to update, or the same one to change your choice: the installed plugins are ticked, and unticking
one removes it. Songs and settings are always kept. If you used the separate SongSync or Interactive Song Editor
installers before, this one takes over from them.

Before changing anything, the installer backs up the song databases to
`%APPDATA%\openlp\songsync-backups\<date-time>\` and keeps the newest 5 backups. It finds a data folder moved in
*Settings > Advanced*, but not that of a portable OpenLP: give that with `/DATADIR="<folder>"`. To restore a backup,
close OpenLP and copy its `songsync` and `songs` folders back over the ones in the data folder.

For unattended installs, add `/VERYSILENT /COMPONENTS="songselect,interactiveeditor,songsync"` with the plugins to have;
without `/COMPONENTS` the plugins already installed are updated.

**By hand, or on macOS and Linux:** close OpenLP and copy the plugin's folder (`songselect/songselect`,
`interactive-editor/interactiveeditor` or `songsync/songsync`) into OpenLP's community plugins folder:

| OS      | Folder                                                       |
|---------|--------------------------------------------------------------|
| Windows | `%APPDATA%\openlp\data\contrib\plugins\`                     |
| macOS   | `~/Library/Application Support/openlp/Data/contrib/plugins/` |
| Linux   | `~/.local/share/openlp/contrib/plugins/`                     |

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
foreach ($plugin in 'songselect', 'interactive-editor', 'songsync') { Push-Location $plugin; ..\.venv\Scripts\python -m pytest; Pop-Location }
$env:QT_QPA_PLATFORM=$null
.venv\Scripts\flake8
```

With OpenLP closed:

- `.venv\Scripts\python tests\openlp_session.py` starts a real OpenLP with all three plugins, in a temporary folder, and
  imports a song. `interactive-editor\tests\openlp_session.py` does the same for editing one.
- `pwsh installer\installer-test.ps1` checks the installer in a temporary folder.

To build the installer, install [Inno Setup 6](https://jrsoftware.org/isinfo.php)
(`winget install JRSoftware.InnoSetup`) and run `ISCC installer\openlp-plugins.iss`, which writes it to `dist\`.

### Releasing

The plugins and the installer have their own versions. For a release, raise `__version__` in each plugin that changed
(`<name>plugin.py`) and `AppVersion` in `installer/openlp-plugins.iss`, commit and push, then push a tag with the
installer's version. GitHub tests and builds the installer (`.github/workflows/installer.yml`) and publishes it:

```powershell
git tag v1.0.0
git push origin v1.0.0
```

The history of the two older plugins, from when they had their own repositories, is part of this one.
