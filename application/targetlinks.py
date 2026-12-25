"""Fish identities are chains of (frame number, target number) in one deployment."""
from bisect import bisect_left
from collections import Counter
from contextlib import contextmanager

from dbConnection import execute


FISH = """
WITH RECURSIVE fish(frame, target) AS (
    SELECT frame_number, target_number FROM targets
    WHERE deployment_id=? AND frame_number=? AND target_number=?
    UNION
    SELECT t.target_link_frame, t.target_link FROM fish CROSS JOIN targets t
      ON t.frame_number=fish.frame AND t.target_number=fish.target
    WHERE t.deployment_id=? AND t.target_link_frame IS NOT NULL
    UNION
    SELECT t.frame_number, t.target_number FROM fish CROSS JOIN targets t
      ON t.target_link_frame=fish.frame AND t.target_link=fish.target
    WHERE t.deployment_id=?
) """

# where the ID of a fish is stored
NAME_COLUMNS = (('targets', 'fish_name'), ('lines', 'name'))


def members(db, deployment, observation):
    query = execute(db, FISH + 'SELECT frame, target FROM fish ORDER BY frame, target',
                    (deployment, *observation, deployment, deployment))
    result = []
    while query.next():
        result.append((query.value(0), query.value(1)))
    return result


def fish_name(db, deployment, observation):
    query = execute(db, FISH + """
        SELECT name FROM (
            SELECT fish_name AS name, frame, target, 0 AS sequence FROM targets
            JOIN fish ON (frame_number,target_number)=(frame,target) WHERE deployment_id=?
            UNION ALL
            SELECT name, frame, target, lines.rowid FROM lines
            JOIN fish ON (frame_number,target_number)=(frame,target) WHERE deployment_id=?
        ) WHERE trim(name)<>'' ORDER BY frame, target, sequence LIMIT 1
        """, (deployment, *observation, deployment, deployment, deployment, deployment))
    return query.value(0) if query.next() else ''


def has_identity(db, deployment, observation):
    query = execute(db, """SELECT 1 FROM targets WHERE deployment_id=? AND (
        ((frame_number,target_number)=(?,?) AND (target_link_frame IS NOT NULL OR fish_name IS NOT NULL))
        OR (target_link_frame,target_link)=(?,?)) LIMIT 1""", (deployment, *observation, *observation))
    return query.next()


def has_tracks(db):
    """The table of the fish tracks is only made by the first change in the Fish tracks panel."""
    return execute(db, "SELECT 1 FROM sqlite_master WHERE type='table' AND upper(name)='TRACKS'").next()


def used_names(db, deployment):
    """The names already given to fish: in the measurements, the targets and the tracks."""
    sql = """SELECT name FROM lines WHERE deployment_id=? AND name IS NOT NULL
        UNION SELECT fish_name FROM targets WHERE deployment_id=? AND fish_name IS NOT NULL"""
    values = [deployment, deployment]
    if has_tracks(db):
        sql += ' UNION SELECT fish_name FROM tracks WHERE deployment_id=?'
        values.append(deployment)
    query = execute(db, sql, values)
    names = set()
    while query.next():
        names.add(query.value(0))
    return names


def free_name(db, deployment, species, used=None):
    """The first free "<species> <n>". To name many fish pass the same used set: each new name is added to it."""
    if used is None:
        used = used_names(db, deployment)
    prefix = (species or 'Fish') + ' '
    start = prefix.casefold()
    names = [name.casefold() for name in used]
    numbers = {int(name[len(start):]) for name in names if name.startswith(start) and name[len(start):].isdecimal()}
    number = 1
    while number in numbers:
        number += 1
    used.add(prefix + str(number))
    return prefix + str(number)


def next_name(db, deployment, observation):
    query = execute(db, 'SELECT species_group FROM targets WHERE deployment_id=? AND frame_number=? AND target_number=?',
                    (deployment, *observation))
    return free_name(db, deployment, query.value(0) if query.next() else '')


def names(db, deployment, observation):
    """The IDs a fish has now, to give them back when a link to it is undone."""
    result = []
    for table, column in NAME_COLUMNS:
        query = execute(db, FISH + f"""SELECT rowid, {column} FROM {table} WHERE deployment_id=?
            AND (frame_number,target_number) IN (SELECT frame,target FROM fish)""",
            (deployment, *observation, deployment, deployment, deployment))
        while query.next():
            result.append((table, column, query.value(0), None if query.isNull(1) else query.value(1)))
    return result


def restore_names(db, saved):
    for table, column, rowid, name in saved:
        execute(db, f'UPDATE {table} SET {column}=? WHERE rowid=?', (name, rowid))


def rename(db, deployment, observation, name):
    with transaction(db):
        old_names = set()
        query = execute(db, FISH + """
            SELECT fish_name FROM targets JOIN fish ON (frame_number,target_number)=(frame,target) WHERE deployment_id=?
            UNION SELECT name FROM lines JOIN fish ON (frame_number,target_number)=(frame,target) WHERE deployment_id=?
            """, (deployment, *observation, deployment, deployment, deployment, deployment))
        while query.next():
            old_names.add(query.value(0))
        query.finish()
        for table, column in NAME_COLUMNS:
            execute(db, FISH + f"""
                UPDATE {table} SET {column}=? WHERE deployment_id=?
                AND (frame_number,target_number) IN (SELECT frame,target FROM fish)
                AND {column} IS NOT ?
                """, (deployment, *observation, deployment, deployment, name, deployment, name))
        if name and has_tracks(db):
            rename_tracks(db, deployment, old_names - {name, '', None}, name)


