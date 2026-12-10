(async()=>{
 const r=await fetch('/api/language',{cache:'no-store'});
 if(!r.ok)return;
 const {language,strings}=await r.json();
 document.documentElement.lang=language;
 const select=document.querySelector('#pepis-language');
 if(select){
  select.value=language;
  select.addEventListener('change',async()=>{
   const saved=await fetch('/api/language',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({language:select.value})});
   if(saved.ok)location.reload();else select.value=language;
  });
 }
 if(language==='it')return;
 const nativeConfirm=window.confirm.bind(window);
 window.confirm=message=>nativeConfirm(translate(String(message)));
 function translate(s){
  const key=s.trim();if(!key)return s;
  if(Object.hasOwn(strings,key))return s.replace(key,strings[key]);
  for(const sep of [' · ',': ',' / ','  ']){
   if(key.includes(sep))return key.split(sep).map(p=>Object.hasOwn(strings,p)?strings[p]:p).join(sep);
  }
  return s;
 }
 const applied=new WeakMap();
 function walk(node){
  if(node.nodeType===3){
   if(node.parentElement?.closest('script,style,svg,textarea,[translate=no],option[data-user],.channel-result,.shortcut-head,.bouquet,.name,#ssid'))return;
   if(applied.get(node)===node.nodeValue)return;
   const val=translate(node.nodeValue);
   applied.set(node,val);
   if(val!==node.nodeValue)node.nodeValue=val;
   return;
  }
  if(node.nodeType!==1||['SCRIPT','STYLE','SVG'].includes(node.tagName))return;
  for(const k of ['title','placeholder','aria-label']){
   const v=node.getAttribute(k);if(v && translate(v)!==v)node.setAttribute(k,translate(v));
  }
  for(const child of node.childNodes)walk(child);
 }
 walk(document.documentElement);
 new MutationObserver(list=>{
  for(const record of list){
   if(record.type==='childList')record.addedNodes.forEach(walk);else walk(record.target);
  }
 }).observe(document.body,{subtree:true,childList:true,characterData:true});
})();
