"""Reading books that need JavaScript (maps, simulations, script-built menus).

ZIM content is untrusted, and a script served from Home Assistant's address could act as the signed-in person.
So a book gets scripts only when the person turns them on for it, and then its pages are walled off:

* every response carries `sandbox` in its Content-Security-Policy, so the browser gives the page an opaque origin,
  even when the address is opened outside the panel: no access to Home Assistant's storage, session or pages;
* the policy allows loading only from this book's own token address, so scripts cannot call Home Assistant's API
  or reach other sites (they can still send the frame itself to another address, which tells that site nothing
  about Home Assistant);
* the token serves this one book and nothing else.

Never add `allow-same-origin` here or to the panel's iframe for these pages: together with scripts it undoes all of it.
"""

from __future__ import annotations

import re

from . import map_help

# The address the panel was loaded from, as the browser reports it.
ORIGIN = re.compile(r"https?://(?:[A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?")

SANDBOX = "allow-scripts allow-forms"  # also the panel iframe's sandbox attribute


def headers(origin: str, token: str) -> dict[str, str]:
    """Response headers for a script-mode token. `origin` must match ORIGIN."""
    # 'self' means nothing to an opaque origin, so name the path, with the panel's own scheme: browsers do not let an
    # http:// source with a port number cover https, which left every script and style blocked (a blank page).
    src = f"{origin}/api/kiwix/r/{token}/"
    csp = (
        f"default-src 'none'; script-src {src} 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:; "
        f"style-src {src} 'unsafe-inline'; img-src {src} data: blob:; font-src {src} data:; media-src {src} blob:; "
        f"connect-src {src} data: blob:; worker-src {src} blob:; child-src {src} blob:; frame-src {src} blob:; "
        f"base-uri 'none'; form-action {src}; frame-ancestors {origin}; sandbox {SANDBOX}"
    )
    return {
        "Content-Security-Policy": csp,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "private, max-age=3600",
        # the page's origin is opaque, so its own fetches and fonts count as cross-origin
        "Access-Control-Allow-Origin": "*",
    }


# Runs before the book's own scripts. It stands in for storage, which an opaque origin is refused (and many
# books crash without), makes service workers look unsupported (merely asking for one throws here, which left
# an error box over StreetZim maps), and tells the panel which page is showing, because the panel cannot look inside.
BRIDGE = """<script>(function(){
function store(){var m=new Map();return{getItem:function(k){k=String(k);return m.has(k)?m.get(k):null},
setItem:function(k,v){m.set(String(k),String(v))},removeItem:function(k){m.delete(String(k))},clear:function(){m.clear()},
key:function(i){return Array.from(m.keys())[i]||null},get length(){return m.size}}}
["localStorage","sessionStorage"].forEach(function(n){try{void window[n]}catch(e){try{Object.defineProperty(window,n,{configurable:true,value:store()})}catch(x){}}});
try{void navigator.serviceWorker}catch(e){try{delete Navigator.prototype.serviceWorker}catch(x){}}
try{void document.cookie}catch(e){try{Object.defineProperty(document,"cookie",{configurable:true,get:function(){return""},set:function(){}})}catch(x){}}
if(window.parent===window)return;
function send(m){m.kiwix=1;window.parent.postMessage(m,"*")}
try{var g=navigator.geolocation;if(g){["getCurrentPosition","watchPosition"].forEach(function(n){var f=g[n];
g[n]=function(ok,err,opts){return f.call(g,ok,function(e){if(e&&e.code===1)send({type:"wants-location"});if(err)err(e)},opts)}})}}catch(e){}
function page(){send({type:"page",path:location.pathname,title:document.title})}
["DOMContentLoaded","load","hashchange","popstate"].forEach(function(n){window.addEventListener(n,page)});
window.addEventListener("keydown",function(e){var t=(e.target&&e.target.tagName)||"";
if((e.altKey&&(e.key==="ArrowLeft"||e.key==="ArrowRight"))||(e.key==="/"&&!e.ctrlKey&&!e.metaKey&&t!=="INPUT"&&t!=="TEXTAREA")){e.preventDefault();send({type:"key",key:e.key,alt:e.altKey})}},true);
window.addEventListener("click",function(e){var a=e.target&&e.target.closest&&e.target.closest("a[href]");
if(a&&/^https?:$/.test(a.protocol)&&a.host!==location.host){e.preventDefault();send({type:"external",url:a.href})}},true);
})();</script>"""

_HEAD = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_DOCTYPE = re.compile(r"^\s*<!doctype[^>]*>", re.IGNORECASE)


def add_bridge(html: bytes) -> bytes:
    """Put the bridge ahead of everything else in the page."""
    head = _HEAD.search(text := html.decode("utf-8", "surrogateescape")) or _DOCTYPE.search(text)
    at = head.end() if head else 0
    return (text[:at] + BRIDGE + map_help.SCRIPT + text[at:]).encode("utf-8", "surrogateescape")
