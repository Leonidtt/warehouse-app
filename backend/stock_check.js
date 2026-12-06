/* Camera count is a read-only comparison. Ordinary inventory keeps its existing submit flow. */
(() => {
  'use strict';
  let decoderScript;
  const key = value => String(value ?? '').normalize('NFC').trim().toUpperCase();
  const latinLookalikes = {'А':'A','В':'B','Е':'E','К':'K','М':'M','Н':'H','О':'O','Р':'P','С':'C','Т':'T','У':'Y','Х':'X'};
  const visualKey = value => key(value).replace(/[АВЕКМНОРСТУХ]/g, ch => latinLookalikes[ch]);
  function resolveCode(raw, items) {
    const value = String(raw ?? '').trim();
    if (!value || value.length > 250) return '';
    const exact = items.find(item => item.code === value);
    if (exact) return exact.code;
    const folded = items.filter(item => key(item.code) === key(value));
    if (folded.length === 1) return folded[0].code;
    if (folded.length > 1) return value;
    const similar = items.filter(item => visualKey(item.code) === visualKey(value));
    return similar.length === 1 ? similar[0].code : value;
  }

  function loadDecoder() {
    if (typeof window.jsQR === 'function') return Promise.resolve(window.jsQR);
    if (!decoderScript) {
      decoderScript = new Promise((resolve,reject) => {
        const script = document.createElement('script');
        script.src = '/pwa/jsqr.js?v=1';
        const fail = () => {
          clearTimeout(timeout);
          script.remove();
          reject(new Error('Не удалось загрузить распознавание QR. Повторите или введите код вручную.'));
        };
        const timeout = setTimeout(fail, 8000);
        script.onload = () => {
          clearTimeout(timeout);
          if (typeof window.jsQR === 'function') resolve(window.jsQR);
          else fail();
        };
        script.onerror = fail;
        document.head.append(script);
      }).catch(error => { decoderScript = undefined; throw error; });
    }
    return decoderScript;
  }

  function scanStockQr(onCode, active) {
    const {o,b} = overlay17('Сканирование QR');
    const status = document.createElement('p');
    status.setAttribute('role','status');
    status.textContent = 'Сканируйте камерой или введите код с наклейки.';
    let stream,video,timer,nativeOpen=false;
    const live = () => o.isConnected && active();
    const clean = () => {
      clearTimeout(timer);
      stream?.getTracks().forEach(track => track.stop());
      stream = undefined;
      if (video) { video.srcObject=null; video.remove(); video=undefined; }
    };
    const remove=o.remove.bind(o);
    o.remove=()=>{
      clean();
      if(nativeOpen) { nativeOpen=false; try{tg.closeScanQrPopup?.();}catch{} }
      remove();
    };
    const accept = raw => {
      if (!live()) return false;
      const message=onCode(raw);
      if (message) status.textContent=message;
      return Boolean(message);
    };
    const camera=btn17(b,'Открыть камеру',async()=>{
      if (tg.initData && typeof tg.showScanQrPopup==='function') {
        try {
          if (nativeOpen) { tg.closeScanQrPopup?.(); nativeOpen=false; }
          tg.showScanQrPopup({text:'Сканируйте наклейки подряд. Закройте сканер, когда закончите.'}, value=>{
            if(!live()) return true;
            if(value) accept(value);
            return false;
          });
          nativeOpen=true;
          status.textContent='Сканируйте QR в Telegram. Если камера не открылась, введите код ниже.';
          return;
        } catch { nativeOpen=false; }
      }
      if (!navigator.mediaDevices?.getUserMedia) {
        status.textContent='Камера недоступна. Введите код с наклейки вручную.';
        return;
      }
      clean();
      status.textContent='Запускаю камеру…';
      try {
        // Request permission in the same click before awaiting decoder/network work (Safari).
        const capture = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false});
        if(!live()) { capture.getTracks().forEach(track=>track.stop()); return; }
        stream=capture;
        video=document.createElement('video');
        video.playsInline=true;
        video.muted=true;
        video.autoplay=true;
        video.setAttribute('playsinline','');
        video.style.cssText='display:block;width:100%;max-height:42vh;object-fit:contain;background:#111;border-radius:12px';
        video.srcObject=stream;
        status.before(video);
        await video.play();
        if(!live()) {clean(); return;}
        const decode = await loadDecoder();
        if(!live()) {clean(); return;}
        const canvas=document.createElement('canvas');
        const context=canvas.getContext('2d',{willReadFrequently:true});
        if(!context) throw Error('Камера открылась, но браузер не может читать её изображение.');
        camera.hidden=true;
        status.textContent='Наведите камеру на QR-код.';
        let last='';
        const tick=()=>{
          if(!live()){clean();return;}
          try {
            if(video.readyState>=2 && video.videoWidth && video.videoHeight){
              const scale=Math.min(1,800/Math.max(video.videoWidth,video.videoHeight));
              const width=Math.max(1,Math.round(video.videoWidth*scale)),height=Math.max(1,Math.round(video.videoHeight*scale));
              if(canvas.width!==width)canvas.width=width;
              if(canvas.height!==height)canvas.height=height;
              context.drawImage(video,0,0,width,height);
              const frame=context.getImageData(0,0,width,height);
              const code=decode(frame.data,width,height,{inversionAttempts:'attemptBoth'})?.data;
              if(code && code!==last)accept(code);
              last=code||'';
            }
            timer=setTimeout(tick,180);
          } catch {
            clean();
            camera.hidden=false;
            status.textContent='Не получается прочитать изображение. Откройте камеру снова или введите код.';
          }
        };
        tick();
      } catch(error) {
        clean();
        if(!live()) return;
        status.textContent=error?.name==='NotAllowedError'
          ? 'Нет разрешения на камеру. Разрешите доступ в настройках Safari или введите код.'
          : (/распознавание QR|браузер не может/.test(error?.message||'') ? error.message
            : 'Не удалось открыть камеру. Попробуйте снова или введите код.');
      }
    });
    b.append(status);
    const input=field17(b,'Код с наклейки / USB-сканер');
    input.autocomplete='off';
    input.autocapitalize='off';
    const submit=()=>{
      if(accept(input.value)) input.value='';
    };
    btn17(b,'Добавить код',submit);
    input.addEventListener('keydown',event=>{
      if(event.key==='Enter'){event.preventDefault();submit();}
    });
    btn17(b,'Готово',()=>o.remove(),'ok');
    return o;
  }

  window.showStockCheck = async function(){
    if(currentUser?.role!=='admin')return;
    const startedOn=currentScreen;
    const [rooms,items]=await Promise.all([
      api('/api/locations',{cache:'no-store'}),
      api('/api/items',{cache:'no-store'})
    ]);
    if(currentUser?.role!=='admin'||currentScreen!==startedOn)return;
    const {o,b}=overlay17('Сверить склад');
    const cameras=items.filter(item=>item.kind==='equipment'&&isCameraCategory182(item.category));
    const cameraMap=new Map(cameras.map(item=>[item.code,item]));
    const allByCode=new Map(items.map(item=>[item.code,item]));
    const internal=new Set(rooms.filter(room=>!isRemoteLocation(room)).map(room=>Number(room.id)));
    const actual=new Set();
    card17(b,'Фотоаппараты','Сверка с учётом на момент открытия. Выдачи, остатки и статусы не изменятся.');
    const choose=document.createElement('select');
    choose.setAttribute('aria-label','Место сверки');
    choose.add(new Option('Весь склад','warehouse'));
    for(const room of rooms.filter(room=>!isRemoteLocation(room)&&!isEquipmentRoom(room)))choose.add(new Option(room.name,room.id));
    b.append(choose);
    const progress=document.createElement('p');
    progress.setAttribute('role','status');
    let scanner;
    const result=document.createElement('div');
    let done=false;
    const finish=btn17(b,'Завершить сверку',()=>{done=true;render();},'ok');
    function expected(){
      return cameras.filter(item=>item.stocks?.some(stock=>Number(stock.quantity)>0 &&
        (choose.value==='warehouse' ? internal.has(Number(stock.location_id)) : Number(stock.location_id)===Number(choose.value))));
    }
    function render(){
      const planned=expected();
      const plan=new Set(planned.map(item=>item.code));
      const found=planned.filter(item=>actual.has(item.code));
      const missing=planned.filter(item=>!actual.has(item.code));
      const extra=[...actual].filter(code=>!plan.has(code));
      progress.textContent='Совпало '+found.length+' из '+planned.length+' · Сверх списка '+extra.length;
      finish.hidden=done;
      scan.hidden=done;
      result.replaceChildren();
      function row(item,code){
        const subtitle=[code,item?.buyout_status,item?.needs_repair?'Ремонт':null,!item?'Код не найден':!cameraMap.has(code)?'Не фотоаппарат':null].filter(Boolean).join(' · ');
        const card=card17(result,item?.name||code,subtitle);
        if(!done && actual.has(code))btn17(card,'Убрать',()=>{actual.delete(code);render();});
      }
      const section=(title,rows)=>{if(!rows.length)return;const h=document.createElement('h3');h.textContent=title;result.append(h);for(const code of rows)row(allByCode.get(code),code);};
      section('Сверх списка',extra);
      section(done?'Не найдено при сверке':'Ещё не проверено',missing.map(item=>item.code));
      section('Совпало',found.map(item=>item.code));
      if(done&&!missing.length&&!extra.length)card17(result,'Всё сходится');
    }
    const scan=btn17(b,'Сканировать QR или ввести код',()=>{
      scanner=scanStockQr(raw=>{
        const code=resolveCode(raw,items);
        if(!code)return 'Введите код с наклейки (до 250 знаков).';
        if(actual.has(code))return code+' уже учтён';
        actual.add(code); render(); haptic();
        return code+(expected().some(item=>item.code===code)?' · совпало':' · сверх списка')+' · проверено '+actual.size;
      },()=>o.isConnected&&!done);
    });
    const remove=o.remove.bind(o);
    o.remove=()=>{scanner?.remove();remove();};
    finish.before(scan,progress);
    b.append(result);
    choose.onchange=()=>{done=false;actual.clear();render();};
    render();
  };

  // Inventory of equipment / supplies still writes only when its original Finish button is used.
  window.startInventoryScan = function(){
    const compareEquipment=equipmentInventory();
    const place=$('inv-location').value;
    const scanner=scanStockQr(raw=>{
      const code=resolveCode(raw,allItems);
      if(!code)return 'Введите код с наклейки (до 250 знаков).';
      if(Object.hasOwn(inventoryCounts17,code))return code+' уже учтён';
      const item=allItems.find(item=>item.code===code);
      if(!compareEquipment&&item?.kind==='consumable'){scanner.remove();inventoryManual17(code);return code+' · введите количество';}
      inventoryCounts17[code]=1;
      renderInventory17(); haptic();
      return code+' · добавлено ('+Object.keys(inventoryCounts17).length+')';
    },()=>currentScreen==='screen-inventory'&&$('inv-location').value===place&&equipmentInventory()===compareEquipment);
  };
})();
