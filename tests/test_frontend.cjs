// Dependency-free DOM harness. This is not a full browser or visual test.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const root=path.resolve(__dirname,'..');
const html=fs.readFileSync(path.join(root,'index.html'),'utf8');
const script=fs.readFileSync(path.join(root,'assets/app.js'),'utf8');
class Element{
  constructor(){this.value='';this.textContent='';this.hidden=false;this.disabled=false;this.options=[];this.listeners={};}
  addEventListener(name,fn){this.listeners[name]=fn;}
  replaceChildren(...children){this.options=children;}
  add(option){this.options.push(option);}
  setCustomValidity(value){this.validity=value;}
}
async function boot(apiBaseUrl){
  const nodes=Object.fromEntries([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],new Element()]));
  const phone=new Element();
  const calls=[];
  const context=vm.createContext({
    window:{D506_CONFIG:{apiBaseUrl},scrollTo(){}},
    location:new URL('https://owner.github.io/d506-service/'),
    document:{getElementById:id=>nodes[id]||null,querySelector:selector=>selector==='[name=phone]'?phone:null,querySelectorAll:()=>[]},
    Option:function(text,value){this.text=text;this.value=String(value);},
    URL,console,Intl,setTimeout,clearTimeout,queueMicrotask,
    fetch:async(url,options)=>{
      calls.push({url,options});
      assert.equal(options.credentials,'omit');
      assert.equal(options.mode,'cors');
      const u=new URL(url);
      assert.equal(u.origin,'https://api.example.invalid');
      let result;
      if(u.pathname==='/api/public/bootstrap')result={public_token:'anon-test-token',public_token_ttl:3600,districts:[{id:1,name:'กุดจับ'},{id:2,name:'เมืองอุดรธานี'}],facility_count:2};
      else if(u.pathname==='/api/facilities')result={facilities:u.searchParams.get('district_id')==='1'?[{code:'04511',name:'หน่วย ก',facility_type:'รพ.สต.'}]:[{code:'GA0000022',name:'หน่วยพิเศษ',facility_type:'โรงพยาบาล'}]};
      else if(u.pathname==='/api/requests'){
        assert.equal(options.headers['X-D506-Public-Token'],'anon-test-token');
        assert.equal(options.method,'POST');
        result={request_no:'test',tracking_token:'private-test-reference'};
      }else throw new Error('Unexpected URL: '+url);
      return {ok:true,json:async()=>result};
    }
  });
  vm.runInContext(script,context);
  await new Promise(resolve=>setImmediate(resolve));
  return {nodes,calls,context};
}
(async()=>{
  const {nodes,calls,context}=await boot('https://api.example.invalid');
  assert.match(nodes.masterCount.textContent,/2 อำเภอ/);
  assert.equal(nodes.staffButton.href,'https://api.example.invalid/#staff');
  assert.equal(nodes.submitButton.disabled,false);
  nodes.district.value='1';await nodes.district.listeners.change();
  nodes.facility.value='04511';nodes.facility.listeners.change();
  assert.equal(nodes.facilityCode.value,'04511');
  assert.equal(nodes.facilityType.value,'รพ.สต.');
  nodes.district.value='2';await nodes.district.listeners.change();
  nodes.facility.value='GA0000022';nodes.facility.listeners.change();
  assert.equal(nodes.facilityCode.value,'GA0000022');
  await vm.runInContext("post('/requests',{first_name:'ทดสอบ'})",context);
  assert(calls.some(c=>c.url.endsWith('/api/requests')));
  const empty=await boot('');
  assert.equal(empty.calls.length,0);
  assert.equal(empty.nodes.submitButton.disabled,true);
  assert.match(empty.nodes.globalError.textContent,/config.js/);
  const mixed=await boot('http://api.example.invalid');
  assert.equal(mixed.calls.length,0);
  assert.match(mixed.nodes.globalError.textContent,/HTTPS/);
  for(const match of html.matchAll(/(?:src|href)="(\.\/[^"#]+)"/g)){
    const resource=new URL(match[1],'https://owner.github.io/d506-service/');
    assert(resource.pathname.startsWith('/d506-service/'));
    assert(fs.existsSync(path.join(root,match[1])));
  }
  assert(!nodes.loginPassword&&!nodes.staffView);
  console.log('PASS: frontend boot, cross-origin/cookie-free requests, real selector handlers, special codes, staff link, missing-config/mixed-content errors and GitHub project asset paths.');
})().catch(error=>{console.error(error);process.exitCode=1;});
