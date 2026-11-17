"""Reduce only the copied plate insertion depth; identity guards protect the source."""
import adsk.core, adsk.fusion, builtins, json, traceback
from pathlib import Path

OUT=Path(__file__).resolve().parent
COPY_ASSEMBLY='urn:adsk.wipprod:dm.lineage:8x7h0e3pSD-xEBMJdair7g'
COPY_PLATE='urn:adsk.wipprod:dm.lineage:TDTi4rh_QNirGPZ_e-Lm0g'
COPY_FOLDER='urn:adsk.wipprod:fs.folder:co.na5XXoODR_KKhngt_9Q0yw'
HELPER=OUT.parent/'Independent Copy-2026-11-16'/'copy_and_verify.py'
ns={'__file__':str(HELPER),'MODE':None}
exec(compile(HELPER.read_text(encoding='utf-8'),str(HELPER),'exec'),ns)
snapshot=ns['snapshot'];fileinfo=ns['fileinfo']
def write(name,data):(OUT/name).write_text(json.dumps(data,indent=2),encoding='utf-8')
def design(doc):return adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
def bb(obj):
    return {key:[v*10 for v in (p.x,p.y,p.z)] for key,p in [('min',obj.boundingBox.minPoint),('max',obj.boundingBox.maxPoint)]}
def faceinfo(f):
    result=dict(bbox=bb(f),area_mm2=f.area*100,type=f.geometry.objectType)
    p=adsk.core.Plane.cast(f.geometry)
    if p:result['normal']=[p.normal.x,p.normal.y,p.normal.z]
    return result
def original_versions():
    app=adsk.core.Application.get()
    root=builtins._plate_half_depth['assembly'].dataFile.parentProject.rootFolder
    folder=[x for x in root.dataFolders if x.id=='urn:adsk.wipprod:fs.folder:co.PLEkHomlQ7CE6D8vL4miew'][0]
    ids={'urn:adsk.wipprod:dm.lineage:24-Xxd0fSIS82u9q2HUZLg','urn:adsk.wipprod:dm.lineage:lU3YmXd1RX2ctD6akf078g'}
    return {f.id:fileinfo(f) for f in folder.dataFiles if f.id in ids}
def constraints(doc):
    return [dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in design(doc).rootComponent.allAssemblyConstraints]
def inspect():
    app=adsk.core.Application.get()
    asm=app.activeDocument
    assert asm.dataFile.id==COPY_ASSEMBLY and asm.dataFile.parentFolder.id==COPY_FOLDER
    assert not asm.isModified,'Unexpected unsaved assembly changes.'
    assert not hasattr(builtins,'_plate_half_depth'),'Inspection already initialized.'
    occs=[o for o in design(asm).rootComponent.allOccurrences if o.isReferencedComponent and o.documentReference.dataFile.id==COPY_PLATE]
    assert len(occs)==1
    platefile=occs[0].documentReference.dataFile
    assert platefile.parentFolder.id==COPY_FOLDER
    state=dict(assembly=asm,before=snapshot(asm),partfile=platefile)
    builtins._plate_half_depth=state
    write('assembly_before.json',state['before'])
    part=app.documents.open(platefile,True)
    assert part and part.dataFile.id==COPY_PLATE and not part.isModified
    state['part']=part
    d=design(part)
    state['original_body']=adsk.fusion.TemporaryBRepManager.get().copy(d.rootComponent.bRepBodies.item(0))
    fs=[]
    for f in d.rootComponent.features:
        r=dict(name=f.name,type=f.objectType,health=int(f.healthState))
        for key in ['operation','extentType','isSolid','isSymmetric']:
            try:r[key]=int(getattr(f,key))
            except:pass
        for key in ['extentOne','extentTwo','startExtent']:
            try:
                ext=getattr(f,key)
                er={'type':ext.objectType}
                for pkey in ['distance','offset','taperAngle']:
                    try:
                        p=getattr(ext,pkey);er[pkey]=dict(name=p.name,expression=p.expression,value=p.value)
                    except:pass
                r[key]=er
            except:pass
        for key in ['startFaces','endFaces','sideFaces']:
            try:r[key]=[faceinfo(x) for x in getattr(f,key)]
            except:pass
        try:r['profile_plane_z_mm']=f.profile.parentSketch.origin.z*10
        except:pass
        fs.append(r)
    report=dict(file=fileinfo(part.dataFile),features=fs,parameters=[dict(name=p.name,expression=p.expression,value=p.value) for p in d.allParameters],
        bodies=[dict(name=b.name,volume_mm3=b.volume*1000,bbox=bb(b),faces=[faceinfo(f) for f in b.faces]) for b in d.rootComponent.bRepBodies])
    write('plate_before.json',report)
    print('COPIED PLATE INSPECTED',part.name)

