"""Create and audit an isolated Fusion copy. Never save or edit source documents."""
import adsk.core, adsk.fusion
import builtins, json, traceback, datetime
from pathlib import Path

OUT=Path(__file__).resolve().parent
SOURCE_ID='urn:adsk.wipprod:dm.lineage:lU3YmXd1RX2ctD6akf078g'
TARGET_FOLDER='Medical Robot V3 Redone'
COPY_NAME='Assembled Robot V3 Redone'

def fileinfo(f):
    if not f:return None
    return dict(name=f.name,id=f.id,version=f.versionNumber,latest_version=f.latestVersionNumber,
                folder=f.parentFolder.name,folder_id=f.parentFolder.id,url=f.fusionWebURL)

def point(p):return [p.x*10,p.y*10,p.z*10]

def snapshot(doc):
    d=adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
    r=dict(name=doc.name,file=fileinfo(doc.dataFile),modified=doc.isModified,
           timeline_count=d.timeline.count,occurrences=[],references=[])
    for o in d.rootComponent.allOccurrences:
        c=o.component
        od=dict(name=o.name,component=c.name,path=o.fullPathName,transform=list(o.transform2.asArray()),
          referenced=o.isReferencedComponent,features=[dict(name=f.name,type=f.objectType,health=int(f.healthState)) for f in c.features],
          sketches=c.sketches.count,bodies=[dict(name=b.name,volume_mm3=b.volume*1000,
           min_mm=point(b.boundingBox.minPoint),max_mm=point(b.boundingBox.maxPoint),faces=b.faces.count) for b in o.bRepBodies])
        if o.isReferencedComponent:
            od['reference']=fileinfo(o.documentReference.dataFile)
        r['occurrences'].append(od)
    for ref in doc.documentReferences:r['references'].append(fileinfo(ref.dataFile))
    return r

def write(name,data):(OUT/name).write_text(json.dumps(data,indent=2),encoding='utf-8')

def create():
    app=adsk.core.Application.get()
    source=app.activeDocument
    assert source.dataFile.id==SOURCE_ID,(source.name,source.dataFile.id)
    assert not hasattr(builtins,'_medical_v3_copy'), 'Copy already initiated; inspect status instead.'
    root=source.dataFile.parentProject.rootFolder
    folders=[f for f in root.dataFolders if f.name==TARGET_FOLDER]
    assert len(folders)==1,[(f.name,f.id) for f in root.dataFolders]
    target=folders[0]
    assert all(f.name!=COPY_NAME for f in target.dataFiles),'Destination name already exists.'
    before=snapshot(source)
    state=dict(source=source,target=target,before=before)
    builtins._medical_v3_copy=state
    write('source_before.json',before)
    write('destination.json',dict(folder=target.name,id=target.id,project=source.dataFile.parentProject.name))
    d=adsk.fusion.Design.cast(source.products.itemByProductType('DesignProductType'))
    state['future']=d.rootComponent.saveCopyAs(COPY_NAME,target,'Independent working copy for design revisions; source design preserved.','')
    assert state['future'],'Save Copy As returned no future'
    write('copy_status.json',dict(stage='requested',time_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),state=int(state['future'].uploadState)))
    print('INDEPENDENT COPY REQUESTED',target.name,COPY_NAME)

def status(open_copy=False):
    state=builtins._medical_v3_copy
    fut=state['future']
    r=dict(stage='upload',state=int(fut.uploadState))
    if fut.uploadState==adsk.core.UploadStates.UploadFinished:
        state['file']=fut.dataFile
        r.update(stage='uploaded',file=fileinfo(fut.dataFile),complete=fut.dataFile.isComplete)
        if open_copy:
            assert fut.dataFile.parentFolder.id==state['target'].id
            assert fut.dataFile.id!=SOURCE_ID
            state['copy_doc']=adsk.core.Application.get().documents.open(fut.dataFile,True)
            r['opened']=bool(state['copy_doc'])
    write('copy_status.json',r)
    print(json.dumps(r))

