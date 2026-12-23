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
Times of the day, which are kept as text such as '09:55'.
"""
import re
from datetime import datetime, time, timedelta

from PyQt5 import QtCore

TIME = re.compile(r'([01]\d|2[0-3]):[0-5]\d')
# The times that are proposed are a multiple of this, in minutes
STEP = 5


def is_time(text):
    """
    :param text: Anything, as it can come from a service file.
    """
    return isinstance(text, str) and bool(TIME.fullmatch(text))


def show_time(text):
    """
    :return: A time the way the computer shows times.
    """
    return QtCore.QLocale.system().toString(QtCore.QTime.fromString(text, 'HH:mm'), QtCore.QLocale.ShortFormat)


def next_moment(text, after):
    """
    :param text: A time.
    :param after: A ``datetime``.
    :return: When it is that time for the first time after it, as a ``datetime``.
    """
    moment = datetime.combine(after.date(), time.fromisoformat(text))
    return moment if moment > after else moment + timedelta(days=1)


def propose_time(now):
    """
    :param now: A ``datetime``.
    :return: A time that comes soon.
    """
    return (now + timedelta(minutes=STEP - now.minute % STEP)).strftime('%H:%M')
