
 #!/usr/bin/env python

import sys
import os
from PySide6.QtCore  import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from ui import ui_SEBASTES_dockable
import pyStereoComp, dbConnection, videoSource, measurementsdock, tracksdock, theme, epipolar, calibration, automatch
from dbConnection import sqlQuote
import numpy as ny
import cv2
from math import *
import traceback
import glob
import getpass
import pathlib
import re
import json
import bisect
import filecmp
import random
import sqlite3
from contextlib import closing
import annotationundo
import csvexport
import dbupgrade
import targetlinks
from QImageViewer.QEnhancedImage import QEnhancedImage
from datetime import datetime,  timezone
from dialogs import speciesgroupdlg, closeupdlg, dataviewdlg, commentdlg, editspeciesdlg, framecommentdlg,  makeseldlg,  profilesetupdlg,  guisettingdlg,  selectprojectdlg, annotatorDlg, viewapplicationdbdlg,  directeditDBdlg, shortcutsdlg
from exif import Image

#  The version of the layout of the window that closeEvent saves with the geometry and the places of the docks. Raise it when
#  the layout changes, so that the layouts saved before are not restored over the new one.
LAYOUT_VERSION = 1

#  the width of the Measurements panel when no layout was saved
MEASUREMENTS_WIDTH = 380

#  the width (px) the calibration may take in the status bar, and the one below which a shortened name tells nothing
CALIBRATION_WIDTH = 230
CALIBRATION_MIN_WIDTH = 60

#  how long (ms) a notice hides the prompt of the guided marking when the status bar has no room for both
NOTICE_TIME = 4000

#  what the status bar says at each step of the guided marking (fishStep)
FISH_PROMPTS = ['Fish: Shift+click the head in the LEFT image (a plain click only counts the fish).',
                'Fish: click the same point of the head in the RIGHT image. Esc cancels.',
                'Fish: click the tail in the LEFT image. Esc keeps the fish without a length.',
                'Fish: click the same point of the tail in the RIGHT image. Esc keeps the fish without a length.']

#  said before them when the point in the right image is left to the user
MATCH_UNSURE = "Auto Match isn't sure. "

#  how many deployments the welcome page lists as the ones opened last
RECENT_DEPLOYMENTS = 8

#  the measurement chip in the status bar is green below CHIP_OK_BELOW px of reprojection error, amber below CHIP_WARN_BELOW, else red
CHIP_OK_BELOW = 2.0
CHIP_WARN_BELOW = 5.0


def strtobool(val):
    # replaces distutils.util.strtobool - distutils was removed in Python 3.12
    return str(val).lower() in ('y', 'yes', 't', 'true', 'on', '1')


class CameraPanelWindow(QMainWindow):
    dockRequested = Signal()

    def closeEvent(self, event):
        self.dockRequested.emit()
        event.accept()


class SEBASTES(QMainWindow, ui_SEBASTES_dockable.Ui_SEBASTES):

    def __init__(self, parent=None):
        super(SEBASTES, self).__init__(parent)
        self.setupUi(self)
        self.setupToolBar()
        self.setupStatusBar()
        self.cameraViewStates={}
        self.zoomBtn=0
        self.setupCameraPanel()

        self.__leftDirScanned = False
        self.__rightDirScanned = False
        self.__leftDateTime = None
        self.__rightDateTime = None
        self.noLoad=True
        self.matchMode=False
        self.pairPoints=[]
        self.markUndoHistory=[]
        # the file, in the data folder of the deployment, of the calibration in use, and the one that couldn't be loaded
        self.calibrationName=None
        self.missingCalibration=None
        # data folder -> (project, profile) of the deployments whose profile could not be loaded
        self.brokenProfiles={}
        self.linkData=[]
        self.garbage=[]
        self.datadlg = None
        self.activeProfile = None
        self.speciesCollection = None
        self.metadataGroup = None
        self.frameComment=''
        self.defaultMonoCamera=None
        self.activeGV='Both'
        self.oneCamera=False    # the profile of the deployment has no right camera folder
        self.defaultMetadataGroup='CamTrawl_metadata'
        self.randomCellBounds=None
        self.annotator=None
        self.timestamp_format='%Y-%m-%d %H:%M:%S'

