"""Guarded Bar V3 rail-slot revision in the independent Redone design only."""
import adsk.core, adsk.fusion, builtins, json, math, traceback
from pathlib import Path
OUT=Path(__file__).resolve().parent
ASM='urn:adsk.wipprod:dm.lineage:8x7h0e3pSD-xEBMJdair7g'
FOLDER='urn:adsk.wipprod:fs.folder:co.na5XXoODR_KKhngt_9Q0yw'
SOURCE_FOLDER='urn:adsk.wipprod:fs.folder:co.PLEkHomlQ7CE6D8vL4miew'
hp=OUT.parent/'Independent Copy-2026-11-16'/'copy_and_verify.py';hn={'__file__':str(hp),'MODE':None}
exec(compile(hp.read_text(encoding='utf-8'),str(hp),'exec'),hn)
snapshot=hn['snapshot'];fileinfo=hn['fileinfo']
gp=OUT.parent/'Design Review-2026-11-16'/'inspect_current_design.py';gn={'__file__':str(gp)}
exec(compile(gp.read_text(encoding='utf-8').split('try:main()')[0],str(gp),'exec'),gn)
def write(n,v):(OUT/n).write_text(json.dumps(v,indent=2),encoding='utf-8')
def des(doc):return adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
def state():return builtins._rectangular_rail_slots
def world(b,m):
    tm=adsk.fusion.TemporaryBRepManager.get();c=tm.copy(b);assert tm.transform(c,m);return c
def open_copy():
    app=adsk.core.Application.get();f=app.data.findFileById(ASM);assert f and f.parentFolder.id==FOLDER
    docs=[d for d in app.documents if d.dataFile and d.dataFile.id==ASM]
    doc=docs[0] if docs else app.documents.open(f.latestVersion,True)
    assert doc;doc.activate()
    assert not hasattr(builtins,'_rectangular_rail_slots'),'Task already initialized'
    source=next(x for x in f.parentProject.rootFolder.dataFolders if x.id==SOURCE_FOLDER)
    builtins._rectangular_rail_slots=dict(assembly=doc,target=f.parentFolder,source=source,
        original_files={x.id:fileinfo(x) for x in source.dataFiles})
    print('INDEPENDENT V3 REDONE OPENED',doc.name,doc.dataFile.versionNumber)
def inspect():
    s=state();doc=s['assembly'];d=des(doc);r=d.rootComponent;tm=adsk.fusion.TemporaryBRepManager.get()
    assert doc.dataFile.id==ASM and doc.dataFile.parentFolder.id==FOLDER
    assert not s.get('before'),'Baseline already captured'
    s['before']=snapshot(doc);s['before_bodies']={o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in r.allOccurrences}
    assert all(o.documentReference.dataFile.parentFolder.id==FOLDER for o in r.allOccurrences if o.isReferencedComponent)
    bar=next(o for o in r.allOccurrences if o.name=='Bar V3:1');s['bar_file']=bar.documentReference.dataFile
    inv=bar.transform2.copy();assert inv.invert();rails=[]
    for o in r.allOccurrences:
        if not o.name.startswith('Guide Rail:'):continue
        bs=[world(b,o.transform2) for b in o.component.bRepBodies];local=[world(b,inv) for b in bs]
        rails.append(dict(name=o.name,bodies=[gn['body'](b,True) for b in local]))
    s['rails_local']=rails
    s['constraints_before']=[dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in r.allAssemblyConstraints]
    part=adsk.core.Application.get().documents.open(s['bar_file'],True);assert part and not part.isModified
    s['part']=part;pd=des(part);s['bar_before']=tm.copy(pd.rootComponent.bRepBodies.item(0))
    s['part_before']=snapshot(part)
    s['params_before']={p.name:p.expression for p in pd.allParameters}
    data=dict(file=fileinfo(part.dataFile),modified=part.isModified,design_type=int(pd.designType),design_intent=int(pd.designIntent),
        bodies=[gn['body'](b,True) for b in pd.rootComponent.bRepBodies],rails_in_bar=rails,
        features=[dict(name=f.name,type=f.objectType,health=int(f.healthState)) for f in pd.rootComponent.features],
        sketches=[dict(name=k.name,profiles=k.profiles.count) for k in pd.rootComponent.sketches],parameters=s['params_before'])
    write('assembly_before.json',s['before']);write('part_before.json',data);write('original_files_before.json',s['original_files'])
    assert snapshot(doc)==s['before']
    print('CURRENT COPY BAR AND RAIL AXES INSPECTED; NO MODEL CHANGES')