def edit():
    state=builtins._plate_half_depth
    part=state['part']
    assert part.dataFile.id==COPY_PLATE and part.dataFile.parentFolder.id==COPY_FOLDER
    assert not part.isModified
    d=design(part);root=d.rootComponent
    assert root.bRepBodies.count==1 and root.features.count==19
    state['original_versions']=original_versions()
    assert len(state['original_versions'])==2
    write('original_versions_before.json',state['original_versions'])
    state['constraints_before']=constraints(state['assembly'])
    body=root.bRepBodies.item(0)
    faces=[f for f in body.faces if adsk.core.Plane.cast(f.geometry) and abs(f.boundingBox.minPoint.z-6.45)<1e-6 and abs(f.boundingBox.maxPoint.z-6.45)<1e-6]
    assert len(faces)==3 and abs(sum(f.area*100 for f in faces)-2137.5)<0.001
    assert all(f.geometry.normal.z < -0.99 for f in faces)
    part.activate()
    param=d.userParameters.add('PlateInsertionDepth',adsk.core.ValueInput.createByString('4.75 mm'),'mm','Insertion below the unchanged Z=74 mm seating plane; original depth 9.5 mm.')
    assert param
    coll=adsk.core.ObjectCollection.create()
    for f in faces:coll.add(f)
    inp=root.features.extrudeFeatures.createInput(coll,adsk.fusion.FeatureOperations.CutFeatureOperation)
    dist=adsk.fusion.DistanceExtentDefinition.create(adsk.core.ValueInput.createByString('9.5 mm - PlateInsertionDepth'))
    assert inp.setOneSideExtent(dist,adsk.fusion.ExtentDirections.NegativeExtentDirection)
    inp.participantBodies=[body]
    feat=root.features.extrudeFeatures.add(inp)
    assert feat
    feat.name='Shorten base insertion to 4.75 mm'
    state['feature']=feat
    verify_part()

