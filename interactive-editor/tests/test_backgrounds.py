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
Tests for the backgrounds of single slides: saving them, finding their slides again, and showing them in OpenLP.
"""
import json
from unittest.mock import MagicMock

import pytest
from PyQt5 import QtGui

from interactiveeditor.lib import slidebackgrounds
from interactiveeditor.lib.backgrounds import CUSTOM, METADATA_KEY, SONGS, BackgroundStore, Part, add_media, \
    background_css, background_image, background_video, media_folder, list_media, match_entries, remove_media, \
    set_slide_backgrounds, split_verse, to_entries
from openlp.core.common.registry import Registry
from openlp.core.lib.serviceitem import ServiceItem

RED, BLUE = 'color:#ff0000', 'color:#0000ff'
SONG = [('v1', 'One'), ('v1', 'Two words here'), ('c1', 'Praise God'), ('c1', 'Praise God'), ('v2', 'Four')]


def _with(parts, *backgrounds):
    return [Part(*part, background) for part, background in zip(parts, backgrounds)]


def _picture(path, color='#00ff00'):
    image = QtGui.QImage(32, 18, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(color))
    assert image.save(str(path))
    return path


@pytest.fixture
def store(data_folder):
    return BackgroundStore()


def test_save_and_load(store):
    """Backgrounds come back on the same slides, also of slides with the same words, and per song"""
    backgrounds = [None, RED, None, BLUE, None]
    store.save(SONGS, 1, 'Song', _with(SONG, *backgrounds))
    store.save(CUSTOM, 1, 'Notices', _with([('', 'Hello')], RED))
    assert store.load(SONGS, 1, 'Song', SONG) == backgrounds
    assert store.load(CUSTOM, 1, 'Notices', [('', 'Hello')]) == [RED]
    assert store.load(SONGS, 2, 'Song', SONG) == [None] * 5
    assert store.count_uses(RED) == 2 and store.count_uses(BLUE) == 1
    store.save(SONGS, 1, 'Song', _with(SONG, *[None] * 5))
    assert store.count_uses(RED) == 1
    assert '1' not in json.loads(store.path.read_text('utf-8'))[SONGS]


def test_number_used_again(store):
    """The database gives a new song the number of a deleted one: it does not get its backgrounds"""
    store.save(SONGS, 1, 'Song', _with(SONG, RED, None, None, None, None))
    assert store.load(SONGS, 1, 'Other', [('v1', 'Something else')]) == [None]
    # A song that was only renamed keeps them
    assert store.load(SONGS, 1, 'Other', SONG)[0] == RED


def test_broken_file(store):
    """A file that cannot be read is put aside, and does not stop anything"""
    store.path.write_text('{"songs": ', 'utf-8')
    assert store.load(SONGS, 1, 'Song', SONG) == [None] * 5
    store.save(SONGS, 1, 'Song', _with(SONG, RED, None, None, None, None))
    assert store.load(SONGS, 1, 'Song', SONG)[0] == RED
    assert store.path.with_suffix('.broken').is_file()


@pytest.mark.parametrize('parts, expected', [
    # Formatting, line breaks and optional splits do not matter
    ([('v1', '{st}One{/st}'), ('v1', 'Two\n[---]\nwords here')], [None, RED]),
    # A slide added before it, and one taken away
    ([('v1', 'New'), ('v1', 'One'), ('v1', 'Two words here')], [None, None, RED]),
    ([('v1', 'Two words here')], [RED]),
    # A small change, and other text in its place
    ([('v1', 'One'), ('v1', 'Two words there')], [None, RED]),
    ([('v1', 'One'), ('v1', 'xyz')], [None, None]),
    # Not in another section
    ([('v2', 'Two words here')], [None]),
])
def test_text_changed_elsewhere(parts, expected):
    entries = to_entries(_with(SONG, None, RED, None, None, None))
    assert match_entries(parts, entries) == expected


def test_split_verse():
    """The parts of a verse are the slides it makes"""
    parts = split_verse('V1', 'One\n[--}{--]\ntwo\n[---]\nthree\n[--}{--]\n')
    assert parts == [('v1', 'One'), ('v1', 'two\n[---]\nthree')]


def test_images(data_folder, tmp_path, qapp):
    """Images are copied, once, under a free name"""
    (tmp_path / 'other').mkdir()
    first = add_media(_picture(tmp_path / 'a.png'), None)
    assert first == 'image:a.png' and background_image(first).parent == media_folder()
    assert add_media(_picture(tmp_path / 'other' / 'same.png'), None) == first
    second = add_media(_picture(tmp_path / 'other' / 'a.png', '#ff0000'), None)
    assert second == 'image:a (2).png' and list_media() == [second, first]
    (tmp_path / 'text.png').write_text('not a picture')
    assert add_media(tmp_path / 'text.png', None) is None and add_media(tmp_path / 'none.png', None) is None
    remove_media(first)
    assert background_image(first) is None and list_media() == [second]


def _stills(source, first, still):
    _picture(first, '#000000')
    _picture(still)
    return True


def test_videos(data_folder, tmp_path, qapp):
    """A video is copied with two stills. Without VLC, or when it cannot be played, it is not added"""
    source = tmp_path / 'Sea.MP4'
    source.write_bytes(b'video')
    assert add_media(source, lambda *paths: False) is None and list_media() == []
    video = add_media(source, _stills)
    assert video == 'video:Sea.MP4' and list_media() == [video]
    assert add_media(source, None) == video
    assert background_video(video) == media_folder() / 'Sea.MP4' and background_video('image:Sea.MP4') is None
    assert background_css(video).endswith("/stills/Sea.MP4.jpg')")
    assert background_css(video, is_first_frame=True).endswith("/stills/Sea.MP4.first.jpg')")
    remove_media(video)
    assert not list(media_folder().rglob('*.*'))
    assert background_video(video) is None and background_css(video) is None


def test_css(data_folder, tmp_path, qapp):
    """What the display page gets. A service file from someone else cannot get to other files, or add its own style"""
    css = background_css(add_media(_picture(tmp_path / "It's (1) a.png"), None))
    assert css.startswith("url('file:///") and css.count("'") == 2 and css.endswith("It%27s%20%281%29%20a.png')")
    assert background_css(RED) == '#ff0000'
    for wrong in (None, '', 'image:../a.png', f'image:{tmp_path}/x.png', 'image:gone.png', 'color:red;}', 'other'):
        assert background_css(wrong) is None


# ---- In OpenLP -------------------------------------------------------------------------------------------------------

@pytest.fixture
def active(settings, state):
    """The plugin active, with a renderer that puts one line on a slide"""
    renderer = MagicMock()
    renderer.format_slide.side_effect = lambda text, item: text.split('\n')
    Registry().register('renderer', renderer)
    plugin = MagicMock()
    Registry().register('interactive_editor_plugin', plugin)
    return plugin


@pytest.fixture
def item(active, monkeypatch):
    monkeypatch.setattr(ServiceItem, '_create_slides', slidebackgrounds._wrap_create_slides(ServiceItem._create_slides))
    plugin = MagicMock()
    plugin.name = 'songs'
    return ServiceItem(plugin)


def _backgrounds(item):
    return [slide.get('metadata', {}).get(METADATA_KEY) for slide in item.slides]


def test_verse_order(item):
    """Slides get the background of their part wherever the verse order has it, also twice in a row"""
    item.add_from_text('Title', 'O1', metadata={'songs_first_slide_type': 1})
    for label, text in (('V1', 'One'), ('V1', '{uc}Two words here{/uc}'), ('C1', 'Praise God'), ('C1', 'Praise God'),
                        ('C1', 'Praise God'), ('C1', 'Praise God'), ('V1', 'One')):
        item.add_from_text(text, label)
    set_slide_backgrounds(item.slides, _with(SONG, None, RED, None, BLUE, None))
    assert _backgrounds(item) == [None, None, RED, None, BLUE, None, BLUE, None]
    assert item.slides[0]['metadata'] == {'songs_first_slide_type': 1}
    set_slide_backgrounds(item.slides, [])
    assert not any(_backgrounds(item)) and 'metadata' not in item.slides[2]


def test_custom_slides(item):
    """Custom slides have no sections: they are taken in order"""
    for text in ('Same', '', 'Same'):
        item.add_from_text(text)
    set_slide_backgrounds(item.slides, _with([('', 'Same'), ('', ''), ('', 'Same')], None, RED, BLUE))
    assert _backgrounds(item) == [None, RED, BLUE]


def test_slide_split_by_the_renderer(item):
    """All slides that a text is split into have its background, and a service file keeps it"""
    item.add_from_text('a\nb', 'V1')
    item.add_from_text('c', 'V2')
    set_slide_backgrounds(item.slides, _with([('v1', 'a\nb'), ('v2', 'c')], RED, None))
    assert [slide.get('background') for slide in item.rendered_slides] == [RED, RED, None]
    saved = json.loads(json.dumps(item.get_service_repr(False)))
    loaded = ServiceItem(None)
    loaded.set_from_service({'serviceitem': saved})
    assert [slide.get('background') for slide in loaded.rendered_slides] == [RED, RED, None]
    # Taken away again
    set_slide_backgrounds(item.slides, [])
    item.render_text_items()
    assert not any('background' in slide for slide in item.rendered_slides)


def test_generated_items_have_saved_backgrounds(active, store):
    """Songs get their backgrounds when OpenLP makes a service item of them, unless the plugin is inactive"""
    store.save(SONGS, 7, 'Song', _with([('v1', 'One')], RED))

    def generate(media_item, service_item, **kwargs):
        service_item.add_from_text('One', 'V1')
        service_item.edit_id = 7
        return True
    wrapped = slidebackgrounds._wrap_generate(generate, SONGS, lambda media_item, item_id: ('Song', [('v1', 'One')]))
    for is_active, expected in ((True, [RED]), (False, [None])):
        active.is_active.return_value = is_active
        service_item = ServiceItem(None)
        assert wrapped(None, service_item, item=None) is True
        assert _backgrounds(service_item) == expected


def test_error_does_not_stop_a_song(active):
    """A song is shown without its backgrounds when they cannot be read"""
    def fail(media_item, item_id):
        raise OSError
    wrapped = slidebackgrounds._wrap_generate(lambda media_item, service_item, **kwargs: True, SONGS, fail)
    assert wrapped(None, ServiceItem(None)) is True


def test_display(active):
    """The page is only changed for slides with a background, and gets no names of our own"""
    display, original = MagicMock(is_display=False, _slide_videos=None), MagicMock()
    load_verses = slidebackgrounds._wrap_load_verses(original)
    plain = [{'verse': 0, 'text': 'a'}]
    load_verses(display, plain, True)
    original.assert_called_once_with(display, plain, True)
    display._run_javascript.assert_not_called()
    load_verses(display, plain + [{'verse': 1, 'text': 'b', 'background': RED}])
    display._run_javascript.assert_called_once_with(slidebackgrounds.PAGE_SCRIPT)
    assert [verse['background'] for verse in original.call_args[0][1]] == [None, '#ff0000']
    active.is_active.return_value = False
    load_verses(display, [{'verse': 1, 'text': 'b', 'background': RED}])
    assert original.call_args[0][1][0]['background'] is None
    display._run_javascript.assert_called_once()


def test_display_with_a_video(active, data_folder, tmp_path, qapp):
    """The audience's display gets the first frame and plays the video. The previews get the other still"""
    (tmp_path / 'a.mp4').write_bytes(b'video')
    video = add_media(tmp_path / 'a.mp4', _stills)
    verses = [{'verse': 0, 'text': 'a'}, {'verse': 1, 'text': 'b', 'background': video}]
    display, preview = MagicMock(is_display=True), MagicMock(is_display=False, _slide_videos=None)
    Registry().register('live_controller', MagicMock(displays=[display]))
    original = MagicMock()
    load_verses = slidebackgrounds._wrap_load_verses(original)
    load_verses(display, verses)
    shown = original.call_args[0][1]
    assert [verse['video'] for verse in shown] == [False, True] and '.first.jpg' in shown[1]['background']
    display._slide_videos.set_paths.assert_called_once_with([None, background_video(video)])
    load_verses(preview, verses)
    shown = original.call_args[0][1]
    assert not shown[1]['video'] and shown[1]['background'].endswith("/a.mp4.jpg')")
    assert preview._slide_videos is None
    # Slides without any stop what plays
    load_verses(display, verses[:1])
    display._slide_videos.set_paths.assert_called_with([])