#        self.keystrokeMap={}

        self.key=None
        self.dataDB=None
        self.appDB=None
        self.deployment=None
        self.tracksDock=None
        self.pairedTarget=False
        self.Habitat1=None
        self.Habitat2=None
        self.selColor=[0, 255, 0]
        self.selThickness=4
        self.textOffset = QPointF(-4,-4)
        
        # the Auto Match threshold is a line edit that is never shown: Annotate > Match Threshold sets it
        self.matchThresholdEdit=QLineEdit(self)
        self.matchThresholdEdit.hide()

        # dont mess with this code
        self.spcButtons=[self.btn1, self.btn2, self.btn3, self.btn4, self.btn5, self.btn6, self.btn7, self.btn8, self.btn9, self.btn10,
            self.btn11, self.btn12, self.btn13, self.btn14, self.btn15, self.btn16, self.btn17, self.btn18, self.btn19, self.btn20, 
            self.btn21, self.btn22, self.btn23, self.btn24, self.btn25, self.btn26, self.btn27, self.btn28, self.btn29, self.btn30]
        self.optionsBoxes=[self.labelCheck, self.showDataCheck, self.closeupCheck, self.metadataCheckBox]
        self.metadataLineEdits=[self.lineEdit1_1, self.lineEdit1_2, self.lineEdit1_3, self.lineEdit1_4, self.lineEdit1_5]
        self.metadataLineEditLabels=[self.label1_1, self.label1_2, self.label1_3, self.label1_4, self.label1_5]
        self.metadataCheckBoxes=[self.checkBox1_1, self.checkBox1_2, self.checkBox1_3, self.checkBox1_4, self.checkBox1_5]
        self.radioBtnTags1=[self.radioButton1_1, self.radioButton1_2, self.radioButton1_3, self.radioButton1_4, self.radioButton1_5, self.radioButton1_6,
                           self.radioButton1_7, self.radioButton1_8, self.radioButton1_9, self.radioButton1_10]
        self.radioBtnTags2=[self.radioButton2_1, self.radioButton2_2, self.radioButton2_3, self.radioButton2_4, self.radioButton2_5, self.radioButton2_6,
                           self.radioButton2_7, self.radioButton2_8, self.radioButton2_9, self.radioButton2_10]
        self.radioBtnTags3=[self.radioButton3_1, self.radioButton3_2]
        # arrow keys step through the frames: on a focused radio button they would change the answer
        for button in (self.radioBtnTags1+self.radioBtnTags2+self.radioBtnTags3+self.metadataCheckBoxes
                +[self.metadataStickyBox, self.metadataCheckBox]):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.metadataStickyBox.setEnabled(False)
        self.metadataWidgets=[self.exclusiveRadioBox1, self.exclusiveRadioBox2, self.exclusiveRadioBox3, self.metadataStickyBox, self.extraMetadataFrame]
        self.metadataTypesDict={}
        self.metadataDockSized=False
        self.recordEnableWidgets=[self.recomputeBtn,self.trainBtn,self.measureBtn, self.measurementBox, self.linkBtn , self.targetCommentBtn, self.frameCommentBtn,
                            self.computeMatchBox, self.actionMatchThreshold, self.stereoOnlyCheckBox, self.showDataCheck, self.editSpeciesBtn, self.gridCheck,  self.clearGridBtn,  self.delLinkBtn, self.lastFrameBtn]
        self.bboxEnableWidgets=[self.recomputeBtn,self.measureBtn, self.linkBtn,
                            self.computeMatchBox, self.actionMatchThreshold, self.stereoOnlyCheckBox, self.showDataCheck]
        # Measure Target and its measurement list are shown only while Measure Target is enabled
        self.measureWidgets=[self.measureBtn, self.measurementBox]
        self.measureBtn.changed.connect(self.updateMeasureWidgets)
        # the target link and species tools only work while recording, so they are shown only then
        self.recordOnlyWidgets=[self.linkBtn, self.editSpeciesBtn, self.targetBox, self.delLinkBtn]
        self.showTools(self.recordOnlyWidgets, False)
        # buttons that move through the frames: they work once a deployment is loaded
        self.navWidgets=[self.firstBtn, self.prevSampleBtn, self.prevFrameBtn, self.nextFrameBtn, self.nextSampleBtn, self.lastBtn]
        self.setNavEnabled(False)
        self.copyBtn.setEnabled(False)
        self.actionCalibration.setEnabled(False)
        # the time of the frame is shown for video deployments only; the room for all its digits is kept so the controls don't move
        self.timeLabel.setContentsMargins(14, 0, 0, 0)
        self.timeLabel.setMinimumWidth(self.timeLabel.fontMetrics().horizontalAdvance('00:00:00.00')+14)
        self.timeLabel.hide()

        self.playBtn.setEnabled(False)
        #  set the base directory path - this is the full path to this application
        import functools
        self.baseDir = functools.reduce(lambda l,r: l + os.path.sep + r,
                              os.path.dirname(os.path.realpath(__file__)).split(os.path.sep))
        try:
            self.setWindowIcon(QIcon(self.baseDir + '/'  + 'resources' + '/' + 'rockfish.png'))
        except:
            pass

        self.gotData = False
        self.first=True
        self.__selectedItems=[]
        self.targetComment=''

        self.rubberBanding = False
        self.pointMarks = {}
        self.lineMarks = {}
        self.boxMarks = {}
        self.makeBoxes = False
        self.activeMark = {self.gvLeft:None, self.gvRight:None}
        self.activeLine = {self.gvLeft:None, self.gvRight:None}
        # guided fish marking: 0 head left, 1 head right, 2 tail left, 3 tail right
        self.fishStep = 0
        # the mark of a stereo pair whose other image waits for its click
        self.theOtherTarget = None
        self.fishTarget = None
        self.fishHead = None
        self.fishHeadMarks = None
        self.fishLines = {}
        # the epipolar curves drawn in each image while a stereo pair is half done (updateEpipolar)
        self.epipolarItems = {self.gvLeft:[], self.gvRight:[]}
        self.previousLineName = None
        # (frame, target) chosen in the Measurements panel, shown over the other fish when not recording
        self.annotationFocus = None
        self.gridLines = {self.gvLeft:[], self.gvRight:[]}
        self.randomCellLines = {self.gvLeft:[], self.gvRight:[]}
        self.gridShown=None
        self.speciesInGrid=set()
        self.flip= {self.gvLeft:False, self.gvRight:False}
        self.rubberBanding = False
        self.mousebits=[None, None, None]
        self.lastItem=[]
        self.matchThresholdEdit.setText('30')
        self.frameBox.returnPressed.connect(self.getFrame)
        # editingFinished comes after returnPressed: the box then shows the frame that is on screen
        self.frameBox.editingFinished.connect(self.restoreFrameBox)
        for field in (self.frameBox, self.sampleRateEdit, self.rateOffsetEdit, *self.metadataLineEdits):
            field.returnPressed.connect(self.focusImage)
        # the fps box handles Enter itself and also finishes editing when another widget takes the focus
        self.playSpeedBox.editingFinished.connect(lambda: self.playSpeedBox.hasFocus() and self.focusImage())
        self.stereoOnlyCheckBox.setChecked(False)
        self.lockfile=None
        self.lockPath=None
        self.leftPB=None
        self.rightPB=None
        self.camtrawlMetadataFlag=False
        self.recordingOn=False
        self.frameDataShown=None
        self.frameAnnotators=''
        self.videoMode=False
        self.videoSources={}
        # the slider position the videos were last asked for, and the step that is being made: (direction, one frame)
        self.requestedIndex=None
        self.stepMade=None
        
        cnt=0
        for btn in self.spcButtons:
            btn.setCheckable(True)
            btn.setAutoExclusive(False)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.pressed.connect(self.btnPress)
            btn.released.connect(self.btnRelease)
            cnt+=1
        self.pressTime=QElapsedTimer()
        self.pressTime.start()
        self.playKey=self.setupCameraShortcuts(self)
        self.detachedPlayKey=self.setupCameraShortcuts(self.cameraWindow)
        # a key that is held down must not toggle again and again: the single-key actions and the ones that open a window act once
        for action in [self.recordBtn, self.measureBtn, self.linkBtn, self.labelCheck, self.actionLoad, self.actionShortcuts]:
            action.setAutoRepeat(False)
        self.playBtn.installEventFilter(self)
        
        self.recomputeBtn.triggered.connect(self.recompute3D)
        self.recordBtn.triggered.connect(self.toggleRecord)
        self.measureBtn.triggered.connect(self.toggleMeasure)
        self.trainBtn.triggered.connect(self.toggleTraining)
        self.copyBtn.triggered.connect(self.copyImg)
        self.playBtn.clicked.connect(self.play)
        self.linkBtn.triggered.connect(self.toggleLink)
        self.linkBtn.setShortcuts([QKeySequence('Shift+X'), QKeySequence(Qt.Key_Home)])
        self.delLinkBtn.triggered.connect(self.deleteLink)
        self.targetCommentBtn.triggered.connect(self.getTargetComment)
        self.frameCommentBtn.triggered.connect(self.getFrameComment)
        self.clearGridBtn.triggered.connect(self.clearGridData)
        self.editSpeciesBtn.triggered.connect(self.editSpecies)
        self.actionMatchThreshold.triggered.connect(self.setMatchThreshold)
        self.actionAbout.triggered.connect(self.showAbout)
        self.actionShortcuts.triggered.connect(self.showShortcuts)
        self.lastFrameBtn.clicked.connect(self.goToLastFrame)
        # the navigation buttons do what the arrow keys do
        self.firstBtn.clicked.connect(lambda: self.goToIndex(self.imageSlider.minimum()))
        self.prevSampleBtn.clicked.connect(lambda: self.stepFrame(-1, False))
        self.prevFrameBtn.clicked.connect(lambda: self.stepFrame(-1, True))
        self.nextFrameBtn.clicked.connect(lambda: self.stepFrame(1, True))
        self.nextSampleBtn.clicked.connect(lambda: self.stepFrame(1, False))
        self.lastBtn.clicked.connect(lambda: self.goToIndex(self.imageSlider.maximum()))
        
        # docking widgets
        # the docks can be closed: the View menu opens them again (its entries are disabled for docks that can't be closed)
        dockFeatures=QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetFloatable | QDockWidget.DockWidgetFeature.DockWidgetMovable
        self.metadataDockWidget.setFeatures(dockFeatures)
        scroll=QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(self.metadataDockWidget.widget())
        self.metadataDockWidget.setWidget(scroll)
        self.metadataDockWidget.hide()
        self.metadataDockWidget.toggleViewAction().setEnabled(False)
        self.speciesDockWidget.setFeatures(dockFeatures)
        self.speciesDockWidget.hide()
        # species buttons next to the left image, Measurements panel next to the right one
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.speciesDockWidget)
        self.measurementsDock=measurementsdock.MeasurementsDock(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.measurementsDock)
        self.measurementsDock.setFeatures(dockFeatures)
        self.measurementsDock.goToTarget.connect(self.showMeasurement)
        self.measurementsDock.linkRequested.connect(self.linkFromTable)
        self.measurementsDock.fishRenamed.connect(self.refreshObservationLabels)
        self.measurementsDock.fishRenamed.connect(self.renameMeasureChip)
        self.measurementsDock.deleteRequested.connect(self.deleteMeasurements)
        self.measurementsDock.table.passKey.connect(lambda event: self.__keyPressEvent(self.measurementsDock.table, event))
        self.recordBtn.toggled.connect(self.measurementsDock.setDeletionEnabled)
        # the ticks of the timeline follow the measurements
        self.measurementsDock.refreshed.connect(self.updateTimelineMarks)
        # and the calibration says how many lengths were computed with it
        self.measurementsDock.refreshed.connect(self.updateCalibrationChip)
        self.measurementsDock.hide()
        self.tracksDock=tracksdock.TracksDock(self)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.tracksDock)
        self.tracksDock.hide()
        self.measurementsDock.refreshed.connect(self.tracksDock.reload)
        self.menuAnnotate.addSeparator()
        self.menuAnnotate.addAction(self.tracksDock.toggleViewAction())
        # the species buttons keep their size at the top of their tab: the ones without a species are hidden (setupSpcBtns)
        self.verticalLayout_3.addStretch(1)
        self.verticalLayout_7.addStretch(1)
        self.showSpeciesButtons(0)
        # View menu: show or hide the docks
        self.menuView.addSeparator()
        for dock in [self.speciesDockWidget, self.metadataDockWidget, self.measurementsDock]:
            self.menuView.addAction(dock.toggleViewAction())

        for action in [self.labelCheck, self.showDataCheck, self.closeupCheck]:
            action.toggled.connect(self.checkBoxAction)
        self.metadataCheckBox.stateChanged.connect(self.checkBoxAction)

        self.metadataStickyBox.stateChanged.connect(self.clearMetadataSelections)
        # camera view: Mono and Stereo are an exclusive pair of actions
        self.stereoRadio.setChecked(True)# default state - remeber?
        self.monoRadio.triggered.connect(self.cameraViewAction)
        self.stereoRadio.triggered.connect(self.cameraViewAction)
        # the guided fish marking follows these buttons
        for btn in [self.recordBtn, self.measureBtn, self.trainBtn, self.stereoRadio]:
            btn.toggled.connect(self.updateFishGuide)
        for btn in [self.recordBtn, self.stereoRadio]:
            btn.toggled.connect(self.updateEpipolar)
        # while recording the sample step takes priority over speed in a narrow navigation bar
        self.recordBtn.toggled.connect(self.fitNavBar)

        # grid cehckbox
        self.gridCheck.toggled.connect(self.gridBoxAction)
        
        #  connect the GUI signals and slots
        self.actionExit.triggered.connect(self.close)
        # the triggered signal passes its checked state: loadDeployment's argument is a folder
        self.actionLoad.triggered.connect(lambda: self.loadDeployment())
        self.actionLoadOther.triggered.connect(lambda: self.loadDeployment(askProject=True))
        self.actionCalibration.triggered.connect(lambda: self.changeCalibration())
        self.actionProfiles.triggered.connect(self.setupProfiles)
        self.actionGUI_settings.triggered.connect(self.getGuiSettings)
        self.actionGrid_setup.triggered.connect(self.getGridSetup)
        self.actionSet_Active_Profiles.triggered.connect(self.setActiveProfiles)
        self.actionImport_Export_Profiles.triggered.connect(self.importExportProfiles)
        self.actionCreate_New_Project.triggered.connect(self.createNewProject)
        self.actionviewApplicationDB.triggered.connect(self.viewApplicationDB)
        self.actionedit_DB_tables.triggered.connect(self.directEditDBTables)
        self.actionAnnotator=QAction('Annotator...', self)
        self.actionAnnotator.triggered.connect(self.setAnnotator)
        self.menuSettings.addAction(self.actionAnnotator)
        self.recordBtn.toggled.connect(lambda recording: self.actionAnnotator.setEnabled(not recording))
        self.playSpeedSlider.valueChanged.connect(self.speedSet)
        # the fps box and the slider follow each other
        self.playSpeedSlider.valueChanged.connect(self.playSpeedBox.setValue)
        self.playSpeedBox.valueChanged.connect(self.playSpeedSlider.setValue)
        self.imageSlider.valueChanged.connect( self.__changeImage)
        self.imageSlider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        

        self.adjLeftBtn.clicked.connect(self.showAdjustmentsDialog)
        self.adjRightBtn.clicked.connect(self.showAdjustmentsDialog)
        self.gvLeft.adjustmentDialog.applyToBothCameras.connect(self.gvRight.imageAdjusted)
        self.gvRight.adjustmentDialog.applyToBothCameras.connect(self.gvLeft.imageAdjusted)

        for obj in [self.gvLeft, self.gvRight]:
            obj.adjustmentDialog.pbApplyBoth.show()
            #signals
            obj.mousePress.connect(self.imageClick)
            obj.mouseRelease.connect(self.imageUnClick)
            obj.mouseWheel.connect(self.myWheelEvent)
            obj.mouseMove.connect(self.mouseInWidget)
            obj.keyPress.connect(self.__keyPressEvent)
            obj.keyRelease.connect(self.__keyReleaseEvent)
            # settings
            obj.setSelectionRadius(8)
            obj.autoWheelZoom=False
            obj.doSelections=False
            obj.selectAddKey=None
            obj.panKey=None
            obj.rubberBandKey=None
            obj.image.keepEnhanced=True
            # Space pans while recording; hidden scroll bars leave more room for the images.
            obj.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            obj.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            obj.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        # the welcome page opens a deployment, from its button or from the list of the last ones
        self.welcomePage.openRequested.connect(self.actionLoad.trigger)
        self.welcomePage.recentRequested.connect(self.loadDeployment)

        #  restore the application state
        self.appSettings = QSettings('afsc.noaa.gov', 'Sebastes')
        self.annotator=str(self.appSettings.value('annotator', '') or '').strip() or None
        # View > Epipolar Hints is remembered
        self.epipolarCheck.setChecked(strtobool(self.appSettings.value('epipolarhints', 'true')))
        self.epipolarCheck.toggled.connect(self.epipolarToggled)
        #  The window geometry and the places of the docks are saved when SEBASTES closes (closeEvent), together with
        #  LAYOUT_VERSION: a layout saved by a version of the window that is laid out differently is ignored.
        self.layoutRestored=False
        try:
            savedVersion=int(self.appSettings.value('layoutVersion', 0))
        except (TypeError, ValueError):
            savedVersion=0
        geometry=self.appSettings.value('geometry') if savedVersion==LAYOUT_VERSION else None
        if geometry is None or not self.restoreGeometry(geometry):
            position = self.appSettings.value('winposition', QPoint(10,10))
            size = self.appSettings.value('winsize', QSize(940,646))
            self.move(position)
            self.resize(size)
        #  The monitor the window was on may be gone, or the screen smaller: keep the window on a screen.
        self.keepOnScreen()
        state=self.appSettings.value('windowState') if savedVersion==LAYOUT_VERSION else None
        if state is not None:
            self.layoutRestored=self.restoreState(state, LAYOUT_VERSION)
        # the docks open when they are needed (a deployment is loaded, Record is pressed) and the toolbar can't be closed
        for dock in [self.speciesDockWidget, self.metadataDockWidget, self.measurementsDock, self.tracksDock]:
            dock.hide()
        self.mainToolBar.show()

        self.__dataDir = self.appSettings.value('self.dataPath', QDir.home().path())
        self.__copyImageDir = self.appSettings.value('copyimagedir', QDir.home().path())
        try:
            sample_rate=int(self.appSettings.value('samplerate', 10))
            sample_rate=str(sample_rate)
        except:
            sample_rate='1'
        self.sampleRateEdit.setText(sample_rate)
        self.closeupWinSize= int(self.appSettings.value('closeupwinsize', '50'))
        # other gui settings
        self.guiSettings={}
        self.guiSettings.update({'MeasureLineWidth':int(self.appSettings.value('MeasureLineWidth', 1))})
        self.guiSettings.update({'MeasureLineTailLength':int(self.appSettings.value('MeasureLineTailLength', 40))})
        self.guiSettings.update({'TargetLineColor':self.rgbStr2Lists(self.appSettings.value('TargetLineColor', '255,255,0'))})
        self.guiSettings.update({'SceneColor':self.rgbStr2Lists(self.appSettings.value('SceneColor', '255,0,0'))})
        self.guiSettings.update({'BoxLineThickness':int(self.appSettings.value('BoxLineThickness', 1))})
        self.guiSettings.update({'LabelTextSize':int(self.appSettings.value('LabelTextSize', 12))})
        self.guiSettings.update({'LabelSpeciesParam':int(self.appSettings.value('LabelSpeciesParam', 0))})
        self.guiSettings.update({'ShowClassOnLabel':self.appSettings.value('ShowClassOnLabel', 'false')})
        self.guiSettings.update({'DefaultMetadataSelection':self.appSettings.value('DefaultMetadataSelection','clear')})
        self.guiSettings.update({'PlaybackSpeedAdjust':self.appSettings.value('PlaybackSpeedAdjust',1.)})
        self.gridSetup={}
        self.gridSetup.update({'GridLineThickness':int(self.appSettings.value('GridLineThickness', 1))})
        self.gridSetup.update({'MeasureLineTailLength':int(self.appSettings.value('MeasureLineTailLength', 40))})
        self.gridSetup.update({'GridLineColor':self.rgbStr2Lists(self.appSettings.value('GridLineColor', '255,255,0'))})
        self.gridSetup.update({'CellLineColor':self.rgbStr2Lists(self.appSettings.value('CellLineColor', '255,0,0'))})
        self.gridSetup.update({'RandomizeCell':strtobool(self.appSettings.value('RandomizeCell', 'True'))})
        self.gridSetup.update({'PersistentGrid':strtobool(self.appSettings.value('PersistentGrid', 'False'))})
        self.gridSetup.update({'CellBoundary':strtobool(self.appSettings.value('CellBoundary', 'False'))})
        self.gridSetup.update({'GridSize':self.appSettings.value('GridSize', '2x2')})
        self.gridSetup.update({'GridLineStyle':self.appSettings.value('GridLineStyle','_')})
        
        #reoccuring dialogs
        
        self.stereoComp=pyStereoComp.pyStereoComp()
        self.closeup=closeupdlg.CloseupDlg()
        self.closeup.setWindowFlags(Qt.WindowStaysOnTopHint)
        self.closeup.closeWindowEvent.connect(self.uncheckCloseupWindowBox)
        position = self.appSettings.value('zoomwinposition', QPoint(10,10))
        self.spcSelDlg=speciesgroupdlg.SpeciesGroupDlg(self)
        


        # first run: create the db folder files from the templates in schema/
        self.createMissingDBFiles()
        # open and load up prfile db
        if not QFile('../db/Application.db').exists():
            QMessageBox.warning(self, "ERROR", 'The "Application.db" file is not in its expected location (SEBASTES/db folder).  Something is not right with the file setup.')
        else:
            self.appDB = dbConnection.dbConnection('../db/Application.db', '', '', label='appDB', driver="QSQLITE")
            try:
                self.appDB.dbOpen()
            except:
                self.showError()
        # do some stuff to gv viewer
        self.gvLeft.disableContextMenu()
        self.gvRight.disableContextMenu()
        # disable buttons at start
        for widget in self.recordEnableWidgets:
            widget.setEnabled(False)
            self.recordBtn.setEnabled(False)
            
        # setup measurement box
        self.measurementBox.addItems(['length', 'width', 'chela_width'])
        self.measurementBox.setCurrentIndex(0)
        #  start a timer event to load the help image
        self.__helpTimer = QTimer(self)
        self.__helpTimer.setSingleShot(True)
        self.__helpTimer.start(500)
        self.__helpTimer.timeout.connect(self.showHelpImage)

        self.playTimer = QTimer(self)
        # the default timer of Windows ticks every 15.6 ms: 30 frames per second were drawn as 21
        self.playTimer.setTimerType(Qt.TimerType.PreciseTimer)
        self.playTimer.timeout.connect(self.moveSlider)
        self.playClock=QElapsedTimer()
        self.playLastIndex=None
        self.speedSet()

        # the icons and the style sheets of the Record and Play buttons follow the light / dark theme
        theme.notifier.changed.connect(self.refreshTheme)
        self.refreshTheme()
        self.updateDeploymentLabel()
        self.updateMeasureWidgets()
        # the second row of the navigation bar gives up controls when the window is narrow: see fitNavBar
        self.showWelcome()
        self.spacePanActive=False
        self.spaceViewingAction=None
        self.recordBtn.toggled.connect(self.stopSpacePan)
        # a press on one of these gives the keys back to the image: what is typed in a field stops there
        self.keysToImageWidgets=(self.spcButtons+self.radioBtnTags1+self.radioBtnTags2+self.radioBtnTags3+self.metadataCheckBoxes
                +[self.metadataStickyBox, self.metadataCheckBox, self.measurementBox, self.speciesTabWidget.tabBar(),
                  self.imageSlider, self.playSpeedSlider, self.menuBar, self.adjLeftBtn, self.adjRightBtn]
                +self.mainToolBar.findChildren(QAbstractButton)+self.navBar.findChildren(QAbstractButton))
        # Observe releases and focus changes even if the pointer moves to the other image or a control.
        QApplication.instance().installEventFilter(self)

    ######################0. WINDOW LAYOUT################################

    def setupCameraPanel(self):
        self.cameraWindow=CameraPanelWindow(self, Qt.WindowType.Window)
        self.cameraWindow.setWindowTitle('SEBASTES — Camera views')
        self.cameraWindow.dockRequested.connect(self.dockCameras)
        for action in (self.recordBtn, self.measureBtn, self.linkBtn, self.labelCheck,
                       self.actionShortcuts, self.actionLoad, self.actionExit):
            self.cameraWindow.addAction(action)

        self.cameraPanelAction=QAction('Detach camera panel', self)
        self.cameraPanelAction.triggered.connect(self.toggleCameraPanel)
        self.menuView.addAction(self.cameraPanelAction)
        self.detachedCameraPage=QWidget()
        layout=QVBoxLayout(self.detachedCameraPage)
        layout.addStretch()
        layout.addWidget(QLabel('The camera views are in a separate window.'), alignment=Qt.AlignmentFlag.AlignHCenter)
        attachButton=QPushButton('Dock camera panel')
        attachButton.clicked.connect(self.dockCameras)
        layout.addWidget(attachButton, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
        self.imageStack.addWidget(self.detachedCameraPage)

        cameraStatusBar=self.cameraWindow.statusBar()
        self.cameraFrameStatus=QLabel()
        cameraStatusBar.addPermanentWidget(self.cameraFrameStatus)
        self.statusBar.messageChanged.connect(cameraStatusBar.showMessage)
        # a menu entry under the pointer or a timed message clears the status bar: show the prompt again. Connected
        # after the camera window's bar, which would otherwise get the empty text last
        self.statusBar.messageChanged.connect(lambda text: self.updateFishGuide()
                if not text and (self.fishGuideActive() or self.tracksDock and self.tracksDock.drawing) else None)
        self.cameraResizeTimer=QTimer(self)
        self.cameraResizeTimer.setSingleShot(True)
        self.cameraResizeTimer.timeout.connect(lambda: self.fitCameraViews(onlyUnzoomed=True))

    def setupCameraShortcuts(self, window):
        # Keep the shortcuts local to each window so that text fields retain normal typing and undo.
        for number in range(1, 10):
            speciesKey=QShortcut(QKeySequence(str(number)), window)
            speciesKey.setAutoRepeat(False)
            speciesKey.activated.connect(lambda number=number: self.selectSpeciesByKey(number))
        playKey=QShortcut(QKeySequence(Qt.Key.Key_Space), window)
        playKey.setAutoRepeat(False)
        playKey.setEnabled(self.playBtn.isEnabled())
        playKey.activated.connect(self.playBtn.click)
        undoKey=QShortcut(QKeySequence('Ctrl+Z'), window)
        undoKey.setAutoRepeat(False)
        undoKey.setEnabled(self.recordBtn.isChecked())
        undoKey.activated.connect(self.undoLastMark)
        self.recordBtn.toggled.connect(undoKey.setEnabled)
        if window is self.cameraWindow:
            # Frame navigation also works when the detached window itself has focus.
            for key, direction in (('Left', -1), ('Right', 1)):
                for prefix, oneFrame in (('', False), ('Ctrl+', True)):
                    navigationKey=QShortcut(QKeySequence(prefix+key), window)
                    navigationKey.activated.connect(lambda d=direction, single=oneFrame: self.stepFrame(d, single))
        return playKey

    def toggleCameraPanel(self):
        if self.cameraWindow.centralWidget() is self.viewPage:
            self.dockCameras()
            return
        if self.noLoad:
            return

        self.imageStack.setCurrentWidget(self.detachedCameraPage)
        self.imageStack.removeWidget(self.viewPage)
        self.cameraWindow.setCentralWidget(self.viewPage)
        mainScreen=self.screen()
        screen=next((screen for screen in QGuiApplication.screens() if screen!=mainScreen), mainScreen)
        if screen is not None:
            self.cameraWindow.setScreen(screen)
            bounds=screen.availableGeometry()
            size=QSize(round(bounds.width()*0.85), round(bounds.height()*0.8))
            geometry=QRect(QPoint(), size)
            geometry.moveCenter(bounds.center())
            self.cameraWindow.setGeometry(geometry)
        self.cameraPanelAction.setText('Dock camera panel')
        self.updateDetachedCameraStatus()
        self.cameraWindow.showNormal()
        self.viewPage.show()
        self.cameraResizeTimer.start(0)
        self.cameraWindow.activateWindow()
        (self.gvLeft if not self.frameLeft.isHidden() else self.gvRight).setFocus()

    def dockCameras(self):
        if self.cameraWindow.centralWidget() is not self.viewPage:
            return
        self.cameraWindow.hide()
        self.cameraWindow.takeCentralWidget()
        self.imageStack.insertWidget(0, self.viewPage)
        self.cameraPanelAction.setText('Detach camera panel')
        if not self.noLoad:
            self.showViews()
            self.cameraResizeTimer.start(0)

    def updateDetachedCameraStatus(self):
        if self.cameraWindow.centralWidget() is self.viewPage:
            self.cameraFrameStatus.setText(f'{self.modeLabel.text()}   ·   Frame {self.frameText()}')

    def keepOnScreen(self):
        '''
        keepOnScreen moves and shrinks the window so that it is inside the screen it is on. Valid positions on secondary
        monitors, including negative coordinates, are kept. If that monitor was disconnected, the primary screen is used.
        '''
        if self.isMaximized() or self.isFullScreen():
            return
        position = self.pos()
        size = self.size()
        screenObj = QGuiApplication.screenAt(position) or QGuiApplication.primaryScreen()
        screenGeometry = screenObj.availableGeometry()
        #  Leave room for the window frame and title bar, and exclude the taskbar.
        size.setWidth(max(1, min(size.width(), screenGeometry.width() - 50)))
        size.setHeight(max(1, min(size.height(), screenGeometry.height() - 50)))
        position.setX(max(screenGeometry.left(), min(position.x(),
            screenGeometry.right() - size.width() - 49)))
        position.setY(max(screenGeometry.top(), min(position.y(),
            screenGeometry.bottom() - size.height() - 49)))
        #  now move and resize the window
        self.move(position)
        self.resize(size)

    def setupToolBar(self):
        '''
        setupToolBar builds the main toolbar. Most buttons are tool buttons on the actions of the menus, so a menu item
        and its button share text, icon, enabled and checked state. A button is hidden through the toolbar action that
        addWidget returns (self.toolbarAction), not through the menu action: the menu item stays, disabled.
        '''
        bar=QToolBar('Main toolbar', self)
        bar.setObjectName('mainToolBar')
        bar.setMovable(False)
        bar.setFloatable(False)
        bar.setIconSize(QSize(20, 20))
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        self.mainToolBar=bar
        self.toolbarAction={}

        def toolButton(action, parent):
            button=QToolButton(parent)
            button.setDefaultAction(action)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setIconSize(bar.iconSize())
            button.setAutoRaise(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            return button

        def addTool(action):
            self.toolbarAction[action]=bar.addWidget(toolButton(action, bar))

        bar.addAction(self.actionLoad)
        bar.addSeparator()
        # Record has an action of its own in the toolbar, kept in step with the menu action: while recording the
        # button is filled red and needs a white icon, which would be invisible in the menu
        self.recordToolAction=QAction(self)
        self.recordToolAction.setCheckable(True)
        self.recordToolAction.setText(self.recordBtn.text())
        self.recordToolAction.setToolTip(self.recordBtn.toolTip())
        self.recordBtn.toggled.connect(self.recordToolAction.setChecked)
        self.recordBtn.changed.connect(lambda: self.recordToolAction.setEnabled(self.recordBtn.isEnabled()))
        self.recordToolAction.triggered.connect(self.recordBtn.trigger)
        bar.addAction(self.recordToolAction)
        bar.addSeparator()
        # Mono and Stereo are one exclusive choice, drawn as two joined buttons
        modeGroup=QActionGroup(self)
        modeGroup.addAction(self.monoRadio)
        modeGroup.addAction(self.stereoRadio)
        modeBox=QWidget(bar)
        row=QHBoxLayout(modeBox)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        for action, position in [(self.monoRadio, 'first'), (self.stereoRadio, 'last')]:
            button=toolButton(action, modeBox)
            button.setProperty('segment', position)
            row.addWidget(button)
        bar.addWidget(modeBox)
        bar.addSeparator()
        addTool(self.measureBtn)
        self.measurementBox=QComboBox(bar)
        self.measurementBox.setToolTip('Measurement type')
        self.measurementBox.setMinimumWidth(110)
        self.measurementBox.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.toolbarAction[self.measurementBox]=bar.addWidget(self.measurementBox)
        bar.addSeparator()
        addTool(self.linkBtn)
        addTool(self.delLinkBtn)
        addTool(self.editSpeciesBtn)
        # the selected target: "Target: 3"
        self.targetBox=QWidget(bar)
        self.targetBox.setToolTip('Frame and target of the linked observation')
        row=QHBoxLayout(self.targetBox)
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(4)
        self.label_4=QLabel('Link:', self.targetBox)
        self.targetLinkLabel=QLabel('', self.targetBox)
        self.targetLinkLabel.setMinimumWidth(24)
        boldFont=self.targetLinkLabel.font()
        boldFont.setBold(True)
        self.targetLinkLabel.setFont(boldFont)
        row.addWidget(self.label_4)
        row.addWidget(self.targetLinkLabel)
        self.toolbarAction[self.targetBox]=bar.addWidget(self.targetBox)
        bar.addSeparator()
        bar.addAction(self.targetCommentBtn)
        bar.addAction(self.frameCommentBtn)
        bar.addSeparator()
        bar.addAction(self.labelCheck)
        bar.addAction(self.closeupCheck)
        bar.addAction(self.showDataCheck)

    def setupStatusBar(self):
        '''
        setupStatusBar puts the mode, the annotator, the calibration and the deployment at the right of the status bar. Messages
        (the guided fish marking uses them) stay at the left. A measurement quality chip (QLabel#measureChip) goes
        in front of the mode label: self.statusBar.insertPermanentWidget(0, chip).
        '''
        bar=self.statusBar
        self.modeLabel=QLabel()
        self.modeLabel.setContentsMargins(10, 0, 10, 0)
        # the annotator's name is read back by writeFrameData, so it has a label of its own
        self.annotatorBox=QWidget()
        row=QHBoxLayout(self.annotatorBox)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(4)
        row.addWidget(QLabel('Annotator:'))
        self.annotatorLabel=QLabel()
        self.annotatorLabel.setObjectName('annotatorLabel')
        self.annotatorLabel.setStyleSheet('color: palette(window-text);')
        row.addWidget(self.annotatorLabel)
        self.deploymentBox=QLabel()
        self.deploymentBox.setObjectName('deploymentBox')
        self.deploymentBox.setContentsMargins(10, 0, 10, 0)
        self.deploymentBox.setStyleSheet('color: palette(window-text);')
        # the calibration of the deployment; a click chooses another one
        self.calibrationChip=QToolButton()
        self.calibrationChip.setObjectName('calibrationChip')
        # no icon: without this the button keeps the height of one, and the status bar grows when it appears
        self.calibrationChip.setIconSize(QSize(1, 1))
        self.calibrationChip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.calibrationChip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.calibrationChip.clicked.connect(lambda: self.changeCalibration())
        self.calibrationChip.hide()
        for widget in [self.modeLabel, self.annotatorBox, self.calibrationChip, self.deploymentBox]:
            bar.addPermanentWidget(widget)
        # how good the last measurement is: hidden until the first one of the session (showMeasureChip)
        self.measureChip=QLabel()
        self.measureChip.setObjectName('measureChip')
        self.measureChip.setProperty('level', 'ok')
        self.measureChip.hide()
        # the fish and figures of a length in the chip, to show it again when a link renames the fish
        self.chipLine=None
        bar.insertPermanentWidget(0, self.measureChip)
        self.recordBtn.toggled.connect(self.updateStatusMode)
        self.trainBtn.toggled.connect(self.updateStatusMode)

    def statusMessageRoom(self):
        '''
        statusMessageRoom is the width (px) the status bar leaves for a message: what the widgets at its right don't take,
        with 6 px between them and 24 for the size grip, the margins and the last letter.
        '''
        taken=sum(widget.sizeHint().width()+6 for widget in [self.measureChip, self.modeLabel, self.annotatorBox, self.calibrationChip, self.deploymentBox]
                  if not widget.isHidden())
        return self.statusBar.width()-taken-24

    def updateStatusMode(self, *args):
        '''
        updateStatusMode shows in the status bar whether we are viewing or recording.
        '''
        recording=self.recordBtn.isChecked()
        if recording:
            text='\u25cf Recording'
            if self.trainBtn.isChecked():
                text+=' (training set)'
            self.modeLabel.setStyleSheet('color: '+theme.colors()['recordSoft']+'; font-weight: 600;')
        else:
            text='Drawing tracks' if self.tracksDock and self.tracksDock.drawing else 'Viewing'
            self.modeLabel.setStyleSheet('')
        self.modeLabel.setText(text)
        self.annotatorBox.setVisible(recording)
        self.updateDetachedCameraStatus()

    def updateDeploymentLabel(self):
        '''
        updateDeploymentLabel shows the project and deployment in the window title and in the status bar.
        '''
        if self.deployment:
            name=self.activeProject+': '+self.deployment
            self.deploymentBox.setText(name)
            self.deploymentBox.setToolTip(getattr(self, 'deploymentPath', ''))
            self.setWindowTitle('SEBASTES \u2014 '+name)
        else:
            self.deploymentBox.setText('No deployment loaded')
            self.deploymentBox.setToolTip('')
            self.setWindowTitle('SEBASTES')
        self.updateCalibrationChip()

    def updateCalibrationChip(self):
        '''
        updateCalibrationChip shows in the status bar the calibration of the deployment that is open.
        '''
        if not getattr(self, 'deployment', None) or self.dataDB is None or self.oneCamera:
            self.calibrationChip.hide()
            return
        level='ok'
        if self.calibrationName:
            tip=self.calibrationName
            if os.path.isfile(self.dataPath+self.calibrationName):
                tip+='\nCopied in the data folder of the deployment.'
            tip+='\nClick to use another one.'
            query=dbConnection.execute(self.dataDB.db, 'SELECT COUNT(*), TOTAL(calibration IS ?) FROM lines WHERE deployment_id=?',
                                       (self.calibrationName, self.deployment))
            query.next()
            total, computed=int(query.value(0)), int(query.value(1))
            query.finish()
            if computed<total:
                tip+=('\n%d of the %d lengths %s computed with it.' % (computed, total, 'was' if computed==1 else 'were') if total>1
                      else '\nThe saved length was not computed with it.')
        elif self.missingCalibration:
            level='missing'
            text='Calibration missing'
            tip=self.missingCalibration+" couldn't be loaded.\nClick to use another one."
        else:
            text='No calibration'
            tip='This deployment has no stereo calibration.\nClick to choose one.'
        self.calibrationChip.setToolTip(tip)
        theme.setChipLevel(self.calibrationChip, level)
        self.calibrationChip.show()
        if self.calibrationName:
            self.fitCalibrationChip()
        else:
            self.calibrationChip.setText(text)

    def fitCalibrationChip(self):
        '''
        fitCalibrationChip writes the name of the calibration in the status bar, in what the other widgets and the longest
        prompt of the guided marking leave: with little room the name goes alone, elided in the middle, and with less than
        a name needs only "Cal.", which has it in its tooltip.
        '''
        chip=self.calibrationChip
        if not self.calibrationName or chip.isHidden():
            return
        metrics=chip.fontMetrics()
        prompt=max(self.statusBar.fontMetrics().horizontalAdvance(text) for text in FISH_PROMPTS)
        # without the chip, which this changes: only its padding and border (theme.py) and the two spaces Qt adds
        room=self.statusMessageRoom()+chip.sizeHint().width()-14-2*metrics.horizontalAdvance(' ')-prompt
        if room<CALIBRATION_MIN_WIDTH:
            chip.setText('Cal.')
            return
        prefix='Calibration: ' if room>=CALIBRATION_WIDTH else ''
        width=min(CALIBRATION_WIDTH, room)-metrics.horizontalAdvance(prefix)
        name=metrics.elidedText(self.calibrationName, Qt.TextElideMode.ElideMiddle, width)
        chip.setText(prefix+name.replace('&', '&&'))

    def refreshTheme(self):
        '''
        refreshTheme sets the icons and the style sheets of the Record and Play buttons for the light or dark
        theme. It runs at start-up and whenever the system theme changes.
        '''
        icon=theme.icon
        self.updateCalibrationChip()
        for action, name in [(self.actionLoad, 'open-folder'), (self.copyBtn, 'copy-images'), (self.labelCheck, 'labels'),
                (self.showDataCheck, 'data-table'), (self.closeupCheck, 'closeup'), (self.gridCheck, 'grid'),
                (self.measureBtn, 'measure'), (self.linkBtn, 'link'), (self.delLinkBtn, 'unlink'), (self.editSpeciesBtn, 'species'),
                (self.targetCommentBtn, 'target-comment'), (self.frameCommentBtn, 'frame-comment'), (self.computeMatchBox, 'auto-match'),
                (self.recomputeBtn, 'recompute'), (self.trainBtn, 'training-set'), (self.clearGridBtn, 'delete'),
                (self.monoRadio, 'mono'), (self.stereoRadio, 'stereo'), (self.epipolarCheck, 'epipolar'), (self.actionShortcuts, 'keyboard'),
                (self.speciesDockWidget.toggleViewAction(), 'species'), (self.metadataDockWidget.toggleViewAction(), 'metadata'),
                (self.measurementsDock.toggleViewAction(), 'measurements'), (self.tracksDock.toggleViewAction(), 'tracks')]:
            action.setIcon(icon(name))
        self.recordBtn.setIcon(icon('record', color='recordSoft', onColor='recordSoft'))
        self.recordToolAction.setIcon(icon('record', color='recordSoft', onColor='#ffffff'))
        for button, name in [(self.firstBtn, 'first'), (self.prevSampleBtn, 'prev-sample'), (self.prevFrameBtn, 'prev-frame'),
                (self.nextFrameBtn, 'next-frame'), (self.nextSampleBtn, 'next-sample'), (self.lastBtn, 'last'),
                (self.lastFrameBtn, 'go-to-last'), (self.adjLeftBtn, 'adjust-image'), (self.adjRightBtn, 'adjust-image')]:
            button.setIcon(icon(name))
        self.mainToolBar.widgetForAction(self.recordToolAction).setStyleSheet(theme.recordButtonStyle())
        self.playBtn.setStyleSheet(theme.playButtonStyle())
        colors=theme.colors()
        self.imageSlider.setMarkColors(colors['warning'], colors['text'], colors['surface'])
        # The epipolar curves follow the theme's accent colour.
        self.updateEpipolar()
        self.updatePlayButton()
        self.updateStatusMode()

    def showTools(self, tools, visible):
        '''
        showTools shows or hides the toolbar buttons of actions and widgets that were put in the toolbar. An action
        hidden here keeps its menu item.
        '''
        for tool in tools:
            self.toolbarAction[tool].setVisible(visible)
        self.updateToolbarSeparators()

    def updateToolbarSeparators(self):
        '''
        updateToolbarSeparators shows a separator only between two groups of visible buttons.
        '''
        haveButton=False
        pending=None
        for action in self.mainToolBar.actions():
            if action.isSeparator():
                action.setVisible(False)
                if haveButton:
                    pending=action
            elif action.isVisible():
                if pending is not None:
                    pending.setVisible(True)
                    pending=None
                haveButton=True

    def updateMeasureWidgets(self):
        # Measure Target and its measurement list are shown only while Measure Target is enabled
        self.showTools(self.measureWidgets, self.measureBtn.isEnabled())

    def setNavEnabled(self, enabled):
        for button in self.navWidgets:
            button.setEnabled(enabled)

    def eventFilter(self, obj, event):
        eventType=event.type()
        views=(self.gvLeft, self.gvRight)
        if eventType == QEvent.Type.MouseButtonPress and obj in self.keysToImageWidgets:
            self.focusImage()
        if eventType in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            if event.key() == Qt.Key_Space:
                imageFocus=isinstance(obj, QWidget) and any(view is obj or view.isAncestorOf(obj) for view in views)
                if eventType == QEvent.Type.KeyRelease and (self.spacePanActive or self.spaceViewingAction is not None):
                    if not event.isAutoRepeat():
                        play=self.spaceViewingAction=='play'
                        self.stopSpacePan()
                        if play:
                            self.playBtn.click()
                    event.accept()
                    return True
                if (imageFocus and not self.noLoad
                        and not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)):
                    if eventType == QEvent.Type.KeyPress and not event.isAutoRepeat():
                        self.tracksDock.overlay.cancel()
                        self.spacePanActive=True
                        for view in views:
                            view.setPanKeyDown(Qt.Key_Space, True)
                        if not self.recordBtn.isChecked():
                            # A tap plays on release, leaving time to recognize a drag or a double-click.
                            self.spaceViewingAction='play'
                    event.accept()
                    return True
        elif (eventType in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and event.button() == Qt.LeftButton
                and (self.spacePanActive or self.spaceViewingAction is not None)):
            for view in views:
                if obj is view.viewport():
                    if eventType == QEvent.Type.MouseButtonDblClick:
                        if self.spaceViewingAction is not None:
                            self.spaceViewingAction='fit'
                        self.fitCameraViews()
                    elif self.spacePanActive:
                        if self.spaceViewingAction=='play':
                            self.spaceViewingAction='pan'  # used with the mouse: not a tap
                        break  # let the viewer start a pan drag
                    view.suppressPanRelease=True
                    event.accept()
                    return True
        elif eventType == QEvent.Type.FocusIn and (self.spacePanActive or self.spaceViewingAction is not None):
            if isinstance(obj, QWidget) and any(view is obj or view.isAncestorOf(obj) for view in views):
                if self.spacePanActive:
                    for view in views:
                        view.setPanKeyDown(Qt.Key_Space, True)
            else:
                self.stopSpacePan()
        elif obj in (self, self.cameraWindow) and eventType == QEvent.Type.WindowDeactivate:
            self.stopSpacePan()
            for view in views:
                view.cancelPan()
        # the sample and speed controls give way when the navigation bar gets narrow
        if obj is self.navBar and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.fitNavBar()
        elif obj is self.playBtn and event.type()==QEvent.Type.EnabledChange:
            self.playKey.setEnabled(self.playBtn.isEnabled())
            self.detachedPlayKey.setEnabled(self.playBtn.isEnabled())
        elif obj is self.statusBar and eventType in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self.fitCalibrationChip()
        elif obj in views and eventType==QEvent.Type.Resize:
            self.cameraResizeTimer.start(0)
        return QMainWindow.eventFilter(self, obj, event)

    def stopSpacePan(self):
        self.spacePanActive=False
        self.spaceViewingAction=None
        for view in (self.gvLeft, self.gvRight):
            view.setPanKeyDown(Qt.Key_Space, False)

    def fitNavBar(self):
        '''
        fitNavBar makes the second row of the navigation bar fit its width. When it is too narrow it gives up controls,
        the least needed first, until the rest fits: the speed slider (the speed stays in its box), the time of the
        frame, the offset of the sample step and then the sample step, or the speed while recording (the sample
        step is what the arrow keys use). The controls come back when the bar is wide enough
        again. Their minimum width is 1 in the layout, so the window can be made narrow.
        '''
        margins=self.navLayout.contentsMargins()
        room=self.navBar.width()-margins.left()-margins.right()
        row=[self.firstBtn, self.prevSampleBtn, self.prevFrameBtn, self.playBtn, self.nextFrameBtn, self.nextSampleBtn, self.lastBtn,
             self.lastFrameBtn, self.frameInfo, self.sampleBox, self.speedBox]
        for stage in range(5):
            self.playSpeedSlider.setVisible(stage<1)
            self.timeLabel.setVisible(stage<2 and self.videoMode)
            self.rateOffsetEdit.setVisible(stage<3)
            self.offsetLabel.setText('frames, offset' if stage<3 else 'frames')
            recording=self.recordBtn.isChecked()
            self.sampleBox.setVisible(stage<4 or recording)
            self.speedBox.setVisible(stage<4 or not recording)
            shown=[widget for widget in row if not widget.isHidden()]
            # the widgets and the two stretches that centre the frame number, one spacing between neighbours
            needed=sum(widget.sizeHint().width() for widget in shown)+self.navRow.spacing()*(len(shown)+1)+4
            if needed<=room:
                break

    def updateTimeLabel(self, frame=None):
        '''
        updateTimeLabel shows the time of the frame in the video: hours, minutes, seconds and hundredths of a second.
        Still images have no time.
        '''
        video=self.videoSources.get(getattr(self, 'LPath', None)) if self.videoMode else None
        if video is None or not video.fps or frame is None or self.noLoad:
            self.timeLabel.setText('')
            return
        hundredths=int(frame*100/video.fps)
        seconds, hundredths=divmod(hundredths, 100)
        minutes, seconds=divmod(seconds, 60)
        hours, minutes=divmod(minutes, 60)
        self.timeLabel.setText('%02d:%02d:%02d.%02d' % (hours, minutes, seconds, hundredths))

    def updateTimelineMarks(self):
        '''
        updateTimelineMarks puts the ticks on the timeline: a tall one at each frame with a measurement, a short one at
        the frames that have targets only. It only reads the data database.
        '''
        measured=[]
        counted=[]
        if self.dataDB is not None and self.deployment is not None and not self.noLoad:
            frames=self.leftImageFrames
            for table, marks in [('lines', measured), ('targets', counted)]:
                query=self.dataDB.dbQuery("SELECT DISTINCT frame_number FROM "+table+" WHERE deployment_id='"+sqlQuote(self.deployment)+"'")
                for frame, in query:
                    # the frames are sorted: the position of a frame number is its slider position
                    index=bisect.bisect_left(frames, int(frame)) if frame is not None else len(frames)
                    if index<len(frames) and frames[index]==int(frame):
                        marks.append(index)
        self.imageSlider.setMarks(measured, counted)

    def showWelcome(self):
        '''
        showWelcome shows the welcome page in place of the images and the playback bar. It is what SEBASTES looks like
        until a deployment is loaded.
        '''
        self.dockCameras()
        self.cameraPanelAction.setEnabled(False)
        self.welcomePage.setRecent(self.recentDeployments())
        self.imageStack.setCurrentWidget(self.welcomePage)
        self.navBar.hide()

    def showViews(self):
        '''
        showViews shows the two images and the playback bar, in the size they have to fill, in place of the welcome page.
        '''
        page=self.detachedCameraPage if self.cameraWindow.centralWidget() is self.viewPage else self.viewPage
        self.imageStack.setCurrentWidget(page)
        self.cameraPanelAction.setEnabled(True)
        self.navBar.show()
        self.centralWidget().layout().activate()

    def recentDeployments(self):
        '''
        recentDeployments returns the folders of the deployments opened last, the newest first. Folders that are not
        there any more are left out (they stay in the settings: a disk that is not connected now may be next time).
        '''
        return [folder for folder in self.storedRecentDeployments() if os.path.isdir(folder)]

    def storedRecentDeployments(self):
        try:
            folders=json.loads(self.appSettings.value('recentdeployments', '[]'))
        except (TypeError, ValueError):
            return []
        return [folder for folder in folders if isinstance(folder, str)] if isinstance(folders, list) else []

    def addRecentDeployment(self, folder):
        '''
        addRecentDeployment puts a deployment that was opened first in the list of the last ones (at most RECENT_DEPLOYMENTS).
        '''
        same=lambda a, b: os.path.normcase(os.path.normpath(a))==os.path.normcase(os.path.normpath(b))
        folders=[folder]+[other for other in self.storedRecentDeployments() if not same(other, folder)]
        self.appSettings.setValue('recentdeployments', json.dumps(folders[:RECENT_DEPLOYMENTS]))

    def updatePlayButton(self):
        # the button says what it does next
        if self.playBtn.isChecked():
            self.playBtn.setText('Pause')
            self.playBtn.setIcon(theme.icon('pause'))
        else:
            self.playBtn.setText('Play')
            self.playBtn.setIcon(theme.icon('play', color='accentText'))

    def setMatchThreshold(self):
        # the threshold is kept in a line edit that is never shown: the Auto Match code reads its text
        try:
            current=float(self.matchThresholdEdit.text())
        except ValueError:
            current=30.0
        value, ok=QInputDialog.getDouble(self, 'Match Threshold', 'Largest error (px) accepted for an Auto Match:', current, 0.1, 1000, 1)
        if ok:
            self.matchThresholdEdit.setText('%g' % value)

    def showAbout(self):
        version=''
        try:
            with open(os.path.join(self.baseDir, 'version.txt')) as f:
                match=re.search(r'filevers=\((\d+),\s*(\d+),\s*(\d+),\s*(\d+)\)', f.read())
            if match:
                parts=list(match.groups())
                while len(parts)>2 and parts[-1]=='0':
                    parts.pop()
                version='Version '+'.'.join(parts)+'<br>'
        except OSError:
            pass
        QMessageBox.about(self, 'About SEBASTES', '<h3>SEBASTES</h3>'+version+
            '<p>Underwater stereo camera analysis: view and annotate left and right images or videos, mark and measure fish, '
            'assign species and frame metadata, and get 3D range and length by stereo triangulation.</p>'
            '<p>Developed by NOAA Fisheries employees Kresimir Williams and Rick Towler. Not an official government product.</p>')



    ######################1b. HINTS, MEASUREMENT CHIP, SHORTCUTS################################

    def epipolarEnabled(self):
        '''
        epipolarEnabled says whether the epipolar hints can be drawn: they are on in the View menu, a deployment is
        recording in stereo and it has a calibration. (stereoAvailable is not used: it opens a message box.)
        '''
        return (self.epipolarCheck.isChecked() and not self.noLoad and self.recordBtn.isChecked() and self.stereoRadio.isChecked()
                and getattr(self, 'mode', None)=='stereo' and bool(self.stereoComp.calData))

    def epipolarToggled(self, checked):
        self.appSettings.setValue('epipolarhints', 'true' if checked else 'false')
        self.updateEpipolar()

    def pendingStereoPoints(self):
        '''
        pendingStereoPoints returns (the image the points were clicked in, the points) for a stereo pair that is
        waiting for the other image: the first point of a target, the tail of a fish in the left image, or the ends
        of the line drawn in one image with Measure Target. None when no pair is half done.
        '''
        if len(self.pairPoints)==1:
            imageObj, x, y=self.pairPoints[0]
            return imageObj, [QPointF(x, y)]
        if self.fishGuideActive() and self.fishStep==3 and self.gvLeft in self.fishLines:
            # the line runs from the head to the tail
            return self.gvLeft, [self.fishLines[self.gvLeft].p2()]
        if self.measureBtn.isChecked():
            drawn=[imageObj for imageObj in [self.gvLeft, self.gvRight] if self.activeLine[imageObj] is not None]
            if len(drawn)==1:
                line=self.activeLine[drawn[0]].getLine()
                return drawn[0], [line.p1(), line.p2()]
        return None

    def clearEpipolar(self):
        '''
        clearEpipolar removes the epipolar curves from the images. The viewers drop them as well when the scene is
        cleared (removeAllItems) or rebuilt, so an item can be gone already: that is not an error.
        '''
        for imageObj, items in self.epipolarItems.items():
            for item in items:
                try:
                    imageObj.removeItem(item)
                except RuntimeError:
                    pass
            items[:]=[]

    def updateEpipolar(self, *args):
        '''
        updateEpipolar draws, in the image that waits for the second point of a stereo pair, the epipolar curve of the
        first point; with no pair half done it removes the curves. It is called after every click, so the curve
        appears with the first point and goes with the pair.
        '''
        self.clearEpipolar()
        if not self.epipolarEnabled():
            return
        try:
            pending=self.pendingStereoPoints()
            if pending is not None:
                self.showEpipolar(*pending)
        except Exception:
            # the hints are a help: never let them stop the marking
            traceback.print_exc()

    def showEpipolar(self, imageObj, points):
        '''
        showEpipolar draws in the other image the curve on which the match of each point (clicked in imageObj) must lie.
        '''
        otherObj=self.gvRight if imageObj is self.gvLeft else self.gvLeft
        if otherObj.image.enhancedData is None:
            return
        size=(otherObj.imgPixmap.width(), otherObj.imgPixmap.height())
        color=QColor(theme.colors()['accentSoft'])
        for point in points:
            curve=epipolar.epipolarCurve(self.stereoComp.calData, (point.x(), point.y()), 'L' if imageObj is self.gvLeft else 'R',
                                         size if size[0]>0 else None)
            # a halo under the curve, light under a dark accent and dark under a light one, so that it reads on any background
            halo=QColor(255, 255, 255) if color.lightness()<128 else QColor(0, 0, 0)
            item=otherObj.addCurve(curve, color=[color.red(), color.green(), color.blue()], thickness=1.5, linestyle='-',
                                   halo=[halo.red(), halo.green(), halo.blue()])
            if item is not None:
                self.epipolarItems[otherObj].append(item)
        otherObj.viewport().update()

    def epipolarMismatch(self, pairs):
        '''
        epipolarMismatch returns the largest distance (px) of a pair of clicked points, ((left x, y), (right x, y)), from
        being a valid match (epipolar.epipolarDistance), or None when it can't be worked out.
        '''
        try:
            size=(self.gvLeft.imgPixmap.width(), self.gvLeft.imgPixmap.height())
            distances=[epipolar.epipolarDistance(self.stereoComp.calData, left, right, size if size[0]>0 else None) for left, right in pairs]
            distances=[d for d in distances if d is not None]
            return max(distances) if distances else None
        except Exception:
            traceback.print_exc()
            return None

    def showMeasureChip(self, name, e, rng, length=None, epi=None):
        '''
        showMeasureChip shows how good the measurement just saved is, in the status bar: its name, its length (the range
        from the left camera for a point) and the reprojection error e. It is kept short, as the status bar also holds the
        guided marking prompt: the epipolar distance epi is in the text only when it is CHIP_OK_BELOW px or more, and
        range and epi are always in the tooltip. The colour follows e: green below CHIP_OK_BELOW, amber below
        CHIP_WARN_BELOW, else red.
        '''
        self.chipLine=None
        parts=[name]
        details=[]
        if length is not None:
            parts.append('%.1f cm' % length)
            details.append('length %.1f cm' % length)
        else:
            parts.append('range %.0f cm' % rng)
        details.append('range %.0f cm' % rng)
        parts.append('e %.1f px' % e)
        details.append('e %.2f px' % e)
        if epi is not None:
            details.append('epi %.2f px' % epi)
            if epi>=CHIP_OK_BELOW:
                parts.append('epi %.1f px' % epi)
        self.measureChip.setText(' \u00b7 '.join(parts))
        theme.setChipLevel(self.measureChip, 'ok' if e<CHIP_OK_BELOW else 'warn' if e<CHIP_WARN_BELOW else 'bad')
        self.measureChip.setToolTip(name+': '+', '.join(details)+"\n\n"+"e = reprojection error: how far (px) the 3D point falls from the clicks when it is projected back into the "+
            "images; a large e on every fish means the calibration doesn't match the videos.\n"+
            "epi = how far (px) a click is from the epipolar line of its match in the other image (the worse end of a line); "+
            "a large epi means the two clicks are not the same point of the fish.\n"+
            "Auto Match looks only near that line: its points have a small e and epi even when they are wrong, so look at where they are.\n"+
            "range = distance from the left camera; for a fish, of the middle of its line.\n"+
            "Green: e below %g px, amber: below %g px, red: %g px or more." % (CHIP_OK_BELOW, CHIP_WARN_BELOW, CHIP_WARN_BELOW))
        self.measureChip.show()

    def showLineChip(self, name, target):
        '''
        showLineChip shows the chip for the length just computed (calculate('line'), left in self.targetStereoData).
        '''
        try:
            data=self.targetStereoData
            # data[1] (the range calculate gives) is not used: it adds half of the tail's x to the head's. The range of the
            # middle of the line is worked out from the 3D end points data[11:17], in the same units.
            rng=sqrt(((data[11]+data[14])/2)**2+((data[12]+data[15])/2)**2+((data[13]+data[16])/2)**2)
            epi=self.epipolarMismatch([((data[3], data[4]), (data[7], data[8])), ((data[5], data[6]), (data[9], data[10]))])
            self.showMeasureChip(name, data[2], rng, length=data[0], epi=epi)
            self.chipLine=((int(self.frameText()), target), (data[2], rng, data[0], epi))
        except Exception:
            traceback.print_exc()

    def showPointChip(self, target):
        '''
        showPointChip shows the chip for the stereo point just computed (calculate('point'): range, e, x, y, z).
        '''
        try:
            data=self.targetStereoData
            self.showMeasureChip('Target '+str(target), data[1], data[0])
        except Exception:
            traceback.print_exc()

    def clearMeasureChip(self):
        self.measureChip.hide()
        self.measureChip.setText('')
        self.chipLine=None

    def renameMeasureChip(self):
        if self.chipLine is None:
            return
        observation, values=self.chipLine
        name=targetlinks.fish_name(self.dataDB.db, self.deployment, observation)
        if name:
            self.showMeasureChip(name, *values)
            self.chipLine=(observation, values)

    def speciesKeyButtons(self):
        # the species buttons the number keys select: the first nine that are shown in the tab on screen
        tab=self.speciesTabWidget.currentWidget()
        return [btn for btn in self.spcButtons if tab.isAncestorOf(btn) and not btn.isHidden()][:9]

    def selectSpeciesByKey(self, number):
        '''
        selectSpeciesByKey does what a click on the species button number does (btnPress and btnRelease), without the double
        click check there: two keys within a quarter of a second must not open the species list. Only while recording or drawing tracks.
        '''
        buttons=self.speciesKeyButtons()
        if not (self.recordBtn.isChecked() or self.tracksDock.drawing) or number>len(buttons):
            return
        btn=buttons[number-1]
        if self.measureBtn.isChecked():
            self.measureBtn.setChecked(False)
        for other in self.spcButtons:
            if other is not btn:
                other.setChecked(False)
        # drawing, the key says what the fish is: pressed again it does not take the species away
        btn.setChecked(self.tracksDock.drawing or not btn.isChecked())
        self.incrementCounters()
        self.tracksDock.speciesChosen()

    def showShortcuts(self):
        shortcutsdlg.ShortcutsDlg(self).exec()

    ######################1. SETUP FUNCTIONS################################
    
    def cameraViewAction(self):
        # in stereo, Measure Target is usable only while recording and not making bounding boxes
        measureOn=self.recordBtn.isChecked() and not self.trainBtn.isChecked()
        if self.stereoRadio.isChecked():
            # restore stereo state
            self.frameLeft.show()
            self.frameRight.show()
            self.measureBtn.setEnabled(measureOn)
            self.measurementBox.setEnabled(measureOn)
            self.activeGV='Both'
        else: # we are going mono
            if not self.defaultMonoCamera:
                from dialogs import camviewseldlg 
                dlg=camviewseldlg.CamViewSelDlg(self)
                if dlg.exec():
                    self.frameLeft.show()
                    self.frameRight.show()
                    if dlg.leftRadio.isChecked():
                        self.frameRight.hide()
                        self.activeGV='Left'
                    else:
                        self.frameLeft.hide()
                        self.activeGV='Right'
                    self.measureBtn.setEnabled(False)
                    self.measurementBox.setEnabled(False)
                else:
                    # restore stereo state
                    self.frameLeft.show()
                    self.frameRight.show()
                    self.measureBtn.setEnabled(measureOn)
                    self.measurementBox.setEnabled(measureOn)
                    self.stereoRadio.setChecked(True)
                    self.activeGV='Both'
    
    def setCameraCount(self, oneCamera):
        '''
        setCameraCount shows the left image only for a deployment with one camera, and gives back both images to
        the next one with two. A Mono chosen by hand on two cameras is left as it is.
        '''
        if oneCamera:
            self.frameLeft.show()
            self.frameRight.hide()
            self.activeGV='Left'
            self.monoRadio.setChecked(True)
            self.measureBtn.setEnabled(False)
            self.measurementBox.setEnabled(False)
            # left on by a deployment with two cameras it would refuse every click
            self.stereoOnlyCheckBox.setChecked(False)
        elif self.oneCamera:
            self.stereoRadio.setChecked(True)
            self.cameraViewAction()
        self.oneCamera=oneCamera
        self.monoRadio.setEnabled(not oneCamera)
        self.stereoRadio.setEnabled(not oneCamera)

    def getGuiSettings(self):
        dlg=guisettingdlg.GuiSettingDlg(self)
        if dlg.exec():
            self.guiSettings=dlg.guiSettings
            self.speedSet()
            if self.recordBtn.isChecked():
                self.__changeImage()
            else:
                self.showAnnotations()
                
    def getGridSetup(self):
        from dialogs import gridsetupdlg
        dlg=gridsetupdlg.GridSetupDlg(self)
        if dlg.exec():
            if self.speciesInGrid and self.gridCheck.isChecked() and dlg.gridSetup['GridSize']!=self.gridSetup['GridSize']:
                # counted in the grid on screen, not in the one of the new size
                self.writeGridDetailsToMetadata()
                self.speciesInGrid=set()
            self.gridSetup=dlg.gridSetup
            if self.recordBtn.isChecked():
                self.__changeImage()
                
    def setupProfiles(self):
        dlg=profilesetupdlg.ProfileSetupDlg(self)
        if self.activeProfile==None:
            dlg.reloadBtn.hide()
        dlg.exec()
        if dlg.reloadFlag:
            self.reloadDeployment(dlg.activeProfile)

    def reloadDeployment(self, profile):
        '''
        reloadDeployment closes the deployment that is open and opens it again with a profile, so that videos and
        rotation are those of the profile. The frame on screen and Record stay as they were. The deployment keeps its
        calibration, unless the reloaded settings name another file: then it is changed as from the status bar.
        '''
        query=self.appDB.dbQuery("SELECT value FROM PROFILE_SETTINGS WHERE profile='"+sqlQuote(profile)+"' AND setting='LeftCameraImagePath'")
        leftPath, =query.first()
        if leftPath==None or not QDir(self.deploymentPath + '/' + leftPath + '/').exists():
            QMessageBox.warning(self, "ERROR", "This is not a valid deployment folder.")
            return
        frame=self.frameText()
        recording=self.recordBtn.isChecked()
        # the settings for one camera name no calibration to compare with
        calibrationBefore=None if self.oneCamera else self.settings.get('CalibrationFileName', '').strip()
        self.closeDeployment()# saves the frame data while Record is still on
        self.recordBtn.setChecked(False)
        try:
            opened=self.openDeployment(profile, False)
        except Exception:
            self.showError()
            opened=False
        if not opened:
            # the profile stored before stays
            self.unloadDeployment()
            return
        self.dataDB.dbExec("UPDATE deployment SET profile='"+sqlQuote(profile)+"' WHERE deployment_id='"+sqlQuote(self.deployment)+"'")
        frames=[str(number) for number in self.leftImageFrames]
        if frame in frames:
            self.goToIndex(frames.index(frame))
        if recording:
            self.recordBtn.trigger()
        wanted=self.settings.get('CalibrationFileName', '').strip()
        # one that the opening could not load has been told about already
        if wanted and calibrationBefore not in (None, wanted) and wanted!=self.missingCalibration:
            path='../calibrations/'+wanted
            inUse=self.dataPath+str(self.calibrationName)
            if not (self.calibrationName and os.path.isfile(path) and os.path.isfile(inUse) and filecmp.cmp(path, inUse, shallow=False)):
                self.changeCalibration(path)
                
    def setActiveProfiles(self):
        
        from dialogs import setactiveprofiledlg
        dlg=setactiveprofiledlg.SetActiveProfilesDlg(self)
        dlg.exec()
        
    def importExportProfiles(self):
        
        from dialogs import selexportcompdlg
        dlg=selexportcompdlg.SelExportCompDlg(self)
        dlg.exec()
    
    def createNewProject(self):
        from dialogs import newprojectdlg
        dlg=newprojectdlg.NewProjectDlg(self)
        if dlg.exec():
            pass
    
    def setupSpcBtns(self):
            # species
            self.speciesList=[]
            self.speciesDescList=[]
            self.spcColors=[]
            query=self.appDB.dbQuery("SELECT species_group, button_color, description FROM SPECIES_SETUP WHERE species_collection='"+sqlQuote(self.speciesCollection)+"' ORDER BY sort_order NULLS LAST, species_group")
            cnt=0
            for spc, color,  desc in query:
                self.speciesList.append(spc)
                self.speciesDescList.append(desc)
                val=color.split(',')
                try:
                    self.spcColors.append([int(val[0]), int(val[1]), int(val[2])])
                except:
                    self.spcColors.append([255, 255, 0])
                    color=''
                # add names to buttons
                if cnt<len(self.spcButtons):
                    btn=self.spcButtons[cnt]
                    btn.setEnabled(True)
                    btn.setText(self.speciesList[cnt])
                    btn.setToolTip(self.speciesDescList[cnt])
                    if color=='':
                        rgb='255,255,0'
                    else:
                        rgb=color
                    bits=rgb.split(',')
                    txt_color=theme.textOn(QColor(int(bits[0]), int(bits[1]), int(bits[2])))
                    #btn.setStyleSheet("QPushButton { background-color: rgb("+rgb+")}")
                    # not selected: outline in the species color; selected: filled with it.
                    # rgb() must stay the first number in the style sheet: imageClick reads the mark color from it
                    btn.setStyleSheet(f"""
                    QPushButton {{
                        border-color: rgb({rgb});
                        border-style: solid;
                        border-width: 3px;
                        border-radius: 4px;
                        background-color: transparent;
                        padding: 8px 16px;
                        font-weight: normal;
                    }}
                    QPushButton:hover {{
                        background-color: rgba({rgb}, 70);
                    }}
                    QPushButton:checked {{
                        background-color: rgb({rgb});
                        color: {txt_color};
                        font-weight: bold;
                    }}
                """)
                cnt+=1
            self.showSpeciesButtons(min(cnt, len(self.spcButtons)))

    def showSpeciesButtons(self, count):
        '''
        showSpeciesButtons shows the first count species buttons and hides the others, which have no species. The second
        tab (buttons 16 to 30) and the tab bar are there only when the species need more than the first tab holds.
        '''
        for index, btn in enumerate(self.spcButtons):
            if index>=count:
                # a button that had a species before the profile or the species changed
                btn.setChecked(False)
                btn.setText('')
                btn.setToolTip('')
                btn.setStyleSheet('')
            btn.setVisible(index<count)
        # the number keys select the first nine buttons of the tab on screen: say so in their tooltips
        for tab in [self.tab_1, self.tab_2]:
            for number, btn in enumerate([btn for btn in self.spcButtons if tab.isAncestorOf(btn) and not btn.isHidden()][:9], 1):
                btn.setToolTip(re.sub(r' ?\(key \d\)$', '', btn.toolTip()) + ' (key '+str(number)+')')
        firstTabSize=len(self.tab_1.findChildren(QPushButton))
        second=self.speciesTabWidget.indexOf(self.tab_2)
        self.speciesTabWidget.setTabVisible(second, count>firstTabSize)
        self.speciesTabWidget.tabBar().setVisible(count>firstTabSize)
        if count<=firstTabSize:
            self.speciesTabWidget.setCurrentIndex(self.speciesTabWidget.indexOf(self.tab_1))

    def loadProfile(self):
        try:
            # settings
            self.settings={}
            self.metadataTypesDict={}
            self.camtrawlMetadataFlag=False
            query=self.appDB.dbQuery("SELECT setting, value as val FROM PROFILE_SETTINGS WHERE profile='"+sqlQuote(self.activeProfile)+"'")
            for parameter, value in query:
                self.settings.update({parameter:value})

            self.setupSpcBtns()
            self.spcSelDlg.setList(self.speciesList)


            # populate metadata
            if self.settings['CollectMetadata'].lower()=='true' or self.settings['CollectMetadata'].lower()=='yes':
                self.metadataCheckBox.setChecked(True)
            else:
                self.metadataCheckBox.setChecked(False)
                self.metadataDockWidget.hide()
            self.metadataDockWidget.toggleViewAction().setEnabled(self.metadataCheckBox.isChecked())
            # the fields of this profile: the panel is given their height when it is next shown
            self.metadataDockSized=False
                
            if self.metadataCheckBox.isChecked():
                self.metadataDockWidget.setWindowTitle(self.metadataGroup)
                self.radioBtnList1=[]
                self.radioBtnDescriptionsList1=[]
                query=self.appDB.dbQuery("SELECT metadata_tag, metadata_type, description FROM FRAME_METADATA_SETUP WHERE metadata_group='"+sqlQuote(self.metadataGroup)+
                "' AND metadata_gui_element='ExclusiveRadioBox1' ORDER BY sort_order")
                value=None
                for value, Type,  desc in query:
                        self.radioBtnList1.append(value)
                        self.radioBtnDescriptionsList1.append(desc)
                if len(self.radioBtnList1)>0:
                    self.metadataTypesDict.update({'ExclusiveRadioBox1':Type})
                
                self.radioBtnList2=[]
                self.radioBtnDescriptionsList2=[]
                query=self.appDB.dbQuery("SELECT metadata_tag, metadata_type, description FROM FRAME_METADATA_SETUP WHERE metadata_group='"+sqlQuote(self.metadataGroup)+
                "' AND metadata_gui_element='ExclusiveRadioBox2' ORDER BY sort_order")
                for value, Type,  desc in query:
                        self.radioBtnList2.append(value)
                        self.radioBtnDescriptionsList2.append(desc)
                if len(self.radioBtnList2)>0:
                    self.metadataTypesDict.update({'ExclusiveRadioBox2':Type})
                    
                self.radioBtnList3=[]
                self.radioBtnDescriptionsList3=[]# this one is for horizontal single line radios
                query=self.appDB.dbQuery("SELECT metadata_tag, metadata_type, description FROM FRAME_METADATA_SETUP WHERE metadata_group='"+sqlQuote(self.metadataGroup)+
                "' AND metadata_gui_element='ExclusiveRadioBox3' ORDER BY sort_order")
                for value, Type,  desc in query:
                        self.radioBtnList3.append(value)
                        self.radioBtnDescriptionsList3.append(desc)
                if len(self.radioBtnList3)>0:
                    self.metadataTypesDict.update({'ExclusiveRadioBox3':Type})
                
                self.lineEditList=[]
                self.metadataTypeLabel2.setText('')
                query=self.appDB.dbQuery("SELECT metadata_tag, metadata_type FROM FRAME_METADATA_SETUP WHERE metadata_group='"+sqlQuote(self.metadataGroup)+
                "' AND metadata_gui_element='LineEdit' ORDER BY sort_order")
                for value, Type in query:
                        self.lineEditList.append(value)
                if len(self.lineEditList)>0:
                    self.metadataTypesDict.update({'LineEdit':Type})
                    self.metadataTypeLabel2.setText(Type)
                
                self.checkBoxList=[]
                self.metadataTypeLabel3.setText('')
                query=self.appDB.dbQuery("SELECT metadata_tag, metadata_type FROM FRAME_METADATA_SETUP WHERE metadata_group='"+sqlQuote(self.metadataGroup)+
                "' AND metadata_gui_element='CheckBox' ORDER BY sort_order")
                for value, Type in query:
                        self.checkBoxList.append(value)
                if len(self.checkBoxList)>0:
                    self.metadataTypesDict.update({'CheckBox':Type})
                    self.metadataTypeLabel3.setText(Type)
                
                if len(self.radioBtnList1)>0:# we have some of this type
                    self.exclusiveRadioBox1.show()
                    self.exclusiveRadioBox1.setTitle(self.metadataTypesDict['ExclusiveRadioBox1'])
                    for i in list(range(len(self.radioBtnTags1))):
                        if i<len(self.radioBtnList1):
                            self.radioBtnTags1[i].show()
                            self.radioBtnTags1[i].setText(self.radioBtnList1[i])
                            self.radioBtnTags1[i].setToolTip(self.radioBtnDescriptionsList1[i])
                        else:
                            self.radioBtnTags1[i].setText('')
                            self.radioBtnTags1[i].hide()
                else:
                    self.exclusiveRadioBox1.hide()
                    
                if len(self.radioBtnList2)>0:# we have some of this type
                    self.exclusiveRadioBox2.show()
                    self.exclusiveRadioBox2.setTitle(self.metadataTypesDict['ExclusiveRadioBox2'])
                    for i in list(range(len(self.radioBtnTags2))):
                        if i<len(self.radioBtnList2):
                            self.radioBtnTags2[i].show()
                            self.radioBtnTags2[i].setText(self.radioBtnList2[i])
                            self.radioBtnTags2[i].setToolTip(self.radioBtnDescriptionsList2[i])
                        else:
                            self.radioBtnTags2[i].setText('')
                            self.radioBtnTags2[i].hide()
                else:
                    self.exclusiveRadioBox2.hide()
                    
                if len(self.radioBtnList3)>0:# we have some of this type
                    self.exclusiveRadioBox3.show()
                    self.exclusiveRadioBox3.setTitle(self.metadataTypesDict['ExclusiveRadioBox3'])
                    for i in list(range(len(self.radioBtnTags3))):
                        if i<len(self.radioBtnList3):
                            self.radioBtnTags3[i].show()
                            self.radioBtnTags3[i].setText(self.radioBtnList3[i])
                            self.radioBtnTags3[i].setToolTip(self.radioBtnDescriptionsList3[i])
                        else:
                            self.radioBtnTags3[i].setText('')
                            self.radioBtnTags3[i].hide()
                else:
                    self.exclusiveRadioBox3.hide()
                # populate metadata Check boxes
                cnt=0
                for btn in self.metadataCheckBoxes:
                    if cnt<len(self.checkBoxList):
                        if self.checkBoxList[cnt]!='':
                            btn.setText(self.checkBoxList[cnt])
                            btn.show()
                        else:
                            btn.hide()
                    else:
                        btn.hide()
                    cnt+=1
                # populate coverage
                cnt=0
                for label in self.metadataLineEditLabels:
                    if cnt<len(self.lineEditList):
                        if self.lineEditList[cnt]!='':
                            label.setText(self.lineEditList[cnt])
                            label.show()
                            self.metadataLineEdits[cnt].show()
                        else:
                            label.hide()
                            self.metadataLineEdits[cnt].hide()
                    else:
                        label.hide()
                        self.metadataLineEdits[cnt].hide()
                    cnt+=1
                    if self.metadataGroup=='CamTrawl_metadata':
                        self.camtrawlMetadataFlag=True
                        import CamTrawlMetadata
                        self.metadata = CamTrawlMetadata.CamTrawlMetadata()
                        self.metadata.open(self.deploymentPath)
                        self.metadata.query()
                self.metadataStickyBox.setEnabled(True)
                if self.guiSettings['DefaultMetadataSelection']=='retain':
                    self.metadataStickyBox.setChecked(True)
                else:
                    self.metadataStickyBox.setChecked(False)
            if 'SubsampleMask' in self.settings:
                if self.settings['SubsampleMask'].lower()=='no' or self.settings['SubsampleMask'].lower()=='':
                    self.doMask=False
                else:
                    self.doMask=True
            else:
                self.doMask=False

            return True
        except:
            self.showError()
            return False

    def convertTrawlable(self):
        '''
        convertTrawlable gives the habitat metadata of an older SEBASTES, where Trawlable was a check box, the radio button
        that took its place.
        '''
        if self.metadataGroup not in ['Habitat', 'Habitat_Coral'] or 'ExclusiveRadioBox3' not in self.metadataTypesDict:
            return
        # look to see if there are any trawlability records under checkbox
        query=self.dataDB.dbQuery("SELECT deployment_id, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value FROM FRAME_METADATA "+" WHERE deployment_id='"+
        sqlQuote(self.deployment)+"' AND metadata_tag='Trawlable' and metadata_type='Check Box'")
        for deployment_id, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value in query:
            # insert net type of record
            if metadata_value=='Checked':
                self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project, deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value,annotator)"+
                    " VALUES('"+sqlQuote(self.activeProject)+"', '"+sqlQuote(deployment_id)+"',"+frame_number+",'"+sqlQuote(metadata_group)+"','Yes','"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox3'])+
                    "','Checked','"+sqlQuote(self.annotator)+"')")
            else:
                self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project, deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value,annotator)"+
                    " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(deployment_id)+"',"+frame_number+",'"+sqlQuote(metadata_group)+"','No','"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox3'])+
                    "','Checked','"+sqlQuote(self.annotator)+"')")

        # delete old style records
        self.dataDB.dbExec("DELETE FROM FRAME_METADATA WHERE"+
        " metadata_tag='Trawlable' and metadata_type='Check Box'  AND deployment_ID='"+sqlQuote(self.deployment)+"'")

    def createMissingDBFiles(self):
        '''
        On a first run there is no SEBASTES/db folder: create an empty Application.db and
        copy the data db template from the schema folder. Existing files are left alone.
        '''
        schemaDir=self.baseDir+'/schema/'
        try:
            QDir().mkpath('../db')
            if not QFile('../db/Project.db.sql').exists():
                QFile.copy(schemaDir+'Project.db.sql', '../db/Project.db.sql')
            if not QFile('../db/Application.db').exists():
                with open(schemaDir+'Application.db.sql') as f:
                    script=f.read()
                conn=sqlite3.connect('../db/Application.db')
                conn.executescript(script)
                conn.close()
                QMessageBox.information(self, "NOTE", 'Created an empty "Application.db" in the SEBASTES/db folder.\n\n'+
                    'Before loading a deployment, use Settings > Profiles to create a species collection and a profile.')
        except:
            self.showError()

    def showError(self):
        t=traceback.format_exception(*sys.exc_info())
        txt=''
        for line in t:
            txt=txt+line+'\n'
        try:
            print(txt)
        except Exception:
            # a console that can't write the text must not swallow the message
            pass
        QMessageBox.warning(self, "ERROR", txt)


    def userName(self):
        try:
            return getpass.getuser()
        except Exception:
            return 'unknown'

    def storedProfile(self, dbFile, deployment):
        '''
        storedProfile returns the profile saved with a deployment in its data database, or None.
        The file is only read, so the deployment that is open is not touched.
        '''
        if not os.path.exists(dbFile):
            return None
        try:
            conn=sqlite3.connect(pathlib.Path(dbFile).resolve().as_uri()+'?mode=ro', uri=True)
            try:
                row=conn.execute("SELECT profile FROM deployment WHERE deployment_ID=?", (deployment,)).fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            return None
        return row[0] if row else None

    def storedProject(self, dataPath, deployment):
        '''
        storedProject returns the project a deployment was annotated in, the one whose data database is in the
        data folder, or None when that can't be told. With more than one, it is the one that was chosen last. An older
        SEBASTES doesn't note the choices: then it is the one with the most in it, as a wrong first choice leaves a
        database with no marks. When it went on in another project after the choice, that can't be told either.
        '''
        found={}
        written={}
        # the names of the files can't be parsed: both parts of them may have underscores
        for project, in self.appDB.dbQuery("SELECT PROJECT FROM PROJECTS"):
            dbFile=dataPath+project+'_'+deployment+'.db'
            if os.path.exists(dbFile):
                found[project]=self.recorded(dbFile)
                written[project]=os.path.getmtime(dbFile)
        if dataPath in self.brokenProfiles and self.brokenProfiles[dataPath][0] in found:
            # opened again to choose another profile
            return self.brokenProfiles[dataPath][0]
        if len(found)>1 and None in found.values():
            return None
        best=[project for project, contents in found.items() if contents==max(found.values())]
        if len(best)!=1 or found[best[0]]==('', 0):
            return None
        best=best[0]
        # a wrong choice there has recorded nothing (1)
        doubt=any(written[project]>written[best] and found[project][1]>=min(found[best][1], 2) for project in found)
        return None if doubt else best

    def recorded(self, dbFile):
        '''
        recorded tells when the project of a data database was chosen last, '' when no choice was noted, and how much there
        is in it: 3 marks, 2 no marks but frames that were on screen while recording, 1 nothing, 0 nothing and its first
        opening failed. None when the file can't be read.
        '''
        try:
            conn=sqlite3.connect(pathlib.Path(dbFile).resolve().as_uri()+'?mode=ro', uri=True)
            try:
                # an older SEBASTES has here the date of the first opening, which begins with the day of the week
                chosen,=conn.execute("SELECT MAX(last_opened) FROM deployment WHERE last_opened GLOB '[0-9]*'").fetchone()
                for level, tables in [(3, ['targets', 'bounding_boxes']), (2, ['frames', 'frame_metadata']), (1, ['deployment'])]:
                    if any(conn.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone() for table in tables):
                        return chosen or '', level
                return '', 0
            finally:
                conn.close()
        except sqlite3.Error:
            return None

    def createLock(self):
        '''
        createLock makes the lock file that tells other users this deployment is open.
        '''
        try:
            self.lockPath=self.dataPath+self.userName()+".lck"
            self.lockfile=open(self.lockPath, "w")
        except OSError:
            self.lockPath=None
            self.lockfile=None

    def releaseLock(self):
        '''
        releaseLock closes and removes the lock file of the deployment that was open, if any.
        '''
        if self.lockfile is not None:
            try:
                self.lockfile.close()
            except OSError:
                pass
            self.lockfile=None
        if self.lockPath:
            try:
                os.remove(self.lockPath)
            except OSError:
                pass
            self.lockPath=None

    def closeDeployment(self):
        '''
        closeDeployment saves and closes the deployment that is open, if any.
        '''
        self.markUndoHistory.clear()
        self.stopSpacePan()
        self.stopPlay()
        self.clearMeasureChip()
        for viewer in (self.gvLeft, self.gvRight):
            if viewer.adjustmentDialog.isVisible():
                viewer.adjustmentDialog.reject()
        if self.dataDB is not None:
            self.writeFrameData()
            if self.recordingOn:
                self.frameCommentDlg.close()
                self.recordingOn=False
            # sticky or not, nothing typed here belongs to the next deployment
            self.clearAutoExclusiveRadioBtnBoxes()
            for box in self.metadataCheckBoxes:
                box.setChecked(False)
            for box in self.metadataLineEdits:
                box.setText('')
            self.closeDataWindow()
            # the next deployment can ask it to refresh before it has its database
            self.measurementsDock.setDeployment(None, None)
            self.tracksDock.closeEditor()
            self.dataDB.dbClose()
            self.writeDatatoCSV()
            self.tracksDock.setDeployment(None)
            self.dataDB=None
        self.clearSpeciesSelection()
        self.releaseLock()
        # must clear out everything
        self.activeProfile=None

    def closeDataWindow(self):
        if self.datadlg is None:
            return
        self.showDataCheck.setChecked(False)
        self.datadlg.hide()
        # its tables read the database that is about to be closed
        for model in (self.datadlg.frameModel, self.datadlg.metadataModel, self.datadlg.targetModel):
            model.clear()
        self.datadlg.deleteLater()
        self.datadlg=None

    def unloadDeployment(self):
        '''
        unloadDeployment leaves SEBASTES as at start-up when a deployment could not be loaded, so
        that another one can be chosen. The reason has been shown to the user already.
        '''
        self.stopPlay()
        self.clearMeasureChip()
        self.closeDataWindow()
        if self.dataDB is not None:
            self.dataDB.dbClose()
            self.dataDB=None
        self.releaseLock()
        self.releaseVideos()
        # progress bars of a load that stopped half way
        for progressBar in [self.leftPB, self.rightPB]:
            if progressBar is not None:
                self.statusBar.removeWidget(progressBar)
        self.leftPB=None
        self.rightPB=None
        self.deployment=None
        self.activeProfile=None
        self.noLoad=True
        self.annotationFocus=None
        self.measurementsDock.setDeployment(None, None)
        self.tracksDock.setDeployment(None)
        self.recordBtn.setChecked(False)
        self.recordingOn=False
        self.metadataDockWidget.toggleViewAction().setEnabled(False)
        self.recordBtn.setEnabled(False)
        self.playBtn.setEnabled(False)
        self.copyBtn.setEnabled(False)
        self.actionCalibration.setEnabled(False)
        self.setCameraCount(False)
        self.setNavEnabled(False)
        self.imageSlider.setEnabled(True)
        for widget in self.recordEnableWidgets:
            widget.setEnabled(False)
        self.showTools(self.recordOnlyWidgets, False)
        for dock in [self.speciesDockWidget, self.metadataDockWidget, self.measurementsDock, self.tracksDock]:
            dock.hide()
        self.maxFrame.setText('/ 0')
        self.videoMode=False
        self.updateTimeLabel()
        self.imageSlider.setMarks([], [])
        self.updateDeploymentLabel()
        self.clearMarks()
        for obj in [self.gvLeft, self.gvRight]:
            obj.clearViewer()
        self.showWelcome()

    def loadDeployment(self, deploymentPath=None, askProject=False):
        '''
        loadDeployment loads a deployment. The folder is asked for unless it is given (the welcome page gives the one
        that was chosen in its list); everything else is checked the same way. The project is asked for only when the
        deployment doesn't tell which one it was annotated in, or with askProject.
        '''
        if not isinstance(deploymentPath, str):
            #  get the deployment directory
            deploymentPath = QFileDialog.getExistingDirectory(self, 'Select Deployment Directory', self.__dataDir,
                                                  QFileDialog.Option.ShowDirsOnly)
        elif not os.path.isdir(deploymentPath):
            QMessageBox.warning(self, "ERROR", deploymentPath+" is not a folder any more.")
            return
        if deploymentPath == '':
            return
        deploymentPath = deploymentPath.replace(os.sep, '/').rstrip('/')
        deployment = deploymentPath.split('/')[-1]
        sourcePath = QDir(deploymentPath)
        sourcePath.cdUp()
        self.__dataDir = sourcePath.path()
        dataPath = sourcePath.path()+ '/' +deployment + '/' + "data" + '/'

        # Everything that can be cancelled or refused comes first: the deployment that is open
        # stays as it is until the new one is committed to below.
        # check for lock state
        username = self.userName()
        ownLocks = []
        for lockPath in glob.glob(glob.escape(dataPath) + '*.lck'):
            lockUser = os.path.splitext(os.path.basename(lockPath))[0]
            if lockUser != username:# stop from oopening!
                QMessageBox.warning(self, "ERROR", lockUser+" has this deployment open. Go check with them.")
                return
            # i have this open, must have crashed or something.  the lockfile is replaced below
            ownLocks.append(lockPath)

        # get projects
        project=None if askProject else self.storedProject(dataPath, deployment)
        asked=not project
        if project:
            projectDict=selectprojectdlg.projectDict(self.appDB.db, project)
        else:
            dlg=selectprojectdlg.SelectProjectDlg(self)
            if not dlg.exec() or dlg.selectedProject==None:
                QMessageBox.warning(self, "ERROR", "You have to select a Project to load deployment.")
                return
            project=dlg.selectedProject
            projectDict=dlg.selectedProjectDict

        # the profile saved with this deployment, else ask for one
        profile=self.storedProfile(dataPath+project+'_'+deployment+'.db', deployment)
        if not profile:
            profile=self.storedProfile(dataPath+deployment+'.db', deployment)# legacy database
        # one that could not be loaded the last time is not tried again
        newProfile=not profile or (project, profile)==self.brokenProfiles.get(dataPath)
        if newProfile:
            dlg=makeseldlg.MakeSelDlg(self,  'profile', 'active')
            if not dlg.exec():
                QMessageBox.warning(self, "ERROR", "Need a profile to work.")
                return
            profile=dlg.value
            query=self.appDB.dbQuery("SELECT value FROM PROFILE_SETTINGS WHERE profile='"+sqlQuote(profile)+"' AND setting='LeftCameraImagePath'")
            leftPath, =query.first()
            if leftPath==None or not QDir(deploymentPath + '/' + leftPath + '/').exists():
                QMessageBox.warning(self, "ERROR", "This is not a valid deployment folder.")
                return

        # go ahead: close the deployment that is open and switch to the new one
        self.closeDeployment()
        for lockPath in ownLocks:
            try:
                os.remove(lockPath)
            except OSError:
                pass
        self.deploymentPath = deploymentPath
        self.deployment = deployment
        self.sourcePath = sourcePath
        self.dataPath = dataPath
        self.activeProject = project
        self.projectDict = projectDict
        try:
            opened = self.openDeployment(profile, newProfile)
        except Exception:
            # e.g. a data database that is empty or locked: the previous deployment is closed already, so go back to the welcome page
            self.showError()
            opened = False
        if opened:
            self.brokenProfiles.pop(dataPath, None)
            self.addRecentDeployment(deploymentPath)
            if asked and not newProfile:
                try:
                    dbConnection.execute(self.dataDB.db, 'UPDATE deployment SET last_opened=? WHERE deployment_id=?', (self.choiceTime(), deployment))
                except RuntimeError:
                    # a database that can't be written can still be looked at: the choice is not remembered
                    pass
        else:
            self.unloadDeployment()

    def choiceTime(self):
        # when the project or the profile of a deployment was chosen: the later of two comes after in alphabetical order too (storedProject)
        return datetime.now(timezone.utc).strftime(self.timestamp_format+'.%f')

    def openDeployment(self, profile, newProfile):
        '''
        openDeployment opens the data database of the deployment chosen in loadDeployment, loads
        its profile and shows it. It returns False, after telling the user why, when it can't.
        '''
        #  check if the database folder exists
        self.speciesCollection=self.projectDict['species_collection']
        self.metadataGroup=self.projectDict['metadata_group']

        # the profile comes before the data: when it can't be loaded nothing is written there, as it may be only this
        # computer that lacks it
        self.activeProfile=profile
        if not self.loadProfile():
            QMessageBox.warning(self, "ERROR", "There's something amiss with the settings of the profile '"+self.activeProfile+
                "'.  Have a peek! Open the deployment again to choose another profile.")
            if not newProfile:
                self.brokenProfiles[self.dataPath]=(self.activeProject, profile)
            return False

        ################   HERE we will open a local "data db" ######################

        #  check if the local SQLite database file exists
        if QDir(self.dataPath).exists():
            #  check if the SQLite database file exists
            if QFile(self.dataPath + self.activeProject+'_' + self.deployment+'.db').exists():
                #  try to open the database
                try:
                    self.dataDB = dbConnection.dbConnection(self.dataPath + self.activeProject+'_' + self.deployment+'.db', '', '',label='dataDB', driver="QSQLITE")
                except:
                    QMessageBox.warning(self, "ERROR", "There's something amiss with the data folder. You need to clear this up to access this deployment.")
                    return False
                # check for existing profile in profile db
                try:
                    self.dataDB.dbOpen()
                except:
                    self.showError()
                    return False

            elif QFile(self.dataPath +  self.deployment+'.db').exists():# legacy database
                # rename file to current db naming convention with the project 
                #  QFile.rename would copy a file that is in use, and leave an empty one with the new name that hides the old
                try:
                    os.rename(self.dataPath + self.deployment+'.db', self.dataPath + self.activeProject+'_' + self.deployment+'.db')
                except OSError:
                    QMessageBox.warning(self, "ERROR", "Can't rename "+self.dataPath+self.deployment+".db. Close the program "+
                        "that has it open and load the deployment again.")
                    return False
                #  try to open the database
                try:
                    self.dataDB = dbConnection.dbConnection(self.dataPath + self.activeProject+'_' + self.deployment+'.db', '', '',label='dataDB', driver="QSQLITE")
                except:
                    QMessageBox.warning(self, "ERROR", "There's something amiss with the data folder. You need to clear this up to access this deployment.")
                    return False
                # check for existing profile in profile db
                try:
                    self.dataDB.dbOpen()
                except:
                    self.showError()
                    return False
            else: # we have a new project, lets make a new db file, shall we?
                try:
                    self.dataDB = dbConnection.dbConnection(self.dataPath + self.activeProject+'_' + self.deployment+'.db', '', '',label='dataDB', driver="QSQLITE")
                    self.dataDB.dbOpen()
                    if self.dataDB.db.isOpen():
                        self.makeDB()
                    else:
                        QMessageBox.warning(self, "ERROR", "Can't create local database.")
                        return False
                except:
                    self.showError()
                    return False
        else:# a new db file is needed - this is the first time we are opening this drop
            # make the folder
            QDir().mkdir(self.dataPath)
            try:
                self.dataDB = dbConnection.dbConnection(self.dataPath + self.activeProject+'_' + self.deployment+'.db', '', '',label='dataDB', driver="QSQLITE")
                self.dataDB.dbOpen()
                if self.dataDB.db.isOpen():
                    self.makeDB()
                else:
                    QMessageBox.warning(self, "ERROR", "Can't create local database.")
                    return False
            except:
                self.showError()
                return False

        self.createLock()

        # points and lengths have their own tables: an older deployment has them in targets
        dbupgrade.upgrade(self.dataDB.db, self.baseDir+'/schema/v3ChangesToDB.db.sql', self.activeProject)

        self.convertTrawlable()
        self.loadEnhancements()

        self.appSettings.setValue('self.dataPath', self.deploymentPath)
        if not self.setupDeployment():
            return False
        #  only a profile that works is remembered: a wrong first choice is asked again
        if newProfile:
            time_now=self.choiceTime()
            # there is a row already when the profile before this one could not be loaded
            row=dbConnection.execute(self.dataDB.db, 'UPDATE deployment SET profile=?, last_opened=? WHERE deployment_id=?',
                                     (self.activeProfile, time_now, self.deployment))
            if not row.numRowsAffected():
                self.dataDB.dbExec("INSERT INTO deployment (project, deployment_ID,last_opened,profile,calibration)"+
                " VALUES('"+sqlQuote(self.activeProject)+"', '"+sqlQuote(self.deployment)+"','"+time_now+"','"+sqlQuote(self.activeProfile)+"',"+
                self.calibrationValue()+")")
        return True

    def loadEnhancements(self):
        #  the adjustments of the deployment that was open before are not kept
        neutral=QEnhancedImage().getParameters()
        for viewer in (self.gvLeft, self.gvRight):
            viewer.image.setParameters(neutral)
            viewer.adjustmentDialog.setState(neutral)
        try:
            if QDir(self.sourcePath.path() + '/' + self.deployment + '/' + "data" + '/').exists():
                if QFile(self.sourcePath.path() + '/' + self.deployment + '/' + "data" + '/' + self.deployment+'_image_adjustments.npy').exists():
                    temp=ny.load(self.sourcePath.path() + '/' + self.deployment + '/' + "data" + '/' + self.deployment+'_image_adjustments.npy', allow_pickle=True)
                    imageadjustments=temp.item()
                    
                    self.leftAdjustmentParms=imageadjustments['left']
                    self.rightAdjustmentParms=imageadjustments['right']
                    self.gvLeft.image.setParameters(self.leftAdjustmentParms)
                    self.gvRight.image.setParameters(self.rightAdjustmentParms)
        except:
            pass
    
        

        
    def setupDeployment(self):
        try:
            self.updateDeploymentLabel()
            # clear out gv transform
            self.cameraViewStates.clear()
            self.gvRight.resetView()
            self.gvLeft.resetView()
            # apply mask, if desired
            rect=None
            if self.doMask:
                val=self.settings['SubsampleMask']
                vals=val.split(',')
                rect=QRect(int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3]))
            self.gvRight.setSubsampleRect(rect)
            self.gvLeft.setSubsampleRect(rect)

            # a video ImageFileType means one video per camera folder instead of still images
            self.videoMode=self.settings.get('ImageFileType', '').strip().lower() in videoSource.VIDEO_TYPES
            self.releaseVideos()

            # load in some fetcher properties
            if not self.videoMode:
                p=self.settings['FrameNumberIndices'].split('-')
                self.imgNumInds=[int(p[0]), int(p[1])]

                if self.settings['ImageTimestampType'].strip()=='in_file_name':
                    self.imgTimestamp=[self.settings['ImageTimestampFormat'].strip(), int(self.settings['ImageTimestampStart'].strip())]
                elif self.settings['ImageTimestampType'].strip()=='EXIF':
                    self.imgTimestamp=['exif',0]
                else:
                    self.imgTimestamp=['NoTimestamp',0]

            # get image names
            self.LPath=self.deploymentPath + '/' + self.settings['LeftCameraImagePath']+ '/'
            rightFolder=self.settings.get('RightCameraImagePath', '').strip()
            oneCamera=not rightFolder
            self.RPath=None if oneCamera else self.deploymentPath + '/' + self.settings['RightCameraImagePath']+ '/'
            # check for validity
            if not QDir(self.LPath).exists():
                QMessageBox.warning(self, "ERROR", self.LPath+" Is not a valid folder.")
                return False
            if not oneCamera and not QDir(self.RPath).exists():
                QMessageBox.warning(self, "ERROR", self.RPath+" Is not a valid folder.")
                return False
            #  set the loading error var
            self.__loadingError = False
            #  create a couple of progress bars
            self.leftPB = QProgressBar()
            self.leftPB.setRange(0,100)
            self.leftPB.setValue(0)
            self.statusBar.addWidget(self.leftPB)
            if not oneCamera:
                self.rightPB = QProgressBar()
                self.rightPB.setRange(0,100)
                self.rightPB.setValue(0)
                self.statusBar.addWidget(self.rightPB)
            # turn s**t on
            for widget in self.recordEnableWidgets:
                widget.setEnabled(True)
            #  clear the viewers
            for obj in [self.gvLeft, self.gvRight]:
                obj.removeScene()
                obj.createScene()
            self.leftImageDict=self.getImageFiles(self.LPath,  self.leftPB)
            if self.leftImageDict is None:
                return False
            keys=list(self.leftImageDict.keys())
            keys.sort()
            self.leftImageFrames=keys
            self.statusBar.removeWidget(self.leftPB)
            self.leftPB = None
            self.rightImageDict={} if oneCamera else self.getImageFiles(self.RPath,  self.rightPB)
            if self.rightImageDict is None:
                return False
            keys=list(self.rightImageDict.keys())
            keys.sort()
            self.rightImageFrames=keys
            if not oneCamera:
                self.statusBar.removeWidget(self.rightPB)
                self.rightPB = None
            if self.videoMode:
                # the play speed slider is in frames per second: play videos at their own frame rate
                fps=self.videoSources[self.LPath].fps
                if fps:
                    self.playSpeedSlider.setValue(int(round(fps)))

            self.noLoad=False
            targetlinks.migrate(self.dataDB.db, self.deployment, self.leftImageFrames)
            self.datadlg=dataviewdlg.DataViewDlg(self)
            #position = self.appSettings.value('datawinposition', QPoint(10,10))
            #self.datadlg.move(position)
            self.datadlg.selectionEvent.connect(self.changeSelectionFromTable)
            self.datadlg.speciesEdited.connect(self.speciesEdited)
            
            self.datadlg.keyPress.connect(self.__keyPressEvent)
            self.loadCalibration(oneCamera)

            #  try to get the camera orientations
            if 'RotateRightImage' in self.settings:
                self.gvRight.setRotation(self.settings['RotateRightImage'])
            else:
                #  no orientation data available for this camera
                self.gvRight.setRotation('0')
            if 'RotateLeftImage' in self.settings:
                self.gvLeft.setRotation(self.settings['RotateLeftImage'])
            else:
                #  no orientation data available for this camera
                self.gvLeft.setRotation('0')


            self.minFr=min(self.leftImageFrames+self.rightImageFrames)
            self.maxFr=max(self.leftImageFrames+self.rightImageFrames)
            self.maxFrame.setText('/ '+str(self.maxFr))
            # the first frame is the first of the slider: frame 0 of a video, the first image file of a folder of images.
            # The slider goes there silently and before Record, still on from an earlier deployment, reads the frame
            self.imageSlider.blockSignals(True)
            self.imageSlider.setMinimum(0)
            self.imageSlider.setMaximum(len(self.leftImageDict)-1)
            self.imageSlider.setValue(0)
            self.imageSlider.blockSignals(False)
            self.imageSlider.setSingleStep(1)
            self.recordBtn.setEnabled(True)
            self.copyBtn.setEnabled(True)
            self.actionCalibration.setEnabled(not oneCamera)
            self.setNavEnabled(True)
            self.setCameraCount(oneCamera)
            self.updateCalibrationChip()
            self.showViews()
            self.fitNavBar()
            self.toggleRecord()
            self.__changeImage()
            self.playBtn.setEnabled(True)
            self.measurementsDock.setDeployment(self.dataDB, self.deployment, self.speciesList)
            if self.measurementsDock.isHidden():
                self.measurementsDock.show()
                if not self.layoutRestored:
                    # no saved layout: a width that shows the main columns, and not more than 30 % of the window; the user can drag its edge
                    self.resizeDocks([self.measurementsDock], [min(MEASUREMENTS_WIDTH, int(0.3*self.width()))], Qt.Orientation.Horizontal)
            video=self.videoSources.get(self.LPath)
            self.tracksDock.setDeployment(self.dataDB.db, self.activeProject, self.deployment,
                    (self.gvLeft.imgPixmap.width(), self.gvLeft.imgPixmap.height()), video.fps if video else None)
            return True
        except:
            self.showError()
            return
        
    def loadCalibration(self, oneCamera):
        '''
        loadCalibration loads the calibration of the deployment: the one recorded with it, else the one of its last
        length that has one, else the one of the profile, which is then copied to the data folder. A calibration that
        can't be used doesn't stop the opening: the deployment opens without 3D measurements. One camera needs none.
        '''
        self.stereoComp=pyStereoComp.pyStereoComp()
        self.mode='mono'
        self.calibrationName=None
        self.missingCalibration=None
        if oneCamera:
            return
        # an older SEBASTES deletes the row of a deployment whose profile it can't load: the lengths still tell
        stored=[]
        for sql in ["SELECT calibration FROM deployment WHERE deployment_id=? AND calibration<>''",
                    "SELECT calibration FROM lines WHERE deployment_id=? AND calibration<>'' ORDER BY rowid DESC"]:
            query=dbConnection.execute(self.dataDB.db, sql, (self.deployment,))
            stored.append(query.value(0) if query.next() else None)
            query.finish()
        name=stored[0] or stored[1]
        folders=[self.dataPath, '../calibrations/']
        if not name:
            # the profile dialog saves an empty CalibrationFileName when there is no calibration
            name=self.settings.get('CalibrationFileName', '').strip()
            if not name:
                return
            folders=['../calibrations/']
        path=next((folder+name for folder in folders if os.path.isfile(folder+name)), None)
        try:
            if path is None:
                raise ValueError(name+' was not found'+(' in SEBASTES/calibrations.' if len(folders)==1 else
                                 ' in the data folder of the deployment nor in SEBASTES/calibrations.'))
            comp=calibration.load(path)
        except ValueError as error:
            self.missingCalibration=name
            QMessageBox.warning(self, "ERROR", str(error)+"\n\nThe deployment opens without 3D measurements. "+
                "Click on the calibration in the status bar to choose another one.")
            return
        name=os.path.basename(path)
        if not path.startswith(self.dataPath):
            try:
                name=calibration.copyTo(path, self.dataPath)
            except OSError as error:
                # the name of a file in the data folder means that file, which is another one
                taken=os.path.exists(self.dataPath+name)
                QMessageBox.warning(self, "ERROR", "Couldn't copy "+name+" to the data folder of the deployment ("+str(error)+"). "+
                    ("The deployment opens without 3D measurements." if taken else "SEBASTES goes on with the file in SEBASTES/calibrations."))
                if taken:
                    self.missingCalibration=name
                    return
        self.stereoComp=comp
        self.mode='stereo'
        self.calibrationName=name
        try:
            if name!=stored[0]:
                dbConnection.execute(self.dataDB.db, 'UPDATE deployment SET calibration=? WHERE deployment_id=?', (name, self.deployment))
            self.markLengths()
        except RuntimeError:
            # a database that can't be written can still be looked at, and the next opening finds the same again
            pass

    def storedLengths(self):
        '''
        storedLengths returns the lengths of the deployment that have their clicks: rowid, calibration, length, the
        positions of the two ends (X1 to Z2) and the clicks (LX1 to RY2).
        '''
        query=dbConnection.execute(self.dataDB.db, 'SELECT rowid, calibration, length, x1, y1, z1, x2, y2, z2, '+
            'lx1, ly1, lx2, ly2, rx1, ry1, rx2, ry2 FROM lines WHERE deployment_id=? '+
            'AND lx1+ly1+lx2+ly2+rx1+ry1+rx2+ry2 IS NOT NULL', (self.deployment,))
        rows=[]
        while query.next():
            rows.append([None if query.isNull(i) else query.value(i) for i in range(17)])
        return rows

    def markLengths(self):
        '''
        markLengths makes the calibrations recorded with the lengths true. A length loses its mark when that file doesn't
        give its positions: an older SEBASTES recomputed it, or the file was lost and another one took its name. A length
        without a mark gets that of the calibration in use when it gives its positions.
        '''
        rows=self.storedLengths()
        stored=[row[3:9] for row in rows]
        clicks=[row[9:] for row in rows]
        given={self.calibrationName: self.samePositions(stored, calibration.measure(self.stereoComp, clicks)[0])}
        for name in {row[1] for row in rows}-{None, self.calibrationName}:
            try:
                given[name]=self.samePositions(stored, calibration.measure(calibration.load(self.dataPath+name), clicks)[0])
            except ValueError:
                # without its file a mark can't be checked: it stays
                pass
        changes=[]
        for number, (rowid, mark) in enumerate(row[:2] for row in rows):
            if mark is None or mark in given and not given[mark][number]:
                name=self.calibrationName if given[self.calibrationName][number] else None
                if name!=mark:
                    changes.append((name, rowid))
        if changes:
            with targetlinks.transaction(self.dataDB.db):
                for values in changes:
                    dbConnection.execute(self.dataDB.db, 'UPDATE lines SET calibration=? WHERE rowid=?', values)

    def changeCalibration(self, fileName=None):
        '''
        changeCalibration gives the deployment another calibration: the given file, else one that is asked for. When
        something saved would change with it, it asks whether to recompute that too.
        '''
        if self.noLoad or self.oneCamera:
            return
        self.stopPlay()
        if fileName is None:
            fileName, _=QFileDialog.getOpenFileName(self, 'Calibration of '+self.deployment, '../calibrations',
                                                    'Stereo calibrations (*.npz *.mat *.yml)')
            if not fileName:
                return
        try:
            comp=calibration.load(fileName)
        except ValueError as error:
            QMessageBox.warning(self, "ERROR", str(error))
            return
        name=os.path.basename(fileName)
        try:
            lengths=self.storedLengths()
            newLengths=calibration.measure(comp, [row[9:] for row in lengths])[1]
            # (calibration, length saved, length with the new file) of the lengths that would change
            changed=[(row[1], row[2], new) for row, new in zip(lengths, newLengths) if row[2] is None or round(row[2], 2)!=new]
            # the positions can need it alone: some versions of SEBASTES recompute them and not the lengths
            points=0 if changed else self.changedPoints(comp)
        except Exception:
            self.showError()
            return
        recompute=False
        if changed or points:
            if changed:
                information, keep=self.describeChanges(name, changed, len(lengths)), 'Use for New Lengths Only'
            else:
                what='position of the saved target changes' if points==1 else 'positions of the %d saved targets change' % points
                information, keep='The 3D '+what+'.', 'Use for New Targets Only'
            recompute=self.askRecompute(name, information, keep)
            if recompute is None:
                return
        try:
            name=calibration.copyTo(fileName, self.dataPath)
        except OSError as error:
            QMessageBox.warning(self, "ERROR", "Couldn't copy "+name+" to the data folder of the deployment: "+str(error))
            return
        if name==self.calibrationName and not (changed or points):
            # nothing was drawn again: the message there may be an earlier notice, not the prompt
            self.updateFishGuide()
            self.statusNotice('This calibration is already in use. ')
            return
        before=self.stereoComp, self.mode, self.calibrationName
        self.stereoComp, self.mode, self.calibrationName=comp, 'stereo', name
        try:
            with targetlinks.transaction(self.dataDB.db):
                dbConnection.execute(self.dataDB.db, 'UPDATE deployment SET calibration=? WHERE deployment_id=?', (name, self.deployment))
                if recompute:
                    self.recomputePositions()
                else:
                    self.markLengths()
        except Exception:
            self.stereoComp, self.mode, self.calibrationName=before
            self.showError()
            return
        self.missingCalibration=None
        # an undo would bring back lengths of the calibration before
        self.markUndoHistory.clear()
        self.clearMeasureChip()
        self.__changeImage()
        self.measurementsDock.refresh()
        if self.showDataCheck.isChecked():
            self.datadlg.refreshView()
        self.updateCalibrationChip()
        self.updateEpipolar()
        notice='Calibration changed'
        if recompute:
            count, what=(len(lengths), 'length') if changed else (points, 'target')
            notice+=', %d %s%s recomputed' % (count, what, '' if count==1 else 's')
        self.statusNotice(notice+'. ')

    def changedPoints(self, comp):
        '''
        changedPoints counts the saved stereo points that another calibration would put somewhere else.
        '''
        query=dbConnection.execute(self.dataDB.db, 'SELECT x, y, z, lx, ly, rx, ry FROM points WHERE deployment_id=? '+
            'AND range IS NOT NULL', (self.deployment,))
        rows=[]
        while query.next():
            rows.append([query.value(i) for i in range(7)])
        # a point is a line whose two ends are in the same place
        positions=calibration.measure(comp, [[lx, ly, lx, ly, rx, ry, rx, ry] for x, y, z, lx, ly, rx, ry in rows])[0]
        return int((~self.samePositions([row[:3] for row in rows], positions[:, :3])).sum())

    def samePositions(self, stored, computed):
        '''
        samePositions tells, for each row of numbers, whether the saved ones are the computed ones. Numbers saved as text
        lose their last digits.
        '''
        stored=ny.array(stored, dtype=float).reshape(computed.shape)
        return ny.abs(stored-computed).max(axis=1)<=1e-6*ny.linalg.norm(computed, axis=1)

    def describeChanges(self, name, changed, total):
        '''
        describeChanges says how many of the saved lengths change with the file of that name, by how much, and what they were
        computed with.
        '''
        count=len(changed)
        if total==1:
            text='The saved length changes'
        else:
            text='%d of the %d saved lengths %s' % (count, total, 'changes' if count==1 else 'change')
        percents=[abs(new-old)/old*100 for mark, old, new in changed if old]
        if percents:
            low, high=round(min(percents)), round(max(percents))
            if high==0:
                text+=', by less than 1 %'
            elif low==high:
                text+=', by %d %%' % high
            else:
                text+=', by %d to %d %%' % (low, high) if low else ', by up to %d %%' % high
        # a length that changes was not computed with this file, but the file made again can have the name of the old one
        marks=['another file of the same name' if mark==name else mark for mark, old, new in changed]
        parts=[(mark, marks.count(mark)) for mark in sorted(set(marks) - {None})]
        if None in marks:
            parts.append(('a calibration that was not recorded', marks.count(None)))
        if len(parts)==1:
            used=parts[0][0]
        else:
            used=['%s (%d)' % part for part in parts]
            used=', with '.join(used[:-1])+' and with '+used[-1]
        return text+'. '+('It was' if count==1 else 'They were')+' computed with '+used+'.'

    def askRecompute(self, name, information, keepText):
        '''
        askRecompute asks what to do with what was saved: True to recompute it, False to keep it, None to cancel.
        '''
        box=QMessageBox(QMessageBox.Icon.Question, 'Calibration', 'Use '+name+' for this deployment?', parent=self)
        box.setInformativeText(information)
        recompute=box.addButton('Use and Recompute', QMessageBox.ButtonRole.AcceptRole)
        keep=box.addButton(keepText, QMessageBox.ButtonRole.ActionRole)
        cancel=box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(recompute)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton()==recompute:
            return True
        return False if box.clickedButton()==keep else None

    def statusNotice(self, notice):
        '''
        statusNotice shows a notice before the prompt of the guided marking. Where there is no room for both the notice is
        alone for a few seconds, then the prompt comes back.
        '''
        prompt=self.statusBar.currentMessage()
        if not prompt or self.statusBar.fontMetrics().horizontalAdvance(notice+prompt)<=self.statusMessageRoom():
            self.statusBar.showMessage(notice+prompt)
            return
        def promptBack():
            if self.statusBar.currentMessage()==notice:
                # the prompt of now: the marking may have gone on, up to another notice like this one
                self.updateFishGuide()
        self.statusBar.showMessage(notice)
        QTimer.singleShot(NOTICE_TIME, self, promptBack)

    def calibrationValue(self):
        # the calibration in use as it goes into a statement
        return "'"+sqlQuote(self.calibrationName)+"'" if self.calibrationName else 'NULL'

    def makeDB(self):
        file=open('../db/Project.db.sql')
        sql_script=file.read()
        statements=sql_script.split(';')
        for statement in statements:
            if statement.strip() !='':
                statement=statement.replace('\t', ' ')
                statement=statement.replace('\n', '')
                try:
                    self.dataDB.dbExec(statement)
                except:
                    pass


    def getVideoFrames(self, imPath):
        '''
        Video mode counterpart of getImageFiles: opens the one video in imPath and
        returns the same {frame: [timestamp, file name]} dict, frames numbered from 0.
        '''
        type=self.settings['ImageFileType'].strip().lower()
        videoFiles=[f for f in os.listdir(str(imPath)) if f.lower().endswith('.'+type)]
        if len(videoFiles)!=1:
            QMessageBox.warning(self, "ERROR", imPath+" must contain exactly one ."+type+" video, found "+str(len(videoFiles))+".")
            return None
        try:
            video=videoSource.videoSource(os.path.join(str(imPath), videoFiles[0]))
        except:
            self.showError()
            return None
        self.videoSources[imPath]=video
        return {frame:[video.frameTime(frame), videoFiles[0]] for frame in range(video.frameCount)}

    def releaseVideos(self):
        for video in self.videoSources.values():
            video.release()
        self.videoSources={}
        self.requestedIndex=None

    def getImageFiles(self,  imPath,  progressbar):
        if self.videoMode:
            return self.getVideoFrames(imPath)
        try:
            #  check if the cached directory structure exists
            # left images
