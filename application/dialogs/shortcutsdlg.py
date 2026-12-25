'''
shortcutsdlg is the Help > Keyboard Shortcuts window: every key and mouse gesture SEBASTES reacts to, in groups.
The keys of actions and buttons are read from the actions themselves (shortcutGroups), so they follow a change of
the shortcut; the keys that the main window and the image viewers handle themselves (arrows, Delete, Esc, the mouse)
are written here, where they are handled: SEBASTES.__keyPressEvent, SEBASTES.imageClick, QViewerBase.
The colours come from the style sheet in theme.py (objects keyCap, shortcutGroup).
'''

from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *


def shortcutText(widget):
    sequences = [widget.key()] if isinstance(widget, QShortcut) else widget.shortcuts()
    return ' / '.join(sequence.toString(QKeySequence.SequenceFormat.NativeText) for sequence in sequences)


def shortcutGroups(window):
    '''
    shortcutGroups returns the shortcuts as [(group, [(keys, what it does), ...]), ...]. keys is text; a '+'
    joins the keys that are pressed together (Shift+Click).
    '''
    groups = [
        ('Navigation', [
            ('Left / Right', 'Previous / next sampled frame (the step is the Every box)'),
            ('Ctrl+Left / Right', 'Previous / next frame'),
            (shortcutText(window.playKey), 'Play or pause (over an image: a tap outside Record; holding it with the mouse pans)'),
            (shortcutText(window.actionLoad), 'Open a deployment'),
            ('Enter', 'In the Frame box: go to the frame typed there'),
            ('Click', 'Timeline: go to that frame. Measurements panel: go to the frame of a row and show its fish'),
        ]),
        ('View', [
            ('Wheel', 'Zoom in or out around the selected target, in both images'),
            ('Ctrl+Wheel', 'Zoom in or out around the pointer, in the image under it'),
            ('Space+Drag', 'Hold Space to pan a zoomed image; no fish is marked'),
            ('Space+Double-click', 'Fit both camera images to their windows'),
            (shortcutText(window.labelCheck), 'Show or hide the labels'),
            (shortcutText(window.actionShortcuts), 'This window'),
            (shortcutText(window.actionExit), 'Exit SEBASTES'),
        ]),
        ('Marking (while recording)', [
            (shortcutText(window.recordBtn), 'Start or stop recording'),
            ('1 - 9', 'Select the species button with that number in the tab on screen, again to deselect it'),
            ('Click', 'Count mark of the selected species, in one image'),
            ('Shift+Click', 'Stereo target of the selected species: the head in the left image, then the same point in '
                            'the right image, then the tail in the same way. With Stereo Targets Only every click '
                            'marks a stereo target'),
            (shortcutText(window.measureBtn), 'Measure Target: draw the length of the selected target in both images'),
            ('Drag', 'With Measure Target: draw the length line in one image, then in the other'),
            ('A', 'Auto Match on or off: the matching point of the other image is found for you'),
            ('Ctrl+Z', 'Undo the last marking click in the current frame, including a pending head or tail'),
            ('Z', 'With Auto Match: undo the last marking click'),
            ('Esc', 'Cancel the pair or the measurement being marked and reload the frame'),
        ]),
        ('Editing (while recording)', [
            ('Right-click', 'Select a mark and its pair in the other image'),
            ('Delete', 'Delete the selected mark and its data (in the Measurements table, the highlighted rows)'),
            (shortcutText(window.linkBtn), 'Link the same fish across any two frames. Choose a fish in Measurements or on the image. Esc cancels.'),
            ('Double-click', 'Species button: choose another species for the button'),
            ('Double-click / F2', 'Measurements panel: rename the measurement'),
        ]),
    ]
    dock = window.tracksDock
    if not dock.isHidden():
        first = lambda action: action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        both = lambda one, other: first(one) + ' / ' + first(other)
        groups.append(('Fish tracks', [
            (shortcutText(dock.drawAction), 'Draw mode on or off; what follows works in it'),
            ('Drag / Shift+Drag', 'New fish; a plain drag on the selected box or its corner moves or resizes it'),
            ('Click / Shift+Click', 'The selected fish is here; a plain click on another box selects that fish'),
            (both(dock.leaveAction, dock.entryAction), 'The fish leaves here / go to where it enters'),
            (shortcutText(dock.deleteKeyAction), 'Delete the keyframe of this frame'),
            (both(dock.nextAction, dock.followAction), 'Next fish here / next step after a click on or off'),
            (shortcutText(dock.escapeAction), 'Cancel a drag, else deselect'),
            (both(dock.undoAction, dock.redoAction), 'Undo / redo'),
            ('1 - 9', 'Species of the next fish, or of the selected one'),
            ('Right-click / …', 'In the list: uncertain, reopen, delete. The species is changed with Draw on'),
        ]))
    return groups


class ShortcutsDlg(QDialog):

    #  the groups that go in the left and in the right column
    COLUMNS = [['Navigation', 'View'], ['Marking (while recording)', 'Editing (while recording)']]

    def __init__(self, window, parent=None):
        super(ShortcutsDlg, self).__init__(parent or window)
        self.setWindowTitle('Keyboard Shortcuts')
        self.groups = dict(shortcutGroups(window))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(12)
        content = QWidget()
        columns = QHBoxLayout(content)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(36)
        left, right = self.COLUMNS
        if 'Fish tracks' in self.groups:
            #  to the column with fewer rows
            if sum(len(self.groups[name]) for name in left) <= sum(len(self.groups[name]) for name in right):
                left = left + ['Fish tracks']
            else:
                right = right + ['Fish tracks']
        for names in (left, right):
            column = QVBoxLayout()
            column.setSpacing(6)
            for name in names:
                column.addWidget(self.groupHeading(name))
                for keys, what in self.groups[name]:
                    column.addLayout(self.row(keys, what))
                column.addSpacing(10)
            column.addStretch(1)
            columns.addLayout(column, 1)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        # as big as its rows; on a small screen, less its title bar, they scroll
        size = content.sizeHint() + self.sizeHint() - scroll.sizeHint()
        size += QSize(scroll.verticalScrollBar().sizeHint().width(), 0)
        self.resize(size.boundedTo(self.screen().availableSize() - QSize(0, 40)))

    def groupHeading(self, name):
        heading = QLabel(name.upper())
        heading.setObjectName('shortcutGroup')
        return heading

    def row(self, keys, what):
        '''
        row is one shortcut: its keys drawn as key caps, and what it does.
        '''
        line = QHBoxLayout()
        line.setSpacing(12)
        capBox = QWidget()
        capBox.setFixedWidth(190)
        caps = QHBoxLayout(capBox)
        caps.setContentsMargins(0, 0, 0, 0)
        caps.setSpacing(4)
        #  alternatives are separated by ' / ', the keys pressed together by '+'
        for index, alternative in enumerate(keys.split(' / ')):
            if index > 0:
                caps.addWidget(QLabel('/'))
            for position, key in enumerate(alternative.split('+')):
                if position > 0:
                    caps.addWidget(QLabel('+'))
                cap = QLabel(key)
                cap.setObjectName('keyCap')
                caps.addWidget(cap)
        caps.addStretch(1)
        line.addWidget(capBox, 0, Qt.AlignmentFlag.AlignTop)
        text = QLabel(what)
        text.setWordWrap(True)
        text.setMinimumWidth(260)
        line.addWidget(text, 1)
        return line
