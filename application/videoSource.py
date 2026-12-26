'''
videoSource reads frames from a video file with OpenCV so SEBASTES can use one
video per camera in place of a folder of still images. Frames are numbered from 0.

Each video has a thread of its own that reads the file, the reader. The two images of a frame are read at the
same time and, while the user looks at them, the readers go on with the frames of the next steps.
'''

import os
import struct
import threading
from collections import OrderedDict
from datetime import datetime, timedelta
import cv2

#  ImageFileType values that put SEBASTES in video mode
VIDEO_TYPES = ['mp4', 'mov', 'm4v', 'avi', 'mkv', 'mts']

#  forward jumps up to this many frames are decoded in sequence instead of seeking
MAX_GRAB = 60

#  memory for the last decoded frames of each video: 16 frames at 1920x1080
CACHE_BYTES = 100 * 1000 * 1000

#  what decode returns when the user went elsewhere before the frame was reached
GIVEN_UP = object()


class videoSource(object):

    def __init__(self, filename):
        self.filename = filename
        self.cap = cv2.VideoCapture(filename)
        if not self.cap.isOpened():
            raise IOError('Unable to open video file: ' + filename)
        self.frameCount = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.frameBytes = 3 * self.cap.get(cv2.CAP_PROP_FRAME_WIDTH) * self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        self.startTime = getCreationTime(filename)
        #  index of the frame the next read() will return: from here on only the reader uses it and self.cap
        self.nextFrame = 0

        #  what follows is shared with the reader: to be used while holding self.changed, which wakes who waits
        self.changed = threading.Condition()
        #  the last frames read by index, the oldest first
        self.cache = OrderedDict()
        #  the frames to read, in this order, and the one being read
        self.plan = []
        self.reading = None
        #  the frames worth reading and keeping: the one to show and those of the next steps
        self.keep = set()
        #  the frame that is about to be asked for, and the last one that was
        self.requested = None
        self.lastFrame = -1
        #  the frames that could not be read
        self.failed = set()
        self.closing = False
        self.reader = threading.Thread(target=self.readPlan, name='video reader', daemon=True)
        self.reader.start()

    def getFrame(self, frame):
        '''
        getFrame returns the requested frame as a BGR numpy array, or None if it
        can't be read. The array is kept for the next requests: don't change it.
        '''
        with self.changed:
            if frame not in self.cache and frame != self.requested:
                #  after a short step back the next ones are probably steps back too
                shortStepBack = 0 < self.lastFrame - frame < self.cacheLength() / 2
                self.request(frame, range(frame - 1, -1, -1) if shortStepBack else ())
            while frame not in self.cache and frame not in self.failed and not self.closing:
                if frame != self.reading and frame not in self.plan:
                    self.request(frame)
                self.changed.wait()
            self.requested = None
            self.lastFrame = frame
            if frame not in self.cache:
                return None
            self.cache.move_to_end(frame)
            return self.cache[frame]

    def request(self, frame, following=()):
        '''
        request tells the reader which frame is about to be asked for, without waiting for it, and which ones will
        be if the user goes on the same way, the nearest first. They are read while the user looks at this one.
        '''
        with self.changed:
            self.requested = frame
            self.failed.discard(frame)
            self.plan, self.keep = self.makePlan(frame, following)
            self.changed.notify_all()

    def makePlan(self, frame, following):
        '''
        makePlan returns the frames to read, in the order of reading, and all the ones to keep. It is called
        while holding self.changed.
        '''
        #  the frame to show needs its place too
        following = [f for f in following[:self.cacheLength() - 1] if 0 <= f < self.frameCount]
        plan = [] if frame in self.cache else [frame]
        ready = 0
        if following and following[0] < frame:
            #  Going back. A seek decodes from the key frame before the requested one, which takes about 0.2 s, and
            #  the frames after it cost little: they are read in groups, each one forwards from its oldest frame.
            step = frame - following[0]
            if plan:
                #  the group with the frame to show is short, as the user is waiting for it
                ready = min(7, 20 // step)
                plan = following[:ready][::-1] + plan
            while ready < len(following) and following[ready] in self.cache:
                ready += 1
            size, few = (10, 5) if step < 4 else (4, 2) if step < 15 else (2, 1)
            if ready <= few:
                plan += following[ready:ready + size][::-1]
                ready += size
        elif following:
            #  playback needs a reserve; past MAX_GRAB every frame is a seek
            step = following[0] - frame
            ready = 5 if step <= 2 else 3 if step <= MAX_GRAB else 2
            plan += following[:ready]
        keep = set(following[:ready])
        keep.add(frame)
        return [f for f in plan if f not in self.cache and f not in self.failed and f != self.reading], keep

    def readPlan(self):
        '''
        readPlan is what the reader does: it reads the frames of the plan and waits for the next plan.
        '''
        try:
            while True:
                with self.changed:
                    while not self.plan and not self.closing:
                        self.changed.wait()
                    if self.closing:
                        return
                    frame = self.reading = self.plan.pop(0)
                try:
                    image = self.decode(frame)
                except Exception:
                    #  an error of OpenCV, or no memory for the image: this frame is lost, not the next ones
                    image = None
                    self.nextFrame = -1
                with self.changed:
                    self.reading = None
                    if image is GIVEN_UP:
                        if frame in self.keep:
                            #  the user came back in the meantime
                            self.plan.insert(0, frame)
                    elif image is None:
                        self.failed.add(frame)
                    else:
                        self.cache[frame] = image
                        while len(self.cache) > self.cacheLength():
                            #  the oldest frame that is not needed for the next steps
                            self.cache.pop(next((f for f in self.cache if f not in self.keep), next(iter(self.cache))))
                    self.changed.notify_all()
        finally:
            #  nobody may go on waiting for a reader that has stopped
            with self.changed:
                self.closing = True
                self.changed.notify_all()

    def cacheLength(self):
        '''
        cacheLength returns how many frames of this video fit in CACHE_BYTES.
        '''
        return max(1, int(CACHE_BYTES // self.frameBytes)) if self.frameBytes else 1

    def decode(self, frame):
        '''
        decode reads a frame from the file. It returns None if the frame can't be read and GIVEN_UP if nobody
        wants it any more. Only the reader calls it.
        '''
        if self.nextFrame >= 0 and 0 < frame - self.nextFrame <= MAX_GRAB:
            #  short jump forward (playback, stepping by the sample rate)
            while self.nextFrame < frame and self.cap.grab():
                self.nextFrame += 1
                if frame not in self.keep:
                    return GIVEN_UP
        elif frame != self.nextFrame:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
        ok, image = self.cap.read()
        if not ok:
            #  position unknown - seek on the next request
            self.nextFrame = -1
            return None
        self.nextFrame = frame + 1
        return image

    def frameTime(self, frame):
        '''
        frameTime returns the datetime of the given frame, or None if the video
        has no start time.
        '''
        if self.startTime is None or not self.fps:
            return None
        return self.startTime + timedelta(seconds=frame / self.fps)

    def release(self):
        with self.changed:
            self.closing = True
            self.keep = set()
            self.changed.notify_all()
        self.reader.join()
        self.cap.release()
        self.cache.clear()


def getCreationTime(filename):
    '''
    getCreationTime returns the start time stored in the "mvhd" box of an MP4/MOV
    file, or None if there is none. The time is returned as stored: most cameras
    write their own clock time there, not UTC.
    '''
    try:
        with open(filename, 'rb') as f:
            moov = findBox(f, b'moov', 0, os.path.getsize(filename))
            if moov is None:
                return None
            mvhd = findBox(f, b'mvhd', moov[0], moov[1])
            if mvhd is None:
                return None
            f.seek(mvhd[0])
            #  full box: 1 byte version and 3 bytes flags, then creation_time
            version = f.read(4)[0]
            if version == 1:
                seconds = struct.unpack('>Q', f.read(8))[0]
            else:
                seconds = struct.unpack('>I', f.read(4))[0]
    except (OSError, struct.error, IndexError):
        return None
    if seconds == 0:
        return None
    return datetime(1904, 1, 1) + timedelta(seconds=seconds)


def findBox(f, boxType, start, end):
    '''
    findBox returns the (data start, box end) offsets of the first MP4 box of the
    given type between the start and end offsets, or None.
    '''
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        size, kind = struct.unpack('>I4s', f.read(8))
        header = 8
        if size == 1:
            size = struct.unpack('>Q', f.read(8))[0]
            header = 16
        elif size == 0:
            size = end - pos
        if size < header:
            return None
        if kind == boxType:
            return pos + header, pos + size
        pos += size
    return None
