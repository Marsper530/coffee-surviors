'use strict';
const key=location.hash.slice(1);history.replaceState(null,'',location.pathname);
const $=id=>document.getElementById(id);let archive=null,wid=null,busy=false,previewGeneration=0;
if(/Mac/i.test(navigator.platform))document.querySelector('#export-title').parentElement.querySelector('kbd').textContent='⌘';
const jobs={swordsman:'劍士',mage:'魔法師',archer:'弓箭手',acolyte:'服事',thief:'盜賊',merchant:'商人',taekwon:'跆拳道',ninja:'忍者',gunslinger:'神槍手',knight:'騎士',crusader:'十字軍',wizard:'巫師',sage:'賢者',hunter:'獵人',bard:'詩人／舞孃',priest:'祭司',monk:'武僧',assassin:'刺客',rogue:'流氓',blacksmith:'鐵匠',alchemist:'鍊金術師',star_gladiator:'拳聖',soul_linker:'悟靈士'};
function note(text,type=''){$('status').textContent=text;$('status').className=type;}
async function api(path,body){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Transfer-Key':key},body:JSON.stringify(body)});const data=await r.json();if(!r.ok||!data.ok){const error=Error((data.error||'尚未確認匯入結果，請保留此頁並重試。')+(data.code?'\n錯誤代碼：'+data.code:''));error.unknown=data.outcome?data.outcome==='unknown':r.status>=500;throw error;}return data;}
$('check-runtime').addEventListener('click',async()=>{if(busy)return;busy=true;$('check-runtime').disabled=true;note('正在檢查 Docker 引擎與本機遊戲……');try{const result=await api('/check',{});note(result.message,'success');}catch(error){note(error.message,'error');}finally{busy=false;$('check-runtime').disabled=false;}});
fetch('/export-official.js').then(r=>{if(!r.ok)throw Error();return r.text()}).then(source=>{$('export-bookmark').href='javascript:'+encodeURIComponent(source)}).catch(()=>note('無法載入官網匯出按鈕，請重新啟動搬家工具。','error'));
$('export-bookmark').addEventListener('click',e=>{e.preventDefault();$('bookmark-note').textContent='請把藍色按鈕拖到瀏覽器上方的書籤列，再到官網按該書籤。';});
for(const id of ['name','password'])$(id).addEventListener('input',()=>{wid=null;});
$('archive').addEventListener('change',async()=>{
 const generation=++previewGeneration;
 archive=null;wid=null;$('import-button').disabled=true;$('preview').hidden=true;$('done').hidden=true;$('characters').replaceChildren();
 const file=$('archive').files[0];if(!file)return;
 if(file.size>8*1024*1024){note('存檔超過 8 MB，請確認選到的是角色 JSON 檔。','error');return;}
 try{const value=JSON.parse(await file.text());const data=await api('/preview',{archive:value});if(generation!==previewGeneration)return;archive=value;
  $('summary').textContent=`原帳號：${data.summary.name||'未提供'} · ${data.summary.count} 隻角色 · ${data.summary.items} 件物品`;
  for(const c of data.summary.characters){const card=document.createElement('div');card.className='character';const name=document.createElement('strong'),level=document.createElement('span');name.textContent=c.name;level.textContent=`${jobs[c.job]||c.job} · Base Lv.${c.level} · Job Lv.${c.jobLevel}`;card.append(name,level);$('characters').append(card);}
  if(/^[A-Za-z0-9_]{3,16}$/.test(data.summary.name))$('name').value=data.summary.name;
  $('play').href=data.gameUrl;$('preview').hidden=false;$('import-button').disabled=false;note('存檔檢查完成。確認角色清單後，設定本機帳密並匯入。');
 }catch(e){if(generation===previewGeneration)note(e instanceof SyntaxError?'不是有效的 JSON 存檔，請重新選檔。':e.message,'error');}
});
$('import-form').addEventListener('submit',async e=>{
 e.preventDefault();if(busy||!archive)return;if($('password').value!==$('confirm').value){note('兩次輸入的密碼不同。','error');return;}
 busy=true;$('import-button').disabled=true;$('check-runtime').disabled=true;for(const id of ['archive','name','password','confirm','consent'])$(id).disabled=true;wid??=crypto.randomUUID();note('正在檢查本機遊戲、保存備份並匯入，請稍候。');
 try{const result=await api('/import',{archive,name:$('name').value,password:$('password').value,wid});$('done').hidden=false;$('result').textContent=`帳號 ${result.name}，共 ${result.characters} 隻角色。請使用剛設定的本機密碼登入。`;$('password').value='';$('confirm').value='';note(result.again?'這次匯入先前已完成，未再次修改帳號。':'匯入成功，原始存檔備份已保留。','success');archive=null;
 }catch(error){note(error.message+(error.unknown!==false?'\n若剛才曾斷線，請在此頁重試；工具會確認同一筆匯入，不會重複覆蓋。':''),'error');}
 finally{busy=false;$('check-runtime').disabled=false;for(const id of ['archive','name','password','confirm','consent'])$(id).disabled=false;$('import-button').disabled=!archive;}
});
if(!key)note('啟動授權已遺失。請關閉本頁，重新執行適用系統的 Move-Coffee 啟動檔。','error');
