/* v18.4 — Beta UI; no credentials or live stock in client code. */
function flashSuffixBrand1853(value){
  const model=String(value??'').normalize('NFKC').trim();
  const suffix=model.match(/(?:^|[\s_.‐‑–—-]|\p{N}[\p{L}\p{N}]*)([cсs])$/iu)?.[1];
  return suffix ? (suffix.toLowerCase()==='s' ? 'Sony' : 'Canon') : '';
}

function flashModelLabel1853(value){
  const model=String(value??'').trim();
  const brand=flashSuffixBrand1853(model);
  return brand ? `${model} (${brand})` : model;
}

function isStandaloneFlash1853(item){
  const category=String(item.category||'').trim().toLowerCase();
  return item.kind==='equipment' && (['вспышки','фотовспышки'].includes(category)
    || /^(вспышка|фотовспышка)(?:\s|$)/iu.test(String(item.name||'').trim()));
}

function installRelease184(){
  const el=(tag,cls,txt)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(txt!==undefined)n.textContent=txt;return n};
  const button=(txt,fn,cls='secondary')=>{const n=el('button',cls,txt);n.type='button';n.onclick=async e=>{if(n.disabled)return;try{await fn(e)}catch(err){notify(err.message||String(err))}};return n};
  const admin=()=>currentUser?.role==='admin';
  const main=$('screen-main'),root=$('items-list'),filterBox=main.querySelector('.filters');
  const inventory=main.querySelector('.v18-inventory');
  const toolbar=el('div','r184-tools'),segments=el('div','r184-segments');
  filterBox.before(toolbar);toolbar.append(segments);
  const panels=el('div','r184-filter-panel hidden'),sortPanel=el('div','r184-filter-panel hidden');toolbar.after(panels,sortPanel);panels.append(filterBox);$('filter-kind').classList.add('hidden');
  const opts=$('filter-status');opts.add(new Option('На выкупе','buyout'));
  const prevMatch=matchesStatus17;matchesStatus17=(i,s)=>s==='buyout'?i.kind==='equipment'&&!!String(i.buyout_status||'').trim():prevMatch(i,s);
  let sort='default';
  const from=el('input'),to=el('input'),priceWrap=el('div','r184-price-range'),fav=el('input');from.type=to.type='number';from.min=to.min='0';from.placeholder='От';to.placeholder='До';from.setAttribute('aria-label','Цена от');to.setAttribute('aria-label','Цена до');priceWrap.append(el('span','','Стоимость, ₽'),from,to);panels.append(priceWrap);fav.type='checkbox';const favlabel=el('label','r184-favorite-filter');favlabel.append(fav,el('span','','Только избранное'));panels.append(favlabel);
  const sortSelect=el('select');for(const [v,t]of [['default','По статусу: свободные первыми'],['name-asc','По названию: А–Я'],['name-desc','По названию: Я–А'],['price-asc','Цена ↑'],['price-desc','Цена ↓'],['qty-asc','Количество ↑'],['qty-desc','Количество ↓'],['date-desc','Сначала новые'],['date-asc','Сначала старые']])sortSelect.add(new Option(t,v));sortPanel.append(sortSelect);
  function refreshFilterButtons(){for(const b of segments.children)b.classList.toggle('active',b.dataset.value===$('filter-kind').value);filterBtn.classList.toggle('active',!!($('filter-location').value||$('filter-category').value||opts.value||fav.checked||(admin()&&(from.value||to.value))));sortBtn.classList.toggle('active',sort!=='default');priceWrap.classList.toggle('hidden',!admin());for(const o of sortSelect.options)if(o.value.startsWith('price'))o.disabled=o.hidden=!admin()}
  for(const [v,t]of [['','Все'],['equipment','Техника'],['consumable','Расходники']]){const b=button(t,()=>{$('filter-kind').value=v;filterItems()},'r184-segment');b.dataset.value=v;segments.append(b)}
  const filterBtn=button('',()=>{panels.classList.toggle('hidden');sortPanel.classList.add('hidden')},'r184-icon'),sortBtn=button('',()=>{sortPanel.classList.toggle('hidden');panels.classList.add('hidden')},'r184-icon');
  filterBtn.innerHTML='<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/></svg>';sortBtn.innerHTML='<svg viewBox="0 0 24 24"><path d="M7 4v16m-4-4 4 4 4-4M17 20V4m-4 4 4-4 4 4"/></svg>';filterBtn.title=filterBtn.ariaLabel='Фильтры';sortBtn.title=sortBtn.ariaLabel='Сортировка';toolbar.append(filterBtn,sortBtn);
  function resetFilters(){
    for(const id of ['filter-location','filter-category','filter-status','filter-kind'])$(id).value='';
    from.value=to.value='';
    fav.checked=false;
    if(window.warehouseCatalogView)window.warehouseCatalogView.selected='';
  }
  window.addEventListener('warehouse-reset-catalog-filters',resetFilters);
  function resetInventoryView(){
    resetFilters();
    if(window.warehouseCatalogView)window.warehouseCatalogView.selected='camera';
    sort='default';
    sortSelect.value=sort;
    $('search-input').value='';
    $('main-search-wrapper').classList.remove('has-text');
    panels.classList.add('hidden');
    sortPanel.classList.add('hidden');
    filterItems();
  }
  panels.append(button('Сбросить фильтры',()=>{resetFilters();filterItems()}));
  panels.append(button('Показать товары',()=>panels.classList.add('hidden'),'ok'));
  window.addEventListener('pageshow',event=>{if(event.persisted&&currentUser?.is_registered)resetInventoryView()});
  [from,to].forEach(x=>x.oninput=()=>filterItems());fav.onchange=()=>filterItems();sortSelect.onchange=()=>{sort=sortSelect.value;filterItems();sortPanel.classList.add('hidden')};
  // Keep access to prior profile features without five shortcut buttons.
  const quickActions=main.querySelector('.v18-shortcuts');if(quickActions){const original=[...quickActions.children];const more=button('Ещё',()=>{const {o,b}=overlay17('Товары');for(const a of original){const label=a.textContent.trim();if(!['Недавние','Комплекты','Избранное'].includes(label))continue;btn17(b,label,()=>{o.remove();a.click()})}},'secondary r184-more');inventory.querySelector('.v18-title-row')?.append(more);quickActions.classList.add('hidden')}
  const priority=i=>i.needs_repair?5:i.kind==='equipment'&&String(i.buyout_status||'').trim()?4:!i.holders?.length?1:i.holders.some(h=>h.taken_for?.trim())?3:2;
  const price=i=>{const p=['price_body','price_lens','price_flash','price_acc','price_add'].reduce((a,k)=>a+Number(i[k]||0),0);return p||Number(i.price||0)};
  function compare(a,b){if(sort==='default')return priority(a)-priority(b)||a.name.localeCompare(b.name,'ru');if(a.kind==='equipment'&&!!a.needs_repair!==!!b.needs_repair)return Number(!!a.needs_repair)-Number(!!b.needs_repair);const [key,dir]=sort.split('-'),k=dir==='desc'?-1:1;if(key==='name')return k*a.name.localeCompare(b.name,'ru');if(key==='price')return k*(price(a)-price(b));if(key==='qty')return k*(a.total-b.total);if(key==='date')return k*String(a.created_at||'').localeCompare(String(b.created_at||''));return priority(a)-priority(b)}
  const thumbCache=new Map();let observer,lastMainSignature=null;document.addEventListener('warehouse-photo-changed',()=>{for(const value of thumbCache.values())value.then(URL.revokeObjectURL).catch(()=>{});thumbCache.clear();lastMainSignature=null});const oldRender=renderItemsGrid;
  function photoFor(i){const cover=el('div','r184-thumb');cover.append(catalogTile185(i));attachPhoto185(cover,i);if(i.has_photo){const img=el('img');img.alt='Фото товара';img.loading='lazy';img.dataset.code=i.code;cover.append(img);if(observer)observer.observe(img);else loadPhoto(img)}return cover}
  async function loadPhoto(img){const code=img.dataset.code;try{let promise=thumbCache.get(code);if(!promise){promise=blob17('/api/items/'+encodeURIComponent(code)+'/photo').then(blob=>URL.createObjectURL(blob));thumbCache.set(code,promise);if(thumbCache.size>100){const k=thumbCache.keys().next().value;thumbCache.get(k)?.then(URL.revokeObjectURL).catch(()=>{});thumbCache.delete(k)}}const url=await promise;if(img.isConnected){img.onload=()=>{img.parentElement?.classList.add('r185-real-photo')};img.src=url}}catch(e){thumbCache.delete(code);img.remove()}}
  if('IntersectionObserver'in window)observer=new IntersectionObserver(entries=>entries.forEach(x=>{if(x.isIntersecting){observer.unobserve(x.target);loadPhoto(x.target)}}),{rootMargin:'180px'});
  function status(i,body){const line=el('div','r184-status-line');const badge=(text,cls)=>line.append(el('span','r184-status '+cls,text));if(i.holders?.length)for(const h of i.holders)badge('У '+(h.taken_for||h.full_name||'—'),'held');if(i.buyout_status)badge('Выкуп: '+i.buyout_status,'buyout');if(i.needs_repair)badge('Ремонт','repair');if(booked17.has(i.code))badge('Бронь','booked');if(i.kind==='equipment'&&!i.holders?.length&&!i.needs_repair&&!i.buyout_status&&i.total>0)badge('Свободно','free');if(i.kind==='consumable'&&i.is_low)badge('Мало','repair');body.append(line)}
  function longActions(i){const {o,b}=overlay17(i.name);btn17(b,'Информация',()=>{o.remove();openItem(i.code)});btn17(b,'История',async()=>{o.remove();await openItem(i.code);if(currentItem?.code===i.code)showItemHistory()});if(i.kind==='equipment'&&!i.holders.length&&!i.needs_repair&&i.total>0)btn17(b,'Взять технику',async()=>{o.remove();await openItem(i.code);if(currentItem?.code===i.code)doCheckout()});if(i.kind==='consumable'&&i.stocks?.length)btn17(b,'Переместить',async()=>{o.remove();await openItem(i.code);if(currentItem?.code===i.code)showMoveItemScreen()});if(admin())btn17(b,'Редактировать',async()=>{o.remove();await openItem(i.code);if(currentItem?.code===i.code)showEditForm()},'secondary r184-admin-dot');btn17(b,'QR-этикетка',async()=>{o.remove();await openItem(i.code);if(currentItem?.code===i.code)showQr()})}
