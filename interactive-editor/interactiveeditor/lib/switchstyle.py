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
How the switches of the interactive editor look: buttons next to each other, with the chosen one highlighted.
"""

STYLE = 'QToolButton {{ border: 1px solid {border}; padding: 0 10px; }}' \
    'QToolButton:hover {{ background-color: {hover}; }}' \
    'QToolButton:checked {{ background-color: palette(highlight); color: palette(highlighted-text); }}'


def _blend(palette, amount):
    """
    The window colour moved towards the text colour, which shows on both light and dark palettes.

    :param float amount: 0 for the window colour, 1 for the text colour
    """
    window, text = palette.color(palette.Window), palette.color(palette.WindowText)
    return '#' + ''.join('{:02x}'.format(round(w + (t - w) * amount))
                         for w, t in zip(window.getRgb()[:3], text.getRgb()[:3]))


def switch_style(palette):
    """
    The style sheet for the widget that has the buttons (QToolButton) of a switch.
    """
    return STYLE.format(border=_blend(palette, .35), hover=_blend(palette, .12))
