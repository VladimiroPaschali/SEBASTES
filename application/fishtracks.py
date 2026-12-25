'''
fishtracks is the model of the fish tracks: boxes drawn on the left image that follow each fish through the video.
A track has keyframes; between two the box moves in a straight line. Every change is one undo step, written to the data
database at once. A track and the measurements of the same fish share the name (obs_id). No widgets here.
'''

import json
import math
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from dbConnection import execute
import targetlinks

KEY, BETWEEN, HELD = 'key', 'between', 'held'
MIN_SIDE = 4
MAX_UNDO = 300

#  as in the web app fish-track-gt, so that the scripts that read its files can read these
FISH_HEADER = ['video', 'fish_id', 'species', 'species_uncertain', 'first_frame', 'last_frame', 'first_s', 'last_s',
               'duration_s', 'n_keyframes', 'closed', 'pipeline_overlay_seen', 'annotator', 'notes', 'obs_id']
KEYFRAME_HEADER = ['video', 'fish_id', 'species', 'frame', 'timestamp_s', 'x1', 'y1', 'x2', 'y2']

TABLES = [
    '''CREATE TABLE IF NOT EXISTS TRACKS (PROJECT TEXT, DEPLOYMENT_ID TEXT, TRACK_ID INTEGER, FISH_NAME TEXT,
        SPECIES_GROUP TEXT, SPECIES_UNCERTAIN INTEGER, CLOSED INTEGER, COMMENT TEXT, ANNOTATOR TEXT, TIME_STAMP TEXT,
        OVERLAY_SEEN INTEGER, PRIMARY KEY (DEPLOYMENT_ID, TRACK_ID))''',
    '''CREATE TABLE IF NOT EXISTS TRACK_KEYFRAMES (PROJECT TEXT, DEPLOYMENT_ID TEXT, TRACK_ID INTEGER,
        FRAME_NUMBER INTEGER, X1 REAL, Y1 REAL, X2 REAL, Y2 REAL,
        PRIMARY KEY (DEPLOYMENT_ID, TRACK_ID, FRAME_NUMBER))''']


@dataclass
class Track:
    id: int
    name: str
    species: str = ''       # '' = not identified
    uncertain: bool = False
    closed: bool = False    # the fish has left: it is not there after its last keyframe
    comment: str = ''
    annotator: str = ''
    timeStamp: str = ''
    overlaySeen: bool = False
    keyframes: dict = field(default_factory=dict)   # {frame: (x1, y1, x2, y2)}, in frame order

    @property
    def first(self):
        return next(iter(self.keyframes))

    @property
    def last(self):
        return next(reversed(self.keyframes))

    def boxAt(self, frame):
        '''
        boxAt returns (box, kind) of the fish at a frame, (None, None) when it is not there.
        '''
        if frame in self.keyframes:
            return self.keyframes[frame], KEY
        if frame < self.first or (self.closed and frame > self.last):
            return None, None
        if frame > self.last:
            return self.keyframes[self.last], HELD
        start = max(key for key in self.keyframes if key < frame)
        end = min(key for key in self.keyframes if key > frame)
        part = (frame - start) / (end - start)
        box = tuple(a + (b - a) * part for a, b in zip(self.keyframes[start], self.keyframes[end]))
        return box, BETWEEN

    def nearestBox(self, frame):
        '''
        nearestBox is the box at the frame, or that of the nearest end when the fish is not there.
        '''
        box = self.boxAt(frame)[0]
        if box:
            return box
        return self.keyframes[self.first if frame < self.first else self.last]


def copyTrack(track):
    '''
    copyTrack returns an independent copy with the keyframes in frame order (None stays None).
    '''
    return track and replace(track, keyframes=dict(sorted(track.keyframes.items())))


def seconds(frames, fps):
    return round(frames / fps, 3) if fps else ''


def safeCell(text):
    '''Keeps spreadsheets from reading a comment as a formula.'''
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text


