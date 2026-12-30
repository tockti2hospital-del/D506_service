'use strict';
// Staff-only editing. app.js calls showSection() and detailActions(); the API checks every permission again.
const roles={province:'จังหวัด',it:'IT',admin:'ผู้ดูแลระบบ'};
let districts=[],facilityRows=[],facilityTypes=[],facilityPage=1,accountRows=[],saveEdit=null,confirmDelete=null,searchTimer;

const field=(label,control,help='',wide=false)=>`<label class="field${wide?' full':''}">${label}${control}${help?`<small>${help}</small>`:''}</label>`;
const input=(name,value,attributes='')=>`<input name="${name}" value="${esc(value)}" ${attributes}>`;
const select=(name,options,value)=>`<select name="${name}" required>${options.map(([code,label])=>`<option value="${esc(code)}"${String(code)===String(value)?' selected':''}>${esc(label)}</option>`).join('')}</select>`;
const districtOptions=()=>[['','เลือกอำเภอ'],...districts.map(row=>[row.id,row.name])];
const activePill=active=>`<span class="pill" data-status="${active?'done':'cancel'}">${active?'ใช้งาน':'ปิดใช้งาน'}</span>`;
const send=(method,path,data={})=>api(path,{method,body:JSON.stringify(data)});

function openEdit(title,fields,save){$('editTitle').textContent=title;$('editFields').innerHTML=fields;showError('editError','');saveEdit=save;$('editDialog').showModal();}
function openConfirm(title,message,remove){$('confirmTitle').textContent=title;$('confirmMessage').textContent=message;showError('confirmError','');confirmDelete=remove;$('confirmDialog').showModal();}
$('editForm').addEventListener('submit',async event=>{event.preventDefault();$('editSubmit').disabled=true;showError('editError','');try{const data=Object.fromEntries(new FormData(event.target));if('is_active'in data)data.is_active=data.is_active==='1';if('district_id'in data)data.district_id=Number(data.district_id);await saveEdit(data);$('editDialog').close();toast('บันทึกแล้ว');}catch(error){showError('editError',error.message);}finally{$('editSubmit').disabled=false;}});
$('editDialog').addEventListener('close',()=>{saveEdit=null;$('editFields').replaceChildren();});
$('confirmSubmit').onclick=async()=>{$('confirmSubmit').disabled=true;try{await confirmDelete();$('confirmDialog').close();toast('ลบแล้ว');}catch(error){showError('confirmError',error.message);}finally{$('confirmSubmit').disabled=false;}};
$('confirmDialog').addEventListener('close',()=>{confirmDelete=null;});

