/* Staff rota and equipment delivery plan. */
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

function scheduleForm(file,fields={}){
  const data=new FormData();
  for(const [name,value] of Object.entries(fields))data.append(name,value);
  if(file)data.append('file',file);
  else data.append('source','google');
  return data;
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
  const canReview=()=>currentUser?.can_review_cameras===true;
  const hasGoogle=()=>currentUser?.has_google_schedule===true;
  const documentUrl=new URL(location.href);
  const telegramDocument=documentUrl.searchParams.get('schedule_document');
  const telegramUploadPath='/api/delivery-schedule/telegram-upload';

  async function openScheduleBot(){
    const {o,b}=overlay17('Загрузить Excel через бот');
    const status=el('p','delivery-source','Готовим переход в личный чат…');
    status.setAttribute('role','status');
    b.append(status);
    try{
      const {url}=await api(telegramUploadPath,{method:'POST'});
      if(!o.isConnected||!permitted())return;
      status.textContent='Отправьте боту файл .xlsx в личном чате. Затем нажмите «Открыть график» в ответе бота.';
      const chat=el('a','delivery-bot-chat','Открыть чат с ботом');
      chat.href=url;
      chat.target='_blank';
      chat.rel='noopener';
      chat.onclick=event=>{
        if(typeof tg.openTelegramLink!=='function')return;
        try{
          tg.openTelegramLink(chat.href);
          event.preventDefault();
          o.remove();
        }catch{}
      };
      b.append(chat);
    }catch(error){
      status.textContent=error.networkError?'Нет связи со складом. Повторите попытку.':error.message;
    }
  }

  function workbookPicker(onFile){
    const control=el('button','schedule-field schedule-upload-control');
    control.type='button';
    control.append(el('span','schedule-field-text','Загрузить Excel'));
    const input=el('input','schedule-native-upload');
    input.type='file';
    input.tabIndex=-1;
    input.setAttribute('aria-hidden','true');
    control.onclick=()=>{
      if(!permitted())return;
      if(tg.initData){
        haptic('light');
        openScheduleBot();
        return;
      }
      try{
        if(typeof input.showPicker==='function')input.showPicker();
        else input.click();
      }catch{
        input.click();
      }
      haptic('light');
    };
    input.onchange=()=>{
      const file=input.files[0];
      input.value='';
      if(file)onFile(file);
    };
    const browser=el('button','secondary schedule-browser-upload','Загрузить через браузер');
    browser.type='button';
    browser.hidden=!tg.initData;
    browser.onclick=async()=>{
      if(!permitted())return;
      browser.disabled=true;
      try{await issueWebCode('site');}
      finally{browser.disabled=false;}
    };
    return {control,input,browser};
  }
  const readWorkbook=(file,day)=>api('/api/delivery-schedule/week-preview',{
    method:'POST',body:scheduleForm(file,day?{day}:{}),
  });

  let owner=null,workbookFile=null,uploading=false,accountRequest=0;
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
  const options={el,localDate,offset,chooseDay,permitted,hasGoogle,workbookPicker,importWorkbook,readWorkbook,datePreference};
  const activity=main.querySelector('#main-activity');
  const publication=installCameraPublication({el,main,activity});
  const camera=installCameraSchedule({...options,permitted:canReview,published:publication.show,
    onScheduleChanged:()=>attention.refresh()});
  if(activity)activity.after(camera.panel);else main.querySelector('#items-list')?.before(camera.panel);
  const staff=installStaffSchedule(camera.panel,options);
  const panels=[camera,staff];
  const attention=installShiftAttention(camera.panel,{el,localDate,permitted,canReview,hasGoogle,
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
    useWorkbook(null,null);
    for(const panel of panels)panel.setUploading(false);
    if(next!==null){
      if(/^\d{1,15}$/.test(telegramDocument||'')&&documentUrl.searchParams.has('schedule_document')){
        const target=canReview()?camera:staff;
        target.panel.open=true;
        importWorkbook(target,readTelegramWorkbook).then(imported=>{
          if(!imported||revision!==accountRequest)return;
          documentUrl.searchParams.delete('schedule_document');
          history.replaceState(history.state,'',documentUrl);
        });
        return;
      }
      if(hasGoogle())return;
      scheduleWorkbookStorage(next).then(saved=>{
        if(saved&&revision===accountRequest&&!workbookFile)useWorkbook(saved,null);
      }).catch(()=>{});
    }
  }
  async function readTelegramWorkbook(){
    const response=await fetch(telegramUploadPath+'?'+new URLSearchParams({document:telegramDocument}),{
      headers:authHeaders17(),credentials:'same-origin',
    });
    if(!response.ok){
      const data=await response.json().catch(()=>({}));
      throw new Error(data.detail||'Не удалось получить Excel из Telegram.');
    }
    const name=decodeURIComponent(response.headers.get('X-Workbook-Filename')||'график.xlsx');
    const blob=await response.blob();
    return new File([blob],name,{type:blob.type});
  }

  async function importWorkbook(target,getWorkbook){
    if(!permitted()||uploading)return;
    const revision=accountRequest;
    const account=owner;
    uploading=true;
    for(const panel of panels)panel.setUploading(true);
    target.notifyUpload('Загружаем Excel…');
    try{
      const file=await getWorkbook();
      if(revision!==accountRequest||!permitted())return;
      if(!/\.xlsx$/i.test(file.name)||file.size>8_000_000){
        target.notifyUpload('Выберите файл .xlsx размером до 8 МБ.');
        return;
      }
      const data=await readWorkbook(file);
      if(revision!==accountRequest||!permitted())return;
      useWorkbook(file,data);
      target.notifyUpload('');
      scheduleWorkbookStorage(account,file).catch(()=>{
        if(revision===accountRequest&&workbookFile===file){
          target.notifyUpload('Файл открыт. Браузер не смог сохранить его для следующего входа.');
        }
      });
      return true;
    }catch(error){
      if(revision===accountRequest){
        target.notifyUpload(error.networkError||error.name==='TypeError'?'Нет связи со складом. Повторите загрузку.':error.message);
      }
    }finally{
      if(revision===accountRequest){
        uploading=false;
        for(const panel of panels)panel.setUploading(false);
      }
    }
  }
  const initBefore=init;
  init=async()=>{const result=await initBefore();updateAccess();publication.refresh();return result;};
  const loadBefore=loadItems;
  loadItems=async(...args)=>{const result=await loadBefore(...args);updateAccess();return result;};
}

function cameraScheduleDate(day){
  return new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'})
    .format(new Date(day+'T12:00:00Z'));
}

function cameraScheduleStats(el,stats){
  const summary=el('div','camera-schedule-summary');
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
    const employee=currentUser?.role==='employee';
    const key=JSON.stringify([report,employee]);
    if(rendered===key)return;
    rendered=key;
    const anchor=employee&&equipment?equipment:defaultAnchor;
    if(host.nextElementSibling!==anchor)anchor.before(host);
    if(!report){
      host.replaceChildren();
      return;
    }
    const previous=host.querySelector('button[aria-expanded="true"]');
    const open=previous?.dataset.date===report.date;
    const card=el('article','camera-schedule-card camera-publication-card');
    const body=el('div','camera-schedule-body');
    const title=el('h2','','Сводка по камерам на '+cameraScheduleDate(report.date));
    const details=el('div','camera-publication-details');
    details.id='published-camera-venues';
    appendCameraVenues(el,details,report,'Распределение по площадкам');
    body.append(title,cameraScheduleStats(el,[
      [report.deliver,'Привезти','delivery'],
      [report.held,'На руках','held'],
      [report.shortage,'Не хватает',report.shortage?'delivery':'total'],
    ]));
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
    if(!currentUser?.can_view_warehouse){render(null);return;}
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

function appendCameraVenues(el,body,report,label){
  if(report.venues.length){
    const table=el('table','camera-schedule-table');
    table.setAttribute('aria-label',label);
    const head=el('thead'),labels=el('tr');
    for(const [label,kind] of [['Площадка','locations'],['Привезти','delivery'],['На руках','held']]){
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

function installShiftAttention(anchor,{el,localDate,permitted,canReview,hasGoogle,getWorkbook,openCamera}){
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
    const request=++revision,day=localDate(),file=getWorkbook();
    const hasSchedule=canReview()&&Boolean(file||hasGoogle());
    refresh.disabled=true;
    content.replaceChildren();
    status.textContent='Обновляем данные на смену…';
    const [warehouse,cameras,vessels]=await Promise.allSettled([
      api('/api/delivery-schedule/shift-attention?day='+day),
      hasSchedule?api('/api/delivery-schedule/camera-preview',{method:'POST',body:scheduleForm(file,{day})}):null,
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
      hasSchedule?(cameras.reason?.message||'Сверка камер недоступна.'):'Загрузите Excel с графиком на сегодня.';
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

function installCameraSchedule({el,localDate,offset,chooseDay,permitted,hasGoogle,workbookPicker,importWorkbook,datePreference,onScheduleChanged,published}){
  const panel=el('details','delivery-panel camera-schedule-panel hidden');
  panel.id='camera-schedule-entry';
  const heading=el('summary','delivery-heading');
  heading.append(el('strong','r184-admin-dot r184-admin-inline','Фотоаппараты по графику'));
  const body=el('div','delivery-body');
  const form=el('form','camera-schedule-form');
  const dayLabel=el('label','camera-schedule-day-label','Дата смены');
  dayLabel.htmlFor='camera-schedule-day';
  const dateField=el('div','schedule-field camera-schedule-day');
  const dateText=el('span','schedule-field-text');
  dateText.setAttribute('aria-hidden','true');
  const day=el('input');
  day.id=dayLabel.htmlFor;
  day.type='date';
  day.required=true;
  dateField.append(dateText,day);
  const updateDate=()=>{dateText.textContent=day.value.split('-').reverse().join('.')||'Выбрать дату';};
  updateDate();
  const upload=workbookPicker(file=>importWorkbook(controller,()=>file));
  const filename=el('p','delivery-source schedule-filename');
  const submit=el('button','','Сверить с выдачами');
  submit.type='submit';
  submit.disabled=true;
  const uploadStatus=el('p','delivery-source');
  uploadStatus.setAttribute('role','status');
  const status=el('p','camera-schedule-status');
  status.setAttribute('role','status');
  const result=el('div','camera-schedule-result');
  const rules=el('details','camera-correction-box');
  rules.append(el('summary','','Постоянные исключения'));
  const rulesBody=el('div','camera-correction-body');
  const rulesForm=el('form','camera-rules-form');
  const rulesName=el('input');
  rulesName.id='camera-always-held-name';
  rulesName.required=true;
  rulesName.maxLength=160;
  rulesName.autocomplete='off';
  const rulesLabel=el('label','','Фамилия или ФИО как в графике');
  rulesLabel.htmlFor=rulesName.id;
  const rulesAdd=el('button','secondary','Добавить');
  rulesAdd.type='submit';
  rulesForm.append(rulesLabel,rulesName,rulesAdd);
  const rulesList=el('ul','camera-rules-list');
  const rulesStatus=el('p','delivery-muted camera-rules-status');
  rulesStatus.setAttribute('role','status');
  rulesBody.append(el('p','delivery-muted','Если у сотрудника есть смена с фотоаппаратом, он попадёт в «На руках».'),
    rulesForm,rulesList,rulesStatus);
  rules.append(rulesBody);
  form.append(dayLabel,dateField,upload.control,submit);
  body.append(form,upload.input,filename,uploadStatus,upload.browser,rules,status,result);
  panel.append(heading,body);
  let workbook=null,uploading=false,comparing=false,publishing=false,revision=0,shareOverlay=null,additionOverlay=null;
  let rulesBusy=false;
  const openVenues=new Set();
  const updateControls=()=>{
    upload.control.disabled=uploading;
    day.disabled=uploading||publishing;
    submit.disabled=(!workbook&&!hasGoogle())||comparing||uploading||publishing;
    const publish=result.querySelector('.camera-publication-action');
    if(publish)publish.disabled=comparing||uploading||publishing;
  };

  async function updateRules(method='GET',name){
    if(rulesBusy||!permitted())return;
    const owner=currentUser.tg_id;
    rulesBusy=true;
    rulesForm.inert=true;
    rulesList.inert=true;
    rulesStatus.textContent=method==='GET'?'Загружаем список…':'Сохраняем изменения…';
    try{
      const {names}=await api('/api/delivery-schedule/camera-always-held',{
        method,cache:'no-store',body:method==='GET'?undefined:JSON.stringify({name})
      });
      if(!permitted()||owner!==currentUser.tg_id)return;
      rulesList.replaceChildren(...names.map(name=>{
        const row=el('li','camera-rules-row');
        const remove=el('button','secondary','Убрать');
        remove.type='button';
        remove.setAttribute('aria-label','Убрать '+name+' из исключений');
        remove.onclick=()=>updateRules('DELETE',name);
        row.append(el('span','',name),remove);
        return row;
      }));
      if(method==='POST')rulesName.value='';
      rulesStatus.textContent=method==='POST'?'Исключение сохранено.':
        method==='DELETE'?'Исключение убрано.':names.length?'':'Список пока пуст.';
      if(method!=='GET'){
        resetReport();
        compare();
        onScheduleChanged();
      }
    }catch(error){
      if(permitted()&&owner===currentUser.tg_id)rulesStatus.textContent=error.message;
    }finally{
      rulesBusy=false;
      rulesForm.inert=false;
      rulesList.inert=false;
    }
  }
  rules.addEventListener('toggle',()=>{if(rules.open)updateRules();});
  rulesForm.onsubmit=event=>{
    event.preventDefault();
    const name=rulesName.value.trim();
    if(name)updateRules('POST',name);
  };

  function equipmentSchedulePerson(person){
    const item=person.suggested_camera;
    const name=person.name+(person.manual?' *':'');
    return item ? name+' · '+item.code+' ('+item.model+') на складе' : name;
  }

  async function shareSchedule(card,day){
    shareOverlay?.remove();
    const {o,b}=overlay17('Поделиться сводкой');
    shareOverlay=o;
    const remove=o.remove.bind(o);
    o.remove=()=>{
      shareOverlay=null;
      remove();
    };
    const notice=el('p','delivery-source','Готовим JPEG…');
    notice.setAttribute('role','status');
    b.append(notice);
    try{
      const blob=await createScheduleImage(card);
      if(!o.isConnected)return;
      if(blob.type!=='image/jpeg')throw new Error('JPEG encoding unavailable');
      const filename='Склад — фотоаппараты по графику — '+day+'.jpg';
      const file=new File([blob],filename,{type:'image/jpeg'});
      const shareData={files:[file]};
      const canShare=typeof navigator.share==='function'&&Boolean(navigator.canShare?.(shareData));
      const actions=el('div','camera-schedule-actions');
      const contents=el('p','delivery-muted','JPEG за '+cameraScheduleDate(day)+'. Ссылка действует 7 дней и открывается без входа.');
      const sharedImage=el('a','camera-schedule-share-link','Открыть JPEG по ссылке');
      sharedImage.target='_blank';
      sharedImage.rel='noopener noreferrer';
      sharedImage.hidden=true;
      let shareUrl='';
      btn17(actions,'Скопировать ссылку',async()=>{
        if(!permitted())return;
        if(shareUrl){
          await copyText(shareUrl);
          return;
        }
        notice.textContent='Создаём ссылку…';
        const data=new FormData();
        data.set('day',day);
        data.set('file',file);
        const request=api('/api/delivery-schedule/camera-share',{method:'POST',body:data})
          .then(result=>new URL(result.path,location.origin).href);
        let copied=false;
        if(navigator.clipboard?.write&&typeof ClipboardItem==='function'){
          const text=request.then(url=>new Blob([url],{type:'text/plain'}));
          // Keep the clipboard call in the tap handler on WebKit.
          text.catch(()=>{});
          try{
            await navigator.clipboard.write([new ClipboardItem({'text/plain':text})]);
            copied=true;
          }catch{}
        }
        try{
          shareUrl=await request;
          if(!o.isConnected)return;
          sharedImage.href=shareUrl;
          sharedImage.hidden=false;
          notice.textContent=copied?'Ссылка скопирована.':'Ссылка готова.';
          if(!copied)await copyText(shareUrl);
        }catch(error){
          notice.textContent=error.message;
        }
      },'');
      btn17(actions,'Скопировать JPEG',async()=>{
        try{
          await navigator.clipboard.write([new ClipboardItem({'image/jpeg':file})]);
          notice.textContent='JPEG скопирован.';
        }catch{
          notice.textContent=canShare?'Не удалось скопировать JPEG. Можно отправить файл через «Отправить JPEG».':
            'Не удалось скопировать JPEG. Можно скопировать ссылку или сохранить файл.';
        }
      });
      if(canShare){
        btn17(actions,'Отправить JPEG',async()=>{
          try{await navigator.share(shareData);}
          catch(error){
            if(error.name!=='AbortError')notice.textContent='Не удалось отправить JPEG. Можно сохранить файл.';
          }
        });
      }
      btn17(actions,'Сохранить JPEG',()=>{
        const link=el('a');
        const url=URL.createObjectURL(file);
        link.href=url;
        link.download=filename;
        b.append(link);
        link.click();
        link.remove();
        setTimeout(()=>URL.revokeObjectURL(url),30_000);
      });
      notice.textContent='';
      b.insertBefore(contents,notice);
      b.insertBefore(actions,notice);
      b.append(sharedImage);
    }catch(error){
      if(o.isConnected)notice.textContent='Не удалось создать JPEG. Закройте окно и повторите.';
    }
  }

  function showCameraAddition(report){
    if(comparing||publishing||uploading||!permitted()||day.value!==report.date)return;
    additionOverlay?.remove();
    const {o,b}=overlay17('Добавить фамилию');
    additionOverlay=o;
    const removeOverlay=o.remove.bind(o);
    o.remove=()=>{additionOverlay=null;removeOverlay();};
    b.append(el('p','delivery-muted','Только на '+cameraScheduleDate(report.date)));
    const form=el('form','camera-addition-form');
    const name=field17(form,'Фамилия или ФИО','');
    const venue=field17(form,'Площадка','');
    const venues=el('datalist');
    venues.id='camera-addition-venues';
    for(const place of report.available_venues||[])venues.append(new Option(place,place));
    venue.setAttribute('list',venues.id);
    for(const input of [name,venue]){
      input.required=true;
      input.maxLength=160;
      input.autocomplete='off';
    }
    const save=el('button','','Добавить в сводку');
    save.type='submit';
    const message=el('p','camera-schedule-status');
    message.setAttribute('role','status');
    form.append(venues,save,message);
    b.append(form);

    async function applyAddition(person,place,remove=false){
      if(comparing||publishing||uploading||!permitted()||day.value!==report.date)return;
      const request=++revision;
      comparing=true;
      updateControls();
      form.inert=true;
      message.textContent=remove?'Убираем из сводки…':'Добавляем в сводку…';
      try{
        const data=scheduleForm(workbook,{day:report.date,name:person,venue:place,remove});
        const fresh=await api('/api/delivery-schedule/camera-addition',{method:'POST',body:data});
        if(request!==revision||!permitted())return;
        if(o.isConnected)o.remove();
        renderCameraSchedule(result,fresh);
        status.textContent=remove?'Фамилия убрана из сводки.':'Фамилия добавлена на выбранную дату.';
        onScheduleChanged();
      }catch(error){
        if(request===revision&&o.isConnected)message.textContent=error.message;
      }finally{
        if(request===revision){
          comparing=false;
          updateControls();
          form.inert=false;
        }
      }
    }

    form.onsubmit=event=>{event.preventDefault();applyAddition(name.value,venue.value);};
    const additions=report.additions||[];
    if(additions.length){
      b.append(el('h4','','Разовые назначения'));
      const list=el('ul','camera-rules-list');
      for(const row of additions){
        const item=el('li','camera-rules-row');
        item.append(el('span','',row.name+' · '+row.venue));
        const remove=btn17(item,'Убрать',()=>applyAddition(row.name,row.venue,true));
        remove.setAttribute('aria-label','Убрать · '+row.name);
        list.append(item);
      }
      b.append(list);
    }
  }

  function renderEquipmentSchedule(body,report,label){
    body.append(cameraScheduleStats(el,scheduleSummaryCards(report)));
    if(Number.isInteger(report.stock)){
      body.append(el('p','camera-schedule-context','По графику '+(report.held+report.deliver)+' · На руках '+report.held));
    }

    appendCameraVenues(el,body,report,label+' по площадкам');
    for(const venue of report.venues){
      for(const person of venue.deliver){
        const item=person.suggested_camera;
        if(!item) continue;
        const note=el('p','camera-schedule-stock');
        note.append(el('strong','',person.name),el('span','',item.model+' ('+item.code+') числится на складе'));
        body.append(note);
      }
    }
  }

  function scheduleSummaryLines(report){
    const lines=['По графику: '+(report.held+report.deliver)+' · На руках: '+report.held
      +' · Площадок доставки: '+report.delivery_venues];
    if(Number.isInteger(report.stock)){
      const {inStock,shortage}=scheduleStockCounts(report);
      lines.push('На складе: '+inStock+' · Привезти: '+report.deliver+' · Не хватает: '+shortage);
    }else lines[0]+=' · Привезти: '+report.deliver;
    for(const venue of report.venues){
      lines.push('',venue.name);
      if(venue.deliver.length)lines.push('Привезти ('+venue.deliver.length+'): '+venue.deliver.map(equipmentSchedulePerson).join(', '));
      if(venue.held.length)lines.push('На руках ('+venue.held.length+'): '+venue.held.map(person=>person.name).join(', '));
    }
    return lines;
  }

  async function setPreparation(report,venue,name,code,remove=false){
    if(comparing||currentUser?.preview_role||!permitted()||(!workbook&&!hasGoogle())||day.value!==report.date||!code)return;
    const request=++revision;
    const data=scheduleForm(workbook,{day:report.date,venue,name,code,remove});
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
        row.append(description);
        if(!currentUser?.preview_role)row.append(action);
        rows.append(row);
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
      row.append(description);
      if(!currentUser?.preview_role)row.append(action);
      pack.append(row);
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
    shareOverlay?.remove();
    additionOverlay?.remove();
    const date=cameraScheduleDate(report.date);
    const exclusions=report.excluded||[];
    const manualCorrections=report.corrections||[];
    const reviews=report.unmatched;
    const title='Фотоаппараты';
    const card=el('article','camera-schedule-card');
    const hero=el('header','camera-schedule-hero');
    const shiftDate=el('time','camera-schedule-date',
      'Москва / '+new Intl.DateTimeFormat('ru-RU',{weekday:'long',day:'numeric',month:'long',timeZone:'UTC'})
        .format(new Date(report.date+'T12:00:00Z')));
    shiftDate.dateTime=report.date;
    hero.append(shiftDate,el('h3','',title));
    if(exclusions.length)hero.append(el('p','camera-exclusion-pill','Исключения по фотоаппаратам: '+exclusions.map(p=>p.name).join(', ')));

    card.append(hero);
    const reportBody=el('section','camera-schedule-body');
    renderEquipmentSchedule(reportBody,report,title);
    card.append(reportBody);
    const footer=el('footer','camera-schedule-body');
    footer.append(el('p','camera-schedule-freshness','Остатки и открытые выдачи на момент сверки'));
    if(manualCorrections.length||report.additions?.length)footer.append(el('p','camera-schedule-freshness','* Ручная корректировка отчёта, без изменения выдачи'));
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
      footer.append(publish,announcement);
    }
    card.append(footer);
    const actions=el('div','camera-schedule-actions');
    btn17(actions,'Добавить фамилию',()=>showCameraAddition(report),'secondary r184-admin-dot');
    const share=el('button','','Поделиться ссылкой');
    share.type='button';
    share.onclick=()=>{
      if(permitted())shareSchedule(card,report.date);
    };
    actions.append(share);
    result.replaceChildren(actions,card);
    renderPacking(report);
    if(reviews.length){
      const review=el('details','camera-schedule-review');
      review.append(el('summary','','Нужно проверить · '+reviews.length));
      const list=el('ul');
      for(const person of reviews)list.append(el('li','',person.name+' — '+person.reason));
      review.append(list);
      result.append(review);
    }
    const corrections=el('details','camera-correction-box');
    corrections.append(el('summary','','Корректировки фотоаппаратов · '+manualCorrections.length+' / Исключения · '+exclusions.length));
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
      for(const v of report.available_venues||[])venue.add(new Option(v,v));
      for(const p of exclusions)if(p.venue&&!Array.from(venue.options).some(o=>o.value===p.venue))venue.add(new Option(p.venue,p.venue));
      venue.classList.add('hidden');
      const save=el('button','secondary','Применить');
      save.type='button';
      save.disabled=true;
      const update=()=>{venue.classList.toggle('hidden',action.value!=='venue');save.disabled=comparing||!name.value||(action.value==='venue'&&!venue.value);};
      name.onchange=action.onchange=venue.onchange=update;
      save.onclick=async()=>{
        if(comparing||!permitted()||(!workbook&&!hasGoogle())||day.value!==report.date||!name.value)return;
        const req=++revision;
        const data=scheduleForm(workbook,{day:report.date,name:name.value,action:action.value,venue:venue.value});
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
      const lines=[title+' · Москва · '+date,...scheduleSummaryLines(report)];
      if(exclusions.length)lines.push('','Исключения по фотоаппаратам: '+exclusions.map(p=>p.name).join(', '));
      if(manualCorrections.length)lines.push('','Корректировки фотоаппаратов: '+manualCorrections.map(p=>p.name).join(', '));
      if(reviews.length){
        lines.push('','Нужно проверить');
        for(const person of reviews)lines.push(person.name+' — '+person.reason);
      }
      return copyText(lines.join('\n'));
    };
    actions.append(copy);
  }

  function resetReport(){
    ++revision;
    comparing=false;
    shareOverlay?.remove();
    additionOverlay?.remove();
    result.replaceChildren();
    result.removeAttribute('aria-busy');
    openVenues.clear();
    status.textContent='';
    updateControls();
  }
  async function compare(){
    if(!panel.open||!permitted()||(!workbook&&!hasGoogle())||!day.value||uploading||comparing||publishing)return;
    const request=++revision;
    const data=scheduleForm(workbook,{day:day.value});
    comparing=true;
    updateControls();
    status.textContent=workbook?'Сверяем график с открытыми выдачами…':'Загружаем неделю из Графика МСК…';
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
  day.oninput=updateDate;
  day.onchange=()=>{
    updateDate();
    if(day.value)datePreference('camera',day.value);
    resetReport();
    compare();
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
      if(!show){
        panel.open=false;
        rules.open=false;
        rulesName.value='';
        rulesList.replaceChildren();
        rulesStatus.textContent='';
      }
    },
    setWorkbook(file,data){
      workbook=file;
      filename.textContent=file?.name||(hasGoogle()?'График МСК · Google':'');
      filename.title=filename.textContent;
      day.value=datePreference('camera')||offset(localDate(),1);
      if(data)day.value=chooseDay(data,day.value);
      updateDate();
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
  return controller;
}

function installStaffSchedule(anchor,{el,localDate,offset,chooseDay,permitted,hasGoogle,workbookPicker,importWorkbook,readWorkbook,datePreference}){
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
  const upload=workbookPicker(file=>importWorkbook(controller,()=>file));
  const range=el('span','staff-week-range');
  bar.append(datePicker,upload.control,range);
  const filename=el('p','delivery-source schedule-filename');
  const notice=el('p','delivery-source');
  notice.setAttribute('role','status');
  const content=el('div','staff-content');
  body.append(bar,upload.input,filename,notice,upload.browser,content);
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
      }else if(hasGoogle()){
        const data=await readWorkbook(null,day);
        if(revision!==request||!panel.open||!permitted())return;
        const [[start,end]]=Object.entries(data.weeks);
        draw({start,end,meta:data,rows:data.rows},day);
        datePreference('staff',day);
      }else{
        const data=await api('/api/delivery-schedule/week?date='+encodeURIComponent(day),{cache:'no-store'});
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
    panel,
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
      datePicker.classList.toggle('hidden',!hasGoogle());
      range.textContent='';
      content.replaceChildren();
      filename.textContent=file?.name||(hasGoogle()?'График МСК · Google':'');
      notice.textContent='';
      dateInput.value=datePreference('staff')||localDate();
      if(data)dateInput.value=chooseDay(data,dateInput.value);
      if(panel.open)load();
    },
    setUploading(value){
      uploading=value;
      upload.control.disabled=value;
      if(!uploading&&panel.open)load();
    },
    notifyUpload(message){notice.textContent=message;},
  };
  return controller;
}
