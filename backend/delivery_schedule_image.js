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

function createScheduleImage(card){
  const canvas=document.createElement('canvas');
  const ctx=canvas.getContext('2d');
  if(!ctx)throw new Error('Не удалось создать изображение.');

  const width=800;
  const margin=20;
  const contentWidth=width-2*margin;
  const cardStyle=getComputedStyle(card);
  const {color:ink,backgroundColor:surface}=cardStyle;
  const muted=cardStyle.getPropertyValue('--schedule-muted').trim()||ink;
  const drawing=[];
  let y=0;

  function box(x,top,w,h,color,radius=0,edge=''){
    drawing.push(()=>{
      ctx.fillStyle=color;
      ctx.beginPath();
      if(radius&&ctx.roundRect)ctx.roundRect(x,top,w,h,radius);
      else ctx.rect(x,top,w,h);
      ctx.fill();
      if(edge){
        ctx.strokeStyle=edge;
        ctx.lineWidth=1.5;
        ctx.stroke();
      }
    });
  }

  function layout(text,maxWidth,size,weight=500){
    const font=weight+' '+size+'px system-ui, sans-serif';
    const leading=Math.ceil(size*1.35);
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

  function band(text,size,weight,color,background){
    const pad=12;
    const block=layout(text,contentWidth-2*pad,size,weight);
    box(margin,y,contentWidth,block.height+2*pad,background,12);
    textAt(block,margin+pad,y+pad,color);
    y+=block.height+2*pad+9;
  }

  const hero=card.querySelector('.camera-schedule-hero');
  const heroStyle=getComputedStyle(hero);
  const date=hero.querySelector('.camera-schedule-date');
  const dateBlock=layout(date.textContent.trim().toLocaleUpperCase('ru'),contentWidth,18,750);
  const title=layout(hero.querySelector('h3').textContent,contentWidth,39,800);
  const heroHeight=24+dateBlock.height+7+title.height+20;
  box(0,0,width,heroHeight,heroStyle.backgroundColor);
  textAt(dateBlock,margin,24,getComputedStyle(date).color);
  textAt(title,margin,31+dateBlock.height,heroStyle.color);
  y=heroHeight+17;

  const exclusion=hero.querySelector('.camera-exclusion-pill');
  if(exclusion){
    const style=getComputedStyle(exclusion);
    band(exclusion.textContent,17,650,style.color,style.backgroundColor);
  }

  const stats=Array.from(card.querySelectorAll('.camera-schedule-stat'));
  const statGap=10;
  const statWidth=(contentWidth-(stats.length-1)*statGap)/stats.length;
  const tiles=stats.map(stat=>{
    const value=stat.querySelector('strong');
    const label=stat.querySelector('span');
    return {
      value:layout(value.textContent,statWidth-24,36,800),
      label:layout(label.textContent,statWidth-24,19,700),
      style:getComputedStyle(stat),
    };
  });
  const statHeight=22+Math.max(...tiles.map(tile=>tile.value.height+tile.label.height));
  tiles.forEach(({value,label,style},i)=>{
    const x=margin+(statWidth+statGap)*i;
    box(x,y,statWidth,statHeight,style.backgroundColor,22);
    textAt(value,x+12,y+9,style.color);
    textAt(label,x+12,y+11+value.height,style.color);
  });
  y+=statHeight+14;

  const context=card.querySelector('.camera-schedule-context');
  if(context){
    const block=layout(context.textContent,contentWidth,20,650);
    textAt(block,margin+2,y,muted);
    y+=block.height+12;
  }

  const table=card.querySelector('.camera-schedule-table');
  if(table){
    const pad=12;
    const gap=8;
    const headings=Array.from(table.tHead.rows[0].cells);
    const tableWidth=table.getBoundingClientRect().width;
    const widths=headings.map(cell=>contentWidth*cell.getBoundingClientRect().width/tableWidth);
    const left=[margin,margin+widths[0],margin+widths[0]+widths[1]];
    const headerRow=headings.map((cell,index)=>({
      label:layout(cell.textContent.trim().toLocaleUpperCase('ru'),widths[index]-2*pad,16,800),
      color:getComputedStyle(cell).color,
    }));
    const rows=Array.from(table.tBodies[0].rows,row=>Array.from(row.cells,(cell,index)=>{
      const badge=cell.querySelector('.camera-schedule-badge');
      const badgeWidth=badge ? Math.max(34,badge.textContent.length*11+14) : 0;
      const label=badge ? badge.nextElementSibling.textContent : cell.textContent;
      const contentWidth=widths[index]-2*pad-(badge ? badgeWidth+gap : 0);
      return {
        label:layout(label,contentWidth,21,index===0 ? 760 : 500),
        badge:badge ? {width:badgeWidth,value:badge.textContent,style:getComputedStyle(badge)} : null,
      };
    }));
    const headerHeight=2*pad+Math.max(...headerRow.map(cell=>cell.label.height));
    const heights=rows.map(row=>2*pad+Math.max(...row.map(cell=>cell.label.height)));
    const frame=getComputedStyle(table.parentElement);
    box(margin,y,contentWidth,headerHeight+heights.reduce((total,h)=>total+h,0),
      frame.backgroundColor,20,frame.borderTopColor);
    headerRow.forEach(({label,color},index)=>textAt(label,left[index]+pad,y+pad,color));
    y+=headerHeight;
    rows.forEach((row,index)=>{
      box(margin,y,contentWidth,1.5,frame.borderTopColor);
      row.forEach(({label,badge},column)=>{
        let x=left[column]+pad;
        if(badge){
          box(x,y+pad,badge.width,29,badge.style.backgroundColor,8);
          const count=layout(badge.value,badge.width,18,750);
          ctx.font=count.font;
          const countWidth=ctx.measureText(badge.value).width;
          textAt(count,x+(badge.width-countWidth)/2,y+pad+2,badge.style.color);
          x+=badge.width+gap;
        }
        textAt(label,x,y+pad,ink);
      });
      y+=heights[index];
    });
    y+=16;
  }else{
    const empty=card.querySelector('.camera-schedule-empty');
    const text=layout(empty.textContent,contentWidth,18);
    textAt(text,margin,y,muted);
    y+=text.height+10;
  }

  for(const note of card.querySelectorAll('.camera-schedule-stock')){
    const style=getComputedStyle(note);
    const text=Array.from(note.children,part=>part.textContent).join(' · ');
    band(text,18,600,style.color,style.backgroundColor);
  }
  for(const note of card.querySelectorAll('.camera-schedule-freshness')){
    const text=layout(note.textContent,contentWidth,17);
    textAt(text,margin,y,muted);
    y+=text.height+4;
  }
  const height=y+13;

  // Keep the entire report on one canvas, within mobile browsers' canvas limits.
  const scale=Math.min(1.75,16000/height,Math.sqrt(15000000/(width*height)));
  canvas.width=Math.max(1,Math.floor(width*scale));
  canvas.height=Math.max(1,Math.floor(height*scale));
  ctx.scale(canvas.width/width,canvas.height/height);
  ctx.textBaseline='top';
  ctx.fillStyle=surface;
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
