/* v18.2: presentation layer. Existing operations and permissions remain server-side. */
const cameraCategory182 = '__all_cameras__';
const isCameraCategory182 = category => ['фотокомплекты','фотоаппараты'].includes(String(category ?? '').trim().toLowerCase());
const money182 = n => new Intl.NumberFormat('ru-RU', {maximumFractionDigits:2}).format(Number(n)||0)+' ₽';
async function sendOwnerBackup182(){
  if(!currentUser?.is_owner)throw Error('Доступ только владельцу');
  if(!confirm('Создать резервную копию базы?'))return;
  if(tg.initData){await api('/api/owner/backup',{method:'POST'},0);showToast('Копия отправлена в личный чат с ботом')}
  else await downloadFile('/api/backup','warehouse_backup.db');
}
function installRelease182(){
  const el=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=String(text);return e};
  const button=(text,fn,cls='secondary')=>{const e=el('button',cls,text);e.type='button';e.onclick=fn;return e};
  const icons={pin:'<path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/>',search:'<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/>',music:'<path d="M9 18V5l12-2v13M9 9l12-2"/><ellipse cx="6" cy="18" rx="3" ry="3"/><ellipse cx="18" cy="16" rx="3" ry="3"/>',ship:'<path d="M3 13 12 9l9 4-3 6H6zM7 11V5h10v6M12 5V2M2 22q2-3 5 0 3-3 5 0 3-3 5 0 3-3 5 0"/>',check:'<path d="m5 12 4 4L19 6"/>',alert:'<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 3h.01"/>',box:'<path d="m3 7 9-4 9 4v13H3zM3 7l9 5 9-5M12 12v8"/>',camera:'<rect x="2" y="6" width="20" height="15" rx="3"/><path d="M7 6l2-3h6l2 3"/><circle cx="12" cy="13" r="4"/>',right:'<path d="m9 18 6-6-6-6"/>',refresh:'<path d="M20 10a8 8 0 1 0-2 8m2-14v6h-6"/>',user:'<circle cx="12" cy="7" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>'};
  const icon=k=>{const e=el('span','r182-icon');e.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+(icons[k]||icons.box)+'</svg>';return e};
  document.querySelectorAll('.search-icon').forEach(e=>e.replaceChildren(icon('search')));
  const main=$('screen-main'),quick=main.querySelector('.v18-quick');
  quick.prepend(quick.querySelector('.take-btn'));quick.before($('dashboard-v17'));quick.querySelector('.qr-btn-main').lastChild.textContent=' Сканировать QR';
  quick.before($('daily-report-box'));
  const addOverviewFilters=()=>{
    const select=$('filter-category');
    for(const [label,value] of [['Без категории','__without_category__'],['Все фотоаппараты',cameraCategory182]]){
      if(![...select.options].some(option=>option.value===value))select.add(new Option(label,value));
    }
  };
  const oldCategories=loadCategories17;
  loadCategories17=async()=>{
    const select=$('filter-category'),current=select.value;
    await oldCategories();
    addOverviewFilters();
    if([cameraCategory182,'__without_category__'].includes(current))select.value=current;
  };
  addOverviewFilters();
  const filter=$('filter-status');filter.add(new Option('На складе','stock182'));filter.add(new Option('В работе','work182'));
  const prevMatches=matchesStatus17;
  matchesStatus17=(item,status)=>{
    if(status!=='stock182'&&status!=='work182') return prevMatches(item,status);
    if(item.kind!=='equipment'||item.needs_repair) return false;
    return status==='stock182'
      ? item.stocks.some(stock=>stock.quantity>0&&!isRemoteLocation({type:stock.location_type}))
      : item.holders.length>0||item.stocks.some(stock=>stock.quantity>0&&isRemoteLocation({type:stock.location_type}));
  };
  function filterTo(category,status=''){
    window.dispatchEvent(new Event('warehouse-reset-catalog-filters'));
    const select=$('filter-category');
    if(![...select.options].some(option=>option.value===category))select.add(new Option(category,category));
    select.value=category;
    $('filter-status').value=status;
    $('filter-kind').value='equipment';
    window.dispatchEvent(new CustomEvent('warehouse-kind-selected',{detail:{kind:'equipment'}}));
    $('filter-location').value='';
    $('search-input').value='';
    filterItems();
    $('items-list').scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
  }
  const historyType=el('select');historyType.id='history-type182';[['','Все действия'],['checkout','Выдача'],['return','Возврат'],['repair','Ремонт'],['writeoff','Списание'],['move','Перемещение'],['buyout','Выкуп']].forEach(([v,t])=>historyType.add(new Option(t,v)));$('history-date').after(historyType);historyType.onchange=()=>renderHistory17();
  async function openDailyHistory(date,key){$('history-query').value='';$('history-date').value=date;historyType.value={taken:'checkout',returned:'return',written_off:'writeoff'}[key]||'';await showHistory()}
  const dashboard=$('dashboard-v17'),daily=$('daily-report-box'),low=$('low-stock-banner');
  let equipmentDisclosure;
  const countNum=v=>new Intl.NumberFormat('ru-RU').format(Number(v)||0);
  function categoryWidget(category,label,counts={}){
    const widget=el('section','r182-summary-main');
    widget.dataset.gear=category===cameraCategory182?'camera':category==='Вспышки'?'flash':category==='Ноутбуки'?'laptop':'printer';
    widget.setAttribute('aria-label',label);
    const content=el('div','r182-featured-card');
    widget.append(el('h2','r182-featured-title',label),content);

    const total=button('',()=>filterTo(category),'r182-total');
    total.setAttribute('aria-label','Показать все товары: '+label);
    const totalCopy=el('span','r182-total-copy');
    totalCopy.append(el('strong','',countNum(counts.total)),el('span','r182-muted','Всего'));
    total.append(totalCopy);
    content.append(total);

    const states=[['stock','Склад','stock182'],['working','Работа','work182']];
    if(Number(counts.repair)>0)states.push(['repair','Ремонт','repair']);
    const numbers=el('div','r182-numbers');
    for(const [key,statusLabel,status] of states){
      const tile=button('',()=>filterTo(category,status),'r182-stat');
      tile.setAttribute('aria-label',label+': '+statusLabel+' — '+countNum(counts[key]));
      tile.append(el('strong','r182-color-'+key,countNum(counts[key])),el('span','',statusLabel));
      numbers.append(tile);
    }
    content.append(numbers);
    return widget;
  }

  function renderOverview(data){
    const {categories,booked,daily:d,low:short,consumables=0}=data;
    booked17=new Set(booked);
    const byName=new Map(categories.map(category=>[category.name,category]));
    const cameras={total:0,stock:0,working:0,repair:0};
    for(const category of categories.filter(row=>isCameraCategory182(row.name))){
      for(const key of Object.keys(cameras))cameras[key]+=Number(category[key])||0;
    }
    // Preserve the open/closed state when overview data refreshes.
    const employee=currentUser?.role==='employee';
    const previous=equipmentDisclosure;
    const expanded=Boolean(previous?.open&&previous.classList.contains('r188-employee-gear')===employee);
    const primary=el('div','r182-summary r182-featured r188-top');
    primary.append(
      categoryWidget(cameraCategory182,'Фотоаппараты',cameras),
      categoryWidget('Вспышки','Вспышки',byName.get('Вспышки')),
    );
    const detail=el('details','r182-disclosure r188-disclosure');
    detail.classList.toggle('r188-employee-gear',employee);
    detail.open=expanded;
    const title=el('summary');
    title.append(el('span','',employee?'Техника':'Ноутбуки и принтеры'),icon('right'));
    const secondary=el('div','r182-summary r182-featured r188-bottom');
    secondary.append(
      categoryWidget('Ноутбуки','Ноутбуки',byName.get('Ноутбуки')),
      categoryWidget('Принтеры','Принтеры',byName.get('Принтеры')),
    );
    detail.append(title);
    if(employee)detail.append(primary);
    detail.append(secondary);
    const issues=$('home-issues-list');
    issues?.classList.toggle('r182-overview',employee);
    if(employee&&issues){
      dashboard.replaceChildren();
      dashboard.className='hidden';
      if(previous?.parentElement===issues)previous.replaceWith(detail);
      else issues.prepend(detail);
    }else{
      previous?.remove();
      dashboard.className='r182-overview card';
      dashboard.replaceChildren(...(employee?[detail]:[primary,detail]));
    }
    equipmentDisclosure=detail;

    daily.replaceChildren();
    daily.className=d?'r182-daily':'hidden';
    if(d){
      const day=el('span','r182-report-day','Вчера');
      day.title=d.date.split('-').reverse().join('.');
      daily.append(day);
      for(const [key,label,color] of [['taken','Выдано','working'],['returned','Возврат','stock'],['written_off','Списано','repair']]){
        const metric=button('',()=>openDailyHistory(d.date,key),'r182-report-metric');
        metric.append(el('span','',label),el('strong','r182-color-'+color,countNum(d[key])));
        daily.append(metric);
      }
    }
    low.className='card r182-consumables r182-disclosure';
    const stockTitle=el('summary');
    stockTitle.append(el('span','','Статистика расходников'),icon('right'));
    const stockBody=el('div','r182-consumables-body');
    low.replaceChildren(stockTitle,stockBody);
    const metrics=el('div','r182-consumable-metrics');
    for(const [label,value] of [['Позиций',consumables],['На исходе',short.length]]){
      const metric=el('div','r182-consumable-metric');
      metric.append(el('span','',label),el('strong','',countNum(value)));
      metrics.append(metric);
    }
    stockBody.append(metrics);
    for(const item of short){
      const row=button('',()=>openItem(item.code),'r182-low-row');
      row.append(el('span','',item.name),el('b','',countNum(item.stock)+' / '+countNum(item.minimum)+' '+item.unit),icon('right'));
      stockBody.append(row);
    }
    filterItems();
  }
  let pendingOverview=null,lastOverview=0;
  const loadOverview=({force=false}={})=>{
    if(pendingOverview)return pendingOverview;
    if(!force&&Date.now()-lastOverview<700)return Promise.resolve(true);
    pendingOverview=api('/api/v18/overview').then(data=>{
      renderOverview(data);
      lastOverview=Date.now();
      return true;
    }).catch(error=>{
      console.warn('Обзор:',error.message);
      return false;
    }).finally(()=>pendingOverview=null);
    return pendingOverview;
  };
  loadDashboard17=loadOverview;loadStats=loadOverview;loadDailyReport=loadOverview;loadLowStock=loadOverview;
  // Correct status classification, including negative phrases like «не хватает».
  const classify=value=>{const s=String(value??'').toLowerCase().trim().replace(/ё/g,'е');if(!s)return 'unknown';if(/не\s*хватает|недостат|не\s*доста|нет\s+|нужн|требу|не\s*ок/.test(s))return 'issue';if(/^(?:[✓✅\s]*)(?:всего\s+хватает|все\s+хватает|хватает|все\s+есть|ок|все\s+в\s+наличии)[.!\s]*$/.test(s))return 'ok';return 'issue'};
  const dateKey=s=>{const v=String(s||'');const m=v.match(/^(\d{1,2})\.(\d{1,2})\.(\d{2,4})/);if(m)return Date.UTC(Number(m[3])+(m[3].length===2?2000:0),Number(m[2])-1,Number(m[1]));return /^\d{4}-\d{2}-\d{2}/.test(v)?Date.parse(v)||0:0};
  const sections={site:{id:'screen-platforms',search:'platform-search',list:'platforms-list',sync:'sync-btn-plat',sheet:'кц',cache:'platforms'},vessel:{id:'screen-th',search:'th-search',list:'th-list',sync:'sync-btn-th',sheet:'тх мск',cache:'ships'}};
  const statusLabels={all:'Все',issue:'Не хватает',ok:'Всё есть',unknown:'Нет данных'};
  for(const config of Object.values(sections)){
    config.filter='all';const root=$(config.id);root.classList.add('r182-event-screen');
    config.tabs=el('div','r182-event-tabs');$(config.list).before(config.tabs);
    $(config.list).classList.add('r182-event-list');
    config.stamp=el('div','r182-sync-time');$(config.sync).after(config.stamp);
    const sync=$(config.sync);sync.replaceChildren(icon('refresh'),el('span','','Обновить данные'));sync.classList.add('r182-sync');
  }
  function eventRows(key){let raw=key==='site'?cachedPlatforms:cachedTH;return raw.filter(r=>r&&typeof r==='object').map(row=>{
    if(key==='site')return {name:String(row['Площадка']||'—'),date:String(row['дата']||row['Дата']||''),status:String(row['чего не хватает']||''),fields:[['Администратор',row['админ']],['Счётчик',row['счетчик']],['Запас',row['запас']]].filter(x=>x[1]!==undefined&&x[1]!==''&&x[1]!==null)};
    const report=vesselReportFields(row);
    const askKey=report.find(([k])=>/просят|нужно|статус|не хватает/i.test(k))?.[0];
    const fallback=report.find(([,v])=>/хватает|недостат/i.test(String(v)))?.[0];
    const statusKey=askKey||fallback;
    const deliveryKey=k=>/привез|достав|просят|не хватает|коммент|примечан|что нужно/i.test(k);
    const entries=report.filter(([k,v])=>!['Название','Дата','дата'].includes(k)&&v!==''&&v!=null);
    const deliveryFields=entries.filter(([k])=>deliveryKey(k));
    const fields=entries.filter(([k])=>k!==statusKey&&!deliveryKey(k));
    return {name:String(row['Название']||report[0]?.[1]||'—'),date:String(row['Дата']||row['дата']||''),status:String(statusKey?row[statusKey]||'':''),statusKey,deliveryFields,fields};
  }).filter(r=>key!=='vessel'||!isExcludedVessel(r.name)).map(r=>({...r,state:classify(r.status)}))
    .sort((a,b)=>({issue:0,unknown:1,ok:2}[a.state]-{issue:0,unknown:1,ok:2}[b.state])||dateKey(b.date)-dateKey(a.date));}
  function eventValue(key,label,value){
    const node=el('b','r182-event-value',value);
    if(key!=='vessel')return node;
    const match=String(value).trim().match(/^(-?(?:\d{1,3}(?:\s\d{3})+|\d+)(?:[.,]\d+)?)(?:\s*(?:шт\.?|м\.?|метр(?:а|ов)?|рул\.?|рулон(?:а|ов)?|компл\.?|комплект(?:а|ов)?))?$/i);
    if(!match)return node;
    const minimum=/винил/i.test(label)?50:2;
    const low=Number(match[1].replace(/\s/g,'').replace(',','.'))<minimum;
    node.classList.add(low?'r182-value-low':'r182-value-ok');
    node.title=low?'Ниже нормы: минимум '+minimum:'В норме: минимум '+minimum;
    return node;
  }
  function eventCard(key,row){
    const card=el('article','card r182-event-card');
    const header=el('header','r182-event-head');
    const title=el('div','r182-event-title');
    title.append(el('h3','',row.name));
    if(row.date)title.append(el('span','r182-event-date',row.date));
    const vessel=key==='vessel';
    const bring=row.state==='issue'&&(key==='site'||vessel);
    const deliveryFields=row.deliveryFields||[];
    const groupDelivery=vessel&&(bring||deliveryFields.length>0);
    const label=bring?'Нужно привезти':statusLabels[row.state];
    const status=el('span','r182-event-status r182-status-'+row.state,label);
    const mark=el('span','beta-row-icon r182-event-glyph');
    mark.append(icon(vessel?'ship':'pin'));
    header.append(mark,title);
    if(!bring&&!groupDelivery)header.append(status);
    card.append(header);

    if(groupDelivery){
      const delivery=el('section',bring?'r182-event-shortage r193-vessel-delivery':'r193-vessel-delivery');
      delivery.append(status);
      if(bring&&row.status.trim().toLowerCase()!==label.toLowerCase()&&!deliveryFields.some(([k])=>k===row.statusKey)){
        delivery.append(el('p','r182-event-note',row.status));
      }
      for(const [heading,value] of deliveryFields){
        const field=el('div','r193-vessel-delivery-field');
        field.append(el('strong','',heading),el('p','r182-event-note',String(value)));
        delivery.append(field);
      }
      card.append(delivery);
    }else if(bring){
      const shortage=el('div','r182-event-shortage');
      shortage.append(status);
      if(row.status.trim().toLowerCase()!==label.toLowerCase()){
        shortage.append(el('p','r182-event-note',row.status));
      }
      card.append(shortage);
    }

    if(row.fields.length){
      const fields=el('dl','r182-event-fields');
      for(const [heading,value] of row.fields){
        const field=el('div','r182-event-field');
        const amount=el('dd');
        amount.append(eventValue(key,heading,value));
        field.append(el('dt','',heading),amount);
        fields.append(field);
      }
      card.append(fields);
    }
    if(!groupDelivery && !bring && row.state==='issue' && row.status.trim().toLowerCase()!==label.toLowerCase()){
      card.append(el('p','r182-event-note',row.status));
    }
    if(key==='vessel' && currentUser?.role!=='employee'){
      const equipment=button('',()=>showLinked17(key,row.name),'r182-event-link');
      const mark=el('span','beta-row-icon');
      mark.append(icon('box'));
      equipment.append(mark,el('span','r182-event-link-label','Оборудование теплохода'),icon('right'));
      card.append(equipment);
    }
    return card;
  }

  function renderEvent(key){
    const cfg=sections[key],all=eventRows(key),query=$(cfg.search).value.trim().toLowerCase();
    const filtered=all.filter(r=>(cfg.filter==='all'||r.state===cfg.filter)&&r.name.toLowerCase().includes(query));
    cfg.tabs.replaceChildren(...Object.entries(statusLabels).map(([status,label])=>{
      const bring=status==='issue'&&(key==='site'||key==='vessel');
      const count=all.filter(r=>status==='all'||r.state===status).length;
      const title=(bring?'Нужно привезти':label)+' · '+count;
      const tab=button(title,()=>{cfg.filter=status;renderEvent(key)},'r182-event-tab');
      tab.classList.toggle('r182-bring-tab',bring);
      tab.classList.toggle('active',cfg.filter===status);
      tab.setAttribute('aria-pressed',String(cfg.filter===status));
      return tab;
    }));
    const stamp=cacheGet17('sync182_'+cfg.cache);cfg.stamp.textContent=stamp?'Последняя синхронизация: '+new Date(Number(stamp)).toLocaleString('ru-RU'):'Данные не обновлялись в этом браузере';
    const list=$(cfg.list);
    if(!filtered.length){
      list.replaceChildren(el('p','r182-muted',all.length?'Ничего не найдено':'Нет сохранённых данных. Ожидаем обновления.'));
      return;
    }
    list.replaceChildren(...filtered.map(row=>eventCard(key,row)));
  }
  renderPlatformsList=()=>renderEvent('site');renderTHList=()=>renderEvent('vessel');
  const syncJobs=new Map();
  syncGoogle=(sheet,{silent=false}={})=>{
    const key=sheet==='кц'?'site':'vessel',cfg=sections[key];
    if(syncJobs.has(key))return syncJobs.get(key);
    const button=$(cfg.sync);
    setLoading(button,true,'Обновляем…');
    const job=api('/api/sync_google?sheet_name='+encodeURIComponent(cfg.sheet)+'&t='+Date.now(),{cache:'no-store'},0).then(result=>{
      if(result.status==='error'||!Array.isArray(result.data))throw Error(result.message||'Не удалось обновить данные');
      if(key==='site')cachedPlatforms=result.data;
      else cachedTH=result.data;
      cacheSet17(cfg.cache,JSON.stringify(result.data));
      cacheSet17('sync182_'+cfg.cache,String(Date.now()));
      renderEvent(key);
      if(!silent&&currentScreen===cfg.id)showToast('Данные обновлены');
      return true;
    }).catch(error=>{
      if(!silent&&currentScreen===cfg.id)notify('Не удалось обновить. Сохранены прежние данные: '+error.message);
      return false;
    }).finally(()=>{
      setLoading(button,false);
      syncJobs.delete(key);
    });
    syncJobs.set(key,job);
    return job;
  };
  window.warehouseVesselAttention=async()=>{
    const key='vessel',cfg=sections[key];
    const fresh=await syncGoogle(cfg.sheet,{silent:true});
    const seen=new Set();
    const requests=eventRows(key).sort((a,b)=>dateKey(b.date)-dateKey(a.date)).filter(row=>{
      const name=row.name.trim().toLocaleLowerCase('ru');
      if(seen.has(name))return false;
      seen.add(name);
      return row.state==='issue';
    });
    return {fresh,stamp:Number(cacheGet17('sync182_'+cfg.cache)||0),requests};
  };
  const maybeSync=key=>{const cfg=sections[key],last=Number(cacheGet17('sync182_'+cfg.cache)||0);if(Date.now()-last>300000&&!syncJobs.has(key))syncGoogle(cfg.sheet)};
  showPlatforms=()=>{updateNavActive('nav-platforms');renderEvent('site');showScreen('screen-platforms');syncGoogle(sections.site.sheet)};showTH=()=>{updateNavActive('nav-th');renderEvent('vessel');showScreen('screen-th');syncGoogle(sections.vessel.sheet)};setInterval(()=>{if(document.visibilityState==='visible'&&currentUser){if(currentScreen==='screen-platforms')maybeSync('site');if(currentScreen==='screen-th')maybeSync('vessel')}},60000);
  // Selection panel: keep clear of the floating navigation and format badges.
  const formatPrices=root=>root.querySelectorAll('.badge.price').forEach(b=>{const m=b.textContent.trim().match(/^([+-]?[\d.,\s]+)\s*₽$/);if(m){const n=Number(m[1].replace(/\s/g,'').replace(',','.'));if(Number.isFinite(n))b.textContent=money182(n)}});
  const cleanCards=root=>{formatPrices(root);root.querySelectorAll('.meta').forEach(e=>{if(e.textContent.startsWith('📍')){const t=e.textContent.replace(/^📍\s*/u,'');e.replaceChildren(icon('pin'),document.createTextNode(t));e.classList.add('r182-place-meta')}});root.querySelectorAll('.badge.repair,.badge.low,.badge.buyout').forEach(e=>e.textContent=e.textContent.replace(/^(?:🔧|⚠️?|💸)\s*/u,''))};
  const oldRender=renderItemsGrid;renderItemsGrid=(rows,id)=>{oldRender(rows,id);const root=$(id);if(root)cleanCards(root)};
  const oldTake=renderTakeItems;renderTakeItems=()=>{oldTake();cleanCards($('take-items-list'))};
  // Reuse existing form fields and names, so drafts, templates and backend writes stay compatible.
  const modal=$('create-item-modal'),body=modal.querySelector('.modal-content'),field=id=>$(id).closest('.input-group'),pair=(...children)=>{const w=el('div','r182-form-grid');w.append(...children);return w},section=(title,...children)=>{const w=el('section','r182-form-section');w.append(el('h3','',title),...children);return w};
  const type=field('add-kind'),selector=el('div','r182-types');const tabs=[['equipment','Оборудование','camera'],['consumable','Расходники','box']].map(([value,label,k])=>{const b=button('',()=>{$('add-kind').value=value;toggleFields();$('add-kind').dispatchEvent(new Event('input',{bubbles:true}))},'r182-type');b.append(icon(k),el('span','',label));selector.append(b);return [value,b]});type.before(selector);type.classList.add('r182-type-source');
  const header=body.firstElementChild;header.classList.add('r182-form-header');header.after(selector,type);
  const name=field('add-name'),photo=field('add-photo'),code=$('add-code'),codeRow=code.parentElement,gen=codeRow.querySelector('button');codeRow.classList.add('r182-code-row');codeRow.replaceChildren(code,gen);gen.textContent='Сгенерировать';code.removeAttribute('style');gen.removeAttribute('style');
  const codeSection=section('Код товара',codeRow,$('qr-preview-box'));codeSection.classList.add('r182-code-section');
  const category=field('add-category'),location=field('add-location');
  const basics=section('Основное',name,category,codeSection);type.after(basics);
  const eq=$('equipment-fields'),cons=$('consumable-fields'),parts=['body','lens','flash','acc','add'];
  const eqInfo=section('Оборудование',field('add-serial-number'),field('add-price-eq'));
  const eqParts=section('Комплектация и стоимость',...parts.map(k=>pair(field('add-kit-'+k),field('add-price-'+k))));
  const eqTotal=el('div','r182-form-total');eqParts.append(eqTotal);
  const extras=el('details','r182-form-section');extras.append(el('summary','','Дополнительные сведения'),field('add-budget-tag'),field('add-buyout-status'));eq.replaceChildren(eqInfo,eqParts,extras);

  const duplicate=el('div','warehouse-duplicate hidden');
  duplicate.setAttribute('aria-live','polite');
  name.after(duplicate);
  const quantity=field('add-qty'),unit=field('add-unit'),units=el('div','warehouse-unit-options');
  const uncounted=$('add-many');
  quantity.append(uncounted.closest('label'));
  quantity.querySelector('label').textContent='Количество';
  location.querySelector('label').textContent='Помещение';
  $('add-qty').min='0';
  $('add-qty').step='1';
  $('add-unit').setAttribute('aria-label','Другая единица измерения');
  $('add-unit').before(units);
  const standardUnits=['шт.','рул.','м','упак.'];
  const unitButtons=standardUnits.map(value=>button(value,()=>{
    $('add-unit').value=value;
    $('add-unit').dispatchEvent(new Event('input',{bubbles:true}));
  },'secondary'));
  const custom=button('Другая',()=>{
    $('add-unit').value='';
    $('add-unit').dispatchEvent(new Event('input',{bubbles:true}));
    $('add-unit').focus();
  },'secondary');
  units.append(...unitButtons,custom);
  const cMain=el('div','warehouse-consumable-fields');
  cMain.append(quantity,unit,location);
  const cTotal=el('div','r182-form-total');
  const cExtra=el('details','r182-form-section');
  cExtra.append(el('summary','','Дополнительно'),pair(field('add-min-stock'),field('add-price')),field('add-supplier'),field('add-location-desc'),cTotal);
  cons.replaceChildren(cMain,cExtra);
  const footer=el('div','r182-form-footer');
  const save=$('save-item-btn');
  const print=button('Создать и печатать QR',()=>saveNewItem(true),'ok r184-admin-dot hidden');
  print.id='save-item-print-btn';
  footer.append(save,print);
  body.append(footer);
  save.removeAttribute('style');

  function showDuplicate(){
    const normalize=value=>value.trim().replace(/\s+/g,' ').toLocaleLowerCase('ru-RU');
    const query=normalize($('add-name').value);
    const matches=$('add-kind').value==='consumable' && query
      ? allItems.filter(item=>item.kind==='consumable' && normalize(item.name)===query)
      : [];
    duplicate.replaceChildren();
    duplicate.classList.toggle('hidden',!matches.length);
    if(!matches.length)return;
    duplicate.append(el('strong','','Такой расходник уже есть'));
    for(const item of matches){
      const row=el('div','warehouse-duplicate-row');
      row.append(el('span','meta',item.name+' · '+item.code+' · '+item.total+' '+item.unit));
      row.append(button('Пополнить остаток',()=>{
        const sameUnit=$('add-unit').value.trim()===item.unit;
        const qty=Number($('add-qty').value);
        replenish17(item.code,sameUnit&&Number.isInteger(qty)&&qty>0?qty:1,
          sameUnit&&$('add-price').valueAsNumber>0?$('add-price').value:'',
          ()=>{clearDraft17();closeAddItemModal();showRooms()},$('add-location').value,item.unit);
      },'secondary'));
      duplicate.append(row);
    }
  }

  let previousKind='';
  function formTotals(){
    const n=id=>Math.max(0,Number($(id).value)||0),kind=$('add-kind').value,equipment=kind==='equipment';
    if(kind!==previousKind){
      previousKind=kind;
      if(equipment){
        basics.append(category,codeSection);
        extras.append(photo);
      }else{
        cExtra.append(category,codeSection,photo);
        if(!$('add-category').value && categories17.includes('Расходники'))$('add-category').value='Расходники';
      }
      $('qr-preview-box').classList.add('hidden');
      showDuplicate();
    }
    const value=$('add-unit').value;
    unitButtons.forEach((b,i)=>b.setAttribute('aria-pressed',String(value===standardUnits[i])));
    custom.setAttribute('aria-pressed',String(!standardUnits.includes(value)));
    $('add-unit').classList.toggle('hidden',standardUnits.includes(value));
    field('add-price').querySelector('label').textContent='Цена за '+(value||'единицу');
    $('add-qty').disabled=uncounted.checked;
    eqTotal.replaceChildren(el('span','','Стоимость комплекта'),el('b','',money182(parts.reduce((a,k)=>a+n('add-price-'+k),0)||n('add-price-eq'))));
    cTotal.replaceChildren(el('span','','Стоимость партии'),el('b','',uncounted.checked?'—':money182(n('add-qty')*n('add-price'))));
    for(const [value,b] of tabs){
      b.classList.toggle('active',kind===value);
      b.setAttribute('aria-pressed',String(kind===value));
    }
    body.classList.toggle('warehouse-consumable-form',!equipment);
    header.querySelector('h2').textContent=equipment?'Новый товар':'Новый расходник';
    print.classList.toggle('hidden',equipment);
    if(!save.disabled)save.textContent=equipment?'Создать оборудование':'Создать расходник';
    save.classList.toggle('r182-main-action',equipment);
  }
  const oldToggle=toggleFields;
  toggleFields=()=>{oldToggle();formTotals();showDuplicate()};
  $('add-name').addEventListener('input',showDuplicate);
  body.addEventListener('input',formTotals);
  formTotals();
  const edit=$('screen-edit-item');edit.classList.add('r182-edit');const editBody=$('edit-name').closest('.input-group').parentElement;const oldHeading=editBody.querySelector('h2');oldHeading.classList.add('r182-form-title');for(const k of parts){const a=field('edit-kit-'+k),b=field('edit-price-'+k);const marker=document.createComment('pair');a.before(marker);marker.replaceWith(pair(a,b))}
  const editFooter=el('div','r182-edit-footer');const editSave=edit.querySelector('button[onclick="saveEditItem()"]');editSave.before(editFooter);editFooter.append(editSave);
}
function showCreated182(code,name,kind){
  const {o,b}=overlay17('Товар создан');const title=document.createElement('h3');title.textContent=name+' · '+code;b.append(title);const image=document.createElement('img');image.className='label-img r182-created-label';image.alt='QR-этикетка';b.append(image);showLabelPreview17(code,name,image).catch(()=>notify('Не удалось загрузить этикетку'));
  if(kind==='consumable')btn17(b,'Печать QR',()=>{
    if(image.dataset.objecturl)URL.revokeObjectURL(image.dataset.objecturl);
    o.remove();
    showLabelPrint17([{code,name,kind}]);
  },'ok');
  btn17(b,'Скачать PNG',()=>downloadCreatedLabel182(code,'png'));btn17(b,'Скачать PDF',()=>downloadCreatedLabel182(code,'pdf'));btn17(b,'Готово',()=>{if(image.dataset.objecturl)URL.revokeObjectURL(image.dataset.objecturl);o.remove()});
}
async function downloadCreatedLabel182(code,format){
  await downloadFile('/api/label/'+encodeURIComponent(code)+'?format='+format,code+'.'+format);
}
