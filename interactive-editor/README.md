# Interactive Editor – community plugin for OpenLP 3.1.x

Adds an interactive mode to OpenLP's editors of songs and custom slides: all text on the left, and the slides it makes,
with their theme, on the right. Each slide can have a [background of its own](#backgrounds-of-single-slides).

![The song editor in interactive mode](docs/interactive.png)

![The editor of custom slides in interactive mode](docs/custom-slides.png)

It installs next to an official OpenLP build: you copy a folder, nothing in OpenLP is modified or rebuilt.

| Folder               | What it is                                               |
|----------------------|----------------------------------------------------------|
| `interactiveeditor/` | The plugin. This folder is what gets copied into OpenLP. |
| `tests/`             | Tests, run against an OpenLP 3.1.x checkout.             |

## Requirements

- OpenLP **3.1.7 or a later 3.1.x**. On any other version the plugin disables itself and OpenLP's normal editors
  stay in place.
- The Songs or the Custom Slides plugin enabled.
- Nothing to `pip install`: it only uses packages bundled with OpenLP.

## Install

See [the main README](../README.md#install).

The plugin is active from the first start. To get OpenLP's normal editors back, set *Interactive Editor* to
*Inactive* in *Settings > Manage Plugins*, or uninstall the plugin (delete its folder). Songs and custom slides are saved
in OpenLP's own format, so nothing needs converting.

## Songs

Edit a song and use the *Verse list | Interactive* switch at the right of the tabs to change between OpenLP's verse list
and the interactive editor. The song editor opens in the mode used last. A new song starts with a `[Verse 1]` label and
the cursor below it.

- **Sections** start with a label such as `[Verse 1]` or `[Chorus 2]`. Add one from the tools above the lyrics or
  the right-click menu, and click in the margin to change a section's type.
- **Slides** are split at an empty line (Ctrl+Enter). An *optional split* (Ctrl+Shift+Enter) only splits when the text
  does not fit on one slide.
- **New sections and splits go above the line the cursor is on**, so that line starts the new section or slide. At the
  end of a line they go below it, and on an empty line right there. Backspace or Delete next to a split removes it.
- **Formatting tags** are shown as styling. Bold, italic and all other tags are in the tools above
  the lyrics.
- **Text size**: the two *A* buttons above the lyrics (Ctrl+- and Ctrl++) change the size of the text in the editor
  only, never on the slides. The size is remembered.
- **The slides** on the right follow the cursor: the slide it is in has a blue border, and is scrolled to. Click a slide
  to go to its text. Slides that are too long for the screen have a red border.
- **All slides | Current slide**, under the slides, switches between all of them in a grid, and the slide you are at as
  large as possible with the others in a row under it. The choice is remembered. Backgrounds work the same in both.
- **Capitals**: with *Apply UPPERCASE globally to all songs* on in *Settings > Songs*, the slides are in capitals and
  split as they are on the screen. The lyrics stay as you typed them.
- **From the Preview panel** (its edit button), the panel follows the edits as you type. Live never does, and *Cancel*
  puts the song in Preview back as it was.

An empty line always splits the slide, so a verse that has empty lines *within* a slide gets splits there when it is
saved from the interactive editor. A song with verse labels the editor cannot show (such as `V1a`) stays in the verse
list.

## Custom slides

Edit custom slides and use the *Slide list | Interactive* switch next to the title. The mode used last is remembered apart
from the song editor's. The tools, the text size, the slides, their backgrounds and the Preview panel work as for songs,
but there are no sections, and slides are split differently:

- **A new slide** (Ctrl+Enter) starts with the line the cursor is on, or below it from the end of the line. It is shown
  as a dashed line. On the first line of a slide this adds an empty slide above it. Backspace or Delete next to the line
  joins the slides again.
- **Empty lines stay in the slide**, as the space between paragraphs.
- **An optional split** (Ctrl+Shift+Enter) only splits when the text does not fit on one slide.

A dashed line is the `[===]` of OpenLP's *Edit All* window, so text with those can be pasted. Slides that already have
such a line within one slide stay in the slide list.

## Backgrounds of single slides

OpenLP gives all slides of a song the background of its theme. In interactive mode, each slide can have an image, a
video or a colour of its own instead. The backgrounds to choose from are under the slides. They start collapsed: click
*Backgrounds* to show them, in these tabs:

- **Media** and **Colours** are your own. The first, empty place in each adds one. Image and video files can also be
  dropped in *Media*, or right onto a slide.
- **OpenLP Images** and **OpenLP Media** have the images and videos that are in OpenLP's own libraries already. One that
  you use is copied to *Media*, so it stays when the original is moved or removed from the library. A video there has no
  picture until it was used once.

To use one:

- **Drag a background onto a slide.** In the middle it is for that slide only, at the left also for those before it, and
  at the right also for those after it.
- **Drag it into the text**: onto a line for the slide it is on, or onto a label such as `[Chorus 1]` for the whole
  section.
- **Double-click it** to use it for all slides.
- **The button on a slide**, or a right-click, has the same choices in a menu, for the background selected below.
- **The ✕ next to the background's name** goes back to the theme's.
- **Right-click a background** and choose *Remove from Slides* to take it off all slides of the song that have it, or
  *Delete* to delete your own file or colour. Select more than one with Ctrl or Shift to do so for all of them.

A chorus has its background each time the verse order has it. When a slide is split in two, both have it, and it moves
along with its text. Undo works for backgrounds too. They show in Preview, in Live, and in services.

**Videos** play on the screen, without sound, and start again at the end. Going from one to the next does not turn the
screen black: the slide shows the first frame at once, until the video plays. The next slide plays on when it has the same
video. The editor, Preview and the Live panel show a still picture. With one screen, videos play when *Display if a single
screen* is on in OpenLP's settings.

Good to know:

- They are kept on this computer, in the plugin's folder in OpenLP's data folder, and not in the song itself. SongSync
  does not sync them. A service file has the colours, but not the images and videos: on a computer without them,
  the theme's background shows. A copy made with *Clone* starts without them.
- When the text is changed without this editor, each background stays with the slide that has the same or nearly the same
  words.
- The colour of the text is still the theme's, so choose images it can be read on.
- Videos need VLC, which OpenLP for Windows and macOS comes with. Large ones take more of the computer, and for a
  moment two play at the same time.
- With the plugin inactive, all slides have the theme's background.

## How it works

OpenLP has no hook for changing its editors. Community plugins are loaded after the modules of the Songs and Custom
Slides plugins but before those create their editors, so this plugin puts its own subclasses of `EditSongForm` and
`EditCustomForm` in the place of OpenLP's. When the OpenLP version is not supported, or anything goes wrong while setting
up, OpenLP's own editor is used and the reason is in OpenLP's log.

The backgrounds of slides are put on OpenLP's display page by `lib/slidebackgrounds.py`, and videos are played behind it
by `lib/slidevideo.py`. Both explain how.

`lib/slideeditor.py`, `lib/slidegrid.py` and `lib/editorform.py` have what both editors share. What is only for songs is in
`lib/interactiveeditor.py` and `lib/editsongform.py`, and for custom slides in `lib/customeditor.py` and
`lib/editcustomform.py`.

## Development

Set up the environment and run the tests as described in [the main README](../README.md#development).

`python tests\openlp_session.py` starts a real OpenLP from that checkout with the plugin installed, in a temporary
folder with its own settings, and edits a song and custom slides from start to finish. Close OpenLP first; it takes
about a minute.

`python tests\video_session.py "C:\Program Files\OpenLP\OpenLP.exe" <video> <other video>` plays videos behind slides
in an installed OpenLP, and looks at the screen for black moments. It is also the test that the plugin works there:
OpenLP's own builds do not have all of Python's modules.