def verify_part():
    state=builtins._plate_half_depth;part=state['part'];d=design(part);root=d.rootComponent
    assert part.dataFile.id==COPY_PLATE and part.dataFile.parentFolder.id==COPY_FOLDER
    assert root.bRepBodies.count==1
    body=root.bRepBodies.item(0);old=state['original_body'];tm=adsk.fusion.TemporaryBRepManager.get()
    removed=tm.copy(old);added=tm.copy(body)
    assert tm.booleanOperation(removed,tm.copy(body),adsk.fusion.BooleanTypes.DifferenceBooleanType)
    assert tm.booleanOperation(added,tm.copy(old),adsk.fusion.BooleanTypes.DifferenceBooleanType)
    before=json.loads((OUT/'plate_before.json').read_text())
    prior_params={p['name']:p['expression'] for p in before['parameters']}
    current_params={p.name:p.expression for p in d.allParameters}
    originals=original_versions()
    r=dict(file=fileinfo(part.dataFile),old_depth_mm=9.5,new_depth_mm=74-body.boundingBox.minPoint.z*10,
      original_volume_mm3=old.volume*1000,volume_mm3=body.volume*1000,removed_volume_mm3=removed.volume*1000,
      added_volume_mm3=added.volume*1000,removed_bbox_mm=bb(removed),bbox_mm=bb(body),solid=body.isSolid,
      bottom_faces=[faceinfo(f) for f in body.faces if abs(f.boundingBox.minPoint.z-6.925)<1e-6 and abs(f.boundingBox.maxPoint.z-6.925)<1e-6],
      all_features_healthy=all(int(f.healthState)==0 for f in root.features),
      original_parameters_unchanged=all(current_params.get(k)==v for k,v in prior_params.items()),
      original_features_preserved=[f.name for f in root.features][:19]==[f['name'] for f in before['features']],
      original_files_unchanged=originals==state['original_versions'],original_files=originals)
    r['verified']=(abs(r['new_depth_mm']-4.75)<1e-5 and abs(r['removed_volume_mm3']-10153.125)<0.01 and r['added_volume_mm3']<0.001
      and abs(r['removed_bbox_mm']['min'][2]-64.5)<1e-5 and abs(r['removed_bbox_mm']['max'][2]-69.25)<1e-5
      and len(r['bottom_faces'])==3 and r['solid'] and r['all_features_healthy'] and r['original_parameters_unchanged'] and r['original_features_preserved'] and r['original_files_unchanged'])
    write('plate_verification.json',r)
    assert r['verified'],r
    print('PLATE VERIFIED: 9.5 mm -> 4.75 mm; all removed material confined to bottom 4.75 mm.')

def save_part():
    verify_part()
    state=builtins._plate_half_depth
    assert state['part'].save('Halve plate base insertion depth from 9.5 mm to 4.75 mm; retain seating plane and all other geometry.')
    print('COPIED PLATE SAVED')

def update_assembly():
    state=builtins._plate_half_depth;asm=state['assembly'];part=state['part']
    assert asm.dataFile.id==COPY_ASSEMBLY and asm.dataFile.parentFolder.id==COPY_FOLDER
    assert not part.isModified
    files=list(part.dataFile.parentFolder.dataFiles)
    newest=[f for f in files if f.id==COPY_PLATE][0].latestVersion
    assert newest.versionNumber==2 and newest.isComplete,'Wait for plate processing.'
    asm.activate()
    refs=[r for r in asm.documentReferences if r.dataFile.id==COPY_PLATE]
    assert len(refs)==1
    if refs[0].version!=newest.versionNumber:refs[0].version=newest.versionNumber
    assert refs[0].version==2
    # Preserve the existing assembly pose if reference recomputation moved anything.
    d=design(asm);occs=list(d.rootComponent.allOccurrences)
    assert len(occs)==len(state['before']['occurrences'])
    changed=[];matrices=[]
    for o,b in zip(occs,state['before']['occurrences']):
        if max(abs(x-y) for x,y in zip(o.transform2.asArray(),b['transform']))<=1e-6:continue
        m=adsk.core.Matrix3D.create();assert m.setWithArray(b['transform'])
        changed.append(o);matrices.append(m)
    if changed:
        assert d.rootComponent.transformOccurrences(changed,matrices,False)
        if d.snapshots.hasPendingSnapshot:
            assert d.snapshots.add()
            state['pose_snapshot_added']=True
    verify_assembly()

