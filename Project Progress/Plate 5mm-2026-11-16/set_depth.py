"""Adjust the independent plate's existing depth parameter from 4.75 to 5 mm."""
import adsk.core, adsk.fusion, builtins, json, traceback
from pathlib import Path
OUT=Path(__file__).resolve().parent
HELPER=OUT.parent/'Plate Half Depth-2026-11-16'/'edit_plate.py'
h={'__file__':str(HELPER),'MODE':None}
exec(compile(HELPER.read_text(encoding='utf-8'),str(HELPER),'exec'),h)
design=h['design'];snapshot=h['snapshot'];fileinfo=h['fileinfo'];bb=h['bb'];constraints=h['constraints']
ASM=h['COPY_ASSEMBLY'];PLATE=h['COPY_PLATE'];FOLDER=h['COPY_FOLDER']
def write(name,data):(OUT/name).write_text(json.dumps(data,indent=2),encoding='utf-8')
def sources(s):
    ids={'urn:adsk.wipprod:dm.lineage:24-Xxd0fSIS82u9q2HUZLg','urn:adsk.wipprod:dm.lineage:lU3YmXd1RX2ctD6akf078g'}
    return {f.id:fileinfo(f) for f in s['source_folder'].dataFiles if f.id in ids}
def edit():
    assert not hasattr(builtins,'_plate_5mm')
    app=adsk.core.Application.get()
    docs={doc.dataFile.id:doc for doc in app.documents if doc.dataFile}
    part=docs[PLATE];asm=docs[ASM]
    assert part.dataFile.parentFolder.id==asm.dataFile.parentFolder.id==FOLDER
    assert not part.isModified and not asm.isModified
    assert part.dataFile.versionNumber==2 and asm.dataFile.versionNumber==3
    d=design(part);r=d.rootComponent;p=d.userParameters.itemByName('PlateInsertionDepth')
    assert p and abs(p.value-0.475)<1e-9 and r.bRepBodies.count==1
    sf=[f for f in asm.dataFile.parentProject.rootFolder.dataFolders if f.id=='urn:adsk.wipprod:fs.folder:co.PLEkHomlQ7CE6D8vL4miew'][0]
    s=dict(part=part,assembly=asm,before=snapshot(asm),constraints=constraints(asm),source_folder=sf,
           oldbody=adsk.fusion.TemporaryBRepManager.get().copy(r.bRepBodies.item(0)),
           parameters={x.name:x.expression for x in d.allParameters},feature_count=r.features.count)
    s['sources']=sources(s);assert len(s['sources'])==2
    builtins._plate_5mm=s
    write('before.json',dict(assembly=s['before'],parameters=s['parameters'],original_files=s['sources']))
    part.activate()
    p.expression='5 mm'
    r.features.extrudeFeatures.itemByName('Shorten base insertion to 4.75 mm').name='Base insertion depth 5 mm'
    verify_part()
    assert part.save('Set copied plate insertion depth to 5 mm; all other geometry unchanged.')
    print('COPIED PLATE DEPTH SET TO 5 mm AND SAVED')
def verify_part():
    s=builtins._plate_5mm;part=s['part'];d=design(part);r=d.rootComponent
    assert part.dataFile.id==PLATE and part.dataFile.parentFolder.id==FOLDER and r.bRepBodies.count==1
    body=r.bRepBodies.item(0);tm=adsk.fusion.TemporaryBRepManager.get()
    added=tm.copy(body);removed=tm.copy(s['oldbody'])
    assert tm.booleanOperation(added,tm.copy(s['oldbody']),adsk.fusion.BooleanTypes.DifferenceBooleanType)
    assert tm.booleanOperation(removed,tm.copy(body),adsk.fusion.BooleanTypes.DifferenceBooleanType)
    ps={x.name:x.expression for x in d.allParameters}
    v=dict(file=fileinfo(part.dataFile),depth_mm=74-body.boundingBox.minPoint.z*10,volume_mm3=body.volume*1000,
           added_mm3=added.volume*1000,removed_mm3=removed.volume*1000,added_bbox_mm=bb(added),
           other_parameters_unchanged=all(ps.get(k)==v for k,v in s['parameters'].items() if k!='PlateInsertionDepth'),
           feature_count_unchanged=r.features.count==s['feature_count'],healthy=all(int(f.healthState)==0 for f in r.features),solid=body.isSolid,
           originals_unchanged=sources(s)==s['sources'])
    v['verified']=(abs(v['depth_mm']-5)<1e-6 and abs(v['volume_mm3']-107510.835299539)<0.01 and abs(v['added_mm3']-534.375)<0.01
       and v['removed_mm3']<0.001 and abs(v['added_bbox_mm']['min'][2]-69)<1e-6 and abs(v['added_bbox_mm']['max'][2]-69.25)<1e-6
       and all(v[k] for k in ['other_parameters_unchanged','feature_count_unchanged','healthy','solid','originals_unchanged']))
    write('plate_verification.json',v);assert v['verified'],v
