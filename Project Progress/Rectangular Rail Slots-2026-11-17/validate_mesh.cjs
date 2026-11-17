const fs=require('fs'),path=require('path'),crypto=require('crypto');
const folder=__dirname,file=path.join(folder,'Bar_V3_Rectangular_Rail_Slots.stl');
const data=fs.readFileSync(file),count=data.readUInt32LE(80);
if(data.length!==84+50*count)throw Error('Unexpected binary STL size');
const tris=[],verts=[],vertexMap=new Map(),edges=new Map(),seen=new Set(),parent=[];
const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
let volume=0,degenerate=0,duplicate=0;
const sub=(a,b)=>a.map((x,i)=>x-b[i]);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const area=p=>{let a=0;for(let i=1;i+1<p.length;i++)a+=Math.hypot(...cross(sub(p[i],p[0]),sub(p[i+1],p[0])))/2;return a;};
function find(a){while(parent[a]!==a){parent[a]=parent[parent[a]];a=parent[a];}return a;}
function union(a,b){a=find(a);b=find(b);if(a!==b)parent[b]=a;}
for(let i=0;i<count;i++){
  parent[i]=i;const tri=[],ids=[];
  for(let j=0;j<3;j++){
    const p=[0,1,2].map(k=>data.readFloatLE(84+i*50+12+j*12+k*4));
    if(!p.every(Number.isFinite))throw Error('Nonfinite vertex');
    p.forEach((v,k)=>{min[k]=Math.min(min[k],v);max[k]=Math.max(max[k],v);});
    const key=p.join(',');if(!vertexMap.has(key)){vertexMap.set(key,verts.length);verts.push(p);}ids.push(vertexMap.get(key));tri.push(p);
  }
  tris.push(tri);volume+=dot(tri[0],cross(tri[1],tri[2]))/6;
  if(area(tri)<1e-10)degenerate++;
  const tkey=ids.slice().sort((a,b)=>a-b).join(',');if(seen.has(tkey))duplicate++;seen.add(tkey);
  for(let j=0;j<3;j++){
    const a=ids[j],b=ids[(j+1)%3],key=Math.min(a,b)+','+Math.max(a,b);
    if(!edges.has(key))edges.set(key,[]);edges.get(key).push({tri:i,dir:a<b?1:-1});
  }
}
let boundary=0,nonmanifold=0,winding=0;
for(const list of edges.values()){
  if(list.length===1)boundary++;if(list.length>2)nonmanifold++;
  if(list.length===2&&list[0].dir===list[1].dir)winding++;
  for(let i=1;i<list.length;i++)union(list[0].tri,list[i].tri);
}
function clip(poly,axis,value,greater){
  if(!poly.length)return [];const result=[];
  for(let i=0;i<poly.length;i++){
    const a=poly[i],b=poly[(i+1)%poly.length],da=(a[axis]-value)*(greater?1:-1),db=(b[axis]-value)*(greater?1:-1);
    if(da>=0)result.push(a);
    if((da>=0)!==(db>=0)){const t=da/(da-db);result.push(a.map((x,k)=>x+t*(b[k]-x)));}
  }return result;
}
function clipped(tri,bounds){let p=tri;for(const [axis,lo,hi] of bounds){p=clip(p,axis,lo,true);p=clip(p,axis,hi,false);}return p;}
const slots=[];
for(const [side,x0,x1,y0,y1] of [['Left',-95.25,-86.75,-30,30],['Right',86.75,95.25,-10,10]]){
  const z0=96.5,z1=105,walls=[];
  for(const [axis,level] of [[0,x0],[0,x1],[2,z0],[2,z1]]){
    const selected=tris.filter(t=>t.every(p=>Math.abs(p[axis]-level)<1e-6));
    let total=0,nonzero=0;
    for(const t of selected){const a=area(clipped(t,[[0,x0,x1],[1,y0,y1],[2,z0,z1]]));if(a>1e-9){total+=a;nonzero++;}}
    walls.push({axis,level_mm:level,area_mm2:total,triangles:nonzero,expected_area_mm2:8.5*(y1-y0),passed:Math.abs(total-8.5*(y1-y0))<1e-6});
  }
  const endAreas=[y0,y1].map(y=>({y_mm:y,cap_area_mm2:tris.filter(t=>t.every(p=>Math.abs(p[1]-y)<1e-6)).reduce((s,t)=>s+area(clipped(t,[[0,x0,x1],[2,z0,z1]])),0)}));
  let interiorSurfaceArea=0;
  for(const tri of tris)interiorSurfaceArea+=area(clipped(tri,[[0,x0+1e-4,x1-1e-4],[1,y0+1e-4,y1-1e-4],[2,z0+1e-4,z1-1e-4]]));
  slots.push({side,width_mm:x1-x0,height_mm:z1-z0,through_y_mm:[y0,y1],walls,end_opening_tests:endAreas,interior_surface_area_mm2:interiorSurfaceArea,passed:walls.every(w=>w.passed)&&endAreas.every(e=>e.cap_area_mm2<1e-6)&&interiorSurfaceArea<1e-6});
}
const expectedMin=[-98.25,-30,94.25],expectedMax=[110,30,112],expectedVolume=62578.209572181164;
const components=new Set(parent.map((_,i)=>find(i))).size;
const topologyPassed=boundary===0&&nonmanifold===0&&winding===0&&degenerate===0&&duplicate===0&&components===1&&volume>0;
const bboxPassed=min.every((v,i)=>Math.abs(v-expectedMin[i])<1e-5)&&max.every((v,i)=>Math.abs(v-expectedMax[i])<1e-5);
const volumeError=volume-expectedVolume,relativeError=volumeError/expectedVolume;
const result={file,sha256:crypto.createHash('sha256').update(data).digest('hex'),method:'Independent binary STL parsing, edge topology, planar area clipping, empty-channel surface clipping; no CAD/API access.',triangles:count,vertices:verts.length,edges:edges.size,components,boundary_edges:boundary,nonmanifold_edges:nonmanifold,winding_mismatches:winding,degenerate_triangles:degenerate,duplicate_triangles:duplicate,min_mm:min,max_mm:max,bbox_passed:bboxPassed,signed_volume_mm3:volume,expected_cad_volume_mm3:expectedVolume,volume_error_mm3:volumeError,volume_relative_error:relativeError,volume_passed:Math.abs(relativeError)<0.001,topology_passed:topologyPassed,slots,passed:topologyPassed&&bboxPassed&&Math.abs(relativeError)<0.001&&slots.every(s=>s.passed)};
fs.writeFileSync(path.join(folder,'mesh_validation.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify(result,null,2));if(!result.passed)process.exitCode=1;
