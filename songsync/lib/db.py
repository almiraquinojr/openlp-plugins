# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008-2024 OpenLP Developers                              #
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
The SongSync plugin's own database (``<data folder>/songsync/songsync.sqlite``).

It links OpenLP's local song ids to the UUIDs shared with the server, without touching the songs database.
"""
from sqlalchemy import Column, inspect, text
from sqlalchemy.orm import Session, declarative_base
from sqlalchemy.types import Boolean, DateTime, Integer, Unicode

from openlp.core.db.helpers import init_db

Base = declarative_base()


class SongLink(Base):
    """
    One song's sync state on this install.

    ``song_id`` is the local song, or None once that song was deleted here: the link then stays as a tombstone so
    the server's copy is not imported again. ``song_created`` is the song's ``create_date``, which tells a song
    apart from a later one that reused its id. ``server_revision`` is the server revision this song was last in
    step with (None: never pushed). ``local_modified`` is the song's ``last_modified`` at that moment, so a
    different value means the song was edited here since. ``title`` is the song's title when last seen, for
    naming a deleted song. ``deleted`` is True once the server has the song as deleted: a tombstone without it
    is a deletion still to be sent.
    """
    __tablename__ = 'song_links'

    id = Column(Integer, primary_key=True)
    song_id = Column(Integer, unique=True, index=True)
    song_created = Column(DateTime)
    uuid = Column(Unicode(36), nullable=False, unique=True, index=True)
    server_revision = Column(Integer)
    local_modified = Column(DateTime)
    title = Column(Unicode(255))
    deleted = Column(Boolean, nullable=False, default=False, server_default=text('0'))


# Columns added after the first release, with the SQL that adds them to an existing database.
ADDED_COLUMNS = {
    'title': 'VARCHAR(255)',
    'deleted': 'BOOLEAN NOT NULL DEFAULT 0',
}


def init_schema(url: str) -> Session:
    """
    Set up the SongSync database connection and schema.

    :param url: The database URL.
    """
    session, metadata = init_db(url, base=Base)
    metadata.create_all(bind=metadata.bind, checkfirst=True)
    existing = {column['name'] for column in inspect(metadata.bind).get_columns(SongLink.__tablename__)}
    with metadata.bind.begin() as connection:
        for name, declaration in ADDED_COLUMNS.items():
            if name not in existing:
                connection.execute(text(f'ALTER TABLE {SongLink.__tablename__} ADD COLUMN {name} {declaration}'))
    return session