class TrackStore:

    def __init__(self, db, project, deployment, size, fps=None):
        '''
        size is the (width, height) of the left image, fps is None for still images.
        '''
        self.db = db
        self.project = project
        self.deployment = deployment
        self.size = size
        self.fps = fps
        self.tracks = {}
        self.stored = False     # the tables exist
        #  a step is (text, {id: (track before, track after)}, kept, own), see change() and replay()
        self.undoSteps = []
        self.redoSteps = []

    def load(self):
        '''
        load reads the tracks of the deployment. It never creates the tables. The undo steps are kept: call it again
        when a track has been renamed from outside (targetlinks.rename).
        '''
        self.tracks = {}
        self.stored = targetlinks.has_tracks(self.db)
        if not self.stored:
            return
        query = execute(self.db, '''SELECT track_id, fish_name, species_group, species_uncertain, closed, comment,
            annotator, time_stamp, overlay_seen FROM tracks WHERE deployment_id=? ORDER BY track_id''', (self.deployment,))
        while query.next():
            number, name, species, uncertain, closed, comment, annotator, timeStamp, seen = [query.value(i) for i in range(9)]
            self.tracks[number] = Track(number, name, species or '', bool(uncertain), bool(closed), comment or '',
                                        annotator or '', timeStamp or '', bool(seen))
        query = execute(self.db, '''SELECT track_id, frame_number, x1, y1, x2, y2 FROM track_keyframes
            WHERE deployment_id=? ORDER BY track_id, frame_number''', (self.deployment,))
        while query.next():
            self.tracks[query.value(0)].keyframes[query.value(1)] = tuple(float(query.value(i)) for i in range(2, 6))

    def reloadNames(self):
        '''
        reloadNames reads the names again, without the keyframes, and says whether one has changed.
        '''
        if not self.tracks:
            return False
        query = execute(self.db, 'SELECT track_id, fish_name FROM tracks WHERE deployment_id=?', (self.deployment,))
        changed = False
        while query.next():
            track = self.tracks.get(query.value(0))
            if track and track.name != query.value(1):
                track.name = query.value(1)
                changed = True
        return changed

    #  queries

    def visible(self, frame):
        '''
        visible returns (track, box, kind) of the fish in a frame, in id order.
        '''
        result = []
        for number in sorted(self.tracks):
            box, kind = self.tracks[number].boxAt(frame)
            if box:
                result.append((self.tracks[number], box, kind))
        return result

    def at(self, frame, x, y):
        '''
        at returns the track with the smallest box that contains the point, or None.
        '''
        found = [((x2 - x1) * (y2 - y1), track.id, track) for track, (x1, y1, x2, y2), kind in self.visible(frame)
                 if x1 <= x <= x2 and y1 <= y <= y2]
        return min(found)[2] if found else None

    def measuredName(self, frame, box):
        '''
        measuredName returns the obs_id of a fish measured in this frame inside the box that no track has yet.
        '''
        x1, y1, x2, y2 = box
        taken = {track.name for track in self.tracks.values()}
        query = execute(self.db, '''SELECT name, lx1, ly1, lx2, ly2 FROM lines
            WHERE deployment_id=? AND frame_number=? AND trim(name)<>\'\'''', (self.deployment, frame))
        found = []
        while query.next():
            name = query.value(0)
            x, y = (query.value(1) + query.value(3)) / 2, (query.value(2) + query.value(4)) / 2
            if name not in taken and x1 <= x <= x2 and y1 <= y <= y2:
                found.append(((x - (x1 + x2) / 2) ** 2 + (y - (y1 + y2) / 2) ** 2, name))
        return min(found)[1] if found else None

    def measuredSpecies(self, name):
        '''
        measuredSpecies returns the species of the measurements called name, '' when they have none.
        '''
        query = execute(self.db, '''SELECT t.species_group FROM lines l
            JOIN targets t USING (deployment_id, frame_number, target_number)
            WHERE l.deployment_id=? AND l.name=?
            AND t.species_group NOT IN (\'\', \'SceneMeasurement\', \'SceneRange\')
            ORDER BY l.frame_number, l.target_number''', (self.deployment, name))
        return query.value(0) if query.next() else ''

    def nameFor(self, frame, target, label):
        '''
        nameFor returns the name of the track that has the middle of this line of the left image in its box, or
        None, also when another target of the frame has that name already.
        '''
        query = execute(self.db, '''SELECT lx1, ly1, lx2, ly2 FROM lines
            WHERE deployment_id=? AND frame_number=? AND target_number=? AND line_label=?''',
            (self.deployment, frame, target, label))
        if not query.next():
            return None
        x1, y1, x2, y2 = (float(query.value(i)) for i in range(4))
        track = self.at(frame, (x1 + x2) / 2, (y1 + y2) / 2)
        if track is None or any(where == frame and other != target
                                for _, where, other, _ in self.observations(track.name)):
            return None
        return track.name

    def freeName(self, species):
        return targetlinks.free_name(self.db, self.deployment, species)

    def csvTables(self):
        '''
        csvTables returns the tables [(name, header, rows)] to write as CSV files, [] if there have never been tracks.
        The names of the species have underscores, as in the files of fish-track-gt.
        '''
        if not self.stored:
            return []
        fish, keyframes = [], []
        for number in sorted(self.tracks):
            track = self.tracks[number]
            species = (track.species or 'unidentified fish').replace(' ', '_')
            first, last = track.first, track.last
            fish.append([self.deployment, number, species, int(track.uncertain), first, last, seconds(first, self.fps),
                         seconds(last, self.fps), seconds(last - first + 1, self.fps), len(track.keyframes),
                         int(track.closed), int(track.overlaySeen), track.annotator, safeCell(track.comment), track.name])
            for frame, box in track.keyframes.items():
                keyframes.append([self.deployment, number, species, frame, seconds(frame, self.fps), *box])
        return [('fish', FISH_HEADER, fish), ('keyframes', KEYFRAME_HEADER, keyframes)]

    #  edits: each one is an undo step. The track passed in is updated in place.

    def add(self, frame, box, species='', name=None, annotator=''):
        box = self.repairBox(box)
        self.refuseTakenName(name)
        number = max(self.tracks, default=0) + 1
        if not name:
            name = self.measuredName(frame, box)
            if name:
                species = species or self.measuredSpecies(name)
            else:
                name = self.freeName(species)
        timeStamp = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        track = Track(number, name, species, annotator=annotator, timeStamp=timeStamp, keyframes={frame: box})
        self.change(f'Fish added: {name}', {number: track})
        return self.tracks[number]

    def setBox(self, track, frame, box):
        self.setKeyframe(f'Box changed: {track.name}', track, frame, box)

    def moveTo(self, track, frame, x, y):
        '''
        moveTo says "the fish is here": its box is moved so that its centre is x, y, as far as the image allows.
        '''
        x1, y1, x2, y2 = self.tracks[track.id].nearestBox(frame)
        width, height = x2 - x1, y2 - y1
        left = min(max(x - width / 2, 0), self.size[0] - width)
        top = min(max(y - height / 2, 0), self.size[1] - height)
        self.setKeyframe(f'Fish moved: {track.name}', track, frame, (left, top, left + width, top + height))

    def setKeyframe(self, text, track, frame, box):
        new = copyTrack(self.tracks[track.id])
        self.refuseAfterExit(new, frame)
        new.keyframes[frame] = self.repairBox(box)
        self.change(text, {new.id: new})

    def close(self, track, frame):
        '''
        close says that the fish leaves at this frame.
        '''
        new = copyTrack(self.tracks[track.id])
        if frame < new.first:
            raise ValueError(f'{new.name} comes in at frame {new.first}')
        self.refuseAfterExit(new, frame)
        box = self.repairBox(new.boxAt(frame)[0])
        new.keyframes = {key: value for key, value in new.keyframes.items() if key < frame}
        new.keyframes[frame] = box
        new.closed = True
        self.change(f'Fish left: {new.name}', {new.id: new})

    def reopen(self, track):
        self.change(f'Fish reopened: {track.name}', {track.id: replace(copyTrack(self.tracks[track.id]), closed=False)})

    def deleteKeyframe(self, track, frame):
        new = copyTrack(self.tracks[track.id])
        if frame not in new.keyframes:
            raise ValueError(f'{new.name} has no keyframe at this frame')
        if len(new.keyframes) == 1:
            self.delete(new)
            return
        del new.keyframes[frame]
        self.change(f'Keyframe deleted: {new.name}', {new.id: new})

    def delete(self, track):
        self.change(f'Fish deleted: {track.name}', {track.id: None})

    def setSpecies(self, track, species):
        '''
        setSpecies also renames the fish if its name was given automatically and no measurement uses it.
        '''
        new = copyTrack(self.tracks[track.id])
        if species == new.species:
            return
        automatic = re.fullmatch(re.escape(new.species or 'Fish') + r' \d+', new.name)
        if automatic and not self.measurements(new.name):
            new.name = self.freeName(species)
        new.species = species
        self.change(f'Species changed: {new.name}', {new.id: new})

    def setComment(self, track, text):
        self.change(f'Comment changed: {track.name}', {track.id: replace(copyTrack(self.tracks[track.id]), comment=text)})

    def setUncertain(self, track, on):
        self.change(f'Species certainty changed: {track.name}',
                    {track.id: replace(copyTrack(self.tracks[track.id]), uncertain=bool(on))})

    def rename(self, track, name):
        '''
        rename changes the obs_id of the fish, in its measurements too.
        '''
        old = self.tracks[track.id].name
        name = name.strip()
        if name == old:
            return
        if not name:
            raise ValueError('A fish needs a name')
        self.refuseTakenName(name)
        self.change(f'Fish renamed: {old} to {name}', {track.id: replace(copyTrack(self.tracks[track.id]), name=name)},
                    self.renaming(old, name), self.observations(name))

    def measurements(self, name):
        '''
        measurements returns (table, column, rowid, observation) of the lines and targets that have this name. The rowid
        holds only for now (undoing marks deletes and inserts rows), the observation is what a step can remember.
        '''
        result = []
        for table, column, label in [('lines', 'name', 'line_label'), ('targets', 'fish_name', "''")]:
            query = execute(self.db, f'''SELECT rowid, frame_number, target_number, {label} FROM {table}
                WHERE deployment_id=? AND {column}=?''', (self.deployment, name))
            while query.next():
                result.append((table, column, query.value(0), (table, *(query.value(i) for i in (1, 2, 3)))))
        return result

    def renaming(self, old, new, kept=()):
        '''
        renaming lists the changes of name that save() has to make: all the measurements called old, but the kept ones.
        '''
        return [(table, column, row, old, new) for table, column, row, seen in self.measurements(old) if seen not in kept]

    def observations(self, name):
        return {seen for *_, seen in self.measurements(name)}

    def importFile(self, path, frameCount, species, annotator='', confirm=None):
        '''
        importFile adds the fish of a <site>.json of fish-track-gt and returns how many. species is the list of the
        species names of the deployment. A fish with the keyframes of a track that is here is skipped.
        Before adding, confirm(video named in the file, fish in it, fish skipped) may say no: then it returns None.
        '''
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            size = tuple(data['frame_size'])
            frames = data['n_frames']
            fish = [(raw['id'], raw['species'], bool(raw['species_uncertain']), bool(raw['closed']),
                     str(raw['notes'] or ''), str(raw['created_by'] or ''), str(raw['created'] or ''),
                     bool(raw['pipeline_overlay_seen']),
                     {int(key['frame']): [float(value) for value in key['box']] for key in raw['keyframes']})
                    for raw in data['fish']]
            ids = [raw['id'] for raw in data['fish']]
            if (len(set(ids)) < len(ids) or any(type(i) is not int or not 1 <= i <= 1000000 for i in ids)
                    or not all(isinstance(raw['species'], str) for raw in data['fish'])
                    or any(len(box) != 4 or not all(map(math.isfinite, box)) for one in fish for box in one[-1].values())):
                raise ValueError
        except (ValueError, KeyError, TypeError, OverflowError):
            raise ValueError('This is not a file of fish-track-gt') from None
        if size != tuple(self.size):
            raise ValueError(f'The file is for another frame size: {"x".join(map(str, size))} instead of '
                             f'{self.size[0]}x{self.size[1]}')
        if frames != frameCount:
            raise ValueError(f'The file is for another video: {frames} frames instead of {frameCount}')
        known = {name.lower().replace('_', ' '): name for name in species}
        known['unidentified fish'] = ''
        offset = max(self.tracks, default=0)
        used = targetlinks.used_names(self.db, self.deployment)
        new, here = {}, 0
        existing = [track.keyframes for track in self.tracks.values()]
        for number, kind, uncertain, closed, notes, author, created, seen, boxes in sorted(fish, key=lambda one: one[0]):
            keyframes = {frame: self.repairBox(box) for frame, box in sorted(boxes.items()) if 0 <= frame < frameCount}
            if not keyframes:
                continue
            if keyframes in existing:
                here += 1
                continue
            kind = known.get(kind.lower().replace('_', ' '), kind)
            name = targetlinks.free_name(self.db, self.deployment, kind, used)
            new[offset + number] = Track(offset + number, name, kind, uncertain, closed, notes, author or annotator,
                                         created, seen, keyframes)
        if new and confirm and not confirm(str(data.get('video') or ''), len(new) + here, here):
            return None
        self.change(f'Imported {len(new)} fish', new)
        return len(new)

    def undo(self):
        '''
        undo takes back the last change and returns its text, None when there is nothing.
        '''
        return self.replay(self.undoSteps, self.redoSteps, 0)

    def redo(self):
        return self.replay(self.redoSteps, self.undoSteps, 1)

    #  inside

    def repairBox(self, box):
        '''
        repairBox returns the box ordered, inside the image, at least MIN_SIDE px a side, with one decimal.
        '''
        sides = []
        for a, b, limit in [(box[0], box[2], self.size[0]), (box[1], box[3], self.size[1])]:
            low, high = sorted(round(min(max(float(value), 0.0), float(limit)), 1) for value in (a, b))
            if round(high - low, 1) < MIN_SIDE:
                low = round(min(max((low + high - MIN_SIDE) / 2, 0.0), float(limit - MIN_SIDE)), 1)
                high = round(low + MIN_SIDE, 1)
            sides.append((low, high))
        (x1, x2), (y1, y2) = sides
        return x1, y1, x2, y2

    def refuseTakenName(self, name):
        if any(other.name == name for other in self.tracks.values()):
            raise ValueError(f'Another fish is already called {name}')

    def refuseAfterExit(self, track, frame):
        if track.closed and frame > track.last:
            raise ValueError(f'{track.name} left at frame {track.last}')

    def change(self, text, new, renamed=(), kept=frozenset()):
        '''
        change makes an undo step of the tracks in new ({id: Track, or None to delete it}). renamed: see renaming().
        kept are the observations that had the new name before: undo leaves them as they are.
        own are, for each track that goes, the observations that have its name: they are still its own if it comes back.
        '''
        new = {number: track for number, track in new.items() if track != self.tracks.get(number)}
        if not new:
            return
        step = (text, {number: (copyTrack(self.tracks.get(number)), copyTrack(track)) for number, track in new.items()},
                kept, {number: self.observations(self.tracks[number].name) for number, track in new.items() if not track})
        self.save(new, renamed)
        self.undoSteps = self.undoSteps[1 - MAX_UNDO:] + [step]
        self.redoSteps = []

    def replay(self, source, destination, side):
        '''
        replay moves a step from one list to the other, going to its state before (side 0) or after (side 1).
        A track that exists keeps its name unless the step changed it: then the measurements the fish has now follow,
        unless another fish has got that name in the meantime (or the fish has been renamed from outside). A track that
        comes back takes a free name if another fish has got its own.
        '''
        if not source:
            return None
        text, changes, kept, own = source[-1]
        changes = dict(changes)
        new, renamed, keptBack, ownBack = {}, [], kept, dict(own)
        used = None
        for number, states in list(changes.items()):
            track, target = self.tracks.get(number), states[side]
            if target is None:
                new[number] = None
                ownBack[number] = self.observations(track.name)
                #  it will come back with the name it has now
                states = list(states)
                states[1 - side] = replace(states[1 - side], name=track.name)
                changes[number] = tuple(states)
            elif states[1 - side] is None:
                new[number] = copyTrack(target)
                holders = self.observations(target.name)
                if (any(other.name == target.name for other in self.tracks.values())
                        or holders and holders.isdisjoint(own[number])):
                    if used is None:
                        used = targetlinks.used_names(self.db, self.deployment)
                        used.update(one[side].name for one in changes.values() if one[side])
                    new[number].name = targetlinks.free_name(self.db, self.deployment, target.species, used)
            else:
                new[number] = replace(copyTrack(target), name=track.name)
                left, goal = states[1 - side].name, target.name
                if (left != goal and track.name == left and all(t.name != goal for t in self.tracks.values())
                        and self.observations(goal) <= own.get(number, set())):
                    new[number].name = goal
                    renamed, keptBack = self.renaming(left, goal, kept), self.observations(goal)
                    ownBack[number] = self.observations(left) & kept
        self.save(new, renamed)
        source.pop()
        destination.append((text, changes, keptBack, ownBack))
        return text

    def save(self, new, renamed):
        '''
        save writes the tracks and the names of the measurements in one transaction, then updates the memory.
        '''
        with targetlinks.transaction(self.db):
            for statement in TABLES:
                execute(self.db, statement)
            for number, track in new.items():
                self.write(number, self.tracks.get(number), track)
            for table, column, row, old, name in renamed:
                execute(self.db, f'UPDATE {table} SET {column}=? WHERE rowid=? AND {column}=?', (name, row, old))
        self.stored = True
        for number, track in new.items():
            if track is None:
                del self.tracks[number]
            elif number in self.tracks:
                #  the same object stays, so that whoever holds it sees the change
                vars(self.tracks[number]).update(vars(copyTrack(track)))
            else:
                self.tracks[number] = copyTrack(track)

    def write(self, number, old, track):
        '''
        write stores the difference between two states of a track: only the rows that change.
        '''
        key = (self.deployment, number)
        if track is None:
            execute(self.db, 'DELETE FROM track_keyframes WHERE deployment_id=? AND track_id=?', key)
            execute(self.db, 'DELETE FROM tracks WHERE deployment_id=? AND track_id=?', key)
            return
        if old is None or replace(old, keyframes={}) != replace(track, keyframes={}):
            execute(self.db, '''INSERT OR REPLACE INTO tracks (project, deployment_id, track_id, fish_name,
                species_group, species_uncertain, closed, comment, annotator, time_stamp, overlay_seen)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (self.project, *key, track.name, track.species, int(track.uncertain), int(track.closed),
                 track.comment, track.annotator, track.timeStamp, int(track.overlaySeen)))
        before = old.keyframes if old else {}
        for frame in before.keys() - track.keyframes.keys():
            execute(self.db, 'DELETE FROM track_keyframes WHERE deployment_id=? AND track_id=? AND frame_number=?',
                    (*key, frame))
        for frame, box in track.keyframes.items():
            if before.get(frame) != box:
                execute(self.db, '''INSERT OR REPLACE INTO track_keyframes
                    (project, deployment_id, track_id, frame_number, x1, y1, x2, y2) VALUES (?,?,?,?,?,?,?,?)''',
                    (self.project, *key, frame, *box))
