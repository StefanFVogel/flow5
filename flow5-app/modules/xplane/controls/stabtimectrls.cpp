/****************************************************************************

    flow5 application
    Copyright (C) 2025 André Deperrois 
    
    This file is part of flow5.

    flow5 is free software: you can redistribute it and/or modify it
    under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License,
    or (at your option) any later version.

    flow5 is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty
    of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
    See the GNU General Public License for more details.

    You should have received a copy of the GNU General Public License
    along with flow5.
    If not, see <https://www.gnu.org/licenses/>.


*****************************************************************************/


#define _MATH_DEFINES_DEFINED


#include "stabtimectrls.h"

#include <QApplication>
#include <QGridLayout>
#include <QGroupBox>
#include <QButtonGroup>
#include <QHBoxLayout>
#include <QVBoxLayout>
#include <QHeaderView>
#include <QTimer>


#include <api/constants.h>
#include <api/geom_global.h>
#include <api/planeopp.h>
#include <api/planepolar.h>
#include <api/planexfl.h>
#include <api/stabtimeresponse.h>
#include <api/units.h>
#include <api/flow5-io.h>

#include <core/displayoptions.h>
#include <core/xflcore.h>

#include <core/xflcore.h>
#include <interfaces/graphs/controls/graphoptions.h>
#include <interfaces/graphs/graph/curve.h>
#include <interfaces/widgets/customdlg/newnamedlg.h>
#include <interfaces/widgets/customwts/actionitemmodel.h>
#include <interfaces/widgets/customwts/cptableview.h>
#include <interfaces/widgets/customwts/floatedit.h>
#include <interfaces/widgets/customwts/xfldelegate.h>
#include <interfaces/widgets/line/linebtn.h>
#include <interfaces/widgets/line/linemenu.h>
#include <modules/xplane/glview/gl3dxplaneview.h>
#include <modules/xplane/xplane.h>


XPlane *StabTimeCtrls::s_pXPlane=nullptr;


StabTimeCtrls::StabTimeCtrls(QWidget *pParent) : QFrame(pParent)
{
    setWindowTitle(tr("Stability time controls"));

    m_InputGraph.setName("StabTime graph");
    m_InputGraph.setCurveModel(new CurveModel);
    m_InputGraph.setXVariableList({"s"});
    m_InputGraph.setYVariableList({"amp."});

    m_ResponseType = MODALRESPONSE;

    m_iCurrentMode = 0;
    m_TimeInput[0] = m_TimeInput[1] = m_TimeInput[2] = m_TimeInput[3] = 0.0;
    m_TotalTime = 1;//s
    m_Deltat    = 0.001;//s

    m_pRenameAct = new QAction(tr("Rename"), this);
    m_pDeleteAct = new QAction(tr("Delete"), this);

    makeTable();
    setupLayout();

    m_prbLongitudinal->setChecked(true);

    connectSignals();


}


StabTimeCtrls::~StabTimeCtrls()
{
    m_InputGraph.deleteCurveModel();
    if(m_pCurveModel) delete m_pCurveModel;
}


void StabTimeCtrls::connectSignals()
{
    connect(m_prbLongitudinal, SIGNAL(clicked(bool)), SLOT(onStabilityDirection()));
    connect(m_prbLateral,      SIGNAL(clicked(bool)), SLOT(onStabilityDirection()));

    for(int imode=0; imode<4; imode++)
        connect(m_prbTimeMode[imode], SIGNAL(clicked()), SLOT(onModeSelection()));

    connect(m_pfeDeltat,    SIGNAL(floatChanged(float)), SLOT(onReadData()));

    connect(m_prbInitCondResponse, SIGNAL(clicked()), SLOT(onResponseType()));
    connect(m_prbForcedResponse,   SIGNAL(clicked()), SLOT(onResponseType()));
    connect(m_prbModalResponse,    SIGNAL(clicked()), SLOT(onResponseType()));

    connect(m_ppbAddCurve,   SIGNAL(clicked()),      SLOT(onAddCurve()));

    connect(m_pRenameAct, SIGNAL(triggered(bool)), SLOT(onRenameCurve()));
    connect(m_pDeleteAct, SIGNAL(triggered(bool)), SLOT(onDeleteCurve()));

    connect(m_pcpCurveTable, SIGNAL(clicked(QModelIndex)), SLOT(onCurveTableClicked(QModelIndex)));
    connect(m_pCurveModel, SIGNAL(dataChanged(QModelIndex,QModelIndex,QVector<int>)), SLOT(onDataChanged(QModelIndex,QModelIndex)));
}


void StabTimeCtrls::showEvent(QShowEvent *pEvent)
{
    QFrame::showEvent(pEvent);

    GraphOptions::resetGraphSettings(*m_pSplGraphWt->graph());
    QFont fnt(DisplayOptions::tableFont());
    fnt.setPointSize(DisplayOptions::tableFont().pointSize());
    m_pcpCurveTable->setFont(fnt);
    m_pcpCurveTable->horizontalHeader()->setFont(fnt);
    m_pcpCurveTable->verticalHeader()->setFont(fnt);


    onResizeColumns();
    setControls();
}


