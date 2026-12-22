# Interactive Song Editor – community plugin for OpenLP 3.1.x

Adds an interactive mode to OpenLP's song editor: all lyrics as text on the left, and the slides they make, with the
song's theme, on the right.

![The song editor in interactive mode](docs/interactive.png)

It installs next to an official OpenLP build: you copy a folder, nothing in OpenLP is modified or rebuilt.

| Folder               | What it is                                               |
|----------------------|----------------------------------------------------------|
| `interactiveeditor/` | The plugin. This folder is what gets copied into OpenLP. |
| `tests/`             | Tests, run against an OpenLP 3.1.x checkout.             |

## Requirements

- OpenLP **3.1.7 or a later 3.1.x**. On any other version the plugin disables itself and OpenLP's normal song editor
  stays in place.
- The Songs plugin enabled.
- Nothing to `pip install`: it only uses packages bundled with OpenLP.

## Install

See [the main README](../README.md#install).

The plugin is active from the first start. To get OpenLP's normal song editor back, set *Interactive Song Editor* to
*Inactive* in *Settings > Manage Plugins*, or uninstall the plugin (delete its folder). Songs are saved in OpenLP's own
format, so nothing needs converting.

## Use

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

## How it works

OpenLP has no hook for changing the song editor. Community plugins are loaded after the Songs plugin's modules but
before it creates its editor, so this plugin puts its own subclass of `EditSongForm` in the place of OpenLP's. When the
OpenLP version is not supported, or anything goes wrong while setting up, OpenLP's own editor is used and the reason is
in OpenLP's log.

## Development

Set up the environment and run the tests as described in [the main README](../README.md#development).

`python tests\openlp_session.py` starts a real OpenLP from that checkout with the plugin installed, in a temporary
folder with its own settings, and edits a song from start to finish. Close OpenLP first; it takes about half a minute.