def recover():
    open_copy();s=state();doc=s['assembly'];assert doc.dataFile.versionNumber==5 and not doc.isModified
    s['before']=json.loads((OUT/'assembly_before.json').read_text())
    s['original_files']=json.loads((OUT/'original_files_before.json').read_text())
    r=des(doc).rootComponent;tm=adsk.fusion.TemporaryBRepManager.get()
    s['before_bodies']={o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in r.allOccurrences}
    bar=next(o for o in r.allOccurrences if o.name=='Bar V3:1')
    assert bar.documentReference.version==1 and abs(bar.component.bRepBodies.item(0).volume*1000-60603.27207218116)<0.01
    s['bar_file']=bar.documentReference.dataFile;s['bar_before']=tm.copy(bar.component.bRepBodies.item(0))
    data=json.loads((OUT/'part_before.json').read_text());s['params_before']=data['parameters'];s['part_before']=dict(file=data['file'])
    s['constraints_before']=[dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in r.allAssemblyConstraints]
    s['part']=adsk.core.Application.get().documents.open(s['bar_file'].latestVersion,True)
    assert s['part'].dataFile.versionNumber==2 and not s['part'].isModified
    s['new_body']=tm.copy(des(s['part']).rootComponent.bRepBodies.item(0));verify_part()
    write('recovery.json',dict(assembly=fileinfo(doc.dataFile),bar=fileinfo(s['part'].dataFile),originals_unchanged=original_ok(),verified=True))
    print('RECOVERED SAVED ASSEMBLY v5 AND VERIFIED RECTANGULAR BAR v2')
def update_ref_only():
    s=state();doc=s['assembly'];doc.activate();d=des(doc)
    before=d.timeline.count
    write('update_stage.json',dict(stage='before reference update',timeline_count=before))
    ref=next(x for x in doc.documentReferences if x.dataFile.id==s['bar_file'].id)
    if ref.version!=2:ref.version=2
    s['new_version']=2
    write('update_stage.json',dict(stage='reference updated',timeline_count=d.timeline.count,
        constraints=[dict(name=c.name,health=int(c.healthState),index=c.timelineObject.index) for c in d.rootComponent.allAssemblyConstraints],
        poses={o.name:list(o.transform2.asArray()) for o in d.rootComponent.allOccurrences}))
    print('BAR REFERENCE UPDATED; CONSTRAINT STATE RECORDED')
