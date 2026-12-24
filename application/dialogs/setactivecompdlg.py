
from PySide6.QtCore  import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from PySide6 import QtSql
from dialogs.ui import  ui_AssignActivesDlg
from dbConnection import execute

class SetActiveCompDlg(QDialog, ui_AssignActivesDlg.Ui_assignActivesDlg):
    
    def __init__(self,  thing,  parent=None):
        super(SetActiveCompDlg, self).__init__(parent)
        self.setupUi(self)
        self.okBtn.setDefault(True)
        self.db=parent.db# its the profile db
        self.thing=thing

            
        self.inactiveModel = QtSql.QSqlQueryModel()
        self.inactiveView.setModel(self.inactiveModel)
        self.inactiveView.show()
        
        self.activeModel = QtSql.QSqlQueryModel()
        self.activeView.setModel(self.activeModel)
        self.activeView.show()

        self.inactiveSelModel=QItemSelectionModel(self.inactiveModel, self.inactiveView)
        self.inactiveView.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.inactiveView.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.inactiveView.setSelectionModel(self.inactiveSelModel)
        
        self.activeSelModel=QItemSelectionModel(self.activeModel, self.activeView)
        self.activeView.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.activeView.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.activeView.setSelectionModel(self.activeSelModel)
        

        
        self.addBtn.clicked.connect(self.activate)
        self.remBtn.clicked.connect(self.deactivate)
        self.okBtn.clicked.connect(self.close)
        
        self.refreshViews()
        
    def refreshViews(self):
        if self.thing=='project':
            self.inactiveModel.setQuery("SELECT * FROM projects WHERE active='No'", self.db)
            self.inactiveView.reset()
            self.activeModel.setQuery("SELECT * FROM projects WHERE active='Yes'", self.db)
            self.activeView.reset()
        elif self.thing=='profile':
            self.inactiveModel.setQuery("SELECT * FROM profiles WHERE active='No'", self.db)
            self.inactiveView.reset()
            self.activeModel.setQuery("SELECT * FROM profiles WHERE active='Yes'", self.db)
            self.activeView.reset()
        elif self.thing=='species':
            query = QtSql.QSqlQuery(self.db)
            ok = query.exec_("SELECT active from species_collections")
            if not ok:
                query = QtSql.QSqlQuery(self.db)
                query.exec_("ALTER TABLE SPECIES_COLLECTIONS ADD active TEXT")
                QtSql.QSqlQuery("UPDATE SPECIES_COLLECTIONS SET active='Yes'",self.db)

            self.inactiveModel.setQuery("SELECT * FROM SPECIES_COLLECTIONS WHERE active='No'", self.db)
            self.inactiveView.reset()
            self.activeModel.setQuery("SELECT * FROM SPECIES_COLLECTIONS WHERE active='Yes'", self.db)
            self.activeView.reset()
        elif self.thing=='metadata':
            query = QtSql.QSqlQuery(self.db)
            ok = query.exec_("SELECT active FROM METADATA_GROUPS")
            if not ok:
                query = QtSql.QSqlQuery(self.db)
                query.exec_("ALTER TABLE METADATA_GROUPS ADD active TEXT")
                QtSql.QSqlQuery("UPDATE METADATA_GROUPS SET active='Yes'",self.db)

            self.inactiveModel.setQuery("SELECT * FROM METADATA_GROUPS WHERE active='No'", self.db)
            self.inactiveView.reset()
            self.activeModel.setQuery("SELECT * FROM METADATA_GROUPS WHERE active='Yes'", self.db)
            self.activeView.reset()

        
    def activate(self):
        self.setActive(self.inactiveView, 'Yes')

    def deactivate(self):
        self.setActive(self.activeView, 'No')

    def setActive(self, view, active):
        index=view.currentIndex()
        if not index.isValid():
            return
        obj=index.sibling(index.row(), 0).data()
        table, column={'project': ('PROJECTS', 'project'), 'profile': ('PROFILES', 'profile'),
            'species': ('SPECIES_COLLECTIONS', 'species_collection'), 'metadata': ('METADATA_GROUPS', 'metadata_group')}[self.thing]
        execute(self.db, "UPDATE "+table+" SET active=? WHERE "+column+"=?", [active, obj])
        self.refreshViews()

    def closeEvent(self,  event):
        event.accept()


