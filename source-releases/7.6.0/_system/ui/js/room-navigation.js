import {nav} from "./lib.js";
import {loadModules} from "./module-registry.js";
import {optionalUiEnabled} from "./picker.js";
let nextRoom="", tunnelRequested=false;
export function takeTunnelRequest(){
  const requested=tunnelRequested;
  tunnelRequested=false;
  return requested;
}
export function openHomeTunnel(){
  // Route changes and lazy loading have no fixed duration. Consume the request
  // in the mounted Home view, or on its next mount, without a timer race.
  tunnelRequested=true;
  nav("/");
  window.dispatchEvent(new Event("hub-open-tunnel"));
}
export function revealTunnel(card){
  const heading=card?.querySelector(".home-card-head");
  if(!heading)return;
  const rect=heading.getBoundingClientRect();
  if(rect.top<0 || rect.bottom>innerHeight-130)
    heading.scrollIntoView({block:"start",inline:"nearest",behavior:"instant"});
}
export function takeRoomFocus(){const id=nextRoom;nextRoom="";return id||null}
export function openRoomChat(id) {
  nextRoom=typeof id==="string"?id:"";
  if(location.hash==="#/rooms")window.dispatchEvent(new Event("hub-room-open"));
  else nav("/rooms");
}

// Only an explicit control click may request the optional dialog.
export async function showAccess(guide=false){
 const snap=await loadModules();
 if(!optionalUiEnabled(snap,"rooms"))return;
 try{const mod=await import("./agent-access.js");mod.showAccess(guide);}catch{/* actual package unavailable */}
}