def replace_constraints():
    s=state();doc=s['assembly'];doc.activate();d=des(doc);r=d.rootComponent
    ref=next(x for x in doc.documentReferences if x.dataFile.id==s['bar_file'].id)
    assert ref.version==1,'Run this clean replacement from saved assembly v5.'
    for name in ['约束 27','约束 26','约束 25']:
        write('replacement_stage.json',dict(stage='delete obsolete slot relation',name=name))
        c=next(c for c in r.allAssemblyConstraints if c.name==name);assert c.deleteMe()
    write('replacement_stage.json',dict(stage='update reference without obsolete relations'))
    ref.version=2;s['new_version']=2;restore_poses();new_params={}
    for name,xc,railname in [('约束 25',91,'Guide Rail:1'),('约束 26',-91,'Guide Rail:2'),('约束 27',-91,'Guide Rail:2')]:
        bar=next(o for o in r.allOccurrences if o.name=='Bar V3:1');rail=next(o for o in r.allOccurrences if o.name==railname)
        def oneface(occ,axis,level,area=None):
            found=[]
            for f in occ.bRepBodies.item(0).faces:
                b=gn['bb'](f);lo,hi=b['min_mm'],b['max_mm']
                if abs(lo[axis]-level)<1e-5 and abs(hi[axis]-level)<1e-5 and (area is None or abs(f.area*100-area)<0.001):found.append(f)
            assert len(found)==1,(name,occ.name,axis,level,len(found));return found[0]
        if name=='约束 27':
            a=oneface(rail,0,-87);b=oneface(bar,0,-86.75,510);mate=False;val='0 deg'
        else:
            a=oneface(bar,2,96.75,170 if xc>0 else 510);b=oneface(rail,2,97);mate=True;val='0.25 mm'
        oldparams={p.name for p in d.allParameters};inp=r.assemblyConstraints.createInput()
        gr=inp.geometricRelationships.add(a,b,mate,adsk.core.ValueInput.createByString(val));assert gr;gr.isFlipped=False
        write('replacement_stage.json',dict(stage='add new slot relation',name=name))
        c=r.assemblyConstraints.add(inp);assert c;c.name=name
        fresh=[p for p in d.allParameters if p.name not in oldparams];new_params[name]=[dict(name=p.name,expression=p.expression) for p in fresh]
        if mate:
            assert len(fresh)==1
            old=next(o for o in s['before']['occurrences'] if o['name']=='Bar V3:1')
            dz=(bar.transform2.asArray()[11]-old['transform'][11])*10
            if abs(dz)>1e-5:fresh[0].expression='-0.25 mm'
        restore_poses()
    s['replacement_parameters']=new_params
    write('slot_constraint_offsets.json',dict(method='Replace only the three obsolete rail-slot relationships at timeline end; no rolled-back face mutation.',parameters=new_params))
    verify_assembly()
    print('THREE SLOT RELATIONSHIPS REBUILT; ALL ORIGINAL ASSEMBLY POSES PRESERVED')
def original_ok():
    s=state();return {x.id:fileinfo(x) for x in s['source'].dataFiles}==s['original_files']
def boolop(a,b,op):
    tm=adsk.fusion.TemporaryBRepManager.get();c=tm.copy(a);assert tm.booleanOperation(c,tm.copy(b),op);return c
def box(x0,x1,y0,y1,z0,z1):
    p=adsk.core.Point3D.create((x0+x1)/20,(y0+y1)/20,(z0+z1)/20)
    ob=adsk.core.OrientedBoundingBox3D.create(p,adsk.core.Vector3D.create(1,0,0),adsk.core.Vector3D.create(0,1,0),(x1-x0)/10,(y1-y0)/10,(z1-z0)/10)
    return adsk.fusion.TemporaryBRepManager.get().createBox(ob)
def diff(a,b):return boolop(a,b,adsk.fusion.BooleanTypes.DifferenceBooleanType)
def inter(a,b):return boolop(a,b,adsk.fusion.BooleanTypes.IntersectionBooleanType).volume*1000
def union(a,b):return boolop(a,b,adsk.fusion.BooleanTypes.UnionBooleanType)
def triangle_prism(axis,center,halfwidth,length):
    q=1/math.sqrt(2);x,y,z=center
    if axis=='y':
        a=adsk.core.Vector3D.create(q,0,q);b=adsk.core.Vector3D.create(0,1,0);dims=[halfwidth*math.sqrt(2),length,halfwidth*math.sqrt(2)]
        clip=box(x-halfwidth,x+halfwidth,y-length/2,y+length/2,z,z+halfwidth)
    else:
        a=adsk.core.Vector3D.create(1,0,0);b=adsk.core.Vector3D.create(0,q,q);dims=[length,halfwidth*math.sqrt(2),halfwidth*math.sqrt(2)]
        clip=box(x-length/2,x+length/2,y-halfwidth,y+halfwidth,z,z+halfwidth)
    ob=adsk.core.OrientedBoundingBox3D.create(adsk.core.Point3D.create(x/10,y/10,z/10),a,b,*(v/10 for v in dims))
    diamond=adsk.fusion.TemporaryBRepManager.get().createBox(ob)
    return boolop(diamond,clip,adsk.fusion.BooleanTypes.IntersectionBooleanType)
