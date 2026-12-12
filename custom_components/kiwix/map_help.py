"""Phone-friendly touches for StreetZim maps, added to their pages in script mode.

StreetZim (github.com/jasontitus/streetzim) draws its own buttons and pop-ups. On a phone the buttons cover the map,
a tapped place's box can open partly off screen, and there is no way to drop a pin. The script below changes only how
the page is shown, inside the same sandbox as the book's own scripts, and does nothing on any other page. It leans on
StreetZim's element names and its `placeSearchPin` function, so a later StreetZim may need it updated.
"""

from __future__ import annotations

SCRIPT = """<script>(function(){
document.addEventListener("DOMContentLoaded",function(){
var gl=window.maplibregl;
if(!gl||!document.getElementById("find-chips")||!document.getElementById("controls"))return;
var small="(max-width: 600px), (max-height: 500px)";
var css=document.createElement("style");
css.textContent=
"#kx-toggle{display:none}"+
"@media "+small+"{"+
"#kx-toggle{display:block}#kx-toggle button{width:44px;height:44px;font-size:20px;line-height:1;color:#333}"+
".maplibregl-ctrl-top-right .maplibregl-ctrl-group:has(.maplibregl-ctrl-zoom-in){display:none}"+
"body:not(.kx-buttons) #find-chips,body:not(.kx-buttons) #controls,"+
"body:not(.kx-buttons) .maplibregl-ctrl-top-right .maplibregl-ctrl:not(#kx-toggle){display:none!important}"+
"body.kx-buttons #controls{top:calc(170px + var(--top-inset,0px))!important;right:10px!important;flex-direction:column!important}"+
".maplibregl-popup{position:fixed!important;left:0!important;right:0!important;bottom:0!important;top:auto!important;"+
"transform:none!important;max-width:none!important;width:auto!important;z-index:2000!important}"+
".maplibregl-popup-tip{display:none}"+
".maplibregl-popup-content{width:auto!important;max-width:none!important;max-height:50vh;overflow:auto;"+
"border-radius:14px 14px 0 0;box-shadow:0 -2px 12px rgba(0,0,0,.35)}"+
".maplibregl-popup-content button.maplibregl-popup-close-button{width:44px;height:44px;font-size:26px;z-index:2}"+
// a long description scrolls; the way to get there stays in sight
".maplibregl-popup-content .pin-popup>div{max-width:none!important}"+
".maplibregl-popup-content .pin-directions{position:sticky;bottom:0;width:100%;min-height:44px;box-shadow:0 -8px 10px -4px rgba(0,0,0,.25)}"+
"}";
document.head.appendChild(css);
// MapLibre focuses a button in a new box, which scrolls a tall one to its end: put it back at the name
new MutationObserver(function(list){
if(!window.matchMedia(small).matches)return;
list.forEach(function(m){m.addedNodes.forEach(function(n){
if(n.nodeType!==1||!n.classList.contains("maplibregl-popup"))return;
setTimeout(function(){var c=n.querySelector(".maplibregl-popup-content");if(c)c.scrollTop=0},50)})})
}).observe(document.getElementById("map"),{childList:true,subtree:true});
var toggle={onAdd:function(){
var box=document.createElement("div");box.id="kx-toggle";box.className="maplibregl-ctrl maplibregl-ctrl-group";
var b=document.createElement("button");b.type="button";b.textContent="\\u2630";b.title="Map buttons";
b.setAttribute("aria-label","Map buttons");b.setAttribute("aria-pressed","false");
b.onclick=function(){b.setAttribute("aria-pressed",String(document.body.classList.toggle("kx-buttons")))};
box.appendChild(b);return box},onRemove:function(){}};
var proto=gl.Map.prototype,add=proto.addControl,done=false;
proto.addControl=function(){
if(!done){done=true;var map=this;add.call(map,toggle,"top-right");pins(map)}
return add.apply(this,arguments)};
function pins(map){
saving(map);
var canvas=map.getCanvasContainer(),timer=null,start=null,began=0,last=0,swallow=0;
function drop(lngLat){
if(Date.now()-last<1000||typeof window.placeSearchPin!=="function")return;
last=Date.now();
window.placeSearchPin(map,lngLat.lat,lngLat.lng,"Dropped pin");
setTimeout(show,300)}
// StreetZim waits for the map to stop moving before opening the pin's box, which may never happen here
function show(){
var m=typeof searchMarker==="undefined"?null:searchMarker;
if(m&&m.getPopup()&&!m.getPopup().isOpen())m.togglePopup()}
function stop(){clearTimeout(timer);timer=null}
canvas.addEventListener("touchstart",function(e){
stop();began=Date.now();
if(e.touches.length!==1||e.target.closest(".maplibregl-marker"))return;
var t=e.touches[0],r=canvas.getBoundingClientRect();
start={x:t.clientX,y:t.clientY};
timer=setTimeout(function(){drop(map.unproject([start.x-r.left,start.y-r.top]))},600)},{passive:true});
canvas.addEventListener("touchmove",function(e){
var t=e.touches[0];
if(timer&&(e.touches.length!==1||Math.abs(t.clientX-start.x)>10||Math.abs(t.clientY-start.y)>10))stop()},{passive:true});
canvas.addEventListener("touchcancel",stop);
// the finger lifting after a pin was dropped must not also count as a tap: StreetZim would close the pin's box again
canvas.addEventListener("touchend",function(e){
stop();
if(last<began)return;
began=last+1;swallow=Date.now()+700;e.preventDefault();setTimeout(show,50)},{passive:false});
window.addEventListener("click",function(e){
if(Date.now()<swallow&&canvas.contains(e.target))e.stopImmediatePropagation()},true);
map.on("contextmenu",function(e){stop();drop(e.lngLat)})}
// Saved pins live in Home Assistant, out of this page's reach: it asks the panel to save one, and is handed only
// the ones the person chooses to see.
function saving(map){
var panel=window.parent,plain=window._szPlacePopupDOM,shown=[];
if(panel===window||typeof plain!=="function")return;
function tell(m){m.kiwix=1;panel.postMessage(m,"*")}
// the list of saved pins is the panel's: this button only asks for it to be opened
map.addControl({onAdd:function(){
var box=document.createElement("div");box.id="kx-pins";box.className="maplibregl-ctrl maplibregl-ctrl-group";
var b=document.createElement("button");b.type="button";b.textContent="\\ud83d\\udccd";b.title="Saved pins";
b.setAttribute("aria-label","Saved pins");b.style.cssText="width:44px;height:44px;font-size:20px";
b.onclick=function(){tell({type:"pins-open"})};
box.appendChild(b);return box},onRemove:function(){}},"top-left");
function line(box,text){
var d=document.createElement("div");d.textContent=text;d.style.cssText="font:13px sans-serif;margin:4px 0;overflow-wrap:anywhere";
box.insertBefore(d,box.querySelector(".pin-directions"));return d}
function coords(lat,lon){return Number(lat).toFixed(5)+", "+Number(lon).toFixed(5)}
window._szPlacePopupDOM=function(lat,lon,name){
var box=plain.apply(this,arguments);
line(box,coords(lat,lon)).style.userSelect="text";
var b=document.createElement("button");b.type="button";b.textContent="Save pin";
b.style.cssText="display:block;width:100%;min-height:40px;margin:6px 0;border:1px solid #2563eb;border-radius:6px;background:transparent;color:#2563eb;font-weight:600;cursor:pointer";
b.onclick=function(){tell({type:"pin-save",lat:lat,lon:lon,name:name==="Dropped pin"?"":String(name||"")})};
box.insertBefore(b,box.querySelector(".pin-directions"));
return box};
window.addEventListener("message",function(e){
var m=e.data;
if(e.source!==panel||!m||m.kiwix!==1||m.type!=="show-pins")return;
shown.forEach(function(x){x.remove()});
var bounds=new gl.LngLatBounds();
shown=m.pins.map(function(p){
var box=plain(p.lat,p.lon,p.name);
if(p.note)line(box,p.note);
line(box,coords(p.lat,p.lon)).style.userSelect="text";
var popup=new gl.Popup({offset:28,maxWidth:"320px",closeOnClick:false}).setDOMContent(box);
bounds.extend([p.lon,p.lat]);
return new gl.Marker({color:"#2563eb"}).setLngLat([p.lon,p.lat]).setPopup(popup).addTo(map)});
document.querySelectorAll(".maplibregl-popup-close-button").forEach(function(b){b.click()});
if(shown.length===1){map.jumpTo({center:[m.pins[0].lon,m.pins[0].lat],zoom:Math.max(map.getZoom(),14)});shown[0].togglePopup()}
else if(shown.length)map.fitBounds(bounds,{padding:60,maxZoom:14,animate:false})})}
});
})();</script>"""
