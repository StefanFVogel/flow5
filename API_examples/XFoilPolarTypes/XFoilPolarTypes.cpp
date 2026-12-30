/****************************************************************************

    XFoilPolarTypes: 2D analyses of all foil polar types (issue #5)

    Runs XFoil for type 1, 2, 3, 4 and 6 polars of one flapped foil, with
    an alpha sequence, a CL sequence, a Reynolds sequence (type 4) and a
    flap angle sequence (type 6), and prints the results of all polars as
    one table. The table is the reference of python/tests/test_foil_polars.py.

*****************************************************************************/

#include <format>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

#include <api.h>
#include <foil.h>
#include <objects2d.h>
#include <objects2d_globals.h>
#include <polar.h>
#include <xfoiltask.h>


struct PolarCase
{
    std::string name;
    xfl::enumPolarType type;
    double spec;        // Re for types 1, 2, 3 and 6, alpha for type 4
    double alpha;       // type 6 only
    double flapangle;   // types 1 to 4
    bool bAlpha;        // false: CL sequence, types 1 to 3 only
    std::vector<AnalysisRange> ranges;
};


int main()
{
    std::cout << "flow5 XFoil polar types" << std::endl << std::endl;

    Foil *pFoil = new Foil;
    Objects2d::makeNacaFoil(pFoil, 2410, 200);
    pFoil->setName("NACA 2410 flap");
    pFoil->setTEFlapData(true, 0.75, 0.5, 0.0);
    Objects2d::insertThisFoil(pFoil);

    std::vector<PolarCase> const cases = {
        {"T1 flap",  xfl::T1POLAR, 2.0e5, 0.0,  5.0, true,  {{true, 0.0, 6.0, 2.0}}},
        {"T1 CL",    xfl::T1POLAR, 2.0e5, 0.0,  0.0, false, {{true, 0.3, 0.9, 0.2}}},
        {"T2",       xfl::T2POLAR, 1.0e5, 0.0,  0.0, true,  {{true, 2.0, 8.0, 2.0}}},
        {"T3",       xfl::T3POLAR, 1.0e5, 0.0,  0.0, true,  {{true, 2.0, 8.0, 2.0}}},
        {"T4",       xfl::T4POLAR, 3.0,   0.0, -2.0, true,  {{true, 1.0e5, 4.0e5, 1.0e5}}},
        {"T6",       xfl::T6POLAR, 2.0e5, 2.0,  0.0, true,  {{true, -4.0, 4.0, 2.0}}},
    };

    std::cout << "polar,alpha,Re,ctrl,CL,CD,Cm,Chinge" << std::endl;
    for(PolarCase const &pc : cases)
    {
        Polar *pPolar = Objects2d::createPolar(pFoil, pc.type, pc.spec, 0.0, 9.0, 1.0, 1.0);
        pPolar->setName(pc.name);
        if(pc.type==xfl::T6POLAR) pPolar->setAoaSpec(pc.alpha);
        pPolar->setTEFlapAngle(pc.flapangle);
        Objects2d::insertPolar(pPolar);

        // the XFoil work arrays are too large for the stack
        std::unique_ptr<XFoilTask> pTask = std::make_unique<XFoilTask>();
        pTask->initialize(*pFoil, pPolar, false);
        pTask->setAoAAnalysis(pc.bAlpha);
        for(AnalysisRange const &range : pc.ranges) pTask->appendRange(range);
        pTask->run();

        for(int i=0; i<pPolar->dataSize(); i++)
        {
            std::cout << std::format("{:s},{:.9g},{:.9g},{:.9g},{:.9g},{:.9g},{:.9g},{:.9g}",
                                     pc.name, pPolar->m_Alpha.at(i), pPolar->m_Re.at(i), pPolar->m_Control.at(i),
                                     pPolar->m_Cl.at(i), pPolar->m_Cd.at(i), pPolar->m_Cm.at(i), pPolar->m_HMom.at(i))
                      << std::endl;
        }
    }
    std::cout << std::endl;

    globals::deleteObjects();

    std::cout << "done" << std::endl;
    return 0;
}