def expected_body():
    b=adsk.fusion.TemporaryBRepManager.get().copy(state()['bar_before'])
    for xc,hw,length in [(-91,4.25,60),(91,5.25,20)]:
        oldvoid=union(box(xc-hw,xc+hw,-length/2,length/2,96.75,105.25),triangle_prism('y',(xc,0,105.25),hw,length))
        b=union(b,oldvoid)
        b=diff(b,box(xc-4.25,xc+4.25,-length/2,length/2,96.5,105))
    return diff(b,triangle_prism('x',(53,3,94.25),3,66))
def edit():
    s=state();doc=s['part'];d=des(doc);r=d.rootComponent;app=adsk.core.Application.get()
    assert doc.dataFile.id==s['bar_file'].id and doc.dataFile.parentFolder.id==FOLDER and not doc.isModified
    assert r.bRepBodies.count==1 and r.features.count==21 and abs(r.bRepBodies.item(0).volume*1000-60603.27207218116)<0.01
    assert original_ok()
    ref=OUT.parent.parent/'CAD_Models'/'redone'/'MotionClearanceRevision-2026-11-11'/'revise_sources.py'
    ns={'__file__':str(ref),'SKIP_MAIN':True};exec(compile(ref.read_text(encoding='utf-8'),str(ref),'exec'),ns)
    poly=ns['polygon_sketch'];ey=ns['extrude_y'];doc.activate()
    app.executeTextCommand('PTransaction.Start "Rectangular rail slots in independent Bar V3"')
    try:
        for side,y0,length,points,xc in [
          ('Left',-30,60,[(-95.25,96.75),(-86.75,96.75),(-86.75,105.25),(-91,109.5),(-95.25,105.25)],-91),
          ('Right',-10,20,[(85.75,96.75),(96.25,96.75),(96.25,105.25),(91,110.5),(85.75,105.25)],91)]:
            base=r.xZConstructionPlane;pi=r.constructionPlanes.createInput()
            assert pi.setByOffset(base,adsk.core.ValueInput.createByReal(y0/10/base.geometry.normal.y))
            plane=r.constructionPlanes.add(pi);plane.name=side+' rail slot entry';plane.isLightBulbOn=False
            sk=poly(r,plane,side+' old pentagon - restore material',[(x,y0,z) for x,z in points])
            ey(r,sk,length,adsk.fusion.FeatureOperations.JoinFeatureOperation,'Rail slot - '+side+' fill old triangular opening')
            sk=poly(r,plane,side+' centred 8.5 x 8.5 mm opening',[(xc-4.25,y0,96.5),(xc+4.25,y0,96.5),(xc+4.25,y0,105),(xc-4.25,y0,105)])
            ey(r,sk,length,adsk.fusion.FeatureOperations.CutFeatureOperation,'Rail slot - '+side+' 8.5 mm rectangular through slot')
        base=r.yZConstructionPlane;pi=r.constructionPlanes.createInput()
        assert pi.setByOffset(base,adsk.core.ValueInput.createByReal(2/base.geometry.normal.x))
        plane=r.constructionPlanes.add(pi);plane.name='Existing V groove preservation plane';plane.isLightBulbOn=False
        sk=poly(r,plane,'Preserve existing bottom V groove',[(20,0,94.25),(20,6,94.25),(20,3,97.25)])
        zero=sk.sketchToModelSpace(adsk.core.Point3D.create(0,0,0));one=sk.sketchToModelSpace(adsk.core.Point3D.create(0,0,1))
        f=r.features.extrudeFeatures.addSimple(sk.profiles.item(0),adsk.core.ValueInput.createByReal(6.6/(one.x-zero.x)),adsk.fusion.FeatureOperations.CutFeatureOperation)
        f.name='Preserve original V groove at right rail slot';sk.isVisible=False
        assert d.computeAll();verify_part()
        app.executeTextCommand('PTransaction.Commit')
    except:
        app.executeTextCommand('PTransaction.Abort');raise
    print('TWO RECTANGULAR RAIL SLOTS CREATED; ORIGINAL V GROOVE PRESERVED; NOT SAVED YET')
