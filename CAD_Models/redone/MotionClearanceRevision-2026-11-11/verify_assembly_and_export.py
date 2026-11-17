"""Validate the revised geometry in the actual assembly and export print files."""
import adsk.core
import adsk.fusion
from pathlib import Path
import json
import math
import traceback

OUT=Path(__file__).resolve().parent


def design(doc):
    return adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))


def cloud_status(doc):
    return {"version":doc.dataFile.versionNumber,"modified":doc.isModified,
            "complete":doc.dataFile.isComplete}


def fused_print_stl(app,assembly_doc,bar):
    bodies=list(bar.component.bRepBodies)
    assert len(bodies)==2 and all(b.isSolid for b in bodies)
    manager=adsk.fusion.TemporaryBRepManager.get()
    combined=manager.copy(bodies[0])
    assert manager.booleanOperation(combined,manager.copy(bodies[1]),
                                    adsk.fusion.BooleanTypes.UnionBooleanType)
    assert combined.isSolid and abs(combined.volume-sum(b.volume for b in bodies))<0.0001
    scratch=app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
    try:
        temporary=design(scratch)
        temporary.designType=adsk.fusion.DesignTypes.DirectDesignType
        print_body=temporary.rootComponent.bRepBodies.add(combined)
        print_body.name="Redone Bar and belt clamp - print union"
        path=OUT/"Redone_Bar_Rectangular_Rail_Openings_Print.stl"
        opts=temporary.exportManager.createSTLExportOptions(print_body,str(path))
        opts.isBinaryFormat=True
        opts.sendToPrintUtility=False
        opts.unitType=adsk.fusion.DistanceUnits.MillimeterDistanceUnits
        opts.meshRefinement=adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
        assert temporary.exportManager.execute(opts)
        return {"stl":str(path),"solid_volume_mm3":print_body.volume*1000}
    finally:
        scratch.close(False)
        assembly_doc.activate()


def main():
    app=adsk.core.Application.get()
    assembly_doc=app.activeDocument
    expected=json.loads((OUT/"source_revision_report.json").read_text(encoding="utf-8"))
    assert assembly_doc.name=="Assembled Robot Redone"
    assert assembly_doc.dataFile.id==expected["assembly_id"]
    original=json.loads((OUT/"live_assembly_inspection.json").read_text(encoding="utf-8"))
    original_poses={o["name"]:o["transform_cm"] for o in original["occurrences"]}
    asm=design(assembly_doc)
    root=asm.rootComponent
    sources={}
    for key,name in [("top_plate","Top Plate Redone:1"),("redone_bar","Redone Bar:1")]:
        occ=next(o for o in root.occurrences if o.name==name)
        ref=occ.documentReference
        assert ref.dataFile.id==expected[key]["document_id"]
        if ref.isOutOfDate:
            assert ref.getLatestVersion()
        sources[key]=cloud_status(ref.referencedDocument)
        sources[key]["assembly_reference_version"]=ref.version
    by_name={o.name:o for o in root.occurrences}
    top,bar=by_name["Top Plate Redone:1"],by_name["Redone Bar:1"]
    rails=[by_name["Guide Rail:1"],by_name["Guide Rail:2"]]
    assert abs(top.component.bRepBodies.item(0).volume*1000-expected["top_plate"]["after_volume_mm3"])<0.1
    bar_main=next(b for b in bar.bRepBodies if b.name=="Y bar (motor)")
    assert abs(bar_main.volume*1000-expected["redone_bar"]["after_main_volume_mm3"])<0.1
    for occ in [top,bar]+rails:
        assert max(abs(a-b) for a,b in zip(occ.transform2.asArray(),original_poses[occ.name]))<1e-5,occ.name
    selected=adsk.core.ObjectCollection.create()
    selected.add(bar_main)
    for rail in rails:
        selected.add(rail.bRepBodies.item(0))
    settings=asm.createInterferenceInput(selected)
    settings.areCoincidentFacesIncluded=False
    clashes=asm.analyzeInterference(settings)
    assert clashes.count==0,"Bar and rail interference at current assembly position: %s"%clashes.count
    # The new skirts are all below the original bottom plane. The moving bar
    # and clamp remain above that plane for any pure translation along the rails.
    top_origin=adsk.core.Point3D.create(0,0,0)
    top_origin.transformBy(top.transform2)
    vertical_gap=(min(b.boundingBox.minPoint.z for b in bar.bRepBodies)-top_origin.z)*10
    assert vertical_gap>1.39,vertical_gap
    # Convert the assembled rail axes into the bar's coordinates.
    inverse=bar.transform2.copy()
    assert inverse.invert()
    measured=[]
    for rail in rails:
        p=adsk.core.Point3D.create(0,10,0)
        p.transformBy(rail.transform2)
        p.transformBy(inverse)
        measured.append([p.x*10,p.z*10])
    measured.sort()
    min_clearance=min(0.25-abs(coord-target) for actual,desired in zip(measured,[(7.5,6),(189.5,6)])
                     for coord,target in zip(actual,desired))
    assert min_clearance>0.2499
    report={"assembly":assembly_doc.name,"sources":sources,
       "active_references_use_revised_geometry":True,"source_occurrence_poses_preserved":True,
       "rail_axes_in_bar_mm":measured,"minimum_nominal_rail_clearance_mm":min_clearance,
       "current_bar_rail_interference_count":clashes.count,
       "moving_bar_clearance_above_new_socket_skirts_mm":vertical_gap,
       "physical_tested":False}
    report["bar_print_export"]=fused_print_stl(app,assembly_doc,bar)
    step=OUT/"Assembled_Robot_Redone_Motion_Clearance.step"
    assert asm.exportManager.execute(asm.exportManager.createSTEPExportOptions(str(step)))
    report["assembly_step"]=str(step)
    report["assembly_cloud_status"]=cloud_status(assembly_doc)
    if all(s["complete"] and s["version"]>1 and not s["modified"] for s in sources.values()):
        if assembly_doc.isModified:
            assert assembly_doc.save("Update top plate slider reliefs and matched rectangular rail openings")
        report["assembly_cloud_status"]=cloud_status(assembly_doc)
    (OUT/"assembly_revision_validation.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("ASSEMBLY CHECK COMPLETE: revised parts live, zero bar/rail interferences, fused print STL and STEP saved.")


try:
    main()
except Exception:
    print(traceback.format_exc())
