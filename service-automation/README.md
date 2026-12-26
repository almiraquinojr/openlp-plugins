# Service Automation – community plugin for OpenLP 3.1.x

Starts items of the service by itself, without anyone at the computer:

- **when another item ends**, such as a welcome image after the opening video;
- **at a time of the day**, such as the opening video at 10:00.

It also adds a **countdown**, such as "We start in 05:00".

## Install

See [the main README](../README.md#install). It needs OpenLP **3.1.7 or a later 3.1.x**; on anything else it disables
itself.

## Choosing for an item

Right-click an item in the service and choose *Automation...*. One window has both when it starts and what happens when
it ends:

![Choosing when a video starts, and what happens when it ends](docs/dialog.png)

## When an item ends

Under *When it ends*, choose one of these:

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

Under *Start*, turn on *Start by itself at* and choose the time. Any item can have a time, also a presentation.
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

## A countdown

Choose *Add Countdown* in the toolbar of the service, the button with a stopwatch:

![Making a countdown](docs/countdown.png)

- *Until* counts to a time of the day, and ends then whenever it was started. When that time is over already, it goes on
  at once.
- *For* takes the same time each time the item goes live.

To play the opening video when it reaches zero, right-click the countdown, choose *Automation...*, and then the video
under *When it ends*. If you choose nothing there, it stays at 00:00. It can also start by itself, under *Start*.

Under *Theme* you can give the countdown a theme of its own, which it then has whatever *Theme Level* is in OpenLP's
settings. *Default* is the theme that other items in the service get. A computer that does not have the chosen theme uses
the default one.

When a countdown goes live, it always shows the screen, as *Show Presentation* does, also after a black screen or the
desktop. You can still hide the screen after that.

The stage view and the remote show the time too. *Edit Countdown...* in its menu also works while it is live; one of the kind *For* starts again then.
While the screen is blanked, the time goes on, but nothing happens at zero until you show the screen again.

## Good to know

- With a video as the background of the theme, turn on *Theme background videos come back after a hidden screen* in the
  [Tweaks](../tweaks/README.md) plugin. Otherwise OpenLP leaves that video hidden in some cases when you hide the screen
  and show it again.

- The choices are saved in the service file. A computer without the plugin can open that file too, but loses them when it
  saves it. A countdown is a custom slide there, on which the time stands still.
- Presentations (PowerPoint, Impress, PDF) can only have a start, as OpenLP is not told when they end. They can be the
  item to go to.
- Only items in the service count, not those shown from the library.