function compactData1857(i,booked){
  const clean=v=>String(v??'').trim();
  const meaningful=v=>!['','-','—','нет','none','0','n/a','без','не указан','не указана'].includes(clean(v).toLowerCase());
  const parts=i.kind==='equipment'?[i.kit_body,i.kit_lens,flashModelLabel1853(i.kit_flash)].filter(meaningful).map(clean):[];
  if(isStandaloneFlash1853(i) && !flashSuffixBrand1853(i.kit_flash)){
    const brand=flashSuffixBrand1853(i.name);
    if(brand)parts.push(brand);
  }
  const summary=i.kind==='consumable'?(i.quantity_many?'Много':String(i.total??0)+' '+(i.unit||'шт.')):parts.join(' · ');
  const states=[];
  if(i.needs_repair)states.push(['Ремонт','repair']);
  if(i.kind==='equipment'){
    for(const h of i.holders||[]){const n=clean(h.taken_for)||clean(h.full_name)||'Не указан';states.push(['У '+n.split(/\s+/)[0],'held']);}
    if(meaningful(i.buyout_status))states.push(['Выкуп: '+clean(i.buyout_status),'buyout']);
    if(booked)states.push(['Бронь','booked']);
    if(!states.length)states.push(Number(i.total)>0?['Свободен','free']:['Нет в наличии','empty']);
  }else if(i.is_low)states.push(['Мало','repair']);
  return {summary,states};
}
  function card(i){
    const c=el('article','card item-card r184-item r1857-compact');c.tabIndex=0;c.setAttribute('role','button');c.setAttribute('aria-label',i.name);
    const wrap=el('div','r184-item-main'),info=el('div','r184-item-info'),top=el('div','r1857-top');
    const data=compactData1857(i,booked17.has(i.code)),name=el('div','name',i.name);name.title=i.name;top.append(name);
    if(data.states.length){
      const state=el('span','r1857-state '+data.states[0][1]),label=el('span','r1857-state-label',data.states.map(x=>x[0]).join(' · '));
      state.append(el('span','r1857-dot'),label);state.title=data.states.map(x=>x[0]).join(' · ');top.append(state);
    }
    const summary=el('div','r1857-summary',data.summary);summary.title=data.summary;
    info.append(top,summary);wrap.append(photoFor(i),info);c.append(wrap);
    c.setAttribute('aria-label',[i.name,data.summary,...data.states.map(x=>x[0])].filter(Boolean).join(' · '));
    let timer=null,startX=0,startY=0,held=false;const clear=()=>{clearTimeout(timer);timer=null};c.onpointerdown=e=>{if(e.target.tagName==='IMG'){}held=false;startX=e.clientX;startY=e.clientY;timer=setTimeout(()=>{held=true;haptic();longActions(i)},550)};c.onpointermove=e=>{if(Math.abs(e.clientX-startX)>10||Math.abs(e.clientY-startY)>10)clear()};c.onpointerup=c.onpointercancel=c.onpointerleave=clear;c.oncontextmenu=e=>{e.preventDefault();clear();if(!held){held=true;longActions(i)}};c.onclick=()=>{if(held){held=false;return}openItem(i.code)};c.onkeydown=e=>{if(e.target===c&&(e.key==='Enter'||e.key===' ')){e.preventDefault();openItem(i.code)}};return c}
  // A single card renderer shared with other equipment screens.
  window.warehouseCompactItemCard=item=>{
    const node=card(item);
    node.classList.add('r190-unified-card');
    return node;
  };
  renderItemsGrid=(rows,id)=>{
    if(id==='cat-stats-items'||id==='cat-detailed-list'){
      const target=$(id),fragment=document.createDocumentFragment();
      rows.forEach(item=>fragment.append(window.warehouseCompactItemCard(item)));
      target.classList.toggle('r190-unified-list',rows.length>0);
      target.replaceChildren(fragment);
      if(!rows.length)target.append(el('p','meta','Ничего не найдено'));
      if(observer)target.querySelectorAll('img[data-code]').forEach(image=>observer.observe(image));
      return;
    }
    if(id!=='items-list')return oldRender(rows,id);const catalogView=window.warehouseCatalogView;const familyFilter=$('filter-category').value?'':catalogView?.selected||'';const signature=JSON.stringify([rows,sort,from.value,to.value,fav.checked,fav.checked?cacheGet17('v18_profile'):'',currentUser?.tg_id,currentUser?.role,$('filter-kind').value,familyFilter]);if(signature===lastMainSignature&&root.querySelector('.r183-section')){refreshFilterButtons();return}lastMainSignature=signature;const fragment=document.createDocumentFragment();for(const [kind,title]of [['equipment','Оборудование'],['consumable','Расходники']]){let shown=rows.filter(i=>i.kind===kind&&(!familyFilter||catalogView?.groupFor(i)===familyFilter));if(admin()){const a=from.value===''?null:Number(from.value),b=to.value===''?null:Number(to.value);shown=shown.filter(i=>(a===null||price(i)>=a)&&(b===null||price(i)<=b))}if(fav.checked){let favorites=[];try{favorites=JSON.parse(cacheGet17('v18_profile')||'{}').favorites||[]}catch(e){}shown=shown.filter(i=>favorites.includes(i.code))}if(!shown.length)continue;const section=el('section','r183-section'),list=el('div','r183-items');section.append(el('h3','',title),list);shown.sort(compare).forEach(i=>list.append(card(i)));fragment.append(section)}if(observer)observer.disconnect();root.replaceChildren(fragment);if(observer)root.querySelectorAll('img[data-code]').forEach(img=>observer.observe(img));if(!root.children.length)root.append(el('p','meta','Ничего не найдено'));refreshFilterButtons()};
  // Default entire stock in selected source room, with integer partial transfer and bounds.
  const oldMove=showMoveItemScreen,source=el('select'),allQty=button('Все',()=>{$('move-qty').value=$('move-qty').max;updateRemain()}),remain=el('div','meta');source.setAttribute('aria-label','Откуда');$('move-item-from').after(source);$('move-qty').after(allQty,remain);$('move-qty').step='1';
  function updateRemain(){const q=Number($('move-qty').value),m=Number($('move-qty').max);remain.textContent='Останется: '+Math.max(0,m-(Number.isFinite(q)?q:0))+' '+(currentItem?.unit||'шт.');$('move-confirm-btn').disabled=!Number.isInteger(q)||q<1||q>m}
  function setSource(id){const s=currentItem.stocks.find(x=>x.location_id===Number(id));if(!s)return;moveFromLocId=s.location_id;selectedMoveRoomId=null;$('move-step-2').classList.add('hidden');$('move-item-from').textContent='Откуда: '+s.location_name;$('move-qty').max=String(s.quantity);$('move-qty').value=currentItem.kind==='consumable'?String(s.quantity):'1';$('move-rooms-list').replaceChildren(...locations.filter(l=>l.id!==moveFromLocId).map(l=>button(l.name,()=>selectMoveRoom(l.id,l.name),'secondary')));updateRemain()}
  source.onchange=()=>setSource(source.value);$('move-qty').oninput=updateRemain;showMoveItemScreen=()=>{oldMove();source.replaceChildren(...currentItem.stocks.filter(s=>s.quantity>0).map(s=>new Option(s.location_name+' · '+s.quantity,s.location_id)));source.classList.toggle('hidden',source.options.length<=1);allQty.classList.toggle('hidden',currentItem.kind!=='consumable');if(source.value)setSource(source.value)};
  const oldExecute=executeMoveItem;let moving=false;executeMoveItem=async()=>{const n=Number($('move-qty').value);if(moving||!Number.isInteger(n)||n<=0||n>Number($('move-qty').max))return notify('Некорректное количество');moving=true;try{await oldExecute()}finally{moving=false}};
  // Real permissions follow the selected role. Account role stays unchanged.
  const setting=$('beta-maintenance-settings');
  const roleNames1854={admin:'Администратор',boss:'Босс',employee:'Сотрудник'};
  let switching1854=false;
  async function changePreview1854(role){
    if(!currentUser?.can_preview||switching1854)return;
    switching1854=true;
    try{
      await api('/api/v184/preview/role',{method:'POST',body:JSON.stringify({role})});
      clearInterval(autoRefreshInterval);location.reload();
    }catch(e){switching1854=false;throw e}
  }
  function choosePreview1854(){
    if(!currentUser?.can_preview)return;
    const {b}=overlay17('Сменить роль');
    const note=el('p','meta','Действия реальные и сохраняются в рабочей базе. Ваша роль в аккаунте не меняется.');
    b.append(note);
    for(const role of ['admin','boss','employee']){
      const label=roleNames1854[role]+((currentUser.preview_role||currentUser.role)===role?' · Сейчас':'');
      const btn=btn17(b,label,()=>changePreview1854(role),(currentUser.preview_role||currentUser.role)===role?'secondary':'primary');
      if((currentUser.preview_role||currentUser.role)===role)btn.disabled=true;
    }
  }
  const preview=button('Тестирование интерфейса',choosePreview1854,'secondary r184-admin-dot hidden');
  preview.innerHTML='<span class="v18-setting-icon"><svg class="v18-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/><path d="m9 10 2 2 4-4"/></svg></span><span class="v18-setting-label">Тестирование интерфейса</span><svg class="v18-icon v18-chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>';
  setting.prepend(preview);
  const previewBanner=el('div','r184-preview hidden'),previewLabel=el('b');
  const switchRole=button('Сменить',choosePreview1854);
  const stop=button('Выйти',()=>changePreview1854('admin'));
  previewBanner.append(previewLabel,switchRole,stop);document.body.prepend(previewBanner);
  window.betaMyPhoto=photoFor;
  function renderPreview(){
    preview.classList.toggle('hidden',!currentUser?.can_preview);
    const active=!!currentUser?.can_preview&&['employee','boss'].includes(currentUser.preview_role);
    previewBanner.classList.toggle('hidden',!active);document.body.classList.remove('beta-simple');
    document.body.classList.toggle('r184-preview-active',active);
    previewLabel.textContent=active?'Тест: '+roleNames1854[currentUser.preview_role]:'';
  }
  // Boss view, with explicit stock-room interpretation and separate holder detail.
  const bossBox=el('section','r184-boss hidden');main.querySelector('.v18-quick').before(bossBox);let bossJob=null;
  function bossPanel(title,key,data){const p=el('div','card r184-boss-panel '+key),heading=el('h3','',title),grid=el('div','r184-boss-grid');p.append(heading,grid);for(const [k,t]of [['cameras','Фотоаппараты'],['flashes','Отдельные вспышки']]){const metric=el('div');metric.append(el('span','meta',t),el('strong','',String(data[k]||0)));grid.append(metric)}return p}
