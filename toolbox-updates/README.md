# Toolbox Updates – community plugin for OpenLP 3.1.x

Keeps the plugins from this repository up to date, itself included. The installers add it to any choice of plugins.

It was called *Plugin Updates* before. The installers remove that one. If you install by hand, delete the old
`pluginupdates` folder from OpenLP's community plugins folder, or updates are offered twice.

![The Toolbox Updates window](docs/updates.png)

## Install

See [the main README](../README.md#install). The plugin is active from the first start.

## Use

Once a day, when OpenLP starts, it looks for new versions of the installed plugins. If there are any, a window lists them:

- **Update** downloads them. They are installed when you close OpenLP, and in use the next time it starts.
- **Later** changes nothing. You are asked again the next day.

*Tools > Check for Toolbox Updates...* does so at any time. To stop the daily check, untick it in that window. To stop the
plugin altogether, set it to *Inactive* in *Settings > Manage Plugins*.

It only updates plugins that are installed, and only to versions made for your OpenLP. To add a plugin, use the installer.

## Going back

What the last update replaced is kept in `contrib/updates/previous`, next to `contrib/plugins`. To go back, close OpenLP
and put the plugin's folder from there in the place of the one in `contrib/plugins`. The update will be offered again.

Before it installs updates, the plugin backs up the song databases, to the same place as
[the installers do](../README.md#install).

## How it works

Each release on GitHub has a `plugins.json` with the versions and checksums, and a zip of each plugin
(`installer/build_updates.py`). The plugin sends GitHub nothing but the requests for these files. A download with another
checksum or version than listed is refused. An update replaces a plugin's folder as a whole; if that fails, the old one
stays and it is tried again when OpenLP closes the next time. A plugin's folder that is a link, such as to a development
checkout, is left alone.

To try a release from another server, set the environment variable `OPENLP_TOOLBOX_RELEASES_URL` to its address, in place
of `https://github.com/almiraquinojr/openlp-toolbox/releases`.