def rename_tracks(db, deployment, old_names, name):
    """A track follows its fish when no measurement keeps the old name. Two tracks never get the same name."""
    for old in sorted(old_names):
        execute(db, """UPDATE tracks SET fish_name=? WHERE deployment_id=? AND fish_name=?
            AND NOT EXISTS (SELECT 1 FROM lines WHERE deployment_id=? AND name=?)
            AND NOT EXISTS (SELECT 1 FROM targets WHERE deployment_id=? AND fish_name=?)
            AND NOT EXISTS (SELECT 1 FROM tracks WHERE deployment_id=? AND fish_name=?)""",
            (name, deployment, old, deployment, old, deployment, old, deployment, name))


def rename_target(db, deployment, observation, name, replaced=None):
    """
    Rename the measurements of a fish that is not linked; its track follows. replaced is the ID of a measurement made
    again: the old line has left the data already.
    """
    target = (deployment, *observation)
    with transaction(db):
        old_names = {replaced}
        query = execute(db, 'SELECT name FROM lines WHERE deployment_id=? AND frame_number=? AND target_number=?', target)
        while query.next():
            old_names.add(query.value(0))
        query.finish()
        execute(db, 'UPDATE lines SET name=? WHERE deployment_id=? AND frame_number=? AND target_number=?', (name, *target))
        if name and has_tracks(db):
            rename_tracks(db, deployment, old_names - {name, '', None}, name)


@contextmanager
def transaction(db):
    execute(db, 'SAVEPOINT edit_fish_links')
    try:
        yield
        execute(db, 'RELEASE edit_fish_links')
    except Exception:
        execute(db, 'ROLLBACK TO edit_fish_links')
        try:
            execute(db, 'RELEASE edit_fish_links')
        except Exception:
            # the commit fails while another program reads: nothing may stay open
            execute(db, 'ROLLBACK')
        raise


def set_parent(db, deployment, child, parent):
    execute(db, """UPDATE targets SET target_link_frame=?, target_link=?
        WHERE deployment_id=? AND frame_number=? AND target_number=?""",
        (*parent, deployment, *child))


def link(db, deployment, source, destination):
    """Merge both fish in chronological order, including an observation inserted in a gap."""
    with transaction(db):
        first = members(db, deployment, source)
        second = members(db, deployment, destination)
        if not first or not second:
            raise ValueError('Select a fish that exists in this deployment.')
        if source[0] == destination[0]:
            raise ValueError('Choose the same fish in a different frame.')
        if destination in first:
            return fish_name(db, deployment, source)
        chain = sorted(first + second)
        if len({frame for frame, target in chain}) != len(chain):
            raise ValueError('These fish already have different targets in the same frame.')
        name = fish_name(db, deployment, source) or fish_name(db, deployment, destination) or next_name(db, deployment, source)
        for parent, child in zip(chain, chain[1:]):
            set_parent(db, deployment, child, parent)
        rename(db, deployment, source, name)
        return name


def delete_target(connection, deployment, observation):
    """Keep the remaining observations connected when their middle target is deleted."""
    db = connection.db
    with transaction(db):
        query = execute(db, """SELECT target_link_frame,target_link FROM targets
            WHERE deployment_id=? AND frame_number=? AND target_number=?""", (deployment, *observation))
        if not query.next():
            return
        parent = (None, None) if query.isNull(0) else (query.value(0), query.value(1))
        query.finish()
        execute(db, """UPDATE targets SET target_link_frame=?, target_link=?
            WHERE deployment_id=? AND target_link_frame=? AND target_link=?""",
            (*parent, deployment, *observation))
        execute(db, 'DELETE FROM targets WHERE deployment_id=? AND frame_number=? AND target_number=?',
                (deployment, *observation))


def migrate(db, deployment, frames):
    """Legacy target_link referred to a target in the previous available image."""
    with transaction(db):
        fields = execute(db, 'PRAGMA table_info(targets)')
        columns = set()
        while fields.next():
            columns.add(fields.value(1).lower())
        legacyLinks = 'target_link_frame' not in columns
        if legacyLinks:
            execute(db, 'ALTER TABLE targets ADD COLUMN target_link_frame INTEGER')
        if 'fish_name' not in columns:
            execute(db, 'ALTER TABLE targets ADD COLUMN fish_name TEXT')
        execute(db, 'CREATE INDEX IF NOT EXISTS target_observation ON targets(deployment_id,frame_number,target_number)')
        execute(db, 'CREATE INDEX IF NOT EXISTS target_predecessor ON targets(deployment_id,target_link_frame,target_link)')
        if not legacyLinks:
            # converted when the column was added: a link without a frame is not an old one any more
            return
        pending = execute(db, """SELECT frame_number,target_number,target_link FROM targets
            WHERE deployment_id=? AND target_link IS NOT NULL AND target_link_frame IS NULL""", (deployment,))
        legacy = []
        while pending.next():
            legacy.append(tuple(pending.value(i) for i in range(3)))
        claims = Counter((frame, parent) for frame, target, parent in legacy)
        resolved = set()
        for frame, target, parent in legacy:
            index = bisect_left(frames, frame)
            if 0 < index < len(frames) and frames[index] == frame:
                previous = (frames[index - 1], parent)
                exists = execute(db, 'SELECT 1 FROM targets WHERE deployment_id=? AND frame_number=? AND target_number=?',
                                 (deployment, *previous)).next()
                # two fish of one frame cannot both be that earlier fish
                if exists and claims[frame, parent] == 1:
                    set_parent(db, deployment, (frame, target), previous)
                    resolved.add((frame, target))
        while resolved:
            observation = resolved.pop()
            name = fish_name(db, deployment, observation)
            rename(db, deployment, observation, name or next_name(db, deployment, observation))
            resolved.difference_update(members(db, deployment, observation))