#            if QFile(imPath+'.imListCache').exists(): # weve alread loaded this one
#                icacheFile = open(imPath + '.imListCache')
#                imageFileDict = pickle.load(icacheFile)
#                icacheFile.close()
#            else:#  get the directory listing
            imageFileDict={}
            if 'ImageFileType' in self.settings:
                type=self.settings['ImageFileType']
            else:
                type='jpg'
            lastProgress = 0
            totalFrames = len(os.listdir(str(imPath) ))
            i=1
            goodtimestamp=True
            # match the extension case-insensitively (Linux glob is case-sensitive)
            imageFiles=[f for f in os.listdir(str(imPath)) if f.lower().endswith('.'+type.lower())]
            for imageFile in imageFiles:
                file=os.path.join(str(imPath), imageFile)
                imageFrame=int(imageFile[max([(self.imgNumInds[0]-1), 0]):self.imgNumInds[1]])
                if self.settings['ImageTimestampType'].lower()=='in_file_name':
                    try:
                        dateStartInd=self.imgTimestamp[1]-1# for python's sake
                        if self.imgTimestamp[0]=='DyyyyMMdd-Thhmmss.zzz':
                            trim=3
                            pydateformat='D%Y%m%d-T%H%M%S.%f'
                        else:
                            pydateformat=self.imgTimestamp[0]
                            trim=0
                        try:
                            timestamp=datetime.strptime(imageFile[dateStartInd:dateStartInd+len(datetime.now().strftime(pydateformat))-trim], pydateformat)
                            goodtimestamp=True
                        except:
                            goodtimestamp=False
                            timestamp=None

                    except:# fix this in the future?
                        goodtimestamp=False
                        timestamp=None
                elif  self.settings['ImageTimestampType'].lower()=='exif':
                    try:
                        img = Image(open(file, 'rb'))
                        if img.has_exif:
                            goodtimestamp=True
                            timestamp=datetime.strptime(img.datetime,'%Y:%m:%d %H:%M:%S')
                        else:
                            goodtimestamp=False
                            timestamp=None
                    except:
                            goodtimestamp=False
                            timestamp=None
                else:
                    goodtimestamp=False
                    timestamp=None
                    
                imageFileDict.update({imageFrame:[timestamp, imageFile]})
                #  signal our progress
                progress = int((i / float(totalFrames)) * 100)
                if (progress !=  lastProgress):
                    lastProgress = progress
                    progressbar.setValue(progress)
                i+=1
