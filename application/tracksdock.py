'''
tracksdock is the Fish tracks panel: the list of the fish with their life on the video, the buttons and keys that
edit them, and the Draw mode. The boxes on the image are in trackoverlay, the data in fishtracks.
'''

from bisect import bisect_left
from pathlib import Path
from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
import theme
from fishtracks import TrackStore
from trackoverlay import TrackOverlay

COLUMNS = ['obs_id', 'Species', 'Enters', 'Leaves', 'Comment', 'Track']
NAME, SPECIES, ENTERS, LEAVES, COMMENT, TRACK = range(len(COLUMNS))
SORT_ROLE = Qt.ItemDataRole.UserRole
TRACK_ROLE = SORT_ROLE + 1
HEIGHT = 190        # of the panel the first time, px
MARGIN = 6          # at both ends of the Track column, px
SNAP = 6            # how near the diamond of a keyframe a click in the Track column goes to it, px
HINT = 'Tracks: drag a box around a fish, or click a box to select its fish.'


def speciesText(track):
    return (track.species or 'not identified') + (' ?' if track.uncertain else '')


class TracksModel(QAbstractTableModel):
    '''
    TracksModel reads the fish from the store of the panel and keeps only their ids.
    '''

    def __init__(self, dock):
        super(TracksModel, self).__init__(dock)
        self.dock = dock
        self.ids = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def track(self, index):
        return self.dock.store.tracks[self.ids[index.row()]]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        track, column = self.track(index), index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return (track.name, speciesText(track), track.first, track.last if track.closed else 'open',
                    track.comment, None)[column]
        if role == SORT_ROLE:
            #  numbers as numbers, the fish that are still open after all the others
            return (track.name.casefold(), speciesText(track).casefold(), track.first,
                    track.last if track.closed else 2 ** 31 - 1, track.comment.casefold(), track.first)[column]
        if role == TRACK_ROLE:
            return track.id
        if role == Qt.ItemDataRole.ForegroundRole and column == LEAVES and not track.closed:
            return QBrush(QColor(theme.colors()['warning']))
        if role == Qt.ItemDataRole.ToolTipRole and column == COMMENT:
            return track.comment or None
        return None

    def flags(self, index):
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() in (NAME, COMMENT) and self.dock.editable():
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.EditRole:
            return False
        track, text = self.track(index), str(value)
        if index.column() == NAME:
            return self.dock.edit(lambda store: store.rename(track, text))
        return self.dock.edit(lambda store: store.setComment(track, text.strip()))


