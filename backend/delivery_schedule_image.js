function wrapScheduleImageText(ctx, text, maxWidth){
  const lines=[];
  let line='';
  for(const word of String(text).trim().split(/\s+/u)){
    const joined=line ? line+' '+word : word;
    if(ctx.measureText(joined).width<=maxWidth){
      line=joined;
      continue;
    }
    if(line)lines.push(line);
    line=word;
    if(ctx.measureText(word).width<=maxWidth)continue;
    line='';
    for(const char of word){
      if(line&&ctx.measureText(line+char).width>maxWidth){
        lines.push(line);
        line='';
      }
      line+=char;
    }
  }
  if(line)lines.push(line);
  return lines;
}

function scheduleStockCounts(report){
  return {inStock:report.stock,shortage:Math.max(0,report.deliver-report.stock)};
}

function scheduleSummaryCards(report){
  if(Number.isInteger(report.stock)){
    const {inStock,shortage}=scheduleStockCounts(report);
    return [
      [inStock,'На складе','held'],
      [report.deliver,'Привезти','delivery'],
      [shortage,'Не хватает',shortage?'delivery':'total'],
    ];
  }
  return [
    [report.held+report.deliver,'По графику','total'],
    [report.held,'На руках','held'],
    [report.deliver,'Привезти','delivery'],
  ];
}

function createScheduleImage({title,date,sections,exclusions,corrections,formatPerson}){
  const canvas=document.createElement('canvas');
  const ctx=canvas.getContext('2d');
  if(!ctx)throw new Error('Не удалось создать изображение.');

  const width=800;
  const margin=32;
  const contentWidth=width-2*margin;
  const ink='#192b43';
  const muted='#4b5c72';
  const drawing=[];
  let y=0;

  function box(x,top,w,h,color,radius=0){
    drawing.push(()=>{
      ctx.fillStyle=color;
      if(radius&&ctx.roundRect){
        ctx.beginPath();
        ctx.roundRect(x,top,w,h,radius);
        ctx.fill();
      }else{
        ctx.fillRect(x,top,w,h);
      }
    });
  }

  function layout(text,maxWidth,size,weight=500){
    const font=weight+' '+size+'px system-ui, sans-serif';
    const leading=Math.ceil(size*1.38);
    ctx.font=font;
    const lines=wrapScheduleImageText(ctx,text,maxWidth);
    return {font,leading,lines,height:lines.length*leading};
  }

  function textAt(text,x,top,color){
    drawing.push(()=>{
      ctx.fillStyle=color;
      ctx.font=text.font;
      text.lines.forEach((line,i)=>ctx.fillText(line,x,top+i*text.leading));
    });
  }

  function line(text,{size=20,weight=500,color=ink}={}){
    const block=layout(text,contentWidth,size,weight);
    textAt(block,margin,y,color);
    y+=block.height;
  }

  function note(label,entries){
    if(!entries.length)return;
    y+=7;
    line(label,{size:18,weight:750});
    for(const entry of entries)line(entry,{size:18,color:muted});
  }

  const header=layout(title,contentWidth,38,800);
  const headerHeight=header.height+79;
  box(0,0,width,headerHeight,'#13253d');
  box(0,0,width,6,'#5ed3b1');
  y=24;
  line('Москва · '+date,{size:19,weight:650,color:'#aee7d9'});
  y+=7;
  textAt(header,margin,y,'#ffffff');
  y=headerHeight+20;

  const delivery={ink:'#8b3825',paper:'#ffe9df'};
  const held={ink:'#165646',paper:'#ddf3e9'};
  const statColors={delivery,held,total:{ink,paper:'#e4ebf6'}};
  for(const [report,label] of sections){
    if(sections.length>1)line(label,{size:27,weight:800});
    const gap=10;
    const statWidth=(contentWidth-2*gap)/3;
    scheduleSummaryCards(report).forEach(([count,name,kind],index)=>{
      const colors=statColors[kind];
      const left=margin+index*(statWidth+gap);
      box(left,y,statWidth,61,colors.paper,12);
      textAt(layout(count,statWidth-24,29,800),left+12,y+5,colors.ink);
      textAt(layout(name,statWidth-24,15,700),left+12,y+38,colors.ink);
    });
    y+=71;
    if(Number.isInteger(report.stock)){
      line('По графику '+(report.held+report.deliver)+' · На руках '+report.held,{size:18,weight:650,color:muted});
      y+=6;
    }

    for(const venue of report.venues){
      const pad=14;
      const cardWidth=contentWidth-2*pad;
      const columnWidth=(cardWidth-20)/2;
      const name=layout(venue.name,cardWidth,22,750);
      const columns=[[venue.deliver,'Привезти',delivery],[venue.held,'На руках',held]].map(([people,state,colors])=>({
        title:layout(state+' · '+people.length,columnWidth,16,750),
        names:layout(people.length ? people.map(formatPerson).join(', ') : '—',columnWidth,20),
        colors,
      }));
      const height=2*pad+name.height+7+Math.max(...columns.map(c=>c.title.height+c.names.height));
      box(margin,y,contentWidth,height,'#ffffff',12);
      textAt(name,margin+pad,y+pad,ink);
      columns.forEach(({title,names,colors},index)=>{
        const x=margin+pad+index*(columnWidth+20);
        const top=y+pad+name.height+7;
        textAt(title,x,top,colors.ink);
        textAt(names,x,top+title.height,ink);
      });
      y+=height+8;
    }
    if(!report.venues.length)line('Нет подтверждённых назначений',{size:18,color:muted});
    y+=16;
  }

  note('Исключены из сводки по фотоаппаратам',exclusions.map(p=>p.name+(p.venue?' · '+p.venue:'')));
  if(corrections.length)note('Ручные корректировки фотоаппаратов',
    corrections.map(p=>p.name+(p.venue?' · '+p.venue:'')));
  y+=8;
  line('Остатки и открытые выдачи на момент сверки',{size:16,color:muted});
  const height=y+24;

  // Keep the entire report on one canvas, within mobile browsers' canvas limits.
  const scale=Math.min(1.75,16000/height,Math.sqrt(15000000/(width*height)));
  canvas.width=Math.max(1,Math.floor(width*scale));
  canvas.height=Math.max(1,Math.floor(height*scale));
  ctx.scale(canvas.width/width,canvas.height/height);
  ctx.textBaseline='top';
  ctx.fillStyle='#f1f5fa';
  ctx.fillRect(0,0,width,height);
  drawing.forEach(draw=>draw());
  return new Promise((resolve,reject)=>{
    canvas.toBlob(blob=>{
      canvas.width=canvas.height=1;
      if(blob)resolve(blob);
      else reject(new Error('Не удалось создать изображение.'));
    },'image/jpeg',0.94);
  });
}
