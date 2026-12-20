  // ------------------------------------------------------------------ items
  var items={};
  // ---- bedroom
  items.bed=function(k,g,s){var L=s.L,D=s.Dd,mw=L-.08,BT=.6,back=-D/2,front=D/2,sheet=k.material('#fbf6ee',.95,{map:k.tex.cloth}),duvet=k.material('#64a598',.95,{map:k.tex.quilt,side:k.T.DoubleSide});
    k.legs(g,L,D,.15,.1);k.box(g,0,.25,.04,L,.2,D-.08,k.wood,.04);k.box(g,0,.47,.05,mw,.22,D-.16,sheet,.07);k.box(g,0,.37,.05,mw+.008,.012,D-.15,k.cream,.004);
    k.box(g,0,.66,back+.05,L+.06,1.02,.1,k.wood,.04);var channels=k.batch(g,k.lavender),width=(L-.1)/9;
    for(var i=-4;i<=4;i++)channels.box(width*i,.745,back+.127,width-.004,.67,.112,.048);
    channels.done();
    k.box(g,0,1.122,back+.108,L-.05,.012,.019,k.brass);
    [-1,1].forEach(function(sd){var pl=k.mesh(k.pillow(mw*.44,.17,.42),k.white,g,sd*mw*.235,BT+.077,back+.406);pl.rotation.x=.28;pl.rotation.y=sd*.04;cushionEdge(k,pl,k.fabric('#dfc290'));});
    var cu=k.mesh(k.pillow(.42,.13,.34),embroidered(k,'#d4765c'),g,.05,BT+.122,back+.644);cu.rotation.x=.85;cu.rotation.z=.06;
    cushionEdge(k,cu,k.cream);
    k.sph(cu,0,.067,0,.023,.01,.023,k.cream);
    var dl=front-(back+.72)-.02;k.mesh(k.drape(mw,dl,.17,.15,.05,.019,true),duvet,g,0,BT,back+.72+dl/2);
    var cuff=k.cyl(g,0,BT+.016,back+.72,.036,.036,mw+.035,sheet);cuff.rotation.z=PI/2;cuff.scale.set(1,1,.75);
    bedRunner(k,g,mw,BT,front-.42);
  };
  items.wardrobe=function(k,g,s){var L=s.L,D=s.Dd,fz=D/2;k.bx(g,0,0,-.01,L-.08,.12,D-.06,k.darkWood,.01);k.box(g,0,1.11,0,L,1.98,D,k.wood,.025);k.box(g,0,2.12,0,L+.06,.05,D+.05,k.cream,.012);k.box(g,0,2.165,0,L+.02,.04,D+.02,k.cream,.012);
    [-1,1].forEach(function(sd){var xx=sd*L*.247;k.box(g,xx,1.12,fz+.015,L*.475,1.86,.045,k.wood,.012);var fr=k.batch(g,k.cream);fr.box(xx,1.95,fz+.042,L*.41,.035,.012).box(xx,.29,fz+.042,L*.41,.035,.012).box(xx-L*.19,1.12,fz+.042,.035,1.66,.012).box(xx+L*.19,1.12,fz+.042,.035,1.66,.012).box(xx,1.36,fz+.042,L*.41,.025,.012);fr.done();
      var sl=k.batch(g,k.mat('#d2bb9c',.7));for(var r=0;r<7;r++){sl.box(xx-L*.15+r*L*.05,1.6,fz+.045,.012,.42,.008);sl.box(xx-L*.15+r*L*.05,.74,fz+.045,.012,.92,.008);}sl.done();k.sph(g,sd*.07,1.12,fz+.06,.022,.022,.018,k.brass);});
    k.box(g,-.38,2.32,0,.42,.26,.3,k.basket,.03);k.box(g,.12,2.29,0,.32,.2,.28,k.basket,.03);};
  items.bedside_lamp=function(k,g,s){k.cylB(g,0,0,0,.09,.11,.04,k.brass);k.sph(g,0,.12,0,.075,.09,.075,k.mat('#d9cbb9',.35));k.cylB(g,0,.2,0,.012,.012,.18,k.brass);
    var shadeM=k.material('#f4e4bd',.8,{emissive:'#ffd395',emissiveIntensity:.12,lit:[.12,.65],side:k.T.DoubleSide});pleatedShade(k,g,.27,.11,.18,.22,shadeM);
    k.sph(g,0,.32,0,.04,.05,.04,k.emissive('#fff6df',.3,2)).castShadow=false;k.pointLight(g,0,.32,.05,'#ffcf8d',.25,3.2,4.5);};
  // Study desk lamp: balanced-arm architect lamp at the back-left of the desk, reaching toward the work area.
  items.desk_lamp=function(k,g,s){var T=k.T,V=function(x,y,z){return new T.Vector3(x,y,z);},body=k.material('#36574a',.38,{metalness:.45}),joint=k.mat('#22312b',.4,.5),steel=k.chrome,
      hd=V(.78,0,.62).normalize(),side=V(hd.z,0,-hd.x);
    // weighted base, brass ring, rocker switch
    k.cylB(g,0,0,0,.078,.084,.022,body);k.tor(g,0,.022,0,.07,.004,k.brass).rotation.x=Math.PI/2;k.cylB(g,0,.022,0,.03,.045,.014,body);
    k.bx(g,-.035,.03,-.035,.022,.008,.014,joint,.003);k.cylB(g,0,.036,0,.012,.012,.03,joint);
    // shoulder yoke + axle
    var J0=V(0,.07,0);[-1,1].forEach(function(sd){k.bx(g,side.x*sd*.018,.058,side.z*sd*.018,.006,.04,.03,body,.002).rotation.y=Math.atan2(hd.x,hd.z);});
    function axle(p){var c=k.cyl(g,p.x,p.y,p.z,.009,.009,.05,joint);c.quaternion.setFromUnitVectors(V(0,1,0),side);[-1,1].forEach(function(sd){k.sph(g,p.x+side.x*sd*.028,p.y,p.z+side.z*sd*.028,.012,.012,.012,steel);});}
    function arm(a,b,gap){[-1,1].forEach(function(sd){var o=side.clone().multiplyScalar(sd*gap);rod(k,g,[a.x+o.x,a.y,a.z+o.z],[b.x+o.x,b.y,b.z+o.z],.0048,body);});}
    function spring(a,b,off){var d=b.clone().sub(a),L=d.length(),u=d.clone().normalize(),n=side.clone().cross(u).normalize(),pts=[],turns=Math.round(L*90);for(var i=0;i<=turns*10;i++){var t=i/(turns*10),ang=t*turns*Math.PI*2,c=a.clone().add(d.clone().multiplyScalar(t)).add(n.clone().multiplyScalar(off));pts.push(c.add(side.clone().multiplyScalar(Math.cos(ang)*.006)).add(n.clone().multiplyScalar(Math.sin(ang)*.006)));}
      k.mesh(k.keep(new T.TubeGeometry(new T.CatmullRomCurve3(pts),turns*10,.0012,5,false)),steel,g,0,0,0);rod(k,g,a.clone().add(n.clone().multiplyScalar(off)).toArray(),a.clone().add(n.clone().multiplyScalar(off)).add(u.clone().multiplyScalar(-.03)).toArray(),.0015,steel);}
    axle(J0);
    var J1=J0.clone().add(hd.clone().multiplyScalar(.15)).add(V(0,.31,0));arm(J0,J1,.014);var sa=J0.clone().lerp(J1,.18),sb=J0.clone().lerp(J1,.62);spring(sa,sb,.018);spring(sa,sb,-.018);axle(J1);
    var J2=J1.clone().add(hd.clone().multiplyScalar(.3)).add(V(0,-.06,0));arm(J1,J2,.012);var sc=J1.clone().lerp(J2,.15),sd2=J1.clone().lerp(J2,.55);spring(sc,sd2,.016);axle(J2);
    // shade: aimed down and forward onto the desk
    var head=k.group(g,J2.x,J2.y,J2.z);head.quaternion.setFromUnitVectors(V(0,-1,0),hd.clone().multiplyScalar(.55).add(V(0,-1,0)).normalize());
    k.cylB(head,0,-.035,0,.016,.016,.035,joint);k.cylB(head,0,-.06,0,.034,.026,.028,body);
    k.cylB(head,0,-.175,0,.034,.082,.118,k.material('#36574a',.38,{metalness:.45,side:T.DoubleSide}),true,28);
    k.cylB(head,0,-.173,0,.031,.078,.112,k.material('#fff1d2',.6,{emissive:'#ffd595',emissiveIntensity:.08,lit:[.08,.9],side:T.BackSide}),true,28);
    k.tor(head,0,-.175,0,.082,.0035,k.brass).rotation.x=Math.PI/2;
    k.sph(head,0,-.13,0,.03,.034,.03,k.emissive('#fff6df',.25,2.2)).castShadow=false;
    k.pointLight(head,0,-.2,0,'#ffcf8d',.2,3,3.2);
    // power cord running off the back edge of the desk
    k.mesh(k.keep(new T.TubeGeometry(new T.CatmullRomCurve3([V(-.05,.012,-.06),V(-.07,.004,-.09),V(-.075,.0,-.1),V(-.078,-.04,-.104),V(-.08,-.6,-.11)]),24,.0028,6,false)),k.mat('#2b2a2e',.6),g,0,0,0);
  };
  items.aroma_diffuser=function(k,g,s){k.cylB(g,0,0,0,.07,.085,.04,k.darkWood);k.sph(g,0,.085,0,.085,.075,.085,k.material('#e8eee3',.25,{transparent:true,opacity:.9}));k.cylB(g,0,.15,0,.018,.022,.02,k.darkWood);var mist=k.material('#ffffff',1,{transparent:true,opacity:.22,depthWrite:false});[0,1,2].forEach(function(i){k.sph(g,Math.sin(i*2)*.015,.2+i*.05,0,.03+i*.012,.025+i*.01,.03+i*.012,mist).castShadow=false;});};
  items.bedtime_book=function(k,g,s){var L=s.L,D=s.Dd;k.bx(g,0,0,0,L,.02,D,k.mat('#7f9b8e',.7),.004);k.bx(g,.004,.02,0,L-.012,.016,D-.012,k.cream,.002);k.bx(g,0,.036,0,L,.012,D,k.mat('#9fb5a3',.7),.003);k.bx(g,.03,.03,D/2+.01,.012,.003,.06,k.mat('#c4877f'));};
  items.vanity_mirror=function(k,g,s){var L=s.L,D=s.Dd;k.legs(g,L,D,.13,.06);k.bx(g,0,.13,0,L,.6,D,k.wood,.02);k.bx(g,0,.725,0,L+.04,.04,D+.04,k.cream,.015);
    [-1,1].forEach(function(sd){for(var r=0;r<3;r++){var y=.25+r*.18;k.box(g,sd*L*.3,y,D/2+.01,L*.36,.16,.03,k.wood,.01);k.box(g,sd*L*.3,y,D/2+.035,.1,.02,.02,k.brass,.006);}});k.box(g,0,.6,D/2+.01,L*.2,.12,.03,k.wood,.01);
    var mh=.86,my=.77+mh/2,mz=-D/2+.12;k.box(g,0,my,mz,L*.62,mh,.06,k.wood,.03);k.box(g,0,my,mz,L*.62-.08,mh-.08,.07,k.brass,.008);k.mirror(k.box(g,0,my,mz+.04,L*.62-.13,mh-.13,.006,k.material('#ffffff',.04,{metalness:1})));
    var bulbs=k.emissive('#ffebc4',.38,1.15);
    [-1,1].forEach(function(sd){
      for(var i=0;i<5;i++)k.sph(g,sd*(L*.31-.034),my+(i-2)*.164,mz+.048,.021,.021,.021,bulbs);
    });
    k.box(g,L*.314,.78,.081,.327,.03,.195,k.walnut,.009);
    decanter(k,g,L*.314-.09,.798,.06,'#c98994',false);
    decanter(k,g,L*.314+.016,.798,.047,'#afc1ac',true);
    k.cylB(g,L*.314+.098,.796,.114,.046,.046,.042,k.lavender);
    k.cylB(g,L*.314+.098,.838,.114,.047,.047,.012,k.brass);
    plant(k,k.group(g,-L*.356,.766,-.016),0,0,.48,{pot:k.porcelain});
    var sx=0,sz=D/2+.3;[[-1,-1],[1,-1],[-1,1],[1,1]].forEach(function(q){var leg=k.cylB(g,sx+q[0]*.1,0,sz+q[1]*.1,.016,.012,.4,k.darkWood);leg.rotation.set(q[1]*.1,0,-q[0]*.1);});k.cylB(g,sx,.38,sz,.2,.18,.08,k.lavender);k.sph(g,sx,.46,sz,.19,.035,.19,k.lavender);};
  items.plush=function(k,g,s){var y0=.07,fur=k.mat('#debf96',1),snout=k.mat('#f5e3c5'),eye=k.mat('#4b454c',.3),bow=k.mat('#b99ac3',.8);
    k.sph(g,0,y0+.12,0,.15,.17,.13,fur);k.sph(g,0,y0+.32,0,.14,.13,.12,fur);[-1,1].forEach(function(sd){k.sph(g,sd*.11,y0+.42,0,.055,.055,.04,fur);k.sph(g,sd*.11,y0+.42,.02,.03,.03,.02,snout);k.sph(g,sd*.055,y0+.34,.106,.014,.017,.009,eye);k.sph(g,sd*.14,y0+.12,.02,.055,.09,.055,fur);k.sph(g,sd*.08,y0-.01,.06,.07,.05,.09,fur);k.sph(g,sd*.04,y0+.21,.12,.035,.022,.02,bow);});
    k.sph(g,0,y0+.29,.115,.07,.05,.03,snout);k.sph(g,0,y0+.31,.145,.019,.014,.009,eye);k.sph(g,0,y0+.12,.12,.08,.09,.02,snout);};
  // ---- living room
  items.sofa=function(k,g,s){seatSofa(k,g,s.L,Math.min(s.Dd,1.0),{color:'#478d82',cushion:'#91c6ad',throws:['#eda94e','#e6856b']});};
  items.tv=function(k,g,s){var dark=k.mat('#2b2a2e',.4);k.bx(g,0,0,-.0,.5,.018,.22,dark,.006);k.bx(g,0,.018,-.01,.08,.08,.04,dark,.01);k.box(g,0,.56,0,1.58,.9,.035,k.blackGloss,.012);
    var scr=k.canvasTexture(function(c,w,h){
      var gr=c.createLinearGradient(0,0,w,h);
      gr.addColorStop(0,'#172030');gr.addColorStop(.5,'#354959');gr.addColorStop(1,'#141b2b');
      c.fillStyle=gr;c.fillRect(0,0,w,h);
      c.fillStyle='#e6f3f818';
      [35,162].forEach(function(x){
        c.beginPath();c.moveTo(x,0);c.lineTo(x+115,0);c.lineTo(x-35,h);c.lineTo(x-150,h);c.fill();
      });
      if(k.night)art(17,['#263451','#bd735e','#f9c486','#405969'])(c,w,h);
    },512,288);
    k.box(g,0,.039,.207,.976,.078,.09,k.black,.023);
    k.box(g,0,.041,.254,.937,.049,.008,k.mat('#454447',.88),.003);
    k.box(g,.401,.042,.26,.024,.005,.004,k.emissive('#b0d8bb',.9,1.5));
    k.box(g,0,.56,.019,1.5,.84,.002,k.material('#ffffff',.15,{map:scr,emissive:'#ffffff',emissiveMap:scr,emissiveIntensity:.05,lit:[.05,.9]})).castShadow=false;};
  items.coffee_table=function(k,g,s){var L=s.L,D=s.Dd,H=.46;var top=k.cylB(g,0,H-.045,0,.5,.5,.045,k.wood);top.scale.set(L,1,D);var sh=k.cylB(g,0,.12,0,.5,.5,.02,k.wood);sh.scale.set(L*.8,1,D*.75);
    [[-1,-1],[1,-1],[-1,1],[1,1]].forEach(function(q){k.cylB(g,q[0]*L*.32,0,q[1]*D*.28,.022,.018,H-.04,k.darkWood);});var book=k.group(g,L*.264,H,-.024);
    book.rotation.y=-.19;
    k.bx(book,0,0,0,.225,.039,.165,k.mat('#508771',.6),.006);
    k.bx(book,0,.006,.006,.217,.025,.157,k.cream,.003);
    k.bx(book,.02,.04,0,.12,.002,.04,k.brass);
    var cup=k.group(g,-L*.26,H,.054);
    k.cylB(cup,0,0,0,.086,.078,.009,k.walnut);
    vessel(k,cup,[[.036,.036,.009],[.043,.043,.012],[.052,.052,.032],[.055,.055,.094],
      [.053,.053,.098],[.05,.05,.096],[.047,.047,.036]],k.porcelain,1,28);
    k.tor(cup,0,.092,0,.055,.002,k.brass).rotation.x=PI/2;
    piping(k,cup,[[.053,.077,0],[.08,.078,0],[.081,.054,0],[.046,.027,0]],.006,k.porcelain);
    var latte=k.canvasTexture(function(c,w,h){
      c.fillStyle='#a25c32';c.fillRect(0,0,w,h);c.translate(w/2,h/2);
      c.fillStyle='#ffe9bb';
      for(var j=0;j<5;j++){
        [-1,1].forEach(function(sd){
          c.beginPath();c.ellipse(sd*(15-j*2),-27+j*12,18-j*2,5,-sd*.5,0,PI*2);c.fill();
        });
      }
      c.fillRect(-1,-32,3,70);
    },128,128);
    k.cylB(cup,0,.084,0,.05,.05,.002,k.material('#ffffff',.4,{map:latte}));
  };
  items.record_player=function(k,g,s){var L=s.L,D=s.Dd;k.bx(g,0,0,0,L,.08,D,k.walnut,.012);k.cylB(g,-.06,.08,0,.16,.16,.015,k.chrome);k.cylB(g,-.06,.095,0,.15,.15,.004,k.blackGloss);k.cylB(g,-.06,.099,0,.05,.05,.002,k.mat('#c8786a',.6));
    k.cylB(g,.19,.08,-.13,.02,.02,.04,k.chrome);var arm=k.box(g,.14,.125,-.03,.012,.012,.24,k.chrome);arm.rotation.y=.35;k.bx(g,.2,.08,.15,.05,.01,.03,k.chrome);};
  items.game_console=function(k,g,s){k.bx(g,0,0,-.02,.22,.06,.3,k.mat('#f3f0ea',.4),.012);k.bx(g,0,.03,.131,.18,.004,.004,k.emissive('#7fb3e6',.4,1.4));var c=k.group(g,.0,0,.2);k.bx(c,0,0,0,.12,.025,.06,k.mat('#8f9eae',.5),.012);k.sph(c,-.055,.015,.01,.03,.02,.03,k.mat('#8f9eae',.5));k.sph(c,.055,.015,.01,.03,.02,.03,k.mat('#8f9eae',.5));c.rotation.y=.4;};
  items.board_game=function(k,g,s){var t=k.canvasTexture(function(c,w,h){for(var i=0;i<8;i++)for(var j=0;j<8;j++){c.fillStyle=(i+j)%2?'#e8dcc0':'#9d8467';c.fillRect(i*w/8,j*h/8,w/8,h/8);}},128,128);k.bx(g,0,0,0,.36,.014,.36,k.material('#ffffff',.6,{map:t}),.004);
    [[-.12,-.12,'#c8786a'],[.05,-.05,'#5f7e9b'],[.12,.1,'#c8786a'],[-.05,.12,'#5f7e9b'],[0,0,'#e3c27a']].forEach(function(p){k.cylB(g,p[0],.014,p[1],.016,.02,.035,k.mat(p[2],.4));k.sph(g,p[0],.06,p[1],.016,.016,.016,k.mat(p[2],.4));});k.bx(g,.26,0,.08,.14,.035,.2,k.mat('#c9b49a',.6),.006);};
  items.floor_lamp=function(k,g,s){k.cylB(g,0,0,0,.15,.17,.03,k.brass);k.cylB(g,0,.03,0,.012,.012,1.38,k.brass);var sm=k.material('#f4e4bd',.8,{emissive:'#ffd395',emissiveIntensity:.1,lit:[.1,.7],side:k.T.DoubleSide});pleatedShade(k,g,1.34,.16,.24,.3,sm);k.sph(g,0,1.42,0,.05,.06,.05,k.emissive('#fff6df',.3,2)).castShadow=false;k.pointLight(g,0,1.42,0,'#ffd29a',.2,2.6,5);};
  items.yoga_mat=function(k,g,s){var L=s.L,D=s.Dd,m=k.mat('#a98fae',.85);k.bx(g,.12,0,0,L-.3,.008,D-.08,m,.003);var r=k.cyl(g,-L/2+.14,.08,0,.08,.08,D-.08,m);r.rotation.x=PI/2;k.cylB(g,-L/2+.14,.0,D/2-.04,.075,.075,.002,k.mat('#8e7493',.85)).rotation.x=PI/2;};
  items.piano=function(k,g,s){
    var L=s.L,D=s.Dd,z=-D/2,front=z+.42;
    var lacquer=k.material('#34303a',.3,{metalness:.12}),trim=k.batch(g,k.brass);
    k.bx(g,0,.045,z+.21,L,1.18,.42,lacquer,.028);
    k.bx(g,0,1.225,z+.21,L+.045,.045,.46,k.walnut,.013);
    k.bx(g,0,.068,front+.01,L-.16,.57,.018,k.mat('#242532',.48),.008);
    k.bx(g,0,0,z+.225,L+.018,.072,.45,lacquer,.014);
    k.bx(g,0,.69,front+.105,L-.045,.058,.23,lacquer,.014);
    [-1,1].forEach(function(sign){
      var x=sign*(L/2-.055);
      k.bx(g,x,.04,front+.14,.065,.73,.075,lacquer,.012);
      k.bx(g,x,0,front+.09,.09,.06,.24,lacquer,.014);
      k.bx(g,x,.69,front+.108,.085,.127,.23,lacquer,.013);
      trim.box(x,.103,front+.14,.073,.018,.082);
    });
    // A0 to C8. All 88 keys are raised meshes in two batches.
    var ivory=k.batch(g,k.porcelain),ebony=k.batch(g,k.black),step=(L-.21)/52;
    for(var i=0;i<52;i++){
      var x=(i-25.5)*step;
      ivory.box(x,.76,front+.107,step-.0015,.024,.196);
      if(i<51 && i%7!==1 && i%7!==4)ebony.box(x+step/2,.786,front+.066,step*.61,.03,.117);
    }
    ivory.done();ebony.done();
    trim.box(0,.832,front+.009,L-.22,.009,.016).box(0,1.213,front+.004,L-.055,.012,.012);
    [-.073,0,.073].forEach(function(x){trim.box(x,.071,front+.069,.038,.017,.14,.003);});
    trim.done();
    var stand=k.group(g,0,.858,front+.064);
    stand.rotation.x=-.17;
    k.bx(stand,0,-.014,.01,.73,.024,.12,k.walnut,.006);
    var score=k.canvasTexture(function(c,w,h){
      c.fillStyle='#fff6d9';c.fillRect(0,0,w,h);c.fillStyle='#d9c7a1';c.fillRect(w/2-2,0,4,h);
      c.fillStyle='#51453e';
      for(var side=0;side<2;side++)for(var j=0;j<4;j++){
        var x=side*256+20,y=26+j*55;
        for(var row=0;row<5;row++)c.fillRect(x,y+row*6,216,1.6);
        for(var note=0;note<11;note++){
          var u=x+11+note*19,v=y+3*((note*5+side+j)%8);
          c.beginPath();c.ellipse(u,v,4.5,3.1,-.32,0,2*PI);c.fill();c.fillRect(u+3,v-15,1.7,15);
        }
      }
    },512,256);
    k.bx(stand,0,0,.014,.56,.28,.009,k.material('#ffffff',.88,{map:score}),.002);
    plant(k,k.group(g,L*.36,1.27,z+.21),0,0,.37,{pot:k.porcelain,leaves:7});
  };
  items.aquarium=function(k,g,s){
    var L=s.L,D=s.Dd,H=.58,frame=k.batch(g,k.mat('#294246',.42));
    frame.box(0,.025,0,L,.05,D,.009).box(0,H-.024,0,L,.048,D,.01);
    [-1,1].forEach(function(side){frame.box(side*(L/2-.012),H*.5,-D/2+.012,.022,H,.022);});
    frame.done();
    var reef=k.canvasTexture(function(c,w,h){
      var light=c.createLinearGradient(0,0,0,h);
      light.addColorStop(0,'#94eddf');light.addColorStop(.48,'#368f99');light.addColorStop(1,'#153e55');
      c.fillStyle=light;c.fillRect(0,0,w,h);
      for(var i=0;i<18;i++){
        c.fillStyle='rgba(225,255,246,0.09)';c.beginPath();c.moveTo(30*i,0);c.lineTo(30*i+8,0);
        c.lineTo(30*i-86,h);c.closePath();c.fill();
      }
    },512,192);
    k.box(g,0,.28,-D/2+.013,L-.035,.5,.012,k.material('#fff',.55,{map:reef,emissive:'#fff',emissiveMap:reef,emissiveIntensity:.38}));
    var glass=k.material('#a4ece8',.18,{transparent:true,opacity:.135,depthWrite:false});
    k.bx(g,0,.05,0,L-.012,H-.1,D-.01,glass).castShadow=false;
    k.bx(g,0,.05,0,L-.036,.042,D-.028,k.mat('#dfc08e',1),.015);
    [-1,1].forEach(function(sd){
      var leaves=k.group(g,L*.366*sd,.09,-.025);
      leaves.scale.set(1.5,1.53,1.2);foliage(k,leaves,16,true);
    });
    var rock=k.mat('#b79b7c',.94);
    for(var i=0;i<9;i++){
      var x=Math.sin(i*17)*L*.37,r=.018+.011*(i%3);
      k.sph(g,x,.092,.068*Math.cos(i*6),r,.48*r,.69*r,rock);
    }
    [[-.23,.34,.09,'#ff9539'],[.15,.23,.03,'#ffcc58'],[.31,.405,-.04,'#ff7663'],[-.06,.23,-.08,'#baf4ff']].forEach(function(q,i){
      var fish=k.group(g,q[0]*L,q[1],q[2]),m=k.emissive(q[3],.32,.52);
      fish.rotation.y=i%2?PI:0;
      k.sph(fish,0,0,0,.072,.037,.023,m);
      k.cyl(fish,-.086,0,0,.007,.036,.062,m,false,3).rotation.z=-PI/2;
      k.sph(fish,.039,.01,(i%2?-1:1)*.019,.007,.007,.005,k.black);
    });
    k.pointLight(g,0,H-.06,0,'#9fd6e6',.16,.75,1.55);
  };
  // ---- bathroom
  items.bathtub=function(k,g,s){
    var l=s.L/2,d=s.Dd/2;
    k.cylB(g,0,0,0,.5,.48,.08,k.darkWood).scale.set(s.L-.34,1,s.Dd-.22);
    vessel(k,g,[
      [l-.17,d-.11,.065],[l-.14,d-.085,.074],[l-.11,d-.055,.11],
      [l-.018,d-.009,.48],[l,d,.548],[l-.006,d-.005,.57],
      [l-.024,d-.018,.58],[l-.063,d-.053,.58],[l-.083,d-.078,.558],
      [l-.095,d-.085,.49],[l-.17,d-.123,.214],[l-.22,d-.165,.169],
      [.001,.001,.16]
    ],k.porcelain,.62,56);
    var water=k.material('#61c5c4',.16,{transparent:true,opacity:.78,depthWrite:false,side:k.T.DoubleSide});
    vessel(k,g,[[l-.104,d-.093,.462],[l-.135,d-.113,.459],[.001,.001,.457]],water,.62,56).castShadow=false;
    for(var i=0;i<18;i++){
      var rad=.027+(i%4)*.015;
      k.sph(g,-l*.51+Math.sin(i*2.4)*l*.21,.458,Math.cos(i*1.7)*d*.47,rad,.62*rad,rad,k.white).castShadow=false;
    }
    piping(k,g,[[l-.047,.568,0],[l-.047,.72,0],[l-.082,.768,0],[l-.177,.768,0],[l-.214,.704,0]],.016,k.brass);
    [-1,1].forEach(function(v){k.cylB(g,l-.063,.57,v*.093,.025,.022,.052,k.brass);});
    var towel=k.mesh(k.drape(.32,.21,.005,.208,.031,.008),k.fabric('#d98473',true),g,-l*.32,.594,d-.13);
    towel.castShadow=false;
  };
  items.shower=function(k,g,s){var L=s.L,D=s.Dd;k.bx(g,0,0,0,L,.06,D,k.porcelain,.02);k.cylB(g,0,.06,0,.035,.035,.002,k.chrome);
    var gl=k.material('#dfeff0',.05,{transparent:true,opacity:.18,depthWrite:false,metalness:.1});k.bx(g,0,.06,D/2-.01,L,1.94,.012,gl).castShadow=false;k.bx(g,-L/2+.01,.06,0,.012,1.94,D,gl).castShadow=false;
    var fr=k.batch(g,k.chrome);fr.box(-L/2+.01,1.03,D/2-.01,.025,1.94,.025).box(0,2.0,D/2-.01,L,.025,.025).box(-L/2+.01,2.0,0,.025,.025,D);fr.done();
    k.cylB(g,L/2-.12,.6,-D/2+.04,.014,.014,1.45,k.chrome);var arm=k.cyl(g,L/2-.12,2.05,-D/2+.15,.012,.012,.22,k.chrome);arm.rotation.x=PI/2;k.cylB(g,L/2-.12,1.98,-D/2+.26,.1,.1,.02,k.chrome);k.cylB(g,L/2-.12,1.05,-D/2+.05,.04,.04,.08,k.chrome).rotation.x=PI/2;
    var fz=D/2-.008,trim=k.batch(g,k.brass);
    [-1,1].forEach(function(sd){
      trim.box(sd*(L/2-.014),1.038,fz,.022,1.946,.025);
      trim.box(0,1.038+sd*.963,fz,L,.021,.025);
      trim.box(-L*.305,1.04+sd*.119,fz+.041,.019,.022,.082);
    });
    trim.box(-L*.305,1.04,fz+.079,.019,.264,.024);
    trim.box(0,1.04,fz,.012,1.917,.016);
    trim.done();
    k.box(g,0,1.101,-D/2+.112,L*.68,.024,.147,k.chrome,.008);
    decanter(k,g,-.145,1.114,-D/2+.119,'#ae93b4',true);
    decanter(k,g,-.018,1.114,-D/2+.119,'#83afa3',true);
    var slats=k.batch(g,k.wood);
    for(var j=0;j<9;j++)slats.box(0,.073,-.031+j*.053,L*.77,.019,.045);
    slats.done();
  };
  items.bath_salts=function(k,g,s){k.cylB(g,0,0,0,.075,.075,.16,k.material('#eef6f4',.05,{transparent:true,opacity:.35}));k.cylB(g,0,.005,0,.068,.068,.1,k.mat('#e8b9c6',.9));k.cylB(g,0,.16,0,.08,.08,.03,k.lightWood);k.cylB(g,.1,0,.03,.015,.02,.06,k.mat('#f4f0e8',.5));};
  items.waterproof_speaker=function(k,g,s){k.cylB(g,0,0,0,.06,.06,.16,k.mat('#7fa6a1',.6));k.cylB(g,0,.03,0,.062,.062,.1,k.mat('#5c7f7a',.9));k.tor(g,0,.18,0,.03,.006,k.black).rotation.x=PI/2;};
  items.face_mask=function(k,g,s){var p=k.bx(g,-.05,0,0,.16,.008,.22,k.mat('#f2c9d2',.5),.004);p.rotation.y=.2;k.cylB(g,.1,0,.02,.045,.045,.06,k.mat('#ffffff',.3));k.cylB(g,.1,.06,.02,.047,.047,.02,k.mat('#c8abc2',.4));};
  items.bath_towel=function(k,g,s){var L=s.L,D=s.Dd,x=L/2-.05,bar=k.cyl(g,x,1.15,0,.012,.012,D-.04,k.chrome);bar.rotation.x=PI/2;[-1,1].forEach(function(z){k.bx(g,x+.03,1.13,z*(D/2-.03),.03,.04,.02,k.chrome);});
    [-1,1].forEach(function(sd){
      var foot=sd*(D/2-.03);
      k.cylB(g,x,0,foot,.011,.014,1.151,k.brass);
      k.box(g,x,.022,foot,.208,.044,.058,k.darkWood,.009);
    });
    var towel=k.group(g,x,1.19,0);
    var cloth=k.drape(.041,D-.162,.41,0,.027,0);
    k.mesh(cloth,linen(k,'bath','#d89578','#fff2d2'),towel,0,0,0);
  };
  // ---- kitchen
  items.fridge=function(k,g,s){
    var L=s.L,D=s.Dd,front=D/2;
    var paint=k.material('#78b39f',.29,{metalness:.13}),seal=k.mat('#396962',.5);
    k.bx(g,0,0,0,L-.10,.10,D-.09,seal,.024);
    k.bx(g,0,.065,-.043,L,1.845,D-.086,paint,.068);
    k.bx(g,0,.094,front-.09,L-.025,1.77,.026,seal,.012);
    [[.072,1.14,.83],[1.228,.68,1.41]].forEach(function(q){
      k.bx(g,0,q[0],front-.035,L-.006,q[1],.102,paint,.049);
      var x=L/2-.086;
      var handle=piping(k,g,[[x,q[2],front+.012],[x,q[2]+.035,front+.069],
        [x,q[2]+.204,front+.069],[x,q[2]+.24,front+.012]],.016,k.brass);
      handle.castShadow=false;
    });
    var note=k.canvasTexture(function(c,w,h){
      c.fillStyle='#ffefcc';c.fillRect(0,0,w,h);c.fillStyle='#518473';
      for(var i=0;i<4;i++){
        c.fillRect(25,38+i*24,i%2?62:85,4);c.fillRect(10,36+i*24,9,9);
      }
    },128,160);
    k.box(g,-L*.2,1.52,front+.02,.173,.215,.006,k.material('#fff',.78,{map:note})).rotation.z=-.13;
    [[-.14,1.61,'#e46652'],[.02,1.44,'#ffb242'],[-.06,.96,'#e9e1c9']].forEach(function(p){
      k.cyl(g,p[0],p[1],front+.036,.031,.031,.025,k.mat(p[2],.3)).rotation.x=PI/2;
    });
    k.box(g,0,1.79,front+.019,.15,.023,.009,k.brass,.004);
  };
  items.coffee_machine=function(k,g,s){var b=k.mat('#ebe4d6',.35);k.bx(g,0,0,-.06,.32,.38,.24,b,.03);k.bx(g,0,0,.06,.32,.04,.18,k.steel,.01);k.bx(g,0,.24,.07,.3,.14,.16,b,.02);k.cylB(g,0,.17,.1,.04,.035,.07,k.chrome);var h=k.box(g,0,.2,.2,.02,.02,.12,k.black,.006);k.cylB(g,0,.04,.1,.035,.03,.07,k.porcelain);k.cylB(g,.11,.32,.15,.02,.02,.02,k.brass).rotation.x=PI/2;k.cylB(g,-.11,.32,.15,.02,.02,.02,k.brass).rotation.x=PI/2;};
  items.pour_over=function(k,g,s){k.cylB(g,-.04,0,0,.065,.055,.15,k.material('#eef6f4',.05,{transparent:true,opacity:.4}));k.cylB(g,-.04,0,0,.055,.05,.07,k.mat('#5b3a2a',.4));k.cylB(g,-.04,.15,0,.08,.03,.09,k.mat('#f1ebe0',.25));
    var kt=k.group(g,.09,0,.0);k.cylB(kt,0,0,0,.06,.07,.13,k.steel);k.cylB(kt,0,.13,0,.03,.05,.03,k.steel);var sp=k.cyl(kt,-.07,.1,0,.006,.009,.14,k.steel);sp.rotation.z=.9;k.tor(kt,.07,.08,0,.04,.006,k.black,PI).rotation.z=-PI/2;};
  items.toaster=function(k,g,s){var b=k.mat('#b8d0c3',.35);k.bx(g,0,0,0,.3,.2,.17,b,.05);[-.04,.04].forEach(function(z){k.bx(g,0,.19,z,.22,.012,.025,k.black);k.bx(g,0,.17,z,.18,.07,.012,k.mat('#d9b27c',.8),.01);});k.bx(g,.16,.08,0,.02,.02,.04,k.chrome,.005);};
  items.recipe_book=function(k,g,s){var st=k.group(g,0,0,0);k.bx(st,0,0,.05,.32,.02,.1,k.wood,.004);var b=k.group(st,0,.12,-.0);b.rotation.x=-.35;[-1,1].forEach(function(sd){var p=k.box(b,sd*.08,0,0,.16,.22,.012,k.mat('#fbf6ea',.9),.003);p.rotation.y=sd*-.12;});k.box(b,0,0,-.012,.34,.24,.01,k.mat('#c8786a',.6),.003);};
  items.oven=function(k,g,s){var L=s.L,D=s.Dd,f=D/2+.006,top=0,b=-s.base;k.bx(g,0,b+.1,f,L-.04,.72,.012,k.steel,.006);k.bx(g,0,b+.22,f+.007,L-.2,.4,.004,k.material('#20262a',.1,{metalness:.3}));var hd=k.cyl(g,0,b+.72,f+.04,.012,.012,L-.2,k.chrome);hd.rotation.z=PI/2;
    k.bx(g,0,b+.76,f+.005,L-.04,.06,.008,k.black);for(var i=0;i<4;i++)k.cyl(g,-L*.3+i*L*.2,b+.79,f+.015,.015,.015,.015,k.chrome).rotation.x=PI/2;
    k.bx(g,0,top,0,L-.1,.008,D-.14,k.blackGloss,.004);[[-.17,-.14],[.17,-.14],[-.17,.14],[.17,.14]].forEach(function(q){k.tor(g,q[0]*L*1.4,top+.01,q[1]*D*1.2,.075,.004,k.mat('#6e6a69',.5)).rotation.x=PI/2;});};
  items.dishwasher=function(k,g,s){var L=s.L,D=s.Dd,f=D/2+.006,b=-s.base;k.bx(g,0,b+.1,f,L-.04,.74,.012,k.steel,.006);k.bx(g,0,b+.78,f+.002,L-.04,.05,.008,k.black);var hd=k.cyl(g,0,b+.72,f+.035,.01,.01,L-.24,k.chrome);hd.rotation.z=PI/2;k.bx(g,L*.3,b+.79,f+.007,.06,.012,.002,k.emissive('#8fd6a8',.4,1.2));};
  items.rice_cooker=function(k,g,s){k.cylB(g,0,0,0,.14,.13,.18,k.mat('#f4f0e8',.35));k.sph(g,0,.18,0,.13,.05,.13,k.mat('#f4f0e8',.35));k.bx(g,0,.2,0,.12,.03,.03,k.mat('#c8abc2',.5),.01);k.bx(g,0,.07,.13,.06,.04,.02,k.emissive('#e6b67f',.4,1),.006);};
  items.dining_table=function(k,g,s){diningTable(k,g,s.L,s.Dd,{});};
  items.tea_set=function(k,g,s){k.bx(g,0,0,0,.5,.015,.28,k.walnut,.006);var tp=k.mat('#f5f1e8',.2);k.sph(g,-.1,.08,0,.08,.07,.08,tp);k.cylB(g,-.1,.14,0,.03,.04,.02,tp);k.sph(g,-.1,.17,0,.012,.012,.012,k.brass);var sp=k.cyl(g,-.02,.08,0,.01,.016,.1,tp);sp.rotation.z=-.9;k.tor(g,-.2,.08,0,.04,.008,tp,PI*1.2).rotation.z=PI/2;
    [.08,.17].forEach(function(x){k.cylB(g,x,.015,.04,.03,.025,.05,tp);k.cylB(g,x,.015,.04,.045,.045,.004,tp);});};
  function diningTable(k,g,L,D,o){var H=.76,m=o.wood||k.wood;k.bx(g,0,H-.045,0,L,.045,D,m,.012);k.bx(g,0,H-.11,0,L-.12,.07,D-.12,m,.006);[[-1,-1],[1,-1],[-1,1],[1,1]].forEach(function(q){k.bx(g,q[0]*(L/2-.08),0,q[1]*(D/2-.08),.06,H-.05,.06,m,.01);});if(o.runner){var linen=k.mesh(k.drape(D-.04,.34,.19,0,.03,.002),k.fabric('#b96048',true),g,0,H+.007,0);
      linen.rotation.y=PI/2;}}
  // ---- dining room
  items.dining_room_table=function(k,g,s){
    var L=s.L,D=s.Dd,H=.76;diningTable(k,g,L,D,{runner:true,wood:k.walnut});
    [-1,1].forEach(function(side){
      [-1,1].forEach(function(end){placeSetting(k,g,side*L*.23,H,end*(D/2-.21),end);});
    });
    var vase=k.group(g,0,H+.01,0);
    vessel(k,vase,[[.057,.057,0],[.077,.077,.028],[.084,.084,.095],[.042,.042,.157],
      [.041,.041,.20],[.046,.046,.21],[.034,.034,.211],[.033,.033,.17]],k.mat('#387f79',.33),1,24);
    var flowers=['#db6957','#ffecbc','#e2a449','#f2a783','#fff1ce'];
    flowers.forEach(function(col,i){
      var a=i*2.4,x=Math.cos(a)*.093,z=Math.sin(a)*.093,h=.362+.031*(i%3);
      var stem=k.cyl(vase,x/2,(h+.16)/2,z/2,.004,.004,Math.hypot(x,z,h-.16),k.leafDark);
      stem.quaternion.setFromUnitVectors(new k.T.Vector3(0,1,0),new k.T.Vector3(x,h-.16,z).normalize());
      var leaf=k.sph(vase,x*.94,h-.084,z*.94,.023,.066,.011,k.leaf);
      leaf.rotation.set(Math.sin(a),0,-Math.cos(a));
      k.sph(vase,x,h,z,.053,.042,.053,k.mat(col,.76));
    });
  };
  items.sideboard=function(k,g,s){var L=s.L,D=s.Dd,H=.86;k.legs(g,L,D,.16,.07);k.bx(g,0,.16,0,L,H-.2,D,k.walnut,.02);k.bx(g,0,H-.04,0,L+.02,.04,D+.02,k.walnut,.01);for(var i=0;i<3;i++){var x=-L/2+L/6+i*L/3;k.bx(g,x,.2,D/2+.006,L/3-.03,H-.3,.012,k.cane,.004);k.sph(g,x,.2+(H-.3)/2,D/2+.025,.015,.015,.012,k.brass);}
    k.cylB(g,-L*.32,H,0,.07,.05,.3,k.mat('#c9d7cc',.2));for(var j=0;j<3;j++){var st=k.cylB(g,-L*.32+(j-1)*.02,H+.28,0,.003,.003,.22,k.leafDark);st.rotation.z=(j-1)*.3;}var fr=k.group(g,L*.25,H+.2,-D/2+.06);fr.rotation.x=-.12;frameArt(k,fr,.36,.42,art(3,['#f3ead9','#c8abc2','#a8b89d','#e3c27a']));k.bx(g,L*.02,H,0,.24,.06,.16,k.mat('#a9bcb3',.6),.006);k.bx(g,L*.02,H+.06,0,.22,.05,.15,k.mat('#e9d7d0',.6),.006);};
  // ---- gym
  items.treadmill=function(k,g,s){var L=s.L,D=s.Dd,dk=k.mat('#3a3d42',.5),gr=k.mat('#b8bec2',.4,.4);k.bx(g,0,0,-.05,L*.82,.16,D-.2,dk,.04);k.bx(g,0,.16,-.08,L*.58,.012,D-.5,k.mat('#232528',.9));[-1,1].forEach(function(sd){k.bx(g,sd*L*.35,.16,-.08,L*.1,.02,D-.5,gr,.006);});
    [-1,1].forEach(function(sd){var p=k.box(g,sd*L*.36,.72,D/2-.3,.06,1.2,.07,gr,.012);p.rotation.x=.146;var h=k.cyl(g,sd*L*.36,1.12,D/2-.5,.018,.018,.42,k.black);h.rotation.x=PI/2;});
    var controls=k.group(g,0,1.314,D/2-.212);controls.rotation.x=-.68;
    k.box(controls,0,0,0,L*.81,.105,.372,dk,.038);
    var screen=k.canvasTexture(function(c,w,h){
      c.fillStyle='#192d37';c.fillRect(0,0,w,h);
      c.fillStyle='#7ed3c1';c.font='bold 39px monospace';c.fillText('READY',18,54);
      for(var j=0;j<20;j++){
        var bar=12+Math.round(10*Math.sin(j*.6));
        c.fillStyle=j<13?'#76d4ab':'#ffbf77';c.fillRect(16+j*11,h-14-bar,8,bar);
      }
    },256,100);
    var display=k.material('#fff',.29,{map:screen,emissive:'#fff',emissiveMap:screen,emissiveIntensity:.53});
    k.box(controls,0,.056,.025,L*.437,.012,.185,display).rotation.y=PI;
    [-1,1].forEach(function(sd){
      k.cylB(controls,sd*L*.317,.051,.031,.064,.056,.011,k.black);
      k.box(controls,sd*.115,.059,-.12,.123,.019,.042,sd<0?k.leaf:k.mat('#cd6551',.44),.008);
      k.bx(g,sd*L*.352,.182,-.08,.018,.005,D-.55,k.mat('#66b5a2',.5));
    });
    var tread=k.batch(g,k.mat('#393c41',.96));
    for(var j=0;j<42;j++)tread.box(0,.173,-.08+(D-.54)*(j/41-.5),L*.568,.003,.006);
    tread.done();
  };
  items.dumbbells=function(k,g,s){var cols=['#c8786a','#7d9a74','#5f7e9b'];for(var i=0;i<3;i++)for(var j=0;j<2;j++){var x=-.18+i*.18,z=(j-.5)*.12,c=k.mat(cols[i],.5),h=k.cyl(g,x,.05,z,.012,.012,.15,k.chrome);h.rotation.z=PI/2;[-1,1].forEach(function(sd){var w=k.cyl(g,x+sd*.065,.05,z,.04-i*.005,.04-i*.005,.04,c,false,6);w.rotation.z=PI/2;});}};
  items.fitness_mirror=function(k,g,s){var L=s.L,D=s.Dd,w=L-.2,h=1.86;k.box(g,0,.06+h/2,-D/2+.04,w+.06,h+.06,.04,k.black,.01);k.mirror(k.box(g,0,.06+h/2,-D/2+.065,w,h,.006,k.material('#ffffff',.04,{metalness:1})));k.bx(g,0,0,-D/2+.06,w+.06,.06,.08,k.black,.01);};
  // ---- balcony
  items.balcony_chair=function(k,g,s){var w=k.walnut;[-1,1].forEach(function(sd){var rg=k.group(g,sd*.28,1.0,0);rg.rotation.y=PI/2;var r=k.tor(rg,0,0,0,1.0,.018,w,1.0);r.rotation.z=-PI/2-.5;k.bx(g,sd*.28,.04,-.25,.03,.42,.03,w,.006);k.bx(g,sd*.28,.04,.2,.03,.4,.03,w,.006);k.bx(g,sd*.29,.62,-.03,.05,.03,.56,w,.01);k.bx(g,sd*.29,.42,.22,.03,.22,.03,w,.006);});
    k.bx(g,0,.4,0,.6,.04,.52,w,.01);var back=k.group(g,0,.42,-.26);back.rotation.x=-.22;for(var i=0;i<5;i++)k.bx(back,-.24+i*.12,0,0,.07,.62,.025,w,.008);k.bx(back,0,.6,0,.62,.06,.03,w,.01);
    k.mesh(k.pillow(.52,.08,.46),k.fabric('#d9c9a6'),g,0,.46,.02);var bp=k.mesh(k.pillow(.48,.07,.42),k.fabric('#a8b89d'),g,0,.72,-.24);bp.rotation.x=1.35;};
  items.blanket=function(k,g,s){var m=k.material('#ffffff',.95,{map:k.tex.plaid,side:k.T.DoubleSide});k.mesh(k.drape(.46,.24,0,.3,.035,.01),m,g,0,.1,.0);};
  items.plants=function(k,g,s){planterBox(k,g,s.L,s.Dd,.355);};
  items.watering_can=function(k,g,s){var m=k.mat('#9db8b0',.4,.3);k.cylB(g,0,0,0,.1,.11,.2,m);var sp=k.cyl(g,.15,.14,0,.012,.02,.24,m);sp.rotation.z=-1.0;k.cylB(g,.25,.21,0,.03,.02,.03,m).rotation.z=-1.0;var h=k.tor(g,-.02,.2,0,.09,.012,m,PI);h.rotation.z=.2;};
  items.wind_chime=function(k,g,s){var top=s.ceiling-.08,piv=k.group(g,0,top-.25,0);k.swayers.push({obj:piv,kind:'chime'});g=piv;top=.25;k.cylB(g,0,top-.25,0,.004,.004,.33,k.black);k.cylB(g,0,top-.27,0,.08,.08,.02,k.lightWood);for(var i=0;i<6;i++){var a=i*PI/3,len=.18+i*.035;k.cylB(g,Math.cos(a)*.06,top-.3-len,Math.sin(a)*.06,.008,.008,len,k.brass);}k.cylB(g,0,top-.62,0,.003,.003,.14,k.black);k.bx(g,0,top-.72,0,.06,.09,.004,k.mat('#c8abc2',.6));};
  items.telescope=function(k,g,s){var m=k.mat('#f3f0ea',.35),dk=k.black;for(var i=0;i<3;i++){var a=i*PI*2/3,l=k.box(g,Math.sin(a)*.2,.48,Math.cos(a)*.2,.025,1.0,.025,k.darkWood,.006);l.rotation.set(Math.cos(a)*-.38,0,Math.sin(a)*.38);}k.sph(g,0,.98,0,.05,.05,.05,dk);
    var tube=k.group(g,0,1.08,0);tube.rotation.x=-.6;k.cyl(tube,0,0,.08,.07,.07,.9,m).rotation.x=PI/2;k.cyl(tube,0,0,.55,.08,.08,.06,dk).rotation.x=PI/2;k.cyl(tube,0,.09,-.1,.015,.015,.22,dk).rotation.x=PI/2;k.cyl(tube,0,0,-.4,.025,.02,.1,dk).rotation.x=PI/2;};
  items.washing_machine=function(k,g,s){var L=s.L,D=s.Dd,H=.86,b=k.mat('#f5f3ee',.35);k.bx(g,0,0,0,L,H,D,b,.03);k.bx(g,0,H-.13,D/2+.004,L-.04,.11,.008,k.mat('#e7e4dc',.4));k.cyl(g,L*.25,H-.075,D/2+.012,.03,.03,.015,k.chrome).rotation.x=PI/2;k.bx(g,-L*.2,H-.09,D/2+.01,.18,.05,.004,k.emissive('#a7d3d6',.3,1));
    var door=k.tor(g,0,.4,D/2+.02,.2,.035,k.chrome);k.cyl(g,0,.4,D/2+.018,.19,.19,.02,k.material('#9fb7c4',.05,{transparent:true,opacity:.55})).rotation.x=PI/2;k.cyl(g,0,.4,D/2-.01,.16,.16,.01,k.mat('#c8abc2',.9)).rotation.x=PI/2;};
  items.iron=function(k,g,s){var b=k.group(g,0,0,0);b.rotation.y=.3;k.bx(b,0,0,0,.12,.03,.24,k.chrome,.01);k.bx(b,0,.03,-.01,.1,.06,.2,k.mat('#9ec2cf',.35),.03);var h=k.tor(b,0,.1,-.02,.07,.014,k.mat('#9ec2cf',.35),PI);h.rotation.y=PI/2;k.bx(g,-.08,0,.0,.32,.004,.3,k.material('#ffffff',.95,{map:k.tex.plaid}),.002);};
  // ---- entry
  items.shoe_cabinet=function(k,g,s){var L=s.L,D=s.Dd,H=.88;k.legs(g,L,D,.12,.06);k.bx(g,0,.12,0,L,H-.16,D,k.wood,.02);k.bx(g,0,H-.04,0,L+.02,.04,D+.02,k.cream,.01);var n=3;for(var i=0;i<n;i++){var x=-L/2+L/(2*n)+i*L/n,sl=k.batch(g,k.lightWood);sl.box(x,.16+(H-.24)/2,D/2+.008,L/n-.03,H-.24,.012,.004);for(var r=0;r<7;r++)sl.box(x,.2+r*.085,D/2+.018,L/n-.06,.02,.01,.002);sl.done();k.sph(g,x+L/(2*n)-.07,.5,D/2+.03,.015,.015,.012,k.brass);}
    };
  items.umbrella=function(k,g,s){k.cylB(g,0,0,0,.12,.11,.45,k.mat('#c9d7cc',.3));k.cylB(g,0,.44,0,.122,.122,.02,k.mat('#b3c4b8',.3));[['#c8abc2',-.03,.2],['#7d9a74',.04,-.15]].forEach(function(u){var gr=k.group(g,u[1],.06,u[1]);gr.rotation.set(u[2]*.4,0,u[2]*.5);k.cylB(gr,0,0,0,.025,.06,.7,k.mat(u[0],.6));k.cylB(gr,0,.7,0,.008,.008,.12,k.darkWood);k.tor(gr,.03,.82,0,.03,.008,k.darkWood,PI).rotation.z=0;});};
  items.key_tray=function(k,g,s){k.cylB(g,0,0,0,.14,.13,.025,k.wood).scale.set(1.2,1,.85);k.tor(g,-.03,.03,0,.025,.005,k.brass).rotation.x=PI/2;k.bx(g,.02,.025,.0,.06,.006,.015,k.brass,.002);k.tor(g,.05,.03,.04,.02,.004,k.chrome).rotation.x=PI/2;k.bx(g,.08,.026,.04,.05,.006,.012,k.chrome,.002);k.bx(g,-.08,.025,.03,.04,.012,.03,k.mat('#c8786a',.5),.004);};
  items.vacuum=function(k,g,s){var m=k.mat('#ebe7df',.35),acc=k.mat('#9db8b0',.4);k.bx(g,0,0,0,.36,.04,.3,m,.015);k.bx(g,0,.04,-.11,.3,.6,.06,m,.02);k.bx(g,0,.04,.04,.28,.04,.1,k.mat('#4a4c50',.6),.02);k.cylB(g,0,.06,0,.014,.014,.95,k.chrome);k.cylB(g,0,.4,.04,.06,.06,.22,acc);k.bx(g,0,1.0,0,.04,.12,.06,k.black,.01);k.bx(g,0,.6,-.08,.06,.012,.004,k.emissive('#8fd6a8',.4,1));};
  items.sewing_kit=function(k,g,s){k.bx(g,0,0,0,.3,.1,.2,k.basket,.02);k.bx(g,0,.1,-.05,.3,.012,.12,k.mat('#c8abc2',.6),.004).rotation.x=-.5;['#c8786a','#7fb3e6','#e3c27a','#7d9a74'].forEach(function(c,i){k.cylB(g,-.1+i*.065,.1,.03,.018,.018,.05,k.mat(c,.6));});k.sph(g,.2,.03,.05,.04,.03,.04,k.mat('#d97b7b',.8));};
  items.delivery_box=function(k,g,s){var L=s.L*.86,D=s.Dd*.86,H=.46,c=k.mat('#c9a97c',.9);k.bx(g,0,0,0,L,H,D,c,.01);k.bx(g,0,H,0,.07,.003,D+.01,k.mat('#e8dcc0',.4));k.bx(g,0,H*.5,D/2+.002,.07,H,.003,k.mat('#e8dcc0',.4));k.bx(g,L*.22,H+.001,-.08,.18,.002,.12,k.mat('#fbf8f0',.9));k.bx(g,L*.6,0,.0,.3,.22,.24,c,.01);};
  // ---- dressing room
  items.dressing_mirror=function(k,g,s){var L=s.L,D=s.Dd,w=Math.min(1.0,L-.2),h=1.8,z=-D/2+.05,sh=k.T;var fr=k.group(g,0,.08+h/2,z);fr.rotation.x=-.08;k.box(fr,0,0,0,w+.08,h+.08,.05,k.brass,.02);k.mirror(k.box(fr,0,0,.028,w,h,.006,k.material('#ffffff',.04,{metalness:1})));k.bx(g,0,0,z+.05,w+.1,.08,.12,k.brass,.01);};
  items.accessory_cabinet=function(k,g,s){var L=s.L,D=s.Dd,H=1.06;k.legs(g,L,D,.1,.06);k.bx(g,0,.1,0,L,H-.24,D,k.lightWood,.02);for(var r=0;r<4;r++)for(var c=0;c<3;c++){var x=-L/3+c*L/3,y=.14+r*.17;k.bx(g,x,y,D/2+.006,L/3-.03,.15,.012,k.lightWood,.005);k.bx(g,x,y+.075,D/2+.02,.08,.014,.012,k.brass,.004);}
    k.bx(g,0,H-.14,0,L,.02,D,k.lightWood,.004);k.bx(g,0,H-.12,0,L-.04,.02,D-.04,k.fabric('#8a6f7c'));var gl=k.bx(g,0,H-.1,0,L,.1,D,k.glass);gl.castShadow=false;var fr=k.batch(g,k.brass);fr.box(0,H,D/2,L,.012,.012).box(0,H,-D/2,L,.012,.012).box(L/2,H,0,.012,.012,D).box(-L/2,H,0,.012,.012,D);fr.done();
    [['#f2e3c2',-.5],['#c9d7e6',-.2],['#e8b9c6',.15],['#f5e8cd',.45]].forEach(function(j,i){k.tor(g,j[1]*L*.8,H-.09,(i%2-.5)*.15,.035,.008,k.material(j[0],.2,{metalness:.6})).rotation.x=PI/2;k.sph(g,j[1]*L*.8+.07,H-.09,(i%2-.5)*.15+.05,.015,.015,.015,k.mat(j[0],.1));});};
  // ---- study
  items.bookshelf=function(k,g,s){var L=s.L,D=s.Dd,H=2.16,m=k.wood;[-1,1].forEach(function(sd){k.bx(g,sd*(L/2-.02),0,0,.04,H,D,m,.008);});k.bx(g,0,0,-D/2+.01,L,H,.02,k.lightWood);var shelves=6;for(var i=0;i<=shelves;i++)k.bx(g,0,i*(H-.04)/shelves,0,L-.04,.03,D,m,.006);
    var cols=['#ad5443','#437074','#d09345','#73927a','#995e64','#e3c8a8','#384859','#b39386'];
    var bats=cols.map(function(c){return k.batch(g,k.mat(c,.74));});
    var labels=k.batch(g,k.cream),back=k.batch(g,k.walnut);
    for(var sh=0;sh<shelves;sh++){
      var x=-L/2+.05,y=sh*(H-.04)/shelves+.03,n=0,dir=sh%2?-1:1;
      var stack=sh===1||sh===4,limit=L/2-(stack?.44:.05);
      back.box(0,y+.15,-D*.31,L-.06,.30,.016);
      while(x<limit-.05){
        var bw=.036+((sh*7+n*13)%6)*.007,bh=.19+((sh*3+n*7)%9)*.014;
        if(x+bw>limit)break;
        var cx=(x+bw/2)*dir,depth=.19+(n%4)*.018,z=.16+depth*.5;
        bats[(sh*3+n)%cols.length].box(cx,y+bh/2,.16,bw,bh,depth);
        if(n%4!==0)labels.box(cx,y+bh*.77,z+.001,bw*.67,.013,.003);
        if(n%3===0)labels.box(cx,y+.035,z+.001,bw*.8,.007,.003);
        x+=bw+.006;n++;
      }
      if(stack){
        for(var j=0;j<4;j++){
          bats[(j+sh)%8].box(dir*(L/2-.24+j*.006),y+.024+j*.049,.15,.31-j*.02,.044,.224);
        }
      }
    }
    bats.forEach(function(b){b.done();});labels.done();back.done();
    k.bx(g,0,H-.008,0,L+.047,.043,D+.026,k.walnut,.013);
    plant(k,k.group(g,-L*.29,H+.035,.02),0,0,.38,{pot:k.porcelain,leaves:6});
  };
  items.desk=function(k,g,s){var L=s.L,D=s.Dd,H=.74;k.bx(g,0,H-.035,0,L,.035,D,k.wood,.012);[-1,1].forEach(function(sd){var fr=k.batch(g,k.walnut);fr.box(sd*(L/2-.06),(H-.04)/2,-D/2+.08,.05,H-.04,.05).box(sd*(L/2-.06),(H-.04)/2,D/2-.08,.05,H-.04,.05).box(sd*(L/2-.06),.06,0,.05,.05,D-.16);fr.done();});
    k.bx(g,L*.3,H-.3,.0,.5,.25,D-.2,k.wood,.012);
    [-.239,-.129].forEach(function(y){
      k.box(g,L*.3,H+y,D/2-.09,.456,.097,.028,k.paint,.008);
      k.box(g,L*.3,H+y,D/2-.068,.123,.015,.022,k.brass,.005);
    });
    k.bx(g,0,H-.1,-D/2+.07,L-.2,.06,.02,k.walnut);
    var cup=k.group(g,-.8,H,-.173);
    vessel(k,cup,[[.05,.05,0],[.055,.055,.136],[.048,.048,.136],[.044,.044,.022]],k.cane,1,18);
    for(var i=-2;i<=2;i++){
      var pencil=k.group(cup,0,.018,i*.012);pencil.rotation.z=i*.136;
      k.cylB(pencil,0,0,0,.005,.005,.206,i%2?k.walnut:k.leafDark);
      k.cylB(pencil,0,.206,0,.001,.005,.019,k.wood);
    }
  };
  items.monitor=function(k,g,s){var dark=k.mat('#2b2a2e',.4);k.bx(g,0,0,0,.24,.012,.16,dark,.005);k.bx(g,0,.012,-.03,.04,.24,.03,dark,.008);k.box(g,0,.42,0,.72,.42,.025,k.blackGloss,.01);
    var t=k.canvasTexture(function(c,w,h){c.fillStyle='#1e2430';c.fillRect(0,0,w,h);var cols=['#7fb3e6','#e3c27a','#c8abc2','#8fd6a8','#e9e1d1'];for(var i=0;i<18;i++){c.fillStyle=cols[i%5];c.fillRect(14+(i%4)*10,10+i*7,40+((i*37)%120),3);}c.fillStyle='#2c3444';c.fillRect(w*.68,0,w*.32,h);},256,160);
    k.box(g,0,.42,.0135,.68,.38,.002,k.material('#ffffff',.2,{map:t,emissive:'#ffffff',emissiveMap:t,emissiveIntensity:.25,lit:[.25,.9]})).castShadow=false;};
  items.keyboard=function(k,g,s){
    var ivory=k.batch(g,k.cream),accent=k.batch(g,k.mat('#6d958a',.58));
    k.bx(g,0,0,0,.45,.014,.146,k.mat('#635952',.6),.006);
    for(var row=0;row<5;row++){
      for(var col=0;col<15;){
        var span=row===4&&col===3?6:row===3&&col===13?2:1;
        var cap=span>1||col===0||col===14?accent:ivory;
        cap.box((col+span*.5-7.5)*.029,.018,(row-2)*.027,.029*span-.003,.012,.024);
        col+=span;
      }
    }
    ivory.done();accent.done();
    k.sph(g,.32,.007,0,.035,.023,.056,k.cream);
    k.box(g,.32,.028,-.017,.006,.008,.018,k.black,.002);
  };
  items.notebook=function(k,g,s){
    var paper=k.canvasTexture(function(c,w,h){
      c.fillStyle='#fff9ea';c.fillRect(0,0,w,h);c.fillStyle='#9dbabd';
      for(var y=34;y<h;y+=17)c.fillRect(0,y,w,1);
      c.fillStyle='#637779';
      for(var i=0;i<10;i++)c.fillRect(21,46+i*17,45+(i*73)%149,3);
      c.fillStyle='#e59871';c.fillRect(18,13,93,12);
    },240,320);
    k.bx(g,0,0,0,.42,.006,.29,k.mat('#7d9a74',.7),.003);
    [-1,1].forEach(function(sd){
      var page=k.box(g,sd*.1,.014,0,.198,.014,.27,k.cream,.003);
      page.rotation.z=sd*-.03;
      var note=k.mesh(k.keep(new k.T.PlaneGeometry(.194,.265)),k.material('#fff',.95,{map:paper}),page,0,.0075,0);
      note.rotation.x=-PI/2;
    });
    var pen=k.cyl(g,.12,.032,.02,.006,.006,.15,k.mat('#5f7e9b',.4));pen.rotation.set(PI/2,0,.6);
  };
  items.camera=function(k,g,s){k.bx(g,0,0,0,.16,.1,.07,k.mat('#2f2f33',.5),.015);k.bx(g,0,.03,0,.165,.05,.072,k.mat('#c8b28c',.8),.006);k.cyl(g,.0,.05,.06,.035,.035,.06,k.black).rotation.x=PI/2;k.cyl(g,0,.05,.092,.026,.026,.004,k.material('#7f9fb9',.05,{metalness:.5})).rotation.x=PI/2;k.cylB(g,-.05,.1,0,.012,.012,.012,k.chrome);};
  items.headphones=function(k,g,s){var m=k.mat('#e9e1d1',.45);k.bx(g,0,0,0,.12,.012,.12,k.walnut,.004);k.cylB(g,0,0,0,.01,.01,.22,k.walnut);var band=k.tor(g,0,.2,0,.09,.014,m,PI);band.rotation.y=PI/2;[-1,1].forEach(function(sd){k.cyl(g,0,.2,sd*.09,.045,.045,.035,m).rotation.x=PI/2;});};
  // ---- art studio
  items.art_easel=function(k,g,s){
    var frame=k.group(g,0,0,.19);
    frame.rotation.x=-.105;
    var w=k.wood,clamps=k.batch(frame,k.brass);
    [-1,1].forEach(function(sd){
      var leg=k.box(frame,sd*.273,.824,0,.051,1.66,.048,w,.008);
      leg.rotation.z=sd*.12;
      clamps.box(sd*.286,.686,.039,.06,.066,.03);
      k.cyl(frame,sd*.286,.686,.06,.012,.012,.018,k.black).rotation.x=PI/2;
      rod(k,g,[sd*.3,.48,.14],[0,.48,-.32],.005,k.brass);
    });
    rod(k,g,[0,0,-.49],[0,1.54,.018],.026,k.walnut);
    k.bx(frame,0,.6,0,.054,1.088,.052,w,.008);
    k.bx(frame,0,1.508,0,.42,.056,.052,w,.008);
    k.bx(frame,0,.644,0,.72,.054,.052,k.walnut,.007);
    k.bx(frame,0,.738,.07,.896,.043,.162,w,.008);
    k.bx(frame,0,.78,.145,.897,.036,.018,k.walnut,.005);
    k.box(frame,0,1.102,.051,.84,.64,.046,k.white,.006);
    k.bx(frame,0,1.414,.058,.177,.043,.117,w,.006);
    clamps.box(0,1.393,.092,.13,.044,.021);clamps.done();
    k.cyl(frame,0,1.441,.128,.018,.018,.03,k.brass).rotation.x=PI/2;
    var paint=k.canvasTexture(art(7,['#ffeacc','#cc8876','#e89c46','#94b3a1']),512,400);
    k.mesh(k.keep(new k.T.PlaneGeometry(.805,.607)),k.material('#ffffff',.94,{map:paint}),frame,0,1.102,.075,false);
    rod(k,frame,[-.32,.79,.10],[-.06,.79,.113],.008,k.walnut);
    rod(k,frame,[-.06,.79,.113],[-.021,.79,.115],.01,k.chrome);
    rod(k,frame,[-.021,.79,.115],[.014,.79,.117],.009,k.leafDark);
  };
  items.paint_cart=function(k,g,s){var m=k.mat('#9db8b0',.4,.2);[-1,1].forEach(function(x){[-1,1].forEach(function(z){k.cylB(g,x*.3,.04,z*.26,.012,.012,.86,m);k.sph(g,x*.3,.03,z*.26,.03,.03,.03,k.black);});});for(var i=0;i<3;i++){var y=.12+i*.33;k.bx(g,0,y,0,.62,.012,.54,m,.006);var e=k.batch(g,m);e.box(0,y+.04,.27,.62,.07,.012).box(0,y+.04,-.27,.62,.07,.012).box(.31,y+.04,0,.012,.07,.54).box(-.31,y+.04,0,.012,.07,.54);e.done();}
    var paints=['#cb6157','#4977a4','#e7b84b','#629570','#a86d8b','#fff6e2'];
    paints.forEach(function(c,i){
      var jar=k.group(g,-.237+(i%3)*.127,.793,-.141+Math.floor(i/3)*.145);
      k.cylB(jar,0,0,0,.049,.047,.093,k.mat(c,.45));
      k.cylB(jar,0,.024,0,.05,.05,.035,k.cream);
      k.cylB(jar,0,.091,0,.051,.051,.016,k.walnut);
      k.cylB(jar,0,.107,0,.035,.035,.002,k.mat(c,.45));
    });
    var cup=k.group(g,.195,.793,-.088);
    vessel(k,cup,[[.063,.063,0],[.072,.072,.15],[.064,.064,.15],[.059,.059,.018]],k.porcelain,1,20);
    for(var b=0;b<6;b++){
      var brush=k.group(cup,(b-2.5)*.007,.048,(b%2)*.04-.02);
      brush.rotation.z=(b-2.5)*.098;brush.rotation.x=.17*Math.sin(b*5);
      var h=.205+.023*(b%3);
      k.cylB(brush,0,0,0,.007,.005,h,k.wood);
      k.cylB(brush,0,h,0,.01,.008,.035,k.chrome);
      k.cylB(brush,0,h+.035,0,.002,.011,.048,k.mat(paints[b],.75));
    }
    var pad=k.batch(g,k.cream);
    for(var i=0;i<4;i++)pad.box(-.07+i*.007,.145+i*.026,0,.41,.024,.31);
    pad.done();
    k.bx(g,-.082,.462,0,.379,.09,.29,k.basket,.014);
    k.bx(g,-.082,.547,0,.39,.014,.3,k.walnut,.006);
    piping(k,g,[[-.292,.817,.25],[-.292,.97,.25],[0,.98,.25],[.292,.97,.25],[.292,.817,.25]],.012,m);
  };
  items.digital_tablet=function(k,g,s){var dark=k.mat('#2b2a2e',.4);var st=k.group(g,0,0,0);k.bx(st,0,0,.05,.5,.02,.3,dark,.01);var p=k.group(st,0,.14,0);p.rotation.x=-1.05;k.box(p,0,0,0,.62,.4,.025,k.blackGloss,.015);var t=k.canvasTexture(art(11,['#f3ead9','#c8abc2','#a8b89d','#e3c27a','#7fb3e6']),256,170);k.box(p,0,0,.0135,.56,.34,.002,k.material('#ffffff',.2,{map:t,emissive:'#ffffff',emissiveMap:t,emissiveIntensity:.2,lit:[.2,.8]})).castShadow=false;var pen=k.cyl(g,.32,.02,.1,.006,.006,.16,k.black);pen.rotation.set(PI/2,0,.4);};
  // ---- cinema
  items.cinema_screen=function(k,g,s){var L=s.L,D=s.Dd,w=L-.06,h=Math.min(1.85,w*.5),y=.6+h/2;k.box(g,0,y,-D/2+.04,w+.12,h+.12,.06,k.black,.01);var t=k.canvasTexture(function(c,W,Hh){
      var gr=c.createLinearGradient(0,0,0,Hh);
      gr.addColorStop(0,'#1a234d');gr.addColorStop(.42,'#a46789');gr.addColorStop(.6,'#ffb073');gr.addColorStop(1,'#1b284d');
      c.fillStyle=gr;c.fillRect(0,0,W,Hh);
      c.fillStyle='#fff4d8';
      for(var j=0;j<58;j++)c.fillRect((j*197)%W,(j*j*71)%148,2,2);
      c.beginPath();c.arc(489,192,51,0,2*PI);c.fill();
      ['#845272','#563d62','#302c53'].forEach(function(color,i){
        c.fillStyle=color;c.beginPath();c.moveTo(0,244);
        for(var x=0;x<=768;x+=4)c.lineTo(x,148+i*28+Math.sin(x*.019+i*2)*19+Math.sin(x*.065+i)*7+57*Math.sin(x*PI/768));
        c.lineTo(W,246);c.lineTo(0,246);c.fill();
      });
      for(var i=0;i<115;i++){
        c.fillStyle=i%3?'#fee4ad9e':'#faa7777d';
        c.fillRect(487+Math.sin(i*5)*(.68*i+18),247+i*1.16,5+i%19,1.5);
      }
      c.fillStyle='#20203d';
      for(var j=0;j<70;j++){
        var x=j*11,y=283+Math.cos(j*.12)*25+Math.sin(j*.33)*19;
        c.fillRect(x,y,12,140);
        c.beginPath();c.moveTo(x-10,y+5);c.lineTo(x+5,y-25-j%7*6);c.lineTo(x+19,y+5);c.fill();
      }
    },768,384);
    k.box(g,0,y,-D/2+.075,w,h,.004,k.material('#ffffff',.6,{map:t,emissive:'#ffffff',emissiveMap:t,emissiveIntensity:.65,lit:[.65,.85]})).castShadow=false;
    k.pointLight(g,0,y,.6,'#f0b98f',.5,1.4,5);
    var copper=k.material('#deb77b',.32,{metalness:.46});
    var glow=k.emissive('#f8ac76',.49,1.43);
    k.box(g,0,.529,.035,w+.09,.016,.021,glow);
    [-1,1].forEach(function(sd){
      var tower=k.group(g,sd*(w/2+.257),0,-D/2+.201);
      k.bx(tower,0,.035,0,.294,1.185,.306,k.mat('#302c38',.61),.014);
      k.bx(tower,0,0,0,.337,.052,.356,k.blackGloss,.008);
      [.276,.644,.989].forEach(function(y,i){
        var r=i===2?.066:.104;
        k.tor(tower,0,y,.158,r,.009,copper);
        k.cyl(tower,0,y,.161,r*.95,r*.95,.022,k.blackGloss,false,24).rotation.x=PI/2;
        k.sph(tower,0,y,.176,r*.38,r*.38,.018,k.mat('#686172',.42));
      });
      k.box(tower,0,1.136,.156,.078,.013,.008,glow);
    });
    var soundbar=k.group(g,0,.223,.143);
    k.box(soundbar,0,0,0,w*.548,.313,.316,k.walnut,.018);
    k.box(soundbar,0,0,.16,w*.526,.221,.018,k.black,.007);
    k.box(soundbar,0,0,.172,.313,.024,.01,glow);
    [-1,1].forEach(function(sd){
      k.box(soundbar,sd*w*.217,-.188,0,.081,.073,.226,k.brass);
    });
  };
  items.cinema_sofa=function(k,g,s){seatSofa(k,g,s.L,s.Dd,{color:'#6a5f86',cushion:'#776b93',seats:3,recliner:true,throws:['#c8abc2','#e3c27a'],back:.54,arm:.2});};
  items.popcorn_machine=function(k,g,s){var red=k.mat('#c65b55',.45);k.bx(g,0,0,0,.46,.1,.4,red,.02);var gl=k.material('#f2f6f2',.05,{transparent:true,opacity:.25,depthWrite:false});k.bx(g,0,.1,0,.44,.42,.38,gl).castShadow=false;var fr=k.batch(g,red);[[-1,-1],[1,-1],[-1,1],[1,1]].forEach(function(q){fr.box(q[0]*.215,.31,q[1]*.185,.02,.42,.02);});fr.done();
    k.bx(g,0,.1,0,.42,.12,.36,k.mat('#f7e3a4',.9),.01);for(var i=0;i<14;i++)k.sph(g,-.17+(i%7)*.055,.24,-.1+Math.floor(i/7)*.15,.025,.022,.025,k.mat('#fbf1d0',.9));k.bx(g,0,.52,0,.48,.067,.42,red,.02);
    var cap=k.group(g,0,.586,0);
    vessel(k,cap,[[.244,.211,0],[.246,.213,.022],[.164,.141,.085],[.002,.002,.096]],red,.28,32);
    k.box(g,0,.549,.211,.426,.035,.009,k.cream);
    var bulbs=k.batch(g,k.emissive('#ffe29c',.54,1.6));
    for(var j=0;j<8;j++)bulbs.box((j-3.5)*.048,.549,.22,.019,.019,.009);
    bulbs.done();
    k.sph(g,0,.42,0,.08,.05,.08,k.steel);k.pointLight(g,0,.45,0,'#ffd18a',0,.8,1.5);};
  // ---- terrace
  items.terrace_swing=function(k,g,s){
    var span=s.L/2-.124,halfDepth=s.Dd/2-.09;
    var beam=k.walnut,rope=k.mat('#b89561',.87);
    [-1,1].forEach(function(sd){
      var x=sd*span;
      [-1,1].forEach(function(end){
        rod(k,g,[x,.027,end*halfDepth],[x,1.81,0],.038,beam);
        k.cylB(g,x,0,end*halfDepth,.052,.056,.064,k.brass);
        rod(k,g,[x*.854,1.765,0],[x*.854,.46,end*.242],.009,rope);
      });
      rod(k,g,[x,.43,-halfDepth*.77],[x,.43,halfDepth*.77],.02,beam);
      k.tor(g,x*.854,1.79,0,.055,.009,k.brass);
    });
    rod(k,g,[-span-.09,1.81,0],[span+.09,1.81,0],.047,beam);
    var seat=k.group(g,0,.394,0),slats=k.batch(seat,k.wood),w=span*1.79;
    for(var i=0;i<6;i++)slats.box(0,.035,(i-2.5)*.093,w,.05,.086);
    for(var i=0;i<13;i++)slats.box(w*(i-6)/13,.331,-.257,w/13-.014,.57,.042);
    slats.box(0,.608,-.249,w+.016,.065,.067);
    [-1,1].forEach(function(sd){
      slats.box(sd*w*.473,.185,.199,.048,.275,.052);
      slats.box(sd*w*.473,.31,0,.066,.045,.53);
    });
    slats.done();
    var pad=k.mesh(k.pillow(w-.14,.118,.489),k.fabric('#e0b268'),seat,0,.104,.023);
    cushionEdge(k,pad,k.cream);
    [-1,1].forEach(function(sd){
      var p=k.mesh(k.pillow(w*.41,.156,.405),k.fabric('#97af95'),seat,sd*w*.21,.359,-.134);
      p.rotation.x=1.355;cushionEdge(k,p,k.cream);
    });
    var canopy=k.group(g,0,1.91,0);
    var awning=k.canvasTexture(function(c,W,H){
      c.fillStyle='#f7ebcd';c.fillRect(0,0,W,H);c.fillStyle='#77998b';
      for(var j=0;j<9;j++)c.fillRect(j*W/9,0,W/18,H);
    },512,128);
    var roof=k.drape(span*2+.12,.8,.018,.088,.041,.044);
    k.mesh(roof,k.material('#fff',.88,{map:awning,side:k.T.DoubleSide}),canopy,0,0,0);
    [-1,1].forEach(function(sd){
      rod(k,canopy,[sd*span,-.097,0],[sd*span,-.015,.386],.015,k.wood);
      rod(k,canopy,[sd*span,-.097,0],[sd*span,-.015,-.386],.015,k.wood);
    });
  };
  items.flower_bed=function(k,g,s){planterBox(k,g,s.L,s.Dd,.38);};
  items.bbq_grill=function(k,g,s){var blk=k.mat('#2f3134',.45);for(var i=0;i<3;i++){var a=i*PI*2/3,l=k.box(g,Math.sin(a)*.15,.3,Math.cos(a)*.15,.03,.62,.03,blk,.006);l.rotation.set(Math.cos(a)*.18,0,-Math.sin(a)*.18);}
    vessel(k,g,[[.081,.081,.46],[.204,.204,.488],[.274,.274,.567],[.3,.3,.67],
      [.292,.292,.697],[.273,.273,.67],[.191,.191,.51],[.001,.001,.488]],blk,1,32);
    k.tor(g,0,.68,0,.296,.012,k.chrome).rotation.x=PI/2;
    var grate=k.batch(g,k.steel);
    for(var j=-9;j<=9;j++)grate.box(j*.03,.686,0,.009,.009,2*Math.sqrt(.286*.286-j*j*.0009));
    grate.done();
    var lid=k.group(g,0,.693,-.286);lid.rotation.x=-1.23;
    var shell=k.group(lid,0,0,.286);
    vessel(k,shell,[[.299,.299,0],[.266,.266,.091],[.198,.198,.143],[.095,.095,.178],[.001,.001,.18]],
      k.material('#934331',.27,{side:k.T.DoubleSide,metalness:.28}),1,32);
    piping(k,shell,[[-.09,.175,0],[-.085,.241,0],[.085,.241,0],[.09,.175,0]],.016,blk);
    k.bx(g,.353,.6,0,.219,.023,.29,k.walnut,.006);
    rod(k,g,[.19,.45,0],[.404,.603,0],.012,k.steel);
  };
  // ---- stair hall
  items.stairs=function(k,g,s){
    // A flight going DOWN to 1F. Only the upper part of the stairwell is modelled; below that the
    // opening fades into the darker floor beneath, so the cut-away room does not grow a 3 m box.
    var T=k.T,L=s.L,D=s.Dd,n=16,rise=.18,run=D/n,depth=1.3,shown=Math.floor(depth/rise)-0;
    var grad=k._stairGrad||(k._stairGrad=k.canvasTexture(function(c,w,h){var gr=c.createLinearGradient(0,0,0,h);gr.addColorStop(0,'#e3d9c8');gr.addColorStop(.55,'#9d907f');gr.addColorStop(1,'#2f2a26');c.fillStyle=gr;c.fillRect(0,0,w,h);},4,64));
    var inner=k.material('#ffffff',.95,{map:grad}),outer=k.mat('#bba58d',.9);
    function plane(w,h,x,y,z,ry,m){var p=k.mesh(k.keep(new T.PlaneGeometry(w,h)),m,g,x,y,z,false);p.rotation.y=ry;return p;}
    var yc=-depth/2;
    plane(D,depth,-L/2,yc,0,PI/2,inner);plane(D,depth,L/2,yc,0,-PI/2,inner);plane(L,depth,0,yc,D/2,PI,inner);plane(L,depth,0,yc,-D/2,0,inner);
    plane(D+.02,depth-.2,-L/2-.03,yc-.1,0,-PI/2,outer);plane(D+.02,depth-.2,L/2+.03,yc-.1,0,PI/2,outer);plane(L+.06,depth-.2,0,yc-.1,D/2+.03,0,outer);plane(L+.06,depth-.2,0,yc-.1,-D/2-.03,PI,outer);
    var rb=k.batch(g,k.cream),tb=k.batch(g,k.wood);for(var i=0;i<shown;i++){var top=-(i+1)*rise,z0=-D/2+i*run,bot=Math.max(-depth,top-rise*1.4);rb.box(0,(top+bot)/2,z0+run/2,L,top-bot,run);tb.box(0,top+.015,z0+run/2-.01,L+.02,.03,run+.03,.004);}rb.done();tb.done();
    var capZ=-D/2+shown*run,cap=k.box(g,0,-depth+.01,(capZ+D/2)/2,L,.02,D/2-capZ,k.mat('#2f2a26',1));cap.castShadow=false;
    // trim round the opening + balustrade on the open side and the far end (the corridor-side entry stays open)
    var trim=k.batch(g,k.cream);trim.box(-L/2-.04,-.04,0,.08,.08,D+.16).box(0,-.04,D/2+.04,L+.16,.08,.08).box(L/2+.04,-.04,0,.08,.08,D+.16);trim.done();
    var rail=k.batch(g,k.darkWood);for(var z=-D/2+.05;z<=D/2+.01;z+=.12)rail.box(-L/2-.04,.45,z,.025,.86,.025);for(var x=-L/2+.08;x<L/2;x+=.12)rail.box(x,.45,D/2+.04,.025,.86,.025);rail.done();
    [-1,1].forEach(function(e){k.bx(g,-L/2-.04,0,e*(D/2+.02),.07,1.0,.07,k.walnut,.01);});k.bx(g,L/2+.02,0,D/2+.04,.07,1.0,.07,k.walnut,.01);
    [[-L/2-.04,-D/2-.02],[-L/2-.04,D/2+.02],[L/2+.02,D/2+.04]].forEach(function(q){
      k.box(g,q[0],.901,q[1],.088,.048,.088,k.brass,.006);
      k.box(g,q[0],1.018,q[1],.113,.044,.113,k.wood,.009);
      k.sph(g,q[0],1.083,q[1],.05,.05,.05,k.brass);
    });
    var hr=k.cyl(g,-L/2-.04,.95,0,.03,.03,D+.1,k.walnut);hr.rotation.x=PI/2;var he=k.cyl(g,0,.95,D/2+.04,.03,.03,L+.1,k.walnut);he.rotation.z=PI/2;
    // wall-side handrail following the flight down into the opening
    var fl=shown*run,drop=shown*rise,len=Math.hypot(fl,drop),ang=Math.atan2(drop,fl),wr=k.cyl(g,L/2-.05,.9-drop/2,-D/2+fl/2,.02,.02,len,k.walnut);wr.rotation.x=PI/2+ang;k.bx(g,L/2-.05,0,-D/2+.04,.05,.92,.05,k.walnut,.01);
    // small sign so the direction reads at a glance
    var sg=k.group(g,-L/2-.08,1.0,-D/2+.25);sg.rotation.y=-PI/2;var st=k.canvasTexture(function(c,w,h){c.fillStyle='#f6efe2';c.fillRect(0,0,w,h);c.fillStyle='#6b5a49';c.font='bold 40px sans-serif';c.textAlign='center';c.fillText('1F ↓',w/2,h*.68);},128,64);k.box(sg,0,.08,0,.24,.12,.015,k.material('#ffffff',.8,{map:st}),.004);
  };
  items.storage_bench=function(k,g,s){var L=s.L,D=s.Dd,H=.46;k.bx(g,0,0,0,L,H-.04,D,k.wood,.02);k.bx(g,0,H-.04,0,L+.02,.04,D+.02,k.walnut,.01);var n=4;
    for(var i=0;i<n;i++){
      var x=-L/2+L/(2*n)+i*L/n;
      k.box(g,x,.207,D/2+.002,L/n-.042,.349,.012,k.mat('#554633',.9));
      k.box(g,x,.196,D/2+.023,L/n-.072,.296,.055,k.basket,.014);
      k.box(g,x,.329,D/2+.052,L/n-.055,.027,.024,k.darkWood,.006);
      k.box(g,x,.223,D/2+.055,.118,.038,.012,k.walnut,.005);
      k.box(g,x,.226,D/2+.063,.077,.016,.006,k.cream);
    }
    k.mesh(k.pillow(L-.06,.08,D-.04),k.fabric('#a8b89d'),g,0,H+.03,0);[-1,1].forEach(function(sd){var p=k.mesh(k.pillow(.4,.12,.36),embroidered(k,sd<0?'#f5e8cd':'#c8abc2'),g,sd*(L/2-.3),H+.2,-D/2+.12);p.rotation.x=1.25;});};
  function placeholder(k,g,s){k.bx(g,0,0,0,Math.max(.2,Math.min(.5,(s.L||.3)*.8)),Math.max(.2,Math.min(.6,s.H||.3)),Math.max(.2,Math.min(.5,(s.Dd||.3)*.8)),k.sage,.035);}
