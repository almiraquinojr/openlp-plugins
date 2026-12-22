# SongSelect in Your Browser – community plugin for OpenLP 3.1.x

Imports songs from CCLI SongSelect. You sign in and download songs in your normal browser, and OpenLP picks them up.

CCLI's sign-in page no longer works in the window OpenLP 3.1.x has for it. That window uses a browser engine from 2020
(Chrome 83), in which the password field is never shown and the *Sign in* button stays disabled. This plugin does not
try to work around that: it leaves signing in and downloading to a browser that CCLI supports.

## Install

See [the main README](../README.md#install). The plugin is active from the first start. It needs OpenLP **3.1.7 or a
later 3.1.x**; on any other version it disables itself.

## Use

1. Choose *File > Import > CCLI SongSelect*, and press *Open SongSelect in Browser*.
2. Sign in, find a song and download its lyrics (text) or its ChordPro. Repeat for as many songs as you like.
3. Back in OpenLP, the songs are in the list. Press *Import*.

- **New** songs are ticked. Songs with a CCLI number OpenLP has already are listed as *Already in OpenLP* and not ticked;
  tick one to import it again as a second copy.
- Songs downloaded in the last 24 hours are listed, also from before the window was opened. The files are never moved or
  deleted.
- **Change Folder...** is for a browser that does not save in your *Downloads* folder. The choice is remembered.

To get OpenLP's own SongSelect window back, set *SongSelect in Your Browser* to *Inactive* in
*Settings > Manage Plugins*.

## How it works

While the plugin is active, its menu item takes the place of OpenLP's. The window looks through the download folder
every second for text and ChordPro files with a CCLI number, and hands them to OpenLP's own importers. The plugin never
sees your CCLI password and makes no network requests itself.
