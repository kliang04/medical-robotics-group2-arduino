"""Read-only inspection of the currently open Fusion assembly; no save or edit."""
import adsk.core, adsk.fusion
import json, traceback, datetime
from pathlib import Path

OUT = Path(__file__).resolve().parent
def pt(p): return [round(v*10,6) for v in (p.x,p.y,p.z)]
def bb(o): return dict(min_mm=pt(o.boundingBox.minPoint), max_mm=pt(o.boundingBox.maxPoint))
def df(d):
    return {k:getattr(d,k,None) for k in ('name','id','versionNumber')} if d else None
def body(b, detail=False):
    d=dict(name=b.name,bbox=bb(b),volume_mm3=b.volume*1000,solid=b.isSolid)
    if not detail:return d
    d['faces']=[]
    for i,f in enumerate(b.faces):
        g=f.geometry
        a=dict(index=i,type=g.objectType,area_mm2=f.area*100,bbox=bb(f))
        p=adsk.core.Plane.cast(g)
        c=adsk.core.Cylinder.cast(g)
        if p:a.update(origin_mm=pt(p.origin),normal=[p.normal.x,p.normal.y,p.normal.z])
        if c:a.update(origin_mm=pt(c.origin),axis=[c.axis.x,c.axis.y,c.axis.z],radius_mm=c.radius*10)
        a['edges']=[]
        for e in f.edges:
            q=dict(type=e.geometry.objectType,length_mm=e.length*10)
            if e.startVertex:q['start_mm']=pt(e.startVertex.geometry)
            if e.endVertex:q['end_mm']=pt(e.endVertex.geometry)
            a['edges'].append(q)
        d['faces'].append(a)
    return d

def main():
    app=adsk.core.Application.get()
    des=adsk.fusion.Design.cast(app.activeProduct)
    doc=app.activeDocument
    assert 'Assembled Robot V3' in doc.name,doc.name
    report=dict(captured_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),document=doc.name,
        modified_before=doc.isModified,datafile=df(doc.dataFile),occurrences=[],joints=[],parameters=[])
    for o in des.rootComponent.allOccurrences:
        comp=o.component
        detail=any(x in comp.name.lower() for x in ('plate','bar','rack','pinion','guide','holder','case','stand'))
        od=dict(name=o.name,path=o.fullPathName,component=comp.name,bbox=bb(o),transform_cm=list(o.transform2.asArray()),
                local_bodies=[body(b,detail) for b in comp.bRepBodies],world_bodies=[body(b) for b in o.bRepBodies],features=[])
        try:od['reference']=df(o.documentReference.dataFile)
        except:pass
        for f in comp.features:
            fd=dict(name=f.name,type=f.objectType)
            try:fd.update(health=int(f.healthState),message=f.errorOrWarningMessage)
            except:pass
            try:fd['distance_cm']=f.extentOne.distance.value
            except:pass
            od['features'].append(fd)
        report['occurrences'].append(od)
    for j in des.rootComponent.joints:
        jd=dict(name=j.name,type=j.jointMotion.objectType)
        for k in ('occurrenceOne','occurrenceTwo'):
            try:jd[k]=getattr(j,k).name
            except:pass
        for k in ('slideValue','rotationValue'):
            try:jd[k]=getattr(j.jointMotion,k)
            except:pass
        for k in ('slideLimits','rotationLimits'):
            try:
                v=getattr(j.jointMotion,k)
                jd[k]={n:getattr(v,n) for n in ('isMinimumValueEnabled','isMaximumValueEnabled','minimumValue','maximumValue')}
            except:pass
        report['joints'].append(jd)
    for p in des.allParameters:
        report['parameters'].append(dict(name=p.name,expression=p.expression,unit=p.unit))
    report['modified_after']=doc.isModified
    (OUT/'current_design_inspection.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('READ-ONLY INSPECTION COMPLETE',str(OUT))
try:main()
except:print(traceback.format_exc())
