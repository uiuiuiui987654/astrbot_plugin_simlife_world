  // ------------------------------------------------------------------ decor (non-item props)
  function displayShelf(k,g,w){
    k.box(g,0,0,.125,w,.048,.244,k.walnut,.01);
    [-1,1].forEach(function(sd){
      var x=sd*w*.37;
      rod(k,g,[x,-.162,.01],[x,-.014,.197],.012,k.brass);
    });
  }
  var decor={
    // 1F garage: the house's own garage room; contents shared with the garage interior builder (cars, bays, workbench...)
    车库:function(k,c){var D3=root.Destination3DModels;if(D3&&D3.garageRoom){var garage=root.SimLifeGarage||{};D3.garageRoom(k,{W:c.W,D:c.D,H:c.H,doorZ:c.Z(98),doorSide:'right',mode:garage.mode||'',vehicles:garage.vehicles||[]});
      var wall=k.walls.back;
      if(!wall)return;
      var fittings=k.batch(wall,k.mat('#374850',.48)),strips=k.batch(wall,k.emissive('#fff1d5',.6,1.35));
      var amber=k.batch(wall,k.mat('#dcab4e',.54));
      for(var i=0;i<3;i++){
        var cx=c.W/2+(i-1)*2.6;
        fittings.box(cx,2.387,.088,1.92,.148,.156);
        strips.box(cx,2.361,.17,1.784,.056,.024);
        amber.box(cx,2.456,.169,1.942,.019,.012);
        var plate=k.canvasTexture(function(ctx,w,h){
          ctx.fillStyle='#34424a';ctx.fillRect(0,0,w,h);ctx.fillStyle='#ffd67b';
          ctx.font='bold 76px sans-serif';ctx.textAlign='center';ctx.fillText('A0'+(i+1),w/2,87);
        },256,128);
        k.box(wall,cx-(i===2?.476:0),2.104,.042,.596,.298,.039,k.material('#ffffff',.73,{map:plate}));
      }
      fittings.done();strips.done();amber.done();
      var channels=k.batch(k.prop(null,'garage_guides','停车引导线'),k.mat('#f8eac9',.72));
      [-1,1].forEach(function(sd){
        for(var j=0;j<10;j++)channels.box(c.W/2+sd*1.427,.012,1.37+j*.526,.042,.006,.308);
      });
      channels.done().castShadow=false;
    }},
    卧室:function(k,c){var ns=c.fixtures[0];if(ns){var g=wallProp(k,'back','clock','时钟',c.X(ns.x+ns.w/2),1.86);if(g)clock(k,g);}
      var wd=c.plan.wardrobe,vm=c.plan.vanity_mirror,az=c.Z(vm[1]+vm[3]/2),pic=wallProp(k,'right','moon_art','月亮挂画',c.wallU('right',c.W,az),2.03);if(pic)frameArt(k,pic,.42,.4,c.art('moon_art')||function(cx,w,h){cx.fillStyle='#f4ead9';cx.fillRect(0,0,w,h);cx.fillStyle='#beacc6';cx.beginPath();cx.arc(w*.54,h*.42,w*.27,0,PI*2);cx.fill();cx.fillStyle='#f4ead9';cx.beginPath();cx.arc(w*.68,h*.34,w*.25,0,PI*2);cx.fill();});
      var bed=c.plan.bed,sl=floorProp(k,'slippers','拖鞋',c.X(bed[0]+bed[2])+.22,c.Z(bed[1]+bed[3])-.55,.2),pink=k.mat('#e9c9cf',.9);[-.06,.06].forEach(function(x,i){var s1=k.bx(sl,x,.04,i*.05,.1,.04,.25,pink,.018);k.bx(sl,x,.05,i*.05+.05,.09,.03,.12,k.mat('#fbf3ee',1),.012);});
      },
    客厅:function(k,c){var g=wallProp(k,'back','wall_art','装饰画',c.X(238),1.75);if(g){frameArt(k,g,.7,.5,c.art('wall_art')||art(1,['#f3ead9','#a8b89d','#e3c27a','#94b3a1']));}
      var shelf=wallProp(k,'right','media_shelf','展示搁板',c.wallU('right',k.W,c.Z(142)),1.978);
      if(shelf){
        displayShelf(k,shelf,1.889);
        plant(k,k.group(shelf,.66,.024,.114),0,0,.584,{pot:k.cream});
        frameArt(k,k.group(shelf,-.145,.25,.07),.36,.45,art(19,['#fbecd7','#cf9b80','#efc378','#96b4a0']),{frame:k.wood});
        for(var i=0;i<5;i++)k.bx(shelf,-.766+.062*i,.024,.127,.054,.242+.04*(i%3),.154,k.mat(['#46655a','#d28a68','#cfb681','#5f7e92','#d9ceb6'][i],.72),.003);
      }
      var g2=wallProp(k,'left','gallery','照片墙',k.D*.55,1.7);if(g2){[[-.4,.1,.36,.46],[.05,.18,.4,.3],[.05,-.17,.4,.3],[.45,.0,.3,.4]].forEach(function(f,i){var s=k.group(g2,f[0],f[1],0);frameArt(k,s,f[2],f[3],(i===1&&c.art('gallery'))||art(i+2,['#f4ecdc','#c8abc2','#7d9a74','#e3c27a']),{frame:i%2?k.darkWood:k.brass});});}
      pendant(k,'ceiling_lamp','吊灯',c.X(144),c.Z(132),.75,{r:.3});},
    浴室:function(k,c){var m=floorProp(k,'bath_mat','浴室地垫',c.X(70),c.Z(104)+.2);k.bx(m,0,0,0,.8,.012,.5,k.fabric('#b4cec6'),.006);
      var sh=wallProp(k,'back','towel_hook','挂钩',c.X(150),1.6);if(sh){k.bx(sh,0,0,.02,.3,.05,.04,k.lightWood,.01);[-.08,.08].forEach(function(x){k.sph(sh,x,-.02,.06,.015,.015,.015,k.chrome);});}},
    厨房:function(k,c){pendant(k,'pendant_1','吊灯',c.X(50),c.Z(172),.8,{r:.16,color:'#d9e0c9'});pendant(k,'pendant_2','吊灯',k.W*.5,k.D*.5,.8,{r:.16,color:'#d9e0c9'});
      var shelf=wallProp(k,'left','spice_shelf','调料架',k.D*.5,1.45);if(shelf){k.bx(shelf,0,0,.1,.7,.03,.18,k.wood,.006);['#c8786a','#e3c27a','#7d9a74','#a86d8b','#e9e1d1'].forEach(function(cl,i){k.cylB(shelf,-.28+i*.14,.03,.1,.03,.03,.12,k.mat(cl,.3));});}
      },
    餐厅:function(k,c){var t=c.plan.dining_room_table;pendant(k,'chandelier','吊灯',c.X(t[0]+t[2]/2),c.Z(t[1]+t[3]/2),.9,{r:.32,color:'#e8d9b5',power:3.2});var niche=wallProp(k,'back','dining_shelf','餐具搁板',c.X(238),1.49);
      var prints=wallProp(k,'back','dining_prints','花草挂画',c.X(76),1.54);
      if(prints)[2,5].forEach(function(seed,j){
        frameArt(k,k.group(prints,j?.315:-.315,0,0),.529,.718,art(seed,['#f4e7d1','#e0a861','#c76750','#879f87']),{frame:k.walnut});
      });
      if(niche){
        displayShelf(k,niche,1.568);
        var vase=k.group(niche,.506,.024,.146);
        k.cylB(vase,0,0,0,.086,.103,.18,k.porcelain);
        flowers(k,vase,0,.168,0,.676,5);
        for(var j=0;j<3;j++){
          var x=-.578+.285*j;
          k.cyl(niche,x,.167,.1,.141,.141,.035,k.cream).rotation.x=PI/2;
          k.tor(niche,x,.167,.121,.119,.009,k.leafDark);
          k.cyl(niche,x,.167,.121,.08,.08,.006,k.cane).rotation.x=PI/2;
        }
      }
      var g=wallProp(k,'right','dining_art','装饰画',k.D*.45,1.6);if(g)frameArt(k,g,.8,.6,c.art('dining_art')||art(5,['#f1e7d3','#c8786a','#e3c27a','#7d9a74']));},
    健身室:function(k,c){var g=wallProp(k,'back','gym_clock','时钟',c.X(50),1.95);if(g)clock(k,g);var b=floorProp(k,'water_bottle','水壶',c.X(110),c.Z(170));k.cylB(b,0,0,0,.04,.04,.24,k.mat('#7fb3e6',.3));k.cylB(b,0,.24,0,.03,.03,.04,k.black);var bl=floorProp(k,'gym_ball','健身球',c.X(205),c.Z(200));
      k.cylB(bl,0,0,0,.165,.179,.03,k.fabric('#856c85'));k.sph(bl,0,.322,0,.32,.32,.32,k.mat('#c8abc2',.6));
      for(var i=-3;i<=3;i++){
        var y=i*.066;
        k.tor(bl,0,.322+y,0,Math.sqrt(.32*.32-y*y),.004,k.mat('#aa8da6',.65)).rotation.x=PI/2;
      }
      var mat=floorProp(k,'exercise_mat','训练垫',c.X(106),c.Z(203),0);
      k.bx(mat,0,.004,0,1.29,.018,.53,linen(k,'gym','#8f9d9d','#e4f0df'),.007);
      k.cyl(mat,.597,.079,0,.074,.074,.534,k.fabric('#a4b7b2')).rotation.x=PI/2;
    },
    阳台:function(k,c){var l=floorProp(k,'lantern','提灯',c.W-.3,c.D-.35);k.cylB(l,0,0,0,.08,.08,.02,k.brass);k.bx(l,0,.02,0,.14,.22,.14,k.glass);k.cylB(l,0,.05,0,.03,.03,.12,k.emissive('#ffe0a0',.3,2));k.cylB(l,0,.24,0,.09,.03,.05,k.brass);k.tor(l,0,.3,0,.03,.005,k.brass);plant(k,floorProp(k,'plant2','绿植',c.W-.3,c.D-.75),0,0,.8);k.pointLight(l,0,.16,0,'#ffd18a',0,1.2,2.5);},
    玄关:function(k,c){var mat=floorProp(k,'doormat','门垫',c.X(395),k.D-.5);k.bx(mat,0,0,0,1.3,.015,.75,k.material('#ffffff',.95,{map:k.tex.basket}),.006);
      var rn=floorProp(k,'runner','走廊地毯',c.X(213),k.D*.61);
      k.bx(rn,0,.003,0,5.4,.014,.96,linen(k,'hall','#c49d72','#fff1cf'),.005).castShadow=false;
      var hooks=wallProp(k,'back','coat_hooks','挂衣钩',c.X(38),1.62);
      if(hooks){
        k.bx(hooks,0,0,.02,1.0,.08,.045,k.wood,.008);
        ['#b48aa4','#7d8fa8','#d7b98d'].forEach(function(cl,i){
          var x=-.335+i*.334;
          k.sph(hooks,x,.031,.083,.022,.021,.049,k.brass);
          garment(k,k.group(hooks,x,0,.151),0,.014,.745+i*.064,cl,.24);
        });
      }
      var shelf=wallProp(k,'back','entry_shelf','置物搁板',c.X(121),1.49);
      if(shelf){
        displayShelf(k,shelf,1.48);
        plant(k,k.group(shelf,-.465,.026,.135),0,0,.54,{pot:k.porcelain});
        frameArt(k,k.group(shelf,.055,.242,.068),.337,.423,art(4,['#f9ecd3','#b67263','#ddaa54','#699594']));
        k.bx(shelf,.438,.024,.119,.315,.181,.182,k.basket,.011);
      }
      var mir=wallProp(k,'back','hall_mirror','穿衣镜',c.X(330),1.5);if(mir){k.box(mir,0,0,.02,.5,.8,.03,k.brass,.02);k.mirror(k.box(mir,0,0,.037,.44,.74,.004,k.material('#ffffff',.04,{metalness:1})));}
      [c.X(150),c.X(400),c.X(660)].forEach(function(x,i){pendant(k,'hall_light_'+i,'廊灯',x,k.D*.66,.5,{r:.14});});},
    衣帽间:function(k,c){var r=floorProp(k,'round_rug','圆地毯',c.X(100),c.Z(150));k.cylB(r,0,0,0,.7,.7,.012,k.fabric('#e9d7d0'));var o=floorProp(k,'ottoman','软凳',c.X(100),c.Z(150));k.cylB(o,0,0,0,.24,.24,.36,k.fabric('#c8abc2'));k.sph(o,0,.36,0,.23,.05,.23,k.fabric('#c8abc2'));pendant(k,'pendant','吊灯',c.X(100),c.Z(120),.7,{r:.2});},
    书房:function(k,c){var b=wallProp(k,'back','pinboard','软木板',c.X(222),1.55);if(b){k.box(b,0,0,.015,.6,.45,.03,k.mat('#c6a27a',1),.008);['#f7e2a4','#f2c9d2','#c9e1d6','#ffffff'].forEach(function(cl,i){var n=k.box(b,-.18+i*.12,(i%2)*.1-.03,.034,.1,.1,.002,k.mat(cl,.9));n.rotation.z=(i-1.5)*.1;});}
      var sh=wallProp(k,'right','wall_shelf','壁架',k.D*.35,1.6);if(sh){k.bx(sh,0,0,.12,.9,.03,.22,k.wood,.006);plant(k,k.group(sh,.21,.03,.11),0,0,.47,{pot:k.mat('#d07953',.62),leaves:7});
        ['#516b6c','#c47950','#dbc08a','#719882'].forEach(function(color,i){
          k.bx(sh,-.32+.057*i,.03,.12,.052,.19+.03*(i%3),.16,k.mat(color,.8),.003);
        });}
      },
    画室:function(k,c){[[c.X(60),1.65,.5,.6,13],[c.X(290),1.7,.6,.45,17]].forEach(function(p,i){var g=wallProp(k,'back','canvas_'+i,'画作',p[0],p[1]);if(g)frameArt(k,g,p[2],p[3],c.art('canvas_'+i)||art(p[4],['#f3ead9','#94b3a1','#e8857a','#e3c27a','#5f7e9b']),{frame:k.lightWood});});
      var tools=wallProp(k,'back','studio_samples','色样架',c.X(234),1.785);
      if(tools){
        k.box(tools,0,0,.08,1.198,.038,.146,k.wood,.005);
        for(var i=0;i<7;i++){
          var sample=k.group(tools,(i-3)*.154,.135,.072);
          sample.rotation.z=.047*Math.sin(i*4);
          k.box(sample,0,0,0,.136,.209,.022,k.cream);
          k.box(sample,0,.017,.012,.114,.137,.006,k.mat(['#c4745a','#e9ac55','#ead89f','#8ca979','#74a59d','#547596','#9c82a1'][i],.82));
        }
      }
      var g2=wallProp(k,'right','canvas_r','画作',k.D*.4,1.5);if(g2)frameArt(k,g2,.9,.7,c.art('canvas_r')||art(19,['#efe6d2','#c8abc2','#7fb3e6','#a8b89d']),{frame:k.lightWood});
      for(var i=0;i<3;i++){var cv=floorProp(k,'canvas_stack_'+i,'画布',k.W-.22-i*.05,c.D*.66,0);var t=k.box(cv,-.04,.38,0,.03,.7-i*.1,.55-i*.08,k.mat('#f8f4ea',.9),.004);t.rotation.z=-.12;var fr=k.box(cv,-.065,.38,0,.012,.7-i*.1,.55-i*.08,k.mat('#c9b08a',.8),.002);fr.rotation.z=-.12;}
      },
    影音室:function(k,c){['left','right'].forEach(function(side){var w=k.walls[side];if(!w)return;var g=k.prop(w,'acoustic_'+side,'吸音板');var O=((root.RoomModel||{}).openings||{})[k.room]||{},holes=(O[side==='right'?'E':'W']||[]).map(function(o){return side==='right'?[c.Z(o[0]),c.Z(o[1])]:[k.D-c.Z(o[1]),k.D-c.Z(o[0])];}),free=function(u,h){return !holes.some(function(r){return u+h>r[0]-.08&&u-h<r[1]+.08;});};for(var i=0;i<4;i++)for(var j=0;j<2;j++){var pu=.5+i*((k.D-1)/3.2);if(free(pu,.3))k.bx(g,pu,.9+j*.75,.03,.6,.62,.05,k.fabric(j?'#5b5270':'#6a5f86'),.02);}var sc=k.prop(w,'sconce_'+side,'壁灯');[k.D*.3,k.D*.7].filter(function(u){return free(u,.1);}).forEach(function(u){k.box(sc,u,2.1,.06,.16,.08,.1,k.emissive('#ffcf8d',.4,1.6),.03);k.pointLight(sc,u,2.0,.25,'#ffcf8d',.2,1.1,2.5);});});
      },
    露台:function(k,c){var g=k.prop(null,'string_lights','串灯');var bulbs=k.emissive('#fff0c0',.25,2.2);for(var i=0;i<12;i++){var x=.2+i*(k.W-.4)/11,y=2.2-Math.sin(i/11*PI)*.25;k.sph(g,x,y,k.D-.12,.03,.04,.03,bulbs).castShadow=false;}[.12,k.W-.12].forEach(function(x){k.cylB(g,x,0,k.D-.12,.03,.03,2.3,k.walnut);});for(var w=0;w<11;w++){var xa=.2+w*(k.W-.4)/11,xb=.2+(w+1)*(k.W-.4)/11,ya=2.2-Math.sin(w/11*PI)*.25,yb=2.2-Math.sin((w+1)/11*PI)*.25,seg=k.cyl(g,(xa+xb)/2,(ya+yb)/2+.03,k.D-.12,.003,.003,Math.hypot(xb-xa,yb-ya),k.black);seg.rotation.z=PI/2+Math.atan2(yb-ya,xb-xa);}
      plant(k,floorProp(k,'tree','盆栽树',k.W-.32,c.Z(170)),0,0,1.8,{leaves:16});var l=floorProp(k,'lantern','提灯',.3,k.D-.35);k.cylB(l,0,0,0,.09,.09,.02,k.black);k.bx(l,0,.02,0,.16,.26,.16,k.glass);k.cylB(l,0,.06,0,.035,.035,.14,k.emissive('#ffe0a0',.3,2));k.cylB(l,0,.28,0,.1,.04,.06,k.black);},
    楼梯厅:function(k,c){var g=wallProp(k,'back','hall_art','装饰画',c.X(322),1.6);if(g)frameArt(k,g,.9,.6,c.art('hall_art')||art(23,['#f1e7d3','#94b3a1','#c8abc2','#e3c27a']));var rn=floorProp(k,'runner','走廊地毯',c.X(290),k.D*.6);k.bx(rn,0,.003,0,5.6,.015,1.065,linen(k,'upper','#94a98e','#f9ebcd'),.005).castShadow=false;
      var gallery=wallProp(k,'back','landing_pictures','楼梯厅挂画',c.X(484),1.54);
      if(gallery)[2,4,19].forEach(function(seed,j){
        frameArt(k,k.group(gallery,.51*(j-1),j===1?.077:0,0),.432,.541,art(seed,['#fbf0dc','#b48372','#efba65','#709e91']),{frame:k.wood});
      });
      [c.X(130),c.X(400),c.X(720)].forEach(function(x,i){pendant(k,'hall_light_'+i,'廊灯',x,k.D*.66,.55,{r:.14});});}
  };
  function clock(k,g){var t=k.canvasTexture(function(c,w,h){c.fillStyle='#fbf5ea';c.fillRect(0,0,w,h);c.translate(w/2,h/2);c.fillStyle='#8e7a92';for(var i=0;i<12;i++){c.save();c.rotate(i*PI/6);c.fillRect(-2,-w*.42,4,i%3?10:18);c.restore();}c.strokeStyle='#5e5361';c.lineCap='round';c.lineWidth=6;c.beginPath();c.moveTo(0,0);c.lineTo(w*.18,-w*.12);c.stroke();c.lineWidth=4;c.beginPath();c.moveTo(0,0);c.lineTo(-w*.05,-w*.32);c.stroke();},256,256);
    k.tor(g,0,0,.05,.16,.022,k.brass);k.mesh(k.keep(new k.T.CircleGeometry(.16,40)),k.material('#ffffff',.7,{map:t}),g,0,0,.045,false);}
  function lighting(k,cfg){var n=k.night,out=k.outdoor;if(cfg.dark)return {sky:n?'#6f6a8f':'#bdb8d6',ground:'#3d3650',hemi:n?.7:1.1,sun:'#fff1d4',sunI:n?.2:.8,fill:n?.15:.35,ceiling:0};
    return {sky:n?'#a7b9df':'#fff4dc',ground:n?'#575069':'#a6ad94',hemi:n?.95:(out?2.3:1.9),sun:n?'#b4c8ef':k.env.band==='dusk'?'#ffd4a3':'#fff1d4',sunI:n?.6:(out?3.0:2.6),fill:n?.25:.75,ceiling:k.corridor?1.2:2.2};}