function clearManageUI(){for(const id of ['editDialog','confirmDialog'])$(id).close();for(const id of ['facilityRows','accountRows'])$(id).replaceChildren();}
async function showSection(name){
  const admin=staff?.role==='admin';if(!admin)name='requests';
  $('staffTabs').hidden=!admin;
  document.querySelectorAll('[data-section]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.section===name)));
  for(const section of ['requests','facilities','accounts'])$(section+'Section').hidden=section!==name;
  $('staffTitle').textContent={requests:'รายการคำขอ',facilities:'หน่วยบริการ',accounts:'บัญชีเจ้าหน้าที่'}[name];
  await {requests:loadRequests,facilities:loadFacilities,accounts:loadAccounts}[name]();
}
const reload=loader=>loader().catch(error=>toast(error.message));
document.querySelectorAll('[data-section]').forEach(button=>button.onclick=()=>reload(()=>showSection(button.dataset.section)));

// Requests
function detailActions(result){
  const row=result.request;
  $('editRequest').hidden=!result.can_edit;$('deleteRequest').hidden=!result.can_delete;
  $('editRequest').onclick=()=>editRequest(row);
  $('deleteRequest').onclick=()=>openConfirm('ลบคำขอ '+row.request_no,'คำขอและประวัติทั้งหมดของคำขอนี้จะถูกลบถาวร กู้คืนไม่ได้ และผู้ยื่นจะติดตามคำขอนี้ไม่ได้อีก',async()=>{await send('DELETE','/staff/requests/'+row.id);$('detailDialog').close();await loadRequests();});
}
async function unitOptions(district,row){
  const units=district?(await api('/facilities?district_id='+encodeURIComponent(district))).facilities.map(unit=>[unit.code,`${unit.name} (${unit.code})`]):[];
  // A facility that was closed after the request was made stays selectable for that request.
  if(Number(district)===row.district_id&&!units.some(([code])=>code===row.facility_code))units.unshift([row.facility_code,`${row.facility_name} (${row.facility_code}) ปิดใช้งาน`]);
  return [['','เลือกสถานบริการ'],...units];
}
async function editRequest(row){try{
  const units=await unitOptions(row.district_id,row);
  openEdit('แก้ไขคำขอ '+row.request_no,
    field('อำเภอ',select('district_id',districtOptions(),row.district_id))+field('สถานบริการ',select('facility_code',units,row.facility_code))
    +field('ประเภทคำขอ',select('request_type',Object.entries(types),row.request_type),'',true)
    +field('ชื่อ',input('first_name',row.first_name,'required maxlength="100"'))+field('นามสกุล',input('last_name',row.last_name,'required maxlength="100"'))
    +field('เลขบัตรประชาชน',input('citizen_id','','inputmode="numeric" pattern="[0-9]{13}" maxlength="13" autocomplete="off" placeholder="'+esc(row.citizen_id_masked)+'"'),'เว้นว่างไว้ถ้าไม่เปลี่ยน')
    +field('ตำแหน่ง',input('position',row.position,'required maxlength="150"'))
    +field('เบอร์โทรศัพท์',input('phone',row.phone,'required inputmode="tel" pattern="0[0-9]{8,9}" maxlength="10"'))+field('อีเมล',input('email',row.email,'required type="email" maxlength="254"'))
    +field('รายละเอียดการแก้ไข',`<textarea name="change_details" rows="3" maxlength="1000">${esc(row.change_details||'')}</textarea>`,'จำเป็นเมื่อเป็นคำขอแก้ไขข้อมูล',true),
    async data=>{await send('PUT','/staff/requests/'+row.id,{...data,expected_updated_at:row.updated_at});await loadRequests();await openDetail(row.id);});
  const form=$('editForm').elements;
  form.district_id.onchange=async()=>{const district=form.district_id.value;form.facility_code.disabled=true;try{const options=await unitOptions(district,row);if(form.district_id?.value!==district)return;form.facility_code.replaceChildren(...options.map(([code,label])=>new Option(label,code)));form.facility_code.disabled=false;}catch(error){showError('editError',error.message);}};
}catch(error){toast(error.message);}}

// Facilities
async function loadFacilities(){
  if($('facilityDistrict').options.length===1)for(const row of districts)$('facilityDistrict').add(new Option(row.name,row.id));
  const result=await api(`/staff/facilities?page=${facilityPage}&district_id=${encodeURIComponent($('facilityDistrict').value)}&q=${encodeURIComponent($('facilitySearch').value.trim())}`);
  if(!result.facilities.length&&facilityPage>1){facilityPage--;return loadFacilities();}
  facilityRows=result.facilities;facilityTypes=result.types;
  $('facilityRows').innerHTML=facilityRows.map((row,index)=>`<tr><td>${esc(row.code)}</td><td>${esc(row.name)}<small>${esc(row.facility_type)}</small></td><td>${esc(row.district_name||'—')}</td><td>${activePill(row.is_active)}</td><td class="rowactions"><button class="linkbutton" data-edit="${index}">แก้ไข</button><button class="linkbutton dangertext" data-delete="${index}">ลบ</button></td></tr>`).join('')||'<tr><td colspan="5">ไม่พบหน่วยบริการ</td></tr>';
  $('facilityCount').textContent=`ทั้งหมด ${result.total} แห่ง`;$('facilityPageLabel').textContent=`หน้า ${facilityPage}`;$('facilityPrevious').disabled=facilityPage<=1;$('facilityNext').disabled=facilityPage*result.page_size>=result.total;
}
function editFacility(row){
  openEdit(row?'แก้ไขหน่วยบริการ '+row.code:'เพิ่มหน่วยบริการ',
    field('รหัสหน่วยบริการ',row?`<input value="${esc(row.code)}" readonly>`:input('code','','required maxlength="20" pattern="[A-Za-z0-9]+" autocomplete="off"'),row?'รหัสเปลี่ยนไม่ได้':'ตัวเลขหรือตัวอักษรภาษาอังกฤษ')
    +field('อำเภอ',select('district_id',districtOptions(),row?.district_id??''))
    +field('ชื่อหน่วยบริการ',input('name',row?.name,'required maxlength="255"'),'',true)
    +field('ประเภทสถานพยาบาล',input('facility_type',row?.facility_type,'required maxlength="100" list="facilityTypeList"')+`<datalist id="facilityTypeList">${facilityTypes.map(type=>`<option value="${esc(type)}">`).join('')}</datalist>`)
    +field('การใช้งาน',select('is_active',[[1,'ใช้งาน'],[0,'ปิดใช้งาน']],row?.is_active??1),'หน่วยที่ปิดจะไม่แสดงในฟอร์มยื่นคำขอ'),
    async data=>{await send(row?'PUT':'POST','/staff/facilities'+(row?'/'+encodeURIComponent(row.code):''),data);await loadFacilities();});
}
$('addFacility').onclick=()=>editFacility();
$('facilityRows').onclick=event=>{const {edit,delete:remove}=event.target.dataset;if(edit)editFacility(facilityRows[edit]);if(remove){const row=facilityRows[remove];openConfirm('ลบหน่วยบริการ '+row.code,`${row.name} จะถูกลบถาวร ถ้าเพียงแต่เลิกใช้ ให้แก้ไขเป็น “ปิดใช้งาน” แทน`,async()=>{await send('DELETE','/staff/facilities/'+encodeURIComponent(row.code));await loadFacilities();});}};
$('facilityDistrict').onchange=()=>{facilityPage=1;reload(loadFacilities);};
$('facilitySearch').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{facilityPage=1;reload(loadFacilities);},300);};
$('facilityPrevious').onclick=()=>{facilityPage--;reload(loadFacilities);};$('facilityNext').onclick=()=>{facilityPage++;reload(loadFacilities);};