def verify_part():
    s=state();doc=s['part'];d=des(doc);r=d.rootComponent
    assert doc.dataFile.id==s['bar_file'].id and doc.dataFile.parentFolder.id==FOLDER and r.bRepBodies.count==1
    old=s['bar_before'];new=r.bRepBodies.item(0);added=diff(new,old);removed=diff(old,new)
    expected=expected_body();expected_difference=diff(new,expected).volume*1000+diff(expected,new).volume*1000
    allowed=union(box(-95.25,-86.75,-30,30,96.5,109.5),box(85.75,96.25,-10,10,96.5,110.5))
    outside=diff(added,allowed).volume*1000+diff(removed,allowed).volume*1000
    slots=[]
    for side,xc,y0,y1 in [('Left',-91,-30,30),('Right',91,-10,10)]:
        cavity=box(xc-4.25,xc+4.25,y0,y1,96.5,105)
        walls=[]
        for face in new.faces:
            p=adsk.core.Plane.cast(face.geometry)
            if not p:continue
            bb=gn['bb'](face);lo,hi=bb['min_mm'],bb['max_mm']
            for axis,level in [(0,xc-4.25),(0,xc+4.25),(2,96.5),(2,105)]:
                if abs(lo[axis]-level)<1e-5 and abs(hi[axis]-level)<1e-5 and abs(lo[1]-y0)<1e-5 and abs(hi[1]-y1)<1e-5 and abs(face.area*100-8.5*(y1-y0))<0.001:
                    walls.append(dict(axis=axis,level_mm=level,area_mm2=face.area*100))
        slots.append(dict(side=side,width_mm=8.5,height_mm=8.5,length_mm=y1-y0,cavity_intersection_mm3=inter(new,cavity),walls=walls))
    param_issues=[n for n,v in s['params_before'].items() if not d.allParameters.itemByName(n) or d.allParameters.itemByName(n).expression!=v]
    v=dict(file=fileinfo(doc.dataFile),old_volume_mm3=old.volume*1000,new_volume_mm3=new.volume*1000,
        net_added_volume_mm3=(new.volume-old.volume)*1000,added_mm3=added.volume*1000,removed_mm3=removed.volume*1000,
        changes_outside_slot_regions_mm3=outside,expected_shape_bidirectional_difference_mm3=expected_difference,bbox_unchanged=gn['bb'](old)==gn['bb'](new),slots=slots,
        existing_parameter_changes=param_issues,healthy=all(int(f.healthState)==0 for f in r.features),solid=new.isSolid,originals_unchanged=original_ok())
    v['verified']=abs(v['net_added_volume_mm3']-1974.9375)<0.01 and abs(v['removed_mm3']-170)<0.01 and outside<0.001 and expected_difference<0.001 and v['bbox_unchanged'] and not param_issues and v['healthy'] and v['solid'] and v['originals_unchanged'] and all(x['cavity_intersection_mm3']<0.001 and len(x['walls'])==4 for x in slots)
    write('part_verification.json',v);assert v['verified'],v
def export_and_save():
    s=state();verify_part();d=des(s['part']);ex=d.exportManager
    assert ex.execute(ex.createFusionArchiveExportOptions(str(OUT/'Bar_V3_Rectangular_Rail_Slots.f3d')))
    op=ex.createSTLExportOptions(d.rootComponent,str(OUT/'Bar_V3_Rectangular_Rail_Slots.stl'));op.isBinaryFormat=True;op.sendToPrintUtility=False
    op.unitType=adsk.fusion.DistanceUnits.MillimeterDistanceUnits;op.meshRefinement=adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
    assert ex.execute(op)
    s['new_body']=adsk.fusion.TemporaryBRepManager.get().copy(d.rootComponent.bRepBodies.item(0))
    assert s['part'].save('Replace both triangular guide-rail passages with centred 8.5 x 8.5 mm rectangular slots; preserve 60/20 mm lengths, existing V groove and all other geometry.')
    print('COPIED BAR SAVED AND LOCAL F3D/STL EXPORTED')
