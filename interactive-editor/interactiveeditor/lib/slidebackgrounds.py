# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008 OpenLP Developers                                   #
# ---------------------------------------------------------------------- #
# This program is free software: you can redistribute it and/or modify   #
# it under the terms of the GNU General Public License as published by   #
# the Free Software Foundation, either version 3 of the License, or      #
# (at your option) any later version.                                    #
#                                                                        #
# This program is distributed in the hope that it will be useful,        #
# but WITHOUT ANY WARRANTY; without even the implied warranty of         #
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the          #
# GNU General Public License for more details.                           #
#                                                                        #
# You should have received a copy of the GNU General Public License      #
# along with this program.  If not, see <https://www.gnu.org/licenses/>. #
##########################################################################
"""
Shows the backgrounds of single slides in Preview and Live.

OpenLP gives all slides of an item the background of its theme, and has no hook to change that. So this adds to three
of its functions:

* the Songs and Custom Slides plugins put the backgrounds in the ``metadata`` of a service item's slides, from where
  OpenLP saves them in service files;
* the service item passes them on to the slides as they are shown, which can be more, when a text does not fit on one;
* the display puts them on the slides of its page. The page shows its slides with reveal.js, which can do this.

A video is not on the page: it plays in a window behind it (see ``slidevideo.py``), so nothing on the page may be in
front of it. The theme's background, which is behind all slides of an item, then moves to the slides without their own.

A display is only changed once it gets a slide with a background, and everything else is left as it was.
"""
import functools
import importlib
import logging

from openlp.core.common.registry import Registry
from openlp.core.display.window import DisplayWindow
from openlp.core.lib.serviceitem import ServiceItem

from .backgrounds import CUSTOM, METADATA_KEY, SONGS, BackgroundStore, Part, background_css, background_video, \
    set_slide_backgrounds, split_verse
from .slidevideo import SlideVideos

log = logging.getLogger(__name__)

# The style is needed because OpenLP hides all backgrounds after the second one, for its transitions between items. That
# also hides those of the slides, which are inside the item's. They keep being hidden inside a hidden one.
PAGE_SCRIPT = """
(function () {
  if (Display._hasSlideBackgrounds) {
    return;
  }
  Display._hasSlideBackgrounds = true;
  var style = document.createElement("style");
  style.textContent = ".reveal .backgrounds > .slide-background:nth-child(-n+2) > .slide-background:nth-child(n) " +
    "{ visibility: inherit; }" +
    // With a video in the item there is nothing behind the slides, so they cannot fade into each other
    ".reveal .backgrounds > .slide-background > .slide-background.no-item-background " +
    "{ transition: none !important; }" +
    ".reveal .backgrounds > .slide-background > .slide-background.no-item-background.shows-video " +
    "{ opacity: 0 !important; transition: opacity 300ms linear !important; }";
  document.head.appendChild(style);
  var setTextSlides = Display.setTextSlides;
  var applyTheme = Display.applyTheme;
  var setBackgroundImage = Display.setBackgroundImage;
  var newSlides = null;
  function setBackground(slide, background) {
    slide.setAttribute("data-background", background);
    slide.setAttribute("data-background-size", "cover");
  }
  function applyBackgrounds(item) {
    var slides = Array.from(item ? item.children : []);
    if (newSlides) {
      slides.forEach(function (slide) {
        var data = newSlides[slide.getAttribute("data-slide")] || {};
        slide._ownBackground = data.background;
        slide._hasVideo = data.video;
      });
    }
    var itemBackground = null;
    if (slides.some(function (slide) { return slide._hasVideo; })) {
      itemBackground = item.getAttribute("data-background");
      item.setAttribute("data-background", "transparent");
    }
    slides.forEach(function (slide) {
      if (itemBackground) {
        slide.classList.add("no-item-background");
      }
      if (slide._ownBackground || itemBackground) {
        setBackground(slide, slide._ownBackground || itemBackground);
      }
    });
  }
  Display.setTextSlides = function (slides) {
    newSlides = slides;
    try {
      return setTextSlides.apply(Display, arguments);
    } finally {
      newSlides = null;
    }
  };
  Display.applyTheme = function (item) {
    var result = applyTheme.apply(Display, arguments);
    applyBackgrounds(item);
    return result;
  };
  Display.setBackgroundImage = function () {
    setBackgroundImage.apply(Display, arguments);
    applyBackgrounds(Display._slidesContainer.children[0]);
    Reveal.sync();
  };
  // Whether the picture of a slide covers its video. All others always do.
  Display.coverSlideVideo = function (row, isCovered) {
    var item = Display._slidesContainer.children[0];
    Array.from(item ? item.children : []).forEach(function (slide, index) {
      [slide, slide.slideBackgroundElement].forEach(function (element) {
        if (element) {
          element.classList.toggle("shows-video", Boolean(slide._hasVideo) && index === row && !isCovered);
        }
      });
    });
  };
})();
"""


class SlideTitle(str):
    """
    The title of a service item's slide that also has its background. OpenLP copies the titles, and little else, to the
    slides it shows.
    """
    background = None


def is_active():
    plugin = Registry().get('interactive_editor_plugin')
    return bool(plugin and plugin.is_active())


def song_parts(song):
    """
    The (label, text) pairs of the parts of a song from the database.
    """
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    parts = []
    for attributes, text in SongXML().get_verses(song.lyrics):
        parts.extend(split_verse(attributes['type'][0] + attributes['label'], text))
    return parts


def custom_parts(custom_slide):
    from openlp.plugins.custom.lib.customxmlhandler import CustomXML
    return [('', text) for _attributes, text in CustomXML(custom_slide.text).get_verses()]


