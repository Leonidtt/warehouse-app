/* Beta: compact inventory categories. No stock data is changed. */
(function(){
  function normal(text){return String(text??'').trim().toLowerCase().replace(/ё/g,'е')}
  const hasPart=value=>!['','-','—','нет','none','0','n/a','без','не указан','не указана'].includes(normal(value));
  const view={
    selected:new Set(),
    takeSelected:'',
    takeSort:'available',
    groupFor(item){
      if(item?.kind==='consumable')return 'consumable';
      const category=normal(item?.category),name=normal(item?.name);
      if(/ноутбук|лэптоп|макбук|macbook|laptop/.test(category)||
        /^(ноутбук|лэптоп|макбук|macbook|apple macbook|thinkpad|lenovo thinkpad|dell latitude)(?:\s|$)/u.test(name))return 'laptop';
      if(/принтер|фотопечать|термосублимац|printer/.test(category)||
        /^(принтер|фотопринтер|dnp|hiti|mitsubishi)(?:\s|$)/u.test(name)||
        /(?:^|\s)(?:ds[- ]?620|ds[- ]?820|rx[- ]?1(?:hs)?|qw[- ]?410)(?:\s|$)/u.test(name))return 'printer';
      if(/вспыш|строб|спидлайт/.test(category)||/^(?:(?:фото)?вспышк\p{L}*|speedlite|speedlight)(?:\s|$)/u.test(name))return 'flash';
      if(/объектив|оптик|линз/.test(category)||/^(?:объектив\p{L}*|линз\p{L}*|lens)(?:\s|$)/u.test(name))return '';
      if(hasPart(item?.kit_body)||/фотокамер|фотоаппарат|фотокомплект|зеркалк|беззеркалк|тушк|камер/.test(category)||
        /^(фотокомплект|комплект|фотоаппарат|камера|тушка|canon eos|sony a[0-9]|nikon d[0-9]|fujifilm x)/iu.test(name))return 'camera';
      return '';
    },
    refresh(){}
  };
  window.warehouseCatalogView=view;
  window.installCatalogRefinements=function(){
    const main=document.getElementById('screen-main');
    if(!main||document.getElementById('warehouse-category-switcher'))return;
    const toolbar=main.querySelector('.r184-tools');
    if(!toolbar)return;
    const allPanels=main.querySelectorAll('.r184-filter-panel');
    const filterPanel=allPanels[0];
    const sortSelect=allPanels[1]?.querySelector('select');
    const filters=toolbar.querySelectorAll('.r184-icon');
    const filterButton=filters[0];
    const search=main.querySelector('#main-search-wrapper');
    if(!search||!filterPanel||!sortSelect||!filterButton)return;
    const e=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node};
    sortSelect.querySelector('option[value="default"]').textContent='По статусу';
    const sortControl=e('button','r186-sort-select');
    sortControl.type='button';
    sortControl.setAttribute('aria-haspopup','dialog');
    sortControl.setAttribute('aria-expanded','false');
    const sortCaption=e('span','r186-sort-caption');
    sortControl.append(sortCaption);
    sortControl.insertAdjacentHTML('beforeend','<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>');
    sortControl.onclick=()=>{
      const {o,b}=overlay17('Сортировка товаров');
      sortControl.setAttribute('aria-expanded','true');
      const remove=o.remove.bind(o);
      o.remove=()=>{
        sortControl.setAttribute('aria-expanded','false');
        remove();
      };
      o.addEventListener('click',event=>{if(event.target===o)o.remove();});
      for(const option of sortSelect.options){
        if(option.hidden||option.disabled)continue;
        const choice=btn17(b,option.label,()=>{
          sortSelect.value=option.value;
          sortSelect.dispatchEvent(new Event('change'));
          o.remove();
        },option.selected?'':'secondary');
        choice.classList.toggle('r184-admin-dot',option.value.startsWith('price'));
        choice.setAttribute('aria-pressed',String(option.selected));
      }
      b.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
    };
    filterButton.classList.add('r186-filter');
    filterButton.setAttribute('aria-label','Фильтры товаров');
    filterButton.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/></svg><span>Фильтры</span>';
    toolbar.classList.add('r186-sort-tools');
    toolbar.replaceChildren(sortControl,filterButton);
    const icons={
      camera:'<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M7 7l2-3h6l2 3"/><circle cx="12" cy="13.5" r="3.5"/>',
      flash:'<path d="m13 2-8 12h6l-1 8 9-12h-6l1-8z"/>',
      laptop:'<rect x="4" y="4" width="16" height="12" rx="2"/><path d="M4 16l-2 3a1 1 0 0 0 1 1h18a1 1 0 0 0 1-1l-2-3M10 17.8h4"/>',
      printer:'<path d="M6 8V3h12v5M6 17H3V9h18v8h-3M6 14h12v7H6zM16 11h2"/>',
      consumable:'<path d="m3 8 9-5 9 5v12H3zM3 8l9 5 9-5M12 13v7M9 3v7"/>'
    };
    const options=[['camera','Фотокомплекты','Камеры'],['flash','Вспышки'],['laptop','Ноутбуки'],['printer','Принтеры'],['consumable','Расходники']];
    function categoryButton(key,label,caption=label){
      const button=e('button','r186-family');
      button.type='button';
      button.title=label;
      button.setAttribute('aria-label',label);
      const icon=e('span','r186-family-illustration');
      icon.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true">'+icons[key]+'</svg>';
      button.append(icon,e('span','r186-family-label',caption));
      return button;
    }
    const bar=e('div','r186-family-bar');bar.id='warehouse-category-switcher';
    bar.setAttribute('role','group');bar.setAttribute('aria-label','Быстрые категории товаров');
    const buttons=new Map();
    for(const [key,label,caption]of options){
      const b=categoryButton(key,label,caption);
      b.onclick=()=>{
        if(view.selected.has(key))view.selected.delete(key);
        else view.selected.add(key);
        const kind=document.getElementById('filter-kind');
        const category=document.getElementById('filter-category');
        if(kind)kind.value='';
        if(category)category.value='';
        if(typeof filterItems==='function')filterItems();
      };
      bar.append(b);buttons.set(key,b);
    }
    const controls=e('div','beta-list-controls beta-catalog-controls');
    controls.setAttribute('role','group');
    controls.setAttribute('aria-label','Поиск и фильтры товаров');
    search.before(controls);
    controls.append(search,bar,toolbar,filterPanel);
    filterPanel.id='catalog-filter-options';
    filterButton.setAttribute('aria-controls',filterPanel.id);
    const updateExpanded=()=>filterButton.setAttribute('aria-expanded',String(!filterPanel.classList.contains('hidden')));
    new MutationObserver(updateExpanded).observe(filterPanel,{attributes:true,attributeFilter:['class']});
    updateExpanded();
    for(const [id,label]of [['filter-location','Помещение'],['filter-category','Категория'],['filter-status','Статус']]){
      document.getElementById(id)?.setAttribute('aria-label',label);
    }

    const takeTools=document.getElementById('take-tools');
    if(takeTools){
      takeTools.setAttribute('role','group');
      takeTools.setAttribute('aria-label','Категории и сортировка выдачи');
      const takeButtons=options.slice(0,4).map(([key,label,caption])=>{
        const button=categoryButton(key,label,caption);
        button.onclick=()=>{
          view.takeSelected=view.takeSelected===key?'':key;
          updateTakeTools();
          renderTakeItems();
        };
        takeTools.append(button);
        return [key,button];
      });
      const orders=[
        ['available','По типу · свободные первыми'],
        ['name-asc','Название: А–Я'],
        ['name-desc','Название: Я–А']
      ];
      const sortButton=e('button','r186-family take-sort');
      sortButton.type='button';
      sortButton.setAttribute('aria-haspopup','dialog');
      sortButton.innerHTML='<span class="r186-family-illustration"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4v16m-4-4 4 4 4-4M17 20V4m-4 4 4-4 4 4"/></svg></span>';
      sortButton.onclick=()=>{
        const {o,b}=overlay17('Сортировка');
        b.setAttribute('role','dialog');
        b.setAttribute('aria-label','Сортировка');
        for(const [key,label] of orders){
          const current=view.takeSort===key;
          const option=btn17(b,label,()=>{
            view.takeSort=key;
            o.remove();
            updateTakeTools();
            renderTakeItems();
            sortButton.focus();
          },current?'':'secondary');
          option.setAttribute('aria-pressed',String(current));
        }
        b.querySelector('button[aria-pressed="true"]')?.focus();
      };
      takeTools.append(sortButton);
      const takeSearch=document.getElementById('take-search-wrapper');
      if(takeSearch){
        const tools=e('div','beta-list-controls beta-take-controls');
        takeSearch.querySelector('input')?.setAttribute('aria-label','Поиск оборудования');
        takeSearch.before(tools);
        tools.append(takeSearch,takeTools);
      }
      function updateTakeTools(){
        for(const [key,button]of takeButtons){
          const active=view.takeSelected===key;
          button.classList.toggle('active',active);
          button.setAttribute('aria-pressed',String(active));
        }
        const label=orders.find(([key])=>key===view.takeSort)[1];
        sortButton.title='Сортировка: '+label;
        sortButton.setAttribute('aria-label',sortButton.title);
        sortButton.classList.toggle('active',view.takeSort!=='available');
      }
      updateTakeTools();
    }
    function refresh(){
      sortCaption.textContent=sortSelect.selectedOptions[0].label;
      sortCaption.classList.toggle('r184-admin-dot',sortSelect.value.startsWith('price'));
      sortCaption.classList.toggle('r184-admin-inline',sortSelect.value.startsWith('price'));
      for(const [key,b]of buttons){
        const selected=view.selected.has(key);
        b.classList.toggle('active',selected);
        b.setAttribute('aria-pressed',String(selected));
      }
    }
    view.refresh=refresh;
    window.addEventListener('warehouse-kind-selected',event=>{
      view.selected.clear();
      if(event.detail?.kind==='consumable')view.selected.add('consumable');
      refresh();
    });
    const category=document.getElementById('filter-category');
    category?.addEventListener('change',()=>{
      if(category.value){
        view.selected.clear();
        document.getElementById('filter-kind').value='';
      }
    },true);
    const oldRender=renderItemsGrid;
    renderItemsGrid=(rows,id)=>{
      const result=oldRender(rows,id);
      if(id==='items-list')refresh();
      return result;
    };
    refresh();
  };
})();