function bossBrand1853(value,kind){
  if(kind==='flash'){
    const brand=flashSuffixBrand1853(value);
    if(brand)return brand==='Canon'?'К':'С';
  }
  const s=String(value||'').normalize('NFKC').toLowerCase().replace(/[‐‑–—]/g,'-');
  const canon=/(?:^|[^\p{L}\p{N}])(?:canon|к[еэ]нон|канон)(?=$|[^\p{L}\p{N}])/u.test(s);
  const sony=/(?:^|[^\p{L}\p{N}])(?:sony|сони)(?=$|[^\p{L}\p{N}])/u.test(s);
  if(canon||sony)return canon===sony?'?':canon?'К':'С';
  if(kind==='camera'){
    const c=/(?:^|[^\p{L}\p{N}])(?:eos|r[35678](?:\s*(?:mark\s*)?(?:ii|iii))?|rp|r10|r50|r100|[56]d(?:\s*mark\s*(?:ii|iii|iv))?)(?=$|[^\p{L}\p{N}])/u.test(s);
    const a=/(?:^|[^\p{L}\p{N}])(?:[aαа]\s*(?:[179](?:r|s|c)?|6[0134567]00)(?:\s*(?:ii|iii|iv|v|[2345]|m[2345]))?)(?=$|[^\p{L}\p{N}])/u.test(s);
    if(c!==a)return c?'К':'С';
  }else{
    const matches=[...s.matchAll(/(?:^|[^a-z0-9])(?:v1(?:pro)?|v860(?:iii|ii)?|tt685(?:ii)?|tt350|v350|tt600)[\s_-]*([cs])(?=$|[^a-z0-9])/g)].map(m=>m[1]);
    if(matches.length&&new Set(matches).size===1)return matches[0]==='c'?'К':'С';
    if(/(?:^|[^a-z0-9])hvl[-\s]*f\d+/i.test(s))return 'С';
  }
  return '?';
}
function bossCounts1853(items,kind,standaloneFlash=false){
  const counts={'К':0,'С':0,'?':0};
  for(const i of items||[]){
    if(standaloneFlash&&kind==='flash'&&Number(i.camera_count)>0)continue;
    const q=Number(i[kind+'_count'])||0;
    if(q<=0)continue;
    const v=String(i[kind]||'').trim();
    const model=['','-','—','нет','none','0','n/a','без','не указан'].includes(v.toLowerCase())?i.name:v;
    let brand=bossBrand1853(model,kind);
    if(brand==='?'&&kind==='flash'&&Number(i.camera_count)===0)brand=bossBrand1853(i.name,kind);
    counts[brand]+=q;
  }
  return counts;
}
function bossCode1853(kind,brand,count,mode){
  if(!count)return '';
  const letter=mode==='icons'?(brand==='К'?'C':brand==='С'?'S':'?'):(kind==='camera'?'Ф':'В')+brand;
  return letter+(count>1?'×'+count:'');
}
function bossSurname1853(name){
  return String(name||'Не указан').trim().split(/\s+/)[0]||'Не указан';
}

  // Keep all three approved representations. Default: combined.
  const bossMode1853='combined'; // 'icons' | 'letters' | 'combined'
  const bossIcons1853={laptop:'<rect x="5" y="4" width="14" height="12" rx="1"/><path d="M5 16l-3 4h20l-3-4"/>',camera:'<rect x="3" y="6" width="18" height="15" rx="3"/><path d="M8 6l2-3h4l2 3"/><circle cx="12" cy="13" r="3.5"/>',flash:'<path d="m13 2-9 12h7l-1 8 10-12h-7z"/>',arrow:'<path d="m9 5 7 7-7 7"/>'};
  function bossIcon1853(type){const n=document.createElementNS('http://www.w3.org/2000/svg','svg');n.setAttribute('viewBox','0 0 24 24');n.setAttribute('aria-hidden','true');n.setAttribute('class','r1853-icon');n.innerHTML=bossIcons1853[type];return n}
  function bossCell1853(p,kind,standaloneFlash=false){
    const n=el('span','r1853-cell '+kind),counts=bossCounts1853(p.items,kind,standaloneFlash),labels=el('span','r1853-labels'),total=Object.values(counts).reduce((a,b)=>a+b,0);
    const type=kind==='camera'?'Фотоаппараты':'Вспышки';
    if(!total){n.append(el('span','r1853-empty','—'));n.setAttribute('aria-label',type+': нет');return n}
    if(bossMode1853!=='letters')n.append(bossIcon1853(kind));
    const full=[];
    for(const brand of ['К','С','?']){const q=counts[brand];if(!q)continue;labels.append(el('span','',bossCode1853(kind,brand,q,bossMode1853)));full.push((brand==='К'?'Canon':brand==='С'?'Sony':'бренд не указан')+' '+q)}
    n.append(labels);n.title=type+': '+full.join(', ');n.setAttribute('aria-label',n.title);return n
  }
  function laptopCell1853(items){
    const count=items.reduce((total,item)=>total+(Number(item.laptop_count)||0),0);
    const cell=el('span','r1853-cell laptop');
    cell.title='Ноутбуки: '+count;
    cell.setAttribute('aria-label',cell.title);
    if(count)cell.append(bossIcon1853('laptop'),el('span','r1853-labels',String(count)));
    else cell.append(el('span','r1853-empty','—'));
    return cell;
  }
  function bossTotal1853(kind,n){
    const cell=el('span','r1853-total '+kind);cell.append(bossIcon1853(kind),el('strong','',String(n||0)));cell.title=(kind==='laptop'?'Ноутбуки':kind==='camera'?'Фотоаппараты':'Отдельные вспышки')+': '+(n||0);cell.setAttribute('aria-label',cell.title);return cell
  }
  function bossPerson1853(p,key,expanded,duplicates){
    const d=el('details','r1853-person');d.dataset.personKey=key;d.open=expanded;
    const head=el('summary','r1853-person-line r1853-held-line'),surname=bossSurname1853(p.name);
    const name=el('span','r1853-name',duplicates.has(surname)?p.name:surname);name.title=p.name;
    const buyout=(p.items||[]).filter(i=>String(i.buyout_status||'').trim());
    const flag=el('span','r1853-buyout',buyout.length?'Выкуп':'');if(buyout.length)flag.title='На выкупе: '+buyout.length;
    const arrow=el('span','r1853-arrow');arrow.append(bossIcon1853('arrow'));
    head.append(name,bossCell1853(p,'camera'),bossCell1853(p,'flash',true),laptopCell1853(p.items||[]),flag,arrow);d.append(head);
    const content=el('div','r1853-person-details');content.append(el('div','r1853-full-name',p.name));
    for(const i of p.items||[]){
      const item=el('div','r1853-detail-item'),link=button(i.name+' · '+i.code,()=>openItem(i.code),'secondary r1853-item-link');item.append(link);
      for(const [label,k] of [['Фотоаппарат','camera'],['Объектив','lens'],['Вспышка','flash'],['На выкупе у','buyout_status']]){const v=String(i[k]||'').trim();if(v&&!['-','—','нет','none','0','n/a','без','не указан'].includes(v.toLowerCase()))item.append(el('div','meta',label+': '+(k==='flash'?flashModelLabel1853(v):v)))}
      if(i.taken_at){const raw=String(i.taken_at),match=raw.match(/^(\d{4})-(\d{2})-(\d{2})/);item.append(el('div','meta','Выдано: '+(match?[match[3],match[2],match[1]].join('.'):raw)))}
      content.append(item)
    }
    d.append(content);return d
  }

  let rentalDays1855=7,rentalLimit1855=15,buyoutLimit1855=15,rentalCache1855=null,rentalFetch1855=0;
  function bossDate1855(day){const m=String(day||'').match(/^(\d{4})-(\d{2})-(\d{2})/);return m?m[3]+'.'+m[2]:'—'}
  function rentalFilter1855(data,days){
    const today=Date.parse(data.today+'T00:00:00Z');
    return (data.groups||[]).filter(g=>{const delta=(today-Date.parse(g.day+'T00:00:00Z'))/86400000;return delta>=0&&delta<days});
  }
  function bossExtraRow1855(p,type,expanded){
    const key=JSON.stringify([type,p.day||'',p.name]),d=el('details','r1853-person r1855-row');d.dataset.personKey=key;d.open=expanded.has(key);
    const head=el('summary','r1853-person-line r1855-line'),name=el('span','r1853-name',bossSurname1853(p.name));name.title=p.name;
    const arrow=el('span','r1853-arrow');arrow.append(bossIcon1853('arrow'));
    head.append(name,bossCell1853(p,'camera'),bossCell1853(p,'flash',type==='buyout'),el('span','r1855-date',type==='rental'?bossDate1855(p.day):String(p.items.length)),arrow);d.append(head);
    const detail=el('div','r1853-person-details');detail.append(el('div','r1853-full-name',p.name+(p.day?' · '+p.day:'')));
    for(const i of p.items){
      const item=el('div','r1853-detail-item');
      if(i.archived)item.append(el('div','r1853-full-name',i.name+' · '+i.code+' (архив)'));
      else item.append(button(i.name+' · '+i.code,()=>openItem(i.code),'secondary r1853-item-link'));
      for(const [label,k] of [['Фотоаппарат','camera'],['Объектив','lens'],['Вспышка','flash']])if(String(i[k]||'').trim())item.append(el('div','meta',label+': '+(k==='flash'?flashModelLabel1853(i[k]):i[k])));
      if(type==='rental'){
        item.append(el('div','meta','Выдал: '+(i.giver||'Не указан')),el('div','meta',i.returned_at?'Возвращено: '+bossDate1855(i.returned_at):'На руках'));
      }else item.append(el('div','meta',i.holders?.length?'На руках: '+i.holders.join(', '):'Нет активной выдачи'));
      detail.append(item);
    }
    d.append(detail);return d
  }
  function bossExtraPanel1855(title,groups,type,expanded,open=false){
    const collapsible=false;
    const card=el(collapsible?'details':'div','card r184-boss-panel r1855-panel'+(collapsible?' beta-setting-details r1856-boss-buyouts':''));
    const head=el(collapsible?'summary':'div',collapsible?'r1856-heading':'r1853-held-head');
    head.append(el(collapsible?'span':'h3',collapsible?'r1856-title':'',title),el('span','meta',String(groups.length)));
    card.append(head);
    const panel=collapsible?el('div','r1856-boss-list'):card;
    if(collapsible){
      card.id='boss-buyouts1856';
      card.open=open;
      head.append(el('span','r1856-chevron'));
      card.append(panel);
    }
    const list=el('div','r1853-people'),limit=type==='rental'?rentalLimit1855:buyoutLimit1855;
    if(type==='rental'){
      const tabs=el('div','r1855-period');
      for(const days of [7,30,90]){const b=button(days+' дн.',()=>{rentalDays1855=days;rentalLimit1855=15;repaintRentals1855(card,rentalCache1855)},'secondary');b.classList.toggle('active',days===rentalDays1855);b.setAttribute('aria-pressed',String(days===rentalDays1855));tabs.append(b)}
      card.append(tabs);
    }
    const duplicates=new Map();for(const p of groups)duplicates.set(bossSurname1853(p.name),(duplicates.get(bossSurname1853(p.name))||new Set()).add(p.name));
    for(const p of groups.slice(0,limit)){const row=bossExtraRow1855(p,type,expanded);if(duplicates.get(bossSurname1853(p.name)).size>1)row.querySelector('.r1853-name').textContent=p.name;list.append(row)}
    if(!groups.length)list.append(el('p','meta r1853-no-people',type==='rental'?'Нет выдач за период':'Нет техники на выкупе'));
    panel.append(list);
    if(groups.length>limit)panel.append(button('Ещё '+Math.min(15,groups.length-limit),()=>{
      if(type==='rental'){
        rentalLimit1855+=15;
        repaintRentals1855(card,rentalCache1855);
      }else{
        buyoutLimit1855+=15;
        const expandedPeople=new Set([...card.querySelectorAll('details[open]')].map(d=>d.dataset.personKey));
        card.replaceWith(bossExtraPanel1855(title,groups,type,expandedPeople,card.open));
      }
    },'secondary r1855-more'));
    return card
  }
  function repaintRentals1855(card,data){
    if(!card.isConnected||!data)return;
    const expanded=new Set([...card.querySelectorAll('details[open]')].map(d=>d.dataset.personKey));
    const next=bossExtraPanel1855('Аренда',rentalFilter1855(data,rentalDays1855),'rental',expanded);next.id='r1855-rentals';card.replaceWith(next)
  }
  async function refreshRentals1855(){
    const id=++rentalFetch1855;
    try{const data=await api('/api/v1855/boss/rentals');if(id!==rentalFetch1855||currentUser?.role!=='boss')return;rentalCache1855=data;const card=$('r1855-rentals');if(card)repaintRentals1855(card,data)}
    catch(e){const card=$('r1855-rentals');if(id===rentalFetch1855&&card&&!rentalCache1855)card.textContent='Аренда: не удалось загрузить историю'}
  }

  async function refreshBoss(){
    if(currentUser?.role!=='boss')return;if(bossJob)return bossJob;
    bossJob=api('/api/v184/boss').then(r=>{
      if(currentUser?.role!=='boss')return;
      const expanded=new Set([...bossBox.querySelectorAll('.r1853-person[open]')].map(d=>d.dataset.personKey));
      const held=el('div','card r184-boss-panel held r1853-held'),header=el('div','r1853-held-head');
      header.append(el('h3','','На руках'),bossTotal1853('camera',r.held.cameras),bossTotal1853('flash',r.held.standalone_flashes??r.held.flashes),bossTotal1853('laptop',r.held.laptops));held.append(header);
      const list=el('div','r1853-people'),seen=new Set(),duplicates=new Set();
      for(const p of r.people){const s=bossSurname1853(p.name);if(seen.has(s))duplicates.add(s);seen.add(s)}
      let unknown=false;
      for(const p of r.people){const key=JSON.stringify([p.person_id??null,p.name]);list.append(bossPerson1853(p,key,expanded.has(key),duplicates));unknown=unknown||!!(bossCounts1853(p.items,'camera')['?']+bossCounts1853(p.items,'flash',true)['?'])}
      if(!r.people.length)list.append(el('p','meta r1853-no-people','Нет выданной техники'));
      held.append(list);if(unknown)held.append(el('div','r1853-legend','? — бренд не определён'));
      const buyouts=bossExtraPanel1855('На выкупе',r.buyouts||[],'buyout',expanded);
      bossBox.replaceChildren(held,buyouts);bossBox.classList.remove('hidden');
    }).catch(e=>{if(!bossBox.children.length)bossBox.append(el('p','meta','Сводка временно недоступна'));bossBox.classList.remove('hidden');return false}).finally(()=>bossJob=null);
    return bossJob
  }
