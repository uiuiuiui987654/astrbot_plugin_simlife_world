/* Floor plan artwork from the shared room footprints and facing directions. */
(function(root) {
  'use strict';
  var plan=root.RoomModel.plan;
  function rect(x,y,w,h,c,r,extra){return '<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="'+(r||0)+'" fill="'+c+'" '+(extra||'')+'/>';}
  function line(x,y,a,b,c,w){if(/^url\(/.test(c))c=/metal/.test(c)?'#bdcbb7':'#b39670';return '<path d="M'+x+' '+y+'L'+a+' '+b+'" fill="none" stroke="'+c+'" stroke-width="'+(w||1)+'"/>';}
  function oval(x,y,w,h,c){return '<ellipse cx="'+x+'" cy="'+y+'" rx="'+w+'" ry="'+h+'" fill="'+c+'"/>';}
  function surface(x,y,w,h,id){return rect(x,y,w,h,'url(#'+id+'wood)',3)+rect(x+2,y+2,w-4,h-4,'url(#'+id+'grain)',2)+line(x+3,y+h-3,x+w-3,y+h-3,'#ebcca0',1);}
  function orientedSeat(w,d,face,cinema){
    var sideways=/E|W/.test(face),L=sideways?d:w,D=sideways?w:d;
    var sofa=L>80, back=cinema?'#7f6a9e':'#39796f',seat=cinema?'#c6addb':'#8cc4ab';
    var body=rect(0,0,L,D,back,6)+rect(2,1,L-4,D*.31,seat,5);
    var count=sofa?3:1,step=(L-14)/count;
    for(var i=0;i<count;i++){
      var x=7+i*step;
      body+=rect(x,D*.27,step-1,D*.66,seat,4)+rect(x+2,D*.29,step-5,D*.5,'#ffffff22',3);
      body+=line(x+4,D*.87,x+step-5,D*.87,'#ecffe386',1.5);
    }
    body+=rect(1,6,7,D-8,seat,3)+rect(L-8,6,7,D-8,seat,3);
    if(sofa)[20,L-20].forEach(function(x,k){
      body+='<g transform="translate('+x+' 22) rotate('+(k?14:-14)+')">'+
        rect(-11,-9,22,22,'#62463544',5)+rect(-11,-11,22,22,k?'#e17b64':'#f0b04d',5)+
        rect(-8,-8,16,16,'none',4,'stroke="#fff0cb" stroke-width="1.5"')+
        oval(0,0,3,3,'#fff6e5')+'</g>';
    });
    var transform=face==='E'?'translate(0 '+d+') rotate(-90)':face==='N'?'translate('+w+' '+d+') rotate(180)':face==='W'?'translate('+w+' 0) rotate(90)':'';
    return '<g class="seat-plan" data-facing="'+face+'" transform="'+transform+'">'+body+'</g>';
  }
  function dining(w,h,id){
    var art=surface(0,0,w,h,id)+rect(w/2-10,0,20,h,'#d87d62',1)+
      line(w/2-7,1,w/2-7,h-1,'#ffdfac',1.5)+line(w/2+7,1,w/2+7,h-1,'#ffdfac',1.5);
    [19,w-19].forEach(function(x){
      [15,h-15].forEach(function(y){
        art+=rect(x-15,y-11,30,22,'#80513b74',4)+oval(x,y,9,9,'#fff8df')+
          oval(x,y,6,6,'#a1c7b5')+oval(x,y,4.5,4.5,'#fbf3da')+
          line(x+12,y-6,x+12,y+6,'#fff7d9',2);
      });
    });
    return art+oval(w/2,h/2,8,8,'#336c60')+oval(w/2-4,h/2-2,4,4,'#f3c457')+
      oval(w/2+4,h/2+3,4,4,'#fff0c8')+oval(w/2+2,h/2-4,3,3,'#e38d75');
  }
  function bath(w,h) {
    var art=rect(0,0,w,h,'#598b8c',h/2)+rect(0,0,w,h-4,'#fff7e4',h/2)+
      rect(6,5,w-12,h-14,'#63b8c0',h/2)+rect(8,8,w-16,h-17,'#96d9d7',h/2);
    for(var i=0;i<11;i++){
      var r=2+i%3;
      art+=oval(17+(i*17)%70,14+(i*29)%18,r,r,'#f6fffda6')+oval(16+(i*17)%70,13+(i*29)%18,1,1,'#fff');
    }
    return art+rect(w-15,7,7,30,'#956342',2)+rect(w-24,16,18,5,'#ffdb8a',2)+
      rect(10,1,28,9,'#ef9676',3)+line(16,1,16,10,'#ffe8c1',2);
  }
  function planFixtures(room,id){
    var b=[];
    (root.RoomModel.fixtures[room]||[]).forEach(function(f){
      if(f.type==='chair')b.push('<g transform="translate('+f.x+' '+f.y+')">'+orientedSeat(f.w,f.d,f.facing)+'</g>');
      else if(f.type==='stairs'){var n=16,run=f.w/n;b.push('<g class="stair-plan-link" data-stair-floor="2" role="button" tabindex="0" aria-label="楼梯，上二楼" pointer-events="all">');b.push(rect(f.x,f.y,f.w,f.d,'#33261c',4,'opacity=".16"'),surface(f.x,f.y,f.w,f.d,id));for(var s=1;s<n;s++){var sx=f.x+s*run;b.push(line(sx,f.y+2,sx,f.y+f.d-2,'#f1d2a7',1.2),line(sx+1.5,f.y+2,sx+1.5,f.y+f.d-2,'#7d6143',.7));}
        b.push(rect(f.x+f.w*.62,f.y,f.w*.38,f.d,'#3b2e24',2,'opacity=".18"'),line(f.x+1,f.y+f.d-1,f.x+f.w-1,f.y+f.d-1,'#5d4636',2.5),'<path d="M'+(f.x+14)+' '+(f.y+f.d*.5)+'H'+(f.x+f.w-16)+'l-7-5m7 5l-7 5" stroke="#f8e8c7" fill="none" stroke-width="1.6"/>','<rect x="'+(f.x+f.w-58)+'" y="'+(f.y+5)+'" width="52" height="18" rx="9" fill="#7d6143" opacity=".92"/>','<text x="'+(f.x+f.w-32)+'" y="'+(f.y+18)+'" text-anchor="middle" font-size="10" fill="#fff3d6" font-weight="700">上 2F</text>','</g>');}
      else if(f.type==='sink'||f.type==='basin')b.push(surface(f.x,f.y,f.w,f.d,id),oval(f.x+f.w/2,f.y+f.d/2,f.w*.33,Math.min(12,f.d*.32),'#dce6d5'),oval(f.x+f.w/2,f.y+f.d/2,f.w*.24,Math.min(8,f.d*.24),'#829e92'));
      else b.push(surface(f.x,f.y,f.w,f.d,id));
    });
    return b.join('');
  }
  function planArtwork(item,type,id,e){
    var p=plan[item.id],w=p[2],h=p[3],b=[],face=root.RoomModel.facing[item.id]||'S',wood='url(#'+id+'wood)',metal='url(#'+id+'metal)',glass='url(#'+id+'glass)';
    if(!p[4] && w>24 && h>24) b.push(rect(3,5,w,h,'#49372638',6,'pointer-events="none"'));
    if(type==='sofa'||type==='rockingchair')b.push(orientedSeat(w,h,face,item.id==='cinema_sofa'));
    else if(type==='tub')b.push(bath(w,h));
    else if(item.id==='dining_room_table')b.push(dining(w,h,id));
    else if(type==='bed'){
      b.push(root.FurnitureArt.draw(type,w,h,id,e,false),rect(6,43,w-12,h-50,'#599f89',6),
        rect(6,43,w-12,13,'#a6dac0',4),line(12,52,w-12,52,'#f1f8cb',2),
        rect(6,h-24,w-12,13,'#e7a14c',3),line(10,h-17,w-10,h-17,'#ffe89e',2));
      for(var j=0;j<4;j++)b.push(oval(20+20*j,72,4,4,'#fff2c9'),oval(20+20*j,72,2,2,'#e18a54'));
    }
    else if(type==='fridge')b.push(rect(0,0,w,h,'#285e5b',6),rect(2,1,w-5,h-5,'#80c2a9',5),
      line(3,16,w-4,16,'#397c72',2),rect(6,20,3,13,'#fff4c6',1),rect(6,7,3,6,'#fff4c6',1),
      rect(20,8,9,11,'#fff3d8',1),oval(24,9,2,2,'#cd634a'));
    else if(/^(cabinet|jewelry|bookshelf)$/.test(type)) {
      b.push(surface(0,0,w,h,id),line(w/2,3,w/2,h-3,'#7c6449',.8),rect(w*.35,h-4,w*.11,2,metal,1),rect(w*.54,h-4,w*.11,2,metal,1));
      if(type==='bookshelf')for(var i=6;i<w-5;i+=8)b.push(rect(i,4,5,h-9,['#a68d88','#8ca591','#b6ac85'][i%3],1));
    } else if(/^(monitor|screen|mirror)$/.test(type)) {
      b.push(rect(0,0,w,h,metal,2),rect(2,2,w-4,h-4,glass,1));
      if(w>h)b.push(oval(w/2,h+3,w*.17,3,'#6c8176'));else b.push(oval(w+2,h/2,3,h*.17,'#6c8176'));
    } else if(/^(dining|desk|table)$/.test(type)) {

      b.push(surface(0,0,w,h,id));
      if(type==='table')b.push(rect(6,8,14,24,'#48796e',2),rect(39,7,18,24,'#edb97d',2),
        oval(48,18,7,7,'#faf0d9'),oval(48,18,4,4,'#874837'));
    } else if(type==='stairs') {
      b.push(surface(0,0,w,h,id));for(var x=10;x<w;x+=13)b.push(line(x,2,x,h-2,'#f1d2a7',1),line(x+2,2,x+2,h-2,'#7d6143',.65));b.push(line(1,1,w-1,1,metal,2),line(1,h-1,w-1,h-1,metal,2),'<path d="M15 '+h*.5+'H'+(w-16)+'l-7-5m7 5l-7 5" stroke="#f8e8c7" fill="none" stroke-width="1.4"/>');
    } else if(type==='lamp'||type==='floorlamp') {
      b.push(oval(w*.5,h*.62,w*.36,w*.36,wood),oval(w*.5,h*.43,w*.48,w*.48,'#e6d6b3'),oval(w*.5,h*.43,w*.33,w*.33,'#fff0c6'));
    } else if(item.id==='oven') {
      b.push(rect(0,0,w,h,metal,3),rect(3,3,w-6,h-6,'#4d6259',2));[[.29,.28],[.72,.28],[.29,.72],[.72,.72]].forEach(function(a){b.push(oval(w*a[0],h*a[1],w*.15,w*.15,'#a8b3a0'),oval(w*a[0],h*a[1],w*.09,w*.09,'#4b5f56'));});
    } else b.push(root.FurnitureArt.draw(type,w,h,id,e,false));
    var finish=item.finish;
    if(finish && /^#(?:[a-f0-9]{3}|[a-f0-9]{6})$/i.test(finish.color) && root.SimLifeHomeFinish){
      var tint=root.SimLifeHomeFinish.svgFilter({id:'plan-'+item.id,finish:finish});
      if(tint)b=[tint.def,'<g filter="url(#'+tint.id+')">',b.join(''),'</g>'];
    }
    b.push(rect(-2,-2,w+4,h+4,'transparent',2,'class="item-footprint"'));
    return b.join('');
  }
  root.InteriorLayout={plan:plan,anchors:root.RoomModel.anchors,planFixtures:planFixtures,planArtwork:planArtwork};
})(typeof window==='undefined'?globalThis:window);
