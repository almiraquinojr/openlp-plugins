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

1. Sign in to SongSelect in your browser, and press *Search in Browser*. SongSelect opens with a search for the title
   and authors of the selected song. If the right song is not there, the authors may be wrong: press *Title Only* or
   *Search Title Only*.
2. Open the right song there and copy the whole page: press Ctrl+A and then Ctrl+C (Cmd on macOS). For only the number,
   copy the link of the song instead. On Windows, *Copy Page* and *Copy Link* in the small window with the lyrics press
   these keys in the browser for you.
3. The CCLI number is saved to the selected song, and the copyright and authors if it has none. If SongSelect has other
   authors, choose *Use SongSelect's Authors* or *Keep Mine*.
4. The search for the next song opens. On Windows it does so in the same tab, if that is the one you see; otherwise, and
   when that tab is not of SongSelect, in a new one. Untick *Search for the next song when one is done* to go on
   yourself, and press *Skip Song* for a song that SongSelect does not have.

- The list can also show the songs without a copyright, or all songs, to check their authors.
- The lyrics of the selected song are in a small window that stays on top of the browser, to compare them with the song
  on SongSelect. It also tells which details the song is missing: the CCLI number, copyright or authors. It can be moved
  and resized, and has *Title Only*, *Skip Song* and *Use It Anyway* too. If you close it, it is back
  the next time you open *Find Missing CCLI Numbers*. Untick *Show the lyrics on top of the browser* to do without it.
- When the title is not like the song's, or the song has another number or another song has this one, nothing is saved
  until you press *Use It Anyway*.
- To correct a number, select the song again and copy the right one. The lyrics, and a copyright that is there, are never
  changed.
- Copying the whole page needs SongSelect in English.
- On macOS, and on Linux with Wayland, what you copy can be noticed only when you go back to OpenLP.

To get OpenLP's own SongSelect window back, set *SongSelect in Your Browser* to *Inactive* in
*Settings > Manage Plugins*.

## How it works

While the plugin is active, its menu item takes the place of OpenLP's. The window looks through the download folder
every second for text and ChordPro files with a CCLI number, and hands them to OpenLP's own importers. The plugin never
sees your CCLI password and makes no network requests itself.

The window for missing numbers watches the clipboard while it is open, and only uses links and pages of songs on
SongSelect. It reads the details from the copied text, and does not open or read any page itself. *Copy Page*
and *Copy Link* only press keys, and only in a browser's window. So does searching in the same tab: it copies the address
of the tab, and only if that is of SongSelect pastes the address of the search. The clipboard is put back after that.