function buyoutRows1856(items){
  return (items||[]).filter(i=>i.kind==='equipment'&&!i.is_archived&&String(i.buyout_status||'').trim()).map(i=>{
    const model=String(i.kit_body||'').trim();
    const hasModel=!['','-','—','нет','none','0','n/a','без','не указан'].includes(model.toLowerCase());
    const held=Array.isArray(i.holders)&&i.holders.length>0;
    const stock=Array.isArray(i.stocks)&&i.stocks.some(x=>Number(x.quantity)>0);
    return {code:i.code,person:String(i.buyout_status).trim(),name:i.name,model:hasModel?model:'Не указана',state:held?'held':stock?'stock':'unknown'};
  }).sort((a,b)=>a.person.localeCompare(b.person,'ru')||a.name.localeCompare(b.name,'ru'));
}
  const buyoutBox1856=el('details','card r1856-buyouts beta-setting-details hidden');
  buyoutBox1856.id='buyout-list1856';
  const buyoutHeading=el('summary','r1856-heading');
  const buyoutCount=el('span','meta r1856-count','0');
  const buyoutList=el('div','r1856-list');
  buyoutHeading.append(el('span','r1856-title','На выкупе'),buyoutCount,el('span','r1856-chevron'));
  buyoutBox1856.append(buyoutHeading,buyoutList);
  inventory.prepend(buyoutBox1856);
  let buyoutSignature1856=null;
  function renderBuyout1856(){
    const allowed=['admin','employee'].includes(currentUser?.role)&&!!currentUser?.is_registered;
    buyoutBox1856.classList.toggle('hidden',!allowed);
    if(!allowed){buyoutBox1856.open=false;buyoutList.replaceChildren();buyoutSignature1856=null;return}
    const rows=buyoutRows1856(allItems),signature=JSON.stringify(rows);
    if(signature===buyoutSignature1856)return;
    buyoutSignature1856=signature;
    buyoutCount.textContent=String(rows.length);
    const list=document.createDocumentFragment();
    for(const i of rows){
      const row=button('',()=>openItem(i.code),'r1856-row');
      const person=el('span','r1856-surname',i.person),name=el('span','r1856-name',i.name),model=el('span','r1856-model',i.model);
      const state=el('span','r1856-state '+i.state),status=i.state==='held'?'На руках':i.state==='stock'?'Склад':'Не найдено';
      state.append(el('span','r1856-dot'),el('span','',status));
      row.append(person,name,model,state);row.title=[i.person,i.name,i.model,status].join(' · ');list.append(row);
    }
    if(!rows.length)list.append(el('div','meta r1856-empty','Нет техники на выкупе'));
    buyoutList.replaceChildren(list);
  }