def restore_poses():
    s=state();r=des(s['assembly']).rootComponent;current={o.name:o for o in r.allOccurrences};oc=[];ma=[]
    for old in s['before']['occurrences']:
        o=current[old['name']]
        if max(abs(a-b) for a,b in zip(old['transform'],o.transform2.asArray()))<1e-6:continue
        m=adsk.core.Matrix3D.create();assert m.setWithArray(old['transform']);oc.append(o);ma.append(m)
    if oc:assert r.transformOccurrences(oc,ma,False)
def update_assembly():
    s=state();doc=s['assembly'];doc.activate();assert doc.dataFile.id==ASM and doc.dataFile.parentFolder.id==FOLDER
    f=adsk.core.Application.get().data.findFileById(s['bar_file'].id).latestVersion
    assert f.versionNumber==s['part_before']['file']['version']+1 and f.isComplete
    ref=next(x for x in doc.documentReferences if x.dataFile.id==f.id)
    ref.version=f.versionNumber;s['new_version']=f.versionNumber
    repair_slot_constraints()
    restore_poses();verify_assembly()
    print('COPY ASSEMBLY UPDATED; OTHER COMPONENTS PRESERVED')
def repair_slot_constraints():
    s=state();d=des(s['assembly']);r=d.rootComponent
    for name,xc in [('约束 25',91),('约束 26',-91),('约束 27',-91)]:
        c=next(c for c in r.allAssemblyConstraints if c.name==name)
        matches=[]
        # Resolve the correct assembly-owned definition before rolling the parent timeline.
        bar_current=next(o for o in r.allOccurrences if o.name=='Bar V3:1')
        for face in bar_current.component.bRepBodies.item(0).faces:
            b=gn['bb'](face);lo,hi=b['min_mm'],b['max_mm']
            if name=='约束 27':
                hit=abs(lo[0]+86.75)<1e-5 and abs(hi[0]+86.75)<1e-5 and abs(face.area*100-510)<0.001
            else:
                hit=abs(lo[2]-96.5)<1e-5 and abs(hi[2]-96.5)<1e-5 and abs((lo[0]+hi[0])/2-xc)<1e-5
            if hit:matches.append(face)
        assert len(matches)==1,(name,len(matches))
        proxy=matches[0].createForAssemblyContext(bar_current);assert proxy and proxy.isValid
        write('repair_stage.json',dict(constraint=name,stage='native face located'))
        try:
            assert c.timelineObject.rollTo(True)
            bar=next(o for o in r.allOccurrences if o.name=='Bar V3:1')
            assert bar.documentReference.version==2
            write('repair_stage.json',dict(constraint=name,stage='rolled before constraint',reference_version=bar.documentReference.version))
            assert proxy.isValid
            gr=adsk.fusion.GeometricRelationship.cast(c.geometricRelationships.item(0));assert gr
            write('repair_stage.json',dict(constraint=name,stage='proxy and relationship valid'))
            if name=='约束 27':gr.entityTwo=proxy
            else:
                gr.entityOne=proxy
                gr.offsetOrAngle.expression='0.25 mm'
            write('repair_stage.json',dict(constraint=name,stage='relationship repaired'))
        finally:d.timeline.moveToEnd()
    old=next(o for o in s['before']['occurrences'] if o['name']=='Bar V3:1')
    bar=next(o for o in r.allOccurrences if o.name=='Bar V3:1')
    dz=(bar.transform2.asArray()[11]-old['transform'][11])*10
    if abs(dz)>1e-5:
        d.allParameters.itemByName('d27').expression='-0.25 mm';d.allParameters.itemByName('d28').expression='-0.25 mm'
        assert d.computeAll()
        dz=(bar.transform2.asArray()[11]-old['transform'][11])*10
    write('slot_constraint_offsets.json',dict(d27=d.allParameters.itemByName('d27').expression,d28=d.allParameters.itemByName('d28').expression,bar_z_change_mm=dz))
    assert abs(dz)<1e-5,dz
