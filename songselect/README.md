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

### Find missing CCLI numbers

*Tools > Songs > Find Missing CCLI Numbers...* lists the songs in OpenLP that have no CCLI number.

1. Press *Search in Browser*. SongSelect opens with a search for the selected song.
2. Find the right song there, and copy its link: right-click its title and copy the link address, or open it and copy
   the address of the page.
3. The number is saved to the selected song, and the search for the next one opens. Untick *Search for the next song when
   a number is saved* to go on yourself, and press *Skip Song* for a song that SongSelect does not have.

- The lyrics of the selected song are in a small window that stays on top of the browser, to compare them with the song
  on SongSelect. It can be moved and resized, and has *Skip Song* and *Use It Anyway* too. Close it, or untick *Show the
  lyrics on top of the browser*, to do without.
- When the link's title is not like the song's, or another song has the number already, nothing is saved until you press
  *Use It Anyway*.
- To correct a number, select the song again and copy the right link. Only the CCLI number is changed.
- On macOS, and on Linux with Wayland, a copied link can be noticed only when you go back to OpenLP.

To get OpenLP's own SongSelect window back, set *SongSelect in Your Browser* to *Inactive* in
*Settings > Manage Plugins*.

## How it works

While the plugin is active, its menu item takes the place of OpenLP's. The window looks through the download folder
every second for text and ChordPro files with a CCLI number, and hands them to OpenLP's own importers. The plugin never
sees your CCLI password and makes no network requests itself.

The window for missing numbers watches the clipboard while it is open, and only uses links of songs on SongSelect: the
number is part of the link.