void StabTimeCtrls::resizeEvent(QResizeEvent *pEvent)
{
    QFrame::resizeEvent(pEvent);
    onResizeColumns();
}


void StabTimeCtrls::onResizeColumns()
{
    double w = double(m_pcpCurveTable->width())/100.0;
    m_pcpCurveTable->setColumnWidth(0, int(35.0*w));
    m_pcpCurveTable->setColumnWidth(1, int(35.0*w));
    update();
}


void StabTimeCtrls::keyPressEvent(QKeyEvent *pEvent)
{
    switch (pEvent->key())
    {
        case Qt::Key_Return:
        case Qt::Key_Enter:
        {
            if(!m_ppbAddCurve->hasFocus()) m_ppbAddCurve->setFocus();
            else onPlotStabilityGraph();

            break;
        }
        default:
        {
            s_pXPlane->keyPressEvent(pEvent);
        }
    }
}


void StabTimeCtrls::onStabilityDirection()
{
    fillCurveList();

    setMode();
    setControls();

    bool bLongitudinal = isStabLongitudinal();
    s_pXPlane->updateStabilityDirection(bLongitudinal);
}


void StabTimeCtrls::onDataChanged(QModelIndex topleft,QModelIndex )
{
    // using the standard model, so retrieve the data
    // only case to process: col 0, the name has been edited
    // the line style is edited from this class using a LineMenu

    if(!topleft.isValid()) return;

    int row = topleft.row();
    if(topleft.column()==0)
    {
        QString curvename = m_pCurveModel->index(row, topleft.column(), QModelIndex()).data().toString();
        for(int ig=0; ig<s_pXPlane->m_TimeGraph.size(); ig++)
        {
            Curve *pCurve= s_pXPlane->m_TimeGraph.at(ig)->curve(row);
            if(pCurve)
            {
                pCurve->setName(curvename);
            }
        }
        s_pXPlane->makeLegend();
        s_pXPlane->updateView();
    }
}


void StabTimeCtrls::onCurveTableClicked(QModelIndex index)
{
    if(!index.isValid()) return

    m_pcpCurveTable->selectRow(index.row());
    for(int i=0; i<s_pXPlane->m_TimeGraph.size(); i++)
    {
        s_pXPlane->m_TimeGraph.at(i)->clearSelection();
        Curve *pCurve = s_pXPlane->m_TimeGraph.at(i)->curve(index.row());
        s_pXPlane-> m_TimeGraph[i]->selectCurve(pCurve);
    }

    switch(index.column())
    {
        case 1:
        {
            int row = index.row();

            Curve *pCurrentCurve = s_pXPlane->m_TimeGraph[0]->curve(row);
            if(!pCurrentCurve) return;

            LineMenu *lineMenu = new LineMenu(nullptr);
            lineMenu->initMenu(pCurrentCurve->theStyle());
            lineMenu->exec(QCursor::pos());

            // update the model
            QStandardItem *pItem = m_pCurveModel->itemFromIndex(index);
            if(pItem) pItem->setData(QVariant::fromValue(lineMenu->theStyle()), Qt::DisplayRole);

            // update the curve style
            for(int ig=0; ig<s_pXPlane->m_TimeGraph.size(); ig++)
            {
                Curve *pCurrentCurve = s_pXPlane->m_TimeGraph[ig]->curve(row);
                pCurrentCurve->setTheStyle(lineMenu->theStyle());
            }
            s_pXPlane->makeLegend();
            s_pXPlane->updateView();
            break;
        }
        case 2:
        {
            QRect itemrect = m_pcpCurveTable->visualRect(index);
            QPoint menupos = m_pcpCurveTable->mapToGlobal(itemrect.topLeft());
            QMenu *pCurveTableRowMenu = new QMenu(tr("Section"),this);
            pCurveTableRowMenu->addAction(m_pRenameAct);
            pCurveTableRowMenu->addAction(m_pDeleteAct);
            pCurveTableRowMenu->exec(menupos, m_pRenameAct);

            break;
        }
        default:
        {
            break;
        }
    }
}


void StabTimeCtrls::onPlotStabilityGraph()
{
    s_pXPlane->createStabilityCurves();
    s_pXPlane->updateView();
}


void StabTimeCtrls::onModeSelection()
{
    if(s_pXPlane->isStabTimeView())
    {
        for(int imode=0; imode<4; imode++)
        {
            if(m_prbTimeMode[imode]->isChecked())
            {
                m_iCurrentMode = imode;
                break;
            }
        }
    }
    if(!isStabLongitudinal())m_iCurrentMode +=4;

    setMode(m_iCurrentMode);
}


