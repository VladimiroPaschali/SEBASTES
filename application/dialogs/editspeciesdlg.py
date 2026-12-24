
from PySide6.QtCore  import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from dialogs.ui import  ui_EditSpeciesDlg
from datetime import datetime,  timezone
from dbConnection import execute


class EditSpeciesDlg(QDialog, ui_EditSpeciesDlg.Ui_editSpeciesDlg):
    goToTargetEvent = Signal(int, int,  int)
    
    def __init__(self, parent=None):
        super(EditSpeciesDlg, self).__init__(parent)
        self.setupUi(self)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.dataDB=parent.dataDB
        self.deployment=parent.deployment
        self.fullSpeciesList=parent.speciesList
        self.timestamp_format=parent.timestamp_format
        self.annotator=parent.annotator
        self.speciesList=[]
        speciesList=[]
        self.zoomLevelChange=0
        self.zoomLevel=0
        query=execute(self.dataDB.db, "SELECT species_group FROM targets WHERE deployment_id=? GROUP BY species_group ORDER BY species_group", [self.deployment])
        while query.next():
            speciesList.append(query.value(0))
        self.currentFrame=None
        self.currentTarget=None
        self.fish=None# (frame, target) that Change acts on
        self.targetList=[]
        self.listRange=None
        
        # populate lists
        self.toSpeciesBox.addItems(self.fullSpeciesList)
        self.fromSpeciesBox.addItems(speciesList)
        self.toSpeciesBox.setCurrentIndex(-1)
        self.fromSpeciesBox.setCurrentIndex(-1)
        self.fromSpeciesBox.currentIndexChanged.connect(self.getSpeciesTargets)
        #populate frame range boxes
        query=execute(self.dataDB.db, "SELECT min(frame_number), max(frame_number) FROM targets WHERE deployment_id=?", [self.deployment])
        query.next()
        for edit, column in ((self.startFrameEdit, 0), (self.endFrameEdit, 1)):
            edit.setText('' if query.isNull(column) else str(query.value(column)))
            edit.editingFinished.connect(self.changeRange)
        self.nextBtn.clicked.connect(self.goToNextFish)
        self.changeBtn.clicked.connect(self.changeSpecies)
        self.changeAllBtn.clicked.connect(self.changeAll)
        self.spinBox.valueChanged.connect(self.changeZoom)
        self.doneBtn.clicked.connect(self.close)
        
        
    def goToNextFish(self):
        if self.fromSpeciesBox.currentIndex()<0:
            return
        if len(self.targetList)>0:
            frame, target=self.targetList.pop(0)
            # navigate to this fish
            # check to see if frame changes!!!
            if self.currentFrame!=frame:
                self.zoomLevel=0
            self.currentFrame=frame
            self.currentTarget=target
            self.fish=(frame, target)
            self.zoomLevelChange=self.spinBox.value()-self.zoomLevel
            self.goToTargetEvent.emit(int(frame),  int(target), self.zoomLevelChange)
            self.zoomLevel=self.spinBox.value()
            self.targetCountLabel.setText(str(len(self.targetList)))
        else:
            self.fish=None
            self.targetCountLabel.setText('0')
            QMessageBox.warning(self, "ERROR", "No more of this species is found in the data.")

    def frameRange(self):
        try:
            return int(self.startFrameEdit.text()), int(self.endFrameEdit.text())
        except ValueError:
            return None

    def loadTargets(self):
        self.targetList=[]
        self.fish=None
        self.listRange=self.frameRange()
        if self.listRange:
            query=execute(self.dataDB.db, "SELECT frame_number, target_number FROM targets WHERE deployment_id=? AND species_group=? "
                "AND frame_number BETWEEN ? AND ? ORDER BY frame_number, target_number",
                [self.deployment, self.fromSpeciesBox.currentText(), *self.listRange])
            while query.next():
                self.targetList.append((query.value(0), query.value(1)))
        self.targetCountLabel.setText(str(len(self.targetList)))

    def changeRange(self):
        # no navigation or message here: it would swallow the click that took the focus away
        if self.fromSpeciesBox.currentIndex()>=0 and self.frameRange()!=self.listRange:
            self.loadTargets()

    def getSpeciesTargets(self):
        self.loadTargets()
        if self.listRange:
            self.goToNextFish()
        else:
            QMessageBox.warning(self, "ERROR", "Start and End must be frame numbers.")

    def changeSpecies(self):
        if self.fish:
            if self.toSpeciesBox.currentIndex()>=0:
                dt=datetime.now(timezone.utc)
                execute(self.dataDB.db, "UPDATE targets SET species_group=?, time_stamp=?, annotator=? WHERE deployment_id=? AND frame_number=? AND target_number=?",
                    [self.toSpeciesBox.currentText(), dt.strftime(self.timestamp_format), self.annotator, self.deployment, *self.fish])
                self.goToNextFish()
            else:
                QMessageBox.warning(self, "ERROR", 'Select a "Change to" species.')

    def changeAll(self):
        frames=self.frameRange()
        if self.toSpeciesBox.currentIndex()<0 or self.fromSpeciesBox.currentIndex()<0:
            QMessageBox.warning(self, "ERROR", 'Select Speceis Options first!')
        elif not frames:
            QMessageBox.warning(self, "ERROR", "Start and End must be frame numbers.")
        else:
            reply=QMessageBox.warning(self, "WARNING", "Are you sure you want to change all "+self.fromSpeciesBox.currentText()+" to "+self.toSpeciesBox.currentText()+
                " from frame %d to frame %d?" % frames,  QMessageBox.Yes, QMessageBox.No)
            if reply==QMessageBox.No:
                return
            dt=datetime.now(timezone.utc)
            execute(self.dataDB.db, "UPDATE targets SET species_group=?, time_stamp=?, annotator=? WHERE deployment_id=? AND species_group=? AND frame_number BETWEEN ? AND ?",
                [self.toSpeciesBox.currentText(), dt.strftime(self.timestamp_format), self.annotator, self.deployment, self.fromSpeciesBox.currentText(), *frames])
            self.getSpeciesTargets()

    def changeZoom(self):
        if self.currentTarget is None:
            return
        self.zoomLevelChange=self.spinBox.value()-self.zoomLevel
        self.goToTargetEvent.emit(int(self.currentFrame),  int(self.currentTarget), self.zoomLevelChange)
        self.zoomLevel=self.spinBox.value()

    def closeEvent(self,  event):
        event.accept()


