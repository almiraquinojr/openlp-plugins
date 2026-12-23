# Interactive Editor – community plugin for OpenLP 3.1.x

Adds an interactive mode to OpenLP's editors of songs and custom slides: all text on the left, and the slides it makes,
with their theme, on the right.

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
- **The strip under the preview** shows every slide; click one to go to it. Slides that are too long for the screen
  have a red border.
- **From the Preview panel** (its edit button), the panel follows the edits as you type. Live never does, and *Cancel*
  puts the song in Preview back as it was.

An empty line always splits the slide, so a verse that has empty lines *within* a slide gets splits there when it is
saved from the interactive editor. A song with verse labels the editor cannot show (such as `V1a`) stays in the verse
list.

## Custom slides

Edit custom slides and use the *Slide list | Interactive* switch next to the title. The mode used last is remembered apart
from the song editor's. The tools, the text size, the strip of slides and the Preview panel work as for songs, but
there are no sections, and slides are split differently:

- **A new slide** (Ctrl+Enter) starts with the line the cursor is on, or below it from the end of the line. It is shown
  as a dashed line. On the first line of a slide this adds an empty slide above it. Backspace or Delete next to the line
  joins the slides again.
- **Empty lines stay in the slide**, as the space between paragraphs.
- **An optional split** (Ctrl+Shift+Enter) only splits when the text does not fit on one slide.

A dashed line is the `[===]` of OpenLP's *Edit All* window, so text with those can be pasted. Slides that already have
such a line within one slide stay in the slide list.

## How it works

OpenLP has no hook for changing its editors. Community plugins are loaded after the modules of the Songs and Custom
Slides plugins but before those create their editors, so this plugin puts its own subclasses of `EditSongForm` and
`EditCustomForm` in the place of OpenLP's. When the OpenLP version is not supported, or anything goes wrong while setting
up, OpenLP's own editor is used and the reason is in OpenLP's log.

`lib/slideeditor.py` and `lib/editorform.py` have what both editors share. What is only for songs is in
`lib/interactiveeditor.py` and `lib/editsongform.py`, and for custom slides in `lib/customeditor.py` and
`lib/editcustomform.py`.

## Development

Set up the environment and run the tests as described in [the main README](../README.md#development).

`python tests\openlp_session.py` starts a real OpenLP from that checkout with the plugin installed, in a temporary
folder with its own settings, and edits a song and custom slides from start to finish. Close OpenLP first; it takes
less than a minute.
