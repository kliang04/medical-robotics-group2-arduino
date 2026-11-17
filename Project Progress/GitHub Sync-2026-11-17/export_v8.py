"""Read-only exports of the saved V3 Redone assembly for the requested GitHub archive."""
import adsk.core, adsk.fusion, json, traceback, hashlib
from pathlib import Path
OUT=Path(__file__).resolve().parent
PROJECT=OUT.parent.parent
DEST=PROJECT/'CAD_Models'/'redone'/'Medical-Robot-V3-Redone'/'2026-11-17'
DEST.mkdir(parents=True,exist_ok=True)
p=OUT.parent/'Manual Zero-2026-11-17'/'manual_zero.py'
h={'__file__':str(p),'MODE':None}
exec(compile(p.read_text(encoding='utf-8'),str(p),'exec'),h)
app=adsk.core.Application.get()
docs=[]
for d in app.documents:
    try:
        if d.dataFile and d.dataFile.id==h['ASM']:docs.append(d)
    except RuntimeError:pass
assert len(docs)==1
doc=docs[0];assert doc.dataFile.versionNumber==8 and doc.dataFile.parentFolder.id==h['FOLDER'] and not doc.isModified
before=h['snapshot'](doc)
src=next(f for f in doc.dataFile.parentProject.rootFolder.dataFolders if f.id==h['SOURCE'])
source_before=h['source_files'](app,src)
d=h['des'](doc);result=dict(assembly=h['fileinfo'](doc.dataFile),references=before['references'],exports=[],errors=[])
try:
    for kind,name,create in [
        ('fusion_archive','Assembled_Robot_V3_Redone_v8.f3z',d.exportManager.createFusionArchiveExportOptions),
        ('step','Assembled_Robot_V3_Redone_v8.step',d.exportManager.createSTEPExportOptions)]:
        try:
            path=DEST/name;assert not path.exists(),str(path)
            assert d.exportManager.execute(create(str(path)))
            assert path.is_file() and path.stat().st_size>0
            result['exports'].append(dict(kind=kind,path=path.relative_to(PROJECT).as_posix(),bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        except Exception:
            result['errors'].append(dict(kind=kind,traceback=traceback.format_exc()))
    assert h['snapshot'](doc)==before
    assert h['source_files'](app,src)==source_before
    result.update(cad_unchanged=True,originals_unchanged=True,original_files_count=len(source_before))
finally:
    (OUT/'export_result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print('V8 READ-ONLY EXPORTS:',[x['kind'] for x in result['exports']],'ERRORS:',len(result['errors']))