// Staff accounts
async function loadAccounts(){
  accountRows=(await api('/staff/accounts')).accounts;
  $('accountRows').innerHTML=accountRows.map((row,index)=>`<tr><td>${esc(row.display_name)}${row.id===staff.id?' (คุณ)':''}<small>${esc(row.email)}</small></td><td>${esc(roles[row.role]||row.role)}</td><td>${activePill(row.is_active)}</td><td class="rowactions"><button class="linkbutton" data-edit="${index}">แก้ไข</button>${row.id===staff.id?'':`<button class="linkbutton dangertext" data-delete="${index}">ลบ</button>`}</td></tr>`).join('');
}
function editAccount(row){
  const own=row?.id===staff.id;
  openEdit(row?'แก้ไขบัญชีเจ้าหน้าที่':'เพิ่มบัญชีเจ้าหน้าที่',
    field('ชื่อที่แสดง',input('display_name',row?.display_name,'required maxlength="150"'))+field('อีเมลสำหรับเข้าสู่ระบบ',input('email',row?.email,'required type="email" maxlength="254" autocomplete="off"'))
    +field('บทบาท',select('role',Object.entries(roles).filter(([code])=>!own||code==='admin'),row?.role??'province'))
    +field('การใช้งาน',select('is_active',own?[[1,'ใช้งาน']]:[[1,'ใช้งาน'],[0,'ปิดใช้งาน']],row?.is_active??1),'บัญชีที่ปิดจะเข้าสู่ระบบไม่ได้')
    +field('รหัสผ่าน'+(row?'ใหม่':''),input('password','',(row?'':'required ')+'type="password" minlength="12" maxlength="128" autocomplete="new-password"'),(row?'เว้นว่างไว้ถ้าไม่เปลี่ยน · ':'')+'อย่างน้อย 12 ตัวอักษร',true),
    async data=>{await send(row?'PUT':'POST','/staff/accounts'+(row?'/'+row.id:''),data);await loadAccounts();});
}
$('addAccount').onclick=()=>editAccount();
$('accountRows').onclick=event=>{const {edit,delete:remove}=event.target.dataset;if(edit)editAccount(accountRows[edit]);if(remove){const row=accountRows[remove];openConfirm('ลบบัญชี '+row.display_name,'บัญชีนี้จะถูกลบถาวรและเข้าสู่ระบบไม่ได้อีก',async()=>{await send('DELETE','/staff/accounts/'+row.id);await loadAccounts();});}};
