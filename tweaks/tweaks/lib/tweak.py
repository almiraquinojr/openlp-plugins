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
What the tweaks have in common.
"""


class Tweak:
    """
    A small change to OpenLP, which the user can turn on or off while OpenLP runs.

    To add one, make a subclass in a module of its own and add it to ``TWEAKS`` in ``tweaksplugin.py``. The setting and
    the check box follow from that.
    """
    # The name of its setting, 'tweaks/<key>'. Do not change it once released, or the user's choice is lost.
    key = None
    # The part of README.md about it: the heading as GitHub has it in links
    readme_section = None
    is_on_by_default = False

    def __init__(self):
        self.is_applied = False

    @classmethod
    def setting(cls):
        return f'tweaks/{cls.key}'

    def title(self):
        """A few words for the check box."""
        raise NotImplementedError

    def description(self):
        """One short sentence for under the check box. The rest goes in README.md, which is linked there."""
        raise NotImplementedError

    def apply(self):
        """Change OpenLP. Only called when it is not applied yet."""
        raise NotImplementedError

    def remove(self):
        """Change OpenLP back. Only called when it is applied."""
        raise NotImplementedError

    def set_applied(self, is_wanted):
        """
        Apply or remove the tweak, if it is not so already.

        :param bool is_wanted: Whether to have it applied.
        """
        if is_wanted and not self.is_applied:
            self.apply()
        elif self.is_applied and not is_wanted:
            self.remove()
        self.is_applied = is_wanted
