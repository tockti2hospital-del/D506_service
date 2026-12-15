'use strict';
const $=id=>document.getElementById(id);
const statuses={new:'รอตรวจสอบ',prov:'จังหวัดดำเนินการ',waitit:'รอ IT รับงาน',it:'IT ดำเนินการ',more:'รอข้อมูลเพิ่มเติม',done:'สำเร็จ',cancel:'ยกเลิก'};
const types={new_account:'สร้างบัญชีใหม่',change_name:'เปลี่ยนชื่อ',change_phone:'แก้ไขเบอร์โทรศัพท์',change_email:'แก้ไขอีเมล'};
const actions={prov:'จังหวัดรับดำเนินการ',waitit:'ส่งต่อ IT',it:'IT รับดำเนินการ',more:'ขอข้อมูลเพิ่มเติม',done:'ดำเนินการสำเร็จ',cancel:'ยกเลิกคำขอ'};
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pill=status=>`<span class="pill" data-status="${esc(status)}">${esc(statuses[status]||status)}</span>`;
const dateText=value=>value?new Intl.DateTimeFormat('th-TH',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Bangkok'}).format(new Date(value)):'—';
let API_BASE='',publicToken='',tokenUntil=0,units=[],unitLoad=0,toastTimer;

function toast(message){$('toast').textContent=message;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4500);}
function showError(id,message){$(id).textContent=message;$(id).hidden=!message;}
function view(name){document.querySelectorAll('.view').forEach(el=>el.hidden=el.id!==name+'View');showError('globalError','');window.scrollTo({top:0,behavior:'auto'});}
async function api(path,options={}){if(!API_BASE)throw new Error('ยังไม่ได้ตั้ง URL ของ API');const headers={...(options.body?{'Content-Type':'application/json','X-D506-Public-Token':publicToken}:{}),...options.headers};let response;try{response=await fetch(API_BASE+'/api'+path,{...options,credentials:'omit',mode:'cors',cache:'no-store',referrerPolicy:'no-referrer',headers});}catch{throw new Error('เชื่อม API ไม่ได้ กรุณาตรวจ URL ของ API และการอนุญาตเว็บไซต์');}let result;try{result=await response.json();}catch{throw new Error('ไม่สามารถอ่านผลจากเซิร์ฟเวอร์ได้');}if(!response.ok)throw new Error(result.error||'ทำรายการไม่สำเร็จ');return result;}
async function post(path,data){if(!publicToken||Date.now()>=tokenUntil)await publicSession();return api(path,{method:'POST',body:JSON.stringify(data)});}
function clearUnit(){units=[];$('facility').replaceChildren(new Option('กรุณาเลือกอำเภอก่อน',''));$('facility').disabled=true;$('facilityCode').value='';$('facilityType').value='';$('selectedUnit').hidden=true;$('selectedUnit').textContent='';$('facilityHelp').textContent='รายการแสดงตามอำเภอที่เลือก';}
async function loadUnits(){const load=++unitLoad;clearUnit();const district=$('district').value;if(!district)return;try{const result=await api('/facilities?district_id='+encodeURIComponent(district));if(load!==unitLoad)return;units=result.facilities;$('facility').replaceChildren(new Option('เลือกสถานบริการ',''));for(const unit of units)$('facility').add(new Option(unit.name,unit.code));$('facility').disabled=false;$('facilityHelp').textContent=`มีสถานบริการ ${units.length} แห่งในอำเภอที่เลือก`;}catch(error){showError('formError',error.message);}}
function chooseUnit(){const unit=units.find(row=>row.code===$('facility').value);$('facilityCode').value=unit?.code||'';$('facilityType').value=unit?.facility_type||'';$('selectedUnit').hidden=!unit;$('selectedUnit').textContent=unit?`${unit.name} · รหัส ${unit.code}`:'';}
function requestMode(mode){$('requestForm').reset();for(const option of $('requestType').options)option.disabled=mode==='new'?option.value!=='new_account':option.value==='new_account';$('requestType').value=mode==='new'?'new_account':'change_name';updateRequestType();view('request');}
function updateRequestType(){const editing=$('requestType').value!=='new_account';$('changeField').hidden=!editing;$('changeDetails').required=editing;$('changeDetails').disabled=!editing;}
function normalizeDigits(value){return value.replace(/[๐-๙]/g,c=>String(c.charCodeAt(0)-0x0e50)).replace(/\D/g,'');}
function validId(value){return /^[1-9][0-9]{12}$/.test(value)&&new Set(value).size>1&&(11-value.slice(0,12).split('').reduce((sum,n,i)=>sum+Number(n)*(13-i),0)%11)%10===Number(value[12]);}
function validateId(){const input=$('citizenId');input.setCustomValidity(input.value.length===13&&!validId(input.value)?'กรุณาตรวจสอบเลขบัตรประชาชนอีกครั้ง':'');}

