  // Shared accessories use the furniture's local frame so changes of facing,
  // surface, position and colour are handled by the existing furniture editor.
  function linen(k,key,base,ink){
    var cache=k.linens||(k.linens={});
    if(cache[key])return cache[key];
    var tex=k.canvasTexture(function(c,w,h){
      c.fillStyle=base;c.fillRect(0,0,w,h);
      c.fillStyle=ink;
      for(var i=0;i<2;i++){
        c.fillRect(0,7,w,3);c.fillRect(0,14,w,1);
        for(var x=12;x<w;x+=24){
          c.beginPath();c.moveTo(x,19);c.lineTo(x+8,24);c.lineTo(x,29);c.lineTo(x-8,24);c.fill();
        }
        c.translate(0,h);c.scale(1,-1);
      }
      for(var y=0;y<h;y+=3){
        c.fillStyle=y%2?'#68443324':'#ffffff3d';c.fillRect(0,y,w,1);
      }
    },384,160);
    return cache[key]=k.material('#ffffff',.95,{map:tex,side:k.T.DoubleSide});
  }
  function stone(k){
    if(k.marble)return k.marble;
    var map=k.canvasTexture(function(c,w,h){
      c.fillStyle='#f7edda';c.fillRect(0,0,w,h);
      for(var i=0;i<5200;i++){
        var x=i*171.3%w,y=(i*73.1+i*i*.197)%h;
        c.fillStyle=['#a1836b68','#fffefa','#867a6830','#af937750'][i%4];
        c.fillRect(x,y,1+i%3,1+i%2);
      }
    },512,256);
    return k.marble=k.material('#ffffff',.32,{map:map});
  }
  function decanter(k,g,x,y,z,color,pump){
    var jar=k.group(g,x,y,z);
    vessel(k,jar,[[.036,.036,0],[.042,.042,.008],[.042,.042,.118],[.037,.037,.129],
      [.019,.019,.138],[.019,.019,.16]],k.mat(color,.26),1,16);
    k.cylB(jar,0,.043,0,.0425,.0425,.046,k.cream,false,16);
    k.cylB(jar,0,.146,0,.022,.022,.026,k.brass);
    if(pump){
      k.cylB(jar,0,.171,0,.006,.006,.024,k.chrome);
      k.box(jar,.016,.198,0,.064,.01,.018,k.brass,.003);
    }else k.cylB(jar,0,.173,0,.02,.02,.01,k.walnut);
  }
  function folded(k,g,x,y,z,w,d,color){
    var pad=k.box(g,x,y+.039,z,w,.078,d,k.fabric(color),.035);
    k.box(pad,0,.004,d/2,.9*w,.009,.005,k.cream);
    return pad;
  }
  function flowers(k,g,x,y,z,size,count){
    var bush=k.group(g,x,y,z);bush.scale.setScalar(size);
    foliage(k,bush,9,false);
    var palette=['#df785e','#f5b852','#fbefdb'];
    for(var j=0;j<count;j++){
      var a=j*2.4,xx=Math.cos(a)*.136,zz=Math.sin(a)*.136,h=.405+.082*Math.sin(j*8);
      rod(k,bush,[0,0,0],[xx,h,zz],.006,k.leafDark);
      var head=k.group(bush,xx,h,zz);head.rotation.set(.61,a,.16);
      if(!k.petals){
        var geo=new k.T.CircleGeometry(.08,40),p=geo.attributes.position;
        for(var i=1;i<p.count;i++){
          var r=.8+.2*Math.cos(5*PI*2*(i-1)/40);
          p.setXYZ(i,p.getX(i)*r,p.getY(i)*r,.035*r);
        }
        geo.computeVertexNormals();k.petals=k.keep(geo);
        k.petalMats=palette.map(function(col){return k.material(col,.86,{side:k.T.DoubleSide});});
      }
      k.mesh(k.petals,k.petalMats[j%3],head,0,0,0).rotation.x=-PI/2;
      k.sph(head,0,.014,0,.022,.019,.022,k.mat('#d89239',.75));
    }
  }
  function planterBox(k,g,L,D,H){
    var rail=k.batch(g,k.walnut),wood=k.batch(g,k.lightWood);
    k.bx(g,0,.025,0,L-.05,H-.056,D-.042,k.darkWood,.018);
    k.bx(g,0,H-.033,0,L-.07,.016,D-.07,k.soil);
    var boards=Math.ceil(L/.13);
    [-1,1].forEach(function(sd){
      for(var i=0;i<boards;i++){
        wood.box(L*((i+.5)/boards-.5),H*.5,sd*(D/2-.014),L/boards-.007,H-.06,.024);
      }
      rail.box(0,H-.017,sd*(D/2-.014),L,.034,.042);
      rail.box(sd*(L/2-.021),H-.017,0,.042,.034,D-.04);
      rail.box(0,.025,sd*(D/2-.014),L,.035,.035);
    });
    wood.done();rail.done();
    var n=Math.max(1,Math.round(L/.32));
    for(var j=0;j<n;j++){
      var root=k.group(g,L*((j+.5)/n-.5),H-.022,.034*Math.cos(j*3));
      root.rotation.y=j*1.72;
      if(j%3===1)foliage(k,root,11,false);
      else flowers(k,root,0,0,0,.68+(j%5)*.065,k.fine?4:2);
    }
  }
  function garment(k,g,x,y,len,color,turn){
    var hanger=k.group(g,x,y,0);hanger.rotation.y=turn;
    var fabric=k.fabric(color,true);
    piping(k,hanger,[[-.038,.01,0],[-.023,.042,0],[.026,.042,0],[.036,.008,0],[0,-.03,0],[0,-.086,0]],.005,k.brass);
    rod(k,hanger,[-.202,-.158,0],[0,-.081,0],.012,k.wood);
    rod(k,hanger,[.202,-.158,0],[0,-.081,0],.012,k.wood);
    var geo=new k.T.PlaneGeometry(1,1,k.fine?24:12,10),p=geo.attributes.position;
    for(var i=0;i<p.count;i++){
      var u=2*p.getX(i),v=.5-p.getY(i),edge=Math.abs(u);
      var wave=Math.cos(u*PI*4+v*.6);
      var half=.215+.061*v*v-.028*Math.sin(PI*v);
      var x1=u*half,y1=-.092-len*v-.071*edge*(1-v)+.011*wave*v;
      p.setXYZ(i,x1,y1,.024*wave*(.48+v*.52)+.017*(1-u*u));
    }
    geo.computeVertexNormals();
    k.mesh(k.keep(geo),fabric,hanger,0,0,0);
    [-1,1].forEach(function(sd){
      var sleeve=k.box(hanger,sd*.208,-.32,.006,.09,.347,.063,fabric,.029);
      sleeve.rotation.z=sd*.236;
      k.box(sleeve,0,-.141,0,.094,.022,.065,k.cream,.008);
    });
    k.box(hanger,0,-.119,.017,.117,.056,.084,fabric,.021);
    if(k.fine)k.box(hanger,0,-.11,.06,.059,.018,.003,k.cream);
  }
  function placeSetting(k,g,x,y,z,side){
    var p=k.group(g,x,y+.003,z);if(side<0)p.rotation.y=PI;
    k.bx(p,0,0,0,.423,.004,.315,linen(k,'mat','#b2baa0','#fff3d5'),.002);
    vessel(k,p,[[.088,.088,.005],[.121,.121,.017],[.126,.126,.026],[.122,.122,.03],
      [.085,.085,.014],[.001,.001,.014]],k.porcelain,1,28);
    k.cylB(p,0,.013,0,.088,.088,.002,k.porcelain);
    k.tor(p,0,.03,0,.12,.0025,k.brass).rotation.x=PI/2;
    var napkin=k.box(p,0,.032,0,.078,.022,.167,k.fabric('#b96349'),.008);
    k.box(napkin,0,.012,0,.08,.004,.025,k.brass);
    var cutlery=k.batch(p,k.steel);
    [-1,1].forEach(function(sd){cutlery.box(.159*sd,.009,.019,.012,.008,.142);});
    cutlery.box(.155,.011,-.07,.021,.008,.086);
    cutlery.box(-.159,.011,-.057,.028,.007,.022);
    for(var n=-1;n<=1;n++)cutlery.box(-.159+n*.011,.011,-.086,.004,.006,.037);
    cutlery.done();
    var stem=k.group(p,.163,.005,-.148);
    k.cylB(stem,0,0,0,.031,.031,.004,k.glass);
    k.cylB(stem,0,.004,0,.004,.004,.066,k.glass);
    vessel(k,stem,[[.005,.005,.067],[.04,.04,.091],[.042,.042,.117],[.035,.035,.153]],k.glass,1,18);
    k.cylB(stem,0,.087,0,.04,.027,.023,k.material('#bf803e',.22,{transparent:true,opacity:.66}));
  }
