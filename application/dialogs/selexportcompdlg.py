

from PySide6.QtCore  import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from dialogs.ui import  ui_ExportProfileDlg
from dialogs import makeseldlg
from datetime import datetime
import csv,  os,  re,  traceback
from dbConnection import execute

# type written in the file: (name, table, columns, table of its rows, their columns)
FILE_TYPES={
    'PROFILE': ('profile', 'PROFILES', ['PROFILE', 'ACTIVE', 'DESCRIPTION'],
        'PROFILE_SETTINGS', ['PROFILE', 'SETTING', 'VALUE']),
    'SPECIES_COLLECTION': ('species composition', 'SPECIES_COLLECTIONS', ['SPECIES_COLLECTION', 'ACTIVE', 'DESCRIPTION'],
        'SPECIES_SETUP', ['SPECIES_COLLECTION', 'SPECIES_GROUP', 'DESCRIPTION', 'BUTTON_COLOR', 'SORT_ORDER']),
    'METADATA_GROUP': ('metadata group', 'METADATA_GROUPS', ['METADATA_GROUP', 'ACTIVE', 'DESCRIPTION'],
        'FRAME_METADATA_SETUP', ['METADATA_GROUP', 'METADATA_TAG', 'METADATA_TYPE', 'DESCRIPTION', 'METADATA_GUI_ELEMENT', 'SORT_ORDER'])}

