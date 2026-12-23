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
Tests for the plugin: which tweaks it applies, choosing them, and what each one does.
"""
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PyQt5 import QtWidgets

from openlp.core.lib.plugin import PluginStatus
from openlp.core.lib.serviceitem import ItemCapabilities
from openlp.core.ui import DisplayControllerType, HideMode
from openlp.core.ui.media import MediaType
from openlp.core.ui.media.vlcplayerpl import VlcPlayerPL
from tweaks import tweaksplugin
from tweaks.lib.hiddenvideo import HiddenVideo
from tweaks.lib.themevideo import ThemeVideo
from tweaks.lib.tweak import Tweak
from tweaks.tweaksplugin import TweaksPlugin, is_supported

SETTING = ThemeVideo.setting()


@pytest.fixture
def player(settings, state, registry, monkeypatch):
    """The media player for videos, with a load() that always works."""
    monkeypatch.setattr(tweaksplugin, 'get_version', lambda: {'version': '3.1.7'})
    monkeypatch.setattr(VlcPlayerPL, 'load', lambda self, controller, output_display, file: file != 'broken.mp4')
    player = VlcPlayerPL(None)
    registry.register('media_controller', MediaController(player))
    return player


def options_after_load(player, file='video.mp4', is_background=True, is_theme_background=True,
                       media_type=MediaType.Video):
    """The options a video gets when OpenLP loads it"""
    media_info = SimpleNamespace(is_background=is_background, is_theme_background=is_theme_background,
                                 media_type=media_type)
    controller = SimpleNamespace(media_info=media_info, vlc_media=MagicMock())
    assert player.load(controller, None, file) is (file != 'broken.mp4')
    return [call.args[0] for call in controller.vlc_media.item_at_index.return_value.add_option.call_args_list]


@pytest.mark.parametrize('version, supported', [
    ('3.1.7', True), ('3.1.8.dev2', True), ('3.1.6', False), ('3.2.0', False), ('4.0.0', False), (None, False)])
def test_supported_versions(version, supported):
    assert is_supported(version) is supported


def test_other_versions_disable_the_plugin(player, monkeypatch):
    monkeypatch.setattr(tweaksplugin, 'get_version', lambda: {'version': '3.2.0'})
    assert TweaksPlugin().status == PluginStatus.Disabled


def test_theme_video_repeats(player):
    TweaksPlugin().initialise()
    assert options_after_load(player) == [':input-repeat=65535']


@pytest.mark.parametrize('video', [
    {'is_background': False, 'is_theme_background': False},   # Of the Media plugin
    {'is_background': False},                                 # The same, previewed while the theme has a video
    {'media_type': MediaType.Audio},                          # The audio of a song, which replaces the theme's video
    {'file': 'broken.mp4'},
])
def test_others_do_not_repeat(player, video):
    TweaksPlugin().initialise()
    assert options_after_load(player, **video) == []


def test_choice_is_kept(player, settings):
    settings.setValue(SETTING, False)
    TweaksPlugin().initialise()
    assert options_after_load(player) == []


def test_switching_the_plugin_off_and_on(player):
    plugin = TweaksPlugin()
    plugin.initialise()
    plugin.toggle_status(PluginStatus.Inactive)
    assert options_after_load(player) == []
    assert 'load' not in vars(player)
    plugin.toggle_status(PluginStatus.Active)
    assert options_after_load(player) == [':input-repeat=65535']


def test_choosing_in_the_settings(player, settings, registry, qtbot):
    form = QtWidgets.QWidget()
    qtbot.addWidget(form)
    form.register_post_process = lambda function: registry.execute(function)
    registry.register('settings_form', form)
    plugin = TweaksPlugin()
    plugin.create_settings_tab(form)
    plugin.initialise()
    check_box = plugin.settings_tab.check_boxes[ThemeVideo.key]
    assert check_box.isChecked()
    check_box.setChecked(False)
    plugin.settings_tab.cancel()
    assert check_box.isChecked()
    for is_on, options in ((False, []), (True, [':input-repeat=65535'])):
        check_box.setChecked(is_on)
        plugin.settings_tab.save()
        assert settings.value(SETTING) is is_on
        assert options_after_load(player) == options


def test_failing_tweak_does_not_stop_the_others(player):
    class Failing(Tweak):
        key = 'theme video'

        def apply(self):
            raise AttributeError
    plugin = TweaksPlugin()
    failing = Failing()
    plugin.tweaks.insert(0, failing)
    plugin.initialise()
    assert not failing.is_applied
    assert options_after_load(player) == [':input-repeat=65535']


def test_tweaks_are_described(player):
    keys = [tweak.key for tweak in tweaksplugin.TWEAKS]
    assert len(set(keys)) == len(keys) and 'status' not in keys
    readme = (Path(__file__).parents[1] / 'README.md').read_text(encoding='utf-8')
    sections = [heading.lower().replace(' ', '-') for heading in re.findall('^### (.*)$', readme, re.MULTILINE)]
    for tweak in TweaksPlugin().tweaks:
        assert tweak.title() and tweak.description()
        assert tweak.readme_section in sections


class MediaController:
    """OpenLP's, as far as the tweak uses it"""
    def __init__(self, player):
        self.vlc_playerpl = player
        self.loaded = []
        self.will_autoplay_media = True
        self.current_media_players = {}
        self.calls = []
        self.live_kill_timer = MagicMock(**{'isActive.return_value': False})
        self.live_controller = SimpleNamespace(
            controller_type=DisplayControllerType.Live, current_hide_mode=None, vlc_media=None,
            output_has_changed=MagicMock(), vlc_media_player=MagicMock(**{'is_playing.return_value': True}))

    def media_blank(self, message):
        self.calls.append('blank')

    def media_unblank(self, message):
        self.calls.append('unblank')

    def _media_set_visibility(self, controller, is_visible):
        self.calls.append(is_visible)

    def decide_autoplay(self, service_item, controller):
        pass

    def load_video(self, source, service_item, is_theme_background=False):
        self.loaded.append(service_item.video_file_name)
        if source == DisplayControllerType.Live:
            self.current_media_players[source] = self.vlc_playerpl
            self.live_controller.vlc_media = object()
            self.live_controller.media_info = SimpleNamespace(
                file_info=[service_item.video_file_name], is_background=is_theme_background, length=4000,
                is_theme_background=is_theme_background, media_type=MediaType.Video, is_playing=True)
        return True


