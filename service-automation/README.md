# Service Automation – community plugin for OpenLP 3.1.x

Starts items of the service by itself, without anyone at the computer:

- **when another item ends**, such as a welcome image after the opening video;
- **at a time of the day**, such as the opening video at 10:00.

## Install

See [the main README](../README.md#install). It needs OpenLP **3.1.7 or a later 3.1.x**; on anything else it disables
itself.

## When an item ends

![Choosing what happens when a video ends](docs/dialog.png)

Right-click an item in the service, choose *When It Ends...* and then one of these:

| | Videos and audio | Songs, custom slides, Bible verses and images |
|---|---|---|
| Go to the next item | yes | yes |
| Go to an item of your choice | yes | yes |
| Play it again | yes | |
| Blank the screen, or show only the theme | | yes |

The service shows what you chose behind each item:

![The service, with what happens after each item](docs/service.png)

### When does an item end?

- **Videos and audio** end when they were played to the end, not when you stop them. *Wait after the end* adds a pause,
  in which the screen is black. While *Loop* is on in the player, they do not end.
- **Items with slides** end when the last slide was on the screen for the *Time on the last slide*. To have the slides
  before it change by themselves too, use OpenLP's *Auto play slides > Auto play slides Once*. While they play in a
  loop, they do not end.

A video that the plugin goes to starts to play, whatever is set for *Auto Start*.

### Stopping it

Show another item, or go back a slide: then nothing happens anymore. Blanking the screen stops the time of an item with
slides, which starts again from the beginning when you show it again.

## At a time of the day

![Choosing the time](docs/start.png)

Right-click an item in the service and choose *Start at Time of Day...*. Any item can have a time, also a presentation.
(OpenLP's own *Start Time* is something else: where in a video to begin.)

One minute before the time, a notice appears above the service. *Don't Start* skips the item for that day:

![The notice above the service](docs/notice.png)

- At its time, the item replaces what is live, also slides or a video in a loop. A blanked screen is shown again.
- OpenLP has to be open with this service. The time counts on every day that it is, so also when you prepare the service
  on the evening before.
- An item that is live already is not started over. A video that waits for the play button does start to play.
- After its time, an item does not start anymore, for example when you open the service later. That also goes for a
  computer that was asleep, unless it is less than a minute late.
- When items have the same time, the first one in the service starts.

## Good to know

- The choices are saved in the service file. A computer without the plugin can open that file too, but loses them when it
  saves it.
- Presentations (PowerPoint, Impress, PDF) have no *When It Ends...*, as OpenLP is not told when they end. They can be
  the item to go to.
- Only items in the service count, not those shown from the library.