#                icacheFile = open(imPath + '.imListCache', 'wb')
#                pickle.dump(imageFileDict, icacheFile)
#                icacheFile.close()
            if not goodtimestamp:
                QMessageBox.warning(self, "ERROR", "Timestamp could not be extracted from file name. Check the profile setup!")
            
            return imageFileDict
        except:
            self.showError()

    def viewApplicationDB(self):
        dlg=viewapplicationdbdlg.ViewApplicationDBDlg(self)
        dlg.exec()
        
    def directEditDBTables(self):
        dlg=directeditDBdlg.DirectEditDBDlg(self)
        dlg.exec()
##############################2. GV FUNCTIONS ######################################



    def showHelpImage(self):
        '''
        showHelpImage shows the welcome page (the photo of the fish is on it), unless a deployment has been loaded since.
        '''
        if self.appDB==None:
            self.close()

        if self.deployment is None:
            self.showWelcome()

    def showAdjustmentsDialog(self):
        if self.sender()==self.adjLeftBtn:
            viewer, other = self.gvLeft, self.gvRight
        else:
            viewer, other = self.gvRight, self.gvLeft
        if viewer.adjustmentDialog.isVisible():
            viewer.adjustmentDialog.raise_()
            viewer.adjustmentDialog.activateWindow()
            return
        if other.adjustmentDialog.isVisible():
            other.adjustmentDialog.reject()
        viewer.showAdjustmentsDialog()

    def fitCameraViews(self, onlyUnzoomed=False):
        if not onlyUnzoomed:
            self.cameraViewStates.clear()
            self.zoomBtn=0
        for view in (self.gvLeft, self.gvRight):
            if not view.imgPixmap.isNull() and (not onlyUnzoomed or view.zoomLevel == 0):
                view.fillExtent()
                view.centerOnPoint(view.sceneRect().center())

    def __changeImage(self):
        '''
        This method is called whenever the images are changed, either by
        adjusting brightness, gamma, or contrast or by moving the image
        slider.
        '''
        self.markUndoHistory.clear()
        if self.noLoad:
            # no deployment (an old row of the Measurements panel, a slider that is still moving): there are no images to read
            return
        try:
            for view in (self.gvLeft, self.gvRight):
                if not view.imgPixmap.isNull():
                    self.cameraViewStates[view]=view.viewState()
            #  tell the fetchers to send us an new/adjusted image
            if self.recordBtn.isChecked():
                self.deSelect()
                self.clearMarks()
                # deal with orphaned stereo pair
                self.pairPoints=[]
                # and with a fish being marked: the scene is rebuilt, start again from its head
                self.fishStep=0
                self.fishLines={}
                # deal with the grid
                if not self.gridSetup['PersistentGrid'] and self.gridCheck.isChecked():
                    self.gridCheck.setChecked(False)
                    self.gridBoxAction()
                for obj in [self.gvLeft, self.gvRight]:
                    obj.removeScene()
                    obj.createScene()
            
            if self.videoMode:
                self.requestFrames()
            self.LFile=self.readImage(self.gvLeft)
            self.RFile=self.readImage(self.gvRight)
            if self.imageSlider.value()>len(self.leftImageFrames)-1:
                return
            currentFrame=self.leftImageFrames[self.imageSlider.value()]
            self.frameBox.setText(str(currentFrame))
            self.updateDetachedCameraStatus()
            self.updateTimeLabel(currentFrame)
            
            if self.measureBtn.isChecked():
                    self.measureBtn.setChecked(False)
            self.updateLinkDisplay()
            if self.recordBtn.isChecked():
                self.reloadData()
                self.incrementCounters()
            else:
                # read only
                self.showAnnotations()
            self.currentTarget=0
            self.updateFishGuide()
            self.tracksDock.frameChanged()
            if self.gridSetup['PersistentGrid'] and self.gridCheck.isChecked():
                self.gridBoxAction()
            if self.camtrawlMetadataFlag:
                # check to see if this has already had an entry in the metadata table
                query = self.dataDB.dbQuery("SELECT frame_number FROM frame_metadata WHERE frame_number = "+self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
                got_frame, =query.first()
                if got_frame==None:
                    self.getCamtrawlMetadataValues(self.imageSlider.value())

            
            
        except:
            self.showError()

    def getCamtrawlMetadataValues(self,  frame):
        if int(frame) in self.metadata.sensorData['CTControl']['$OHPR']:
            attitudeString = self.metadata.sensorData['CTControl']['$OHPR'][int(frame)]
            stringParts = attitudeString.split(',')
            depth = '%.1f' % (float(stringParts[5]))
            # populate line boxes
            self.metadataLineEdits[0].setText(depth)
            self.metadataLineEdits[1].setText(stringParts[2])
            self.metadataLineEdits[2].setText(stringParts[1])
            self.metadataLineEdits[3].setText(stringParts[3])

    def requestFrames(self):
        '''
        requestFrames tells both videos which frame is about to be shown, so that they are read at the same time, and
        which ones come next if the user goes on the same way: they are read while the user looks at this one.
        '''
        index=self.imageSlider.value()
        before=self.requestedIndex
        if index==before or index>len(self.leftImageFrames)-1:
            return
        following=[]
        if self.stepMade:
            target=self.stepTarget(index, *self.stepMade)
            while len(following)<16 and target!=(following or [index])[-1]:
                following.append(target)
                target=self.stepTarget(target, *self.stepMade)
        elif not self.playBtn.isChecked():
            following=[index+1]
        elif before is not None and 0<index-before<=2:
            # when playback skips more frames there is no knowing which one is next
            following=[index+1+i for i in range(5)]
        self.requestedIndex=index
        following=[self.leftImageFrames[i] for i in following if 0<=i<len(self.leftImageFrames)]
        frame=self.leftImageFrames[index]
        for imPath, frames in ((self.LPath, self.leftImageDict), (self.RPath, self.rightImageDict)):
            if frame in frames:
                self.videoSources[imPath].request(frame, following)

    def readImage(self, gvObj):
        if self.imageSlider.value()>len(self.leftImageFrames)-1:
            return
        currentFrame=self.leftImageFrames[self.imageSlider.value()]
        try:
            if gvObj==self.gvLeft:
                imFile=self.leftImageDict[currentFrame][1]
                imTime=self.leftImageDict[currentFrame][0]
                imPath=self.LPath
            else:
                if currentFrame in self.rightImageDict:
                    imFile=self.rightImageDict[currentFrame][1]
                    imTime=self.rightImageDict[currentFrame][0]
                    imPath=self.RPath
                else:
                    gvObj.clearViewer()# this camera has no image for the frame
                    return
            imgFileLoc=imPath+imFile

            #  create the timestamp string
            if imTime:
                #self.dtString = dateTime.toString('yyyy-MM-dd hh:mm:ss.zzz')
                self.dtString = imTime.strftime('%Y-%m-%d %H:%M:%S.%f')
            else:
                self.dtString = ''
            if self.videoMode:
                image=self.videoSources[imPath].getFrame(currentFrame)
                if image is None:
                    gvObj.clearViewer()
                    return
                gvObj.setImageFromCvImage(image)
            else:
                gvObj.setImageFromFile(imgFileLoc)
            state=self.cameraViewStates.get(gvObj)
            if state is None:
                gvObj.fillExtent()
                gvObj.centerOnPoint(gvObj.sceneRect().center())
            else:
                gvObj.restoreViewState(state)
            self.activeMark[gvObj]=None
            self.mouseInWidget(self.mousebits[0], self.mousebits[1], self.mousebits[2])
            return imgFileLoc

        except:
            # the image of the previous frame must not stand in for one that can't be read
            gvObj.clearViewer()
            self.showError()

    def mouseInWidget(self, imageObj, location, modifier):
        if imageObj==None:
            return
        #  you can use the mouseMoveEvent signal to provide a current pixel location
        #  on your GUI say in the status bar
        winsize=self.closeupWinSize
        source=QRect(max(int(round(location.x())-winsize/2), 0),max(int(round(location.y())-winsize/2), 0) , winsize, winsize)
        dest=QPixmap(256, 256)
        paint=QPainter(dest)
        paint.drawPixmap(QRect(0, 0, 256, 256), imageObj.imgPixmap,source)
        mark = QPolygonF()
        mark.append(QPointF(128,128-10))
        mark.append(QPointF(128,128+10))
        mark.append(QPointF(128,128))
        mark.append(QPointF(128-10,128))
        mark.append(QPointF(128+10,128))
        mark.append(QPointF(128,128))
        pen = QPen(QColor(255, 255, 0), 255)
        pen.setWidthF(1)
        paint.setPen(pen)

        paint.drawPolyline(mark)
        paint.end()
        self.closeup.imgLabel.setPixmap(dest)
        self.mousebits=[imageObj, location, modifier]

    def speedSet(self):
        try:
            scale=float(self.guiSettings['PlaybackSpeedAdjust'])
        except (TypeError, ValueError):
            scale=0
        if not 0<scale<inf:
            # also for the settings dialog and for the value stored on exit
            scale=self.guiSettings['PlaybackSpeedAdjust']=1.0
        self.playSpeed=float(self.playSpeedSlider.value())*scale
        self.playTimer.setInterval(int(1./self.playSpeed*1000))
        # restart the playback clock at the new speed
        self.playStartIndex=None

    def play(self):
        if self.playBtn.isChecked():
            if self.recordBtn.isChecked() and (self.measureBtn.isChecked() or self.fishStep or self.pairPoints):
                self.playBtn.setChecked(False)
                self.playTimer.stop()
                self.updatePlayButton()
                self.statusBar.showMessage('Finish marking, or press Esc, before starting playback.', 4000)
                return
            self.playStartIndex=None
            self.playTimer.start()
        else:
            self.playTimer.stop()
        self.updatePlayButton()

    def stopPlay(self):
        if self.playBtn.isChecked():
            self.playBtn.setChecked(False)
            self.play()

    def moveSlider(self):
        '''
        moveSlider shows the frame the playback clock has reached. When drawing the two images
        takes longer than the frame interval, the frames in between are skipped and the video
        still plays at the chosen speed.
        '''
        if self.recordBtn.isChecked() and (self.measureBtn.isChecked() or self.fishStep or self.pairPoints):
            self.stopPlay()
            return
        frameIndex=self.imageSlider.value()
        if frameIndex>=self.imageSlider.maximum():
            # end of the deployment
            self.stopPlay()
            self.statusBar.showMessage('Last frame.', 4000)
            return
        if self.playStartIndex is None or frameIndex!=self.playLastIndex:
            # start, new speed, or the slider was moved by hand: count from the current frame
            self.playStartIndex=frameIndex
            self.playClock.start()
        targetIndex=self.playStartIndex+int(self.playClock.elapsed()/1000.*self.playSpeed)+1
        if targetIndex<=frameIndex:
            return
        if targetIndex-frameIndex>videoSource.MAX_GRAB:
            # this computer can't keep up: a longer jump would be a slow seek in the video,
            # so go on from here instead of falling further behind the clock
            targetIndex=frameIndex+videoSource.MAX_GRAB
            self.playStartIndex=None
        targetIndex=min(targetIndex, self.imageSlider.maximum())
        self.playLastIndex=targetIndex
        # Use the same path as the navigation buttons, saving comments and metadata while recording.
        self.goToIndex(targetIndex)

#####################4. UI FUNCTIONS########################################

    def btnPress(self):
        for btn in [self.measureBtn]:
            if btn.isChecked():
                btn.setChecked(False)
        if self.pressTime.elapsed()<250:# user double clicked
            if self.spcSelDlg.exec() and self.spcSelDlg.listWidget.currentIndex().row()>-1:
                new_spc=self.spcSelDlg.listWidget.currentItem().text()
                # check to see if it is already in the button list
                ind=self.speciesList.index(new_spc)
                if ind<len(self.spcButtons):# new species is already attached to a button
                    # switch sort orders
                    old_sort=str(ind+1)
                else:# new species is coming in hot
                    old_sort="NULL"
                    
                btn=self.sender()
                old_spc=btn.text()
                new_sort=str(self.spcButtons.index(btn)+1)
                # update db
                self.appDB.dbExec("UPDATE SPECIES_SETUP SET sort_order="+old_sort+" WHERE species_group='"+sqlQuote(old_spc)+"' AND species_collection='"+sqlQuote(self.speciesCollection)+"'")
                self.appDB.dbExec("UPDATE SPECIES_SETUP SET sort_order="+new_sort+" WHERE species_group='"+sqlQuote(new_spc)+"' AND species_collection='"+sqlQuote(self.speciesCollection)+"'")
                self.setupSpcBtns()
        else:
            self.pressTime.start()
            if self.sender() in self.spcButtons:
                templist=list(self.spcButtons)
                templist.remove(self.sender())
            for btn in templist:
                btn.setChecked(False)

    def btnRelease(self):
        self.incrementCounters()
        self.tracksDock.speciesChosen()

    def event(self, event):
        if (event.type() == QEvent.KeyPress):
            self.__keyPressEvent(None, event)
            return True
        else:
            return QMainWindow.event(self, event)

    def __keyPressEvent(self, ivObj, ev):
        if self.noLoad:
            return
        if ev.matches(QKeySequence.StandardKey.Undo):
            self.undoLastMark()
            return
        # which key is being held down
        self.key=ev.key()

        if ev.key() == 65:
            if ev.isAutoRepeat() or not self.computeMatchBox.isEnabled():
                # a held key toggles once
                return
            if self.computeMatchBox.isChecked():
                self.computeMatchBox.setChecked(False)
            else:
                self.computeMatchBox.setChecked(True)
                
        elif (ev.key() == Qt.Key_Delete):
            if ivObj is self.measurementsDock.table:
                self.measurementsDock.requestDelete()
            else:
                self.deleteSelMark()


        elif (ev.key() == Qt.Key_Home):
            # linking targets is part of recording: outside Record the marks are read only
            if self.recordBtn.isChecked() and not ev.isAutoRepeat():
                self.linkBtn.trigger()

        # navigate though images
        elif ev.key() in [ Qt.Key_Right, Qt.Key_Left]:
            # the navigation buttons come to the same place
            self.stepFrame(1 if ev.key() == Qt.Key_Right else -1, ev.modifiers() == Qt.ControlModifier)

        elif (ev.key() == Qt.Key_Escape):
            if self.linkBtn.isChecked():
                self.cancelLink()
                if not self.fishStep and not self.pairPoints:
                    return
            halfPair=len(self.pairPoints)==1 # a pair that was started and is being cancelled
            if halfPair:
                # get the zoom state before the marks are cleared
                lZoom=self.gvLeft.zoomLevel
                rZoom=self.gvRight.zoomLevel
                if self.activeMark[self.gvLeft]:
                    lPoint=self.activeMark[self.gvLeft].mapToScene(self.activeMark[self.gvLeft].boundingRect().center())
                else:
                    lPoint=None
                if self.activeMark[self.gvRight]:
                    rPoint=self.activeMark[self.gvRight].mapToScene(self.activeMark[self.gvRight].boundingRect().center())
                else:
                    rPoint=None
            self.deSelect()
            self.clearMarks()
            self.activeLine[self.gvLeft]=None
            self.activeLine[self.gvRight]=None
            self.activeMark[self.gvLeft]=None
            self.activeMark[self.gvRight]=None
            try:
                if self.rubberBanding:
                    self.rubberBanding = False
            except:
                self.showError()

            self.__changeImage()
            if halfPair:
                # zoom back
                if lPoint!=None:
                    self.gvLeft.zoomToPoint(lPoint, lZoom)
                if rPoint!=None:
                    self.gvRight.zoomToPoint(rPoint, rZoom)
                self.pairPoints=[]
        
        elif (ev.key() == Qt.Key_Z):
            if ev.modifiers() == Qt.NoModifier and self.computeMatchBox.isChecked():
                self.undoLastMark()
                
    def __keyReleaseEvent(self,ivObj, ev):
        # no key is being held down right now

        if (ev.key() == Qt.Key_Shift):
            # in the guided fish marking the pending point waits for the other image (Esc cancels it)
            if  not self.stereoOnlyCheckBox.isChecked() and not self.fishGuideActive():
                if len(self.pairPoints)==1: #user lifted shift button  but didn't mean to
                    lZoom=self.gvLeft.zoomLevel
                    rZoom=self.gvRight.zoomLevel
                                # get the zoom state
                    if self.activeMark[self.gvLeft]:
                        lPoint=self.activeMark[self.gvLeft].mapToScene(self.activeMark[self.gvLeft].boundingRect().center())
                    else:
                        lPoint=None
                    if self.activeMark[self.gvRight]:
                        rPoint=self.activeMark[self.gvRight].mapToScene(self.activeMark[self.gvRight].boundingRect().center())
                    else:
                        rPoint=None
                    # find the pair
                    self.__changeImage()
                    # zoom back
                    if lPoint!=None:
                        self.gvLeft.zoomToPoint(lPoint, lZoom)
                    if rPoint!=None:
                        self.gvRight.zoomToPoint(rPoint, rZoom)
                    self.pairPoints=[]
        self.key=None



    def myWheelEvent(self, imageObj, ev):
        """
        Zoom using the wheel event.
        """

        #  ev is the Qt mouse wheel event structure. Important elements are:
        #   delta - which is +120 for a forward roll and -120 for a backward roll
        #   pos - which is the position as QPointF


        #  for this example we'll only zoom if we have an active mark in each
        #  image. This way the
        if (self.activeMark[self.gvLeft] or
            self.activeMark[self.gvRight]):

            #  For zooming in this example we'll zoom to our active mark. This
            #  means that when possible, the mark will be centered in the view.

            if (ev.angleDelta().y() > 0):
                #  mouse rolled forward - zoom in
                if self.activeMark[self.gvLeft]:
                    self.gvLeft.zoomToMark(self.activeMark[self.gvLeft], 1)
                if self.activeMark[self.gvRight]:
                    self.gvRight.zoomToMark(self.activeMark[self.gvRight], 1)
                self.zoomBtn=self.zoomBtn+1
            else:
                #  mouse rolled back - zoom out
                if self.activeMark[self.gvLeft]:
                    self.gvLeft.zoomToMark(self.activeMark[self.gvLeft], -1)
                if self.activeMark[self.gvRight]:
                    self.gvRight.zoomToMark(self.activeMark[self.gvRight], -1)
                self.zoomBtn=self.zoomBtn-1

#        else:
#            if (ev.angleDelta() > 0):
#                    self.gvLeft.scale( 1, 1)
#                    self.gvRight.scale( 1, 1)
#            else:
#                    self.gvLeft.zoomToPoint(ev.pos(), -1)
#                    self.gvRight.zoomToPoint(ev.pos(), -1)

    def deSelect(self):
        for items in self.__selectedItems:
            items.setSelected(False)
        self.activeMark [self.gvRight]=None
        self.activeMark [self.gvLeft]=None
        self.__selectedItems=[]


    def imageClick(self, imageObj, clickLoc, button, currentKbKey, item):
        if self.recordBtn.isChecked():
            self.stopPlay()
        # whatever the click did (the handler has many ways out), the epipolar hints show the pair it left half done
        before=None
        if (button == Qt.MouseButton.LeftButton and not self.noLoad and self.recordBtn.isChecked()
                and not self.measureBtn.isChecked() and not self.makeBoxes):
            before=self.captureMarkUndo()
        try:
            self.handleImageClick(imageObj, clickLoc, button, currentKbKey, item)
        finally:
            self.updateEpipolar()
            if before is not None:
                after=self.captureMarkUndo()
                # linking an existing target is not a mark: there is nothing to undo
                relinked=before['rows']['targets']!=after['rows']['targets'] and before['targets']==after['targets']
                if not relinked and (before['rows'], before['state']['pair'], before['state']['step'], before['state']['lines']) != (
                        after['rows'], after['state']['pair'], after['state']['step'], after['state']['lines']):
                    self.markUndoHistory.append((before, after))
                    self.markUndoHistory=self.markUndoHistory[-100:]

    def captureMarkUndo(self):
        views=(self.gvLeft, self.gvRight)
        lines=[]
        for view, item in self.fishLines.items():
            line=item.getLine()
            lines.append((views.index(view), line.x1(), line.y1(), line.x2(), line.y2()))
        scope=(self.activeProject, self.deployment, int(self.frameText()))
        # a mark made now is linked to this fish, which changes its ID
        names=targetlinks.names(self.dataDB.db, self.deployment, tuple(self.linkData)) if self.linkData else []
        return dict(scope=scope, rows=annotationundo.capture(self.dataDB.db, scope), targets=self.frameTargets(), names=names, state=dict(
            pair=[(views.index(view), x, y) for view, x, y in self.pairPoints],
            # another fish may have been chosen since: the half marked one has its own number
            pairTarget=self.pointMarks.get(self.theOtherTarget, (self.currentTarget,))[0],
            step=self.fishStep, target=self.currentTarget, fishTarget=self.fishTarget,
            head=[(point.x(), point.y()) for point in self.fishHead] if self.fishHead else None,
            lines=lines, measurement=self.measurementBox.currentText(),
            species=next((i for i, button in enumerate(self.spcButtons) if button.isChecked()), None),
            gridSpecies=set(self.speciesInGrid), links=list(self.linkData)))

    def frameTargets(self):
        query=dbConnection.execute(self.dataDB.db, 'SELECT target_number FROM targets WHERE deployment_id=? AND frame_number=?',
                                   (self.deployment, int(self.frameText())))
        targets=set()
        while query.next():
            targets.add(query.value(0))
        return targets

    def undoLastMark(self):
        """Undo one marking click, including a pending head or tail of a stereo fish."""
        if (self.noLoad or not self.recordBtn.isChecked() or self.dataDB is None
                or self.measureBtn.isChecked() or self.makeBoxes or not self.markUndoHistory):
            return
        before, after=self.markUndoHistory[-1]
        scope=(self.activeProject, self.deployment, int(self.frameText()))
        try:
            if scope != after['scope'] or annotationundo.capture(self.dataDB.db, scope) != after['rows']:
                # A separate edit must never be overwritten by an older click snapshot.
                self.markUndoHistory.clear()
                return
            added=after['targets']-before['targets']
            with targetlinks.transaction(self.dataDB.db):
                # a mark linked between two others: join its neighbours again before its row goes
                for target in added:
                    targetlinks.delete_target(self.dataDB, self.deployment, (scope[2], target))
                annotationundo.restore(self.dataDB.db, scope, before['rows'])
                if added:
                    targetlinks.restore_names(self.dataDB.db, before['names'])
            self.markUndoHistory.pop()
            self.restoreMarkUndo(before['state'])
        except Exception:
            self.showError()

    def restoreMarkUndo(self, state):
        # Redraw annotations only: retain the images, zoom, grid and unsaved frame metadata.
        views=(self.gvLeft, self.gvRight)
        self.clearEpipolar()
        self.theOtherTarget=None
        self.fishLines={}
        self.pairPoints=[]
        self.currentTarget=state['target']
        self.redrawMarks()
        self.fishTarget=state['fishTarget']
        self.fishHead=[QPointF(x, y) for x, y in state['head']] if state['head'] else None
        self.fishStep=state['step']
        self.measurementBox.setCurrentText(state['measurement'])
        self.speciesInGrid=set(state['gridSpecies'])
        self.linkData=list(state['links'])
        self.linkBtn.setChecked(bool(self.linkData))
        self.updateLinkDisplay()
        self.spcInd=state['species']
        for i, button in enumerate(self.spcButtons):
            button.setChecked(i == self.spcInd)
        self.pairedTarget=all(self.activeMark.values())
        self.fishHeadMarks=[self.activeMark[view] for view in views]
        for index, x, y in state['pair']:
            view=views[index]
            color=self.spcColors[self.spcInd]
            marker=view.addMark(QPointF(x, y), style='o', color=color, size=1.0, thickness=1.0,
                                alpha=255, selectThickness=self.selThickness, selectColor=self.selColor)
            species=self.spcButtons[self.spcInd].text()[:self.guiSettings['LabelSpeciesParam']]
            marker.addLabel(str(state['pairTarget'])+' '+species, color=color, offset=self.textOffset,
                            name='tnumber', size=self.guiSettings['LabelTextSize'])
            if not self.labelCheck.isChecked():
                marker.hideLabels(None)
            self.pointMarks[marker]=[state['pairTarget'], view]
            self.theOtherTarget=marker
            self.pairPoints.append([view, x, y])
        for index, x1, y1, x2, y2 in state['lines']:
            view=views[index]
            line=view.addDimensionLine(QPointF(x1, y1), QPointF(x2, y2),
                taillength=self.guiSettings['MeasureLineTailLength'], thickness=self.guiSettings['MeasureLineWidth'],
                color=self.guiSettings['TargetLineColor'])
            self.fishLines[view]=line
            self.lineMarks[line]=[self.fishTarget, view, state['measurement']]
        self.clearMeasureChip()
        self.previousLineName=None
        self.incrementCounters()
        self.updateTimelineMarks()
        self.measurementsDock.refresh()
        if self.showDataCheck.isChecked():
            self.datadlg.refreshView()
        self.updateFishGuide()
        self.updateEpipolar()

    def redrawMarks(self):
        '''
        redrawMarks draws the points and lines of the frame again from the data, leaving the images, the zoom, the
        grid and the frame data being typed as they are.
        '''
        self.deSelect()
        for item, info in list(self.pointMarks.items()) + list(self.lineMarks.items()):
            info[1].removeItem(item)
        self.pointMarks={}
        self.lineMarks={}
        self.activeLine={view: None for view in (self.gvLeft, self.gvRight)}
        self.reloadData(annotationsOnly=True)
        for item, (target, view) in self.pointMarks.items():
            if target == self.currentTarget:
                self.activeMark[view]=item

    def speciesEdited(self):
        '''A species was changed in the Data view.'''
        self.measurementsDock.refresh()
        # what is half done keeps its marks (they show the new species at the next redraw), and training boxes
        # have a species of their own
        if not (self.measureBtn.isChecked() or self.fishStep or self.pairPoints or self.makeBoxes):
            self.redrawMarks()
            self.selectValueFromTable(int(self.frameText()), self.currentTarget, None)

    def handleImageClick(self, imageObj, clickLoc, button, currentKbKey, item):
        if self.noLoad:
            return
        if not self.recordBtn.isChecked():
            if button==Qt.MouseButton.RightButton:
                frame=int(self.frameText())
                target=next((self.pointMarks[mark][0] for mark in item if mark in self.pointMarks), None)
                if target is not None:
                    self.showMeasurement(frame, target)
                elif self.annotationFocus is not None:
                    self.annotationFocus=None
                    self.showAnnotations()
                self.measurementsDock.selectTarget(frame, target)
            return
        shiftClick=QGuiApplication.queryKeyboardModifiers()==Qt.ShiftModifier
        # In link mode a normal click on an existing mark selects it.
        if self.linkBtn.isChecked() and not self.fishStep and not self.pairPoints:
            canMark=bool(self.linkData) and self.linkData[0]!=int(self.frameText())
            markNew=canMark and button==Qt.MouseButton.LeftButton and shiftClick
            if not markNew and any(mark in self.pointMarks for mark in item):
                button=Qt.MouseButton.RightButton
            elif not canMark:
                self.updateLinkDisplay()
                return
            elif int(self.frameText()) in (frame for frame, _ in targetlinks.members(self.dataDB.db, self.deployment, tuple(self.linkData))):
                self.statusBar.showMessage('This fish already has a target in this frame. Click it, or press Esc to mark another fish.', 4500)
                return
        # selection code
        if button==Qt.MouseButton.RightButton:
            # first deselect everything
            self.deSelect()
            remList=[]
            for i in item:
                if not i in self.pointMarks and not i in self.boxMarks:
                    remList.append(i)
            for i in remList:
                item.remove(i)
            if len(item)>0:# we only want to select non temp marks!


                item=item[0]
                item.setSelected(True)
                self.__selectedItems.append(item)
                self.pairedTarget=False

                if item in self.pointMarks:#these are the points
                    self.activeMark [imageObj]=item
                    # check for paired item
                    target_number = int(self.pointMarks[item][0])
                    self.currentTarget=target_number
                    # get target level annotator
                    query = self.dataDB.dbQuery("SELECT annotator FROM TARGETS WHERE frame_number = "+self.frameText()+" and target_number="+str(self.currentTarget)+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
                    current_tator, =query.first()
                    if current_tator==None:
                        current_tator=''
                    self.annotatorLabel.setText(current_tator)
                    
                    for pairItem, info in self.pointMarks.items():
                        if info[0]==target_number:
                            if not info[1]==imageObj:
                                pairItem.setSelected(True)
                                self.pairedTarget=True
                                self.__selectedItems.append(pairItem)
                                if imageObj==self.gvLeft:
                                    self.activeMark [self.gvRight]=pairItem
                                else:
                                    self.activeMark [self.gvLeft]=pairItem
                if self.showDataCheck.isChecked():
                    self.selectValueFromImage()# this is to send delection signal to data view window and select the appropriate row
                if item in self.pointMarks:
                    frame=int(self.frameText())
                    self.pickLinkTarget(frame, self.currentTarget)
                    self.measurementsDock.selectTarget(frame, self.currentTarget)
                else:
                    self.measurementsDock.selectTarget(None, None)
            else:
                self.measurementsDock.selectTarget(None, None)
        else:
            try:
                if self.missingImage(imageObj):
                    return
                if self.fishGuideActive() and imageObj!=self.fishImage():
                    # the dimmed image waits for its turn
                    return
                otherObj=self.gvRight if imageObj==self.gvLeft else self.gvLeft
                if self.measureBtn.isChecked():
                    if self.computeMatchBox.isChecked() and self.missingImage(otherObj):
                        return
                    dimLine = imageObj.startDimensionLine(clickLoc, taillength=self.guiSettings['MeasureLineTailLength'],  thickness=self.guiSettings['MeasureLineWidth'], color=self.guiSettings['TargetLineColor'])
                    self.rubberBanding = True
                    #check to see if we already have amark on this gv?
                    old_line=None
                    for lineObj, descriptor in self.lineMarks.items():
                        if descriptor[1]==imageObj and descriptor[0]==self.currentTarget and descriptor[2]==self.measurementBox.currentText():# we already have a dimension line for this target in this image
                            old_line=lineObj
                            break
                    if old_line:# we do, get rid of it
                        del self.lineMarks[old_line] 
                        imageObj.removeItem(old_line)
                    self.lineMarks.update({dimLine:[self.currentTarget, imageObj, self.measurementBox.currentText()]})
                    

                else:

                    # add a species count marker
                    # check to see if any species is selected
                    self.spcInd=None
                    for btn in self.spcButtons:
                        if btn.isChecked():
                            self.spcInd=self.spcButtons.index(btn)
                            break
                    if not self.spcInd==None:# theres some kind of class selected
                        if item:
                            remList=[]
                            for i in item:
                                if not i in self.pointMarks:
                                    remList.append(i)
                            for i in remList:
                                item.remove(i)

                        # once a fish is started its other points need no Shift
                        stereoClick=shiftClick or self.stereoOnlyCheckBox.isChecked() or self.fishStep>0
                        if stereoClick:
                            if not self.stereoAvailable():
                                return
                            if self.computeMatchBox.isChecked() and not self.pairPoints and self.missingImage(otherObj):
                                return
                            if self.fishStep>=2:
                                self.addTailPoint(imageObj, clickLoc)
                                return
                            style='o'
                            col=self.spcColors[self.spcInd]
                            if len(self.pairPoints)>0:
                                if imageObj in self.pairPoints[0]:
                                    return
                        else:
                            style='+'
                        # extract color from button?
                        btn=self.spcButtons[self.spcInd]
                        colstr=re.findall(r'\d+', btn.styleSheet())
                        col=[int(colstr[0]), int(colstr[1]), int(colstr[2])]

                        if self.recordBtn.isChecked():
                            # check to see if in grid boundary, if needed
                            if self.gridSetup['CellBoundary'] and self.gridCheck.isChecked():
                                if self.randomCellBounds is not None:
                                    if clickLoc.x()<self.randomCellBounds[0] or clickLoc.x()>self.randomCellBounds[1] or clickLoc.y()<self.randomCellBounds[2] or clickLoc.y()>self.randomCellBounds[3]:
                                        QMessageBox.warning(self, "ERROR", "Target not within selected grid cell! If you don't want this, check grid setup.")
                                        return
                            # add the mark
                            query = self.dataDB.dbQuery("SELECT max(target_number) FROM targets WHERE frame_number = "+self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
                            target_count, =query.first()
                            if target_count!=None:
                                self.currentTarget=int(target_count)+1
                            else:# no targets yet for this frame
                                self.currentTarget=1
                            if self.makeBoxes:
                                imageObj.startRubberBand(clickLoc, color=self.spcColors[self.spcInd],thickness=self.guiSettings['BoxLineThickness'])

                                self.rubberBanding = True
                                return# we are just rubberbanding, no need to do anythin else


                            marker = imageObj.addMark(clickLoc, style=style, color=col,
                                                      size=1.0, thickness=1.0, alpha=255, selectThickness=self.selThickness,  selectColor=self.selColor)
                            spcLabel=''
                            if self.guiSettings['LabelSpeciesParam']>0 and (self.spcInd !=None):
                                spcLabel=self.spcButtons[self.spcInd].text()
                                if len(spcLabel)>self.guiSettings['LabelSpeciesParam']:
                                    spcLabel=spcLabel[0:self.guiSettings['LabelSpeciesParam']]

                            marker.addLabel(str(self.currentTarget)+" "+spcLabel, color=col, offset=self.textOffset, name='tnumber',  size=self.guiSettings['LabelTextSize'])
                            if not self.labelCheck.isChecked():
                                marker.hideLabels(None)


                            if stereoClick:# matched target
                                if len(self.pairPoints)<1:# have only half of the points for this matched target
                                    match=self.autoMatch(imageObj, clickLoc) if self.computeMatchBox.isChecked() else None
                                    if match is not None:# here we auto fill both points
                                        self.targetPosition=[]
                                        self.pairedTarget=True
                                        if  imageObj==self.gvLeft:
                                            self.targetPosition.append(QPointF(clickLoc.x(), clickLoc.y()))
                                            self.targetPosition.append(match)
                                            points=str(clickLoc.x())+","+str(clickLoc.y())+","+str(match.x())+","+str(match.y())
                                        else:
                                            self.targetPosition.append(match)
                                            self.targetPosition.append(QPointF(clickLoc.x(), clickLoc.y()))
                                            points=str(match.x())+","+str(match.y())+","+str(clickLoc.x())+","+str(clickLoc.y())
                                        self.calculate('point')
                                        # crate mark for other side
                                        self.theOtherTarget = otherObj.addMark(match, style=style, color=col,
                                                  size=1.0, thickness=1.0, alpha=255, selectThickness=self.selThickness,  selectColor=self.selColor)
                                        self.theOtherTarget.addLabel(str(self.currentTarget)+" "+spcLabel, color=col, offset=self.textOffset, name='tnumber',  size=self.guiSettings['LabelTextSize'])
                                        if not self.labelCheck.isChecked():
                                            self.theOtherTarget.hideLabels(None)
                                        self.pointMarks.update({marker:[self.currentTarget,  imageObj]})
                                        # and your twin too!

                                        if imageObj==self.gvLeft:
                                            self.activeMark [self.gvLeft]=marker
                                            self.activeMark [self.gvRight]=self.theOtherTarget
                                            self.pointMarks.update({self.theOtherTarget:[self.currentTarget,  self.gvRight]})
                                        else:
                                            self.activeMark [self.gvLeft]=self.theOtherTarget
                                            self.activeMark [self.gvRight]=marker
                                            self.pointMarks.update({self.theOtherTarget:[self.currentTarget,  self.gvLeft]})
                                        self.theOtherTarget=None
                                        tClass=self.spcButtons[self.spcInd].text()
                                        dt=datetime.now(timezone.utc)
                                        self.dataDB.dbExec("INSERT INTO targets (project, deployment_ID,frame_number, target_number, species_group, annotator, time_stamp)  "+
                                        "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'"+sqlQuote(tClass)+"','"+sqlQuote(self.annotator)+"','"+dt.strftime(self.timestamp_format)+"')")
                                        self.dataDB.dbExec("INSERT INTO points (project, deployment_ID,frame_number, target_number, point_label, LX, LY, RX, RY, X,Y,Z, range, error)  "+
                                        "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'range_to_target',"+points+","+str(self.targetStereoData[2])+","+
                                        str(self.targetStereoData[3])+","+str(self.targetStereoData[4])+","+str(self.targetStereoData[0])+","+str(self.targetStereoData[1])+")")
                                        self.showPointChip(self.currentTarget)
                                        self.pairPoints=[]

                                        self.pickLinkTarget(int(self.frameText()), self.currentTarget, marked=True)
                                        if self.guiSettings['ShowClassOnLabel']=='true':
                                            self.activeMark[self.gvLeft].setLabelText('tnumber', f"{self.currentTarget} {tClass}")
                                        if self.showDataCheck.isChecked():
                                            self.datadlg.refreshView()
                                        # the frame has a target now (the end of this handler, where the other paths do this, is skipped)
                                        self.updateTimelineMarks()
                                        self.incrementCounters()
                                        self.startFishTail()
                                        return

                                    if self.computeMatchBox.isChecked() and not self.fishGuideActive():
                                        # in mono mode the other image isn't on screen to click the point in it: there is no target
                                        imageObj.removeItem(marker)
                                        self.deSelect()
                                        self.currentTarget=0
                                        self.statusBar.showMessage("Auto Match isn't sure of this point: nothing was marked.", 4000)
                                        return
                                    self.pairPoints.append([imageObj, clickLoc.x(), clickLoc.y()])
                                    self.pairedTarget=False
                                    # active mark stuff
                                    self.activeMark [self.gvLeft]=None
                                    self.activeMark [self.gvLeft]=None
                                    self.theOtherTarget=marker
                                    if self.fishGuideActive():
                                        # head in the left image done, now the same point in the right one
                                        self.fishStep=1
                                        self.updateFishGuide()
                                        if self.computeMatchBox.isChecked():
                                            self.statusNotice(MATCH_UNSURE)
                                else:# this the second point of the pair
                                    if imageObj==self.gvLeft:
                                        self.activeMark [self.gvLeft]=marker
                                        self.activeMark [self.gvRight]=self.theOtherTarget
                                        self.theOtherTarget=None
                                    else:
                                        self.activeMark [self.gvLeft]=self.theOtherTarget
                                        self.activeMark [self.gvRight]=marker
                                        self.theOtherTarget=None

                                    self.targetPosition=[]
                                    self.pairedTarget=True
                                    if  imageObj==self.gvLeft:
                                        self.targetPosition.append(QPointF(clickLoc.x(), clickLoc.y()))
                                        self.targetPosition.append(QPointF(self.pairPoints[0][1], self.pairPoints[0][2]))
                                        points=str(clickLoc.x())+","+str(clickLoc.y())+","+str(self.pairPoints[0][1])+","+str(self.pairPoints[0][2])
                                    else:
                                        self.targetPosition.append(QPointF(self.pairPoints[0][1], self.pairPoints[0][2]))
                                        self.targetPosition.append(QPointF(clickLoc.x(), clickLoc.y()))
                                        points=str(self.pairPoints[0][1])+","+str(self.pairPoints[0][2])+","+str(clickLoc.x())+","+str(clickLoc.y())
                                    tClass=self.spcButtons[self.spcInd].text()
                                    self.calculate('point')
                                    dt=datetime.now(timezone.utc)
                                    self.dataDB.dbExec("INSERT INTO targets (project, deployment_ID,frame_number, target_number, species_group, annotator, time_stamp)  "+
                                    "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'"+sqlQuote(tClass)+"','"+sqlQuote(self.annotator)+"','"+dt.strftime(self.timestamp_format)+"')")
                                    self.dataDB.dbExec("INSERT INTO points (project, deployment_ID,frame_number, target_number, point_label, LX, LY, RX, RY, X,Y,Z, range, error)  "+
                                    "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'range_to_target',"+points+","+str(self.targetStereoData[2])+","+
                                    str(self.targetStereoData[3])+","+str(self.targetStereoData[4])+","+str(self.targetStereoData[0])+","+str(self.targetStereoData[1])+")")
                                    self.showPointChip(self.currentTarget)
                                    self.pairPoints=[]
                                    self.pickLinkTarget(int(self.frameText()), self.currentTarget, marked=True)

                                    if self.guiSettings['ShowClassOnLabel']=='true':
                                        self.activeMark[self.gvLeft].setLabelText('tnumber', f"{self.currentTarget} {tClass}")
                                    if self.showDataCheck.isChecked():
                                        self.datadlg.refreshView()
                                        ##########
                                    self.pairPoints=[]
                                    self.startFishTail()
                                        
                            else:# non-matched target
                                #set active mark for zooming
                                if imageObj==self.gvLeft:
                                    self.activeMark [self.gvLeft]=marker
                                    self.activeMark [self.gvRight]=None
                                else:
                                    self.activeMark [self.gvLeft]=None
                                    self.activeMark [self.gvRight]=marker
                                # set selection
                                if  imageObj==self.gvLeft:
                                    points=str(clickLoc.x())+","+str(clickLoc.y())+",NULL,NULL"
                                else:
                                    points="NULL,NULL,"+str(clickLoc.x())+","+str(clickLoc.y())
                                tClass=self.spcButtons[self.spcInd].text()
                                dt=datetime.now(timezone.utc)
                                if self.spcInd!=None:
                                    self.dataDB.dbExec("INSERT INTO targets (project, deployment_ID,frame_number, target_number, species_group,annotator, time_stamp)  "+
                                    "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'"+sqlQuote(tClass)+"','"+sqlQuote(self.annotator)+"','"+dt.strftime(self.timestamp_format)+"')")
                                    self.dataDB.dbExec("INSERT INTO points (project, deployment_ID,frame_number, target_number, point_label, LX, LY, RX, RY)  "+
                                    "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'single_image_mark',"+points+")")
                                    self.pairedTarget=False
                                    self.pickLinkTarget(int(self.frameText()), self.currentTarget, marked=True)
                                    if self.showDataCheck.isChecked():
                                        self.datadlg.refreshView()
                                    # add to speices in grid if grid is activated
                                    if self.gridCheck.isChecked():
                                        self.speciesInGrid.add(self.spcButtons[self.spcInd].text())
                            self.pointMarks.update({marker:[self.currentTarget,  imageObj]})
                            # the frame has a target now
                            self.updateTimelineMarks()
                self.incrementCounters()
            except:
                self.showError()
            
    def deleteSelMark(self):
        if not self.recordBtn.isChecked():
            # outside Record the marks are read only
            return
        if len(self.__selectedItems)>0:
            item =self.__selectedItems[0]# it it is a pair, grab just one
            reply=QMessageBox.warning(self, "WARNING", "Sure you want to delete the mark(s)?",  QMessageBox.Yes, QMessageBox.No)
            if reply==QMessageBox.No:
                return

            for i in self.__selectedItems:
                i.setSelected(False)
            self.__selectedItems=[]
            if item in self.pointMarks:
                target=self.pointMarks[item][0]
                if self.linkData==[int(self.frameText()), target]:
                    self.cancelLink()
                self.dataDB.dbExec("DELETE FROM lines WHERE frame_number = "+self.frameText()+" AND target_number = "+str(target)+"  AND deployment_ID='"+sqlQuote(self.deployment)+"'")
                self.dataDB.dbExec("DELETE FROM points WHERE frame_number = "+self.frameText()+" AND target_number = "+str(target)+"  AND deployment_ID='"+sqlQuote(self.deployment)+"'")
                targetlinks.delete_target(self.dataDB, self.deployment, (int(self.frameText()), target))
            elif item in self.boxMarks:
                boxTarget=self.boxMarks[item][0]
                self.dataDB.dbExec("DELETE FROM bounding_boxes WHERE frame_number = "+self.frameText()+" AND target_number = "+str(boxTarget)+"  AND deployment_ID='"+sqlQuote(self.deployment)+"'")
            self.__changeImage()
            self.measurementsDock.refresh()
            if self.showDataCheck.isChecked():
                self.datadlg.refreshView()
                # zoom back if there are any active targets in either frame
        self.incrementCounters()

    def fishGuideActive(self):
        '''
        The guided fish marking runs while recording stereo targets with a calibration: the head
        and then the tail are clicked in the left image and then in the right one, and the
        length is saved without pressing Measure Target.
        '''
        return (self.recordBtn.isChecked() and self.stereoRadio.isChecked() and not self.measureBtn.isChecked()
                and not self.trainBtn.isChecked() and getattr(self, 'mode', None)=='stereo')

    def fishImage(self):
        # the image waiting for the next click of the fish being marked
        if self.fishStep in (1, 3):
            return self.gvRight
        return self.gvLeft

    def updateFishGuide(self, *args):
        '''
        updateFishGuide dims the image that isn't waiting for a click and says in the status bar
        what to click next.
        '''
        if not self.fishGuideActive():
            self.fishStep=0
            # what was left half marked is not saved: the head in one image, or the tail line, goes (unless the image was
            # drawn again since)
            unsaved=[(self.lineMarks, view, line) for view, line in self.fishLines.items()]
            if self.pairPoints:
                unsaved.append((self.pointMarks, self.pairPoints[0][0], self.theOtherTarget))
            for marks, view, item in unsaved:
                if marks.pop(item, None):
                    view.removeItem(item)
            if unsaved:
                self.fishLines={}
                self.pairPoints=[]
                self.theOtherTarget=None
                self.updateEpipolar()
            self.gvLeft.setDimmed(False)
            self.gvRight.setDimmed(False)
            if self.linkBtn.isChecked():
                self.updateLinkDisplay()
            elif self.tracksDock and self.tracksDock.drawing:
                self.tracksDock.showHint()
            else:
                self.statusBar.clearMessage()
            return
        self.gvLeft.setDimmed(self.fishImage()!=self.gvLeft)
        self.gvRight.setDimmed(self.fishImage()!=self.gvRight)
        if self.linkBtn.isChecked() and self.fishStep==0:
            self.updateLinkDisplay()
        else:
            self.statusBar.showMessage(FISH_PROMPTS[self.fishStep])

    def missingImage(self, viewer):
        '''
        missingImage tells the user, in the status bar, that a camera has no image of the frame on screen.
        '''
        if viewer.image.enhancedData is not None:
            return False
        camera='left' if viewer is self.gvLeft else 'right'
        self.statusBar.showMessage('The '+camera+' camera has no image of this frame: nothing was marked.', 4000)
        return True

    def autoMatch(self, view, point, near=None):
        '''
        autoMatch is the point of the other image that matches a point clicked in view, or None when Auto Match isn't
        sure of it or its error is over Match Threshold: it is then left to the user. near is another point of the
        same fish, in the left and in the right image.
        '''
        column=lambda point: ny.array([[point.x()], [point.y()]])
        left=view is self.gvLeft
        otherObj=self.gvRight if left else self.gvLeft
        known=self.stereoComp.triangulatePoint(column(near[0]), column(near[1]))[0][:, 0] if near else None
        match=automatch.findMatch(self.stereoComp.calData, view.image.enhancedData, otherObj.image.enhancedData,
                                  (point.x(), point.y()), 'L' if left else 'R', known)
        if match is None:
            return None
        match=QPointF(*match)
        try:
            threshold=float(self.matchThresholdEdit.text())
        except ValueError:
            return match
        xL, xR=(column(point), column(match)) if left else (column(match), column(point))
        XL, XR=self.stereoComp.triangulatePoint(xL, xR)
        error=self.stereoComp.computeError(xL, self.stereoComp.projectPoint(XL, 'L'), xR, self.stereoComp.projectPoint(XR, 'R'))
        return match if error<=threshold else None

    def startFishTail(self):
        '''
        startFishTail is called when the head of a fish has been marked in both images: the tail
        comes next, left image first.
        '''
        if not self.fishGuideActive():
            return
        self.fishTarget=self.currentTarget
        self.fishHead=[QPointF(self.targetPosition[0]), QPointF(self.targetPosition[1])]
        self.fishHeadMarks=[self.activeMark[self.gvLeft], self.activeMark[self.gvRight]]
        self.fishLines={}
        self.fishStep=2
        self.updateFishGuide()

    def addTailPoint(self, imageObj, clickLoc):
        '''
        addTailPoint takes the tail of the fish: left image first, then the right one (found by
        Auto Match when it is ticked). With both, the length is computed and saved.
        '''
        tail=QPointF(clickLoc.x(), clickLoc.y())
        head=self.fishHead[0] if imageObj==self.gvLeft else self.fishHead[1]
        if QLineF(head, tail).length()<1:
            QMessageBox.warning(self, "ERROR", "The tail must be away from the head.")
            return
        self.fishLines[imageObj]=imageObj.addDimensionLine(head, tail, taillength=self.guiSettings['MeasureLineTailLength'],
                thickness=self.guiSettings['MeasureLineWidth'], color=self.guiSettings['TargetLineColor'])
        self.lineMarks.update({self.fishLines[imageObj]:[self.fishTarget, imageObj, self.measurementBox.currentText()]})
        if imageObj==self.gvRight:
            self.saveFishLength()
            return
        self.fishStep=3
        self.updateFishGuide()
        if self.computeMatchBox.isChecked():
            match=self.autoMatch(self.gvLeft, tail, self.fishHead)
            if match is None:
                self.statusNotice(MATCH_UNSURE)
            else:
                self.addTailPoint(self.gvRight, match)

    def saveFishLength(self):
        '''
        saveFishLength computes the fish length from its head and tail in both images and saves
        it as a line of the fish's target, like Measure Target does.
        '''
        lineL, lineR=self.fishLines[self.gvLeft], self.fishLines[self.gvRight]
        self.activeLine[self.gvLeft]=lineL
        self.activeLine[self.gvRight]=lineR
        self.calculate('line')
        self.activeLine[self.gvLeft]=None
        self.activeLine[self.gvRight]=None
        label=self.measurementBox.currentText()
        values=[str(v) for v in self.targetStereoData]
        self.deleteLine(self.fishTarget, label)
        self.dataDB.dbExec("INSERT INTO lines (project, deployment_ID,frame_number, target_number, line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2, X1, Y1, Z1, X2,Y2, Z2, Length, Error, calibration)  "+
            "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.fishTarget)+",'"+label+"',"+
            ",".join(values[3:17])+","+values[0]+","+values[2]+","+self.calibrationValue()+")")
        self.currentTarget=self.fishTarget
        self.pairedTarget=True
        if self.__selectedItems:
            # another fish was chosen while this one was marked: comments and Measure Target are for this one now
            self.selectValueFromTable(int(self.frameText()), self.fishTarget, None)
        self.fishStep=0
        self.fishLines={}
        self.updateFishGuide()
        name=self.nameMeasurement(self.fishTarget, label)
        self.refreshObservationLabels()
        self.showLineChip(name, self.fishTarget)
        # the chip shows the name and the length too
        notice=name+': '+label+' '+str(round(self.targetStereoData[0], 2))+' cm saved. '
        self.statusNotice(notice)
        if self.showDataCheck.isChecked():
            self.datadlg.refreshView()

    def deleteMeasurements(self, rowids):
        '''Delete the selected measurements in one transaction.'''
        if self.noLoad or self.dataDB is None or not self.recordBtn.isChecked():
            return
        if self.measureBtn.isChecked() or self.fishStep or self.pairPoints:
            self.statusBar.showMessage('Finish marking, or press Esc, before deleting measurements.', 4000)
            return
        self.stopPlay()
        try:
            db=self.dataDB.db
            where=' WHERE deployment_id=? AND rowid=?'
            selected=[]
            for rowid in set(rowids):
                query=dbConnection.execute(db, 'SELECT frame_number,target_number,line_label,name FROM lines'+where,
                                           (self.deployment, rowid))
                if query.next():
                    selected.append((rowid, query.value(0), query.value(1), query.value(2), query.value(3)))
                query.finish()
            if not selected:
                self.measurementsDock.refresh()
                return
            if len(selected)==1:
                _, frame, target, label, name=selected[0]
                title='Delete measurement'
                message=f'Delete {name or label or "measurement"} ({label or "measurement"}) from frame {frame}, target {target}?'
            else:
                title='Delete measurements'
                message=f'Delete the {len(selected)} selected measurements?'
            reply=QMessageBox.question(self, title, message+
                '\n\nTargets that lose their last measurement will also lose their points and labels.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if reply!=QMessageBox.StandardButton.Yes:
                return
            observations={(frame,target) for _,frame,target,_,_ in selected}
            removedTargets=set()
            targetWhere=' WHERE deployment_id=? AND frame_number=? AND target_number=?'
            with targetlinks.transaction(db):
                for rowid, *_ in selected:
                    dbConnection.execute(db, 'DELETE FROM lines'+where, (self.deployment, rowid))
                for frame, target in sorted(observations):
                    scope=(self.deployment, frame, target)
                    query=dbConnection.execute(db, 'SELECT 1 FROM lines'+targetWhere+' LIMIT 1', scope)
                    hasMeasurements=query.next()
                    query.finish()
                    if not hasMeasurements:
                        dbConnection.execute(db, 'DELETE FROM points'+targetWhere, scope)
                        targetlinks.delete_target(self.dataDB, self.deployment, (frame, target))
                        removedTargets.add((frame, target))
            # A marking undo must not restore a measurement deliberately removed from the table.
            self.markUndoHistory.clear()
            displayedFrame=int(self.frameText())
            removedLines={(target, label) for _,frame,target,label,_ in selected if frame==displayedFrame}
            for line, (target, view, label) in list(self.lineMarks.items()):
                if (target, label) in removedLines:
                    if self.activeLine[view] is line:
                        self.activeLine[view]=None
                    if line in self.__selectedItems:
                        self.__selectedItems.remove(line)
                    view.removeItem(line)
                    del self.lineMarks[line]
            for mark, (target, view) in list(self.pointMarks.items()):
                if (displayedFrame, target) in removedTargets:
                    if self.activeMark[view] is mark:
                        self.activeMark[view]=None
                    if mark in self.__selectedItems:
                        self.__selectedItems.remove(mark)
                    view.removeItem(mark)
                    del self.pointMarks[mark]
            if (displayedFrame, self.currentTarget) in removedTargets:
                self.currentTarget=0
                self.pairedTarget=False
                self.fishHeadMarks=[None, None]
                self.fishHead=None
                self.updateLinkDisplay()
            self.refreshObservationLabels()
            if tuple(self.linkData) in removedTargets:
                self.cancelLink()
            self.incrementCounters()
            self.clearMeasureChip()
            self.measurementsDock.refresh()
            if self.showDataCheck.isChecked():
                self.datadlg.refreshView()
        except Exception:
            self.showError()

    def deleteLine(self, target, label):
        '''
        deleteLine removes the line of a measurement type of a target from the data: there is one per type and target, so
        a new one replaces the old one when it is saved. The name of the old one is kept to be offered again.
        '''
        self.keepLineName(target, label)
        self.dataDB.dbExec("DELETE FROM lines WHERE frame_number = "+self.frameText()+" AND target_number ="+str(target)+
            " AND line_label='"+label+"' AND deployment_ID='"+sqlQuote(self.deployment)+"'")

    def keepLineName(self, target, label):
        # remember the name of a measurement about to be replaced, to offer it again
        query=self.dataDB.dbQuery("SELECT name FROM lines WHERE deployment_id='"+sqlQuote(self.deployment)+"' AND frame_number="+self.frameText()+
            " AND target_number="+str(target)+" AND line_label='"+label+"'")
        for name, in query:
            if name:
                self.previousLineName=(self.frameText(), target, label, name)

    def defaultMeasurementName(self, target, label):
        '''
        The name offered for a new measurement: its old name when it is measured again, else the
        name of another measurement of the same fish, else the fish's species followed by the
        next free number in the deployment (Sargus 1, Sargus 2, ...).
        '''
        previous=getattr(self, 'previousLineName', None)
        self.previousLineName=None
        if previous and previous[:3]==(self.frameText(), target, label):
            return previous[3]
        query=self.dataDB.dbQuery("SELECT name FROM lines WHERE deployment_id='"+sqlQuote(self.deployment)+"' AND frame_number="+self.frameText()+
            " AND target_number="+str(target)+" AND line_label<>'"+label+"'")
        for name, in query:
            if name:
                return name
        store=self.tracksDock.store
        name=store.nameFor(int(self.frameText()), target, label) if store else None
        if name:
            return name
        return targetlinks.next_name(self.dataDB.db, self.deployment, (int(self.frameText()), target))

    def nameMeasurement(self, target, label):
        '''
        nameMeasurement asks the name of the fish just measured and stores it. Cancel keeps
        the name offered. Names can be changed later in the Measurements panel.
        '''
        observation=(int(self.frameText()), target)
        if targetlinks.has_identity(self.dataDB.db, self.deployment, observation):
            name=targetlinks.fish_name(self.dataDB.db, self.deployment, observation)
            if not name:
                name=self.defaultMeasurementName(target, label)
            targetlinks.rename(self.dataDB.db, self.deployment, observation, name)
            self.previousLineName=None
            # the refresh also reads the names of the tracks again, which the rename may have changed
            self.measurementsDock.refresh()
            self.tracksDock.giveSpecies(name)
            return name
        previous=self.previousLineName
        replaced=previous[3] if previous and previous[:3]==(self.frameText(), target, label) else None
        default=self.defaultMeasurementName(target, label)
        name, ok=QInputDialog.getText(self.viewPage.window(), 'Observation ID', 'Observation ID for this measurement:',
                                     QLineEdit.EchoMode.Normal, default)
        name=name.strip() if ok and name.strip() else default
        # the ID is of the fish: its other measurements and its track get it too
        targetlinks.rename_target(self.dataDB.db, self.deployment, observation, name, replaced)
        self.measurementsDock.refresh()
        self.tracksDock.giveSpecies(name)
        return name

    def refreshObservationLabels(self):
        """Center the saved observation IDs above the measurement segments."""
        if self.noLoad or self.dataDB is None:
            return
        observationIds={}
        if self.lineMarks:
            query=self.dataDB.dbQuery("SELECT target_number, line_label, name FROM lines WHERE frame_number="+self.frameText()+
                " AND deployment_id='"+sqlQuote(self.deployment)+"'")
            observationIds={(int(target), label): name for target, label, name in query}

        labelsVisible=self.labelCheck.isChecked()
        labeledTargets=set()
        for line, (target, view, measurement) in self.lineMarks.items():
            obsId=observationIds.get((target, measurement))
            labels=line.getLabelsFromName('obs_id')
            if obsId:
                if labels:
                    label=labels[0]
                    label.setText(obsId)
                else:
                    label=line.addLabel(line.getLine().center(), obsId, size=self.guiSettings['LabelTextSize'],
                                        color=self.guiSettings['TargetLineColor'], alpha=line.dimensionLine.alpha,
                                        halign='center', valign='bottom', name='obs_id', offset=QPointF(0, -6),
                                        aboveSegment=True)
                label.setPos(label.position, 1.0/view.transform().m11())
                label.setVisible(labelsVisible)
                labeledTargets.add((target, view))
            elif labels:
                labels[0].hide()
        for marker, (target, view) in self.pointMarks.items():
            marker.setLabelVisible('tnumber', labelsVisible and (target, view) not in labeledTargets)

    def imageUnClick(self, imageObj, clickLoc, button, modifier):
        # a line drawn in one image with Measure Target gets its hints in the other one
        try:
            self.handleImageRelease(imageObj, clickLoc, button, modifier)
        finally:
            self.updateEpipolar()

    def handleImageRelease(self, imageObj, clickLoc, button, modifier):

        if self.rubberBanding:
            if self.makeBoxes:
                rubberbandObj = imageObj.endRubberBand()
                #set minimum size in pix (makes it easer to delete bad regions)
                if rubberbandObj.width()<20.:
                    rubberbandObj.setWidth(20.)
                if rubberbandObj.height()<20.:
                    rubberbandObj.setHeight(20.)
                #  add a polygon item showing the RB selection
                boxObj = imageObj.addPolygon(rubberbandObj,color=self.spcColors[self.spcInd], thickness=self.guiSettings['BoxLineThickness'], selectable=True,
                        selectThickness=4.0, selectColor=self.selColor)
                # figure out bbox target number
                query = self.dataDB.dbQuery("SELECT max(target_number) FROM bounding_boxes WHERE frame_number = "+self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
                max_target, =query.first()
                if max_target!=None:
                    self.currentBBoxTarget=int(max_target)+1
                else:# no targets yet for this frame
                    self.currentBBoxTarget=1
                self.boxMarks.update({boxObj:[self.currentBBoxTarget,  imageObj]})
                #  and add a label - polygon labels are attached to the vertices and the first
                #  argument is the index of the vertex you want to attach the label to. For
                #  rubber band boxes, the verts are always ordered clockwise from the upper left
                spcLabel=''
                if self.guiSettings['LabelSpeciesParam']>0:
                    spcLabel=self.spcButtons[self.spcInd].text()
                    if len(spcLabel)>self.guiSettings['LabelSpeciesParam']:
                        spcLabel=spcLabel[0:self.guiSettings['LabelSpeciesParam']]

                boxObj.addLabel(0, str(self.currentBBoxTarget)+" "+spcLabel, size=self.guiSettings['LabelTextSize'],  color=self.spcColors[self.spcInd])
                BoxCoords=rubberbandObj.toRect()
                self.rubberBanding = False
                # this would be where we write the results
                #print("write stuff")
                if imageObj==self.gvLeft:
                    image_file_name=self.LFile
                    cam='left'
                else:
                    image_file_name=self.RFile
                    cam='right'
                width=imageObj.image.enhancedData.shape[1]
                height=imageObj.image.enhancedData.shape[0]
                self.dataDB.dbExec("INSERT INTO bounding_boxes (project, deployment_ID,frame_number, target_number, species_group, camera_id, image_file_name, origin_x,origin_y,width, height, frame_width, frame_height,annotator)"+
                                                    " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentBBoxTarget)+",'"+sqlQuote(self.spcButtons[self.spcInd].text())+"','" +cam+"',"
                                                    "'"+sqlQuote(image_file_name)+"', "+str(BoxCoords.x())+", "+str(BoxCoords.y())+", "+str(BoxCoords.width())+", "+str(BoxCoords.height())+","+str(width)+","+str(height)+",'"+sqlQuote(self.annotator)+"')")
                return# we are just rubberbanding, no need to do anythin else

            dimLine = imageObj.endDimensionLine()
            self.rubberBanding = False
            if dimLine.getLine().length()<1:
                # a click without a drag is not a line
                self.lineMarks.pop(dimLine, None)
                imageObj.removeItem(dimLine)
                self.activeLine[imageObj]=None
                self.statusBar.showMessage('Hold the button down and drag from one end of the fish to the other.', 4000)
                return
            self.activeLine[imageObj] = dimLine
            if self.measureBtn.isChecked():
                if not self.activeLine[self.gvLeft]==None and not self.activeLine[self.gvRight]==None:
                    self.calculate('line')
                    self.activeLine[self.gvLeft]=None
                    self.activeLine[self.gvRight]=None
                    # write results
                    #[length, range, LHX, LHY,LTX,LTY, RHX, RHY,RTX,RTY,plhx, plhy, plhz,pltx,plty, pltz]
                    if self.measureBtn.isChecked():
                        if self.pairedTarget:
                            self.deleteLine(self.currentTarget, self.measurementBox.currentText())
                            Length = str(self.targetStereoData[0])
                            Error = str(self.targetStereoData[2])
                            LHX = str(self.targetStereoData[3])
                            LHY = str(self.targetStereoData[4])
                            LTX = str(self.targetStereoData[5])
                            LTY = str(self.targetStereoData[6])
                            RHX = str(self.targetStereoData[7])
                            RHY = str(self.targetStereoData[8])
                            RTX = str(self.targetStereoData[9])
                            RTY = str(self.targetStereoData[10])                            
                            HX = str(self.targetStereoData[11])
                            HY = str(self.targetStereoData[12])
                            HZ = str(self.targetStereoData[13])
                            TX = str(self.targetStereoData[14])
                            TY = str(self.targetStereoData[15])
                            TZ = str(self.targetStereoData[16])
                            self.dataDB.dbExec("INSERT INTO lines (project, deployment_ID,frame_number, target_number, line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2, X1, Y1, Z1, X2,Y2, Z2, Length, Error, calibration)  "+
                                        "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'"+self.measurementBox.currentText()+"',"+LHX+","+LHY+","+LTX+","+LTY+","+RHX+","+RHY+
                                        ","+RTX+","+RTY+","+HX+","+HY+","+HZ+","+TX+","+TY+","+TZ+","+Length+","+Error+","+self.calibrationValue()+")")
                            name=self.nameMeasurement(self.currentTarget, self.measurementBox.currentText())
                            self.refreshObservationLabels()
                            self.showLineChip(name, self.currentTarget)
                        self.measureBtn.setChecked(False)

                else: # line is drawn on only one side
                    if self.computeMatchBox.isChecked():
                        otherObj=self.gvRight if imageObj is self.gvLeft else self.gvLeft
                        # the marks of the target are on the same fish
                        marks={view: mark.pos() for mark, (target, view) in self.pointMarks.items() if target==self.currentTarget}
                        near=[marks[self.gvLeft], marks[self.gvRight]] if len(marks)==2 else None
                        line=dimLine.getLine()
                        ends=[self.autoMatch(imageObj, end, near) for end in (line.p1(), line.p2())]
                        if any(end is None for end in ends):
                            side='RIGHT' if otherObj is self.gvRight else 'LEFT'
                            self.statusBar.showMessage(MATCH_UNSURE+'Drag the line in the '+side+' image too. Esc cancels.')
                            return
                        #draw match line
                        lineObjs=otherObj.addDimensionLine(*ends, taillength=self.guiSettings['MeasureLineTailLength'],
                            thickness=self.guiSettings['MeasureLineWidth'],  color=self.guiSettings['TargetLineColor'])
                        self.lineMarks.update({lineObjs:[self.currentTarget,  otherObj, self.measurementBox.currentText()]})
                        self.activeLine[otherObj] = lineObjs
                        # stereo triangulation
                        self.calculate('line')
                        # check to see alignment of target and line
                        if self.measureBtn.isChecked():
                            for obj in [self.gvLeft,  self.gvRight]:
                                # get position of current target
                                point=None
                                for mark,  bits in self.pointMarks.items():
                                    if bits[0]==self.currentTarget and bits[1]==obj:
                                        point=mark.pos()
                                line=self.activeLine[obj].getLine()
                                if not point:
                                    return
                        self.activeLine[self.gvLeft]=None
                        self.activeLine[self.gvRight]=None
                        # write results
                        #[length, range, LHX, LHY,LTX,LTY, RHX, RHY,RTX,RTY,plhx, plhy, plhz,pltx,plty, pltz]
                        if self.measureBtn.isChecked():
                            if self.pairedTarget:
                                self.deleteLine(self.currentTarget, self.measurementBox.currentText())
                                Length = str(self.targetStereoData[0])
                                Error = str(self.targetStereoData[2])
                                LHX = str(self.targetStereoData[3])
                                LHY = str(self.targetStereoData[4])
                                LTX = str(self.targetStereoData[5])
                                LTY = str(self.targetStereoData[6])
                                RHX = str(self.targetStereoData[7])
                                RHY = str(self.targetStereoData[8])
                                RTX = str(self.targetStereoData[9])
                                RTY = str(self.targetStereoData[10])                            
                                HX = str(self.targetStereoData[11])
                                HY = str(self.targetStereoData[12])
                                HZ = str(self.targetStereoData[13])
                                TX = str(self.targetStereoData[14])
                                TY = str(self.targetStereoData[15])
                                TZ = str(self.targetStereoData[16])
                                self.dataDB.dbExec("INSERT INTO lines (project, deployment_ID,frame_number, target_number, line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2, X1, Y1, Z1, X2,Y2, Z2, Length, Error, calibration)  "+
                                            "VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+","+str(self.currentTarget)+",'"+self.measurementBox.currentText()+"',"+LHX+","+LHY+","+LTX+","+LTY+","+RHX+","+RHY+
                                            ","+RTX+","+RTY+","+HX+","+HY+","+HZ+","+TX+","+TY+","+TZ+","+Length+","+Error+","+self.calibrationValue()+")")
                                name=self.nameMeasurement(self.currentTarget, self.measurementBox.currentText())
                                self.refreshObservationLabels()
                                self.showLineChip(name, self.currentTarget)
                            self.measureBtn.setChecked(False)


                    if self.showDataCheck.isChecked():
                        self.datadlg.refreshView()
        self.incrementCounters()
                        
    def incrementCounters(self):
        self.spcInd=None
        for btn in self.spcButtons:
            if btn.isChecked():
                self.spcInd=self.spcButtons.index(btn)
                break
        if self.spcInd is not None:
            species_selected=self.spcButtons[self.spcInd].text()
            query = self.dataDB.dbQuery("SELECT count(*) FROM targets WHERE species_group='"+sqlQuote(species_selected)+
            "' AND frame_number="+self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
            count, =query.first()

            countstr="targets = "+count
            self.countInFrameLabel.setText(countstr)

    def clearValues(self):
        if not self.metadataStickyBox.isChecked():# reset the boxes
            self.clearAutoExclusiveRadioBtnBoxes()
            for box in self.metadataCheckBoxes:
                if not box.isHidden():
                    box.setChecked(False)
        for box in self.metadataLineEdits:
            if not box.isHidden():
                box.setText('')

    def clearSpeciesSelection(self):
        for btn in self.spcButtons:
            btn.setChecked(False)
        self.spcInd=None
        self.countInFrameLabel.clear()

    def frameText(self):
        '''
        frameText is the number of the frame on screen, as text. The data being saved belongs to this frame, whatever the
        Frame box says while a number is typed in it.
        '''
        index=self.imageSlider.value()
        if 0<=index<len(self.leftImageFrames):
            return str(self.leftImageFrames[index])
        return self.frameBox.text()

    def focusImage(self, *args):
        view=self.gvRight if self.activeGV=='Right' else self.gvLeft
        # a floating panel is a window of its own: the press that called this left it active
        self.activateWindow()
        if view.window() is self:
            view.setFocus()
        else:
            # detached cameras: this window takes the keys itself, so that no field holds them
            self.setFocus()

    def restoreFrameBox(self):
        # a number typed in the Frame box and not confirmed with Enter is dropped when the box loses the focus
        if self.deployment is not None and not self.noLoad:
            self.frameBox.setText(self.frameText())

    def getFrame(self):
        if self.deployment==None:
            return
        # the box holds the number that was typed: until the frame is shown it must say which
        # frame is on screen, as that is the frame the data being saved belongs to
        typed=self.frameBox.text()
        self.frameBox.setText(self.frameText())
        try:
            frame=int(typed)
        except ValueError:
            QMessageBox.warning(self, "ERROR", "The frame number must be a whole number.")
            return
        if frame>self.maxFr:
            QMessageBox.warning(self, "ERROR", "Max frame number is "+str(self.maxFr))
            return
        if frame<self.minFr:
            QMessageBox.warning(self, "ERROR", "Min frame number is "+str(self.minFr) )
            return
        if frame in self.leftImageDict:
            frameIndex=self.leftImageFrames.index(frame)
            self.changeFrame(frameIndex)
        else:
            QMessageBox.warning(self, "ERROR", "This frame number isn't in the image folder.")
            return

    def frameLocked(self):
        '''
        frameLocked says whether the frame can't change now: while a measurement is being drawn the frame stays, and
        the status bar says so.
        '''
        if self.measureBtn.isChecked():
            self.statusBar.showMessage('Finish the measurement, or press Esc, before changing frame.', 4000)
            return True
        return False

    def changeFrame(self, frameIndex):
        '''
        changeFrame shows the frame at the given slider position, unless a measurement is being drawn (frameLocked).
        Every way of changing frame comes here: the arrow keys and buttons, the Frame box, the Measurements panel.
        While recording, the data of the frame being left is saved first, as when stepping with the arrow keys.
        '''
        if frameIndex==self.imageSlider.value():
            return
        if self.frameLocked():
            return
        if self.recordBtn.isChecked():
            self.writeFrameData()
            self.clearValues()
        self.frameDataShown=None
        self.imageSlider.setValue(frameIndex)

####################3. UTILITY FUNCTIONS AND CALCULATIONS ############################
    def getTargetComment(self):
        try:
            if self.currentTarget>0:
                query = self.dataDB.dbQuery("SELECT species_group, comment FROM targets WHERE frame_number = "+self.frameText()+" and target_number ="+str(self.currentTarget)+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
                species_group, comment=query.first()
                if species_group!=None:
                    targetClass=species_group
                    targetComment=comment

                dlg=commentdlg.CommentDlg(targetComment,  targetClass,  self.currentTarget)
                dlg.exec()
                targetComment=dlg.comment
                if not targetComment==None:
                    self.dataDB.dbExec("UPDATE targets SET comment = '"+sqlQuote(targetComment)+"' WHERE frame_number = "+self.frameText()+" and target_number ="+str(self.currentTarget)+"  AND deployment_ID='"+sqlQuote(self.deployment)+"'")
                    if self.showDataCheck.isChecked():
                        self.datadlg.refreshView()
            else:
                QMessageBox.warning(self, "ERROR", "No Active Target!")
        except:
            self.showError()

    def getFrameComment(self):

        if self.frameCommentBtn.isChecked():
            self.frameCommentDlg.show()
        else:
            self.frameCommentDlg.hide()

    def goToLastFrame(self):
        frameIndex=None
        query = self.dataDB.dbQuery("SELECT max(frame_number) FROM targets WHERE deployment_id='"+sqlQuote(self.deployment)+"'")
        frame, = query.first()
        if frame!=None:
            #get my index from targets
            frameIndex=self.leftImageFrames.index(int(frame))
        else:
            query = self.dataDB.dbQuery("SELECT max(frame_number) FROM frame_metadata WHERE deployment_id='"+sqlQuote(self.deployment)+"'")
            frame, = query.first()
            if frame!=None:
                #get my index from targets
                frameIndex=self.leftImageFrames.index(int(frame))
                
        if frameIndex is not None:
            self.goToIndex(frameIndex)

    def stepTarget(self, frameIndex, direction, oneFrame):
        '''
        stepTarget returns the slider position one frame (oneFrame) or one sample step after frameIndex (direction 1)
        or before it (-1). It can be outside the slider.
        '''
        try:
            sampleRate = float(self.sampleRateEdit.text())
        except ValueError:
            sampleRate = 1
        if sampleRate < 1:
            sampleRate = 1
        try:
            offset = float(self.rateOffsetEdit.text())
        except:
            offset = 0
        if oneFrame:
            targetIndex=frameIndex + direction
        else:
            #  one sample step: the next frame of the grid (offset + k*step) after this one, or the one before it,
            #  also when the frame on screen is between two of them
            steps=(frameIndex-offset)/float(sampleRate)
            if direction>0:
                k=floor(steps)+1
            else:
                k=ceil(steps)-1
            targetIndex=int(round(offset+k*sampleRate))
            if (targetIndex-frameIndex)*direction<=0:
                #  a step that isn't a whole number of frames, rounded back to the frame on screen
                targetIndex=int(round(offset+(k+direction)*sampleRate))
        return targetIndex

    def stepFrame(self, direction, oneFrame):
        '''
        stepFrame goes one frame (oneFrame) or one sample step forward (direction 1) or back (-1). The Left and Right
        keys and the navigation buttons all come here.
        '''
        self.stepMade=(direction, oneFrame)
        try:
            #  goToIndex keeps the index inside the slider: the first frame (index 0) is reached by stepping as by the First button
            self.goToIndex(self.stepTarget(self.imageSlider.value(), direction, oneFrame))
        finally:
            self.stepMade=None

    def goToIndex(self, targetIndex):
        '''
        goToIndex shows the frame at a slider position, as the arrow keys do: not while a measurement is taking
        place, inside the range of the slider, with the data of the frame being left saved while recording (changeFrame).
        '''
        if self.noLoad:
            return
        if self.frameLocked():
            return
        targetIndex=int(targetIndex)
        #  clamp the image numbers to a valid range
        if targetIndex > self.imageSlider.maximum():
            targetIndex = self.imageSlider.maximum()
        if targetIndex < self.imageSlider.minimum():
            targetIndex = self.imageSlider.minimum()
        self.changeFrame(targetIndex)
        
    def editSpecies(self):
        dlg=editspeciesdlg.EditSpeciesDlg(self)
        dlg.goToTargetEvent.connect(self.changeSelectionFromTable)
        dlg.exec()
        self.__changeImage()
        self.measurementsDock.refresh()
        if self.showDataCheck.isChecked():
            self.datadlg.refreshView()
    
    def changeSelectionFromTable(self, frame, target, zoom=None):
        if self.frameLocked():
            # neither the frame nor the selected marks change while a measurement is being drawn
            return
        frameIndex=self.leftImageFrames.index(frame)
        self.changeFrame(frameIndex)
        self.selectValueFromTable(frame, target, zoom)

    def selectValueFromTable(self, frame, target, zoom):
        if not target==None:
            for items in self.__selectedItems:
                items.setSelected(False)
            self.__selectedItems=[]
            self.activeMark [self.gvRight]=None
            self.activeMark [self.gvLeft]=None
            for item, info in self.pointMarks.items():
                if info[0]==target:
                    item.setSelected(True)
                    self.__selectedItems.append(item)
                    if info[1]==self.gvLeft:
                        self.activeMark [self.gvLeft]=item
                        if not zoom == None:
                            if zoom==0:
                                self.gvLeft.centerOnMark(self.activeMark[self.gvLeft])
                            else:
                                self.gvLeft.zoomToMark(self.activeMark[self.gvLeft], zoom)
                    else:
                        self.activeMark [self.gvRight]=item
                        if not zoom == None:
                            if zoom==0:
                                self.gvRight.centerOnMark(self.activeMark[self.gvRight])
                            else:
                                self.gvRight.zoomToMark(self.activeMark[self.gvRight],  zoom)
            if self.recordBtn.isChecked():
                # what acts on the selected fish follows the highlight, as after a right-click on its mark: a fish that is
                # half marked keeps its own number
                self.currentTarget=target
                self.pairedTarget=all(self.activeMark.values())
                # with Link on a pick makes a link: only the Measurements panel and the images do that
                if not self.linkBtn.isChecked():
                    self.pickLinkTarget(frame, target)

    def selectValueFromImage(self):
        self.datadlg.setSelectedRowFromData( int(self.frameText()), self.currentTarget)
        
    def uncheckCloseupWindowBox(self,  flag):
        if flag:
            self.closeupCheck.setChecked(False)
            
    def toggleMetadataCollection(self):
        if self.metadataCheckBox.isChecked():
            # enable metadata inputs
            for widget in self.metadataWidgets:
                widget.setEnabled(True)
        else:
            # disable metadata inputs
            for widget in self.metadataWidgets:
                widget.setEnabled(False)
            
            

    def setAnnotator(self):
        # Ask explicitly from Settings, or once before the first recording; remember it across launches.
        dlg=annotatorDlg.AnnotatorDlg(self)
        dlg.annotator=self.annotator or 'UNID'
        dlg.annotatorEdit.setText(self.annotator or '')
        if dlg.exec():
            self.annotator=dlg.annotator
            self.appSettings.setValue('annotator', self.annotator)
        elif not self.annotator:
            # not remembered: the question comes back at the next start
            self.annotator='UNID'

    def sizeMetadataDock(self):
        '''
        sizeMetadataDock makes the Habitat panel as high as its fields need, once for a profile: a height that the
        user gives it afterwards is kept. The species panel takes the rest of the column.
        '''
        dock=self.metadataDockWidget
        if self.metadataDockSized or dock.isFloating() or self.speciesDockWidget in self.tabifiedDockWidgets(dock):
            return
        self.metadataDockSized=True
        scroll=dock.widget()
        # title bar, fields and the horizontal scroll bar that a narrow panel shows
        height=(dock.height()-scroll.height()+scroll.widget().sizeHint().height()
                +scroll.horizontalScrollBar().sizeHint().height())
        # resizeDocks shares the room in proportion to the heights asked: they must add up to the height of the two
        rest=max(1, dock.height()+self.speciesDockWidget.height()-height)
        self.resizeDocks([dock, self.speciesDockWidget], [height, rest], Qt.Orientation.Vertical)

    def toggleRecord(self):
        self.markUndoHistory.clear()
        if self.deployment==None:
            QMessageBox.warning(self, "ERROR", "Please load a deployment.")
            self.recordBtn.setChecked(False)
            return
        self.stopPlay()
        if self.recordingOn and not self.recordBtn.isChecked():
            # leaving Record: save the frame on screen as when stepping to another one
            if self.metadataCheckBox.isChecked() or self.frameCommentDlg.commentBox.toPlainText()!=self.frameCommentDlg.frameComment or self.speciesInGrid:
                self.writeFrameData(leavingRecord=True)
            self.clearValues()
            self.frameCommentDlg.close()
        self.recordingOn=self.recordBtn.isChecked()
        self.frameDataShown=None
        # the images are drawn again without the grid: only a persistent one stays on
        if not self.gridSetup['PersistentGrid']:
            self.gridCheck.setChecked(False)
        if self.recordBtn.isChecked():
            self.tracksDock.stopDrawing()
        # whatever was half done does not carry over to the other mode (or to another frame): a pair of points, a fish being marked,
        # lines being drawn, a target link, the target that was selected
        self.pairPoints=[]
        self.fishStep=0
        self.fishLines={}
        self.activeLine[self.gvLeft]=None
        self.activeLine[self.gvRight]=None
        self.cancelLink()
        self.measureBtn.setChecked(False)
        self.currentTarget=0
        self.pairedTarget=False
        if self.recordBtn.isChecked():
            self.imageSlider.setEnabled(False)
            self.playBtn.setEnabled(True)
            self.speciesDockWidget.show()
            if self.metadataCheckBox.isChecked():
                self.metadataDockWidget.show()
                self.sizeMetadataDock()
            if not self.annotator:
                self.setAnnotator()
            self.frameCommentDlg=framecommentdlg.CommentDlg(self)
            self.frameCommentDlg.hide()
            # replace the read only marks with editable ones
            self.clearMarks()
            self.reloadData()
            if self.gridCheck.isChecked():
                self.showGrid()
            for widget in self.recordEnableWidgets:
                if widget in [self.measureBtn,  self.measurementBox] and self.monoRadio.isChecked(): # dont enable widgets for mono mode
                    continue
                widget.setEnabled(True)
            self.showTools(self.recordOnlyWidgets, True)

                

        else:
            self.imageSlider.setEnabled(True)
            self.playBtn.setEnabled(True)
            #self.__changeImage()
            self.speciesDockWidget.hide()
            self.metadataDockWidget.hide()
            self.clearSpeciesSelection()
            #self.groupBoxView.hide()
            self.deSelect()
            self.clearMarks()
            self.showAnnotations()

            self.showDataCheck.setChecked(False)
                
            for widget in self.recordEnableWidgets:
                widget.setEnabled(False)
            self.showTools(self.recordOnlyWidgets, False)
        # the guide and the hints were worked out (by the toggled signal of Record) before the state above was reset
        self.updateFishGuide()
        self.updateEpipolar()
        self.fitCameraViews()


    def toggleTraining(self):
        if self.trainBtn.isChecked():
            # we want to do some bounding box stuff
            for widget in self.bboxEnableWidgets:
                widget.setEnabled(False)

            self.makeBoxes=True
            # remove all marks
            self.__changeImage()
        else:
            # we want to go back to normal operations
            self.makeBoxes=False
            for widget in self.bboxEnableWidgets:
                if widget==self.measureBtn and self.monoRadio.isChecked(): # no measurements in mono mode
                    continue
                widget.setEnabled(True)
            self.__changeImage()

    def stereoAvailable(self):
        '''
        stereoAvailable returns True if a stereo calibration is loaded. Otherwise it explains
        why 3D measurements are not possible and returns False.
        '''
        if getattr(self, 'mode', None)=='stereo':
            return True
        if self.oneCamera:
            QMessageBox.warning(self, "ERROR", "3D measurements need two cameras, but the profile of this deployment has no RightCameraImagePath.")
            return False
        reason=' and '+self.missingCalibration+" couldn't be loaded" if self.missingCalibration else ' and this deployment has none'
        QMessageBox.warning(self, "ERROR", "3D measurements need a stereo calibration"+reason+".\n\n"+
            "Click on the calibration in the status bar, or File > Calibration..., and choose its file (.npz, .mat or .yml).")
        return False

    def toggleMeasure(self):
        if self.measureBtn.isChecked():
            self.stopPlay()
            if not self.stereoAvailable():
                self.measureBtn.setChecked(False)
                return
            if self.currentTarget==0:
                QMessageBox.warning(self, "ERROR", "You need to select a target first!")
                self.measureBtn.setChecked(False)
                return
            if not self.pairedTarget:
                QMessageBox.warning(self, "ERROR", "The selected target is marked in one image only, so it can't be measured.\n\n"+
                    "To create a stereo target, hold Shift (or tick Annotate > Stereo Targets Only) and click the fish in the left image, then in the right image. "+
                    "Then press Measure Target and draw the length in both images.")
                self.measureBtn.setChecked(False)
                return
            if self.linkBtn.isChecked():
                self.cancelLink()
                    # find line marks
            t=self.currentTarget
            label=self.measurementBox.currentText()
            # the old line of this measurement leaves the images now, but the data only when the new one is saved
            # (deleteLine): Esc keeps it, as the frame is drawn again from the data
            for lineObj, descriptor in list(self.lineMarks.items()):
                if descriptor[0]==t and descriptor[2]==label:
                    del self.lineMarks[lineObj]
                    descriptor[1].removeItem(lineObj)
            # and so does a line left half drawn by a measurement that was cancelled
            self.activeLine[self.gvLeft]=None
            self.activeLine[self.gvRight]=None
            # first time measurement
            self.measureBtn.setChecked(True)
            self.deSelect()
            self.pairedTarget=True
            self.currentTarget=t
#            groupItems=[]
            for i, j in self.pointMarks.items():
                if j[0]==self.currentTarget and i !=None:
                    i.setSelected(True)
                    self.activeMark[j[1]]=i
                    if i not in self.__selectedItems:
                        self.__selectedItems.append(i)
#                    groupItems.append(i)
#            for i in groupItems:
#                if i in self.lineMarks:
#                    self.garbage.append(self.lineMarks.pop(i))

    def updateLinkDisplay(self, parent=None):
        if self.linkData:
            frame, target=self.linkData
            text=f'From {frame} / {target}'
            self.statusBar.showMessage(f'Link from frame {frame}, target {target}. Click the same fish in Measurements '
                'or on an image in another frame. Shift+click starts a new stereo measurement there. Esc cancels.')
        elif self.linkBtn.isChecked():
            text='Choose first fish'
            self.statusBar.showMessage('Choose the source fish in Measurements or click its marker before changing frame. Esc cancels.')
        else:
            text=f'{parent[0]} / {parent[1]}' if parent else ''
        self.targetLinkLabel.setText(text)
        self.measurementsDock.linkAction.setText('Link to this fish' if self.linkData else 'Link fish…')

    def cancelLink(self):
        self.linkData=[]
        self.linkBtn.setChecked(False)
        self.updateLinkDisplay()
        self.updateFishGuide()

    def toggleLink(self):
        if not self.linkBtn.isChecked() or not self.recordBtn.isChecked():
            self.cancelLink()
            return
        self.stopPlay()
        if self.measureBtn.isChecked() or self.fishStep or self.pairPoints or self.makeBoxes:
            self.cancelLink()
            self.statusBar.showMessage('Finish marking, or press Esc, before linking fish.', 4000)
            return
        targets={target for target, _ in self.pointMarks.values()}
        frame=int(self.frameText())
        # A selected marker takes precedence over the automatically chosen source.
        sourceTarget=next((self.pointMarks[mark][0] for mark in self.__selectedItems if mark in self.pointMarks), None)
        if sourceTarget is None and len(targets)==1:
            sourceTarget=next(iter(targets))
        if sourceTarget is None and targets:
            species=next((button.text() for button in self.spcButtons if button.isChecked()), None)
            if species:
                query=dbConnection.execute(self.dataDB.db, """
                    SELECT target_number FROM targets
                    WHERE deployment_id=? AND frame_number=? AND species_group=?
                    ORDER BY time_stamp DESC, target_number DESC
                    """, (self.deployment, frame, species))
                while query.next():
                    candidate=int(query.value(0))
                    if candidate in targets:
                        sourceTarget=candidate
                        break
        self.linkData=[frame, sourceTarget] if sourceTarget is not None else []
        self.updateLinkDisplay()

    def linkFromTable(self, frame, target):
        if not self.recordBtn.isChecked() or self.measureBtn.isChecked() or self.fishStep or self.pairPoints or self.makeBoxes:
            return
        self.stopPlay()
        self.linkBtn.setChecked(True)
        self.showMeasurement(frame, target)

    def pickLinkTarget(self, frame, target, marked=False):
        '''marked: the target is the one this click has just made.'''
        if not self.recordBtn.isChecked():
            return
        if not self.linkBtn.isChecked():
            parent=self.dataDB.dbQuery("SELECT target_link_frame,target_link FROM targets WHERE frame_number="+str(frame)+
                " AND target_number="+str(target)+" AND deployment_id='"+sqlQuote(self.deployment)+"'").first()
            self.updateLinkDisplay(parent if parent[0] is not None else None)
            return
        if not self.linkData:
            self.linkData=[frame, target]
            self.updateLinkDisplay()
            return
        source=tuple(self.linkData)
        try:
            name=targetlinks.link(self.dataDB.db, self.deployment, source, (frame, target))
        except ValueError as error:
            self.statusBar.showMessage(str(error), 4500)
            return
        self.cancelLink()
        # a link between two fish that were there can't be undone click by click; a linked new mark can
        if not marked:
            self.markUndoHistory.clear()
        self.measurementsDock.refresh()
        if self.showDataCheck.isChecked():
            self.datadlg.refreshView()
        self.pickLinkTarget(frame, target)
        self.refreshObservationLabels()
        self.renameMeasureChip()
        self.statusBar.showMessage(f'Linked {name or "fish"} · frames {source[0]} and {frame}', 4500)

    def deleteLink(self):
        if not self.recordBtn.isChecked() or not self.currentTarget:
            return
        frame=int(self.frameText())
        parent=self.dataDB.dbQuery("SELECT target_link_frame,target_link FROM targets WHERE frame_number="+str(frame)+
            " AND target_number="+str(self.currentTarget)+" AND deployment_id='"+sqlQuote(self.deployment)+"'").first()
        if parent[0] is None:
            self.statusBar.showMessage('This target has no earlier link.', 4000)
            return
        if QMessageBox.question(self, 'Remove link', f'Remove the link from frame {frame}, target {self.currentTarget} '
                f'to frame {parent[0]}, target {parent[1]}? The fish from frame {frame} on gets a new obs_id.', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)!=QMessageBox.Yes:
            return
        db=self.dataDB.db
        child=(frame, self.currentTarget)
        with targetlinks.transaction(db):
            targetlinks.set_parent(db, self.deployment, child, (None, None))
            # the two fish had one ID: without a new one they stay one fish in the data
            name=targetlinks.next_name(db, self.deployment, child)
            targetlinks.rename(db, self.deployment, child, name)
        self.markUndoHistory.clear()
        self.cancelLink()
        self.measurementsDock.refresh()
        if self.showDataCheck.isChecked():
            self.datadlg.refreshView()
        self.refreshObservationLabels()
        self.renameMeasureChip()
        self.statusBar.showMessage(f'Link removed: from frame {frame} on this fish is now {name}', 4500)

    def metadataSelAction(self):

        self.sender().setAutoExclusive(False)
        if self.sender().isChecked():
            self.sender().setChecked(False)
            self.sender().setAutoExclusive(True)
            
    def writeCurrentFrame(self):
        pass

    def writeFrameData(self, leavingRecord=False):
        try:
            if not self.recordBtn.isChecked() and not leavingRecord:
                return
            # get the annotator business with commas
            current_tators=self.frameAnnotators
            # get the current frame comment
            comment=self.frameCommentDlg.commentBox.toPlainText()

            # see if current frame is already in 
            query=self.dataDB.dbQuery("SELECT frame_number FROM FRAMES WHERE frame_number="+self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
            frame, =query.first()
            if frame:# already exists
                self.dataDB.dbExec("UPDATE frames SET comment='"+sqlQuote(comment)+"', annotator='"+sqlQuote(current_tators)+"' WHERE frame_number="+self.frameText()+
                "  AND deployment_ID='"+sqlQuote(self.deployment)+"'")
            else:
                dt=datetime.now(timezone.utc)
                self.dataDB.dbExec("INSERT INTO frames (project, deployment_ID, frame_number, frame_time, comment, annotator, time_stamp)"+
                    " VALUES('"+sqlQuote(self.activeProject)+"', '"+sqlQuote(self.deployment)+"',"+self.frameText()+",'"+self.dtString+"','"+sqlQuote(comment)+"','"+sqlQuote(current_tators)+"','"+dt.strftime(self.timestamp_format)+"')")
            if self.metadataCheckBox.isChecked():
                # now we write metadata: what the panel has no field for stays
                types="','".join(sqlQuote(metadataType) for metadataType in self.metadataTypesDict.values())
                self.dataDB.dbExec("DELETE FROM FRAME_METADATA WHERE frame_number="+self.frameText()+" AND metadata_group='"+sqlQuote(self.metadataGroup)+"' AND metadata_type IN ('"+types+
                    "') AND deployment_ID='"+sqlQuote(self.deployment)+"'")
                if 'ExclusiveRadioBox1' in self.metadataTypesDict:
                    for rBtn in self.radioBtnTags1:
                        if rBtn.isChecked():
                            mdt_tag=rBtn.text()
                            # write exclusive radio button 1
                            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project, deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value,annotator)"+
                            " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+",'"+sqlQuote(self.metadataGroup)+"','"+sqlQuote(mdt_tag)+"','"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox1'])+
                            "','Checked','"+sqlQuote(self.annotator)+"')")
                            break # we can do this caouse its autoexclusive!
                            
                if 'ExclusiveRadioBox2' in self.metadataTypesDict:
                    for rBtn in self.radioBtnTags2:
                        if rBtn.isChecked():
                            mdt_tag=rBtn.text()
                            # write exclusive radio button 1
                            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project, deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                            " VALUES('"+sqlQuote(self.activeProject)+"', '"+sqlQuote(self.deployment)+"',"+self.frameText()+",'"+sqlQuote(self.metadataGroup)+"','"+sqlQuote(mdt_tag)+"','"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox2'])+
                            "','Checked','"+sqlQuote(self.annotator)+"')")
                            break # we can do this caouse its autoexclusive!
                                    
                if 'ExclusiveRadioBox3' in self.metadataTypesDict:
                    for rBtn in self.radioBtnTags3:
                        if rBtn.isChecked():
                            mdt_tag=rBtn.text()
                            # write exclusive radio button 1
                            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project, deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value,annotator)"+
                            " VALUES('"+sqlQuote(self.activeProject)+"', '"+sqlQuote(self.deployment)+"',"+self.frameText()+",'"+sqlQuote(self.metadataGroup)+"','"+sqlQuote(mdt_tag)+"','"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox3'])+
                            "','Checked','"+sqlQuote(self.annotator)+"')")
                            break # we can do this caouse its autoexclusive!
                            
                if 'LineEdit' in self.metadataTypesDict:
                    for i in list(range(len(self.metadataLineEdits))):
                        if not self.metadataLineEditLabels[i].isHidden():
                            mdt_tag=self.metadataLineEditLabels[i].text()
                            mtd_val=self.metadataLineEdits[i].text()
                            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project, deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                            " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+",'"+sqlQuote(self.metadataGroup)+"','"+sqlQuote(mdt_tag)+"','"+sqlQuote(self.metadataTypesDict['LineEdit'])+"','"+
                            sqlQuote(mtd_val)+"','"+sqlQuote(self.annotator)+"')")

                if 'CheckBox' in self.metadataTypesDict:
                    for i in list(range(len(self.metadataCheckBoxes))):
                        if not self.metadataCheckBoxes[i].isHidden():
                            mdt_tag=self.metadataCheckBoxes[i].text()
                            if self.metadataCheckBoxes[i].isChecked():
                                mtd_val='Checked'
                            else:
                                mtd_val='Unchecked'
                            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project,deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                            " VALUES('"+sqlQuote(self.activeProject)+"', '"+sqlQuote(self.deployment)+"',"+self.frameText()+",'"+sqlQuote(self.metadataGroup)+"','"+sqlQuote(mdt_tag)+"','"+sqlQuote(self.metadataTypesDict['CheckBox'])+"','"+
                            sqlQuote(mtd_val)+"','"+sqlQuote(self.annotator)+"')")
            if not self.metadataStickyBox.isChecked():# reset autoexclusive buttons
                self.clearAutoExclusiveRadioBtnBoxes()
            if self.showDataCheck.isChecked():
                self.datadlg.refreshView()
            if self.gridCheck.isChecked():
                self.writeGridDetailsToMetadata()
                self.speciesInGrid=set()
        except:
            self.showError()

    

    def showAnnotations(self):
        '''
        showAnnotations draws the targets and measurements of the frame when not recording, read
        only. After a measurement is chosen in the Measurements panel, its fish is drawn as usual
        and the other fish of that frame are faded.
        '''
        self.clearMarks()
        if self.dataDB is None or self.noLoad:
            return
        frame=self.frameText()
        if not frame.isdigit():
            return
        focus=None
        if self.annotationFocus:
            if str(self.annotationFocus[0])==frame:
                focus=self.annotationFocus[1]
            else:
                # the chosen measurement is on another frame
                self.annotationFocus=None
        size=self.guiSettings['LabelTextSize']
        query=self.dataDB.dbQuery("SELECT target_number, species_group FROM targets WHERE frame_number="+frame+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
        for target, species_group in query:
            target=int(target)
            alpha=255 if focus is None or target==focus else 60
            col=self.guiSettings['SceneColor']
            if species_group in self.speciesList:
                col=self.spcColors[self.speciesList.index(species_group)]
            spcLabel=''
            if self.guiSettings['LabelSpeciesParam']>0 and species_group:
                spcLabel=' '+species_group[0:self.guiSettings['LabelSpeciesParam']]
            query1=self.dataDB.dbQuery("SELECT LX, LY, RX, RY FROM points WHERE frame_number="+frame+" AND deployment_id='"+sqlQuote(self.deployment)+
                "' AND target_number="+str(target))
            for LX, LY, RX, RY in query1:
                style='o' if LX!=None and RX!=None else '+'
                for imageObj, x, y in [(self.gvLeft, LX, LY), (self.gvRight, RX, RY)]:
                    if x==None:
                        continue
                    marker=imageObj.addMark(QPointF(float(x), float(y)), style=style, color=col, size=1.0, thickness=1.0, alpha=alpha)
                    self.pointMarks.update({marker:[target, imageObj]})
                    marker.addLabel(str(target)+spcLabel, color=col, alpha=alpha, size=size, offset=self.textOffset, name='tnumber')
            query2=self.dataDB.dbQuery("SELECT line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2 FROM lines WHERE frame_number="+frame+
                " AND deployment_id='"+sqlQuote(self.deployment)+"' AND target_number="+str(target))
            for line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2 in query2:
                for imageObj, x1, y1, x2, y2 in [(self.gvLeft, LX1, LY1, LX2, LY2), (self.gvRight, RX1, RY1, RX2, RY2)]:
                    if QPointF(float(x1), float(y1))==QPointF(float(x2), float(y2)):
                        continue
                    line=imageObj.addDimensionLine(QPointF(float(x1), float(y1)), QPointF(float(x2), float(y2)), taillength=self.guiSettings['MeasureLineTailLength'],
                            thickness=self.guiSettings['MeasureLineWidth'], color=self.guiSettings['TargetLineColor'], alpha=alpha)
                    self.lineMarks[line]=[target, imageObj, line_label]
        self.refreshObservationLabels()

    def showMeasurement(self, frame, target):
        '''
        showMeasurement goes to the frame of a row clicked in the Measurements panel and shows its
        fish: selected while recording, otherwise drawn over the faded other fish of the frame.
        '''
        if self.noLoad:
            return
        if self.linkBtn.isChecked():
            if self.fishStep or self.pairPoints or self.measureBtn.isChecked():
                self.statusBar.showMessage('Finish marking, or press Esc, before choosing another fish.', 4000)
                return
            self.stopPlay()
        self.annotationFocus=(frame, target)
        if not self.recordBtn.isChecked() and self.leftImageFrames[self.imageSlider.value()]==frame:
            # same frame: the slider doesn't move, redraw here
            self.showAnnotations()
        self.changeSelectionFromTable(frame, target)
        if self.linkBtn.isChecked():
            self.pickLinkTarget(frame, target)

    def reloadData(self, annotationsOnly=False):
        if not self.recordBtn.isChecked():
            return
        try:
            # get frame level annotator
            query = self.dataDB.dbQuery("SELECT annotator FROM FRAMES WHERE frame_number="+self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
            current_tators, =query.first()
            if current_tators==None:
                current_tators=''
            tators=current_tators.split('|')
            if not self.annotator in tators:
                # add our tator
                if len(current_tators)>0:
                    current_tators=current_tators+"|"+self.annotator
                else:
                    current_tators=self.annotator
            self.annotatorLabel.setText(current_tators)
            self.frameAnnotators=current_tators
            if self.makeBoxes:
                # redraw boxes
                query = self.dataDB.dbQuery("SELECT camera_id,species_group,origin_x,origin_y,width,height,target_number FROM bounding_boxes WHERE frame_number="+self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
                for camera_id,species_group,origin_x,origin_y,width,height,target_number in query:
                    if camera_id=='left':
                        imageObj=self.gvLeft
                    else:
                        imageObj=self.gvRight
                    spcInd=None
                    for btn in self.spcButtons:
                        if btn.text()==species_group:
                            spcInd=self.spcButtons.index(btn)
                            break
                    if not spcInd==None:
                        col=self.spcColors[spcInd]
                    else:
                        col=[255,  0,  0]
                    boxCoords=QRect(int(origin_x),int(origin_y),int(width),int(height))
                    boxObj = imageObj.addPolygon(boxCoords,color=col, thickness=self.guiSettings['BoxLineThickness'], selectable=True,
                            selectThickness=4.0, selectColor=self.selColor)

                    self.boxMarks.update({boxObj:[int(target_number),  imageObj]})
                    #  and add a label - polygon labels are attached to the vertices and the first
                    #  argument is the index of the vertex you want to attach the label to. For
                    #  rubber band boxes, the verts are always ordered clockwise from the upper left
                    spcLabel=''
                    if self.guiSettings['LabelSpeciesParam']>0:
                        spcLabel=species_group
                        if len(spcLabel)>self.guiSettings['LabelSpeciesParam']:
                            spcLabel=spcLabel[0:self.guiSettings['LabelSpeciesParam']]
                    boxObj.addLabel(0, target_number+" "+spcLabel, color=col, size=self.guiSettings['LabelTextSize'])

            else:
                # draw targets
                self.activeLine[self.gvLeft]=None
                self.activeLine[self.gvRight]=None
                
                query = self.dataDB.dbQuery("SELECT target_number, species_group FROM targets WHERE frame_number="+
                self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"'")
                badLines=[]
                for target_number, species_group in query:
                    # points
                    query1 = self.dataDB.dbQuery("SELECT point_label, LX, LY, RX, RY FROM points WHERE frame_number="+
                    self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"' AND target_number="+target_number)
                    for point_label, LX, LY, RX, RY in query1:
                        spcLabel=''
                        if self.guiSettings['LabelSpeciesParam']>0:
                            spcLabel=species_group
                            if len(spcLabel)>self.guiSettings['LabelSpeciesParam']:
                                spcLabel=spcLabel[0:self.guiSettings['LabelSpeciesParam']]
                        # find out the class and appropriate color
                        if species_group in ['SceneRange',  'SceneMeasurement']:
                            col=self.guiSettings['SceneColor']
                            style='d'
                        else:
                            spcInd=None
                            for btn in self.spcButtons:
                                if btn.text()==species_group:
                                    spcInd=self.spcButtons.index(btn)
                                    break
                            if not spcInd==None:
                                col=self.spcColors[spcInd]
                                style='o'
                            else:
                                col=self.guiSettings['SceneColor']
                                style='o'
                        if RX==None and LX!=None:# this is in the left image only target
                            marker = self.gvLeft.addMark(QPointF(float(LX), float(LY)), style='+', color=col,
                                                          size=1.0, thickness=1.0, alpha=255, selectThickness=self.selThickness,  selectColor=self.selColor)

                            self.pointMarks.update({marker:[int(target_number),  self.gvLeft]})

                            marker.addLabel(target_number+" "+spcLabel, color=col,  size=self.guiSettings['LabelTextSize'], offset=self.textOffset, name='tnumber')
                            if not self.labelCheck.isChecked():
                                marker.hideLabels(None)

                        elif LX==None and RX!=None:# this is in the right image only target
                            marker = self.gvRight.addMark(QPointF(float(RX), float(RY)), style='+', color=col,
                                                          size=1.0, thickness=1.0, alpha=255, selectThickness=self.selThickness,  selectColor=self.selColor)
                            
                            marker.addLabel(target_number+" "+spcLabel , color=col,  size=self.guiSettings['LabelTextSize'], offset=self.textOffset, name='tnumber')
                            self.pointMarks.update({marker:[int(target_number),  self.gvRight]})
                            if not self.labelCheck.isChecked():
                                marker.hideLabels(None)
                        elif RX!=None and LX!=None:# this is a stereo target

                            marker = self.gvRight.addMark(QPointF(float(RX), float(RY)), style=style, color=col,
                                                          size=1.0, thickness=1.0, alpha=255, selectThickness=self.selThickness,  selectColor=self.selColor)
                            self.pointMarks.update({marker:[int(target_number),  self.gvRight]})
                            marker.addLabel(target_number+" "+spcLabel , color=col,  size=self.guiSettings['LabelTextSize'], offset=self.textOffset, name='tnumber')
                            if not self.labelCheck.isChecked():
                                marker.hideLabels(None)
                            marker = self.gvLeft.addMark(QPointF(float(LX), float(LY)), style=style, color=col,
                                                          size=1.0, thickness=1.0, alpha=255, selectThickness=self.selThickness,  selectColor=self.selColor)
                            self.pointMarks.update({marker:[int(target_number),  self.gvLeft]})
                            targetLabel=target_number
                            if self.guiSettings['ShowClassOnLabel']=='true':
                                targetLabel=targetLabel+' '+species_group
                            marker.addLabel(targetLabel+" "+spcLabel, color=col,size=self.guiSettings['LabelTextSize'], offset=self.textOffset, name='tnumber')
                            if not self.labelCheck.isChecked():
                                marker.hideLabels(None)
                    # lines
                    query2 = self.dataDB.dbQuery("SELECT line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2 FROM lines WHERE frame_number="+
                    self.frameText()+" AND deployment_id='"+sqlQuote(self.deployment)+"' AND target_number="+target_number)
                    for line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2 in query2:
                        if species_group == 'SceneMeasurement':  #this is a line only object
                            col=self.guiSettings['SceneColor']
                        else:# this is a measurement line associated with a target
                            col=self.guiSettings['TargetLineColor']
        #                print(query.value(2).toString())
                        left=[QPointF(float(LX1), float(LY1)), QPointF(float(LX2), float(LY2))]
                        right=[QPointF(float(RX1), float(RY1)), QPointF(float(RX2), float(RY2))]
                        if left[0]==left[1] or right[0]==right[1]:# saved by older versions
                            QMessageBox.warning(self, "ERROR", "Target "+target_number+" has a "+str(line_label)+" line that starts and ends at the same point, which is an Error.  The line will be deleted.")
                            badLines.append((int(target_number), line_label))
                            continue
                        stPoint, endPoint=left
                        lineObjsL=self.gvLeft.addDimensionLine(stPoint,endPoint, taillength=self.guiSettings['MeasureLineTailLength'], thickness=self.guiSettings['MeasureLineWidth'],  color=col)
                        self.lineMarks.update({lineObjsL:[int(target_number),  self.gvLeft, line_label]})
                        # right image
                        stPoint, endPoint=right
                        lineObjs=self.gvRight.addDimensionLine(stPoint,endPoint, taillength=self.guiSettings['MeasureLineTailLength'], thickness=self.guiSettings['MeasureLineWidth'], color=col)
                        self.lineMarks.update({lineObjs:[int(target_number),  self.gvRight, line_label]})

                for target, label in badLines:
                    dbConnection.execute(self.dataDB.db, 'DELETE FROM lines WHERE deployment_id=? AND frame_number=? AND target_number=? AND line_label IS ?',
                                         (self.deployment, int(self.frameText()), target, label))
                if badLines:
                    self.measurementsDock.refresh()
                self.refreshObservationLabels()
            if annotationsOnly or self.frameDataShown==self.frameText():
                # the same frame drawn again (Esc, a deleted mark): keep the frame data being typed
                return
            self.frameDataShown=self.frameText()
            # relod frame metadata
            if self.settings['CollectMetadata'].lower()=='true' or self.settings['CollectMetadata'].lower()=='yes':
                if self.frameHasMetadata():
                    # a retained selection fills only the frames that have none
                    self.clearAutoExclusiveRadioBtnBoxes()
                if 'ExclusiveRadioBox1' in self.metadataTypesDict:
                    query = self.dataDB.dbQuery("SELECT metadata_tag, metadata_value FROM FRAME_METADATA WHERE frame_number="+
                    self.frameText()+" AND metadata_group='"+sqlQuote(self.metadataGroup)+"' AND metadata_type='"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox1'])+"' AND deployment_id='"+sqlQuote(self.deployment)+"'")
                    # this should be only one
                    radioBtnTag1,  val=query.first()
                    if radioBtnTag1:
                        for tag in self.radioBtnTags1:
                            if tag.text()==radioBtnTag1:
                                tag.setChecked(True)
                                    
                if 'ExclusiveRadioBox2' in self.metadataTypesDict:
                    query = self.dataDB.dbQuery("SELECT metadata_tag, metadata_value FROM FRAME_METADATA WHERE frame_number="+
                    self.frameText()+" AND metadata_group='"+sqlQuote(self.metadataGroup)+"' AND metadata_type='"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox2'])+"' AND deployment_id='"+sqlQuote(self.deployment)+"'")
                    # this should be only one
                    radioBtnTag2,  val=query.first()
                    if radioBtnTag2:
                        for tag in self.radioBtnTags2:
                            if tag.text()==radioBtnTag2:
                                tag.setChecked(True)
                                    
                if 'ExclusiveRadioBox3' in self.metadataTypesDict:
                    query = self.dataDB.dbQuery("SELECT metadata_tag, metadata_value FROM FRAME_METADATA WHERE frame_number="+
                    self.frameText()+" AND metadata_group='"+sqlQuote(self.metadataGroup)+"' AND metadata_type='"+sqlQuote(self.metadataTypesDict['ExclusiveRadioBox3'])+"' AND deployment_id='"+sqlQuote(self.deployment)+"'")
                    # this should be only one
                    radioBtnTag3,  val=query.first()
                    if radioBtnTag3:
                        for tag in self.radioBtnTags3:
                            if tag.text()==radioBtnTag3:
                                tag.setChecked(True)
                                    
                if 'LineEdit' in self.metadataTypesDict:
                    query = self.dataDB.dbQuery("SELECT metadata_tag, metadata_value FROM FRAME_METADATA WHERE frame_number="+
                    self.frameText()+" AND metadata_group='"+sqlQuote(self.metadataGroup)+"' AND metadata_type='"+sqlQuote(self.metadataTypesDict['LineEdit'])+"' AND deployment_id='"+sqlQuote(self.deployment)+"'")
                    for lineEditTag,  val in query:
                        if lineEditTag:
                            for i in list(range(len(self.metadataLineEditLabels))):
                                if self.metadataLineEditLabels[i].text()==lineEditTag:
                                    self.metadataLineEdits[i].setText(val)
                                        
                if 'CheckBox' in self.metadataTypesDict:
                    query = self.dataDB.dbQuery("SELECT metadata_tag, metadata_value FROM FRAME_METADATA WHERE frame_number="+
                    self.frameText()+" AND metadata_group='"+sqlQuote(self.metadataGroup)+"' AND metadata_type='"+sqlQuote(self.metadataTypesDict['CheckBox'])+"' AND deployment_id='"+sqlQuote(self.deployment)+"'")
                    for checkBoxTag,  val in query:
                        if checkBoxTag:
                            for i in list(range(len(self.metadataLineEditLabels))):
                                if self.metadataCheckBoxes[i].text()==checkBoxTag:
                                    if val=='Checked':
                                        self.metadataCheckBoxes[i].setChecked(True)
                                    else:
                                        self.metadataCheckBoxes[i].setChecked(False)
            # reload the frame comment
            frame=self.leftImageFrames[self.imageSlider.value()]
            self.frameCommentDlg.showComment(str(frame))
        except:
            self.showError()
            
                
    def frameHasMetadata(self):
        query=self.dataDB.dbQuery("SELECT COUNT(*) FROM FRAME_METADATA WHERE frame_number="+self.frameText()+
            " AND metadata_group='"+sqlQuote(self.metadataGroup)+"' AND deployment_id='"+sqlQuote(self.deployment)+"'")
        return int(query.first()[0])>0

    def clearMetadataSelections(self):
        # what is stored for the frame on screen stays shown. Outside Record (also while a profile is being loaded) there is no such frame
        if not self.metadataStickyBox.isChecked() and not (self.recordingOn and self.frameHasMetadata()):
            self.clearAutoExclusiveRadioBtnBoxes()
        
    def clearAutoExclusiveRadioBtnBoxes(self):
        for rad in self.radioBtnTags1:
            rad.setAutoExclusive(False)
            rad.setChecked(False)
            rad.setAutoExclusive(True)
        for rad in self.radioBtnTags2:
            rad.setAutoExclusive(False)
            rad.setChecked(False)
            rad.setAutoExclusive(True)
        for rad in self.radioBtnTags3:
            rad.setAutoExclusive(False)
            rad.setChecked(False)
            rad.setAutoExclusive(True)


    def clearMarks(self):
        self.clearEpipolar()
        self.gvLeft.removeAllItems()
        self.gvRight.removeAllItems()
        self.lineMarks={}
        self.pointMarks={}
        self.boxMarks={}
        # the marks are deleted: forget any reference to them
        self.__selectedItems=[]
        self.activeMark[self.gvLeft]=None
        self.activeMark[self.gvRight]=None

    def copyImg(self):
        dirDlg = QFileDialog(self)
        copyDir = dirDlg.getExistingDirectory(self, 'Select Copy Location', self.__copyImageDir,
                                              QFileDialog.Option.ShowDirsOnly)
        if copyDir !='':
            self.__copyImageDir=copyDir
            if self.videoMode:
                # no image files to copy - save the current frames instead
                for gvObj, file in [(self.gvRight, self.RFile), (self.gvLeft, self.LFile)]:
                    if file:
                        name=os.path.splitext(os.path.basename(file))[0]+'_frame%06d.png' % int(self.frameText())
                        cv2.imwrite(copyDir+'/'+name, gvObj.image.sourceData)
            else:
                for file in [self.RFile, self.LFile]:
                    if file:
                        QFile(file).copy(copyDir+'/'+file.split('/')[-1])

    def changeActiveTarget(self,  target,  frame,  zoom):
        if int(frame)!=self.imageSlider.value():
            self.imageSlider.setValue(int(frame))
            self.fitCameraViews()
        for items in self.__selectedItems:
            items.setSelected(False)
        self.__selectedItems=[]
        self.activeMark [self.gvRight]=None
        self.activeMark [self.gvLeft]=None
        for item, info in self.pointMarks.items():
            if info[0]==int(target):
                item.setSelected(True)
                self.__selectedItems.append(item)
                if info[1]==self.gvLeft:
                    self.activeMark [self.gvLeft]=item
                else:
                    self.activeMark [self.gvRight]=item
        if self.activeMark[self.gvLeft]:
            self.gvLeft.zoomToMark(self.activeMark[self.gvLeft], int(zoom))
        if self.activeMark[self.gvRight]:
            self.gvRight.zoomToMark(self.activeMark[self.gvRight], int(zoom))

#
#    def toggleClass(self, species):
#        for btn in self.spcButtons:
#            if btn.text()==species:
#                btn.setChecked(True)
#            else:
#                btn.setChecked(False)

    def calculate(self, what):
        unit=10
        if what=='point':
            xL=ny.array([[self.targetPosition[0].x()],[self.targetPosition[0].y()]])
            xR=ny.array([[self.targetPosition[1].x()],[self.targetPosition[1].y()]])
            (XL, XR)=self.stereoComp.triangulatePoint(xL, xR)
            lx=XL[0, 0]/unit
            ly=XL[2, 0]/unit
            lz=-XL[1, 0]/unit
            xLp=self.stereoComp.projectPoint(XL, 'L')
            xRp=self.stereoComp.projectPoint(XR, 'R')
            width=max(self.gvLeft.imgPixmap.width(), self.gvRight.imgPixmap.width())
            error=self.stereoComp.computeError(xL,xLp,xR,xRp)
            #error=error/width*10000

            Range=round(sqrt(lx**2+ly**2+lz**2), len(str(unit)))
            self.targetStereoData=[Range, error,  lx, ly, lz]
        elif what=='line':
            lineL=self.activeLine[self.gvLeft].getLine()
            lineR=self.activeLine[self.gvRight].getLine()
            LHX=lineL.x1()
            LHY=lineL.y1()
            LTX=lineL.x2()
            LTY=lineL.y2()
            RHX=lineR.x1()
            RHY=lineR.y1()
            RTX=lineR.x2()
            RTY=lineR.y2()
            xL=ny.array([[LHX,LTX],[LHY,LTY]])
            xR=ny.array([[RHX,RTX],[RHY,RTY]])

            (XL, XR)=self.stereoComp.triangulatePoint(xL, xR)
            xLp=self.stereoComp.projectPoint(XL, 'L')
            xRp=self.stereoComp.projectPoint(XR, 'R')

            width=max(self.gvLeft.imgPixmap.width(), self.gvRight.imgPixmap.width())
            error=self.stereoComp.computeError(xL,xLp,xR,xRp)
            #error=(error/width)*10000
            lhx=XL[0, 0]/unit
            lhy=XL[2, 0]/unit
            lhz=-XL[1, 0]/unit
            ltx=XL[0, 1]/unit
            lty=XL[2, 1]/unit
            ltz=-XL[1, 1]/unit
            rhx=XR[0, 0]/unit
            rhy=XR[2, 0]/unit
            rhz=-XR[1, 0]/unit
            rtx=XR[0, 1]/unit
            rty=XR[2, 1]/unit
            rtz=-XR[1, 1]/unit
            length=round((sqrt((lhx-ltx)**2+(lhy-lty)**2+(lhz-ltz)**2)+sqrt((rhx-rtx)**2+(rhy-rty)**2+(rhz-rtz)**2))/2, len(str(unit)))
            Range=round(sqrt(((lhx+ltx/2))**2+((lhy+lty)/2)**2+((lhz+ltz)/2)**2), len(str(unit)))# range from left camera
            self.targetStereoData=[length, Range, error,  LHX, LHY,LTX,LTY, RHX, RHY,RTX,RTY,lhx, lhy, lhz,ltx,lty, ltz]

    def recompute3D(self):
        if not self.stereoAvailable():
            return
        try:
            with targetlinks.transaction(self.dataDB.db):
                self.recomputePositions()
        except Exception:
            self.showError()
            return
        self.markUndoHistory.clear()
        QMessageBox.warning(self, "INFO", "Positions have been recalculated :-)")
        self.__changeImage()
        self.measurementsDock.refresh()

    def recomputePositions(self):
        '''
        recomputePositions computes the points and lengths again from their clicks, with the calibration in use, which
        the lengths are marked with. It raises when it can't.
        '''
        try:
            # points
            where=" WHERE deployment_id='"+sqlQuote(self.deployment)+"' AND "
            sql=("SELECT deployment_id, frame_number, target_number, point_label, LX, LY, RX, RY FROM points"+where+"range is not NULL") #LHX, LHY, LTX, LTY,  RHX, RHY, RTX, RTY
            self.targetPosition=[None,  None]
            query = self.dataDB.dbQuery(sql)
            for deployment, frame_number, target_number,point_label,  LX, LY, RX, RY in query: #, LHX, LHY, LTX, LTY,  RHX, RHY, RTX, RTY
                self.targetPosition[0]=QPointF(float(LX), float(LY))
                self.targetPosition[1]=QPointF(float(RX), float(RY))
                self.calculate('point')
                #self.targetStereoData=[range, error,  lx, ly, lz]
                sql=("UPDATE points SET Range = "+str(self.targetStereoData[0])+",  Error = "+str(self.targetStereoData[1])+",  x = "+
                str(self.targetStereoData[2])+",  y = "+str(self.targetStereoData[3])+",  z = "+str(self.targetStereoData[4])+where+"frame_number = "+
                frame_number+" AND target_number="+target_number+" AND point_label='"+point_label+"'")
                self.dataDB.dbExec(sql)
            # lines
            clicked="LX1+LY1+LX2+LY2+RX1+RY1+RX2+RY2 is not NULL"
            sql=("SELECT deployment_id, frame_number, target_number, line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2 FROM lines"+where+clicked) #LHX, LHY, LTX, LTY,  RHX, RHY, RTX, RTY
            from QImageViewer import QIVDimensionLine
            query = self.dataDB.dbQuery(sql)
            for deployment, frame_number, target_number,line_label, LX1, LY1, LX2, LY2, RX1, RY1, RX2, RY2 in query:
                dimLine = QIVDimensionLine.QIVDimensionLine(startPoint=QPointF(float(LX1), float(LY1)), endPoint=QPointF(float(LX2), float(LY2)), color=self.guiSettings['TargetLineColor'],
                                    thickness=self.guiSettings['MeasureLineWidth'], alpha=255, linestyle='-',
                                    taillength=self.guiSettings['MeasureLineTailLength'], view=self.gvLeft)
                self.activeLine[self.gvLeft] = dimLine
                dimLine = QIVDimensionLine.QIVDimensionLine(startPoint=QPointF(float(RX1), float(RY1)), endPoint=QPointF(float(RX2), float(RY2)), color=self.guiSettings['TargetLineColor'],
                                    thickness=self.guiSettings['MeasureLineWidth'], alpha=255, linestyle='-',
                                    taillength=self.guiSettings['MeasureLineTailLength'], view=self.gvRight)
                self.activeLine[self.gvRight] = dimLine
                self.calculate('line')
                #self.targetStereoData=[length, range, error,  LHX, LHY,LTX,LTY, RHX, RHY,RTX,RTY,lhx, lhy, lhz,ltx,lty, ltz]
                self.dataDB.dbExec("UPDATE lines SET Length = "+str(self.targetStereoData[0])+", Error = "+str(self.targetStereoData[2])+",  X1 = "+
                str(self.targetStereoData[11])+",  Y1 = "+str(self.targetStereoData[12])+",  Z1 = "+str(self.targetStereoData[13])+", X2 = "+
                str(self.targetStereoData[14])+", Y2 = "+str(self.targetStereoData[15])+", Z2 = "+str(self.targetStereoData[16])+where+"frame_number = "+
                frame_number+" AND target_number="+target_number+" AND line_label='"+line_label+"'")
            dbConnection.execute(self.dataDB.db, 'UPDATE lines SET calibration=?'+where+clicked, (self.calibrationName,))
        finally:
            # the lines made for calculate() are on no image
            self.activeLine={view: None for view in (self.gvLeft, self.gvRight)}

    def checkBoxAction(self):
        if self.sender()==self.closeupCheck:
            if self.closeupCheck.isChecked():
                position = self.appSettings.value('zoomwinposition', QPoint(10,10))
                #self.closeup.move(position)
                self.closeup.show()
            else:
                self.appSettings.setValue('zoomwinposition', self.closeup.pos())
                self.closeup.hide()
        elif self.sender()==self.showDataCheck and self.datadlg is not None:
            if self.showDataCheck.isChecked():
                position = self.appSettings.value('datawinposition', QPoint(10,10))
                #self.datadlg.move(position)
                self.datadlg.show()
                self.datadlg.refreshView()
            else:
                self.appSettings.setValue('datawinposition', self.datadlg.pos())
                self.datadlg.hide()
        elif self.sender()==self.labelCheck:
            self.refreshObservationLabels()
        elif self.sender()==self.metadataCheckBox:
            if self.metadataCheckBox.isChecked():
                # enable metadata inputs
                for widget in self.metadataWidgets:
                    widget.setEnabled(True)
            else:
                # disable metadata inputs
                for widget in self.metadataWidgets:
                    widget.setEnabled(False)
    def gridBoxAction(self):

        if self.gridCheck.isChecked(): # we are adding grid
            self.showGrid()
        else:
            self.clearGridAndSave()
            
    def gridNumber(self, gridsize):
        '''
        gridNumber returns the number (metadata_tag) of the grid of this size on the frame on screen and True, or the
        next free number and False.
        '''
        query=self.dataDB.dbQuery("SELECT metadata_tag, metadata_type, metadata_value FROM FRAME_METADATA WHERE frame_number="+self.frameText()+\
        " AND metadata_group='CountingGridInformation' AND deployment_id='"+sqlQuote(self.deployment)+"'")
        rows=[(int(tag), kind, value) for tag, kind, value in query]
        # the lowest: older versions could store a size twice
        same=[number for number, kind, value in rows if kind=='GridSize' and value==gridsize]
        if same:
            return min(same), True
        return max([number for number, kind, value in rows], default=0)+1, False

    def showGrid(self):
        if self.activeGV=='Right':# figure out which gv is up
            gvObj=self.gvRight
        else:
            gvObj=self.gvLeft
        # a grid of this size used before on the frame comes back with its random square
        gridsize=self.gridSetup['GridSize']
        number, stored=self.gridNumber(gridsize)
        shown=(self.deployment, self.frameText(), gridsize)
        if stored or shown!=self.gridShown:
            # drawn again on the same frame (Esc, a deleted mark), a grid not saved yet keeps the square that is being counted
            self.randomCell=None
        self.gridShown=shown
        if stored:
            query=self.dataDB.dbQuery("SELECT metadata_value FROM FRAME_METADATA WHERE frame_number="+self.frameText()+\
            " AND metadata_group='CountingGridInformation' AND metadata_tag='"+str(number)+"' AND metadata_type='RandomCell' AND deployment_id='"+sqlQuote(self.deployment)+"'")
            randomCell, =query.first()
            if randomCell not in (None, 'None'):
                self.randomCell=int(randomCell)

        x=gvObj.imgPixmap.width()
        y=gvObj.imgPixmap.height()
        if gridsize=='1x2':# vertical slip in two
            vLine1 = gvObj.addDimensionLine(QPointF(x/2, 0), QPointF(x/2, y), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)

            self.gridLines[gvObj] = [vLine1]

        elif gridsize=='2x2':# vertical & horizontal slip in two
            vLine1 = gvObj.addDimensionLine(QPointF(x/2, 0), QPointF(x/2, y), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)
            hLine1 = gvObj.addDimensionLine(QPointF(0, y/2), QPointF(x, y/2), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)

            self.gridLines[gvObj] = [vLine1, hLine1]
        elif gridsize=='2x3':# same as previous vertical slip in three
            vLine1 = gvObj.addDimensionLine(QPointF(x/3, 0), QPointF(x/3, y), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)
            vLine2 = gvObj.addDimensionLine(QPointF(2*x/3, 0), QPointF(2*x/3, y), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)
            hLine1 = gvObj.addDimensionLine(QPointF(0, y/2), QPointF(x, y/2), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)

            self.gridLines[gvObj] = [vLine1, vLine2,  hLine1]
        elif gridsize=='3x3':# horizontal and vertical slip in three
            vLine1 = gvObj.addDimensionLine(QPointF(x/3, 0), QPointF(x/3, y), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)
            vLine2 = gvObj.addDimensionLine(QPointF(2*x/3, 0), QPointF(2*x/3, y), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)
            hLine1 = gvObj.addDimensionLine(QPointF(0, y/3), QPointF(x, y/3), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)
            hLine2 = gvObj.addDimensionLine(QPointF(0, 2*y/3), QPointF(x, 2*y/3), color=self.gridSetup['GridLineColor'],
                                thickness=self.gridSetup['GridLineThickness'], alpha=255, linestyle=self.gridSetup['GridLineStyle'], taillength=0)

            self.gridLines[gvObj] = [vLine1, vLine2,  hLine1,  hLine2]
        if self.gridSetup['RandomizeCell']:
            self.lightupRandomCell(gridsize)
        else:
            self.randomCellLines[gvObj]=None
            self.randomCell=None
                
    def clearGridAndSave(self):
        if self.activeGV=='Right':# figure out which gv is up
            gvObj=self.gvRight
        else:
            gvObj=self.gvLeft
        # write data, if any
        if len(self.speciesInGrid)>0:
            self.writeGridDetailsToMetadata()
            self.speciesInGrid=set()
        # remove lines
        for lineObj in self.gridLines[gvObj]:
            gvObj.removeItem(lineObj)
        if self.randomCellLines[gvObj]:
            gvObj.removeItem(self.randomCellLines[gvObj])
            self.randomCell=None
            
    def lightupRandomCell(self,  gridsize):
        if self.activeGV=='Right':# figure out which gv is up
            gvObj=self.gvRight
        else:
            gvObj=self.gvLeft
        # delete any prevuious random grid
        gvObj.removeItem(self.randomCellLines[gvObj])
        x=gvObj.imgPixmap.width()
        y=gvObj.imgPixmap.height()
        self.randomCellBounds=[0, x, 0, y]
        if gridsize=='1x2':# vertical slip in two
            # get a random box
            if self.randomCell is None:
                self.randomCell=random.randrange(2)
            if self.randomCell==0:#clockwise from top left
                verts=[QPointF(0, y), QPointF(0, 0), QPointF(x/2, 0), QPointF(x/2, y)]
                self.randomCellBounds=[0, x/2, 0, y]
            else:
                verts=[QPointF(x/2, 0), QPointF(x/2, y), QPointF(x, y), QPointF(x, 0)]
                self.randomCellBounds=[x/2, x,  0, y]
                
        elif gridsize=='2x2':# vertical & horizontal slip in two\
            # get a random self.randomCell
            if self.randomCell is None:
                self.randomCell=random.randrange(4)
            if self.randomCell==0:#row order from top left
                verts=[QPointF(0, y/2), QPointF(0, 0), QPointF(x/2, 0), QPointF(x/2, y/2)]
                self.randomCellBounds=[0, x/2, 0, y/2]
            elif self.randomCell==1:
                verts=[QPointF(x/2, y/2), QPointF(x/2, 0), QPointF(x, 0), QPointF(x, y/2)]
                self.randomCellBounds=[x/2, x, 0, y/2]
            elif self.randomCell==2:
                verts=[QPointF(0, y/2), QPointF(0, y), QPointF(x/2, y), QPointF(x/2, y/2)]
                self.randomCellBounds=[0, x/2, y/2, y ]
            else:
                verts=[QPointF(x/2, y/2), QPointF(x/2, y), QPointF(x, y), QPointF(x, y/2)]
                self.randomCellBounds=[x/2, x, y/2,  y]
                
        elif gridsize=='2x3':# same as previous vertical slip in three
            # get a random self.randomCell
            if self.randomCell is None:
                self.randomCell=random.randrange(6)
            if self.randomCell==0:#row order from top left
                verts=[QPointF(0, y/2), QPointF(0, 0), QPointF(x/3, 0), QPointF(x/3, y/2)]
                self.randomCellBounds=[0, x/3, 0, y/2]
            elif self.randomCell==1:
                verts=[QPointF(x/3, y/2), QPointF(x/3, 0), QPointF(2*x/3, 0), QPointF(2*x/3, y/2)]
                self.randomCellBounds=[x/3, 2*x/3, 0, y/2]
            elif self.randomCell==2:
                verts=[QPointF(2*x/3, y/2), QPointF(2*x/3, 0), QPointF(x, 0), QPointF(x,  y/2)]
                self.randomCellBounds=[2*x/3, x, 0, y/2]
            elif self.randomCell==3:
                verts=[QPointF(0, y), QPointF(0, y/2), QPointF(x/3, y/2), QPointF(x/3, y)]
                self.randomCellBounds=[0, x/3, y/2, y]
            elif self.randomCell==4:
                verts=[QPointF(x/3, y), QPointF(x/3,  y/2), QPointF(2*x/3,  y/2), QPointF(2*x/3, y)]
                self.randomCellBounds=[x/3,2*x/3,  y/2, y]
            elif self.randomCell==5:
                verts=[QPointF(2*x/3, y), QPointF(2*x/3,  y/2), QPointF(x,  y/2), QPointF(x,  y)]
                self.randomCellBounds=[2*x/3,x,  y/2, y]
                
        elif gridsize=='3x3':# same as previous vertical slip in three
            # get a random self.randomCell
            if self.randomCell is None:
                self.randomCell=random.randrange(9)
            if self.randomCell==0:#clockwise from top left
                verts=[QPointF(0, y/3), QPointF(0, 0), QPointF(x/3, 0), QPointF(x/3, y/3)]
                self.randomCellBounds=[0,x/3, 0,  y/3]
            elif self.randomCell==1:
                verts=[QPointF(x/3, y/3), QPointF(x/3, 0), QPointF(2*x/3, 0), QPointF(2*x/3, y/3)]
                self.randomCellBounds=[x/3, 2*x/3,  0,  y/3]
            elif self.randomCell==2:
                verts=[QPointF(2*x/3, y/3), QPointF(2*x/3, 0), QPointF(x, 0), QPointF(x, y/3)]
                self.randomCellBounds=[2*x/3, x,  0,  y/3]
            elif self.randomCell==3:
                verts=[QPointF(0, 2*y/3), QPointF(0, y/3), QPointF(x/3, y/3), QPointF(x/3, 2*y/3)]
                self.randomCellBounds=[0,x/3, y/3, 2*y/3]
            elif self.randomCell==4:
                verts=[QPointF(x/3, 2*y/3), QPointF(x/3, y/3), QPointF(2*x/3, y/3), QPointF(2*x/3, 2*y/3)]
                self.randomCellBounds=[x/3,2*x/3,  y/3, 2*y/3]
            elif self.randomCell==5:
                verts=[QPointF(2*x/3, 2*y/3), QPointF(2*x/3, y/3), QPointF(x, y/3), QPointF(x, 2*y/3)]
                self.randomCellBounds=[2*x/3, x,  y/3, 2*y/3]
            elif self.randomCell==6:
                verts=[QPointF(0, y), QPointF(0, 2*y/3), QPointF(x/3, 2*y/3), QPointF(x/3,y)]
                self.randomCellBounds=[0, x/3,  2*y/3, y]
            elif self.randomCell==7:
                verts=[QPointF(x/3, y), QPointF(x/3, 2*y/3), QPointF(2*x/3, 2*y/3), QPointF(2*x/3, y)]
                self.randomCellBounds=[x/3, 2*x/3,  2*y/3, y]
            else:
                verts=[QPointF(2*x/3, y), QPointF(2*x/3, 2*y/3), QPointF(x, 2*y/3), QPointF(x, y)]
                self.randomCellBounds=[2*x/3, x, 2*y/3, y]
                
        randBoxObj = gvObj.addPolygon(verts, color=self.gridSetup['CellLineColor'],
                                thickness=self.gridSetup['GridLineThickness']*2, alpha=255, linestyle='_')
        self.randomCellLines[gvObj] = randBoxObj
        
    def writeGridDetailsToMetadata(self):
        number, stored=self.gridNumber(self.gridSetup['GridSize'])
        if stored:# this size grid already exists for this frame, update species list?
            query=self.dataDB.dbQuery("SELECT metadata_value FROM FRAME_METADATA WHERE frame_number="+self.frameText()+\
            " AND metadata_group='CountingGridInformation' AND metadata_tag='"+str(number)+"' AND metadata_type='SpeciesInGrid' AND deployment_id='"+sqlQuote(self.deployment)+"'")
            spc_list=query.first()[0].split(";")# we may have an existing grid we collected data with
            for spc in spc_list:
                if spc:
                    self.speciesInGrid.add(spc)
            # update species list if user added more counts
            self.dataDB.dbExec("UPDATE FRAME_METADATA SET metadata_value = '"+sqlQuote(";".join(self.speciesInGrid))+"' WHERE frame_number="+self.frameText()+\
            " AND metadata_group = 'CountingGridInformation'"+
             "AND metadata_type='SpeciesInGrid' AND metadata_tag='"+str(number)+"' AND deployment_id='"+sqlQuote(self.deployment)+"'")
        else: # new grid, need to write everything
            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project,deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                                " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+",'CountingGridInformation','"+str(number)+"','GridSize','"+
                                self.gridSetup['GridSize']+"','"+sqlQuote(self.annotator)+"')")
            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project,deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                                " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+",'CountingGridInformation','"+str(number)+"','SpeciesInGrid','"+
                                sqlQuote(";".join(self.speciesInGrid))+"','"+sqlQuote(self.annotator)+"')")
            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project,deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                                " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+",'CountingGridInformation','"+str(number)+"','RandomCell','"+
                                str(self.randomCell)+"','"+sqlQuote(self.annotator)+"')")
            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project,deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                                " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+",'CountingGridInformation','"+str(number)+"','CameraUsed','"+
                                self.activeGV+"','"+sqlQuote(self.annotator)+"')")
            vals=self.gridSetup['GridSize'].split('x')
            self.dataDB.dbExec("INSERT INTO FRAME_METADATA (project, deployment_ID, frame_number, metadata_group, metadata_tag, metadata_type, metadata_value, annotator)"+
                                " VALUES('"+sqlQuote(self.activeProject)+"','"+sqlQuote(self.deployment)+"',"+self.frameText()+",'CountingGridInformation','"+str(number)+"','ScalingFactor','"+
                                str(int(vals[0])*int(vals[1]))+"','"+sqlQuote(self.annotator)+"')")

    def clearGridData(self):
        reply=QMessageBox.warning(self, "WARNING", "Sure you want to delete the grid data for this frame?",  QMessageBox.Yes, QMessageBox.No)
        if reply==QMessageBox.Yes:
            self.gridCheck.setChecked(False)
            self.dataDB.dbExec("DELETE FROM FRAME_METADATA WHERE frame_number="+self.frameText()+" AND deployment_ID='"+sqlQuote(self.deployment)+"' AND metadata_group='CountingGridInformation'")
            self.gridBoxAction()

    def writeDatatoCSV(self):
        '''
        writeDatatoCSV writes a CSV copy of the tables of the deployment next to its database.
        '''
        if not self.dataDB:
            return
        dataFolder=self.sourcePath.path() + '/' + self.deployment + '/' + "data" + '/'
        inUse=[]
        try:
            with closing(sqlite3.connect(self.dataPath + self.activeProject+'_' + self.deployment+'.db')) as conn:
                for table in ['frames', 'targets', 'points', 'lines', 'bounding_boxes', 'frame_metadata']:
                    filename=self.activeProject+'_' + self.deployment+'_'+table+'.csv'
                    try:
                        csvexport.writeQuery(conn, "SELECT * FROM "+table+" WHERE  deployment_id='"+sqlQuote(self.deployment)+"'",
                                dataFolder+filename, {'NAME': 'obs_id', 'name': 'obs_id'} if table=='lines' else {})
                    except PermissionError:
                        inUse.append(filename)
            for table, names, rows in self.tracksDock.csvTables():
                filename=self.activeProject+'_' + self.deployment+'_'+table+'.csv'
                try:
                    csvexport.writeRows(dataFolder+filename, names, rows)
                except PermissionError:
                    inUse.append(filename)
            # write out image adjustments as well
            imageadjustments={'left':self.gvLeft.image.getParameters(), 'right':self.gvRight.image.getParameters()}
            ny.save(dataFolder + self.deployment+'_image_adjustments', imageadjustments)
        except:
            self.showError()
        if inUse:
            QMessageBox.warning(self, "CSV files not updated", "These files are open in another program, such as Excel, and were not updated:\n\n"+
                    "\n".join(inUse)+"\n\nYour measurements are safe in the database. To update the files, close the other program, then open and close this deployment again.")


    def rgbStr2Lists(self,  rgbstr):
        try:
            vals=rgbstr.split(',')
            rgblist=[int(vals[0]), int(vals[1]), int(vals[2])]
            return(rgblist)
        except:
            self.showError()
            
    def closeEvent(self, event):
        self.dockCameras()
        self.closeup.hide()
        if (self.datadlg):
            try:
                self.datadlg.hide()
                self.appSettings.value('datawinposition', self.datadlg.pos())
            except:
                self.showError()

        #  shut down the fetchers and accept
        self.appSettings.setValue('winposition', self.pos())
        self.appSettings.setValue('winsize', self.size())
        # the layout of the window: restored at the next start (see __init__)
        self.appSettings.setValue('layoutVersion', LAYOUT_VERSION)
        self.appSettings.setValue('geometry', self.saveGeometry())
        self.appSettings.setValue('windowState', self.saveState(LAYOUT_VERSION))
        self.appSettings.setValue('samplerate', self.sampleRateEdit.text())
        self.appSettings.setValue('zoomwinposition', self.closeup.pos())
        self.appSettings.setValue('copyimagedir', self.__copyImageDir)
        # stash gui settings
        self.appSettings.setValue('MeasureLineWidth',self.guiSettings['MeasureLineWidth'])
        self.appSettings.setValue('MeasureLineTailLength',self.guiSettings['MeasureLineTailLength'])
        colstr=str(self.guiSettings['TargetLineColor'][0])+","+str(self.guiSettings['TargetLineColor'][1])+","+str(self.guiSettings['TargetLineColor'][2])
        self.appSettings.setValue('TargetLineColor', colstr)
        colstr=str(self.guiSettings['SceneColor'][0])+","+str(self.guiSettings['SceneColor'][1])+","+str(self.guiSettings['SceneColor'][2])
        self.appSettings.setValue('SceneColor', colstr)
        self.appSettings.setValue('BoxLineThickness', self.guiSettings['BoxLineThickness'])
        self.appSettings.setValue('LabelTextSize', self.guiSettings['LabelTextSize'])
        self.appSettings.setValue('LabelSpeciesParam', self.guiSettings['LabelSpeciesParam'])
        self.appSettings.setValue('ShowClassOnLabel', self.guiSettings['ShowClassOnLabel'])
        self.appSettings.setValue('DefaultMetadataSelection', self.guiSettings['DefaultMetadataSelection'])
        self.appSettings.setValue('PlaybackSpeedAdjust', self.guiSettings['PlaybackSpeedAdjust'])
        # stash grid settings
        self.appSettings.setValue('GridSize',self.gridSetup['GridSize'])
        colstr=str(self.gridSetup['GridLineColor'][0])+","+str(self.gridSetup['GridLineColor'][1])+","+str(self.gridSetup['GridLineColor'][2])
        self.appSettings.setValue('GridLineColor', colstr)
        colstr=str(self.gridSetup['CellLineColor'][0])+","+str(self.gridSetup['CellLineColor'][1])+","+str(self.gridSetup['CellLineColor'][2])
        self.appSettings.setValue('CellLineColor', colstr)
        self.appSettings.setValue('RandomizeCell', str(self.gridSetup['RandomizeCell']))
        self.appSettings.setValue('PersistentGrid', str(self.gridSetup['PersistentGrid']))
        self.appSettings.setValue('CellBoundary', str(self.gridSetup['CellBoundary']))
        self.appSettings.setValue('GridLineStyle', self.gridSetup['GridLineStyle'])
        self.appSettings.setValue('GridLineThickness', str(self.gridSetup['GridLineThickness']))

        # write out excel file from db
        if self.appDB:
            self.appDB.dbClose()
        # save and close the deployment, and remove its lockfile
        self.closeDeployment()
        self.releaseVideos()
        event.accept()


class textBoxFilter(QObject):
    '''
    textBoxFilter is a simple Qt Event filter that diverts Left and Right arrow key presses
    and passes them onto a different event handler as specified in "action".
    '''
    def __init__(self, action, parent=None):
        super(textBoxFilter, self).__init__(parent)
        self.action = action

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.KeyPress) and ((event.key()==Qt.Key_Left) or (event.key()==Qt.Key_Right)):
            #  eat the enter key press
            self.action(None, event)
            return True
        else:
            # not an enter key press - pass along
            return QObject.eventFilter(self, obj, event)


if __name__ == "__main__":

    #  paths like ../db and ../calibrations are relative to the application folder
    if not getattr(sys, 'frozen', False):
        os.chdir(os.path.dirname(os.path.realpath(__file__)))

    app = QApplication(sys.argv)
    theme.apply(app)
    form = SEBASTES()
    form.show()
    app.exec()


