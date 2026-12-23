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
A countdown: an item of the service with a text and the time that is left, which goes on while it is live.
"""
import json
import logging
import math
import re
from copy import deepcopy
from datetime import datetime, timedelta

import qtawesome as qta
from PyQt5 import QtCore

from openlp.core.common.i18n import translate
from openlp.core.common.mixins import RegistryProperties
from openlp.core.common.registry import Registry
from openlp.core.lib import ItemCapabilities
from openlp.core.lib.serviceitem import ServiceItem

from .clock import is_time, next_moment, show_time

log = logging.getLogger(__name__)

# The attribute of a ServiceItem, and the key in the service file. Do not change it once released.
KEY = 'auto_countdown'
MAX_SECONDS = 24 * 3600
# In the slide of a countdown to a time of the day, for as long as it is not live
UNKNOWN = '--:--'
# A time of the day that is further away than this is over for today
FAR = timedelta(hours=12)
# How often to look at the clock, in milliseconds
INTERVAL = 100
# Changes the line with the time in the newest slides, which are the first ones. Only that text changes, so that there
# is no transition. The digits get the same width where the font can do that, or the text would move with every second.
SCRIPT = '''(function (time) {
  var slides = document.querySelector('.slides');
  if (!slides || !slides.firstElementChild) { return; }
  var walker = document.createTreeWalker(slides.firstElementChild, NodeFilter.SHOW_TEXT), line = null;
  while (walker.nextNode()) {
    if (/^\\s*(--:--|(\\d+:)?\\d\\d:\\d\\d)\\s*$/.test(walker.currentNode.nodeValue)) { line = walker.currentNode; }
  }
  if (line) {
    line.parentNode.style.fontVariantNumeric = 'tabular-nums';
    line.nodeValue = time;
  }
})(%s)'''


def format_seconds(seconds):
    """
    :return: Such as '05:00', or '1:05:00' from an hour.
    """
    hours, minutes, seconds = seconds // 3600, seconds // 60 % 60, seconds % 60
    return f'{hours}:{minutes:02}:{seconds:02}' if hours else f'{minutes:02}:{seconds:02}'


class Countdown:
    """
    What a countdown item shows. It is for a time, or until a time of the day.
    """
    def __init__(self, text='', seconds=0, until=None):
        """
        :param text: The line above the time.
        :param seconds: How long it takes.
        :param until: The time of the day at which it ends, such as '10:00', instead of ``seconds``.
        """
        self.text = text
        self.seconds = seconds
        self.until = until

    def to_dict(self):
        return {'text': self.text, 'seconds': self.seconds, 'until': self.until}

    @classmethod
    def from_dict(cls, data):
        """
        :param data: What was in a service file, which may be anything.
        :return: The ``Countdown``, or None when it is of no use.
        """
        if not isinstance(data, dict):
            return None
        text = data.get('text') if isinstance(data.get('text'), str) else ''
        if is_time(data.get('until')):
            return cls(text, until=data['until'])
        seconds = data.get('seconds')
        if type(seconds) is not int or not 0 < seconds <= MAX_SECONDS:
            return None
        return cls(text, seconds)

    def first_time(self):
        """
        :return: The time that is in the slide.
        """
        return UNKNOWN if self.until else format_seconds(self.seconds)

    def title(self):
        if self.until:
            title = translate('ServiceAutomationPlugin', 'Countdown to {time}').format(time=show_time(self.until))
        else:
            title = translate('ServiceAutomationPlugin', 'Countdown of {time}').format(time=self.first_time())
        return f'{title}: {self.text}' if self.text else title

    def end(self, now):
        """
        :param now: When it starts, as a ``datetime``.
        :return: When it ends. That is before now, when the time of the day is over.
        """
        if not self.until:
            return now + timedelta(seconds=self.seconds)
        moment = next_moment(self.until, now)
        return moment - timedelta(days=1) if moment - now > FAR else moment


def get_countdown(item):
    """
    :return: The item's ``Countdown``, or None when it is another item.
    """
    return getattr(item, KEY, None)


def set_countdown(item, countdown):
    """
    :param item: The ``ServiceItem``.
    :param countdown: The ``Countdown`` or None.
    """
    setattr(item, KEY, countdown)
    if countdown is not None:
        item.icon = qta.icon('mdi.timer-outline')


def use_own_theme(item):
    """
    Have OpenLP use the theme that was chosen for a countdown. For other items with text it only does so when the theme
    level in the settings is "Song". Without a theme, or with one that this computer does not have, a countdown gets the
    same theme as they do.
    """
    themes = Registry().get('theme_manager').get_theme_names()
    if item.theme in themes and not item.is_capable(ItemCapabilities.ProvidesOwnTheme):
        item.add_capability(ItemCapabilities.ProvidesOwnTheme)
    elif item.theme not in themes and item.is_capable(ItemCapabilities.ProvidesOwnTheme):
        item.remove_capability(ItemCapabilities.ProvidesOwnTheme)


def fill_item(item, countdown, theme=None):
    """
    Have an item show a countdown. It stays the same item, also for the live copy of it.

    :param item: The ``ServiceItem``.
    :param countdown: The ``Countdown``.
    :param theme: The name of a theme, or None for the one that other items get.
    """
    item.theme = theme
    use_own_theme(item)
    identifier = item.unique_identifier
    item.title = countdown.title()
    item.slides = []
    item._clear_slides_cache()
    item._print_slides = None
    item.add_from_text('\n'.join(part for part in (countdown.text, countdown.first_time()) if part))
    # Adding text gave it another one
    item.unique_identifier = identifier
    set_countdown(item, countdown)


def make_item(countdown, theme=None):
    """
    :param countdown: The ``Countdown``.
    :param theme: The name of its theme, or None.
    :return: A ``ServiceItem`` for a countdown. Without this plugin, it is a custom slide.
    """
    item = ServiceItem()
    item.name = 'custom'
    item.add_capability(ItemCapabilities.CanPreview)
    fill_item(item, countdown, theme)
    return item


class CountdownRunner(QtCore.QObject, RegistryProperties):
    """
    Has the time go on while a countdown is live.
    """
    def __init__(self):
        super().__init__()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(INTERVAL)
        self.timer.timeout.connect(self.on_tick)
        # The live item, when that is a countdown. OpenLP makes a copy each time an item goes live.
        self.item = None
        self.end = None
        # The time as it is on the screen
        self.shown = None
        self.is_telling = False

    def now(self):
        return datetime.now()

    def start(self):
        self.live_controller.slidecontroller_changed.connect(self.on_live_changed)
        self.on_live_changed()

    def stop(self):
        self.timer.stop()
        self.item = None
        self.live_controller.slidecontroller_changed.disconnect(self.on_live_changed)

    def is_over(self):
        """
        Whether the live item is a countdown that reached zero.
        """
        return self.item is not None and self.item is self.live_controller.service_item and self.now() >= self.end

    def on_live_changed(self):
        if self.is_telling:
            return
        item = self.live_controller.service_item
        if item is not self.item:
            self.timer.stop()
            self.item = item if get_countdown(item) else None
            if self.item is None:
                return
            self.end = get_countdown(item).end(self.now())
            self.shown = get_countdown(item).first_time()
            # The item in the service has the same slides
            item.slides, item._rendered_slides = deepcopy(item.slides), deepcopy(item.rendered_slides)
            self.timer.start()
            self.on_tick()
        elif item is not None:
            # OpenLP can have put the slide on the screen again
            self.show_on_displays()

    def on_tick(self):
        if self.item is not self.live_controller.service_item:
            # OpenLP is busy with the next item
            return
        left = max(math.ceil((self.end - self.now()).total_seconds()), 0)
        time = format_seconds(left)
        if left == 0:
            self.timer.stop()
        if time != self.shown:
            self.change_item(time)
            self.shown = time
        elif left:
            return
        self.show_on_displays()
        self.tell()

    def show_on_displays(self):
        script = SCRIPT % json.dumps(self.shown)
        for display in [*self.live_controller.displays, self.live_controller.preview_display]:
            display._run_javascript(script)

    def change_item(self, time):
        """
        Change the live item too, which is what OpenLP's stage view and remote show.
        """
        slides, rendered_slides = deepcopy(self.item.slides), deepcopy(self.item._rendered_slides)
        for slide in slides[-1:] + rendered_slides[-1:]:
            for key in ('text', 'chords'):
                if key in slide:
                    slide[key] = replace_time(slide[key], self.shown, time)
        # At once, as the remote is served from another thread
        self.item.slides, self.item._rendered_slides = slides, rendered_slides

    def tell(self):
        """
        Tell the stage view and the remote, and at the end also what goes on after it.
        """
        self.is_telling = True
        try:
            self.live_controller.screen_capture = None
            self.live_controller.output_has_changed()
        finally:
            self.is_telling = False


def replace_time(text, old, new):
    """
    :return: The text with the last ``old`` in it replaced.
    """
    return re.sub(f'{re.escape(old)}(?!.*{re.escape(old)})', new, text, count=1, flags=re.DOTALL)