void StabTimeCtrls::onReadData()
{
    m_Deltat = m_pfeDeltat->value();
}



void StabTimeCtrls::onResponseType()
{
    enumStabTimeResponse type = INITIALCONDITIONS;

    if     (m_prbInitCondResponse->isChecked())    type=INITIALCONDITIONS;
    else if(m_prbForcedResponse->isChecked())      type=FORCEDRESPONSE;
    else if(m_prbModalResponse->isChecked())       type=MODALRESPONSE;

    if(type==m_ResponseType) return;

    m_ResponseType=type;
    setControls();
    s_pXPlane->updateView();
}


void StabTimeCtrls::setMode(int iMode)
{
    if(iMode>=0)
    {
        m_iCurrentMode = iMode%4;
        if(!isStabLongitudinal()) m_iCurrentMode += 4;
    }
    else if(m_iCurrentMode<0) m_iCurrentMode=0;
}


void StabTimeCtrls::makeTable()
{
    m_pcpCurveTable = new CPTableView(this);
    m_pcpCurveTable->setShowGrid(false);
    m_pcpCurveTable->setEditable(true);

    m_pCurveModel = new ActionItemModel(this);
    m_pCurveModel->setRowCount(0);//nothing to start with
    m_pCurveModel->setColumnCount(3);
    m_pCurveModel->setActionColumn(2);
    m_pCurveModel->setHeaderData(0, Qt::Horizontal, "Name");
    m_pCurveModel->setHeaderData(1, Qt::Horizontal, "Style");
    m_pCurveModel->setHeaderData(2, Qt::Horizontal, "Actions");
    m_pcpCurveTable->setModel(m_pCurveModel);

    QHeaderView *pHorizontalHeader = m_pcpCurveTable->horizontalHeader();
    pHorizontalHeader->setStretchLastSection(true);

    XflDelegate *pEditActionDelegate = new XflDelegate(this);
    pEditActionDelegate->setActionColumn(2);
    pEditActionDelegate->setDigits({-1,-1,-1});

    QVector<XflDelegate::enumItemType> ItemType = {XflDelegate::STRING, XflDelegate::LINE, XflDelegate::ACTION};
    pEditActionDelegate->setItemTypes(ItemType);

    m_pcpCurveTable->setItemDelegate(pEditActionDelegate);
}


