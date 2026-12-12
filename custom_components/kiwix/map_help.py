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
});
})();</script>"""
