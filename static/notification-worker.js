'use strict';
// No fetch interception, caching, mailbox credentials or push subscriptions.
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
self.addEventListener('notificationclick',event=>{
  event.notification.close();
  const {uid,mid}=event.notification.data||{};
  if(!Number.isSafeInteger(uid)||uid<=0||!Number.isSafeInteger(mid)||mid<=0)return;
  event.waitUntil((async()=>{
    const tabs=await self.clients.matchAll({type:'window',includeUncontrolled:true});
    const tab=tabs.find(c=>new URL(c.url).origin===self.location.origin&&new URL(c.url).pathname==='/');
    if(tab){
      await tab.focus();tab.postMessage({kind:'open-mail',uid,mid});return;
    }
    await self.clients.openWindow('/?mail='+mid+'&account='+uid);
  })());
});
