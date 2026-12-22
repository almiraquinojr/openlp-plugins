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
Keeps OpenLP's Live panel up to date while WPS shows a presentation.

OpenLP fills the panel with a picture of the screen. It first waits half a second for the slide to appear, in which all
of OpenLP is blocked, and does so more than once for a change of slide. It also takes the picture when the show has
ended, and then the desktop is in it.

It also looks for changes made in the show itself, such as with a clicker. But it stops looking when it closes a live
presentation, which it does after starting the next one: from then on such changes are missed.
"""
import datetime

from PyQt5 import QtCore, QtGui

from openlp.core.lib import image_to_byte

from .wpscontroller import WpsDocument

# When to take a picture, in milliseconds after a change: as soon as WPS has drawn the slide, and again for transitions
PICTURE_TIMES = (100, 600, 1500)
# How often to look for a change made in the show itself, in milliseconds
POLL_INTERVAL = 200


class LivePanel:
    """
    Takes over two methods of the live controller, for presentations shown with WPS only.
    """
    def __init__(self, live_controller, live_handler):
        self.live_controller = live_controller
        self.live_handler = live_handler
        self.poll_timer = QtCore.QTimer()
        self.poll_timer.setInterval(POLL_INTERVAL)
        self.poll_timer.timeout.connect(self.poll)
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.take_picture)
        self.pictures_taken = 0
        self.shown_picture = None

    def attach(self):
        self._capture_screen = self.live_controller._capture_maindisplay
        self._update_preview = self.live_controller.update_preview
        self.live_controller._capture_maindisplay = self.capture
        self.live_controller.update_preview = self.update_preview
        self.poll_timer.start()

    def detach(self):
        self.poll_timer.stop()
        self.timer.stop()
        # Uncovers the class's own methods
        del self.live_controller._capture_maindisplay, self.live_controller.update_preview

    def _wps_document(self):
        """The live presentation, or None if something else is live."""
        item, document = self.live_controller.service_item, self.live_handler.doc
        if item is not None and item.name == 'presentations' and isinstance(document, WpsDocument):
            return document
        return None

    def poll(self):
        if self._wps_document() is not None:
            self.live_handler.poll()

    def capture(self):
        """
        A picture of the screen, or of the slide if its show is not on the screen.
        """
        document = self._wps_document()
        picture = document.get_picture_instead_of_screen() if document else None
        return QtGui.QPixmap(str(picture)) if picture else self._capture_screen()

    def update_preview(self):
        """
        Stands in for the live controller's method, without waiting.
        """
        self.timer.stop()
        if self._wps_document() is None or self.live_controller.current_hide_mode:
            self._update_preview()
            return
        self.live_controller.screen_capture = None
        self.live_controller.slide_changed_time = datetime.datetime.now()
        self.pictures_taken = 0
        self.shown_picture = None
        self.timer.start(PICTURE_TIMES[0])

    def take_picture(self):
        """
        Show the screen in the panel, and plan the next picture.
        """
        live = self.live_controller
        if self._wps_document() is None or live.current_hide_mode:
            return
        picture = image_to_byte(live._capture_maindisplay())
        live.screen_capture = picture
        if picture != self.shown_picture:
            self.shown_picture = picture
            live.preview_display.set_single_image_data('#000', picture)
            if live.preview_display.hide_mode:
                live.preview_display.show_display()
            # For the web remote
            live.output_has_changed()
        self.pictures_taken += 1
        if self.pictures_taken < len(PICTURE_TIMES):
            self.timer.start(PICTURE_TIMES[self.pictures_taken] - PICTURE_TIMES[self.pictures_taken - 1])
