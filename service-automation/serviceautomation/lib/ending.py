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
What happens when a service item ends, when it starts, and keeping both in the service file.
"""
import logging
import uuid

from openlp.core.lib.serviceitem import ServiceItem

from .clock import is_time
from .countdown import KEY as COUNTDOWN_KEY
from .countdown import Countdown, get_countdown, set_countdown, use_own_theme

log = logging.getLogger(__name__)

# The attributes of a ServiceItem, and the keys in the service file. Do not change them once released.
KEY = 'auto_advance'
START_KEY = 'auto_start_at'
MAX_SECONDS = 3600


class Action:
    """
    What to do. The values are in service files.
    """
    Nothing = 'nothing'
    Next = 'next'
    Item = 'item'
    Again = 'again'
    Blank = 'blank'
    Theme = 'theme'


MEDIA_ACTIONS = [Action.Nothing, Action.Next, Action.Item, Action.Again]
SLIDE_ACTIONS = [Action.Nothing, Action.Next, Action.Item, Action.Blank, Action.Theme]


class Ending:
    """
    What happens when an item ends. OpenLP makes copies of service items, which share this object.
    """
    def __init__(self, ending_id=None, action=Action.Nothing, target=None, seconds=0):
        """
        :param ending_id: Identifies the item in the service file. OpenLP's own identifier is not saved.
        :param action: One of the values of ``Action``.
        :param target: The ``ending_id`` of the item to go to, for ``Action.Item``.
        :param seconds: How long to wait first.
        """
        self.id = ending_id or uuid.uuid4().hex
        self.action = action
        self.target = target
        self.seconds = seconds

    def to_dict(self):
        return {'id': self.id, 'action': self.action, 'target': self.target, 'seconds': self.seconds}

    @classmethod
    def from_dict(cls, data):
        """
        :param data: What was in a service file, which may be anything.
        :return: The ``Ending``, or None when it is of no use.
        """
        if not isinstance(data, dict) or not isinstance(data.get('id'), str):
            return None
        action, target, seconds = data.get('action'), data.get('target'), data.get('seconds')
        if action not in MEDIA_ACTIONS + SLIDE_ACTIONS:
            action = Action.Nothing
        if not isinstance(seconds, int):
            seconds = 0
        return cls(data['id'], action, target if isinstance(target, str) else None,
                   min(max(seconds, 0), MAX_SECONDS))


def actions_for(item):
    """
    What can happen when an item ends. Nothing can for a presentation, as OpenLP is not told when it ends.

    :param item: The ``ServiceItem``.
    """
    if item.is_media():
        return MEDIA_ACTIONS
    if item.is_text() or item.is_image():
        return SLIDE_ACTIONS
    return []


def has_own_end(item):
    """
    Whether an item ends by itself. Others end when their last slide was shown long enough.
    """
    return item.is_media() or get_countdown(item) is not None


def get_ending(item):
    """
    :return: The item's ``Ending``, or None.
    """
    return getattr(item, KEY, None)


def ensure_ending(item):
    """
    :return: The item's ``Ending``, which is made if it has none.
    """
    if get_ending(item) is None:
        setattr(item, KEY, Ending())
    return get_ending(item)


def get_start(item):
    """
    :return: The time at which the item starts by itself, such as '09:55', or None.
    """
    return getattr(item, START_KEY, None)


def set_start(item, start):
    """
    :param item: The ``ServiceItem``.
    :param start: The time, such as '09:55'. Anything else is no time, as it can come from a service file.
    """
    setattr(item, START_KEY, start if is_time(start) else None)


def keep_in_service_files():
    """
    Have service items save and load their ending, start and countdown, and keep the first two when they are edited.
    This stays when the plugin is set to inactive, or saving a service would lose what was chosen.
    """
    if hasattr(ServiceItem.get_service_repr, KEY):
        return
    original_save, original_load = ServiceItem.get_service_repr, ServiceItem.set_from_service
    original_merge, original_update_theme = ServiceItem.merge, ServiceItem.update_theme

    def get_service_repr(self, lite_save):
        data = original_save(self, lite_save)
        ending = get_ending(self)
        if ending is not None:
            data['header'][KEY] = ending.to_dict()
        if get_start(self) is not None:
            data['header'][START_KEY] = get_start(self)
        if get_countdown(self) is not None:
            data['header'][COUNTDOWN_KEY] = get_countdown(self).to_dict()
        return data

    def set_from_service(self, service_item, *args, **kwargs):
        original_load(self, service_item, *args, **kwargs)
        header = service_item['serviceitem']['header']
        setattr(self, KEY, Ending.from_dict(header.get(KEY)))
        set_start(self, header.get(START_KEY))
        if self.is_text():
            set_countdown(self, Countdown.from_dict(header.get(COUNTDOWN_KEY)))
            if get_countdown(self) is not None:
                use_own_theme(self)

    def merge(self, other):
        original_merge(self, other)
        setattr(self, KEY, get_ending(other))
        set_start(self, get_start(other))

    def update_theme(self, theme):
        # "Change Item Theme" in the menu of the item
        original_update_theme(self, theme)
        if get_countdown(self) is not None:
            use_own_theme(self)

    setattr(get_service_repr, KEY, True)
    ServiceItem.get_service_repr = get_service_repr
    ServiceItem.set_from_service = set_from_service
    ServiceItem.merge = merge
    ServiceItem.update_theme = update_theme
