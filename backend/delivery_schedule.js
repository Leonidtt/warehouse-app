/* Beta: staff rota and camera delivery plan. */
async function scheduleWorkbookStorage(owner,file){
  const record=file===undefined?undefined:{
    bytes:await file.arrayBuffer(),name:file.name,type:file.type,lastModified:file.lastModified,
  };
  const saved=await new Promise((resolve,reject)=>{
    const open=indexedDB.open('warehouse-beta-schedules',1);
    open.onupgradeneeded=()=>open.result.createObjectStore('workbooks');
    open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
      const db=open.result;
      const write=record!==undefined;
      const transaction=db.transaction('workbooks',write?'readwrite':'readonly');
      const store=transaction.objectStore('workbooks');
      const operation=write?store.put(record,owner):store.get(owner);
      transaction.oncomplete=()=>{db.close();resolve(operation.result);};
      transaction.onabort=()=>{db.close();reject(transaction.error);};
    };
  });
  if(saved?.bytes instanceof ArrayBuffer){
    return new File([saved.bytes],saved.name,{type:saved.type,lastModified:saved.lastModified});
  }
  return saved instanceof File?saved:null;
}

function installDeliverySchedule(){
  const main=document.getElementById('screen-main');
  if(!main||document.getElementById('camera-schedule-entry'))return;
  const el=(tag,cls,text)=>{
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(text!==undefined)node.textContent=text;
    return node;
  };
  const localDate=()=>{
    const pieces=Intl.DateTimeFormat('ru-RU',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
    const val=key=>pieces.find(piece=>piece.type===key)?.value;
    return [val('year'),val('month'),val('day')].join('-');
  };
  const offset=(iso,n)=>{
    const day=new Date(iso+'T12:00:00Z');
    day.setUTCDate(day.getUTCDate()+n);
    return day.toISOString().slice(0,10);
  };
  const chooseDay=(workbook,preferred)=>{
    const weeks=Object.entries(workbook.weeks).sort(([a],[b])=>a.localeCompare(b));
    const covers=day=>weeks.some(([start,end])=>day>=start&&day<=end);
    const today=localDate();
    if(covers(preferred))return preferred;
    if(covers(today))return today;
    return (weeks.filter(([start])=>start<=today).at(-1)||weeks[0])[0];
  };
  const permitted=()=>currentUser?.can_view_delivery_schedule===true;
  const googleAvailable=()=>currentUser?.has_google_schedule===true;
  const clearWorkbook=()=>useWorkbook(null,null);
  const canReview=()=>currentUser?.can_review_cameras===true;
  const fileInput=el('input','hidden');
  fileInput.type='file';
  fileInput.accept='.xlsx';
  main.append(fileInput);
  const readWorkbook=file=>{
    const data=new FormData();
    data.append('file',file);
    return api('/api/delivery-schedule/week-preview',{method:'POST',body:data});
  };

  let owner=null,workbookFile=null,uploadTarget=null,uploading=false,accountRequest=0;
  function chooseFile(target){
    if(!permitted()||uploading)return;
    uploadTarget=target;
    fileInput.click();
  }
  function datePreference(section,value){
    const key='warehouse-beta-schedule-day:'+section+':'+owner;
    try{
      if(value)localStorage.setItem(key,value);
      else{
        const saved=localStorage.getItem(key);
        if(/^\d{4}-\d{2}-\d{2}$/.test(saved||''))return saved;
      }
    }catch{}
    return '';
  }
  const options={el,localDate,offset,chooseDay,permitted,chooseFile,readWorkbook,datePreference,googleAvailable,clearWorkbook};
  const activity=main.querySelector('#main-activity');
  const publication=installCameraPublication({el,main,activity});
  const camera=installCameraSchedule({...options,permitted:canReview,published:publication.show});
  if(activity)activity.after(camera.panel);else main.querySelector('#items-list')?.before(camera.panel);
  const staff=installStaffSchedule(camera.panel,options);
  const panels=[camera,staff];
  const attention=installShiftAttention(camera.panel,{el,localDate,permitted,canReview,
    getWorkbook:()=>workbookFile,openCamera:day=>camera.openForDate(day)});
  function useWorkbook(file,data){
    workbookFile=file;
    for(const panel of panels)panel.setWorkbook(file,data);
    attention.refresh();
  }
  function updateAccess(){
    const next=permitted()?String(currentUser.tg_id):null;
    camera.setAccess(canReview());
    staff.setAccess(next!==null);
    attention.setAccess(next!==null);
    if(next===owner)return;
    owner=next;
    const revision=++accountRequest;
    uploading=false;
    for(const panel of panels)panel.setUploading(false);
    useWorkbook(null,null);
    if(next!==null){
      scheduleWorkbookStorage(next).then(saved=>{
        if(saved&&revision===accountRequest&&!workbookFile)useWorkbook(saved,null);
      }).catch(()=>{});
    }
  }
  fileInput.onchange=async()=>{
    const file=fileInput.files[0];
    const target=uploadTarget;
    fileInput.value='';
    if(!file||!target||!permitted())return;
    if(!/\.xlsx$/i.test(file.name)||file.size>8_000_000){
      target.notifyUpload('Выберите файл .xlsx размером до 8 МБ.');
      return;
    }
    const revision=accountRequest;
    const account=owner;
    uploading=true;
    for(const panel of panels)panel.setUploading(true);
    target.notifyUpload('Загружаем Excel…');
    try{
      const data=await readWorkbook(file);
      if(revision!==accountRequest||!permitted())return;
      useWorkbook(file,data);
      target.notifyUpload('');
      try{
        await scheduleWorkbookStorage(account,file);
      }catch{
        if(revision===accountRequest)target.notifyUpload('Файл открыт. Браузер не смог сохранить его для следующего входа.');
      }
    }catch(error){
      if(revision===accountRequest)target.notifyUpload(error.networkError?'Нет связи со складом. Повторите загрузку.':error.message);
    }finally{
      if(revision===accountRequest){
        uploading=false;
        for(const panel of panels)panel.setUploading(false);
      }
    }
  };
  const initBefore=init;
  init=async()=>{const result=await initBefore();updateAccess();publication.refresh();return result;};
  const loadBefore=loadItems;
  loadItems=async(...args)=>{const result=await loadBefore(...args);updateAccess();return result;};
}

function cameraScheduleDate(day){
  return new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'})
    .format(new Date(day+'T12:00:00Z'));
}

function cameraScheduleStats(el,report){
  const summary=el('div','camera-schedule-summary');
  const stats=[
    [report.deliver,'Привезти','delivery'],
    [report.held,'На руках','held'],
    [report.shortage,'Не хватает','shortage'],
  ];
  for(const [count,label,kind] of stats){
    const stat=el('div','camera-schedule-stat camera-schedule-'+kind);
    stat.append(el('strong','',count),el('span','',label));
    summary.append(stat);
  }
  return summary;
}

function installCameraPublication({el,main,activity}){
  const host=el('section','');
  host.id='published-camera-summary';
  const defaultAnchor=activity||main.querySelector('#items-list');
  const equipment=main.querySelector('#dashboard-v17');
  defaultAnchor.before(host);
  let revision=0, rendered;

  function render(report){
    const limited=Boolean(currentUser?.published_cameras_only);
    const employee=currentUser?.role==='employee';
    const key=JSON.stringify([report,limited,employee]);
    if(rendered===key)return;
    rendered=key;
    const anchor=employee&&equipment?equipment:defaultAnchor;
    if(host.nextElementSibling!==anchor)anchor.before(host);
    if(!report){
      host.replaceChildren();
      if(limited)host.append(el('p','delivery-muted','Опубликованной сводки пока нет.'));
      return;
    }
    const previous=host.querySelector('button[aria-expanded="true"]');
    const open=previous?.dataset.date===report.date;
    const card=el('article','camera-schedule-card camera-publication-card');
    const body=el('div','camera-schedule-body');
    const title=el('h2','','Сводка по камерам на '+cameraScheduleDate(report.date));
    const details=el('div','camera-publication-details');
    details.id='published-camera-venues';
    appendCameraVenues(el,details,report);
    body.append(title,cameraScheduleStats(el,report));
    if(!employee){
      const button=el('button','secondary camera-publication-open');
      button.type='button';
      button.dataset.date=report.date;
      button.setAttribute('aria-controls',details.id);
      const setOpen=value=>{
        details.classList.toggle('hidden',!value);
        button.textContent=value?'Свернуть сводку':'Открыть сводку';
        button.setAttribute('aria-expanded',String(value));
      };
      button.onclick=()=>setOpen(button.getAttribute('aria-expanded')!=='true');
      setOpen(open);
      body.append(button);
    }
    body.append(details);
    card.append(body);
    host.replaceChildren(card);
  }

  async function refresh(){
    const request=++revision;
    if(!currentUser?.is_registered){render(null);return;}
    try{
      const {report}=await api('/api/delivery-schedule/camera-publication',{cache:'no-store'});
      if(request===revision)render(report);
    }catch(error){
      if(request===revision&&[401,403].includes(error.status))render(null);
    }
  }
  const whenVisible=()=>{
    if(!document.hidden&&!main.classList.contains('hidden'))refresh();
  };
  document.addEventListener('visibilitychange',whenVisible);
  setInterval(whenVisible,15000);
  return {refresh,show(report){++revision;render(report);}};
}

function appendCameraVenues(el,body,report){
  if(report.venues.length){
    const table=el('table','camera-schedule-table');
    table.setAttribute('aria-label','Распределение по площадкам');
    const head=el('thead'),labels=el('tr');
    for(const [label,kind] of [['Площадка','locations'],['Привезти','delivery'],['Уже на руках','held']]){
      const cell=el('th','camera-schedule-'+kind,label);
      cell.scope='col';
      labels.append(cell);
    }
    head.append(labels);
    const rows=el('tbody');
    for(const venue of report.venues){
      const row=el('tr');
      const name=el('th','',venue.name);
      name.scope='row';
      row.append(name);
      for(const [people,kind] of [[venue.deliver,'delivery'],[venue.held,'held']]){
        const cell=el('td','camera-schedule-'+kind);
        if(people.length){
          const cellContent=el('div','camera-schedule-people');
          cellContent.append(el('span','camera-schedule-badge',people.length),
            el('span','',people.map(person=>person.name+(person.manual?' *':'')).join(', ')));
          cell.append(cellContent);
        }else{
          cell.textContent='—';
        }
        row.append(cell);
      }
      rows.append(row);
    }
    table.append(head,rows);
    const frame=el('div','camera-schedule-table-frame');
    frame.append(table);
    body.append(frame);
  }else{
    body.append(el('p','camera-schedule-empty','На эту дату нет подтверждённых назначений.'));
  }
}

function installShiftAttention(anchor,{el,localDate,permitted,canReview,getWorkbook,openCamera}){
  const panel=el('details','delivery-panel shift-attention-panel hidden');
  panel.id='shift-attention';
  const heading=el('summary','delivery-heading');
  heading.append(el('strong','r184-admin-dot r184-admin-inline','Сводка на смену'));
  const body=el('div','delivery-body');
  const content=el('div','shift-attention-content');
  const refresh=el('button','secondary delivery-control','Обновить сводку');
  refresh.type='button';
  const status=el('p','delivery-source');
  status.setAttribute('role','status');
  body.append(refresh,status,content);
  panel.append(heading,body);
  anchor.before(panel);
  let revision=0;

  function section(title,rows,note){
    const part=el('section','shift-attention-group');
    part.append(el('h4','',title));
    if(note)part.append(el('p','delivery-muted',note));
    function taskList(entries){
      const list=el('ul');
      for(const [name,detail] of entries){
        const row=el('li');
        row.append(el('strong','',name));
        if(detail)row.append(el('span','',detail));
        list.append(row);
      }
      return list;
    }
    if(rows.length)part.append(taskList(rows.slice(0,5)));
    if(rows.length>5){
      const more=el('details','shift-attention-more');
      more.append(el('summary','','Ещё '+(rows.length-5)),taskList(rows.slice(5)));
      part.append(more);
    }
    return part;
  }

  async function render(){
    if(!panel.open||!permitted())return;
    const request=++revision,day=localDate(),file=canReview()?getWorkbook():null;
    const stored=new FormData();
    if(file){stored.append('day',day);stored.append('file',file);}
    refresh.disabled=true;
    content.replaceChildren();
    status.textContent='Обновляем данные на смену…';
    const [warehouse,cameras,vessels]=await Promise.allSettled([
      api('/api/delivery-schedule/shift-attention?day='+day),
      file?api('/api/delivery-schedule/camera-preview',{method:'POST',body:stored}):null,
      window.warehouseVesselAttention?.(),
    ]);
    if(request!==revision||!permitted())return;
    refresh.disabled=false;
    status.textContent=new Intl.DateTimeFormat('ru-RU',{dateStyle:'long',timeZone:'UTC'})
      .format(new Date(day+'T12:00:00Z'))+' · Москва';
    const report=cameras.status==='fulfilled'?cameras.value:null;
    const pending=report?.venues.flatMap(venue=>venue.deliver
      .filter(person=>!person.packed_camera||person.packed_camera.issue)
      .map(person=>[person.name,venue.name+(person.packed_camera?.issue?' · '+person.packed_camera.issue:'')]))||[];
    const reviews=report?.unmatched.map(person=>[person.name,'Уточнить: '+person.reason])||[];
    const cameraNote=report?(pending.length||reviews.length?'':'Все подтверждённые камеры подготовлены или уже на руках.'):
      file?(cameras.reason?.message||'Сверка камер недоступна.'):'Загрузите Excel с графиком на сегодня.';
    if(canReview()){
      const cameraSection=section('Камеры к смене',[...pending,...reviews],cameraNote);
      const cameraButton=el('button','secondary delivery-control','Открыть сверку камер');
      cameraButton.type='button';cameraButton.onclick=()=>openCamera(day);
      cameraSection.append(cameraButton);
      content.append(cameraSection);
    }
    const stock=warehouse.status==='fulfilled'?warehouse.value:null;
    const returns=stock?.expected_returns.map(row=>[row.code+' · '+row.model,
      [row.name,row.date===day?'К этой смене':'Ожидали '+row.date.split('-').reverse().join('.')].filter(Boolean).join(' · ')])||[];
    content.append(section('Ожидаем возврат камер',returns,
      stock?(returns.length?'':'Нет отмеченных возвратов.'):'Не удалось получить данные о возвратах.'));
    const boats=vessels.status==='fulfilled'?vessels.value:null;
    const needs=boats?.requests.map(row=>{
      const values=[row.status,...row.deliveryFields.map(([,value])=>String(value))].filter(Boolean);
      return [row.name,[...new Set(values)].join(' · ')+(row.date?' · '+row.date:'')];
    })||[];
    const vesselNote=boats?.fresh?(needs.length?'':'Нет заявок на доставку.'):
      boats?.stamp?'Обновление недоступно. Показаны последние данные от '+new Date(boats.stamp).toLocaleString('ru-RU')+'.':
      'Свежие данные о заявках недоступны.';
    content.append(section('Теплоходы · нужно привезти',needs,vesselNote));
    const supplies=stock?.supplies.map(row=>[row.name,row.quantity===null?'Не посчитано':
      row.quantity+' '+(row.unit||'шт.')+' · минимум '+row.minimum])||[];
    content.append(section('Расходники',supplies,
      stock?(supplies.length?'':'Нет позиций, требующих проверки.'):'Не удалось получить остатки.'));
  }

  refresh.onclick=render;
  panel.addEventListener('toggle',()=>{if(panel.open)render();});
  return {
    refresh:render,
    setAccess(show){
      panel.classList.toggle('hidden',!show);
      if(!show){++revision;panel.open=false;content.replaceChildren();status.textContent='';}
    },
  };
}

function installCameraSchedule({el,localDate,offset,chooseDay,permitted,chooseFile,datePreference,published,googleAvailable,clearWorkbook}){
  const panel=el('details','delivery-panel camera-schedule-panel hidden');
  panel.id='camera-schedule-entry';
  const heading=el('summary','delivery-heading');
  heading.append(el('strong','r184-admin-dot r184-admin-inline','Фотоаппараты по графику'));
  const body=el('div','delivery-body');
  const form=el('form','camera-schedule-form');
  const dayLabel=el('label','','Дата смены');
  const day=el('input');
  day.type='date';
  day.required=true;
  dayLabel.append(day);
  const uploadArea=el('div','camera-workbook-control');
  const upload=el('button','delivery-control delivery-excel','Загрузить Excel');
  upload.type='button';
  const filename=el('span','schedule-filename');
  const google=el('button','delivery-control','График МСК');
  google.type='button';
  google.onclick=clearWorkbook;
  uploadArea.append(upload,google,filename);
  const submit=el('button','','Сверить с выдачами');
  submit.type='submit';
  submit.disabled=true;
  const uploadStatus=el('p','delivery-source');
  uploadStatus.setAttribute('role','status');
  const status=el('p','camera-schedule-status');
  status.setAttribute('role','status');
  const result=el('div','camera-schedule-result');
  form.append(dayLabel,uploadArea,submit);
  const permanent=el('details','camera-correction-box');
  permanent.append(el('summary','','Постоянные исключения'));
  const rules=el('div','camera-correction-body');
  const help=el('p','delivery-muted','Не учитывать этих сотрудников на всех датах, даже если в графике стоит «Ф». Выдачи и таблица не меняются.');
  const list=el('div','camera-exclusion-list');
  const nameInput=el('input');
  nameInput.type='text';
  nameInput.maxLength=160;
  nameInput.placeholder='Фамилия или ФИО';
  nameInput.setAttribute('aria-label','Фамилия или ФИО');
  const add=el('button','secondary','Добавить');
  add.type='button';
  const notice=el('p','delivery-source');
  notice.setAttribute('role','status');
  rules.append(help,list,nameInput,add,notice);
  permanent.append(rules);

  let rulesBusy=false;
  async function loadRules(method='GET', name=''){
    if(rulesBusy||!permitted())return;
    if(method!=='GET'&&!name.trim()){notice.textContent='Введите фамилию или ФИО.';return;}
    rulesBusy=true;
    add.disabled=true;
    notice.textContent='';
    try{
      const data=await api('/api/delivery-schedule/camera-exclusions',
        method==='GET'?{}:{method,body:JSON.stringify({name})});
      list.replaceChildren();
      for(const rule of data.names){
        const row=el('div','camera-exclusion-row');
        const remove=el('button','secondary','Убрать');
        remove.type='button';
        remove.setAttribute('aria-label','Убрать · '+rule);
        remove.onclick=()=>loadRules('DELETE',rule);
        row.append(el('span','',rule),remove);
        list.append(row);
      }
      if(!data.names.length)list.append(el('p','delivery-muted','Пока нет исключений.'));
      if(method!=='GET'){
        nameInput.value='';
        resetReport();
        compare();
      }
    }catch(error){notice.textContent=error.message;}finally{rulesBusy=false;add.disabled=false;}
  }
  add.onclick=()=>loadRules('POST',nameInput.value);
  permanent.addEventListener('toggle',()=>{if(permanent.open)loadRules();});
  body.append(form,uploadStatus,status,result,permanent);
  panel.append(heading,body);
  let workbook=null,uploading=false,comparing=false,publishing=false,revision=0;
  const openVenues=new Set();
  const canCompare=()=>Boolean(workbook)||googleAvailable();
  const appendWorkbook=data=>{
    if(workbook)data.append('file',workbook);
    else data.append('source','google');
  };
  const updateControls=()=>{
    upload.disabled=uploading;
    day.disabled=comparing||publishing;
    google.hidden=!googleAvailable()||!workbook;
    submit.disabled=!canCompare()||comparing||uploading||publishing;
    const publish=result.querySelector('.camera-publication-action');
    if(publish)publish.disabled=comparing||uploading||publishing;
  };

  function cameraSchedulePerson(person){
    const camera=person.suggested_camera;
    return camera ? person.name+' · '+camera.code+' ('+camera.model+') на складе' : person.name;
  }

  async function setPreparation(report,venue,name,code,remove=false){
    if(comparing||!permitted()||!canCompare()||day.value!==report.date||!code)return;
    const request=++revision;
    const data=new FormData();
    for(const [key,value] of Object.entries({day:report.date,venue,name,code,remove}))data.append(key,value);
    appendWorkbook(data);
    comparing=true;
    updateControls();
    result.setAttribute('aria-busy','true');
    status.textContent=remove?'Снимаем камеру со сборки…':'Сохраняем сборку…';
    try{
      const fresh=await api('/api/delivery-schedule/camera-packing',{method:'POST',body:data});
      if(request!==revision||!permitted())return;
      renderCameraSchedule(result,fresh);
      status.textContent=remove?'Камера снята со сборки.':'Камера добавлена в сборку.';
    }catch(error){
      if(request===revision)status.textContent=error.message;
    }finally{
      if(request===revision){
        comparing=false;
        result.removeAttribute('aria-busy');
        updateControls();
      }
    }
  }

  function renderPacking(report){
    const pack=el('section','camera-packing');
    pack.append(el('h4','','Сборка по площадкам'));
    for(const venue of report.venues){
      const panel=el('details','camera-packing-venue');
      const prepared=venue.deliver.filter(person=>person.packed_camera&&!person.packed_camera.issue).length;
      panel.open=openVenues.has(venue.name);
      panel.addEventListener('toggle',()=>{
        if(!panel.isConnected)return;
        if(panel.open)openVenues.add(venue.name);else openVenues.delete(venue.name);
      });
      const summary=el('summary');
      summary.append(el('strong','',venue.name),el('span','',
        venue.deliver.length?'Собрано '+prepared+' из '+venue.deliver.length:'На руках · '+venue.held.length));
      panel.append(summary);
      const rows=el('div','camera-packing-rows');
      for(const person of venue.deliver){
        const row=el('div','camera-packing-row');
        const description=el('div');
        const camera=person.packed_camera;
        description.append(el('strong','',person.name),el('span',camera?.issue?'camera-packing-issue':'',
          camera?[camera.code,camera.issue||'Собрано'].join(' · '):
            person.suggested_camera?'Подготовить · '+person.suggested_camera.code:'Подготовить камеру'));
        const action=el('button','secondary delivery-control',camera?'Снять':'Сканировать QR');
        action.type='button';
        action.setAttribute('aria-label',action.textContent+' · '+person.name);
        action.onclick=()=>camera?
          setPreparation(report,venue.name,person.name,camera.code,true):
          scan17(code=>setPreparation(report,venue.name,person.name,code));
        row.append(description,action);rows.append(row);
      }
      for(const person of venue.held){
        const row=el('div','camera-packing-row');
        row.append(el('strong','',person.name),el('span','camera-packing-held',
          'Уже на руках'+(person.camera_codes?.length?' · '+person.camera_codes.join(', '):'')));
        rows.append(row);
      }
      panel.append(rows);
      pack.append(panel);
    }
    for(const person of report.other_preparations||[]){
      const row=el('div','camera-packing-row camera-packing-other');
      const description=el('div');
      description.append(el('strong','',person.name),el('span','camera-packing-issue',
        'Вне текущей сверки · '+person.venue+' · '+person.code));
      const action=el('button','secondary delivery-control','Снять');
      action.type='button';
      action.setAttribute('aria-label','Снять · '+person.name);
      action.onclick=()=>setPreparation(report,person.venue,person.name,person.code,true);
      row.append(description,action);pack.append(row);
    }
    if(report.expected_returns?.length){
      const waiting=el('details','camera-packing-venue');
      const heading=el('summary');
      heading.append(el('strong','','Ожидаем возврат'),el('span','',report.expected_returns.length));
      waiting.append(heading);
      const list=el('ul','camera-packing-waiting');
      for(const row of report.expected_returns)list.append(el('li','',
        [row.code,row.model,row.name].filter(Boolean).join(' · ')));
      waiting.append(list);
      pack.append(waiting);
    }
    if(pack.children.length>1)result.append(pack);
  }

  function renderCameraSchedule(result, report){
    const date=cameraScheduleDate(report.date);
    const card=el('article','camera-schedule-card');
    const hero=el('header','camera-schedule-hero');
    const shiftDate=el('time','camera-schedule-date',
      'Москва / '+new Intl.DateTimeFormat('ru-RU',{weekday:'long',day:'numeric',month:'long',timeZone:'UTC'})
        .format(new Date(report.date+'T12:00:00Z')));
    shiftDate.dateTime=report.date;
    const icon=el('span','camera-schedule-icon');
    icon.setAttribute('aria-hidden','true');
    icon.append(el('span'));
    hero.append(shiftDate,el('h3','','Фотоаппараты'),el('p','','Выдача и доставка по площадкам'),icon);
    const exclusions=(report.excluded||[]).filter(person=>!person.permanent);
    if(exclusions.length)hero.append(el('p','camera-exclusion-pill','Исключения: '+exclusions.map(p=>p.name).join(', ')));

    const body=el('div','camera-schedule-body');
    const sectionHeader=el('div','camera-schedule-section-title');
    const count=report.deliver+report.held;
    const peopleLabel=new Intl.PluralRules('ru').select(count)==='few'?'человека':'человек';
    sectionHeader.append(el('h4','','Распределение по площадкам'),el('span','',count+' '+peopleLabel));
    body.append(cameraScheduleStats(el,report),
      el('p','camera-schedule-freshness','На складе: '+report.stock+' · Площадок доставки: '+report.delivery_venues),
      sectionHeader);

    appendCameraVenues(el,body,report);
    for(const venue of report.venues){
      for(const person of venue.deliver){
        const camera=person.suggested_camera;
        if(!camera) continue;
        const note=el('p','camera-schedule-stock');
        note.append(el('strong','',person.name),el('span','',camera.model+' ('+camera.code+') числится на складе'));
        body.append(note);
      }
    }
    body.append(el('p','camera-schedule-freshness','По открытым выдачам Беты на момент сверки'));
    if((report.corrections||[]).length)body.append(el('p','camera-schedule-freshness','* Ручная корректировка отчёта, без изменения выдачи'));
    if(report.review&&permitted()){
      const publish=el('button','camera-publication-action','Опубликовать на главной');
      publish.type='button';
      const announcement=el('p','camera-publication-status');
      announcement.setAttribute('role','status');
      publish.onclick=async()=>{
        if(!permitted()||comparing||uploading||publishing||day.value!==report.date)return;
        const request=revision;
        publishing=true;
        updateControls();
        announcement.textContent='Публикуем сводку…';
        try{
          const response=await api('/api/delivery-schedule/camera-publication',{
            method:'POST',body:JSON.stringify({review:report.review}),
          });
          if(permitted())published(response.report);
          if(request===revision)announcement.textContent='Сводка на '+date+' опубликована.';
        }catch(error){
          if(request===revision)announcement.textContent=error.message;
        }finally{
          publishing=false;
          updateControls();
        }
      };
      body.append(publish,announcement);
    }
    card.append(hero,body);
    result.replaceChildren(card);
    renderPacking(report);
    if(report.unmatched.length){
      const details=el('details','camera-schedule-review');
      details.append(el('summary','','Требуют проверки · '+report.unmatched.length));
      const list=el('ul');
      for(const person of report.unmatched) list.append(el('li','',person.name+' — '+person.reason));
      details.append(list);
      result.append(details);
    }
    const corrections=el('details','camera-correction-box');
    corrections.append(el('summary','','Исключения · '+exclusions.length+' / Корректировки · '+(report.corrections||[]).length));
    const correctionBody=el('div','camera-correction-body');
    for(const person of exclusions)correctionBody.append(el('p','camera-excluded-name',person.name+' — не учитывать'+(person.venue?' · '+person.venue:'')));
    if(currentUser?.role==='admin'&&!currentUser?.preview_role){
      const candidates=new Set([...report.venues.flatMap(v=>[...v.deliver,...v.held]).map(p=>p.name),...report.unmatched.map(p=>p.name),...exclusions.map(p=>p.name)]);
      const name=el('select'),action=el('select'),venue=el('select');
      name.setAttribute('aria-label','Сотрудник');
      action.setAttribute('aria-label','Корректировка');
      venue.setAttribute('aria-label','Новая площадка');
      name.add(new Option('Выберите сотрудника',''));
      [...candidates].sort((a,b)=>a.localeCompare(b,'ru')).forEach(n=>name.add(new Option(n,n)));
      for(const [v,t] of [['exclude','Не учитывать на эту дату'],['held','Камера уже на руках'],['delivery','Нужно привезти камеру'],['venue','Изменить площадку'],['reset','Сбросить ручные изменения']])action.add(new Option(t,v));
      venue.add(new Option('Выберите площадку',''));
      for(const option of report.available_venues||[])venue.add(new Option(option,option));
      for(const p of exclusions)if(p.venue&&!Array.from(venue.options).some(o=>o.value===p.venue))venue.add(new Option(p.venue,p.venue));
      venue.classList.add('hidden');
      const save=el('button','secondary','Применить');
      save.type='button';
      save.disabled=true;
      const update=()=>{venue.classList.toggle('hidden',action.value!=='venue');save.disabled=comparing||!name.value||(action.value==='venue'&&!venue.value);};
      name.onchange=action.onchange=venue.onchange=update;
      save.onclick=async()=>{
        if(comparing||!permitted()||!canCompare()||day.value!==report.date||!name.value)return;
        const req=++revision;
        const data=new FormData();
        data.append('day',report.date);appendWorkbook(data);
        data.append('name',name.value);data.append('action',action.value);data.append('venue',venue.value);
        comparing=true;updateControls();update();
        status.textContent='Сохраняем корректировку…';
        try{
          const fresh=await api('/api/delivery-schedule/camera-correction',{method:'POST',body:data});
          if(req!==revision||!permitted())return;
          renderCameraSchedule(result,fresh);
          result.querySelector('.camera-correction-box').open=true;
          status.textContent='Корректировка сохранена на выбранную дату.';
        }catch(e){if(req===revision)status.textContent=e.message;}
        finally{if(req===revision){comparing=false;updateControls();update();}}
      };
      correctionBody.append(el('p','delivery-muted','Изменения действуют только на выбранную дату и не изменяют складские выдачи.'),name,action,venue,save);
    }
    corrections.append(correctionBody);
    result.append(corrections);
    const copy=el('button','secondary','Скопировать сводку');
    copy.type='button';
    copy.onclick=()=>{
      const lines=['Фотоаппараты · Москва · '+date,
        'Привезти: '+report.deliver+' · На руках: '+report.held+' · Площадок доставки: '+report.delivery_venues];
      for(const venue of report.venues){
        lines.push('',venue.name);
        if(venue.deliver.length) lines.push('Привезти ('+venue.deliver.length+'): '+venue.deliver.map(cameraSchedulePerson).join(', '));
        if(venue.held.length) lines.push('На руках ('+venue.held.length+'): '+venue.held.map(person=>person.name).join(', '));
      }
      if(report.unmatched.length){
        lines.push('','Требуют проверки');
        for(const person of report.unmatched) lines.push(person.name+' — '+person.reason);
      }
      if(exclusions.length)lines.push('','Исключены: '+exclusions.map(p=>p.name).join(', '));
      if((report.corrections||[]).length)lines.push('','Ручные корректировки: '+report.corrections.map(p=>p.name).join(', '));
      return copyText(lines.join('\n'));
    };
    const download=el('button','secondary','Сохранить JPEG');
    download.type='button';
    download.onclick=async()=>{
      download.disabled=true;
      try{
        const blob=await createScheduleImage({title:'Фотоаппараты по графику',date,
          sections:[[report,'Фотоаппараты']],exclusions,corrections:report.corrections||[],formatPerson:cameraSchedulePerson});
        const url=URL.createObjectURL(blob);
        const anchor=el('a');
        anchor.href=url;
        anchor.download='Сводка-'+report.date+'.jpg';
        document.body.append(anchor);
        anchor.click();
        anchor.remove();
        setTimeout(()=>URL.revokeObjectURL(url),30_000);
      }catch(error){status.textContent=error.message;}finally{download.disabled=false;}
    };
    result.append(copy,download);
  }

  function resetReport(){
    ++revision;
    comparing=false;
    result.replaceChildren();
    result.removeAttribute('aria-busy');
    openVenues.clear();
    status.textContent='';
    updateControls();
  }
  async function compare(){
    if(!panel.open||!permitted()||!canCompare()||!day.value||uploading||comparing||publishing)return;
    const request=++revision;
    const data=new FormData();
    data.append('day',day.value);
    appendWorkbook(data);
    comparing=true;
    updateControls();
    status.textContent='Сверяем график с открытыми выдачами…';
    try{
      const report=await api('/api/delivery-schedule/camera-preview',{method:'POST',body:data});
      if(request!==revision||!permitted())return;
      renderCameraSchedule(result,report);
      status.textContent='';
    }catch(error){
      if(request===revision){
        result.replaceChildren();
        status.textContent=error.networkError?'Нет связи со складом. Повторите сверку.':error.message;
      }
    }finally{
      if(request===revision){
        comparing=false;
        updateControls();
      }
    }
  }
  form.onsubmit=event=>{event.preventDefault();compare();};
  day.onchange=()=>{
    if(day.value)datePreference('camera',day.value);
    resetReport();
  };
  panel.addEventListener('toggle',()=>{
    if(panel.open&&!result.firstChild)compare();
  });
  const controller={
    panel,
    openForDate(value){
      if(day.value!==value){day.value=value;day.onchange();}
      panel.open=true;
      panel.scrollIntoView({block:'start'});
      compare();
    },
    setAccess(show){
      if(!show&&!panel.classList.contains('hidden'))resetReport();
      panel.classList.toggle('hidden',!show);
      if(!show){panel.open=false;permanent.open=false;list.replaceChildren();nameInput.value='';}
    },
    setWorkbook(file,data){
      workbook=file;
      filename.textContent=file?.name||(googleAvailable()?'График МСК':'');
      filename.title=filename.textContent;
      day.value=datePreference('camera')||offset(localDate(),1);
      if(data)day.value=chooseDay(data,day.value);
      if(file&&day.value)datePreference('camera',day.value);
      uploadStatus.textContent='';
      resetReport();
      if(panel.open)compare();
    },
    setUploading(value){
      uploading=value;
      updateControls();
      if(!uploading&&panel.open&&!result.firstChild)compare();
    },
    notifyUpload(message){uploadStatus.textContent=message;},
  };
  upload.onclick=()=>chooseFile(controller);
  return controller;
}

function installStaffSchedule(anchor,{el,localDate,offset,chooseDay,permitted,chooseFile,readWorkbook,datePreference,googleAvailable,clearWorkbook}){
  const panel=el('details','delivery-panel staff-panel hidden');
  panel.id='staff-schedule-panel';
  const heading=el('summary','delivery-heading');
  heading.append(el('strong','r184-admin-dot r184-admin-inline','График сотрудников'));
  const body=el('div','delivery-body');
  const bar=el('div','delivery-bar');
  const datePicker=el('div','delivery-date-picker hidden');
  const previous=el('button','delivery-control delivery-arrow','‹');
  const next=el('button','delivery-control delivery-arrow','›');
  for(const [button,label] of [[previous,'Предыдущая неделя'],[next,'Следующая неделя']]){
    button.type='button';
    button.title=label;
    button.setAttribute('aria-label',label);
  }
  const dateInput=el('input','delivery-date');
  dateInput.type='date';
  dateInput.setAttribute('aria-label','Дата недели графика');
  datePicker.append(previous,dateInput,next);
  const upload=el('button','delivery-control delivery-excel','Загрузить Excel');
  upload.type='button';
  const range=el('span','staff-week-range');
  const google=el('button','delivery-control','График МСК');
  google.type='button';
  google.onclick=clearWorkbook;
  bar.append(datePicker,upload,google,range);
  const filename=el('p','delivery-source schedule-filename');
  const notice=el('p','delivery-source');
  notice.setAttribute('role','status');
  const content=el('div','staff-content');
  body.append(bar,filename,notice,content);
  panel.append(heading,body);
  anchor.before(panel);

  const calendar=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
  const formatDate=iso=>iso.slice(8,10)+'.'+iso.slice(5,7);
  const colorOf=row=>/^#[0-9a-f]{6}$/i.test(row.venue_color||'')?row.venue_color.toUpperCase():'';
  const venueOf=row=>row.venue||'Площадка не указана';
  let request=0,loaded='',workbook=null,uploaded=null,uploading=false;
  let venueFilter='',colorFilter=null;

  function marker(color){
    const node=el('span','staff-color');
    if(color)node.style.backgroundColor=color;
    node.setAttribute('aria-hidden','true');
    return node;
  }

  function draw(data,selected){
    content.replaceChildren();
    datePicker.classList.toggle('hidden',!!data.review_date);
    range.textContent=formatDate(data.start)+' – '+formatDate(data.end);
    if(!data.meta){
      content.append(el('p','delivery-muted','Загрузите Excel, чтобы посмотреть неделю.'));
      return;
    }
    if(data.meta.format_version<2){
      content.append(el('p','delivery-muted','Загрузите Excel заново для полного состава.'));
    }
    const shifts=(data.rows||[]).filter(row=>row.status!=='excluded');
    if(!shifts.length){
      content.append(el('p','delivery-muted','На эту неделю назначений нет.'));
      return;
    }
    const venues=[...new Set(shifts.map(venueOf))].sort((a,b)=>a.localeCompare(b,'ru'));
    const colors=new Map();
    for(const shift of shifts){
      const color=colorOf(shift);
      if(!colors.has(color))colors.set(color,new Set());
      colors.get(color).add(venueOf(shift));
    }
    if(!venues.includes(venueFilter))venueFilter='';
    if(!colors.has(colorFilter))colorFilter=null;

    const card=el('section','staff-table-card');
    const filters=el('div','staff-filters');
    const venueLabel=el('label','staff-venue-filter','Площадка');
    const venueSelect=el('select');
    venueSelect.setAttribute('aria-label','Площадка');
    venueSelect.add(new Option('Все площадки',''));
    for(const venue of venues)venueSelect.add(new Option(venue,venue));
    venueSelect.value=venueFilter;
    venueLabel.append(venueSelect);
    const colorField=el('fieldset','staff-color-filter');
    const colorButtons=el('div','staff-color-options');
    colorField.append(el('legend','','Цвет смены'),colorButtons);
    const filterButtons=new Map();
    const choices=[[null,'Все цвета'], ...[...colors].map(([color,names])=>[
      color,color?[...names].sort((a,b)=>a.localeCompare(b,'ru')).join(', ')+' · '+color:'Без цвета'
    ])];
    for(const [color,label] of choices){
      const button=el('button','staff-filter-chip',color===null?'Все':undefined);
      button.type='button';
      button.title=label;
      button.setAttribute('aria-label',label);
      button.setAttribute('aria-pressed',String(color===colorFilter));
      if(color!==null)button.append(marker(color));
      button.onclick=()=>{
        colorFilter=color;
        for(const [value,control] of filterButtons)control.setAttribute('aria-pressed',String(value===colorFilter));
        drawRows();
      };
      filterButtons.set(color,button);
      colorButtons.append(button);
    }
    venueSelect.onchange=()=>{venueFilter=venueSelect.value;drawRows();};
    filters.append(venueLabel,colorField);
    const tableContent=el('div','staff-table-content');
    card.append(filters,tableContent);
    content.append(card);

    function drawRows(){
      const people=new Map();
      for(const shift of shifts){
        if(venueFilter&&venueOf(shift)!==venueFilter)continue;
        if(colorFilter!==null&&colorOf(shift)!==colorFilter)continue;
        const key=JSON.stringify([shift.person,shift.department]);
        if(!people.has(key))people.set(key,{name:shift.person,department:shift.department,days:new Map()});
        const days=people.get(key).days;
        if(!days.has(shift.work_date))days.set(shift.work_date,[]);
        days.get(shift.work_date).push(shift);
      }
      const staff=[...people.values()].sort((a,b)=>a.name.localeCompare(b.name,'ru')||a.department.localeCompare(b.department,'ru'));
      const count=staff.length;
      const noun=new Intl.PluralRules('ru').select(count)==='few'?'человека':'человек';
      const total=el('p','staff-total',count+' '+noun);
      total.setAttribute('role','status');
      tableContent.replaceChildren(total);
      if(!count){
        tableContent.append(el('p','delivery-muted','Нет смен по выбранным фильтрам.'));
        return;
      }

      const scroll=el('div','staff-scroll');
      const table=el('table','staff-grid');
      table.setAttribute('aria-label','График сотрудников на неделю');
      const thead=el('thead'),header=el('tr'),nameHeader=el('th','','Сотрудник');
      nameHeader.scope='col';
      header.append(nameHeader);
      const days=calendar.map((_,i)=>offset(data.start,i));
      days.forEach((day,i)=>{
        const th=el('th',day===selected?'staff-today':'');
        th.scope='col';
        th.title=formatDate(day);
        th.append(el('span','',calendar[i]),el('small','',day.slice(8,10)));
        header.append(th);
      });
      thead.append(header);
      const grid=el('tbody'),detail=el('p','staff-selection');
      detail.setAttribute('aria-live','polite');
      let active;
      for(const person of staff){
        const row=el('tr'),name=el('th','staff-name',person.name);
        name.scope='row';
        name.title=[person.name,person.department].filter(Boolean).join(' · ');
        row.append(name);
        for(const day of days){
          const cell=el('td',day===selected?'staff-today':'');
          const entries=person.days.get(day)||[];
          if(entries.length){
            const slot=el('button','staff-slot');
            slot.type='button';
            slot.setAttribute('aria-pressed','false');
            const marks=new Set(entries.map(colorOf));
            for(const color of marks)slot.append(marker(color));
            if(entries.some(entry=>entry.status==='delivery'))slot.append(el('span','staff-photo-flag','Ф'));
            const descriptions=[...new Set(entries.map(entry=>[
              venueOf(entry),entry.status==='delivery'?'Фотоаппарат':'',entry.assignment
            ].filter(Boolean).join(' · ')))];
            const description=[person.name,formatDate(day),...descriptions].join(' · ');
            slot.title=description;
            slot.setAttribute('aria-label',description);
            slot.onclick=()=>{
              active?.setAttribute('aria-pressed','false');
              active=slot;
              slot.setAttribute('aria-pressed','true');
              detail.textContent=description;
            };
            cell.append(slot);
          }else cell.append(el('span','staff-empty','—'));
          row.append(cell);
        }
        grid.append(row);
      }
      table.append(thead,grid);
      scroll.append(table);
      tableContent.append(scroll,detail);
    }

    drawRows();
  }

  async function load(force=false){
    if(!panel.open||!permitted()||uploading)return;
    let day=dateInput.value||localDate();
    dateInput.value=day;
    if(!force&&loaded===day)return;
    const revision=++request;
    if(!uploaded){
      range.textContent='';
      content.replaceChildren(el('p','delivery-muted','Загружаем график…'));
    }
    try{
      if(workbook){
        if(!uploaded){
          const data=await readWorkbook(workbook);
          if(revision!==request||!panel.open||!permitted())return;
          uploaded=data;
          day=chooseDay(data,day);
          dateInput.value=day;
        }
        const daysFromMonday=(new Date(day+'T12:00:00Z').getUTCDay()+6)%7;
        const start=offset(day,-daysFromMonday),end=offset(start,6);
        draw({start,end,meta:uploaded,rows:uploaded.rows.filter(row=>row.work_date>=start&&row.work_date<=end)},day);
        datePreference('staff',day);
      }else{
        let data;
        if(googleAvailable()){
          const body=new FormData();
          body.append('source','google');
          body.append('day',day);
          const week=await api('/api/delivery-schedule/week-preview',{method:'POST',body});
          data={start:week.first_date,end:week.last_date,meta:week,rows:week.rows};
        }else data=await api('/api/delivery-schedule/week?date='+encodeURIComponent(day),{cache:'no-store'});
        if(revision!==request||!panel.open||!permitted())return;
        draw(data,data.review_date||day);
        if(data.review_date)dateInput.value=data.review_date;
      }
      loaded=dateInput.value;
    }catch(error){
      if(revision!==request||!panel.open||!permitted())return;
      loaded='';
      content.replaceChildren(el('p','delivery-error','Не удалось загрузить график: '+error.message));
    }
  }

  const step=days=>{dateInput.value=offset(dateInput.value||localDate(),days);load();};
  previous.onclick=()=>step(-7);
  next.onclick=()=>step(7);
  dateInput.onchange=()=>load();
  panel.addEventListener('toggle',()=>load());
  const controller={
    setAccess(show){
      panel.classList.toggle('hidden',!show);
      if(!show)panel.open=false;
    },
    setWorkbook(file,data){
      ++request;
      workbook=file;
      uploaded=data;
      loaded='';
      venueFilter='';
      colorFilter=null;
      datePicker.classList.add('hidden');
      range.textContent='';
      content.replaceChildren();
      filename.textContent=file?'Excel: '+file.name:googleAvailable()?'График МСК':'';
      google.hidden=!googleAvailable()||!file;
      notice.textContent='';
      dateInput.value=datePreference('staff')||localDate();
      if(data)dateInput.value=chooseDay(data,dateInput.value);
      if(panel.open)load();
    },
    setUploading(value){
      uploading=value;
      upload.disabled=value;
      if(!uploading&&panel.open)load();
    },
    notifyUpload(message){notice.textContent=message;},
  };
  upload.onclick=()=>chooseFile(controller);
  return controller;
}
