  // Cross sections in local metres, ordered from base to rim. Rings may turn
  // inwards to form a lip and a hollow inner wall (tub, planter, crockery).
  function vessel(k,parent,sections,material,power,segments){
    var T=k.T,n=segments||48,positions=[],uv=[],idx=[];
    function signPow(a){return Math.sign(a)*Math.pow(Math.abs(a),power||1);}
    sections.forEach(function(r,row){
      for(var j=0;j<n;j++){
        var angle=2*PI*j/n,x=signPow(Math.cos(angle))*r[0],z=signPow(Math.sin(angle))*r[1];
        positions.push(x,r[2],z);
        uv.push(.5+x/(sections[0][0]*2),.5+z/(sections[0][1]*2));
        if(row){
          var a=(row-1)*n+j,b=(row-1)*n+(j+1)%n;
          idx.push(a,a+n,b,b,a+n,b+n);
        }
      }
    });
    var geo=new T.BufferGeometry();
    geo.setAttribute('position',new T.Float32BufferAttribute(positions,3));
    geo.setAttribute('uv',new T.Float32BufferAttribute(uv,2));
    geo.setIndex(idx);geo.computeVertexNormals();
    return k.mesh(k.keep(geo),material,parent,0,0,0);
  }
  function piping(k,g,points,r,mat,closed){
    var T=k.T,curve=new T.CatmullRomCurve3(points.map(function(p){return new T.Vector3(p[0],p[1],p[2]);}),!!closed);
    return k.mesh(k.keep(new T.TubeGeometry(curve,points.length*3,r,6,!!closed)),mat,g,0,0,0);
  }
  function cushionEdge(k,piece,mat){
    var T=k.T,geo=piece.geometry;
    if(!geo.userData.piping){
      var path=geo.userData.welt.map(function(p){return new T.Vector3(p[0],p[1],p[2]);});
      geo.userData.piping=k.keep(new T.TubeGeometry(new T.CatmullRomCurve3(path,true),path.length,.0045,5,true));
    }
    k.mesh(geo.userData.piping,mat,piece,0,0,0,false);
  }
  function embroidered(k,color){
    if(!k.flowerLinen)k.flowerLinen=k.canvasTexture(function(c,w,h){
      c.fillStyle='#ffffff';c.fillRect(0,0,w,h);
      c.drawImage(k.tex.cloth.image,0,0,w,h);
      c.translate(w/2,h/2);
      c.lineWidth=2;c.setLineDash([4,3]);c.strokeStyle='#ab8875';
      for(var i=0;i<8;i++){
        c.rotate(PI/4);
        c.beginPath();c.ellipse(0,54,16,31,0,0,PI*2);
        c.fillStyle=i%2?'#f9f1df':'#d6b197';c.fill();c.stroke();
        c.beginPath();c.moveTo(0,31);c.lineTo(0,72);c.stroke();
      }
      c.beginPath();c.arc(0,0,95,0,PI*2);c.stroke();
    },256,256);
    return k.material(color,.96,{map:k.flowerLinen});
  }
  function pleatedShade(k,g,y,top,base,h,mat){
    var n=k.fine?80:48,T=k.T,geo=new T.CylinderGeometry(top,base,h,n,1,true);
    var pos=geo.attributes.position;
    for(var i=0;i<pos.count;i++){
      var r=(i%(n+1))%2?.966:1.034;
      pos.setXYZ(i,pos.getX(i)*r,pos.getY(i),pos.getZ(i)*r);
    }
    // Flat panels keep the folds visible even when the bulb is lit.
    mat.flatShading=true;
    k.mesh(k.keep(geo),mat,g,0,y+h*.5,0);
    k.tor(g,0,y,0,base,.007,k.brass).rotation.x=PI/2;
    k.tor(g,0,y+h,0,top,.005,k.brass).rotation.x=PI/2;
    k.cylB(g,0,y+h-.02,0,.031,.041,.046,k.brass);
    k.cylB(g,0,y+.06,0,.009,.009,h-.06,k.brass);
    for(var j=0;j<3;j++){
      var a=j*PI*2/3;
      rod(k,g,[0,y+h-.016,0],[Math.cos(a)*top,y+h,Math.sin(a)*top],.003,k.brass);
    }
  }
  // Blankets share a woven border, with the pattern following the folds.
  function woven(k){
    if(k.woven)return k.woven;
    var tex=k.canvasTexture(function(c,w,h){
      c.fillStyle='#da9343';c.fillRect(0,0,w,h);
      c.fillStyle='#f2bf6e';c.fillRect(0,40,w,h-80);
      for(var i=0;i<2;i++){
        c.fillStyle='#fff1cc';
        c.fillRect(0,9,w,5);c.fillRect(0,30,w,3);
        for(var x=0;x<w;x+=16){
          c.beginPath();c.moveTo(x,22);c.lineTo(x+8,16);c.lineTo(x+16,22);c.lineTo(x+8,28);c.fill();
        }
        c.translate(0,h);c.scale(1,-1);
      }
      c.strokeStyle='#fff0c4';c.lineWidth=4;
      for(var x=0;x<w;x+=64){
        c.beginPath();c.moveTo(x,96);c.lineTo(x+32,50);c.lineTo(x+64,96);c.lineTo(x+32,142);c.closePath();c.stroke();
        c.fillStyle='#d28644';c.beginPath();c.arc(x+32,96,7,0,PI*2);c.fill();
      }
      for(var y=0;y<h;y+=3){
        c.fillStyle=y%2?'#8e4d2140':'#fffbe33d';c.fillRect(0,y,w,1);
      }
    },1024,192);
    k.woven=k.material('#ffffff',.97,{map:tex,side:k.T.DoubleSide});return k.woven;
  }
  function bedRunner(k,g,w,y,z){
    var geo=k.drape(w+.016,.42,.19,0,.085,.016);
    var blanket=k.mesh(geo,woven(k),g,0,y+.048,z);
    // Trace the binding directly from the two edge rows of the drape.
    var p=geo.attributes.position,n=geo.parameters.widthSegments+1;
    [0,p.count-n].forEach(function(start){
      var line=[];
      for(var i=start;i<start+n;i++)line.push([p.getX(i),p.getY(i),p.getZ(i)]);
      var path=new k.T.CatmullRomCurve3(line.map(function(v){return new k.T.Vector3(v[0],v[1],v[2]);}));
      k.mesh(k.keep(new k.T.TubeGeometry(path,n,.007,5,false)),k.fabric('#e7aa63'),blanket,0,0,0,false);
    });
    var fringe=k.batch(blanket,k.fabric('#ffe4ae'));
    for(var i=0;i<21;i++){
      var dz=(i-10)*.019;
      [-1,1].forEach(function(sd){
        fringe.box(sd*(w/2+.093+Math.sin(dz*21+1.3)*.011),-.299,dz,.009,.061+.009*Math.cos(i*1.6),.009);
      });
    }
    fringe.done();
  }
  // One indexed mesh per rosette. Roll each blade towards its centre vein
  // and bend the older leaves outwards, keeping the roots in the pot.
  function foliage(k,g,count,aquatic){
    var T=k.T,geo=new T.BufferGeometry(),p=[],uv=[],idx=[],colors=[];
    var rows=k.fine?10:6;
    for(var i=0;i<count;i++){
      var a=i*2.4,dx=Math.sin(a),dz=Math.cos(a),outer=(i+1)/count;
      var length=(aquatic?.18:.46)*(1+.18*Math.sin(i*4)-outer*.34);
      var tint=new T.Color((aquatic?['#238870','#8ec16d','#45a886']:['#66884b','#88ae63','#427562'])[i%3]);
      for(var j=0;j<=rows;j++){
        var t=j/rows,spread=(aquatic?.085:.33)*outer*Math.pow(t,1.35);
        var breadth=(aquatic?.027:.087)*(.036+Math.pow(Math.sin(PI*Math.pow(t,1.6)),.72));
        var y=length*(t+.23*Math.sin(PI*t)*outer);
        for(var n=-2;n<=2;n++){
          var s=n/2,b=breadth*s,r=spread+.035+Math.abs(b)*.36;
          p.push(dx*r+dz*b,y-b*.15,dz*r-dx*b);uv.push(.5+s*.5,t);
          var br=(.53+.55*t)*(n===0?1.32:n<0?.9:1);
          colors.push(tint.r*br,tint.g*br,tint.b*br);
          if(j&&n>-2){
            var v=p.length/3-1;
            idx.push(v-6,v-1,v-5,v-1,v,v-5);
          }
        }
      }
    }
    geo.setAttribute('position',new T.Float32BufferAttribute(p,3));
    geo.setAttribute('uv',new T.Float32BufferAttribute(uv,2));
    geo.setAttribute('color',new T.Float32BufferAttribute(colors,3));
    geo.setIndex(idx);geo.computeVertexNormals();
    if(!k.foliage)k.foliage=k.material('#ffffff',.8,{side:T.DoubleSide,vertexColors:true});
    k.mesh(k.keep(geo),k.foliage,g,0,0,0);
  }
  function framedDoor(batch,x,y,z,w,h){
    var rail=Math.min(.044,w*.13,h*.16);
    [-1,1].forEach(function(side){
      batch.box(x+side*(w-rail)*.5,y,z,rail,h,.018);
      batch.box(x,y+side*(h-rail)*.5,z,w-2*rail,rail,.018);
    });
  }
  // A reusable soft occlusion mask sits below each floor-standing piece.
  // Parent it to the pivot so moving the piece never leaves a shadow behind.
  function contact(k,pivot,w,d,kind){
    if(/mat|rug|stairs/.test(kind)||k.outdoor||w<.25||d<.24||!pivot||Math.abs(pivot.position.y)>.001)return;
    var T=k.T;
    if(!k.contactPlane){
      k.contactPlane=k.keep(new T.PlaneGeometry(1,1));
      var mask=k.canvasTexture(function(c,size){
        var data=c.createImageData(size,size);
        for(var y=0;y<size;y++)for(var x=0;x<size;x++){
          var u=Math.abs(2*(x+.5)/size-1),v=Math.abs(2*(y+.5)/size-1);
          var t=Math.min(1,Math.hypot(Math.max(0,u-.54),Math.max(0,v-.54))/.46);
          var i=(y*size+x)*4;
          data.data[i]=data.data[i+1]=data.data[i+2]=255;
          data.data[i+3]=Math.round(255*(1-t*t*(3-2*t)));
        }
        c.putImageData(data,0,0);
      },96,96);
      k.contactMats=[.22,.47].map(function(alpha){
        return k.trackMaterial(new T.MeshBasicMaterial({color:'#513530',map:mask,transparent:true,
          opacity:alpha,depthWrite:false,toneMapped:false}));
      });
    }
    var solid=/sofa|bed|cabinet|console|fridge|wardrobe|tub|piano|washer|kitchen|bookshelf|sideboard/.test(kind);
    var shade=k.mesh(k.contactPlane,k.contactMats[solid?1:0],pivot,0,.027,0,false);
    shade.rotation.x=-PI/2;
    shade.scale.set(w+.19,d+.19,1);
    shade.receiveShadow=false;
    shade.raycast=function(){};
    shade.renderOrder=-2;
  }
  function plinth(k,w,d){
    var T=k.T;
    // A stepped walnut edge and a soft shadow on the display surface. Exclude
    // this non-interactive geometry from all pointer and placement tests.
    var edge=k.bx(null,w/2,-.275,d/2,w+.10,.065,d+.10,k.walnut,.023);
    edge.castShadow=false;edge.raycast=function(){};
    var mask=k.canvasTexture(function(c,size){
      for(var i=0;i<30;i++){
        var t=i/30,pad=6+39*t;
        c.fillStyle='rgba(255,255,255,'+(.038*t)+')';
        c.beginPath();
        if(c.roundRect)c.roundRect(pad,pad,size-pad*2,size-pad*2,Math.max(2,40-pad*.8));
        else c.rect(pad,pad,size-pad*2,size-pad*2);
        c.fill();
      }
    },256,256);
    var mat=k.trackMaterial(new T.MeshBasicMaterial({map:mask,color:'#55382a',transparent:true,
      opacity:.77,depthWrite:false,toneMapped:false}));
    var base=k.mesh(k.keep(new T.PlaneGeometry(w*1.42,d*1.48)),mat,null,w/2,-.29,d/2,false);
    base.rotation.x=-PI/2;base.raycast=function(){};base.renderOrder=-3;
  }
