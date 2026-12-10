globalThis.__roHeadless=true;
globalThis.window=globalThis;
globalThis.addEventListener=()=>{};globalThis.removeEventListener=()=>{};globalThis.dispatchEvent=()=>true;
globalThis.setInterval=()=>0;globalThis.requestAnimationFrame=()=>0;globalThis.cancelAnimationFrame=()=>{};
globalThis.matchMedia=()=>({matches:false,addEventListener(){}});
globalThis.localStorage={getItem(){return null},setItem(){},removeItem(){}};globalThis.sessionStorage=globalThis.localStorage;
const dom={relList:{supports:()=>true},style:{setProperty(){}},classList:{contains:()=>false,add(){},remove(){},toggle(){}},append(){},prepend(){},appendChild(x){return x},addEventListener(){},removeEventListener(){},setAttribute(){},remove(){},getBoundingClientRect(){return {left:0,top:0,width:1280,height:720}},querySelectorAll(){return []},querySelector(){return this},getContext(){return null},innerHTML:'',textContent:''};
const gradient={addColorStop(){}};
const context=new Proxy({createRadialGradient:()=>gradient,createLinearGradient:()=>gradient,measureText:t=>({width:String(t).length*8}),getImageData:(x,y,w,h)=>({data:new Uint8ClampedArray(w*h*4),width:w,height:h})},{get:(o,k)=>k in o?o[k]:()=>{},set:(o,k,v)=>(o[k]=v,true)});
// PixiJS picks the parser for a texture resource by type.  The canvas
// parser is chosen with `resource instanceof HTMLCanvasElement`, so the
// headless canvas has to be a real instance of that class.  Without it
// every canvas-backed texture (the buff aura ring, the hit sparks, the
// light shafts) fails with "Could not find a source type for resource:
// [object Object]" the moment the tower reaches the first buff.
class HTMLCanvasElement{
  constructor(){this.width=300;this.height=150;}
  getContext(){return context;}
  toDataURL(){return 'data:image/png;base64,';}
}
globalThis.HTMLCanvasElement=HTMLCanvasElement;
const createElement=tag=>{if(tag==='canvas'){const element=new HTMLCanvasElement();Object.assign(element,dom);element.tagName='CANVAS';element.nodeName='CANVAS';element.width=1;element.height=1;element.getContext=()=>context;return element;}const element=Object.create(dom);element.tagName=String(tag).toUpperCase();element.nodeName=element.tagName;return element;};
globalThis.document={createElement,documentElement:{style:{}},querySelectorAll:()=>[],querySelector:()=>null,addEventListener(){},removeEventListener(){},hasFocus:()=>true,body:Object.create(dom),getElementById:()=>Object.create(dom)};
globalThis.location={href:'http://localhost/',hostname:'localhost',search:'',origin:'http://localhost'};
Object.defineProperty(globalThis,'navigator',{value:{userAgent:'node',platform:'Linux',hardwareConcurrency:2},configurable:true});