void StabTimeCtrls::setupLayout()
{

    QGroupBox *pgbDirection = new QGroupBox(tr("Direction"));
    {
        QHBoxLayout *pDirLayout = new QHBoxLayout;
        {
            QButtonGroup *pGroup = new QButtonGroup(this);
            {
                m_prbLongitudinal = new QRadioButton(tr("Longitudinal"));
                m_prbLateral = new QRadioButton(tr("Lateral"));
                pGroup->addButton(m_prbLongitudinal);
                pGroup->addButton(m_prbLateral);
            }

            pDirLayout->addStretch();
            pDirLayout->addWidget(m_prbLongitudinal);
            pDirLayout->addWidget(m_prbLateral);
            pDirLayout->addStretch();
        }
        pgbDirection->setLayout(pDirLayout);
    }

    QGroupBox *pgbCurveType = new QGroupBox(tr("Response type"));
    {
        QHBoxLayout *pResponseTypeLayout = new QHBoxLayout;
        {
            m_prbModalResponse = new QRadioButton(tr("Modal"));
            m_prbModalResponse->setToolTip(tr("<p>Display the time response on a specific mode with normalized amplitude and random initial phase</p>"));
            m_prbInitCondResponse = new QRadioButton(tr("Initial conditions"));
            m_prbInitCondResponse->setToolTip(tr("<p>Display the time response for specified initial conditions</p>"));
            m_prbForcedResponse = new QRadioButton(tr("Forced"));
            m_prbForcedResponse->setToolTip(tr("<p>Display the time response for a given control actuation in the form "
                                            "of a user-specified function of time</p>"));
            pResponseTypeLayout->addStretch();
            pResponseTypeLayout->addWidget(m_prbModalResponse);
            pResponseTypeLayout->addWidget(m_prbInitCondResponse);
            pResponseTypeLayout->addWidget(m_prbForcedResponse);
            pResponseTypeLayout->addStretch();
        }
        pgbCurveType->setLayout(pResponseTypeLayout);
    }

    m_pswInitialConditions = new QStackedWidget;
    {
        QGroupBox *pgbInitCondResponse = new QGroupBox(tr("Initial conditions response"));
        {
            QGridLayout *pVarParamsLayout = new QGridLayout;
            {
                m_plabStab1 = new QLabel("u0__");
                m_plabStab2 = new QLabel("w0__");
                m_plabStab3 = new QLabel("q0__");
                m_plabUnit1 = new QLabel("m/s");
                m_plabUnit2 = new QLabel("m/s");
                m_plabUnit3 = new QLabel("rad/s");
                m_plabStab1->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
                m_plabStab2->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
                m_plabStab3->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
                m_plabUnit1->setAlignment(Qt::AlignLeft | Qt::AlignVCenter);
                m_plabUnit2->setAlignment(Qt::AlignLeft | Qt::AlignVCenter);
                m_plabUnit3->setAlignment(Qt::AlignLeft | Qt::AlignVCenter);
                m_pfeStabVar1 = new FloatEdit;
                m_pfeStabVar2 = new FloatEdit;
                m_pfeStabVar3 = new FloatEdit;
                pVarParamsLayout->addWidget(m_plabStab1,   1,1);
                pVarParamsLayout->addWidget(m_plabStab2,   2,1);
                pVarParamsLayout->addWidget(m_plabStab3,   3,1);
                pVarParamsLayout->addWidget(m_pfeStabVar1, 1,2);
                pVarParamsLayout->addWidget(m_pfeStabVar2, 2,2);
                pVarParamsLayout->addWidget(m_pfeStabVar3, 3,2);
                pVarParamsLayout->addWidget(m_plabUnit1,   1,3);
                pVarParamsLayout->addWidget(m_plabUnit2,   2,3);
                pVarParamsLayout->addWidget(m_plabUnit3,   3,3);
                pVarParamsLayout->setRowStretch(4,1);
                pVarParamsLayout->setColumnStretch(4,1);
            }
            pgbInitCondResponse->setLayout(pVarParamsLayout);
        }

        QGroupBox *pgbForcedResponse = new QGroupBox(tr("Forced response"));
        {
            QVBoxLayout *pForcedResponseLayout = new QVBoxLayout;
            {
                m_pcbAVLControls = new QComboBox(this);
                QLabel *pForcedText = new QLabel(tr("Control function"));

                m_pSplGraphWt = new SplinedGraphWt;
                {
                    m_pSplGraphWt->setGraph(&m_InputGraph);
                    m_pSplGraphWt->setEndPointConstrain(true);
                    m_pSplGraphWt->setSizePolicy(QSizePolicy::MinimumExpanding, QSizePolicy::MinimumExpanding);
                    GraphOptions::resetGraphSettings(m_InputGraph);
                }

                pForcedResponseLayout->addWidget(m_pcbAVLControls);
                pForcedResponseLayout->addWidget(pForcedText);
                pForcedResponseLayout->addWidget(m_pSplGraphWt);
            }
            pgbForcedResponse->setLayout(pForcedResponseLayout);
        }

        QGroupBox *pgbModalTime = new QGroupBox(tr("Modal response"));
        {
            pgbModalTime->setSizePolicy(QSizePolicy::Maximum, QSizePolicy::Maximum);
            QVBoxLayout *pModalTimeLayout = new QVBoxLayout;
            {
                for(int imode=0; imode<4; imode++)
                {
                    m_prbTimeMode[imode] = new QRadioButton(tr("Mode %1").arg(imode+1));
                    pModalTimeLayout->addWidget(m_prbTimeMode[imode]);
                }
                pModalTimeLayout->addStretch(1);
            }
            pgbModalTime->setLayout(pModalTimeLayout);
        }

        m_pswInitialConditions->addWidget(pgbModalTime);
        m_pswInitialConditions->addWidget(pgbInitCondResponse);
        m_pswInitialConditions->addWidget(pgbForcedResponse);
    }


    QGridLayout *pDtLayout  = new QGridLayout;
    {
        QLabel *pDtLabel        = new QLabel(tr("dt="));
        QLabel *pTotalTimeLabel = new QLabel(tr("Total Time ="));
        QLabel *pTimeLab1       = new QLabel(tr("s"));
        QLabel *pTimeLab2       = new QLabel(tr("s"));
        m_pfeTotalTime = new FloatEdit(5.0f);
        m_pfeTotalTime->setToolTip(tr("<p>Define the total time range for the graphs</p>"));
        m_pfeDeltat    = new FloatEdit(.01f);
        m_pfeDeltat->setToolTip(tr("<p>Define the time step for the resolution of the differential equations</p>"));
        pDtLayout->addWidget(pDtLabel,         1,1, Qt::AlignRight);
        pDtLayout->addWidget(m_pfeDeltat,      1,2);
        pDtLayout->addWidget(pTimeLab1,        1,3);
        pDtLayout->addWidget(pTotalTimeLabel,  2,1, Qt::AlignRight);
        pDtLayout->addWidget(m_pfeTotalTime,   2,2);
        pDtLayout->addWidget(pTimeLab2,        2,3);
    }

    QGroupBox *pgbCurveSettings = new QGroupBox(tr("Curve settings"));
    {
        QVBoxLayout *pTimeLayout = new QVBoxLayout;
        {
            m_ppbAddCurve  = new QPushButton(tr("Add"));
            m_ppbAddCurve->setSizePolicy(QSizePolicy::Minimum, QSizePolicy::Maximum);
            m_ppbAddCurve->setToolTip(tr("<p>Add a new curve to the graphs, using the current user-specified input</p>"));

            pTimeLayout->addLayout(pDtLayout);
            pTimeLayout->addWidget(m_ppbAddCurve);
            pTimeLayout->addWidget(m_pcpCurveTable);
        }
        pgbCurveSettings->setLayout(pTimeLayout);
    }

    QVBoxLayout *pTimeParamsLayout = new QVBoxLayout;
    {
        //    TimeParamsLayout->addLayout(InitialConditionsLayout);
        pTimeParamsLayout->addWidget(pgbDirection);
        pTimeParamsLayout->addWidget(pgbCurveType);
        pTimeParamsLayout->addWidget(m_pswInitialConditions);
        pTimeParamsLayout->addWidget(pgbCurveSettings);
    }

    setLayout(pTimeParamsLayout);
}


