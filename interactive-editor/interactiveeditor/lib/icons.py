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
The editor's icons that OpenLP's :class:`~openlp.core.ui.icons.UiIcons` does not have.
"""
import qtawesome as qta

from openlp.core.ui.icons import UiIcons

ICONS = {
    'background': 'mdi.image',
    'formatting_tags': 'mdi.tag-multiple-outline',
    'insert_section': 'mdi.playlist-plus',
    'interactive_edit': 'mdi.monitor-edit',
    'optional_split': 'mdi.dots-horizontal',
    'split_slide': 'mdi.format-page-break',
    'text_larger': 'mdi.format-font-size-increase',
    'text_smaller': 'mdi.format-font-size-decrease',
    'video': 'mdi.movie-outline',
}


def editor_icon(name, **options):
    """
    One of the editor's icons, from the qtawesome fonts bundled with OpenLP.

    :param options: Options of ``qtawesome.icon``, such as ``color``
    """
    # First, as it sets qtawesome's default colour from OpenLP's light or dark palette
    UiIcons()
    return qta.icon(ICONS[name], **options)