function heldPeople1857(items){
  const present=v=>!['','-','—','нет','none','0','n/a','без','не указан'].includes(String(v||'').trim().toLowerCase());
  const groups=new Map();
  for(const i of items||[]){
    if(i.kind!=='equipment'||i.is_archived)continue;
    const cat=String(i.category||'').trim().toLowerCase(),name=String(i.name||'').trim().toLowerCase();
    const laptop_count=Number(window.warehouseCatalogView?.groupFor(i)==='laptop');
    const camera_count=laptop_count?0:(i.held_camera_count??Number(present(i.kit_body)||['фотоаппараты','фотокомплекты','камеры'].includes(cat)||/^(фотоаппарат|камера)(?:\s|$)/u.test(name)));
    const flash_count=Number(!laptop_count&&(present(i.kit_flash)||isStandaloneFlash1853(i)));
    for(const h of i.holders||[]){
      const person=String(h.taken_for||h.full_name||'Не указан').trim()||'Не указан',key=JSON.stringify([h.user_id??null,person]);
      if(!groups.has(key))groups.set(key,{person_id:h.user_id??null,name:person,items:[]});
      groups.get(key).items.push({code:i.code,name:i.name,camera:i.kit_body,flash:i.kit_flash,lens:i.kit_lens,camera_count,flash_count,laptop_count,buyout_status:i.buyout_status,taken_at:h.taken_at});
    }
  }
  return [...groups.values()].sort((a,b)=>a.name.localeCompare(b.name,'ru'));
}
  const heldBox1857=el('details','card r1856-buyouts beta-setting-details hidden');
  heldBox1857.id='held-list1857';
  const heldHeading1857=el('summary','r1856-heading'),heldCount1857=el('span','meta r1856-count','0'),heldList1857=el('div','r1856-list r1853-people');
  heldHeading1857.append(el('span','r1856-title','На руках'),heldCount1857,el('span','r1856-chevron'));
  heldBox1857.append(heldHeading1857,heldList1857);buyoutBox1856.before(heldBox1857);
  let heldSignature1857=null;
  function renderHeld1857(){
    const allowed=['admin','employee'].includes(currentUser?.role)&&!!currentUser?.is_registered;
    heldBox1857.classList.toggle('hidden',!allowed);
    if(!allowed){heldBox1857.open=false;heldList1857.replaceChildren();heldSignature1857=null;return}
    const people=heldPeople1857(allItems),signature=JSON.stringify(people);
    if(signature===heldSignature1857)return;
    heldSignature1857=signature;
    heldCount1857.textContent=String(people.reduce((n,p)=>n+p.items.length,0));
    const expanded=new Set([...heldList1857.querySelectorAll('details[open]')].map(d=>d.dataset.personKey));
    const seen=new Set(),duplicates=new Set(),list=document.createDocumentFragment();
    for(const p of people){const surname=bossSurname1853(p.name);if(seen.has(surname))duplicates.add(surname);seen.add(surname)}
    for(const p of people){const key=JSON.stringify([p.person_id,p.name]);list.append(bossPerson1853(p,key,expanded.has(key),duplicates))}
    if(!people.length)list.append(el('div','meta r1856-empty','Нет выданной техники'));
    heldList1857.replaceChildren(list);
  }


  const pricesBox=el('details','card r1856-buyouts beta-setting-details hidden');
  pricesBox.id='boss-equipment-costs1859';
  const pricesSummary=el('summary','r1856-heading');
  const pricesTitle=el('span','r1856-title r1859-prices-title','Цены');
  const pricesDot=el('span','r1859-prices-dot');
  pricesDot.title='Только для администраторов';
  pricesDot.setAttribute('role','img');
  pricesDot.setAttribute('aria-label',pricesDot.title);
  pricesTitle.append(pricesDot);
  const pricesCount=el('span','meta r1856-count','0');
  const pricesList=el('div','r1856-list r1859-boss-cost-list');
  pricesSummary.append(pricesTitle,pricesCount,el('span','r1856-chevron'));
  pricesBox.append(pricesSummary,pricesList);
  buyoutBox1856.after(pricesBox);
  const canSeeCosts=()=>!!currentUser?.is_registered&&admin();
  let pricesJob=null;
  function refreshPrices(){
    const allowed=canSeeCosts();
    pricesBox.classList.toggle('hidden',!allowed);
    if(!allowed){pricesBox.open=false;pricesCount.textContent='0';pricesList.replaceChildren();return}
    if(pricesJob)return pricesJob;
    pricesJob=api('/api/boss/equipment-costs').then(rows=>{
      if(!canSeeCosts())return;
      pricesCount.textContent=String(rows.length);
      const fragment=document.createDocumentFragment();
      for(const item of rows){
        const row=button('',()=>openItem(item.code),'r1859-boss-cost-row');
        const primary=el('span','r1859-boss-cost-primary');
        const name=el('span','r1859-boss-cost-name',item.name);
        const tag=el('span','r1859-boss-cost-budget '+(item.budget_tag==='ТХ'?'tx':'kc'),item.budget_tag||'КЦ');
        const model=el('span','r1859-boss-cost-model',item.model||item.code);
        primary.append(name,tag,model);
        const cost=el('span','r1859-boss-cost-price',Number(item.price||0).toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₽');
        row.append(primary,cost);row.title=[item.name,item.budget_tag,model.textContent,cost.textContent].filter(Boolean).join(' · ');fragment.append(row);
      }
      if(!rows.length)fragment.append(el('div','meta r1859-boss-cost-empty','Нет оборудования'));
      pricesList.replaceChildren(fragment);
    }).catch(error=>{
      if(!canSeeCosts())return;
      pricesList.textContent='Не удалось загрузить цены: '+(error?.message||'ошибка');
      return false;
    }).finally(()=>{pricesJob=null});
    return pricesJob;
  }
  const oldLoad=loadItems;
  loadItems=async()=>{
    const loaded=await oldLoad();
    renderBuyout1856();
    renderHeld1857();
    const summaries=await Promise.all([refreshBoss(),refreshPrices()]);
    return loaded&&!summaries.includes(false);
  };
  const oldShowRooms=showRooms;showRooms=async()=>{await oldShowRooms();for(const r of $('rooms-list').querySelectorAll('.room-card')){const title=r.querySelector('.room-title')?.textContent,loc=locations.find(l=>l.name===title);if(!loc)continue;const rows=allItems.flatMap(i=>i.stocks.filter(s=>s.location_id===loc.id).map(s=>({kind:i.kind,qty:s.quantity})));const equipment=rows.filter(i=>i.kind==='equipment').reduce((n,i)=>n+i.qty,0),cons=rows.filter(i=>i.kind==='consumable').reduce((n,i)=>n+i.qty,0);const b=r.querySelector('.room-count-badge');if(b)b.replaceChildren(el('div','','Оборудование: '+equipment),el('div','','Расходники: '+cons+' шт.'))}};
  const mark=()=>{if(!admin())return;for(const q of ['#screen-settings .v18-settings-layout button','#screen-users #users-list button','#nav-settings','#nav-rooms','.v18-admin','#edit-btn','#delete-item-btn','#export-history-btn','#add-item-btn','#actions button[onclick*="replenish"]','#screen-item .owner-only'])document.querySelectorAll(q).forEach(e=>e.classList.add('r184-admin-dot'))};const oldScreen=showScreen;showScreen=id=>{oldScreen(id);mark()};
  const oldInit=init;init=async()=>{await oldInit();if(!currentUser?.is_registered)return;document.body.classList.toggle('r184-admin',admin());document.body.classList.toggle('r184-finance',admin());document.body.classList.toggle('r184-boss-role',currentUser.role==='boss');if(currentUser.role==='boss')$('user-info').append(el('span','r184-role','Босс'));if(!admin())$('export-history-btn').classList.add('hidden');renderPreview();mark();resetInventoryView();renderBuyout1856();renderHeld1857();refreshBoss();refreshPrices()};
  return choosePreview1854;
}