def verify_assembly():
    state=builtins._plate_half_depth;asm=state['assembly'];before=state['before'];after=snapshot(asm)
    assert asm.dataFile.id==COPY_ASSEMBLY and asm.dataFile.parentFolder.id==COPY_FOLDER
    errors=[];unchanged=[]
    assert len(before['occurrences'])==len(after['occurrences'])==13
    for a,b in zip(before['occurrences'],after['occurrences']):
        if a['name']!=b['name']:errors.append([a['name'],'name'])
        if max(abs(x-y) for x,y in zip(a['transform'],b['transform']))>1e-6:errors.append([a['name'],'transform'])
        if a['reference']['id']!=b['reference']['id']:errors.append([a['name'],'file identity'])
        if a['reference']['id']==COPY_PLATE:
            if b['reference']['version']!=2:errors.append([a['name'],'plate version'])
            if abs(b['bodies'][0]['volume_mm3']-106976.46029953896)>0.01:errors.append([a['name'],'plate volume'])
            if abs(b['bodies'][0]['min_mm'][2]-69.25)>0.001:errors.append([a['name'],'plate bottom'])
            continue
        if a['reference']!=b['reference']:errors.append([a['name'],'reference metadata'])
        if a['features']!=b['features'] or a['sketches']!=b['sketches']:errors.append([a['name'],'features'])
        if len(a['bodies'])!=len(b['bodies']):errors.append([a['name'],'body count'])
        for ba,bbd in zip(a['bodies'],b['bodies']):
            if abs(ba['volume_mm3']-bbd['volume_mm3'])>0.01:errors.append([a['name'],'volume'])
            if max(abs(x-y) for k in ('min_mm','max_mm') for x,y in zip(ba[k],bbd[k]))>0.001:errors.append([a['name'],'bbox'])
        unchanged.append(a['name'])
    cs=constraints(asm)
    current_originals=original_versions()
    r=dict(assembly=fileinfo(asm.dataFile),occurrences=len(after['occurrences']),unchanged_other_occurrences=unchanged,
        discrepancies=errors,constraints_unchanged=cs==state['constraints_before'],constraints=cs,
        original_files_unchanged=current_originals==state['original_versions'],original_files=current_originals,
        all_references_in_copy_folder=all(r['folder_id']==COPY_FOLDER for r in after['references']),
        timeline_before=before['timeline_count'],timeline_after=after['timeline_count'],pose_snapshot_added=state.get('pose_snapshot_added',False))
    r['verified']=not errors and r['constraints_unchanged'] and all(c['health']==0 and not c['suppressed'] for c in cs) and r['original_files_unchanged'] and r['all_references_in_copy_folder']
    write('assembly_after.json',after);write('assembly_verification.json',r)
    assert r['verified'],r
    print('ASSEMBLY VERIFIED: only copied plate geometry changed; other 12 instances and constraints unchanged.')

def save_assembly():
    verify_assembly()
    asm=builtins._plate_half_depth['assembly']
    assert asm.save('Update only copied plate: base insertion depth 4.75 mm. Other geometry and assembly pose preserved.')
    print('INDEPENDENT ASSEMBLY SAVED')

def reopen_verify():
    state=builtins._plate_half_depth;asm=state['assembly'];part=state['part']
    assert asm.dataFile.id==COPY_ASSEMBLY and part.dataFile.id==COPY_PLATE
    assert not asm.isModified and not part.isModified
    files=list(asm.dataFile.parentFolder.dataFiles)
    af=[f for f in files if f.id==COPY_ASSEMBLY][0].latestVersion
    pf=[f for f in files if f.id==COPY_PLATE][0].latestVersion
    assert af.versionNumber==3 and pf.versionNumber==2 and af.isComplete and pf.isComplete
    assert part.close(False)
    assert asm.close(False)
    app=adsk.core.Application.get()
    state['assembly']=app.documents.open(af,True)
    state['part']=app.documents.open(pf,True)
    verify_part();verify_assembly()
    write('reopened.json',dict(assembly=fileinfo(state['assembly'].dataFile),plate=fileinfo(state['part'].dataFile),verified=True))
    print('SAVED PLATE AND ASSEMBLY REOPENED AND VERIFIED')

try:
    if MODE=='inspect':inspect()
    elif MODE=='edit':edit()
    elif MODE=='verify_part':verify_part()
    elif MODE=='save_part':save_part()
    elif MODE=='update_assembly':update_assembly()
    elif MODE=='verify_assembly':verify_assembly()
    elif MODE=='save_assembly':save_assembly()
    elif MODE=='reopen_verify':reopen_verify()
except Exception:
    write('last_error.json',dict(mode=MODE,error=traceback.format_exc()))
    print(traceback.format_exc())
