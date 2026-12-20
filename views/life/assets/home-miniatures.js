/* Small, self-contained vector illustrations for the furniture drawer and details.
   All coordinates are on a 100 x 80 work area; colour names expand to local gradients. */
(function (root) {
  'use strict';
  var serial = 0;
  var paints = {
    oak: ['#eeb980','#b16b42'], honey: ['#ffe2a7','#dfa264'], walnut: ['#a76647','#713e36'],
    jade: ['#91ccaf','#408a80'], deep: ['#4d978d','#295b60'], mint: ['#e2f4dc','#97c7b6'],
    ivory: ['#fffcf4','#edddbe'], rose: ['#fcb099','#d47165'], gold: ['#ffe89e','#eda945'],
    ink: ['#4a6574','#222f43'], sky: ['#a4e4eb','#5ba0c2'], lilac: ['#d6c4e9','#9684bd'],
    leaf: ['#a2cd74','#408769'], clay: ['#f3a372','#b4543d']
  };
  var cream = '#fff9ea', edge = '#613e36', white = '#ffffff', brass = '#f9cb6e';
  function path(d, fill, line, weight) {
    return '<path d="'+d+'" fill="'+(fill || 'none')+'" stroke="'+(line || 'none')+'" stroke-width="'+(weight || 1.6)+'"/>';
  }
  function line(d, c, w) { return path(d, null, c || edge, w); }
  function box(x,y,w,h,r,c,stroke) {
    return '<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="'+r+'" fill="'+c+'" stroke="'+(stroke || 'none')+'"/>';
  }
  function dot(x,y,r,c,ry) {
    return '<ellipse cx="'+x+'" cy="'+y+'" rx="'+r+'" ry="'+(ry || r)+'" fill="'+c+'"/>';
  }
  function at(x,y,s,body,a) {
    return '<g transform="translate('+x+' '+y+') rotate('+(a || 0)+') scale('+s+')">'+body+'</g>';
  }
  function repeat(n,fn) {
    var result='';
    for (var i=0;i<n;i++) result+=fn(i);
    return result;
  }
  function feet(left,right,top) {
    return path('M'+left+' '+top+'l2 '+(71-top)+'h4l3 -'+(71-top)+' M'+right+' '+top+'l-2 '+(71-top)+'h-4l-3 -'+(71-top),'@walnut');
  }
  function bloom(x,y,r) {
    return at(x,y,r,repeat(5,function(i){return at(0,0,1,dot(0,-3,2.2,cream,3.2),72*i);})+dot(0,0,2.1,'#ed9b40'));
  }
  function sprig(x,y,s) {
    return at(x,y,s,line('M0 0Q-1 -22 5 -32M0 -3L-12 -19M1 -10L14 -21','#396b53',2.1)+
      path('M0 -5Q-19 -3 -20 -23Q-4 -23 0 -5M3 -19Q-7 -31 9 -40Q17 -24 3 -19','@leaf')+
      path('M1 -8Q5 -25 23 -23Q19 -6 1 -8M1 -17Q-14 -16 -13 -33Q1 -31 1 -17','@jade')+
      line('M4 -10l12 -9M-3 -8l-11 -10','#d3e8a5',1));
  }
  function vase(x,y,s) {
    return at(x,y,s,sprig(0,-9,.8)+bloom(-6,-29,.77)+bloom(9,-22,.56)+
      path('M-6 -15H6C4 -10 13 -8 8 -1Q0 3 -8 -1C-13 -8 -4 -10 -6 -15','@jade')+line('M-5 -7v3','#c5efce',2.5));
  }
  function mug(x,y,s) {
    return at(x,y,s,line('M7 -13q12 -2 3 8h-4',cream,3)+box(-8,-15,16,15,5,'@ivory')+
      dot(0,-14,8,cream,3)+dot(0,-14,6,'#89553c',2)+line('M-3 -21q-3 -3 0 -6M3 -20q3 -3 0 -7','#fffdf2',2));
  }
  function cushion(x,y,colour,a,s) {
    return at(x,y,s||1,path('M-12 -10Q-3 -8 10 -11Q8 -2 11 10Q0 8 -11 11Q-9 2 -12 -10',colour,'#70494435')+
      line('M-9 -7Q0 -5 7 -8M-8 -4V5','#fff9e88c',1.6)+bloom(0,0,.81),a);
  }
  function bed() {
    return feet(14,87,57)+box(20,10,60,36,9,'@walnut')+box(22,8,56,33,9,'@oak')+
      box(26,12,48,25,6,'@honey')+box(11,52,78,14,5,'@walnut')+
      path('M22 26Q23 22 28 22H72Q77 22 78 26L88 51Q91 60 83 60H17Q9 60 12 51Z','@ivory')+
      repeat(2,function(i){return at(37+i*26,25,1,box(-12,-6,24,16,5,'#d7b48c')+box(-12,-8,24,16,5,'@ivory')+
        line('M-8 -4q8 3 16 0','#e6ceac'),i?5:-5);})+
      path('M17 36Q50 33 83 36L90 55Q93 62 86 63H14Q7 63 10 55Z','@jade')+
      path('M16 36Q50 33 84 36L86 43Q50 40 14 43Z','@mint')+
      repeat(5,function(i){return bloom(21+i*14.5,49,(i%2)?.55:.37);})+
      path('M11 55Q50 53 89 55V60H11Z','@gold')+line('M14 58H86','#fff1b4');
  }
  function sofa(cinema) {
    var fabric=cinema?'@lilac':'@jade';
    return feet(15,85,56)+box(11,17,78,42,11,cinema?'#786396':'@deep')+
      repeat(2,function(i){return box(13+i*37,16,36,32,8,fabric)+line('M'+(20+i*37)+' 20h20','#ffffff66',2);})+
      box(8,43,84,22,7,cinema?'#776291':'@deep')+
      repeat(2,function(i){return box(17+i*33,42,32,14,5,cinema?'#d3bee0':'@mint')+box(7+i*72,33,14,28,6,fabric)+box(8+i*72,32,12,9,4,cinema?'#ebd8f4':'@mint');})+
      cushion(31,36,'@gold',-12,.92)+cushion(69,36,'@rose',13,.92)+line('M24 59H76','#fff7d877');
  }
  function chair() {
    return feet(24,76,49)+box(24,8,52,43,10,'@walnut')+box(26,8,48,36,9,'@oak')+box(30,12,40,29,7,'@mint')+
      box(19,44,62,11,5,'@oak')+box(20,37,60,14,6,'@jade')+cushion(51,29,'@gold',6,1.12)+
      line('M21 49V33h10M79 49V33H69','#a76a46',5)+line('M21 32h10M79 32H69','#ffcf91',2);
  }
  function lamp(tall) {
    return dot(50,65,19,'@walnut',5)+dot(50,63,19,'@oak',4)+box(47,31,6,33,2,'@walnut')+
      line('M49 40V61',brass,1.6)+dot(50,34,27,'#ffe1a34d',21)+
      at(50,tall?9:16,1,path('M-27 22L-18 1Q0 -6 18 1L27 22Z','@gold','#be7945')+
      line('M-10 1l-6 19M-2 1l-2 18M8 1l6 18','#ffedb5',3)+dot(0,22,27,'#d68e44',6)+
      dot(0,22,24,'#fff1bc',4)+dot(0,24,6,cream)+line('M18 24v14','#95603f')+dot(18,39,2.5,'@gold'));
  }
  function books(x,y,s) {
    return at(x,y,s,repeat(6,function(i){
      var h=[14,17,15,13,16,13][i];
      return at(i*6,0,1,box(0,-h,5.7,h,1,['@rose','@gold','@jade','@sky','@ivory','@clay'][i])+line('M1 -4h3',cream,1),i===5?12:0);
    }));
  }
  function cabinet(kind) {
    var tall=kind==='wardrobe'||kind==='bookshelf', x=tall?21:10,y=tall?8:32,w=100-2*x,mid=50;
    var body=feet(x+3,97-x,55)+box(x,y,w,65-y,4,'@walnut')+box(x+2,y+3,w-4,51-y,2,'@oak')+
      box(x-2,y-2,w+4,7,3,'@oak')+box(x-2,y-3,w+4,4,2,'@honey');
    if(kind==='bookshelf') return body+repeat(3,function(i){
      return box(25,13+i*17,50,15,1,'#875741')+books(27,28+i*17,.84)+
        (i===1?vase(66,28+i*17,.43):books(60,28+i*17,.36));
    });
    if(!tall) body+=vase(28,y-3,.67)+box(52,y-8,25,5,1,'@jade')+box(56,y-12,23,4,1,'@rose');
    return body+repeat(2,function(i){
      var left=x+4+i*(w/2-3);
      return box(left,y+6,w/2-5,54-y,3,'@honey','#9b5c3c')+
        box(left+3,y+9,w/2-11,48-y,2,'@oak')+
        line('M'+(left+6)+' '+(y+12)+'v'+(40-y),'#ffe0a673',2)+
        dot(mid-5+10*i,tall?37:49,2.6,edge)+dot(mid-5+10*i,tall?36:48,2.3,brass);
    });
  }
  function screen() {
    return feet(27,73,57)+box(7,12,86,49,5,'@ink')+box(10,15,80,41,3,'@sky')+
      dot(66,29,8,'#ffe495')+path('M10 49L32 26L54 48L73 33L90 48V56H10Z','#508b8e')+
      path('M10 48Q35 35 59 49Q78 53 90 46V56H10Z','#325b65')+
      path('M20 15H35L13 50H10V34Z','#ffffff2d')+dot(83,58.5,1.2,brass);
  }
  function table(dining) {
    var body=feet(18,82,42)+box(10,38,80,12,5,'@walnut')+
      path('M17 26H83L90 37Q92 44 84 44H16Q8 44 10 37Z','@honey','#b57f4b');
    if(dining) return body+path('M44 26H56L59 52H41Z','@rose')+
      dot(28,36,10,cream,4)+dot(72,36,10,cream,4)+dot(28,35,7,'#e1cba7',2)+dot(72,35,7,'#e1cba7',2)+vase(50,35,.83);
    return body+box(22,30,25,8,1,'@jade')+box(24,31,21,4,1,'@ivory')+box(25,26,24,6,1,'@rose')+mug(70,37,.93);
  }
  function mirror(vanity) {
    return (vanity?feet(18,82,56)+box(14,43,72,19,3,'@oak')+box(11,41,78,6,3,'@honey')+
      dot(32,53,2,brass)+dot(68,53,2,brass)+line('M50 48v11','#a36942')+box(19,30,7,12,2,'@rose')+box(21,27,3,4,1,brass):
      feet(31,69,55))+
      at(50,vanity?25:37,1,dot(0,0,vanity?20:22,'@walnut',vanity?21:33)+dot(0,-1,vanity?19:21,'@honey',vanity?20:32)+
      dot(0,-1,vanity?16:18,'@sky',vanity?17:29)+line('M-12 0L-2 -12M-8 5L4 -9','#ffffffac',3));
  }
  function fridge() {
    return feet(29,71,56)+box(25,5,50,62,7,'@deep')+box(25,5,47,21,6,'@mint')+
      box(25,28,47,37,5,'@jade')+line('M31 14v6M31 35v13',cream,3.2)+
      at(56,22,1,box(-7,-9,14,17,1,'@ivory')+line('M-4 -2h8M-4 2h5','#be8061',1.4)+dot(0,-7,3,'@rose'),10)+
      bloom(45,46,.78)+line('M32 8H65','#ffffffad',2);
  }
  function washer(oven) {
    return feet(24,76,59)+box(20,9,60,58,5,'@deep')+box(20,6,57,59,4,'@ivory')+
      box(23,9,52,12,3,'@jade')+dot(31,15,4,cream)+dot(41,15,2,brass)+box(54,12,16,6,2,'@ink')+
      (oven?box(25,25,47,35,3,'@ink')+box(30,34,37,20,2,'#683f35')+dot(48,48,15,'@gold',5)+line('M32 29H64',brass,3):
      dot(49,43,20,'@jade')+dot(49,43,16,cream)+dot(49,43,14,'@ink')+path('M36 43Q42 38 49 44T62 43A13 13 0 0 1 36 43','@sky')+dot(43,38,3,'#b9e4ed'));
  }
  function tub() {
    return feet(24,76,54)+line('M75 32V15Q75 4 64 11L61 15','#507786',4)+
      path('M8 32Q10 65 32 65H68Q90 65 92 32Z','@jade')+
      box(5,29,90,10,5,'@ivory')+dot(48,30,38,'#82d4d9',5)+
      repeat(6,function(i){return dot(19+i*5,26-(i%3)*4,5+i%2,cream);})+
      box(56,31,19,23,3,'@rose')+line('M58 49H73','#ffdaa2',2)+dot(47,12,4,'@sky')+dot(49,11,1,white);
  }
  function plant() {
    return sprig(49,50,1.14)+at(47,47,.74,sprig(0,0,1),-32)+
      path('M32 45H68L62 68Q50 73 38 68Z','@clay')+box(29,41,42,9,3,'@clay')+
      line('M33 44H67M38 54l6 6 6 -6 6 6 6 -6','#ffdc9b',2);
  }
  function book() {
    return at(50,40,1,box(-26,-30,52,61,5,'@walnut')+box(-24,-28,47,56,4,'@ivory')+
      box(-26,-32,50,56,4,'@jade')+box(-26,-32,9,56,4,'@deep')+line('M-14 -28V18',brass,1.4)+
      box(-10,-23,29,34,2,'none','#fff2ab')+bloom(4,-6,1.66)+path('M7 21H15V36L11 32L7 36Z','@rose'),9);
  }
  function plush() {
    return repeat(2,function(i){return dot(33+i*34,15,10,'@oak')+dot(33+i*34,15,6,'@rose')+
      dot(33+i*34,49,11,'@oak',14)+dot(35+i*30,63,11,'@honey',10);})+
      dot(50,51,16,'@honey',18)+dot(50,54,10,'@ivory',11)+dot(50,26,24,'@honey',21)+
      dot(40,25,2.4,edge)+dot(60,25,2.4,edge)+dot(50,33,10,cream,8)+dot(50,30,4,edge,3)+
      line('M50 32v3m-4 0q4 4 8 0',edge,1.4)+path('M50 48L38 42V54L50 50L62 54V42Z','@rose')+dot(50,49,4,'@clay');
  }
  function piano() {
    return feet(13,87,50)+box(10,13,80,48,4,'@ink')+box(7,9,86,7,3,'@ink')+
      line('M13 19H87M13 55H87',brass)+box(7,34,86,18,2,'@ink')+box(11,36,78,12,1,'@ivory')+
      repeat(14,function(i){return line('M'+(16+i*5.2)+' 36v12','#a39583',.8)+
        ([2,6].includes(i%7)?'':box(14.5+i*5.2,36,3,7,.5,'@ink'));})+
      path('M34 31V18Q41 15 50 19Q59 15 66 18V31Q59 28 50 32Q41 28 34 31','@ivory')+
      line('M38 22h8M38 25h6M54 22h8M54 25h6','#8f765b',1);
  }
  function aquarium() {
    return box(8,12,84,55,4,'@ink')+box(11,18,78,42,2,'@sky')+
      path('M11 54Q31 49 49 56T89 51V60H11Z','@honey')+sprig(25,56,.58)+sprig(75,57,.43)+
      path('M42 34Q55 21 66 34Q55 46 42 34L34 40V28Z','@clay')+line('M54 30v8',cream,3)+
      dot(60,33,1.6,edge)+dot(68,27,2,cream)+dot(72,23,1.5,cream);
  }
  function diffuser() {
    return line('M41 37L31 11M48 34L46 6M52 35L64 9M56 35L73 22','#a4774c',2.6)+
      path('M39 31H61L62 38Q76 42 74 60Q73 71 50 70Q27 71 26 60Q24 42 38 38Z','@jade')+
      box(37,29,26,8,2,'@gold')+box(35,44,30,18,2,'@ivory')+bloom(50,53,1)+dot(50,53,4,'@rose');
  }
  function heart(x,y,s) {
    return at(x,y,s,path('M0 -9C-9 -24 -28 -9 -14 6L0 18L14 6C28 -9 9 -24 0 -9Z','@rose','#bd6056')+
      line('M-13 -6q1 -5 6 -4','#ffdcca',3));
  }
  var drawings = {
    bed:bed, sofa:function(){return sofa(false);}, cinema_sofa:function(){return sofa(true);},
    wardrobe:function(){return cabinet('wardrobe');}, bookshelf:function(){return cabinet('bookshelf');},
    sideboard:cabinet, shoe_cabinet:cabinet, storage_bench:cabinet,
    floor_lamp:function(){return lamp(true);}, bedside_lamp:lamp, vanity_mirror:function(){return mirror(true);},
    dressing_mirror:mirror, fitness_mirror:mirror, hall_mirror:mirror,
    coffee_table:table, dining_room_table:function(){return table(true);}, dining_table:function(){return table(true);},
    shower:function(){
      return line('M69 68V16Q69 5 53 8Q43 10 43 18','#33646a',5)+
        path('M22 29Q25 16 43 16Q61 16 64 29Z','@jade')+box(20,27,46,5,2,'@deep')+
        repeat(5,function(i){return line('M'+(26+i*8)+' 37l-3 8m1 6l-3 8','#57b6c9',3);})+
        box(58,51,22,8,4,'@mint')+dot(72,55,4,'@clay');
    },
    desk_lamp:function(){
      return dot(41,66,24,'@deep',5)+line('M42 64L25 32L56 13','#35685b',5)+
        dot(25,32,6,'@gold')+dot(56,13,5,'@gold')+
        path('M48 30Q46 15 61 13Q77 10 86 28Z','@jade')+dot(67,30,19,'@gold',5)+dot(67,32,7,cream,5);
    },
    desk_chair:function(){
      return line('M50 47v16M26 67l24 -6 24 6M50 61v8','#3b525c',5)+
        dot(26,68,4,'@ink')+dot(74,68,4,'@ink')+dot(50,70,4,'@ink')+
        box(28,6,44,40,10,'@deep')+box(32,9,36,29,8,'@jade')+
        box(23,39,54,13,6,'@deep')+box(25,37,50,10,5,'@mint')+
        line('M23 43V30h7M77 43V30h-7','#364a50',4);
    },
    balcony_chair:chair, art_chair:chair, fridge:fridge, tv:screen, monitor:screen,
    washing_machine:washer, oven:function(){return washer(true);}, bathtub:tub, plants:plant, plant2:plant,
    aquarium:aquarium, piano:piano, plush:plush, aroma_diffuser:diffuser, bedtime_book:book,
    notebook:book, recipe_book:book,
    desk:function(){return feet(17,83,39)+box(11,35,78,14,3,"@oak")+box(8,31,84,7,3,"@honey")+dot(63,43,2,brass)+books(18,31,.88)+at(49,-4,.56,lamp(false));},
    chat:function(){return box(12,11,69,46,18,'@jade')+path('M29 46L23 69L48 54Z','@jade')+
      dot(30,33,4,cream)+dot(45,33,4,cream)+dot(60,33,4,cream)+heart(73,55,.85);},
    companion:function(){return dot(50,38,33,'@ivory')+heart(47,38,1.4)+bloom(73,56,1.65);},
    memories:function(){return at(0,10,.78,screen(),-10)+
      at(58,39,1,box(-27,-27,54,55,3,'@ivory','#c8a781')+box(-22,-22,44,34,1,'@sky')+
      dot(8,-13,6,'#ffe29a')+path('M-22 6L-5 -10L9 5L22 -2V12H-22Z','@jade')+heart(12,19,.38),9);},
    bag:function(){return box(39,6,22,20,8,'none','#76483b')+line('M40 15Q50 0 60 15','#94523c',5)+
      box(15,36,70,29,7,'@clay')+box(22,13,56,57,14,'@rose')+box(30,40,40,25,6,'@honey')+
      line('M33 46H67','#b56442',3)+line('M58 47v6',cream,3)+bloom(50,29,1.2);},
    shop:function(){return box(17,26,66,42,3,'@honey')+box(24,39,26,29,2,'@deep')+box(55,39,22,19,2,'@sky')+
      line('M66 39v19M55 48h21',cream,2)+dot(43,54,2,brass)+repeat(5,function(i){
        return path('M'+(23+10.8*i)+' 12h11L'+(26+16*i)+' 29q-8 15 -16 0Z',i%2?'@ivory':'@rose');
      });},
    calendar:function(){return box(15,15,70,55,7,'@jade')+box(15,12,70,54,7,'@ivory','#d4b690')+
      box(15,12,70,19,6,'@rose')+line('M30 7v13M70 7v13','#425b62',6)+
      repeat(6,function(i){return box(25+i%3*14,37+Math.floor(i/3)*13,8,8,2,'@jade');})+dot(73,54,16,'@gold')+line('M73 44v10l7 4',cream,3);},
    settings:function(){return repeat(8,function(i){return at(50,39,1,box(-6,-34,12,19,3,'@deep'),45*i);})+
      dot(50,39,27,'@jade')+dot(50,39,16,'@deep')+dot(50,39,11,'@ivory');}
  };
  function draw(key,finish) {
    if (!Object.prototype.hasOwnProperty.call(drawings,key)) return '';
    var id='home-mini-'+(++serial)+'-',defs='';
    var body=drawings[key]();
    if(finish && /^#(?:[a-f0-9]{3}|[a-f0-9]{6})$/i.test(finish.color) && root.SimLifeHomeFinish){
      var tint=root.SimLifeHomeFinish.svgFilter({id:id,finish:finish});
      if(tint){
        defs+=tint.def;
        body='<g filter="url(#'+tint.id+')">'+body+'</g>'+root.SimLifeHomeFinish.swatch(finish,87,64,8);
      }
    }
    Object.keys(paints).forEach(function(name){
      if(body.indexOf('@'+name)<0) return;
      var pair=paints[name];
      defs+='<linearGradient id="'+id+name+'" x2=".18" y2="1"><stop stop-color="'+pair[0]+'"/><stop offset="1" stop-color="'+pair[1]+'"/></linearGradient>';
      body=body.split('@'+name).join('url(#'+id+name+')');
    });
    return '<svg class="item-illustration home-mini" viewBox="0 0 100 80" aria-hidden="true" focusable="false" stroke-linecap="round" stroke-linejoin="round"><defs>'+defs+'</defs>'+
      dot(50,70,37,'#59442b12',6)+dot(50,69,29,'#59442b19',3.5)+body+'</svg>';
  }
  root.HomeMiniatures={draw:draw};
  document.querySelectorAll('[data-miniature]').forEach(function(node){
    node.innerHTML=draw(node.dataset.miniature);
  });
})(window);