def verify_assembly():
    s=state();doc=s['assembly'];d=des(doc);r=d.rootComponent;after=snapshot(doc);cur={o['name']:o for o in after['occurrences']};issues=[]
    assert set(cur)=={o['name'] for o in s['before']['occurrences']}
    for old in s['before']['occurrences']:
        new=cur[old['name']]
        if max(abs(a-b) for a,b in zip(old['transform'],new['transform']))>1e-6:issues.append([old['name'],'pose'])
        if old['name']=='Bar V3:1':
            if new['reference']['version']!=s['new_version']:issues.append([old['name'],'version'])
        else:
            for key in ['bodies','features','sketches','reference']:
                if old.get(key)!=new.get(key):issues.append([old['name'],key])
    cs=[dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in r.allAssemblyConstraints]
    if {c['name']:(c['health'],c['suppressed']) for c in cs}!={c['name']:(c['health'],c['suppressed']) for c in s['constraints_before']}:issues.append(['constraints','changed'])
    bs={o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in r.allOccurrences}
    bar=bs['Bar V3:1'][0];oldbar=s['before_bodies']['Bar V3:1'][0];contacts=[]
    barocc=next(o for o in r.allOccurrences if o.name=='Bar V3:1');inv=barocc.transform2.copy();assert inv.invert();gaps=[]
    for name,xc in [('Guide Rail:1',91),('Guide Rail:2',-91)]:
        rail=world(bs[name][0],inv);bb=gn['bb'](rail);lo,hi=bb['min_mm'],bb['max_mm']
        g=[lo[0]-(xc-4.25),(xc+4.25)-hi[0],lo[2]-96.5,105-hi[2]]
        gaps.append(dict(rail=name,left_right_bottom_top_mm=g))
        if max(abs(x-0.25) for x in g)>1e-5:issues.append([name,'clearance'])
    for n,bb in bs.items():
        if n=='Bar V3:1':continue
        a=sum(inter(bar,b) for b in bb);b=sum(inter(oldbar,x) for x in s['before_bodies'][n])
        contacts.append(dict(other=n,before_mm3=b,after_mm3=a))
        if a>b+0.001:issues.append([n,'new bar interference'])
    offsets={n:d.allParameters.itemByName(n).expression for n in ['d39','d40','d41','d29'] if d.allParameters.itemByName(n)}
    joints=[dict(name=j.name,valid=j.isValid,suppressed=j.isSuppressed,motion=int(j.jointMotion.jointType)) for j in r.asBuiltJoints]
    if len(joints)!=1 or not all(j['valid'] and not j['suppressed'] and j['motion']==0 for j in joints):issues.append(['spacer joint','changed'])
    v=dict(issues=issues,contacts=contacts,rail_clearances=gaps,slot_and_rack_offsets=offsets,constraints=cs,spacer_joint=joints,originals_unchanged=original_ok(),all_references_in_copy_folder=all(x['folder_id']==FOLDER for x in after['references']))
    v['verified']=not issues and v['originals_unchanged'] and v['all_references_in_copy_folder']
    write('assembly_verification.json',v);assert v['verified'],v
def save_assembly():
    s=state();verify_assembly();d=des(s['assembly'])
    if d.snapshots.hasPendingSnapshot:
        snap=d.snapshots.add();assert snap;snap.name='Preserve assembly pose after rail slot update'
    assert d.computeAll();verify_assembly()
    s['saved_assembly_version']=s['assembly'].dataFile.versionNumber+1
    assert s['assembly'].save('Update copied Bar V3 to rectangular guide rail slots; preserve existing assembly positions, 5 mm plate and 4 mm rack spacer.')
    print('VERIFIED COPIED ASSEMBLY SAVE REQUESTED')
