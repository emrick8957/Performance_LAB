function csvCell(value){let s=String(value??'');if(/^\s*[=+@\-\t\r]/.test(s)&&typeof value!=='number')s="'"+s;return '"'+s.replaceAll('"','""')+'"';}
function saveFile(name,blob){
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
}
async function svgImage(svg){
  const url=URL.createObjectURL(new Blob([svg],{type:'image/svg+xml;charset=utf-8'}));try{
    const img=new Image();img.src=url;await img.decode();return img;
  }finally{URL.revokeObjectURL(url);}
}
async function imageSheet(svgs,columns=1){
  const imgs=await Promise.all(svgs.map(svgImage));if(!imgs.length)throw Error('没有可用图表');
  const widths=imgs.map(i=>i.naturalWidth),width=Math.max(...widths),rows=[];
  for(let i=0;i<imgs.length;i+=columns)rows.push(Math.max(...imgs.slice(i,i+columns).map(x=>x.naturalHeight)));
  const height=rows.reduce((a,b)=>a+b,0),w=width*Math.min(imgs.length,columns);
  if(w*height>72000000||height>32767)throw Error('图片尺寸超过浏览器预算，请逐页导出。');
  const c=document.createElement('canvas');c.width=w;c.height=height;const ctx=c.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,w,height);
  let y=0;rows.forEach((h,r)=>{imgs.slice(r*columns,(r+1)*columns).forEach((img,k)=>ctx.drawImage(img,k*width,y));y+=h;});
  return new Promise((ok,no)=>c.toBlob(b=>b?ok(b):no(Error('未能生成图片，请缩小图表范围后重试')),'image/png'));
}
