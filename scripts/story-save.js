// Server-offered quest rewards remain previews until the normal save commits.
function localStoryRewards(character,stage) {
  if(!se||Tt())return null;
  const meta=Wt(se.id),offer=meta.storyOffer;
  return offer?.run===meta.run&&offer.stage===stage&&offer.char===character.id
    ?structuredClone(offer.offers):null;
}
function localCaptureStoryOffer(account,body,reply) {
  if(!account||se!==account||!St[body?.stage]?.story)return;
  if(reply.storyOffersVersion!==1||!Array.isArray(reply.storyOffers))throw new Ot(503,{error:'storyVersion'});
  const meta=Wt(account.id);
  if(body.key&&meta.runKey!==body.key)return;
  Ua(account.id,{...meta,storyOffer:{run:reply.run,stage:body.stage,char:body.char,offers:reply.storyOffers}});
}
function localStorySent(submitted,reply) {
  if(!Array.isArray(reply.storyItems)||!reply.storyItems.length)return JSON.stringify(submitted);
  const items=new Map(reply.storyItems.map(item=>[item.uid,item]));
  const original=new Map(JSON.parse(submitted['account.v1']).inventory.map(item=>[item.uid,item]));
  const replace=(doc,preserveEdits=false)=>{
    const next={...doc},account=JSON.parse(next['account.v1']);
    account.inventory=account.inventory.map(item=>{
      if(!items.has(item.uid))return item;
      const confirmed=structuredClone(items.get(item.uid)),before=original.get(item.uid)??{};
      if(preserveEdits)for(const field of ['isNew','safe'])if(item[field]!==before[field]){
        if(Object.hasOwn(item,field))confirmed[field]=item[field];else delete confirmed[field];
      }
      return confirmed;
    });
    next['account.v1']=JSON.stringify(account);return next;
  };
  // Preserve unrelated edits made while a legacy reward was being confirmed.
  Fu(replace(Wc(),true));
  return JSON.stringify(replace(submitted));
}