def verify():
    state=builtins._medical_v3_copy
    source_after=snapshot(state['source'])
    copied=snapshot(state['copy_doc'])
    original=state['before']
    old_ids={SOURCE_ID}|{r['id'] for r in original['references']}|{o['reference']['id'] for o in original['occurrences'] if o.get('reference')}
    shared=[r for r in copied['references'] if r['id'] in old_ids]
    shared += [o['reference'] for o in copied['occurrences'] if o.get('reference',{}).get('id') in old_ids]
    a,b=original['occurrences'],copied['occurrences']
    discrepancies=[]
    if len(a)!=len(b):discrepancies.append('occurrence_count')
    else:
        for i,(oa,ob) in enumerate(zip(a,b)):
            if max(abs(x-y) for x,y in zip(oa['transform'],ob['transform']))>1e-6:discrepancies.append([i,oa['name'],'transform'])
            if len(oa['bodies'])!=len(ob['bodies']):discrepancies.append([i,oa['name'],'body_count']);continue
            for ba,bb in zip(oa['bodies'],ob['bodies']):
                if abs(ba['volume_mm3']-bb['volume_mm3'])>0.01:discrepancies.append([i,oa['name'],'volume'])
                if max(abs(x-y) for k in ('min_mm','max_mm') for x,y in zip(ba[k],bb[k]))>0.001:discrepancies.append([i,oa['name'],'bbox'])
            if oa['features']!=ob['features']:discrepancies.append([i,oa['name'],'features'])
            if oa['sketches']!=ob['sketches']:discrepancies.append([i,oa['name'],'sketches'])
    def history(doc):
        d=adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
        h=dict(timeline_count=d.timeline.count,design_intent=int(d.designIntent),constraints=[],root_features=[])
        for c in d.rootComponent.allAssemblyConstraints:
            cd=dict(name=c.name,type=c.objectType)
            for k in ('healthState','isSuppressed'):
                try:cd[k]=int(getattr(c,k))
                except:pass
            h['constraints'].append(cd)
        for f in d.rootComponent.features:h['root_features'].append(dict(name=f.name,type=f.objectType,health=int(f.healthState)))
        return h
    original_history=history(state['source'])
    copy_history=history(state['copy_doc'])
    expected_history=dict(original_history)
    expected_history['timeline_count']+=1 if state.get('captured_pose') else 0
    # Compare the complete cloud dependency graphs, including nested external references.
    def dependencies(df,seen=None):
        seen={} if seen is None else seen
        if df.id in seen:return seen
        seen[df.id]=fileinfo(df)
        for child in df.childReferences:dependencies(child,seen)
        return seen
    old_graph=dependencies(state['source'].dataFile)
    new_graph=dependencies(state['copy_doc'].dataFile)
    graph_shared=sorted(set(old_graph)&set(new_graph))
    result=dict(copy_file=copied['file'],occurrences=len(b),external_references=copied['references'],
        shared_source_references=shared,geometry_or_history_discrepancies=discrepancies,
        source_unchanged=original==source_after,source_version_before=original['file']['latest_version'],
        source_version_after=source_after['file']['latest_version'],source_modified_before=original['modified'],
        source_modified_after=source_after['modified'],timeline_before=original['timeline_count'],timeline_copy=copied['timeline_count'],
        destination_correct=copied['file']['folder_id']==state['target'].id,
        original_history=original_history,copy_history=copy_history,history_equal=original_history==copy_history,
        history_preserved=expected_history==copy_history,captured_original_pose=state.get('captured_pose'),
        original_dependency_graph=old_graph,copy_dependency_graph=new_graph,shared_dependency_ids=graph_shared)
    result['verified']=not shared and not graph_shared and not discrepancies and result['source_unchanged'] and result['destination_correct'] and result['history_preserved']
    write('copy_after.json',copied)
    write('source_after.json',source_after)
    write('verification.json',result)
    print(json.dumps(result))

def copy_parts():
    state=builtins._medical_v3_copy
    assert snapshot(state['source'])==state['before'],'Original changed unexpectedly.'
    doc=state['copy_doc']
    assert doc.dataFile.id!=SOURCE_ID and doc.dataFile.parentFolder.id==state['target'].id
    parts=state.setdefault('parts',{})
    refs=list(doc.documentReferences)
    created=0
    for ref in refs:
        old=ref.dataFile
        if old.id in parts:continue
        assert old.childReferences.count==0,'Nested design requires recursive copy.'
        assert old.versionNumber==old.latestVersionNumber,'Do not substitute a newer revision.'
        assert all(f.name!=old.name for f in state['target'].dataFiles),'Part name already exists in destination.'
        new=old.copy(state['target'])
        assert new and new.id!=old.id
        parts[old.id]=new
        write('parts_copied.json',{k:fileinfo(v) for k,v in parts.items()})
        created+=1
        if created>=3:break
    print('COPIED PART FILES',len(parts),'of',len(refs))