class SelExportCompDlg(QDialog, ui_ExportProfileDlg.Ui_exportProfileDlg):
    
    def __init__(self, parent=None):
        super(SelExportCompDlg, self).__init__(parent)
        self.setupUi(self)
        self.okBtn.setDefault(True)
        self.appDB=parent.appDB
        self.selProfilesBtn.clicked.connect(self.callUpDlg)
        self.selSpcCollectionsBtn.clicked.connect(self.callUpDlg)
        self.selMetaGroupsBtn.clicked.connect(self.callUpDlg)
        self.okBtn.clicked.connect(self.close)
        self.importRadio.clicked.connect(self.importStuff)
        self.exportRadio.clicked.connect(self.enableButtons)
        
        self.selProfilesBtn.setEnabled(False)
        self.selSpcCollectionsBtn.setEnabled(False)
        self.selMetaGroupsBtn.setEnabled(False)
        
        self.appSettings = QSettings('afsc.noaa.gov', 'selexportcomdlg')
        self.__exportDir = self.appSettings.value('exportdir', QDir.home().path())
   
   
    def enableButtons(self):
        self.selProfilesBtn.setEnabled(True)
        self.selSpcCollectionsBtn.setEnabled(True)
        self.selMetaGroupsBtn.setEnabled(True)
        
    def callUpDlg(self):
        
        if self.sender()==self.selProfilesBtn:
            dlg=makeseldlg.MakeSelDlg(self,'profile', 'imp_exp')
            if dlg.exec_():
                self.readWriteAction('profile', dlg.value)
        elif self.sender()==self.selSpcCollectionsBtn:
            dlg=makeseldlg.MakeSelDlg(self,'species','imp_exp')
            if dlg.exec_():
                self.readWriteAction('species', dlg.value)
        else:
            dlg=makeseldlg.MakeSelDlg(self,'metadata','imp_exp')
            if dlg.exec_():
                self.readWriteAction('metadata', dlg.value)
                
    def readWriteAction(self, mode, name):

        start_time_string = datetime.now().strftime("D%Y%m%d-T%H%M%S")
        #choose directory for file
        dir_path=QFileDialog.getExistingDirectory(self,"Choose Directory",self.__exportDir)
        if dir_path=='':
            return
        self.__exportDir=dir_path
        filename=mode+"_"+re.sub(r'[<>:"/\\|?*]', '_', name)+"_"+start_time_string+".csv"
        File=open(dir_path+os.sep+filename, mode='w', newline='', encoding='utf-8-sig')
        stream = csv.writer(File, dialect='excel',delimiter=',',lineterminator='\r\n')
        db=self.appDB.db
        if mode=='profile':
            stream.writerow(['PROFILE', 'ACTIVE', 'DESCRIPTION'])
            query=execute(db, "SELECT description FROM PROFILES WHERE PROFILE=?", [name])
            query.next()
            desc=query.value(0)
            stream.writerow([name, 'Yes', desc])
            stream.writerow([''])
            stream.writerow(['PROFILE', 'SETTING', 'VALUE'])
            query=execute(db, "SELECT setting, value FROM PROFILE_SETTINGS WHERE PROFILE=?", [name])
            while query.next():
                stream.writerow([name]+[query.value(i) for i in range(2)])
        elif mode=='species':
            stream.writerow(['SPECIES_COLLECTION', 'ACTIVE', 'DESCRIPTION'])
            query=execute(db, "SELECT description FROM SPECIES_COLLECTIONS WHERE SPECIES_COLLECTION=?", [name])
            query.next()
            desc=query.value(0)
            stream.writerow([name, 'Yes', desc])
            stream.writerow([''])
            stream.writerow(['SPECIES_COLLECTION', 'SPECIES_GROUP', 'DESCRIPTION', 'BUTTON_COLOR', 'SORT_ORDER'])
            query=execute(db, "SELECT species_group,description,button_color,sort_order FROM SPECIES_SETUP WHERE SPECIES_COLLECTION=?", [name])
            while query.next():
                stream.writerow([name]+[query.value(i) for i in range(4)])
        elif mode=='metadata':
            stream.writerow(['METADATA_GROUP', 'ACTIVE', 'DESCRIPTION'])
            query=execute(db, "SELECT description FROM METADATA_GROUPS WHERE METADATA_GROUP=?", [name])
            query.next()
            desc=query.value(0)
            stream.writerow([name, 'Yes', desc])
            stream.writerow([''])
            stream.writerow(['METADATA_GROUP', 'METADATA_TAG', 'METADATA_TYPE', 'DESCRIPTION', 'METADATA_GUI_ELEMENT','SORT_ORDER'])
            query=execute(db, "SELECT metadata_tag,metadata_type,description,metadata_gui_element,sort_order FROM FRAME_METADATA_SETUP WHERE METADATA_GROUP=?", [name])
            while query.next():
                stream.writerow([name]+[query.value(i) for i in range(5)])
        else:
            print('bbbbad mode')
        File.close()
        QMessageBox.information(self, 'INFO',  mode+" export was successful!" )
            
    def importStuff(self):
        #choose file
        file_path=QFileDialog.getOpenFileName(self,"Choose file",self.__exportDir, "CSV files (*.csv)")[0]
        if file_path=='':
            return
        self.__exportDir=os.path.dirname(file_path)
        mode='the file'
        try:
            try:
                rows=self.readRows(file_path, 'utf-8-sig')
            except UnicodeDecodeError:# exported by an older version
                rows=self.readRows(file_path, 'cp1252')
            if len(rows)<3 or rows[0][0] not in FILE_TYPES:
                QMessageBox.warning(self, "ERROR", "This is not an exported profile, species collection or metadata group.")
                return
            key=rows[0][0]
            mode, table, columns, rowTable, rowColumns=FILE_TYPES[key]
            name=rows[1][0]
            db=self.appDB.db
            if execute(db, "SELECT 1 FROM "+table+" WHERE "+key+"=?", [name]).next():
                reply=QMessageBox.warning(self, "WARNING", "This "+mode+" already exists, Do you want to overwrite it?",  QMessageBox.Yes, QMessageBox.No)
                if reply==QMessageBox.No:
                    return
            self.appDB.startTransaction()
            try:
                execute(db, "DELETE FROM "+rowTable+" WHERE "+key+"=?", [name])
                execute(db, "DELETE FROM "+table+" WHERE "+key+"=?", [name])
                self.insertRow(table, columns, rows[1])
                for row in rows[3:]:# rows[2] names the columns of these
                    self.insertRow(rowTable, rowColumns, row)
                self.appDB.commit()
            except:
                self.appDB.rollback()
                raise
            QMessageBox.information(self, 'INFO',  "Successfully imported "+mode+" "+name+"!" )
        except Exception:
            QMessageBox.warning(self,"ERROR","Couldn't insert "+mode+" because"+traceback.format_exc())

    def readRows(self, path, encoding):
        with open(path, newline='', encoding=encoding) as File:
            return [row for row in csv.reader(File) if any(row)]

    def insertRow(self, table, columns, row):
        values=(row+['']*len(columns))[:len(columns)]
        values=[None if column=='SORT_ORDER' and value=='' else value for column, value in zip(columns, values)]
        execute(self.appDB.db, "INSERT INTO "+table+" ("+",".join(columns)+") VALUES ("+",".join("?"*len(columns))+")", values)

    def closeEvent(self,  event):
        self.appSettings.setValue('exportdir', self.__exportDir)
        event.accept()


