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
Has an item of the service go live at a time of the day.
"""
import logging
from datetime import datetime, time, timedelta

from PyQt5 import QtCore, QtWidgets

from openlp.core.common.i18n import translate
from openlp.core.common.mixins import RegistryProperties

from .ending import get_start

log = logging.getLogger(__name__)

# How long before the time the user is told
NOTICE = timedelta(minutes=1)
# An item that is later than this does not start anymore, such as after the computer slept
MAX_LATE = timedelta(minutes=1)
INTERVAL = 500


def as_time(text):
    """
    :param text: A time such as '09:55'.
    """
    return time.fromisoformat(text)


def show_time(text):
    """
    :return: A time such as '09:55' the way the computer shows times.
    """
    return QtCore.QLocale.system().toString(QtCore.QTime.fromString(text, 'HH:mm'), QtCore.QLocale.ShortFormat)


def next_moment(text, after):
    """
    :param text: A time such as '09:55'.
    :param after: A ``datetime``.
    :return: When it is that time for the first time after it, as a ``datetime``.
    """
    moment = datetime.combine(after.date(), as_time(text))
    return moment if moment > after else moment + timedelta(days=1)


class NoticeBar(QtWidgets.QFrame):
    """
    Tells above the service that an item is about to start. It is no window of its own, as that could end up on the
    screen the audience sees.
    """
    def __init__(self, parent, on_cancel):
        super().__init__(parent)
        self.setObjectName('schedule_notice')
        self.setStyleSheet('#schedule_notice, #schedule_notice QLabel { background: #ffc83d; color: black; }')
        self.label = QtWidgets.QLabel(self)
        self.label.setWordWrap(True)
        # A title is no HTML
        self.label.setTextFormat(QtCore.Qt.PlainText)
        self.cancel_button = QtWidgets.QPushButton(translate('ServiceAutomationPlugin', "Don't Start"), self)
        self.cancel_button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.cancel_button.clicked.connect(on_cancel)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(6, 4, 6, 4)
        row.addWidget(self.label, 1)
        row.addWidget(self.cancel_button)
        self.hide()


class Scheduler(QtCore.QObject, RegistryProperties):
    """
    Looks at the clock, and has items go live when it is time.
    """
    def __init__(self, advancer):
        """
        :param advancer: The ``Advancer``, which knows how to go to an item.
        """
        super().__init__()
        self.advancer = advancer
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(INTERVAL)
        self.timer.timeout.connect(self.on_tick)
        self.last = None
        # The next item and its moment, while the user is told about it
        self.announced = None
        # What the user does not want to start: the item's identifier and the moment
        self.cancelled = set()
        self.is_starting = False
        self.notice = None

    def now(self):
        return datetime.now()

    def start(self):
        self.last = self.now()
        self.notice = NoticeBar(self.service_manager, self.on_cancel)
        layout = self.service_manager.layout
        layout.insertWidget(layout.indexOf(self.service_manager.service_manager_list), self.notice)
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self.notice.hide()
        self.service_manager.layout.removeWidget(self.notice)
        self.notice.deleteLater()
        self.notice = None

    def on_tick(self):
        # Showing an item lets OpenLP handle other events, such as this timer
        if self.is_starting:
            return
        now, last = self.now(), self.last
        self.last = now
        if now < last:
            # The clock was set back
            last = now
        due, coming = [], []
        for entry in self.service_manager.service_items:
            item = entry['service_item']
            if get_start(item) is None:
                continue
            moment = next_moment(get_start(item), last)
            if (item.unique_identifier, moment) in self.cancelled:
                continue
            if moment <= now:
                due.append((moment, item))
            elif moment - now <= NOTICE:
                coming.append((moment, item))
        self.cancelled = {(name, moment) for name, moment in self.cancelled if moment > now}
        self.announce(min(coming, key=lambda entry: entry[0]) if coming else None, now)
        due = [(moment, item) for moment, item in due if self.can_start(moment, item, now)]
        if due:
            # With more than one: the latest, and the first in the service of those
            self.go_live(max(due, key=lambda entry: entry[0])[1])

    @staticmethod
    def can_start(moment, item, now):
        if now - moment > MAX_LATE:
            log.warning('An item did not start at %s, as it is %s now', moment, now)
            return False
        if not item.is_valid:
            log.warning('An item did not start at %s, as OpenLP cannot show it', moment)
            return False
        return True

    def announce(self, coming, now):
        """
        Tell the user about the next item, or stop doing so.
        """
        self.announced = coming
        if coming is None:
            self.notice.hide()
            return
        moment, item = coming
        seconds = int((moment - now).total_seconds()) + 1
        self.notice.label.setText(translate('ServiceAutomationPlugin', '"{title}" starts in {seconds} s').format(
            title=item.get_display_title(), seconds=min(seconds, int(NOTICE.total_seconds()))))
        self.notice.show()

    def on_cancel(self):
        if self.announced is not None:
            moment, item = self.announced
            self.cancelled.add((item.unique_identifier, moment))
            self.announce(None, None)

    def go_live(self, item):
        log.info('It is time for an item: %s', get_start(item))
        self.is_starting = True
        try:
            position = self.advancer.find_live_item()
            if position is not None and self.service_manager.service_items[position]['service_item'] is item:
                # The user was earlier. Do not start it over.
                self.advancer.show_live_item()
            else:
                self.advancer.go_to(item)
        finally:
            self.is_starting = False