$('district').addEventListener('change',loadUnits);$('facility').addEventListener('change',chooseUnit);$('requestType').addEventListener('change',updateRequestType);
$('citizenId').addEventListener('input',()=>{$('citizenId').value=normalizeDigits($('citizenId').value).slice(0,13);validateId();});
document.querySelector('[name=phone]').addEventListener('input',event=>event.target.value=normalizeDigits(event.target.value).slice(0,10));
$('requestForm').addEventListener('reset',()=>queueMicrotask(()=>{unitLoad++;clearUnit();if($('requestType').selectedOptions[0]?.disabled)$('requestType').value=Array.from($('requestType').options).find(option=>!option.disabled)?.value||'';$('citizenId').setCustomValidity('');showError('formError','');updateRequestType();}));
$('requestForm').addEventListener('submit',async event=>{event.preventDefault();validateId();if(!event.target.reportValidity())return;showError('formError','');const data=Object.fromEntries(new FormData(event.target));data.district_id=Number(data.district_id);$('submitButton').disabled=true;try{const result=await post('/requests',data);event.target.reset();$('newRequestNo').textContent=result.request_no;$('newTrackingToken').textContent=result.tracking_token;$('trackingToken').value=result.tracking_token;$('resultDialog').showModal();}catch(error){showError('formError',error.message);}finally{$('submitButton').disabled=false;}});

$('newService').onclick=()=>requestMode('new');$('editService').onclick=()=>requestMode('edit');$('trackService').onclick=()=>view('track');document.querySelectorAll('.homeButton').forEach(button=>button.onclick=()=>view('home'));
document.querySelectorAll('.closeDialog').forEach(button=>button.onclick=()=>button.closest('dialog').close());
$('copyToken').onclick=async()=>{try{await navigator.clipboard.writeText($('newTrackingToken').textContent);toast('คัดลอกรหัสแล้ว');}catch{toast('กรุณาเลือกข้อความรหัสแล้วคัดลอก');}};
$('goTrack').onclick=()=>{$('resultDialog').close();view('track');$('trackForm').requestSubmit();};
$('resultDialog').addEventListener('close',()=>{$('newTrackingToken').textContent='';$('newRequestNo').textContent='';});
$('trackForm').addEventListener('submit',async event=>{event.preventDefault();$('trackingResult').textContent='กำลังตรวจสอบ…';try{const result=await post('/track',{tracking_token:$('trackingToken').value.trim()});const row=result.request;$('trackingResult').innerHTML=`<div class="topgap"><h3>${esc(row.request_no)}</h3>${pill(row.status)}<p class="muted">${esc(types[row.request_type])} · ${dateText(row.submitted_at)}</p>${result.history.map(item=>`<div class="history"><b>${esc(statuses[item.to_status])}</b><small>${dateText(item.created_at)}</small><p>${esc(item.note||'')}</p></div>`).join('')}</div>`;}catch(error){$('trackingResult').textContent=error.message;}});


function readApiBase(){
  const raw=window.D506_CONFIG?.apiBaseUrl;
  if(typeof raw!=='string'||!raw.trim())throw new Error('ยังไม่ได้ตั้ง URL ของ API ใน config.js');
  let url;try{url=new URL(raw.trim());}catch{throw new Error('URL ของ API ไม่ถูกต้อง');}
  const local=['127.0.0.1','localhost'];
  const localTest=location.protocol==='http:'&&local.includes(location.hostname)&&url.protocol==='http:'&&local.includes(url.hostname);
  if(url.protocol!=='https:'&&!localTest)throw new Error('API ต้องเป็น HTTPS');
  if(url.username||url.password||url.search||url.hash||url.pathname!=='/')throw new Error('ใส่ URL ของ API เฉพาะ origin เช่น https://api.example.org');
  return url.origin;
}
async function publicSession(){const result=await api('/public/bootstrap');publicToken=result.public_token;tokenUntil=Date.now()+Math.max(0,result.public_token_ttl-30)*1000;return result;}
$('staffButton').addEventListener('click',event=>{if(!API_BASE){event.preventDefault();toast('ยังไม่ได้ตั้ง URL ระบบเจ้าหน้าที่');}});
async function boot(){
  $('submitButton').disabled=true;
  try{
    API_BASE=readApiBase();$('staffButton').href=API_BASE+'/#staff';
    const result=await publicSession();
    for(const row of result.districts)$('district').add(new Option(row.name,row.id));
    $('masterCount').textContent=`${result.districts.length} อำเภอ · ${result.facility_count} หน่วยบริการ`;
    $('submitButton').disabled=!result.districts.length;
  }catch(error){$('masterCount').textContent='ยังเชื่อมฐานข้อมูลไม่ได้';showError('globalError',error.message);}
}
boot();