void StabTimeCtrls::fillAVLcontrols(PlanePolar const*pWPolar)
{
    m_pcbAVLControls->clear();
    if(pWPolar)
    {
        for(int ic=0; ic<pWPolar->nAVLCtrls(); ic++)
        {
            m_pcbAVLControls->addItem(QString::fromStdString(pWPolar->AVLCtrl(ic).name()));
        }
    }
}


void StabTimeCtrls::setControls()
{
    QString str, strong;
    str = Units::speedUnitQLabel();

    m_pswInitialConditions->setCurrentIndex(m_ResponseType);

    m_prbInitCondResponse->setChecked(m_ResponseType==INITIALCONDITIONS);
    m_prbForcedResponse->setChecked(  m_ResponseType==FORCEDRESPONSE);
    m_prbModalResponse->setChecked(   m_ResponseType==MODALRESPONSE);

    setMode(m_iCurrentMode);

    strong = DEGch + "/s";
    if(isStabLongitudinal())
    {
        m_plabStab1->setText("<p>u<sub>0</sub>=</p>");
        m_plabStab2->setText("<p>w<sub>0</sub>=</p>");
        m_plabStab3->setText("<p>q<sub>0</sub>=</p>");
        m_plabUnit1->setText(str);
        m_plabUnit2->setText(str);
        m_plabUnit3->setText(strong);
    }
    else
    {
        m_plabStab1->setText("<p>v<sub>0</sub>=</p>");
        m_plabStab2->setText("<p>p<sub>0</sub>=</p>");
        m_plabStab3->setText("<p>r<sub>0</sub>=</p>");
        m_plabUnit1->setText(str);
        m_plabUnit2->setText(strong);
        m_plabUnit3->setText(strong);
    }

    m_pfeStabVar1->setValue(m_TimeInput[0]);
    m_pfeStabVar2->setValue(m_TimeInput[1]);
    m_pfeStabVar3->setValue(m_TimeInput[2]);
    m_pfeTotalTime->setValue(m_TotalTime);
    m_pfeDeltat->setValue(m_Deltat);

    bool bEnableTimeCtrl = s_pXPlane->m_pCurPOpp && s_pXPlane->m_pCurPOpp->isType7() && s_pXPlane->isStabTimeView();
    m_ppbAddCurve->setEnabled(bEnableTimeCtrl);
    m_pcpCurveTable->setEnabled(m_pCurveModel->rowCount());

    for(int imode=0; imode<4; imode++)
    {
        m_prbTimeMode[imode]->setChecked(m_iCurrentMode%4==imode);
        m_prbTimeMode[imode]->setEnabled(bEnableTimeCtrl);
    }

    m_pfeStabVar1->setEnabled(bEnableTimeCtrl);
    m_pfeStabVar2->setEnabled(bEnableTimeCtrl);
    m_pfeStabVar3->setEnabled(bEnableTimeCtrl);
    m_pfeDeltat->setEnabled(bEnableTimeCtrl);
    m_pfeTotalTime->setEnabled(bEnableTimeCtrl);

    m_pcbAVLControls->setEnabled(bEnableTimeCtrl && m_prbForcedResponse->isChecked());
    m_pSplGraphWt->initialize();
}


QString StabTimeCtrls::selectedCurveName()
{
    QModelIndex index = m_pcpCurveTable->currentIndex();
    if(!index.isValid()) return QString();

    QModelIndex sib = index.sibling(index.row(), 0);
    if(sib.isValid()) return m_pCurveModel->data(sib).toString();
    else              return QString();
}


Curve *StabTimeCtrls::selectedCurve()
{
    // cannot proceed by index because the sorting order of the graph's CurveModel
    // may not match the order of the table's model

    QModelIndex index = m_pcpCurveTable->currentIndex();
    if(!index.isValid()) return nullptr;

    QModelIndex sib = index.sibling(index.row(), 0);
    if(!sib.isValid()) return nullptr;

    QString strange = m_pCurveModel->data(sib).toString();
    return s_pXPlane->m_TimeGraph.at(0)->curve(strange);
}