def motion():
    s=state();doc=s['assembly'];before=snapshot(doc);r=des(doc).rootComponent
    bs={o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in r.allOccurrences}
    fixed=[n for n in bs if not n.startswith(('Bar V3:','Rack:','Pololu ','Pen Holder','Pen:','Rack Bar Spacer'))]
    rows=[];increases=[]
    for dy in range(-65,66,5):
        m=adsk.core.Matrix3D.create();m.translation=adsk.core.Vector3D.create(0,dy/10,0)
        new=world(bs['Bar V3:1'][0],m);old=world(s['before_bodies']['Bar V3:1'][0],m);contacts=[]
        for n in fixed:
            a=sum(inter(new,b) for b in bs[n]);b=sum(inter(old,b) for b in s['before_bodies'][n])
            if max(a,b)>0.001:contacts.append(dict(other=n,before_mm3=b,after_mm3=a))
            if a>b+0.001:increases.append(dict(travel_mm=dy,other=n,before_mm3=b,after_mm3=a))
        rows.append(dict(travel_mm=dy,contacts=contacts))
    out=dict(method='Temporary bar BRep translation +/-65 mm in 5 mm steps. Compare all fixed parts with the original bar; static interfaces to the moving group checked separately. Discrete samples only; not physical or continuous validation.',samples=rows,new_or_increased_collisions=increases,verified=not increases)
    write('motion_verification.json',out);assert out['verified'],out
    assert snapshot(doc)==before
    print('BAR TRAVEL SAMPLES PASSED WITHOUT NEW OR INCREASED INTERFERENCE')
def reopen():
    s=state();app=adsk.core.Application.get();doc=s['assembly'];f=doc.dataFile.latestVersion
    assert f.versionNumber==s['saved_assembly_version'] and f.isComplete and not doc.isModified
    assert doc.close(False);s['assembly']=app.documents.open(f,True);assert s['assembly']
    verify_assembly();after=snapshot(s['assembly']);assert not after['modified']
    bar=next(o for o in des(s['assembly']).rootComponent.allOccurrences if o.name=='Bar V3:1')
    b=bar.component.bRepBodies.item(0)
    assert diff(b,s['new_body']).volume*1000+diff(s['new_body'],b).volume*1000<0.001
    write('reopened.json',dict(file=fileinfo(s['assembly'].dataFile),bar=fileinfo(bar.documentReference.dataFile),snapshot=after,verified=True))
    print('SAVED COPIED ASSEMBLY REOPENED AND VERIFIED; ORIGINALS UNCHANGED')
def preview():
    s=state();assert json.loads((OUT/'reopened.json').read_text())['verified']
    s['part'].activate();app=adsk.core.Application.get();app.activeViewport.fit();adsk.doEvents()
    assert app.activeViewport.saveAsImageFile(str(OUT/'Bar_V3_Rectangular_Rail_Slots.png'),1600,900)
    assert not s['part'].isModified and not s['assembly'].isModified
    write('completion.json',dict(assembly=fileinfo(s['assembly'].dataFile),bar=fileinfo(s['part'].dataFile),verified=True,
        note='Two Fusion crashes during attempts to rebind historical face relationships were recovered from saved v5/v2 copies. Final implementation replaced only the three obsolete slot constraints at timeline end; final v6 save, recompute and reopen checks passed. Earlier last_error.json records a resolved attempt.'))
    print('FINAL RECTANGULAR BAR v2 DISPLAYED; ASSEMBLY v6 VERIFIED AND SAVED')
try:
    if MODE=='open':open_copy()
    elif MODE=='inspect':inspect()
    elif MODE=='recover':recover()
    elif MODE=='replace_constraints':replace_constraints()
    elif MODE=='update_ref_only':update_ref_only()
    elif MODE=='repair':raise RuntimeError('Historical failed method; do not mutate rolled-back face relationships. Use replace_constraints from clean saved v5 instead.')
    elif MODE=='edit':edit()
    elif MODE=='verify_part':verify_part()
    elif MODE=='save_part':export_and_save()
    elif MODE=='update':raise RuntimeError('Historical failed method. Use replace_constraints from clean saved v5 instead.')
    elif MODE=='verify_assembly':verify_assembly()
    elif MODE=='motion':verify_assembly();motion()
    elif MODE=='save_assembly':save_assembly()
    elif MODE=='reopen':reopen()
    elif MODE=='preview':preview()
except Exception:
    write('last_error.json',dict(mode=MODE,error=traceback.format_exc()));print(traceback.format_exc())
