# WPS Office – community plugin for OpenLP 3.1.x

Shows presentations with WPS Office, on Windows computers without Microsoft PowerPoint: slides with their pictures,
titles and notes in OpenLP, animations, blanking and showing the desktop.

## Install

See [the main README](../README.md#install). It needs Windows, WPS Office and OpenLP **3.1.7 or a later 3.1.x**; on
anything else it disables itself.

Then set *Presentations* to *Active* in *Settings > Manage Plugins*, if it is not yet. *WPS Office* takes the place of
*Powerpoint* in *Settings > Configure OpenLP > Presentations*, and the *PowerPoint options* there apply to it.

If Microsoft PowerPoint is installed too, OpenLP keeps using that. The exception is when WPS Office was set to open
PowerPoint's files in a way that also takes over PowerPoint's name for other programs: then WPS is used.

## Use

As with PowerPoint: add `.ppt`, `.pptx`, `.pps`, `.ppsx`, `.pptm` or `.odp` files to *Presentations* in the library.

- WPS Office is started in the background with OpenLP, which takes a few seconds.
- You can have your own files open in WPS at the same time. OpenLP does not close them, or WPS while you use it. But do
  not close WPS during a show: there is only one WPS, so that ends the show as well.
- If a show is ended in WPS itself, such as with *Esc*, the *Live* panel keeps the slide. Select a slide to start
  it again.
- While WPS is open, OpenLP's presentations are visible in its window too.

## Why a plugin

WPS Office can be controlled like PowerPoint and registers itself under its name, so OpenLP by itself finds "PowerPoint"
and partly works. But:

- To see whether PowerPoint is there, OpenLP starts and quits it. With WPS, that **closes all files you have open in
  WPS**.
- WPS opens a file only once, so closing a preview also closes the live show of the same file.
- WPS closes a presentation when its show ends, so *Show Desktop* loses it.

The plugin replaces OpenLP's PowerPoint controller with one that handles these. It also corrects these in
OpenLP itself:

- After previewing a service item and showing it live, previewing the next one closed the live show.
- The *Live* panel followed slowly, and blocked OpenLP for a second or more. It showed the desktop when a show had
  ended.
- From the second live presentation on, OpenLP did not notice slides changed in the show itself, such as with a clicker.

If you set the plugin to *Inactive*, OpenLP's own controller comes back, with the problems above: close your files in
WPS first.