def _load_song(media_item, item_id):
    from openlp.plugins.songs.lib.db import Song
    song = media_item.plugin.manager.get_object(Song, item_id)
    return song.title, song_parts(song)


def _load_custom(media_item, item_id):
    from openlp.plugins.custom.lib.db import CustomSlide
    custom_slide = media_item.plugin.db_manager.get_object(CustomSlide, item_id)
    return custom_slide.title, custom_parts(custom_slide)


def _wrap_generate(original, kind, load_item):
    @functools.wraps(original)
    def generate_slide_data(self, service_item, **kwargs):
        result = original(self, service_item, **kwargs)
        if result and is_active():
            try:
                title, parts = load_item(self, service_item.edit_id)
                backgrounds = BackgroundStore().load(kind, service_item.edit_id, title, parts)
                if any(backgrounds):
                    set_slide_backgrounds(service_item.slides, [Part(*part, background) for part, background
                                                                in zip(parts, backgrounds)])
            except Exception:
                log.exception('Could not add the backgrounds of the slides')
        return result
    return generate_slide_data


def _wrap_create_slides(original):
    @functools.wraps(original)
    def _create_slides(self):
        for slide in self.slides:
            background = (slide.get('metadata') or {}).get(METADATA_KEY)
            if background or isinstance(slide['title'], SlideTitle):
                slide['title'] = SlideTitle(slide['title'])
                slide['title'].background = background
        original(self)
        for slide in self._rendered_slides or []:
            background = getattr(slide['title'], 'background', None)
            if background:
                slide['background'] = background
    return _create_slides


def _wrap_load_verses(original):
    @functools.wraps(original)
    def load_verses(self, verses, *args, **kwargs):
        videos = []
        if any('background' in verse for verse in verses):
            show, plays_videos = is_active(), is_live_display(self)
            backgrounds = [verse.get('background') if show else None for verse in verses]
            videos = [background_video(background) if plays_videos else None for background in backgrounds]
            verses = [dict(verse, background=background_css(background, is_first_frame=bool(video)), video=bool(video))
                      for verse, background, video in zip(verses, backgrounds, videos)]
            if any(verse['background'] or verse['video'] for verse in verses):
                self._run_javascript(PAGE_SCRIPT)
        result = original(self, verses, *args, **kwargs)
        slide_videos = videos_of(self, create=any(videos))
        if slide_videos:
            slide_videos.set_paths(videos)
        return result
    return load_verses


# ---- Videos ----------------------------------------------------------------------------------------------------------

def is_live_display(display):
    """
    Whether a display is one the audience sees, and not one of OpenLP's previews.
    """
    live_controller = Registry().get('live_controller')
    return bool(display.is_display and live_controller and display in live_controller.displays)


def videos_of(display, create=False):
    """
    The SlideVideos of a display, or None when it never had a slide with a video.
    """
    slide_videos = getattr(display, '_slide_videos', None)
    if not slide_videos and create:
        slide_videos = display._slide_videos = SlideVideos(display)
    return slide_videos


def _wrap_go_to_slide(original):
    @functools.wraps(original)
    def go_to_slide(self, verse):
        slide_videos = videos_of(self)
        if slide_videos:
            slide_videos.before_slide(verse)
        original(self, verse)
        if slide_videos:
            slide_videos.update()
    return go_to_slide


def _wrap_other_content(original):
    """
    For the functions of the display that replace the slides with something else.
    """
    @functools.wraps(original)
    def show_other_content(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        slide_videos = videos_of(self)
        if slide_videos:
            slide_videos.set_paths([])
            slide_videos.update()
        return result
    return show_other_content


def _wrap_visibility(original):
    """
    For the functions that show and hide the display.
    """
    @functools.wraps(original)
    def change_visibility(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        slide_videos = videos_of(self)
        if slide_videos:
            slide_videos.update()
        return result
    return change_visibility


def _wrap_deregister(original):
    @functools.wraps(original)
    def deregister_display(self):
        slide_videos = videos_of(self)
        if slide_videos:
            slide_videos.close()
            self._slide_videos = None
        original(self)
    return deregister_display


def stop_videos():
    """
    Stop the videos of all slides, for when the plugin is made inactive or OpenLP closes.
    """
    live_controller = Registry().get('live_controller')
    for display in live_controller.displays if live_controller else ():
        slide_videos = videos_of(display)
        if slide_videos:
            slide_videos.close()


def install_slide_backgrounds():
    """
    Add the backgrounds to OpenLP. This is done once, for as long as it runs: they do nothing while the plugin is
    inactive.
    """
    ServiceItem._create_slides = _wrap_create_slides(ServiceItem._create_slides)
    DisplayWindow.load_verses = _wrap_load_verses(DisplayWindow.load_verses)
    for wrap, names in ((_wrap_go_to_slide, ['go_to_slide']), (_wrap_visibility, ['show_display', 'hide_display']),
                        (_wrap_other_content, ['load_images', 'finish_with_current_item', 'set_single_image',
                                               'set_single_image_data', 'set_startup_screen']),
                        (_wrap_deregister, ['deregister_display'])):
        for name in names:
            setattr(DisplayWindow, name, wrap(getattr(DisplayWindow, name)))
    for module, name, kind, load_item in (
            ('openlp.plugins.songs.lib.mediaitem', 'SongMediaItem', SONGS, _load_song),
            ('openlp.plugins.custom.lib.mediaitem', 'CustomMediaItem', CUSTOM, _load_custom)):
        media_item = getattr(importlib.import_module(module), name)
        media_item.generate_slide_data = _wrap_generate(media_item.generate_slide_data, kind, load_item)