void StabTimeCtrls::selectCurve(Curve const *pCurve)
{
    if(!pCurve) return;

    for(int ir=0; ir<m_pCurveModel->rowCount(); ir++)
    {
        QModelIndex index = m_pCurveModel->index(ir, 0);
        QStandardItem *pItem = m_pCurveModel->itemFromIndex(index);
        if(pItem && pItem->text().compare(pCurve->name())==0)
        {
            m_pcpCurveTable->setCurrentIndex(index);
        }
    }
}

void StabTimeCtrls::onRenameCurve()
{
    Curve *pSelCurve = selectedCurve();
    if(!pSelCurve) return;

    QString NewName = "Test Name";
    NewNameDlg dlg(pSelCurve->name(), this);

    if(dlg.exec() != QDialog::Accepted) return;
    NewName = dlg.newName();

    for (int i=0; i<s_pXPlane->m_TimeGraph.at(0)->curveCount(); i++)
    {
        Curve *pCurve = s_pXPlane->m_TimeGraph.at(0)->curve(i);
        if(pCurve && (pCurve == pSelCurve))
        {
            for(int ig=0; ig<s_pXPlane->m_TimeGraph.size(); ig++)
            {
                pCurve = s_pXPlane->m_TimeGraph.at(ig)->curve(i);
                pCurve->setName(NewName);
            }

            fillCurveList();
            s_pXPlane->makeLegend();
            s_pXPlane->updateView();
            return;
        }
    }
}


void StabTimeCtrls::onSelChangeCurve(int )
{
}


void StabTimeCtrls::addCurve()
{
    QString strong;
    bool bLongitudinal = isStabLongitudinal();

    double val1 = m_pfeStabVar1->value();
    double val2 = m_pfeStabVar2->value();
    double val3 = m_pfeStabVar3->value();
    switch(m_ResponseType)
    {
        case INITIALCONDITIONS:
        {
            if(bLongitudinal) strong = tr("u0=%1 w0=%2 q0=%3").arg(val1, 5, 'f', 2).arg(val2, 5, 'f', 2).arg(val3, 5, 'f', 2);
            else              strong = tr("v0=%1 p0=%2 r0=%3").arg(val1, 5, 'f', 2).arg(val2, 5, 'f', 2).arg(val3, 5, 'f', 2);
            break;
        }
        case FORCEDRESPONSE:
        {
            strong = tr("Forced response");
            break;
        }
        case MODALRESPONSE:
        {
            strong = tr("Mode %1").arg(m_iCurrentMode+1);
            break;
        }
    }

    // check if the name exists
    for(int row=0; row<m_pCurveModel->rowCount(); row++)
    {
        QStandardItem *pItem = m_pCurveModel->item(row);
        if(pItem && pItem->text().compare(strong, Qt::CaseInsensitive)==0)
        {
            strong += " (2)";
        }
    }

    Curve *pCurve=nullptr;
    fl5Color clr = xfl::randomfl5Color(!DisplayOptions::isLightTheme());
    for(int ig=0; ig<s_pXPlane->m_TimeGraph.size(); ig++)
    {
        pCurve = s_pXPlane->m_TimeGraph.at(ig)->addCurve();
        pCurve->setColor(clr);
        pCurve->setDefaultLineWidth(Curve::defaultLineWidth());
        pCurve->setName(strong);
    }

    if(pCurve)
    {
        appendRow(pCurve);
    }
//    m_pCurveModel->sort(0, Qt::AscendingOrder);

    int row=0;
    if(pCurve)
    {
        for(row=0; row<m_pCurveModel->rowCount(); row++)
        {
            QStandardItem *pItem = m_pCurveModel->item(row);
            if(pItem && pItem->text().compare(pCurve->name())==0) break;
        }
    }

    if(row<m_pCurveModel->rowCount())
    {
        m_pcpCurveTable->selectRow(row);
    }

    m_pcpCurveTable->setEnabled(   s_pXPlane->m_pCurPOpp && m_pCurveModel->rowCount());
}


void StabTimeCtrls::appendRow(Curve const *pCurve)
{
    int rowcount = m_pCurveModel->rowCount();
    rowcount++;
    m_pCurveModel->setRowCount(rowcount);

    m_pCurveModel->blockSignals(true);

    QModelIndex Xindex = m_pCurveModel->index(rowcount-1, 0, QModelIndex());
    m_pCurveModel->setData(Xindex, pCurve->name());

    QModelIndex lineindex = m_pCurveModel->index(rowcount-1, 1, QModelIndex());
    QStandardItem *pItem = m_pCurveModel->itemFromIndex(lineindex);
    if(pItem) pItem->setData(QVariant::fromValue(pCurve->theStyle()), Qt::DisplayRole);

    QModelIndex actionindex = m_pCurveModel->index(rowcount-1, 2, QModelIndex());
    m_pCurveModel->setData(actionindex, QString("..."));

    m_pCurveModel->blockSignals(false);
    m_pcpCurveTable->resizeRowsToContents();
}