def replace_parts():
    state=builtins._medical_v3_copy
    doc=state['copy_doc']
    assert doc.dataFile.id!=SOURCE_ID and doc.dataFile.parentFolder.id==state['target'].id
    parts=state['parts']
    assert len(parts)==len(state['before']['references'])
    assert all(f.isComplete for f in parts.values()),'Wait for all copied part files to finish processing.'
    doc.activate()
    d=adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
    done=state.setdefault('replacements',[])
    for oldid,newfile in parts.items():
        if oldid in done:continue
        matches=[o for o in d.rootComponent.allOccurrences if o.isReferencedComponent and o.documentReference.dataFile.id==oldid]
        assert matches,oldid
        assert matches[0].replace(newfile,True)
        done.append(oldid)
        write('replacement_status.json',dict(replaced_ids=done,new_references=[fileinfo(r.dataFile) for r in doc.documentReferences]))
    assert all(r.dataFile.parentFolder.id==state['target'].id for r in doc.documentReferences)
    assert snapshot(state['source'])==state['before'],'Original changed unexpectedly.'
    print('ALL REFERENCES NOW POINT TO COPIED PARTS; NOT SAVED YET')

def restore_pose():
    state=builtins._medical_v3_copy
    doc=state['copy_doc']
    assert doc.dataFile.id!=SOURCE_ID and doc.dataFile.parentFolder.id==state['target'].id
    d=adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
    occs=list(d.rootComponent.allOccurrences)
    assert len(occs)==len(state['before']['occurrences'])
    changed=[]
    matrices=[]
    for o,before in zip(occs,state['before']['occurrences']):
        if max(abs(x-y) for x,y in zip(o.transform2.asArray(),before['transform']))<=1e-6:continue
        m=adsk.core.Matrix3D.create()
        assert m.setWithArray(before['transform'])
        changed.append(o)
        matrices.append(m)
    assert d.rootComponent.transformOccurrences(changed,matrices,False)
    assert snapshot(state['source'])==state['before']
    write('pose_restoration.json',dict(occurrences=[o.name for o in changed],pending_snapshot=d.snapshots.hasPendingSnapshot))
    print('RESTORED ORIGINAL POSE',len(changed))

def save_copy():
    state=builtins._medical_v3_copy
    doc=state['copy_doc']
    assert doc.dataFile.id!=SOURCE_ID and doc.dataFile.parentFolder.id==state['target'].id
    assert all(r.dataFile.parentFolder.id==state['target'].id for r in doc.documentReferences)
    assert snapshot(state['source'])==state['before'],'Original changed unexpectedly.'
    assert doc.save('Replace all component references with independent copies in Medical Robot V3 Redone.')
    print('ISOLATED ASSEMBLY SAVED',doc.name)

def capture_pose():
    state=builtins._medical_v3_copy
    doc=state['copy_doc']
    assert doc.dataFile.id!=SOURCE_ID and doc.dataFile.parentFolder.id==state['target'].id
    assert not state.get('captured_pose')
    d=adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
    assert d.snapshots.hasPendingSnapshot
    sn=d.snapshots.add()
    assert sn
    state['captured_pose']=dict(name=sn.name,reason='Preserve the original live assembly pose after substituting independent part references.')
    assert snapshot(state['source'])==state['before']
    print('CAPTURED ORIGINAL ASSEMBLY POSE',sn.name)

def reopen_copy():
    state=builtins._medical_v3_copy
    doc=state['copy_doc']
    assert doc.dataFile.id!=SOURCE_ID and doc.dataFile.parentFolder.id==state['target'].id
    assert not doc.isModified,'Copy still has unsaved changes.'
    # Refresh the target folder data before selecting the saved latest version.
    files=list(state['target'].dataFiles)
    found=[f for f in files if f.id==doc.dataFile.id]
    assert len(found)==1
    latest=found[0].latestVersion
    assert latest.versionNumber>=2 and latest.isComplete,'Saved copy has not finished cloud processing.'
    assert snapshot(state['source'])==state['before']
    assert doc.close(False)
    state['copy_doc']=adsk.core.Application.get().documents.open(latest,True)
    assert state['copy_doc']
    write('reopened.json',dict(file=fileinfo(state['copy_doc'].dataFile),complete=latest.isComplete))
    print('REOPENED SAVED INDEPENDENT COPY',state['copy_doc'].name)

try:
    if MODE=='create':create()
    elif MODE=='status':status()
    elif MODE=='open':status(True)
    elif MODE=='verify':verify()
    elif MODE=='copy_parts':copy_parts()
    elif MODE=='replace_parts':replace_parts()
    elif MODE=='restore_pose':restore_pose()
    elif MODE=='capture_pose':capture_pose()
    elif MODE=='reopen_copy':reopen_copy()
    elif MODE=='save_copy':save_copy()
except Exception:
    write('last_error.json',dict(mode=MODE,error=traceback.format_exc()))
    print(traceback.format_exc())
