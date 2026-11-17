"""Inspect copied assembly and pinion history before the authorized spacer change."""
import adsk.core,adsk.fusion,builtins,json,traceback
from pathlib import Path
OUT=Path(__file__).resolve().parent
helper=OUT.parent/'Independent Copy-2026-11-16'/'copy_and_verify.py'
h={'__file__':str(helper),'MODE':None};exec(compile(helper.read_text(),str(helper),'exec'),h)
snapshot=h['snapshot'];fileinfo=h['fileinfo']
ASM='urn:adsk.wipprod:dm.lineage:8x7h0e3pSD-xEBMJdair7g'
FOLDER='urn:adsk.wipprod:fs.folder:co.na5XXoODR_KKhngt_9Q0yw'
def write(n,v):(OUT/n).write_text(json.dumps(v,indent=2),encoding='utf-8')
def design(doc):return adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
def point(p):return [p.x*10,p.y*10,p.z*10]
def bbox(e):return dict(min=point(e.boundingBox.minPoint),max=point(e.boundingBox.maxPoint))
def cast(e):
    if not e:return None
    typ=e.objectType.split('::')[-1]
    cls=getattr(adsk.fusion,typ,None) or getattr(adsk.core,typ,None)
    return cls.cast(e) if cls else e
def entity(e):
    e=cast(e);r=dict(type=e.objectType)
    for k in ['name','entityToken']:
        try:r[k]=getattr(e,k)
        except:pass
    try:r['occurrence']=e.assemblyContext.name if e.assemblyContext else None
    except:pass
    try:r['component']=e.body.parentComponent.name
    except:pass
    try:r['bbox']=bbox(e)
    except:pass
    try:
        g=cast(e.geometry);r['geometry']=g.objectType
        for k in ['normal','axis','origin','center','startPoint','endPoint']:
            try:p=getattr(g,k);r[k]=[p.x,p.y,p.z]
            except:pass
    except:pass
    return r
def relations(d):
    rows=[]
    cons=list(d.rootComponent.allAssemblyConstraints)
    for c in cons:
        r=dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed,index=c.timelineObject.index,relationships=[])
        c.timelineObject.rollTo(True)
        for raw in c.geometricRelationships:
            gr=cast(raw);q={'type':gr.objectType}
            for k in ['entityOne','entityTwo']:
                try:q[k]=entity(getattr(gr,k))
                except Exception as ex:q[k]={'error':str(ex)}
            for k in ['isMate','isFlipped','relationshipType']:
                try:q[k]=getattr(gr,k)
                except:pass
            try:p=gr.offsetOrAngle;q['parameter']=dict(name=p.name,expression=p.expression,value=p.value)
            except:pass
            r['relationships'].append(q)
        rows.append(r)
        d.timeline.moveToEnd()
    return rows
def main():
    app=adsk.core.Application.get();docs=[d for d in app.documents if d.dataFile and d.dataFile.id==ASM]
    assert len(docs)==1
    asm=docs[0];assert asm.dataFile.parentFolder.id==FOLDER
    existing=getattr(builtins,'_rack_spacer_change',None)
    d=design(asm);occs={o.name:o for o in d.rootComponent.allOccurrences}
    assert all(o.documentReference.dataFile.parentFolder.id==FOLDER for o in occs.values() if o.isReferencedComponent)
    target=asm.dataFile.parentFolder
    sourcefolder=[x for x in asm.dataFile.parentProject.rootFolder.dataFolders if x.id=='urn:adsk.wipprod:fs.folder:co.PLEkHomlQ7CE6D8vL4miew'][0]
    state=existing or dict(assembly=asm,before=snapshot(asm),target=target,sourcefolder=sourcefolder,
      original_files={f.id:fileinfo(f) for f in sourcefolder.dataFiles},occs=occs)
    builtins._rack_spacer_change=state
    state['relations_before']=relations(d)
    write('assembly_before.json',state['before']);write('relations_before.json',state['relations_before']);write('original_files_before.json',state['original_files'])
    pinionfile=occs['Pinion:1'].documentReference.dataFile
    state['pinion_file']=pinionfile
    part=app.documents.open(pinionfile,True);state['pinion_doc']=part
    assert not part.isModified
    pd=design(part);r=pd.rootComponent
    state['pinion_original_body']=adsk.fusion.TemporaryBRepManager.get().copy(r.bRepBodies.item(0))
    data=dict(file=fileinfo(part.dataFile),design_type=int(pd.designType),design_intent=int(pd.designIntent),timeline_count=pd.timeline.count,timeline=[],features=[],sketches=[])
    for t in pd.timeline:
        try:data['timeline'].append(dict(index=t.index,type=t.entity.objectType,name=t.entity.name))
        except:pass
    for f in r.features:
        fd=dict(name=f.name,type=f.objectType)
        try:fd['index']=f.timelineObject.index
        except:pass
        for k in ['operation','extentType']:
            try:fd[k]=int(getattr(f,k))
            except:pass
        try:
            p=cast(f.profile);fd['profile_type']=p.objectType
            if adsk.fusion.Profile.cast(p):fd['sketch']=p.parentSketch.name;fd['profile_index']=p.parentSketch.profiles.count
        except:pass
        data['features'].append(fd)
    for sk in r.sketches:
        sr=dict(name=sk.name,profiles=sk.profiles.count,curves=[],dimensions=[])
        try:sr['index']=sk.timelineObject.index
        except:pass
        for cu in sk.sketchCurves:
            cr=dict(type=cu.objectType,construction=cu.isConstruction)
            for key in ['startSketchPoint','endSketchPoint','centerSketchPoint']:
                try:cr[key]=point(getattr(cu,key).geometry)
                except:pass
            try:cr['radius_mm']=cu.radius*10
            except:pass
            sr['curves'].append(cr)
        for dim in sk.sketchDimensions:
            p=dim.parameter;sr['dimensions'].append(dict(type=dim.objectType,name=p.name,expression=p.expression))
        data['sketches'].append(sr)
    write('pinion_history.json',data)
    assert snapshot(asm)==state['before']
    print('COPIED ASSEMBLY AND PINION HISTORY INSPECTED')
try:main()
except Exception:
    write('inspect_error.json',{'error':traceback.format_exc()});print(traceback.format_exc())