void StabTimeCtrls::onAddCurve()
{
    addCurve();

    onPlotStabilityGraph();
    s_pXPlane->makeLegend();
}


void StabTimeCtrls::onDeleteCurve()
{
    Curve *pSelCurve = selectedCurve();
    if(!pSelCurve) return;
    QString curvename = pSelCurve->name();
    for(int ig=0; ig<s_pXPlane->m_TimeGraph.size(); ig++) s_pXPlane->m_TimeGraph[ig]->deleteCurve(curvename);

    int row=0;
    for(row=0; row<m_pCurveModel->rowCount(); row++)
    {
        QStandardItem *pItem = m_pCurveModel->item(row);
        if(pItem->text().compare(curvename)==0)
        {
            m_pCurveModel->removeRow(row);
            break;
        }
    }

    m_pcpCurveTable->setEnabled(    m_pCurveModel->rowCount());

    QModelIndex index = m_pcpCurveTable->currentIndex();
    if(index.isValid())
    {
        int newrow = index.row();
        QStandardItem *pItem = m_pCurveModel->item(newrow);
        if(pItem) curvename = pItem->text();
        else      curvename.clear();
    }

    s_pXPlane->makeLegend();
    s_pXPlane->updateView();
}


void StabTimeCtrls::fillCurveList()
{
     m_pCurveModel->setRowCount(0);
    for(int i=0; i<s_pXPlane->m_TimeGraph.at(0)->curveCount(); i++)
    {
        appendRow(s_pXPlane->m_TimeGraph.at(0)->curve(i));
    }
}


stability::ControlHistory StabTimeCtrls::controlHistory() const
{
    BSpline const &spline = m_pSplGraphWt->spline();
    stability::ControlHistory ctrl;
    ctrl.m_Time.resize(spline.outputSize());
    ctrl.m_Value.resize(spline.outputSize());
    for(int io=0; io<spline.outputSize(); io++)
    {
        ctrl.m_Time[io]  = spline.outputPt(io).x;
        ctrl.m_Value[io] = spline.outputPt(io).y;
    }
    return ctrl;
}


void StabTimeCtrls::fillTimeCurve(PlaneOpp const*pPOpp, Curve **pCurve)
{
    if(m_ResponseType==FORCEDRESPONSE)
        fillCurvesForcedResponse(pPOpp, pCurve);
    else
        fillCurvesPerturbation(pPOpp, pCurve);
}


void StabTimeCtrls::fillCurvesForcedResponse(PlaneOpp const*pPOpp, Curve **pCurve)
{
    // The forced response is calculated in flow5-lib, see stability::forcedResponse().
    // The forced input is interpolated in the control history defined in the input graph.

    if(pPOpp->m_BLong.size()==0) return;

    bool bLongitudinal = isStabLongitudinal();

    if(!pPOpp || !pPOpp->isType7()) return;//nothing to plot

    int iAVLCtrl = m_pcbAVLControls->currentIndex();
    if(iAVLCtrl<0||iAVLCtrl>=m_pcbAVLControls->count()) return;

    m_Deltat    = deltaT();
    m_TotalTime = totalTime();

    double  dt = m_TotalTime/1000.;
    if(dt<m_Deltat) dt = m_Deltat;

    int TotalPoints  = std::min(1000, int(m_TotalTime/dt));
    int PlotInterval = std::max(1,    int(TotalPoints/200));

    stability::TimeResponse response;
    if(!stability::forcedResponse(*pPOpp, bLongitudinal, iAVLCtrl, controlHistory(), dt, TotalPoints, response)) return;

    // point 0 is the initial steady state, point i+1 the state after the time step i
    pCurve[0]->appendPoint(0.0, response.m_State[0][0]);
    pCurve[1]->appendPoint(0.0, response.m_State[0][1]);
    pCurve[2]->appendPoint(0.0, response.m_State[0][2]);
    pCurve[3]->appendPoint(0.0, response.m_State[0][3]);

    for(int i=0; i<response.size()-1; i++)
    {
        if(i%PlotInterval==0)
        {
            double t = response.m_Time[i+1];
            std::array<double, 4> const &y = response.m_State[i+1];
            if(bLongitudinal)
            {
                pCurve[0]->appendPoint(t, y[0]*Units::mstoUnit());
                pCurve[1]->appendPoint(t, y[1]*Units::mstoUnit());
                pCurve[2]->appendPoint(t, y[2]*180.0/PI);//deg/s
                pCurve[3]->appendPoint(t, y[3]*180.0/PI);//deg
            }
            else
            {
                pCurve[0]->appendPoint(t, y[0]*Units::mstoUnit());
                pCurve[1]->appendPoint(t, y[1]*180.0/PI);//deg/s
                pCurve[2]->appendPoint(t, y[2]*180.0/PI);//deg/s
                pCurve[3]->appendPoint(t, y[3]*180.0/PI);//deg
            }
        }
    }
}