def update():
    s=builtins._plate_5mm;asm=s['assembly'];part=s['part']
    assert asm.dataFile.id==ASM and not part.isModified
    latest=[f for f in part.dataFile.parentFolder.dataFiles if f.id==PLATE][0].latestVersion
    assert latest.versionNumber==3 and latest.isComplete,'Wait for copied plate cloud processing.'
    asm.activate()
    ref=[r for r in asm.documentReferences if r.dataFile.id==PLATE][0]
    if ref.version!=3:ref.version=3
    verify_assembly()
    assert asm.save('Update only copied plate insertion depth to 5 mm.')
    print('ASSEMBLY UPDATED AND SAVED; ALL OTHER PARTS VERIFIED UNCHANGED')
def verify_assembly():
    s=builtins._plate_5mm;asm=s['assembly'];before=s['before'];after=snapshot(asm);errors=[]
    assert asm.dataFile.id==ASM and asm.dataFile.parentFolder.id==FOLDER
    assert len(before['occurrences'])==len(after['occurrences'])==13
    for a,b in zip(before['occurrences'],after['occurrences']):
        if a['name']!=b['name'] or a['reference']['id']!=b['reference']['id']:errors.append([a['name'],'identity'])
        if max(abs(x-y) for x,y in zip(a['transform'],b['transform']))>1e-6:errors.append([a['name'],'position'])
        if a['reference']['id']==PLATE:
            if b['reference']['version']!=3 or abs(b['bodies'][0]['volume_mm3']-107510.835299539)>0.01 or abs(b['bodies'][0]['min_mm'][2]-69)>0.001:errors.append(['plate','updated geometry'])
        else:
            if a!=b:errors.append([a['name'],'other component changed'])
    cs=constraints(asm)
    v=dict(assembly=fileinfo(asm.dataFile),errors=errors,other_occurrences=12,constraints_unchanged=cs==s['constraints'],
      constraints_healthy=all(c['health']==0 and not c['suppressed'] for c in cs),originals_unchanged=sources(s)==s['sources'],
      timeline_unchanged=before['timeline_count']==after['timeline_count'],all_references_in_copy_folder=all(x['folder_id']==FOLDER for x in after['references']))
    v['verified']=not errors and all(v[k] for k in ['constraints_unchanged','constraints_healthy','originals_unchanged','timeline_unchanged','all_references_in_copy_folder'])
    write('assembly_verification.json',v);assert v['verified'],v
def reopen():
    s=builtins._plate_5mm;asm=s['assembly'];part=s['part'];app=adsk.core.Application.get()
    assert asm.dataFile.id==ASM and part.dataFile.id==PLATE and not asm.isModified and not part.isModified
    files=list(asm.dataFile.parentFolder.dataFiles)
    af=[f for f in files if f.id==ASM][0].latestVersion;pf=[f for f in files if f.id==PLATE][0].latestVersion
    assert af.versionNumber==4 and pf.versionNumber==3 and af.isComplete and pf.isComplete
    assert part.close(False);assert asm.close(False)
    s['assembly']=app.documents.open(af,True);s['part']=app.documents.open(pf,True)
    verify_part();verify_assembly()
    write('reopened.json',dict(assembly=fileinfo(af),plate=fileinfo(pf),verified=True))
    print('5 mm PLATE AND ASSEMBLY REOPENED AND VERIFIED')
try:
    if MODE=='edit':edit()
    elif MODE=='update':update()
    elif MODE=='reopen':reopen()
except Exception:
    write('last_error.json',dict(mode=MODE,error=traceback.format_exc()))
    print(traceback.format_exc())