@pytest.fixture
def media(player, registry):
    return registry.get('media_controller')


def song(video, *capabilities):
    capabilities += (ItemCapabilities.HasBackgroundVideo,)
    return SimpleNamespace(video_file_name=video, media_length=0, is_capable=lambda name: name in capabilities)


@pytest.fixture
def video(tmp_path):
    for name, content in (('one/a.mp4', 'video'), ('two/a.mp4', 'video'), ('three/a.mp4', 'longer video'),
                          ('one/b.mp4', 'video')):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(content)
    return tmp_path


def show(media, item, source=DisplayControllerType.Live, is_theme_background=True):
    """
    :return: Whether OpenLP loads a video for it.
    """
    before = len(media.loaded)
    assert media.load_video(source, item, is_theme_background)
    return len(media.loaded) > before


@pytest.mark.parametrize('next_video, is_loaded', [
    ('one/a.mp4', False), ('two/a.mp4', False), ('three/a.mp4', True), ('one/b.mp4', True), ('gone/a.mp4', True)])
def test_same_video_plays_on(media, video, next_video, is_loaded):
    TweaksPlugin().initialise()
    assert show(media, song(video / 'one/a.mp4'))
    item = song(video / next_video)
    assert show(media, item) is is_loaded
    assert is_loaded or item.media_length == 4000