void StabTimeCtrls::fillCurvesPerturbation(PlaneOpp const*pPOpp, Curve **pCurve)
{
    // The time response is calculated analytically in flow5-lib based on the eigenvalues
    // and eigenvectors, see stability::initialConditionResponse() and stability::modalResponse().
    if(!pPOpp || !pPOpp->isType7()) return;

    bool bLongitudinal = isStabLongitudinal();

    m_Deltat    = deltaT();
    m_TotalTime = totalTime();
    double dt = m_TotalTime/1000.;
    if(dt<m_Deltat) dt = m_Deltat;

    int TotalPoints = std::min(1000, int(m_TotalTime/dt));
    //read the initial state condition
    m_TimeInput[0] = m_pfeStabVar1->value();
    m_TimeInput[1] = m_pfeStabVar2->value();
    m_TimeInput[2] = m_pfeStabVar3->value();
    m_TimeInput[3] = 0.0;//we start with an initial 0.0 value for pitch or bank angles

    stability::TimeResponse response;
    if(m_ResponseType==INITIALCONDITIONS)
    {
        //start with the user input initial conditions
        std::array<double, 4> const y0{m_TimeInput[0], m_TimeInput[1], m_TimeInput[2], m_TimeInput[3]};
        if(!stability::initialConditionResponse(*pPOpp, bLongitudinal, y0, dt, TotalPoints, response)) return;
    }
    else if(m_ResponseType==MODALRESPONSE)
    {
        //start with the initial conditions which will excite only the requested mode
        if(!stability::modalResponse(*pPOpp, m_iCurrentMode, dt, TotalPoints, response)) return;
    }
    else return;

    for(int i=0; i<response.size(); i++)
    {
        double t = response.m_Time[i];
        std::array<double, 4> const &y = response.m_State[i];
        pCurve[0]->appendPoint(t, y[0]);
        if(bLongitudinal) pCurve[1]->appendPoint(t, y[1]);
        else                           pCurve[1]->appendPoint(t, y[1]*180.0/PI);
        pCurve[2]->appendPoint(t, y[2]*180.0/PI);
        pCurve[3]->appendPoint(t, y[3]*180.0/PI);
    }
}


void StabTimeCtrls::loadSettings(QSettings &settings)
{
    settings.beginGroup("StabTimeControls");
    {
        QString strong;
        int functionsize = settings.value("timefunctsize", 5).toInt();
        std::vector<Node2d> pts(functionsize);
        for(int i=0; i<functionsize; i++)
        {
            strong = QString("ForcedTime%1").arg(i);
            pts[i].x =settings.value(strong, double(i)).toDouble();
        }
        for(int i=0; i<functionsize; i++)
        {
            strong = QString("ForcedAmplitude%1").arg(i);
            pts[i].y =settings.value(strong, double(i)).toDouble();
        }
        m_pSplGraphWt->spline().setCtrlPoints(pts);

        m_TotalTime         = settings.value("TotalTime",1.0).toDouble();
        m_Deltat            = settings.value("Delta_t",0.001).toDouble();

        m_TimeInput[0]      = settings.value("TimeIn0",0.0).toDouble();
        m_TimeInput[1]      = settings.value("TimeIn1",0.0).toDouble();
        m_TimeInput[2]      = settings.value("TimeIn2",0.0).toDouble();
        m_TimeInput[3]      = settings.value("TimeIn3",0.0).toDouble();

    }
    settings.endGroup();
}


void StabTimeCtrls::saveSettings(QSettings &settings)
{
    settings.beginGroup("StabTimeControls");
    {
        QString strong;
        BSpline const &bSpline = m_pSplGraphWt->spline();
        settings.setValue("timefunctsize", bSpline.ctrlPointCount());

        for(int i=0; i<int(bSpline.ctrlPointCount()); i++)
        {
            strong = QString("ForcedTime%1").arg(i);
            settings.setValue(strong, bSpline.controlPoint(i).x);
        }
        for(int i=0; i<int(bSpline.ctrlPointCount()); i++)
        {
            strong = QString("ForcedAmplitude%1").arg(i);
            settings.setValue(strong, bSpline.controlPoint(i).y);
        }
        settings.setValue("TotalTime", m_TotalTime);
        settings.setValue("Delta_t", m_Deltat);

        settings.setValue("TimeIn0", m_TimeInput[0]);
        settings.setValue("TimeIn1", m_TimeInput[1]);
        settings.setValue("TimeIn2", m_TimeInput[2]);
        settings.setValue("TimeIn3", m_TimeInput[3]);
    }
    settings.endGroup();
}
