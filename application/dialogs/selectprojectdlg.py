
from PySide6.QtCore  import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from PySide6 import QtSql
from dialogs.ui import  ui_SelectProjectDlg
from dbConnection import execute


def projectDict(db, name):
    '''The row of PROJECTS of a project, active or not; empty when there is none.'''
    query=execute(db, "SELECT PROJECT, DATABASE_PATH, SPECIES_COLLECTION, METADATA_GROUP FROM PROJECTS WHERE PROJECT=?", [name])
    if not query.next():
        return {}
    return {'project':query.value(0), 'database_path':query.value(1),
        'species_collection':query.value(2), 'metadata_group':query.value(3)}


class SelectProjectDlg(QDialog, ui_SelectProjectDlg.Ui_selectProjectDlg):
    def __init__(self, parent):
        super(SelectProjectDlg, self).__init__(parent)
        self.setupUi(self)
        self.appDB=parent.appDB
        self.okBtn.clicked.connect(self.exit)
        self.cancelBtn.clicked.connect(self.cancel)
        self.createNewProjBtn.clicked.connect(self.createProject)
        self.selectedProject=None
        self.selectedProjectDict={}
        
        self.projModel = QtSql.QSqlQueryModel()
        self.projectView.setModel(self.projModel)
        self.projectView.show()

        self.projSelModel=QItemSelectionModel(self.projModel, self.projectView)
        self.projectView.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.projectView.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.projectView.setSelectionModel(self.projSelModel)
        
        self.projSelModel.selectionChanged.connect(self.selectionAction)
        self.projectView.doubleClicked.connect(self.exit)
        self.okBtn.setDefault(True)
        self.createNewProjBtn.setAutoDefault(False)
        
        self.refreshList()
        self.projectView.setFocus()
        
    def refreshList(self):
        self.projModel.setQuery("SELECT * FROM PROJECTS WHERE ACTIVE='Yes'", self.appDB.db)
        self.choose(None)
        self.projectView.reset()
        self.projectView.resizeColumnsToContents()
        self.projectView.scrollToBottom()
        
    def selectionAction(self):
        rows=self.projSelModel.selectedRows()
        self.choose(self.projModel.data(rows[0], Qt.DisplayRole) if rows else None)

    def choose(self, name):
        # read from the database: a project that is not active is not in the list
        self.selectedProject=name
        self.selectedProjectDict=projectDict(self.appDB.db, name)
        
    def createProject(self):
        from dialogs import newprojectdlg
        dlg=newprojectdlg.NewProjectDlg(self)
        if dlg.exec_():
            self.refreshList()
            # select the new one
            name=dlg.projNameEdit.text().strip()
            for i in range(self.projModel.rowCount()):
                if self.projModel.data(self.projModel.index(i, 0), Qt.DisplayRole)==name:
                    self.projectView.selectRow(i)
                    break
            self.choose(name)

    @Slot()
    def cancel(self):
        self.reject()
        
    @Slot()
    def exit(self):
        if not self.selectedProject:
            QMessageBox.warning(self, "ERROR", 'Nothing was selected!')
            return
        self.accept()