@pytest.mark.parametrize('change', [
    lambda media: setattr(media.live_controller, 'current_hide_mode', HideMode.Blank),
    lambda media: setattr(media.live_controller.media_info, 'is_playing', False),
    lambda media: setattr(media.live_controller.media_info, 'is_background', False),
    lambda media: setattr(media, 'will_autoplay_media', False),
    lambda media: media.live_kill_timer.isActive.configure_mock(return_value=True),
    lambda media: media.live_controller.vlc_media_player.is_playing.configure_mock(return_value=False),
    lambda media: media.current_media_players.clear(),
])
def test_video_that_is_not_simply_playing_is_loaded(media, video, change):
    TweaksPlugin().initialise()
    show(media, song(video / 'one/a.mp4'))
    change(media)
    assert show(media, song(video / 'one/a.mp4'))


def test_other_items_are_loaded(media, video):
    TweaksPlugin().initialise()
    same = song(video / 'one/a.mp4')
    show(media, same)
    assert show(media, same, source=DisplayControllerType.Preview)
    assert show(media, song(video / 'one/a.mp4', ItemCapabilities.HasBackgroundAudio))
    assert show(media, same, is_theme_background=False)


def test_turning_it_on_loads_the_video_once_more(media, video, settings):
    """The video that is playing then does not repeat by itself"""
    settings.setValue(SETTING, False)
    plugin = TweaksPlugin()
    plugin.initialise()
    item = song(video / 'one/a.mp4')
    show(media, item)
    settings.setValue(SETTING, True)
    plugin.config_update()
    assert show(media, item)
    assert not show(media, item)
    plugin.config_update()
    assert not show(media, item)
    settings.setValue(SETTING, False)
    plugin.config_update()
    assert show(media, item)
    assert 'load_video' not in vars(media) and 'load' not in vars(media.vlc_playerpl)


@pytest.fixture
def hide(media, registry, video):
    """Hides or shows the screen as OpenLP's live controller does, while a theme's video plays."""
    show(media, song(video / 'one/a.mp4'))
    # As OpenLP does
    registry.register_function('songs_blank', media.media_blank)
    registry.register_function('songs_unblank', media.media_unblank)

    def hide(name, mode, is_live=True):
        media.calls.clear()
        if mode is None:
            registry.execute(f'{name}_unblank', ['item', is_live])
        else:
            registry.execute(f'{name}_blank', ['item', is_live, mode])
        return media.calls
    return hide


@pytest.mark.parametrize('name', ['songs', 'custom', 'bibles'])
def test_hidden_video_comes_back(hide, name):
    TweaksPlugin().initialise()
    assert hide(name, HideMode.Blank) == ['blank']
    assert hide(name, HideMode.Theme) == ['blank', True]
    assert hide(name, HideMode.Screen) == ['blank']
    assert hide(name, None) == ['unblank']


@pytest.mark.parametrize('change', [
    lambda media: setattr(media.live_controller.media_info, 'is_theme_background', False),
    lambda media: setattr(media.live_controller.media_info, 'is_background', False),
    lambda media: media.live_kill_timer.isActive.configure_mock(return_value=True),
    lambda media: media.current_media_players.clear(),
])
def test_other_videos_are_left_to_openlp(hide, media, change):
    TweaksPlugin().initialise()
    change(media)
    assert hide('songs', HideMode.Theme) == ['blank']


def test_preview_does_not_show_a_video(hide):
    TweaksPlugin().initialise()
    assert True not in hide('songs', HideMode.Theme, is_live=False)


def test_turning_off_hidden_video(hide, settings):
    plugin = TweaksPlugin()
    plugin.initialise()
    settings.setValue(HiddenVideo.setting(), False)
    plugin.config_update()
    assert hide('songs', HideMode.Theme) == ['blank']
    assert hide('custom', HideMode.Theme) == [] and hide('custom', None) == []