class LifeDelegate(QStyledItemDelegate):
    '''
    LifeDelegate draws the life of a fish over the length of the video.
    '''

    def __init__(self, dock):
        super(LifeDelegate, self).__init__(dock)
        self.dock = dock

    def paint(self, painter, option, index):
        super(LifeDelegate, self).paint(painter, option, index)
        track = self.dock.store.tracks[index.data(TRACK_ROLE)]
        colors = theme.colors()
        rect = QRectF(option.rect).adjusted(MARGIN, 0, -MARGIN, 0)
        x = lambda frame: rect.left() + rect.width() * self.dock.fraction(frame)
        y = rect.center().y()
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        #  the outline keeps a pale species colour visible on the light theme, a dark one on the dark theme
        painter.setPen(QPen(QColor(colors['textMuted']), 1))
        painter.setBrush(self.dock.color(track.species))
        painter.drawRoundedRect(QRectF(x(track.first), y - 4, max(x(track.last) - x(track.first), 2), 8), 2, 2)
        if not track.closed:
            painter.setPen(QPen(QColor(colors['textMuted']), 2, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(x(track.last) + 5, y), QPointF(rect.right(), y))
        painter.setPen(QPen(QColor(colors['text']), 1))
        painter.setBrush(QColor(colors['surface']))
        for frame in track.keyframes:
            painter.drawPolygon(QPolygonF([QPointF(x(frame), y - 4), QPointF(x(frame) + 4, y),
                                           QPointF(x(frame), y + 4), QPointF(x(frame) - 4, y)]))
        painter.setPen(QPen(QColor(colors['accentSoft']), 1.5))
        now = x(self.dock.frame())
        painter.drawLine(QPointF(now, option.rect.top()), QPointF(now, option.rect.bottom() + 1))
        painter.restore()


class TracksDock(QDockWidget):

    def __init__(self, window):
        super(TracksDock, self).__init__('Fish tracks', window)
        self.window = window
        self.setObjectName('tracksDockWidget')
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetFloatable
                         | QDockWidget.DockWidgetFeature.DockWidgetMovable)
        self.toggleViewAction().setText('Fish Tracks')
        self.toggleViewAction().setEnabled(False)
        self.store = None
        self.selected = None        # track id
        self.lastClosed = None
        self.newSpecies = ''        # of the fish drawn next, chosen with no fish selected
        self.drawing = False
        self.sized = False
        self.syncing = False        # the table is being changed here, not by the user
        self.clickX = 0

        self.drawAction = QAction('Draw tracks', self)
        self.drawAction.setCheckable(True)
        self.drawAction.setShortcut(QKeySequence('T'))
        self.drawAction.setAutoRepeat(False)
        self.drawAction.setToolTip('Draw and correct the boxes on the left image (T)')
        self.drawAction.setEnabled(False)
        self.drawAction.toggled.connect(self.drawToggled)
        window.addAction(self.drawAction)
        window.cameraWindow.addAction(self.drawAction)

        self.stepCheck = QCheckBox('Next step after a click')
        self.stepCheck.setToolTip('Go one sample step forward after a click that moved the fish (F)')

        #  the keys work on the images and in the panel, while drawing
        self.keyActions = []
        self.leaveAction = self.keyAction('Leaves here', ['E'], self.leaveHere,
                                          'The selected fish leaves at this frame (E)')
        self.deleteKeyAction = self.keyAction('Delete keyframe', ['X', 'Del'], self.deleteKeyframe,
                                              'Delete the keyframe of this frame (X)')
        self.entryAction = self.keyAction('Go to where it enters', ['B'], self.goToEntry)
        self.nextAction = self.keyAction('Next fish in this frame', ['N'], self.selectNext)
        self.followAction = self.keyAction('Next step after a click', ['F'], self.stepCheck.toggle)
        self.escapeAction = self.keyAction('Cancel or deselect', ['Esc'], self.escape)
        self.undoAction = self.keyAction('Undo', ['Ctrl+Z'], self.undo, repeat=True)
        self.redoAction = self.keyAction('Redo', ['Ctrl+Y', 'Ctrl+Shift+Z'], self.redo, repeat=True)
        self.deleteAction = QAction('Delete fish', self)
        self.deleteAction.setToolTip('Delete the selected fish and its boxes (it can be undone)')
        self.deleteAction.triggered.connect(self.deleteFish)

        self.importAction = QAction('Import from fish-track-gt…', self)
        self.importAction.triggered.connect(self.importTracks)

        self.model = TracksModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.table = QTableView()
        self.table.setObjectName('tracksTable')
        self.table.setModel(self.proxy)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setItemDelegateForColumn(TRACK, LifeDelegate(self))
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setMinimumSectionSize(64)
        header.setStretchLastSection(True)
        for column, width in enumerate((130, 150, 70, 70, 160)):
            header.resizeSection(column, width)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(ENTERS, Qt.SortOrder.AscendingOrder)
        self.table.clicked.connect(self.rowClicked)
        self.table.selectionModel().currentRowChanged.connect(self.rowChanged)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.showContextMenu)
        self.table.viewport().installEventFilter(self)
        self.table.installEventFilter(self)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 2, 4, 0)
        layout.setSpacing(2)
        buttons = QHBoxLayout()
        for action in (self.drawAction, self.leaveAction, self.deleteKeyAction, self.deleteAction):
            button = QToolButton()
            button.setDefaultAction(action)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.pressed.connect(self.closeEditor)
            buttons.addWidget(button)
        buttons.addWidget(self.stepCheck)
        buttons.addStretch()
        self.filterEdit = QLineEdit()
        self.filterEdit.setPlaceholderText('Filter')
        self.filterEdit.setClearButtonEnabled(True)
        self.filterEdit.setMaximumWidth(180)
        self.filterEdit.textChanged.connect(self.filterRows)
        self.filterEdit.returnPressed.connect(window.focusImage)
        buttons.addWidget(self.filterEdit)
        self.countLabel = QLabel()
        buttons.addWidget(self.countLabel)
        self.menuButton = QToolButton()
        self.menuButton.setText('…')
        self.menuButton.setToolTip('The selected fish, import')
        menu = QMenu(self.menuButton)
        menu.aboutToShow.connect(lambda: self.fillButtonMenu(menu))
        self.menuButton.setMenu(menu)
        self.menuButton.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menuButton.setStyleSheet('QToolButton::menu-indicator { image: none; }')
        buttons.addWidget(self.menuButton)
        layout.addLayout(buttons)
        layout.addWidget(self.table)
        self.setWidget(content)

        self.noteTimer = QTimer(self)
        self.noteTimer.setSingleShot(True)
        self.noteTimer.timeout.connect(self.showHint)

        self.overlay = TrackOverlay(self, window.gvLeft)
        window.recordBtn.toggled.connect(self.updateButtons)
        window.labelCheck.toggled.connect(self.overlay.update)

    def keyAction(self, text, keys, slot, toolTip=None, repeat=False):
        action = QAction(text, self)
        action.setShortcuts([QKeySequence(key) for key in keys])
        action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        action.setAutoRepeat(repeat)
        action.setEnabled(False)
        if toolTip:
            action.setToolTip(toolTip)
        action.triggered.connect(lambda checked=False: slot())
        for widget in (self.window.gvLeft, self.window.gvRight, self):
            widget.addAction(action)
        self.keyActions.append(action)
        return action

    def reload(self):
        '''
        reload follows the names that were changed outside the panel.
        '''
        #  window.dataDB is None while a deployment that failed to open is being put away
        if self.store and self.window.dataDB and self.store.reloadNames():
            self.refresh()
            self.overlay.update()
            self.showHint()

    def csvTables(self):
        return self.store.csvTables() if self.store else []

    #  what is on screen

    def frame(self):
        return int(self.window.frameText())

    def fraction(self, frame):
        '''
        fraction is the place of a frame on the length of the video, 0 to 1.
        '''
        frames = self.window.leftImageFrames
        first, last = int(frames[0]), int(frames[-1])
        return (frame - first) / max(last - first, 1)

    def goToFrame(self, frame):
        frames = self.window.leftImageFrames
        self.window.goToIndex(min(bisect_left(frames, frame), len(frames) - 1))

    def track(self):
        '''
        track is the selected fish, or None.
        '''
        return self.store.tracks.get(self.selected) if self.store else None

    def color(self, species):
        if species in self.window.speciesList:
            return QColor(*self.window.spcColors[self.window.speciesList.index(species)][:3])
        return QColor(200, 200, 200)

    def editable(self):
        return self.store is not None and not self.window.recordBtn.isChecked()

    #  the deployment

    def setDeployment(self, dataDB, project=None, deployment=None, size=None, fps=None):
        '''
        setDeployment shows the tracks of a deployment, of none with None. Whether the panel was open is remembered
        from one deployment to the next.
        '''
        settings = getattr(self.window, 'appSettings', None)
        if self.store is not None:
            if not self.isHidden():
                settings.setValue('fishtracks', 'true')
            elif settings.value('fishtracks') is not None:
                #  never written until the panel has been open: its size is given then, the first time
                settings.setValue('fishtracks', 'false')
        self.stopDrawing()
        self.store = None
        self.selected = self.lastClosed = None
        self.refresh()
        #  after the list is empty: filtering reads the store
        self.filterEdit.clear()
        if dataDB is not None:
            try:
                store = TrackStore(dataDB, project, deployment, size, fps)
                store.load()
                self.store = store
            except Exception:
                self.window.showError()
        self.toggleViewAction().setEnabled(self.store is not None)
        if self.store is not None:
            self.setVisible(settings.value('fishtracks') == 'true')
        self.drawAction.setEnabled(self.store is not None and not self.isHidden())
        self.refresh()

    def frameChanged(self):
        if self.store is None:
            return
        #  the first frame could not be read: the size comes with the first image that is shown
        view = self.window.gvLeft
        if self.store.size == (0, 0) and view.image.enhancedData is not None:
            self.store.size = (view.imgPixmap.width(), view.imgPixmap.height())
        if self.isHidden():
            return
        self.overlay.cancel()
        self.refreshState()

    def showEvent(self, event):
        super(TracksDock, self).showEvent(event)
        if self.store is None:
            return
        self.drawAction.setEnabled(True)
        self.refresh()
        if not self.sized:
            self.sized = True
            if not self.window.layoutRestored or self.window.appSettings.value('fishtracks') is None:
                QTimer.singleShot(0, lambda: self.window.resizeDocks([self], [HEIGHT], Qt.Orientation.Vertical))

    def hideEvent(self, event):
        super(TracksDock, self).hideEvent(event)
        #  a spontaneous hide is the window being minimized, not the panel being closed. Floating or docking the panel
        #  also hides it for a moment: look again when that is over
        if not event.spontaneous():
            QTimer.singleShot(0, self, self.closed)

    def closed(self):
        if self.isHidden():
            self.stopDrawing()
            self.drawAction.setEnabled(False)
            self.overlay.update()

    #  the list

    def refresh(self):
        '''
        refresh shows what the store has now: the same fish are updated in place, another set of fish is listed again.
        '''
        ids = sorted(self.store.tracks) if self.store else []
        if self.selected not in ids:
            self.selected = None
        self.syncing = True
        if ids and ids == self.model.ids:
            self.model.dataChanged.emit(self.model.index(0, 0), self.model.index(len(ids) - 1, TRACK))
        else:
            self.model.beginResetModel()
            self.model.ids = ids
            self.model.endResetModel()
        self.syncing = False
        still = sum(not self.store.tracks[number].closed for number in ids)
        self.countLabel.setText(f'{len(ids)} fish, {still} still open' if self.store else '')
        if self.drawing:
            self.checkSpecies()
        self.syncRow()
        self.refreshState()

    def closeEditor(self):
        '''
        closeEditor writes what is typed in a cell of the list and closes it. The buttons leave the cell open, and
        what they change may take its row out of the filtered list, with the text.
        '''
        if self.table.state() == QAbstractItemView.State.EditingState:
            editor = self.table.indexWidget(self.table.currentIndex())
            self.table.commitData(editor)
            self.table.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def filterRows(self, text):
        #  a current row that is filtered out moves to another one: that must not select its fish
        self.syncing = True
        self.proxy.setFilterFixedString(text)
        self.syncing = False
        self.syncRow()

    def refreshState(self):
        '''
        refreshState updates what depends on the selection and the frame: buttons, hint, image and Track column.
        '''
        self.updateButtons()
        self.showHint()
        self.overlay.update()
        viewport = self.table.viewport()
        viewport.update(self.table.columnViewportPosition(TRACK), 0, self.table.columnWidth(TRACK), viewport.height())

    def updateButtons(self, *args):
        track = self.track()
        here = self.drawing and track is not None
        frame = self.frame() if here else None
        for action in self.keyActions:
            action.setEnabled(self.drawing)
        self.leaveAction.setEnabled(here and frame >= track.first and (not track.closed or frame <= track.last))
        self.deleteKeyAction.setEnabled(here and frame in track.keyframes)
        self.deleteAction.setEnabled(here)
        self.importAction.setEnabled(self.editable())

    def select(self, number):
        #  what the mouse is doing was meant for the fish that was selected
        self.overlay.cancel()
        self.selected = number
        if self.drawing:
            self.checkSpecies()
        self.syncRow()
        self.refreshState()

    def syncRow(self):
        selection = self.table.selectionModel()
        index = QModelIndex()
        if self.selected is not None:
            index = self.proxy.mapFromSource(self.model.index(self.model.ids.index(self.selected), NAME))
        self.syncing = True
        if not index.isValid():
            selection.clear()
        elif selection.currentIndex().row() != index.row() or not selection.isRowSelected(index.row()):
            flags = QItemSelectionModel.SelectionFlag
            selection.setCurrentIndex(index, flags.ClearAndSelect | flags.Rows)
            self.table.scrollTo(index)
        self.syncing = False

    def rowChanged(self, current, previous):
        if not self.syncing and current.isValid() and current.data(TRACK_ROLE) != self.selected:
            self.select(current.data(TRACK_ROLE))

    def eventFilter(self, obj, event):
        if obj is self.table:
            #  the frame keys, as in the Measurements table; a cell editor keeps them to itself
            if (event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right)
                    and self.table.state() != QAbstractItemView.State.EditingState):
                self.window.stepFrame(1 if event.key() == Qt.Key.Key_Right else -1,
                                      event.modifiers() == Qt.KeyboardModifier.ControlModifier)
                return True
        #  clicked() does not say where in the cell
        elif event.type() == QEvent.Type.MouseButtonPress:
            self.clickX = event.position().x()
        return False

    def rowClicked(self, index):
        track = self.store.tracks[index.data(TRACK_ROLE)]
        self.select(track.id)
        if index.column() == TRACK:
            cell = self.table.visualRect(index).adjusted(MARGIN, 0, -MARGIN, 0)
            x, width = self.clickX - cell.left(), max(cell.width(), 1)
            #  a pixel is many frames on a long video: near a diamond its keyframe is meant
            distance = lambda frame: abs(self.fraction(frame) * width - x)
            nearest = min(track.keyframes, key=distance)
            if distance(nearest) <= SNAP:
                self.goToFrame(nearest)
            else:
                first, last = int(self.window.leftImageFrames[0]), int(self.window.leftImageFrames[-1])
                self.goToFrame(round(first + min(max(x / width, 0), 1) * (last - first)))
        elif track.boxAt(self.frame())[0] is None:
            self.goToFrame(track.first)

    def rowMenu(self, number):
        '''
        rowMenu is the context menu of a fish, which it selects.
        '''
        self.select(number)
        menu = QMenu(self.table)
        self.addFishActions(menu)
        return menu

    def fillButtonMenu(self, menu):
        '''
        fillButtonMenu fills the menu of the "..." button: what can be done with the selected fish, and the rest.
        '''
        self.closeEditor()
        menu.clear()
        if self.track():
            self.addFishActions(menu)
            menu.addSeparator()
        menu.addAction(self.importAction)

    def addFishActions(self, menu):
        '''
        addFishActions adds to a menu what can be done with the selected fish.
        '''
        track = self.track()
        menu.addAction('Go to where it enters', self.goToEntry)
        uncertain = menu.addAction('Species uncertain')
        uncertain.setCheckable(True)
        uncertain.setChecked(track.uncertain)
        uncertain.triggered.connect(lambda on: self.edit(lambda store: store.setUncertain(track, on)))
        if track.closed:
            leave = menu.addAction('Reopen', lambda: self.edit(lambda store: store.reopen(track)))
        else:
            leave = menu.addAction('Leaves here', self.leaveHere)
            leave.setEnabled(self.frame() >= track.first)
        delete = menu.addAction('Delete fish', self.deleteFish)
        if not self.editable():
            for action in (uncertain, leave, delete):
                action.setEnabled(False)

    def showContextMenu(self, position):
        index = self.table.indexAt(position)
        if index.isValid():
            self.rowMenu(index.data(TRACK_ROLE)).exec(self.table.viewport().mapToGlobal(position))

    #  edits

    def names(self):
        return {number: track.name for number, track in self.store.tracks.items()}

    def edit(self, action):
        '''
        edit is the one way the tracks are changed: action(store) does it, and may return what to say about it.
        It returns False when nothing could be done.
        '''
        self.overlay.cancel()
        if not self.editable():
            return False
        if not self.window.annotator:
            self.window.setAnnotator()
        before = self.names()
        said, done = None, False
        try:
            said = action(self.store)
            done = True
        except ValueError as refusal:
            said = str(refusal)
        except Exception:
            self.window.showError()
        if any(before.get(number, name) != name for number, name in self.names().items()):
            #  a fish has another name now, and so have its measurements
            self.window.measurementsDock.refresh()
            self.window.refreshObservationLabels()
            self.window.renameMeasureChip()
        self.refresh()
        if isinstance(said, str):
            self.note(said)
        return done

    def giveSpecies(self, name):
        '''
        giveSpecies is called when a measurement has got this obs_id: a track of that name without species takes that
        of the measurement. It also works while recording, when the panel itself is read only.
        '''
        tracks = self.store.tracks.values() if self.store else []
        track = next((track for track in tracks if track.name == name), None)
        species = self.store.measuredSpecies(name) if track and not track.species else ''
        if not species:
            return
        try:
            self.store.setSpecies(track, species)
        except Exception:
            self.window.showError()
        self.refresh()

    def add(self, box):
        def add(store):
            self.selected = store.add(self.frame(), box, self.newSpecies, annotator=self.window.annotator).id
        self.edit(add)

    def setBox(self, box):
        track = self.track()
        self.edit(lambda store: store.setBox(track, self.frame(), box))

    def moveTo(self, x, y):
        track = self.track()
        if self.edit(lambda store: store.moveTo(track, self.frame(), x, y)) and self.stepCheck.isChecked():
            self.window.stepFrame(1, False)

    def sizeKnown(self):
        '''
        sizeKnown says whether the size of the image is known: without it the keyframes are not touched.
        '''
        if self.store.size != (0, 0):
            return True
        self.window.missingImage(self.window.gvLeft)
        return False

    def leaveHere(self):
        track = self.track()
        if not self.sizeKnown():
            return
        frame = self.frame()
        if track.closed and frame == track.last:
            self.edit(lambda store: store.reopen(track))
            return

        def leave(store):
            store.close(track, frame)
            self.selected, self.lastClosed = None, track.id
            back = ' B: back to where it entered.' if self.drawing else ''
            return f'{track.name} leaves at frame {frame}.{back}'
        self.edit(leave)

    def deleteKeyframe(self):
        track = self.track()
        if not self.sizeKnown():
            return

        def delete(store):
            name = track.name
            store.deleteKeyframe(track, self.frame())
            what = 'Keyframe' if track.id in store.tracks else 'Fish'
            return f'{what} deleted: {name}. Ctrl+Z while drawing brings it back.'
        self.edit(delete)

    def deleteFish(self):
        track = self.track()
        if not self.sizeKnown():
            return

        def delete(store):
            store.delete(track)
            return f'Fish deleted: {track.name}. Ctrl+Z while drawing brings it back.'
        self.edit(delete)

    def undo(self):
        def undo(store):
            text = store.undo()
            return f'Undone: {text}' if text else 'Nothing to undo.'
        self.edit(undo)

    def redo(self):
        def redo(store):
            text = store.redo()
            return f'Redone: {text}' if text else 'Nothing to redo.'
        self.edit(redo)

    def importTracks(self):
        path = QFileDialog.getOpenFileName(self, 'Import from fish-track-gt', '', 'fish-track-gt files (*.json)')[0]
        if not path:
            return

        def importFile(store):
            count = store.importFile(path, len(self.window.leftImageFrames), self.window.speciesList,
                                     self.window.annotator,
                                     lambda video, fish, here: self.confirmImport(Path(path).name, video, fish, here))
            if count == 0:
                return 'Nothing imported: the fish of the file are already here.'
            if count:
                return f'Imported {count} fish.'
        self.edit(importFile)

    def confirmImport(self, name, video, fish, here):
        '''
        confirmImport asks before the fish are added: a file of another video of the same size and length would be
        accepted too.
        '''
        box = QMessageBox(QMessageBox.Icon.Question, 'Import from fish-track-gt',
                          f'File: {name}\nVideo named in it: {video or "none"}\n'
                          f'Fish: {fish}, of which {here} already here (they will be skipped)\n\n'
                          'SEBASTES can only check the size and the number of frames of the video: look at a few boxes '
                          'afterwards.', QMessageBox.StandardButton.Cancel, self)
        button = box.addButton('Import', QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is button

    #  moving around

    def goToEntry(self):
        track = self.track() or (self.store.tracks.get(self.lastClosed) if self.store else None)
        #  the fish that has just left stays unselected: the next click or E is for the one that comes after it
        if track:
            self.goToFrame(track.first)

    def selectNext(self):
        here = [track.id for track, box, kind in self.store.visible(self.frame())]
        if here:
            after = [number for number in here if self.selected is not None and number > self.selected]
            self.select((after or here)[0])

    def escape(self):
        if not self.overlay.cancel():
            self.select(None)

    #  species: the buttons of the Species panel

    def checkedSpecies(self):
        return next((button.text() for button in self.window.spcButtons if button.isChecked()), '')

    def checkSpecies(self):
        '''
        checkSpecies checks the species button of the selected fish, without one that of the next fish.
        '''
        track = self.track()
        species = track.species if track else self.newSpecies
        for button in self.window.spcButtons:
            button.setChecked(bool(species) and not button.isHidden() and button.text() == species)

    def speciesChosen(self):
        '''
        speciesChosen takes the button the user has checked, or unchecked: it is the species of the selected fish,
        without one that of the next fish.
        '''
        if not self.drawing:
            return
        #  closing a cell editor checks the button of the old species again: the choice is read before
        species = self.checkedSpecies()
        self.closeEditor()
        track = self.track()
        if track is None:
            self.newSpecies = species
        elif species != track.species:
            def change(store):
                store.setSpecies(track, species)
                if not species:
                    return f'{track.name}: species removed.'
            self.edit(change)

    #  Draw mode

    def drawToggled(self, on):
        if on == self.drawing:
            return
        window = self.window
        if on:
            if window.recordBtn.isChecked():
                window.recordBtn.trigger()
            if self.store is None or self.isHidden() or window.recordBtn.isChecked():
                self.drawAction.setChecked(False)
                return
        self.drawing = on
        if on:
            window.speciesDockWidget.show()
            self.checkSpecies()
        else:
            self.overlay.cancel()
            self.noteTimer.stop()
            self.newSpecies = ''
            window.gvLeft.updatePanCursor()
            window.speciesDockWidget.hide()
            window.clearSpeciesSelection()
            window.statusBar.clearMessage()
        window.updateStatusMode()
        self.refreshState()

    def stopDrawing(self):
        self.drawAction.setChecked(False)

    def showHint(self):
        '''
        showHint says in the status bar what the mouse does now, while drawing.
        '''
        if not self.drawing:
            return
        self.noteTimer.stop()
        track = self.track()
        if track is None:
            text = HINT
        elif track.boxAt(self.frame())[0]:
            text = f'{track.name}: click where it is now, drag the box or a corner to adjust it, E when it leaves.'
        elif self.frame() < track.first:
            text = f'{track.name} enters at frame {track.first}: click where it is to start it here.'
        else:
            text = f'{track.name} left at frame {track.last}.'
        self.window.statusBar.showMessage(text)

    def note(self, text):
        '''
        note shows a message for 4 s, then the hint again.
        '''
        if self.drawing:
            self.window.statusBar.showMessage(text)
            self.noteTimer.start(4000)
        else:
            self.window.statusBar.showMessage(text, 4000)
