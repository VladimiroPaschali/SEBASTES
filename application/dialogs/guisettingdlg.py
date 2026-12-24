
from PySide6.QtCore  import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from dialogs.ui import  ui_GuiSettingDlg

class GuiSettingDlg(QDialog, ui_GuiSettingDlg.Ui_guiSettingDlg):
    def __init__(self, parent=None):
        super(GuiSettingDlg, self).__init__(parent)
        self.setupUi(self)
        self.saveBtn.setDefault(True)
        self.guiSettings=parent.guiSettings
        self.saveBtn.clicked.connect(self.exit)
        self.cancelBtn.clicked.connect(self.cancel)
        self.targetLineColorBtn.clicked.connect(self.getColor)
        self.sceneColorBtn.clicked.connect(self.getColor)
        self.loadSettings()
        
    def loadSettings(self):
        self.measureLineWidthBox.addItems(['1','2' , '3'])
        self.measureLineWidthBox.setCurrentIndex(self.measureLineWidthBox.findText(str(self.guiSettings['MeasureLineWidth']), Qt.MatchExactly))
        self.measureLineTailLengthBox.addItems(['20', '40', '60'])
        self.measureLineTailLengthBox.setCurrentIndex(self.measureLineTailLengthBox.findText(str(self.guiSettings['MeasureLineTailLength']), Qt.MatchExactly))
        self.tLineCol=QColor(self.guiSettings['TargetLineColor'][0], self.guiSettings['TargetLineColor'][1], self.guiSettings['TargetLineColor'][2])
        colstr=str(self.tLineCol.getRgb()[0])+","+str(self.tLineCol.getRgb()[1])+","+str(self.tLineCol.getRgb()[2])
        self.targetColorLabel.setStyleSheet("QLabel { background-color : rgb("+colstr+");}")
        self.sceneCol=QColor(self.guiSettings['SceneColor'][0], self.guiSettings['SceneColor'][1], self.guiSettings['SceneColor'][2])
        colstr=str(self.sceneCol.getRgb()[0])+","+str(self.sceneCol.getRgb()[1])+","+str(self.sceneCol.getRgb()[2])
        self.sceneColorLabel.setStyleSheet("QLabel { background-color : rgb("+colstr+");}")
        self.boxLineThicknessBox.addItems(['1','2' , '3'])
        self.boxLineThicknessBox.setCurrentIndex(self.boxLineThicknessBox.findText(str(self.guiSettings['BoxLineThickness']), Qt.MatchExactly))
        self.labelTextSizeBox.addItems(['8' , '10' , '12' , '14' , '24'])
        self.labelTextSizeBox.setCurrentIndex(self.labelTextSizeBox.findText(str(self.guiSettings['LabelTextSize']), Qt.MatchExactly))
        self.speedAdjLabel.setText(str(self.guiSettings['PlaybackSpeedAdjust']))
        spcLabelSize=int(self.guiSettings['LabelSpeciesParam'])
        if spcLabelSize==0:
            self.showSpcNameCheck.setChecked(False)
            self.spcNameLengthEdit.setText('')
        elif spcLabelSize>0 and spcLabelSize<99:
            self.showSpcNameCheck.setChecked(True)
            self.spcNameLengthEdit.setText(str(spcLabelSize))
        else:# this setting is for full name to be shown
            self.showSpcNameCheck.setChecked(True)
            self.spcNameLengthEdit.setText('')
        if self.guiSettings['DefaultMetadataSelection']=='retain':
            self.metaSelRetainRadio.setChecked(True)
        else:
            self.metaSelClearRadio.setChecked(True)
        if self.guiSettings['ShowClassOnLabel']=='true':
            self.classLabelCheckBox.setChecked(True)
        else:
            self.classLabelCheckBox.setChecked(False)

    def getColor(self):
        if self.sender()==self.targetLineColorBtn:
            color=QColorDialog().getColor(self.tLineCol,  self)
            if not color.isValid():# cancelled
                return
            self.tLineCol=color
            colstr=str(self.tLineCol.getRgb()[0])+","+str(self.tLineCol.getRgb()[1])+","+str(self.tLineCol.getRgb()[2])
            self.targetColorLabel.setStyleSheet("QLabel { background-color : rgb("+colstr+");}")
        else:
            color=QColorDialog().getColor(self.sceneCol,  self)
            if not color.isValid():# cancelled
                return
            self.sceneCol=color
            colstr=str(self.sceneCol.getRgb()[0])+","+str(self.sceneCol.getRgb()[1])+","+str(self.sceneCol.getRgb()[2])
            self.sceneColorLabel.setStyleSheet("QLabel { background-color : rgb("+colstr+");}")
            
    def readSettings(self):
        '''
        readSettings stores the values of the dialog. It returns False, after telling the user why
        and without storing anything, when one of them is wrong.
        '''
        try:
            speed=float(self.speedAdjLabel.text().replace(',', '.'))
        except ValueError:
            speed=0
        if not 0.01<=speed<=100:
            QMessageBox.warning(self, "ERROR", 'The playback scale must be a number from 0.01 to 100.')
            return False
        spcLabelSize=0
        if self.showSpcNameCheck.isChecked():
            try:
                spcLabelSize=int(self.spcNameLengthEdit.text() or 99)
            except ValueError:
                spcLabelSize=-1
            if spcLabelSize<0:
                QMessageBox.warning(self, "ERROR", 'The length of the species name must be a whole number or empty.')
                return False
        for setting, box in (('MeasureLineWidth', self.measureLineWidthBox), ('MeasureLineTailLength', self.measureLineTailLengthBox),
                ('BoxLineThickness', self.boxLineThicknessBox), ('LabelTextSize', self.labelTextSizeBox)):
            if box.currentText():# empty when the stored value is not in the list
                self.guiSettings[setting]=int(box.currentText())
        self.guiSettings['LabelSpeciesParam']=spcLabelSize
        self.guiSettings['SceneColor']=self.sceneCol.getRgb()[0:3]
        self.guiSettings['TargetLineColor']=self.tLineCol.getRgb()[0:3]
        if self.metaSelRetainRadio.isChecked():
            self.guiSettings['DefaultMetadataSelection']='retain'
        else:
            self.guiSettings['DefaultMetadataSelection']='clear'
        if self.classLabelCheckBox.isChecked():
            self.guiSettings['ShowClassOnLabel']='true'
        else:
            self.guiSettings['ShowClassOnLabel']='false'
        self.guiSettings['PlaybackSpeedAdjust']=speed
        return True
                
    @Slot()
    def cancel(self):
        self.reject()
        
    @Slot()
    def exit(self):
        if self.readSettings():
            self.accept()
