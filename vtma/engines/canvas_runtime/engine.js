// Storybook engine for Visually Teach Me Anything.
// 2.5D canvas drawing kit adapted from the "kutzergast" studio (main.js), plus teaching helpers,
// narration timing and a small harness. Stage: 1920x1080, origin top-left, time in seconds.
let movie=document.querySelector('#movie');if(!movie){movie=document.createElement('canvas');movie.id='movie';movie.width=1920;movie.height=1080;document.body.appendChild(movie)}
const W=1920,H=1080,pi=Math.PI,tau=pi*2,{sin,cos,abs,sqrt,pow,exp,floor,max,min,round,atan2,hypot}=Math
let c=movie.getContext('2d',{alpha:false,willReadFrequently:true});
const sat=(x,a=0,b=1)=>max(a,min(x,b)),mix=(a,b,u)=>a+(b-a)*u,lin=(a,b,x)=>sat((x-a)/(b-a)),ss=u=>u*u*(3-2*u),S=(a,b,t)=>ss(lin(a,b,t)),ramp=(t,a,b,d,e)=>S(a,b,t)*S(e,d,t),bell=(t,m,w)=>exp(-((t-m)**2)/(w*w)),out=u=>1-(1-sat(u))**3,mod=(x,n)=>((x%n)+n)%n
function rnd(s){return ()=>((s=Math.imul(s,1664525)+1013904223>>>0)/4294967296)}
function layer(w=W,h=H){let a=document.createElement('canvas');a.width=w;a.height=h;return a}
function into(a,f){const old=c;c=a.getContext('2d');c.save();f();c.restore();c=old;return a}
function save(x=0,y=0,a=0,s=1,sy=s){c.save();c.translate(x,y);if(a)c.rotate(a);c.scale(s,sy)}
function end(){c.restore()}
function fade(a){c.globalAlpha*=sat(a)}
function fill(f){c.fillStyle=f;c.fill()}
function pen(f,w=2){c.strokeStyle=f;c.lineWidth=w;c.lineCap='round';c.lineJoin='round';c.stroke()}
function el(x,y,rx,ry=rx,a=0){c.beginPath();c.ellipse(x,y,max(.001,rx),max(.001,ry),a,0,tau)}
function dot(x,y,r,col,ry=r,rot=0){el(x,y,r,ry,rot);fill(col)}
function ring(x,y,r,col,w=2,ry=r,a=0){el(x,y,r,ry,a);pen(col,w)}
function arc(x,y,r,b,e,col,w=2,ry=r,a=0){c.beginPath();c.ellipse(x,y,r,ry,a,b,e);pen(col,w)}
function rect(x,y,w,h,f,r=0){c.fillStyle=f;if(!r)c.fillRect(x,y,w,h);else{c.beginPath();c.roundRect(x,y,w,h,r);c.fill()}}
function poly(p,f,w=0){c.beginPath();c.moveTo(p[0],p[1]);for(let i=2;i<p.length;i+=2)c.lineTo(p[i],p[i+1]);if(w)pen(f,w);else fill(f)}
function path(d,f,w=0){let p=new Path2D(d);if(w){c.lineWidth=w;c.lineCap='round';c.lineJoin='round';c.strokeStyle=f;c.stroke(p)}else{c.fillStyle=f;c.fill(p)}}
function stops(g,cols){
 // A colour stop that is not a colour (true, undefined, a typo) becomes transparent instead of failing the frame.
 cols.forEach((f,i)=>{const at=cols.length>1?i/(cols.length-1):0;try{g.addColorStop(at,f)}catch(e){g.addColorStop(at,'#0000')}});return g
}
// A gradient given a non-finite number (an undefined option, 0/0) paints nothing instead of failing the frame.
function grad(x,y,x2,y2,...cols){return isFinite(x+y+x2+y2)?stops(c.createLinearGradient(x,y,x2,y2),cols):'#0000'}
function radial(x,y,r,...cols){return isFinite(x+y+r)?stops(c.createRadialGradient(x,y,0,x,y,max(.01,r)),cols):'#0000'}
function glow(x,y,r,col,k=1){if(r<1||k<=0)return;save(x,y);fade(k);rect(-r,-r,r*2,r*2,radial(0,0,r,col,col+'55',col+'00'));end()}
function shine(x,y,r,f='#fffdde'){save(x,y,0,r);path('M0 -1 Q.05 -.07 .73 0 Q.05 .07 0 1 Q-.05 .07 -.73 0 Q-.05 -.07 0 -1',f);end()}
// no em or en dashes on screen (the narration's rule too): "wait—what" reads "wait, what", "3–5" reads "3-5"
function plain(str){str=String(str);if(!/[\u2013\u2014\u2015]/.test(str))return str;return str.replace(/([0-9A-Za-z])\s*[\u2013\u2014]\s*(?=[0-9]|[A-Za-z][0-9])/g,'$1-').replace(/\s*(?:[\u2014\u2015]|\s\u2013(?=\s))\s*/g,', ').replace(/\u2013/g,'-').replace(/^\s*,\s*|\s*,\s*$/g,'').replace(/,\s*([,.;:!?])/g,'$1').trim()}
function text(str,x,y,size,f='#fff',align='center',weight=900,font='Montserrat'){str=plain(str);c.font=weight+' '+size+'px "'+font+'",Arial,sans-serif';c.textAlign=align;c.fillStyle=f;c.fillText(str,x,y);if(TEXTS)noteText(String(str),x,y,size,align)}
// Layout check: while VTMA.layout() draws a frame, TEXTS collects the box of every readable text on the main canvas.
let TEXTS=null
function noteText(s,x,y,size,align){
 if(c.canvas!==movie||c.globalAlpha<.5||!s.trim())return
 const w=c.measureText(s).width,x0=align==='center'?x-w/2:(align==='right'||align==='end')?x-w:x,m=c.getTransform()
 const pts=[[x0,y-size*.72],[x0+w,y-size*.72],[x0,y+size*.2],[x0+w,y+size*.2]].map(([u,v])=>[m.a*u+m.c*v+m.e,m.b*u+m.d*v+m.f])
 const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1])
 TEXTS.push({s,x0:Math.min(...xs),y0:Math.min(...ys),x1:Math.max(...xs),y1:Math.max(...ys),px:size*Math.sqrt(Math.abs(m.a*m.d-m.b*m.c))})
}
const lime='#dcfc5d',ice='#80ffff',ink='#110a43',cream='#fff5ce',coral='#ff624a';
const dust=into(layer(512,512),()=>{let R=rnd(97),px=c.createImageData(512,512);for(let i=0;i<px.data.length;i+=4){let a=R();px.data[i]=px.data[i+1]=px.data[i+2]=a>.5?255:0;px.data[i+3]=round(abs(a-.5)*19)}c.putImageData(px,0,0)})
function grain(){save();rect(0,0,W,H,c.createPattern(dust,'repeat'));end()}
function space(t,drift=0,zoom=1){
 rect(-600,-600,W+1200,H+1200,grad(130,0,1580,1080,'#100935','#05041f','#100838'))
 glow(60,980,1190,'#2821a3',.44);glow(1750,160,820,'#351068',.44)
 let R=rnd(723)
 for(let i=0;i<740;i++){
 let d=R()**3,x=mod((R()-.5)*2440*(1+(zoom-1)*d)-drift*(.3+.7*d)+1100,2200)-140,y=mod((R()-.5)*1480*(1+(zoom-1)*d)+650,1300)-110,l=R(),size=(.5+2.1*d)*(.82+.17*sin(2*t+20*l)),f=['#5551b3','#444b99','#a398ff','#90eaff','#fee7ac'][i%5]
 if(i%27===0){glow(x,y,21,f,.23);shine(x,y,size*4.1,f)}else dot(x,y,size,f)
 }
}
// Paint the equirectangular maps once, then project and light the visible hemisphere per frame.
const maps={}
function paintMap(type){
 let R=rnd(1167),a=layer(2048,1024)
 into(a,()=>{
 if(type===0){
 rect(0,0,2048,1024,grad(0,0,0,1024,'#17dfe4','#0e64c6','#1835a8','#086dde','#00cdd9'))
 for(let i=0;i<900;i++)dot(R()*2048,R()*1024,8+R()*88,['#244ac680','#038ddb80','#03258e40'][i%3],1+R()*6)
 c.save();c.scale(2048/360,-1024/180);c.translate(180,-90);c.beginPath()
 for(const p of COASTS){c.moveTo(...p.slice(0,2));for(let i=2;i<p.length;i+=2)c.lineTo(p[i],p[i+1]);c.closePath()}
 pen('#5ef2c9',1.9);pen('#37cbaa',1);fill('#2fdb9e');c.clip();c.setTransform(1,0,0,1,0,0)
 for(let i=0;i<2800;i++){
 let x=R()*2048,y=R()*1024;dot(x,y,6+28*R(),['#12b994','#64e989','#0ea392','#a1ed78','#50d683'][i%5],4+11*R(),.6*sin(x/85))
 }
 for(let i=0;i<260;i++){let x=R()*2048,y=R()*1024;poly([x-9,y+9,x,y-8,x+9,y+9],'#1db687');poly([x-9,y+9,x,y-8,x+3,y+4],'#b6f870')}
 c.restore()
 for(let i=0;i<230;i++){let x=R()*2048,y=R()*1024;save(x,y,.17*sin(y/50),R()*.85+.25);path('M-66 3 Q-40 -4 -13 -3 Q-9 -12 4 -9 Q12 -7 26 -10 Q32 -10 27 -5 L73 -7 Q83 -5 62 -3 L34 0 Q17 6 0 6Z','#deffffdd');dot(42,5,25,'#c6f8ffbb',2);end()}
 }else if(type===1){
 rect(0,0,2048,1024,'#ef8650')
 for(let i=0;i<1250;i++){let x=R()*2048,y=R()*1024;dot(x,y,5+R()**3*97,['#f59d58','#d66551','#fcb359','#e6754a'][i%4],3+R()*29)}
 for(let i=0;i<780;i++){let x=R()*2100-30,y=R()*1024,r=1.6+R()**4*42
 save(x,y,0,1+.4*abs(y-512)/512,1)
 dot(1,r*.14,r*1.1,'#ffc768');dot(0,0,r*1.09,'#c34f54');dot(0,0,r,grad(0,-r,0,r,'#a13456','#eb6b4c','#ffb653'))
 arc(0,0,r,.92*pi,1.79*pi,'#ffe082',max(1,r*.12));if(r>15)dot(0,3,r*.35,'#e7784d');end()}
 }else{
 rect(0,0,2048,1024,grad(0,0,0,1024,'#0a4d9d','#27cfde','#039ebb','#5be9c4','#1547a1'))
 for(let i=0;i<320;i++){let x=R()*2048,y=R()*1024;save(x,y,sin(y/50)*.035,R()+.3)
 path('M-180 4 Q-65 2 -45 -8 T60 -7 L210 -4 Q70 -1 21 5 T-180 4',['#80f6ca','#136bc0','#24cdd0','#2feeda','#0476af'][i%5]);end()}
 for(let i=0;i<40;i++){let x=R()*2048,y=R()*1024;dot(x,y,47,'#4de5bf',12);dot(x-7,y,36,'#009cb2',9);dot(x-10,y,19,'#1476ae',5)}
 }
 })
 return cRead(a)
}
function cRead(a){return a.getContext('2d').getImageData(0,0,a.width,a.height).data}
const spheres={}
function ball(type,x,y,r,rot,tilt,quality=900){
 let n=min(quality,max(220,round(r*2/96)*96)),key=type+'-'+n
 if(!maps[type])maps[type]=paintMap(type)
 if(!spheres[key]){
 const a=layer(n,n),ct=a.getContext('2d'),px=ct.createImageData(n,n),uv=new Int32Array(n*n),sh=new Uint8ClampedArray(n*n),rim=new Uint8ClampedArray(n*n)
 for(let i=0;i<n*n;i++){let X=((i%n)+.5)*2/n-1,Y=(floor(i/n)+.5)*2/n-1,D=X*X+Y*Y;if(D>1)continue
 let Z=sqrt(1-D),l=-.79*X-.55*Y+.19*Z,u=round(1024+Math.atan2(X,Z)*1024/pi),v=round(511.5+Math.asin(Y)*1023/pi)
 uv[i]=u+(v<<11);sh[i]=255*sat(.40+.36*l+.24*S(-.16,-.04,l)+.11*S(.34,.39,l));rim[i]=255*(1-Z)**3*sat(.4+l)
 px.data[i*4+3]=255}
 if(Object.keys(spheres).length>8)delete spheres[Object.keys(spheres)[0]]
 spheres[key]={a,ct,px,uv,sh,rim}
 }
 const {a,ct,px,uv,sh,rim}=spheres[key],src=maps[type],data=px.data,shift=round(rot*2048/tau),purple=type===1?35:9
 for(let i=0,j=0;i<n*n;i++,j+=4){let uvp=uv[i];if(!uvp)continue
 let k=((uvp&~2047)|((uvp+shift)&2047))*4,q=sh[i]/255,l=rim[i]
 data[j]=purple+(src[k]-purple)*q+l*.86
 data[j+1]=9+(src[k+1]-9)*q*q+l*.89
 data[j+2]=67+(src[k+2]-67)*q+l*.67
 }
 ct.putImageData(px,0,0);save(x,y,tilt);c.drawImage(a,-r,-r,2*r,2*r);end()
}
function singularity(x,y,r,t,p=1,angle=-.27){
 if(r<.05)return
 save(x,y,angle);glow(0,0,r*3.9,'#ff4380',.33*p);glow(0,0,2*r,'#ffc841',.67*p)
 // Lensed hot disk behind the photon sphere and its brighter near side
 for(let j=0;j<2;j++){
 if(j===1){
 dot(0,0,r*1.08,'#fff9bf');dot(0,0,r,'#04021a')
 arc(0,0,r*1.16,pi+.28,tau-.27,'#ffac36',r*.105);arc(0,0,r*1.29,3.23,5.49,'#ff6577',r*.055)
 }
 for(let i=0;i<7;i++){
 let s=1.06+i*.26,A=(i%2?1:-1)*.01
 arc(0,0,r*s,j?0:pi,j?pi:tau,['#ffffc3','#fff2a0','#ffcd4b','#ff8739','#ff555d','#ff525590','#fb52974d'][i],r*(.12-.012*i),r*(.12+.054*i),A)
 }
 }
 for(let i=0;i<26;i++){
 let a=t*(.85+i%6*.53)+i*6.8,b=1.9+i%8*.2
 if(sin(a)<0&&abs(cos(a)*b)<1.25)continue
 arc(0,0,r*b,a,a+.045+i%3*.07,i%2?'#fffaa1':'#ff9563',max(1,r*.021),r*b*.16)}
 glow(-1.55*r,0,.61*r,'#fff490',.73);shine(-1.68*r,0,r*.32,cream)
 end()
}
function badge(x,y,txt,u,col=lime,sz=46){
 // The pill label: dark rounded box, coloured outline, coloured UPPERCASE text.
 if(u<=0)return
 txt=String(txt).toUpperCase()
 save(x,y+(1-u)*16,0,.85+.15*u);fade(u)
 c.font='800 '+sz+'px "Montserrat",Arial,sans-serif'
 const w=c.measureText(txt).width+sz*1.1,h=sz*1.6
 rect(-w/2,-h/2,w,h,'#0b082ee8',h/2);pen(col,3)
 text(txt,0,sz*.36,sz,col,'center',800);end()
}
function tag(x,y,t,start,finish,txt,dx,dy,col=ice){
 let u=ramp(t,start,start+.48,finish-.23,finish)
 if(u<=0)return
 save(x,y);fade(u)
 let v=out(u)
 poly([0,0,dx*v,dy*v,dx*v+43,dy*v],col,3.7);dot(0,0,8,col)
 badge(dx,dy-37,txt,u,col,49)
 end()
}
function asteroid(x,y,r,rot,seed,palette=0){
 let R=rnd(seed*3321+571),p=[]
 for(let i=0;i<7;i++){let a=(i+.2*R())*tau/7,d=(.73+.36*R());p.push(d*cos(a),d*sin(a))}
 let cols=[['#2a1779','#4031ad','#4fb9f3','#7066ef'],['#5b105c','#a1215c','#ff9e32','#ec3b53'],['#04499e','#0996bd','#dcffac','#28dfbc'],['#231345','#411863','#ec5281','#9b2986']][palette]
 save(x,y,rot,r,r*(.56+.38*R()));poly(p,cols[0])
 poly([...p.slice(4,14),.29,-.06],cols[1]);poly([...p.slice(6,12),-.11,.21],cols[3]);poly([...p.slice(8,14),-.32,-.32],cols[2])
 if(r>10){dot(.25,.05,.16,cols[0],.09);dot(-.3,-.21,.12,cols[1],.06)}
 end()
}
const cross=layer()
function overlay(alpha,fn){
 if(alpha<=0)return
 if(alpha>=.999){fn();return}
 into(cross,()=>{c.clearRect(0,0,W,H);fn()})
 save();fade(alpha);c.drawImage(cross,0,0);end()
}

// ---------------------------------------------------------------------------------------------
// Teaching helpers (Visually Teach Me Anything). Everything below is available to scene code.
// ---------------------------------------------------------------------------------------------
const paper='#f4efe4',night='#0b0a1f',sky1='#1b2a6b',sky2='#ff9a76',leaf='#57d39a',sun='#ffc94d',plum='#7a4bd6'
const easeOutBack=u=>{u=sat(u);const k=1.70158;return 1+(k+1)*(u-1)**3+k*(u-1)**2}
const spring=(t,start,freq=7,damp=5)=>t<start?0:1-exp(-damp*(t-start))*cos(freq*(t-start))
const pulse=(t,center,width=.25)=>bell(t,center,width)
function line(x1,y1,x2,y2,col,w=4){c.beginPath();c.moveTo(x1,y1);c.lineTo(x2,y2);pen(col,w)}
function arrow(x1,y1,x2,y2,col='#fff',w=6,u=1,head=22){
 u=sat(u);if(u<=0)return
 const x=mix(x1,x2,u),y=mix(y1,y2,u),a=atan2(y2-y1,x2-x1)
 line(x1,y1,x,y,col,w)
 const h=head*min(1,u*4)
 poly([x+cos(a)*h*.35,y+sin(a)*h*.35,x-cos(a-.45)*h,y-sin(a-.45)*h,x-cos(a+.45)*h,y-sin(a+.45)*h],col)
}
function curve(pts,col,w=4,u=1){
 // Draw a polyline [x0,y0,x1,y1,...] up to fraction u of its length.
 u=sat(u);if(u<=0||pts.length<4)return
 let total=0;for(let i=2;i<pts.length;i+=2)total+=hypot(pts[i]-pts[i-2],pts[i+1]-pts[i-1])
 let left=total*u;c.beginPath();c.moveTo(pts[0],pts[1])
 for(let i=2;i<pts.length;i+=2){
  const seg=hypot(pts[i]-pts[i-2],pts[i+1]-pts[i-1])
  if(seg>=left){const f=seg?left/seg:0;c.lineTo(mix(pts[i-2],pts[i],f),mix(pts[i-1],pts[i+1],f));break}
  c.lineTo(pts[i],pts[i+1]);left-=seg
 }
 pen(col,w)
}
function wrapLines(str,maxW,size,weight=600,font='Montserrat'){
 c.font=weight+' '+size+'px "'+font+'",Arial,sans-serif'
 const words=String(str).split(/\s+/),out=[];let cur=''
 for(const w of words){const test=cur?cur+' '+w:w;if(c.measureText(test).width>maxW&&cur){out.push(cur);cur=w}else cur=test}
 if(cur)out.push(cur);return out
}
function wrapText(str,x,y,maxW,size=44,col='#fff',align='left',weight=600,lh=1.25){
 // Paragraph with automatic line breaks. y is the first baseline. Returns the block height.
 const ls=wrapLines(plain(str),maxW,size,weight)
 ls.forEach((l,i)=>text(l,x,y+i*size*lh,size,col,align,weight))
 return ls.length*size*lh
}
const typeText=(str,u)=>String(str).slice(0,round(sat(u)*String(str).length))
function counter(x,y,value,decimals=0,size=72,col='#fff',align='center',suffix=''){
 text(Number(value).toFixed(decimals)+suffix,x,y,size,col,align,800)
}
function panel(x,y,w,h,col='#0b082ee0',r=28,edge=null){rect(x,y,w,h,col,r);if(edge){c.beginPath();c.roundRect(x,y,w,h,r);pen(edge,3)}}
function bubble(x,y,str,u=1,opt={}){
 // Speech bubble whose tail points at (opt.tx,opt.ty). x,y is the bubble centre.
 u=sat(u);if(u<=0)return
 const size=opt.size||40,maxW=opt.width||620,fillc=opt.fill||'#fffdf7',ink=opt.ink||'#1d1640'
 const ls=wrapLines(plain(str),maxW,size,600),w=min(maxW,max(...ls.map(l=>c.measureText(l).width)))+size*1.3,h=ls.length*size*1.25+size*.9
 save(x,y,0,.7+.3*easeOutBack(u));fade(u)
 if(opt.tx!==undefined){const tx=opt.tx-x,ty=opt.ty-y,a=atan2(ty,tx),b=min(w,h)*.22;poly([cos(a+1.4)*b,sin(a+1.4)*b,tx*.78,ty*.78,cos(a-1.4)*b,sin(a-1.4)*b],fillc)}
 rect(-w/2,-h/2+6,w,h,'#00000040',size*.6);rect(-w/2,-h/2,w,h,fillc,size*.6)
 ls.forEach((l,i)=>text(l,0,-h/2+size*1.15+i*size*1.25,size,ink,'center',600))
 end()
}
function camera(cx,cy,zoom=1,rot=0){
 // Look at world point (cx,cy) with the given zoom. Pair with end().
 save(W/2,H/2,rot,zoom);c.translate(-cx,-cy)
}
function sky(top='#1b1f5e',bottom='#ff9a76'){rect(-200,-200,W+400,H+400,grad(0,0,0,H,top,bottom))}
function ground(y,col='#1f1a4a',rim='#6b5cff'){rect(-200,y,W+400,H-y+200,col);rect(-200,y,W+400,6,rim)}
function hills(t,y,col,amp=60,freq=.006,speed=0,seed=1){
 const p=[-200,H+200];for(let x=-200;x<=W+200;x+=40)p.push(x,y-amp*(.6*sin((x+t*speed)*freq+seed)+.4*sin((x+t*speed)*freq*2.3+seed*2)))
 p.push(W+200,H+200);poly(p,col)
}
function axes2d(x,y,w,h,o={}){
 // A simple chart frame. Returns {X(v),Y(v)} mapping data to screen. (x,y) is the top-left.
 const xmin=o.xmin??0,xmax=o.xmax??10,ymin=o.ymin??0,ymax=o.ymax??10,col=o.color||'#c9c3f0',u=o.u??1
 const X=v=>x+(v-xmin)/(xmax-xmin)*w,Y=v=>y+h-(v-ymin)/(ymax-ymin)*h
 save();fade(u)
 const y0=Y(max(ymin,min(0,ymax))),x0=X(max(xmin,min(0,xmax)))
 arrow(x,y0,x+w+30,y0,col,4,u,18);arrow(x0,y+h,x0,y-30,col,4,u,18)
 if(o.xlabel)text(o.xlabel,x+w+30,y0+48,30,col,'right',600)
 if(o.ylabel)text(o.ylabel,x0+16,y-40,30,col,'left',600)
 for(const v of o.xticks||[]){line(X(v),y0-8,X(v),y0+8,col,3);text(String(v),X(v),y0+40,26,col,'center',500)}
 for(const v of o.yticks||[]){line(x0-8,Y(v),x0+8,Y(v),col,3);text(String(v),x0-16,Y(v)+9,26,col,'right',500)}
 end()
 return {X,Y,xmin,xmax,ymin,ymax}
}
function plot(ax,fn,col='#ffd866',w=6,u=1,steps=160){
 const p=[];for(let i=0;i<=steps;i++){const v=mix(ax.xmin,ax.xmax,i/steps),r=fn(v);if(Number.isFinite(r))p.push(ax.X(v),ax.Y(r))}
 curve(p,col,w,u)
}
function bars(x,baseY,values,o={}){
 // Bar chart growing with o.u (0..1): each bar has a lit face, a hard shadow side and a bright top edge. Returns bar tops.
 const bw=o.width||90,gap=o.gap||40,maxH=o.height||400,vmax=o.max||max(...values.map(abs),1e-9),cols=o.colors||[lime,ice,coral,sun,plum],u=o.u??1,res=[]
 values.forEach((v,i)=>{const h=abs(v)/vmax*maxH*out_(sat(u*1.4-i*.12)),bx=x+i*(bw+gap),col=cols[i%cols.length]
  if(h>2)shadowOn(bx+bw/2+10,baseY+4,bw*.75,10,.35)
  rect(bx,baseY-h,bw,h,col,10);rect(bx+bw*.62,baseY-h,bw*.38,h,tone(col,-.3),10);rect(bx,baseY-h,bw,min(h,8),tone(col,.45),4)
  if(o.labels)text(o.labels[i],bx+bw/2,baseY+46,32,'#e6e0ff','center',700)
  if(o.values)text(String(o.values[i]),bx+bw/2,baseY-h-20,36,'#fff8e8','center',800);res.push([bx+bw/2,baseY-h])})
 return res
}
const out_=u=>1-(1-sat(u))**3
function buddy(x,y,s=1,o={}){
 // An original round guide character with acting controls.
 // o: {color, belly, mood:'happy'|'curious'|'surprised'|'worried'|'thinking', look:[x,y], talk:0..1, t, point:[x,y], wave:0..1, flip}
 const t=o.t??0,col=o.color||'#5ad1ff',belly=o.belly||'#dff7ff',mood=o.mood||'happy',talk=sat(o.talk??0)
 const breathe=1+.02*sin(t*2.6),hop=o.hop?-abs(sin(t*6))*28*o.hop:0
 save(x,y+hop,o.lean||0,s*(o.flip?-1:1),s*breathe)
 dot(0,118,92,'#00000035',18)
 // arms
 const armCol=col
 if(o.point){const px=(o.point[0]-x)/s*(o.flip?-1:1),py=(o.point[1]-y)/s,a=atan2(py+20,px-70),L=120;line(70,-10,70+cos(a)*L,-10+sin(a)*L,armCol,22);dot(70+cos(a)*L,-10+sin(a)*L,17,armCol)}
 else{const wv=(o.wave||0)*sin(t*10)*.5;line(78,0,128,40-80*(o.wave||0)+20*wv,armCol,22);dot(128,40-80*(o.wave||0)+20*wv,17,armCol)}
 line(-78,0,-118,52,armCol,22);dot(-118,52,17,armCol)
 // feet
 dot(-40,112,34,'#2a2350',16);dot(40,112,34,'#2a2350',16)
 // body
 dot(0,0,108,col,118)
 dot(16,30,60,belly,66);dot(0,0,108,grad(-80,-90,90,110,'#ffffff30','#ffffff00','#00000030'),118)
 arc(0,0,104,-2.5,-1.2,'#ffffffaa',7,114)
 // eyes
 const blink=1-.94*max(bell(t%4.1,3.9,.05),0)
 const lk=o.look?[o.look[0]-x,o.look[1]-y]:[0,40],ln=max(1,hypot(lk[0],lk[1]))
 for(const ex of [-36,36]){
  dot(ex,-34,26,'#ffffff',32*blink)
  if(blink>.3){dot(ex+lk[0]/ln*9,-32+lk[1]/ln*9,13,'#1c1838',15*blink);dot(ex+lk[0]/ln*9+5,-38+lk[1]/ln*9,4,'#fff')}
 }
 // brows
 const browA={happy:.1,curious:-.25,surprised:-.1,worried:.35,thinking:-.3}[mood]??0,browY=mood==='surprised'?-82:-72
 save(-36,browY,browA);rect(-20,-5,40,10,'#1c1838',5);end();save(36,browY,-browA*(mood==='thinking'?-1:1));rect(-20,-5,40,10,'#1c1838',5);end()
 // mouth
 const open=talk*(.5+.5*abs(sin(t*13)))
 if(mood==='surprised'||open>.15)dot(0,22,14+6*open,'#3a1430',10+16*open)
 else if(mood==='worried')arc(0,34,20,pi*1.15,pi*1.85,'#3a1430',6)
 else if(mood==='thinking')line(-14,24,14,18,'#3a1430',6)
 else arc(0,12,22,.2*pi,.8*pi,'#3a1430',6)
 dot(-62,6,12,'#ff8fb1aa',7);dot(62,6,12,'#ff8fb1aa',7)
 end()
}
function title(str,sub,u=1,y=470){headline(str,sub,u,{y})}
function label(x,y,str,u=1,col=lime,size=40){badge(x,y,str,u,col,size)}
function pointer(x,y,tx,ty,str,u=1,col=ice){
 // Label at (x,y) with a line to the target (tx,ty).
 u=sat(u);if(u<=0)return
 save();fade(u);line(tx,ty,mix(tx,x,out_(u)),mix(ty,y,out_(u)),col,4);dot(tx,ty,9,col);end()
 badge(x,y,str,u,col,36)
}
function frozen(alpha=1){
 // The exact frame the learner paused on (only available while answering a question).
 if(!FROZEN||alpha<=0)return
 save();fade(alpha);c.drawImage(FROZEN,0,0,W,H);end()
}
function dim(alpha=.6,col='#05041a'){if(alpha>0){save();fade(alpha);rect(0,0,W,H,col);end()}}
// ---------------------------------------------------------------------------------------------
// Set pieces in the illustrated-explainer look: full-bleed lit worlds, depth layers, glow, rim light.
// ---------------------------------------------------------------------------------------------
const gold='#ffc94d',magenta='#ff4f9a',cyan='#4fd1ff',lilac='#b69cff',teal='#2ee6c5',orange='#ff9a3c',violet='#3a2a8f',deep='#140d3a'
function rgb(col){let h=String(col).replace('#','');if(h.length===3)h=h.split('').map(x=>x+x).join('');const n=parseInt(h.slice(0,6),16)||0;return [n>>16&255,n>>8&255,n&255]}
function tone(col,k){
 // k < 0 darkens toward a saturated violet shadow, k > 0 lightens toward warm light (never grey or black)
 const a=rgb(col),b=k<0?[24,10,58]:[255,247,226],u=sat(abs(k))
 return '#'+a.map((v,i)=>round(mix(v,b[i],u)).toString(16).padStart(2,'0')).join('')
}
function lightAngle(v,d=-2.3){
 // Where the light comes from: an angle in radians, or a direction [dx, dy] (e.g. [-1, -1] = top left).
 if(Array.isArray(v)&&v.length>=2&&isFinite(v[0])&&isFinite(v[1])&&(v[0]||v[1]))return Math.atan2(v[1],v[0])
 return typeof v==='number'&&isFinite(v)?v:d
}
function rimColor(v,d=cyan){
 // Rim light: a colour, false/0 for none, or a strength 0..1 of the default colour.
 if(v===false||v===0||v===null)return null
 if(typeof v==='number'&&isFinite(v))return alpha(d,sat(v))
 return typeof v==='string'?v:d
}
function alpha(col,a){return '#'+rgb(col).map(v=>v.toString(16).padStart(2,'0')).join('')+round(sat(a)*255).toString(16).padStart(2,'0')}
function vignette(k=.6){if(k>0){save();fade(k);rect(0,0,W,H,radial(W/2,H*.48,W*.72,'#05031400','#05031400','#050314cc'));end()}}
const BACKDROPS={
 space:['#100935','#05041f','#100838'],night:['#0b0828','#1d1457','#3a1f74'],dusk:['#1d1160','#5b2a8f','#d84b7a','#ffb25b'],
 dawn:['#22186b','#7b3fa0','#ff7f7a','#ffd38a'],day:['#1f5fd6','#3fa9f5','#9fe3ff'],ocean:['#020b2b','#06305e','#0a6b8f'],
 inside:['#2a0a3d','#6a1452','#b8336a'],lab:['#16103f','#2c1f6e','#3d2c86'],ice:['#0a1d4d','#1f5fa8','#9fe8ff'],fire:['#2a0820','#8a1838','#ff7a3c']
}
function backdrop(t,kind='dusk',o={}){
 // The whole frame: a rich gradient sky/space/sea with stars, glows and a vignette. Draw this first.
 const cols=o.colors||BACKDROPS[kind]||BACKDROPS.dusk,drift=o.drift??t*6
 if(kind==='space'){space(t,drift,o.zoom||1);glow(W*.78,H*.22,700,o.nebula||'#6a2bb8',.35);glow(W*.15,H*.85,820,'#1b4fd6',.3)}
 else rect(-300,-300,W+600,H+600,grad(0,0,0,H,...cols))
 if(kind==='night'||kind==='dusk'||kind==='dawn'||kind==='lab'){
  const R=rnd(311),n=kind==='lab'?60:kind==='night'?260:150
  for(let i=0;i<n;i++){const x=mod(R()*W*1.2-drift*.2*(.3+R()),W*1.1)-W*.05,y=R()**1.6*H*(kind==='night'?.8:.55),s=.6+R()*1.8,tw=.55+.45*sin(t*(1+R()*2)+i)
   if(i%23===0){glow(x,y,18,'#fff2c8',.25*tw);shine(x,y,s*4,cream)}else dot(x,y,s,i%3?'#d8d0ff':'#fff0c8')}
 }
 if(kind==='ocean'){for(let i=0;i<7;i++){const x=W*(.1+.14*i)+60*sin(t*.3+i);save();fade(.08+.04*sin(t*.7+i*2));poly([x-30,-20,x+40,-20,x+260,H,x+80,H],'#bff6ff');end()}}
 if(kind==='inside'){const R=rnd(77);for(let i=0;i<9;i++){const x=R()*W+30*sin(t*.2+i),y=R()*H+20*cos(t*.25+i),r=140+R()*260
  dot(x,y,r,radial(x,y,r,alpha('#ff9ad2',.10+R()*.06),alpha('#ff9ad2',.04),alpha('#ff9ad2',0)))}}
 if(o.sun){const [sx,sy,sr]=o.sun;glow(sx,sy,(sr||120)*6,'#ff8a4c',.45);glow(sx,sy,(sr||120)*3,'#ffd36a',.55)}
 for(const g of o.glows||[])glow(g[0],g[1],g[2],g[3]||'#7d4dff',g[4]??.35)
}
function ridges(t,o={}){
 // Layered mountain silhouettes that slide at different speeds (far = slow). Great for depth and a horizon.
 const y=o.y??820,cols=o.colors||['#663188','#351861','#110836'],speed=o.speed??1,rim=o.rim==null?null:rimColor(o.rim,'#ffc4a8'),seed=o.seed||800
 cols.forEach((col,i)=>{
  const yy=y+i*68,sp=(13+18*i)*speed,hk=k=>rnd((seed*7919+i*104729+k*15485863)|0)(),p=[-400,H+300]
  for(let k=floor((sp*t-240)/120);k*120-sp*t<=W+240;k++){const wx=k*120;p.push(wx-sp*t,yy+hk(k)*82-100*cos(.003*wx+i*1.1))}
  p.push(W+600,H+300);poly(p,col)
  if(rim&&i===0){c.save();c.beginPath();c.moveTo(p[2],p[3]);for(let k=4;k<p.length-2;k+=2)c.lineTo(p[k],p[k+1]);pen(alpha(rim,.55),3);c.restore()}
 })
}
function orb(x,y,r,col,o={}){
 // A lit ball for anything round (atoms, fruit, heads, planets without a map): base colour, hard-edged
 // shadow on the far side, a rim light on the shadow edge and a soft highlight. o.light = where the light comes
 // from (angle in radians or [dx, dy]); o.rim = rim colour, strength 0..1 or false.
 if(r<=0)return
 const a=lightAngle(o.light),lx=cos(a),ly=sin(a),dark=o.shadow||tone(col,-.45),rim=rimColor(o.rim)
 if(o.glow)glow(x,y,r*(1.6+o.glow),o.glowColor||col.slice(0,7),.5)
 save(x,y);el(0,0,r);c.save();c.clip()
 rect(-r,-r,2*r,2*r,dark)
 dot(lx*r*.32,ly*r*.32,r*1.02,radial(lx*r*.5,ly*r*.5,r*1.4,tone(col,.18),col,col))
 if(o.detail)o.detail(r)
 c.restore()
 if(rim)arc(0,0,r*.985,a+pi-.95,a+pi+.95,alpha(rim,.8),max(2,r*.06))
 dot(lx*r*.45,ly*r*.45,r*.16,alpha('#ffffff',.55),r*.1,a+pi/2)
 end()
}
function planet(x,y,r,t,o={}){
 // A planet with a real lit surface map: o.type 'earth' | 'rock' | 'gas' (or 0/1/2), atmosphere halo, rim and optional ring.
 const type={earth:0,rock:1,gas:2}[o.type]??(o.type??0),halo=o.halo||['#4fd1ff','#ff9a3c','#7ff0d0'][type]
 glow(x,y,r*1.5,halo,.35);if(o.ring)ring(x,y,r*1.9,alpha(o.ring===true?'#bfe8ff':o.ring,.55),max(2,r*.03),r*.45,o.tilt||-.25)
 ball(type,x,y,r,(o.spin??.08)*t,o.tilt||0,o.quality||700)
 ring(x,y,r*1.01,alpha(halo,.85),max(2,r*.025))
}
function sunburst(x,y,r,t,u=1,o={}){
 // A sun: halo, corona rays that slowly turn, a hot gradient disk and swirling surface arcs.
 if(u<=0)return
 save(x,y,0,.85+.15*u);fade(u)
 glow(0,0,r*3.3,o.outer||'#fe523c',.9);glow(0,0,r*2.1,o.inner||'#ffcb50',.9)
 const R=rnd(671),n=o.rays??120
 for(let i=0;i<n;i++){const q=R(),v=R(),a=i*tau/n+.05*t,d=(r+18+v*v*r*.9)*(.97+.03*cos(t*3+q*24))
  save(0,0,a);fade(.16+q*.5);poly([-r*.035,-r+r*.035,-r*.004,-d,r*.04,-r+r*.03],grad(0,-d,0,-r,'#ffe68d00','#fff9ce'));end()}
 dot(0,0,r,radial(-r*.28,-r*.3,r*1.55,'#fffad0','#fff23a','#ff9626','#fe5244'))
 for(let i=0;i<30;i++){const a=R()*tau+t*.24;arc(0,0,R()*(r-8),a,a+R()*2.3,'#fff7ab55',R()*r*.03+2)}
 end()
}
function cloud(x,y,s=1,o={}){
 // A puffy cloud: one soft silhouette with a lit top edge and a shaded flat underside. o: {col, lit, shadow, t, seed}
 const col=o.col||'#a98be8',lit=o.lit||'#ffe3f1',sh=o.shadow||tone(col,-.3),t=o.t||0,R=rnd(o.seed||5),puffs=[]
 for(let i=0;i<7;i++){const k=abs(i-3),pr=(70-k*11+R()*18)*(1+.025*sin(t*.8+i));puffs.push([(i-3)*54+R()*16,-pr*.55-R()*22+k*8,pr])}
 const shape=()=>{c.beginPath();for(const [px,py,pr] of puffs){c.moveTo(px+pr,py);c.arc(px,py,pr,0,tau)};c.rect(-190,-40,380,52)}
 save(x,y,0,s);c.beginPath();c.rect(-400,-400,800,414);c.clip()
 shape();c.fillStyle=lit;c.fill()
 c.save();shape();c.clip()
 for(const [px,py,pr] of puffs){dot(px+10,py+18,pr,col)}
 rect(-260,-10,520,30,sh)
 c.restore()
 end()
}
function crystal(x,y,s=1,rot=0,col=lilac,o={}){
 // A low-poly gem/rock shard with a lit face, a shadow face and a bright edge.
 save(x,y,rot,s);const dk=tone(col,-.5),lt=tone(col,.35)
 poly([0,-110,52,-30,36,60,-30,70,-55,-20],dk)
 poly([0,-110,52,-30,10,-10,-55,-20],col)
 poly([0,-110,-55,-20,-20,-40],lt)
 poly([0,-110,52,-30],alpha('#ffffff',.8),3)
 if(o.glow)glow(0,-20,140,col.slice(0,7),o.glow)
 end()
}
function blob(x,y,r,col,t=0,o={}){
 // An organic wobbling shape (cells, bacteria, droplets). Returns nothing; o.edge for the membrane colour.
 const seed=o.seed||1,wob=o.wobble??.07,n=48,R=rnd(seed),ph=[R()*tau,R()*tau,R()*tau]
 c.beginPath()
 for(let i=0;i<=n;i++){const a=i/n*tau,k=1+wob*(sin(3*a+ph[0]+t*.9)*.6+sin(5*a+ph[1]-t*.7)*.3+sin(2*a+ph[2]+t*.5)*.4)
  const px=x+cos(a)*r*k,py=y+sin(a)*r*k*(o.squash||1);i?c.lineTo(px,py):c.moveTo(px,py)}
 c.closePath()
 c.fillStyle=radial(x-r*.3,y-r*.35,r*1.5,tone(col,.25),col,tone(col,-.35));c.fill()
 pen(o.edge||tone(col,.45),max(3,r*.05))
}
function cell(x,y,r,t=0,o={}){
 // A living cell: membrane, cytoplasm, a nucleus and a few organelles drifting inside.
 const col=typeof o.col==='string'?o.col:'#ff6fae',nuc=typeof o.nucleus==='string'?o.nucleus:'#7d4dff',R=rnd(o.seed||9)
 glow(x,y,r*1.4,col.slice(0,7),.25)
 blob(x,y,r,col,t,{seed:o.seed||3,wobble:.05})
 for(let i=0;i<(o.parts??9);i++){const a=R()*tau,d=r*(.35+.45*R()),px=x+cos(a+t*.1)*d,py=y+sin(a+t*.1)*d
  if(i%3===0)dot(px,py,r*.09,tone(col,.4),r*.05,a);else dot(px,py,r*.05,tone(col,-.25))}
 if(o.nucleus!==false)orb(x-r*.1,y+r*.05,r*.32,nuc,{rim:tone(nuc,.5)})
}
function molecule(x,y,atoms,bonds=[],o={}){
 // Ball-and-stick molecule. atoms: [[dx,dy,r,color],...] relative to (x,y); bonds: [[i,j],...].
 save(x,y,o.rot||0,o.scale||1)
 for(const [i,j] of bonds){const a=atoms[i],b=atoms[j];line(a[0],a[1],b[0],b[1],tone('#d8d0ff',-.2),14);line(a[0],a[1],b[0],b[1],'#efeaff',5)}
 for(const a of [...atoms].sort((p,q)=>p[2]-q[2]))orb(a[0],a[1],a[2],a[3]||'#ffffff',{rim:o.rim??alpha(cyan,.9),light:o.light})
 end()
}
function wave(t,x,y,w,amp=60,len=240,col=cyan,o={}){
 // A travelling wave with a soft glow. o.speed in px/s, o.width line width, o.u draws it in from the left.
 const sp=o.speed??180,u=o.u??1,p=[]
 for(let i=0;i<=120;i++){const xx=x+w*i/120;p.push(xx,y+amp*sin((xx-x-sp*t)/len*tau+(o.phase||0)))}
 save();c.shadowColor=col;c.shadowBlur=o.glow??24;curve(p,col,o.width||7,u);end()
}
function beam(x1,y1,x2,y2,w,col='#fff2b0',u=1){
 // A shaft of light widening from (x1,y1) to (x2,y2).
 if(u<=0)return
 const a=atan2(y2-y1,x2-x1),nx=-sin(a),ny=cos(a),ex=mix(x1,x2,u),ey=mix(y1,y2,u)
 save();c.globalCompositeOperation='lighter';fade(.55)
 poly([x1+nx*w*.15,y1+ny*w*.15,ex+nx*w/2,ey+ny*w/2,ex-nx*w/2,ey-ny*w/2,x1-nx*w*.15,y1-ny*w*.15],grad(x1,y1,ex,ey,alpha(col,.9),alpha(col,0)))
 end();glow(x1,y1,w*.6,col.slice(0,7),.6)
}
function particles(t,o={}){
 // Drifting specks for air, dust, snow, sparks or plankton. o: {seed, n, x, y, w, h, colors, vx, vy, size, twinkle}
 const R=rnd(o.seed||21),n=o.n??80,x=o.x??0,y=o.y??0,w=o.w??W,h=o.h??H,cols=o.colors||['#fff2c8','#bfe8ff','#ffb3d9'],vx=o.vx??8,vy=o.vy??-14,sz=o.size??3
 for(let i=0;i<n;i++){const d=.4+R()*.6,px=x+mod(R()*w+vx*t*d,w),py=y+mod(R()*h+vy*t*d,h),s=sz*d*(o.twinkle===false?1:.6+.4*sin(t*3+i))
  if(i%11===0&&s>1.5){glow(px,py,s*6,'#fff2c8',.25)}dot(px,py,s,cols[i%cols.length])}
}
function cutaway(x,y,r,t,layers,o={}){
 // A sphere cut open: the left half is the outside (o.outside(r) or a planet map), the right half shows
 // nested layers [[fraction, color], ...] from the outside in, with a glowing core.
 save(x,y,o.rot||0)
 if(o.outside){c.save();c.beginPath();c.rect(-r-4,-r-4,r+4,2*r+8);c.clip();o.outside(r);c.restore()}
 else{c.save();c.beginPath();c.rect(-r-4,-r-4,r+4,2*r+8);c.clip();ball(o.type??0,0,0,r,(o.spin??.08)*t,0,600);c.restore()}
 c.save();c.beginPath();c.rect(0,-r-4,r+4,2*r+8);c.clip()
 for(const [f,col] of layers){dot(0,0,r*f,radial(-r*f*.2,0,r*f*1.2,tone(col,.25),col,tone(col,-.3)))}
 const core=layers[layers.length-1];glow(0,0,r*core[0]*1.6,core[1].slice(0,7),.6)
 c.restore()
 line(0,-r,0,r,alpha('#fff6dc',.9),4)
 if(rimColor(o.rim))ring(0,0,r,alpha(rimColor(o.rim),.8),4)
 end()
}
function headline(str,sub,u=1,o={}){
 // A big bold UPPERCASE title with an optional pill underneath (like a chapter card). o: {x, y, size, color, subColor, width}
 u=sat(u);if(u<=0)return
 const x=o.x??W/2,y=o.y??400,maxW=o.width??(min(x,W-x)*2-120)
 c.font='900 100px "Montserrat",Arial,sans-serif'
 const size=min(o.size??110,100*maxW/max(1,c.measureText(String(str).toUpperCase()).width))
 save(0,(1-easeOutBack(u))*30);fade(u);c.shadowColor='#0b0626aa';c.shadowBlur=size*.3
 text(String(str).toUpperCase(),x,y,size,o.color||'#fff8e8','center',900)
 end()
 if(sub)badge(x,y+size*.62,String(sub).toUpperCase(),sat(u*1.3-.3),o.subColor||lime,40)
}
function factoid(x,y,name,detail,u=1,col=lime,o={}){
 // A name card beside a subject: NAME in big caps, one detail line, a thin rule with two dots.
 u=sat(u);if(u<=0)return
 const size=o.size??86,align=o.align||'left',w=o.width??420,sx=align==='left'?x:x-w
 save(0,(1-out(u))*14);fade(u);c.shadowColor='#0b0626cc';c.shadowBlur=size*.35
 text(String(name).toUpperCase(),x,y,size,'#fff8e8',align,900)
 if(detail)text(detail,x,y+size*.62,size*.44,o.detailColor||'#e9e2ff',align,700)
 c.shadowBlur=0
 const ly=y+size*(detail?1.02:.5)
 line(sx,ly,sx+w*out(u),ly,col,3);dot(sx,ly,6,col);dot(sx+w*out(u),ly,6,col)
 end()
}
function shadowOn(x,y,rx,ry=rx*.18,k=.45){dot(x,y,rx,alpha('#0b0626',k),ry)}
function push(t,i,j,from=1,to=1.08){
 // A slow camera push-in across a shot that runs from line i to line j: camera(cx, cy, push(t, 0, 3)).
 return mix(from,to,S(cue(i),j>=LINES.length?DURATION:cue(j),t))
}
// ---------------------------------------------------------------------------------------------
// Narration timing: LINES[i] = {text,start,end} in seconds, DURATION = segment length.
// ---------------------------------------------------------------------------------------------
let LINES=[],DURATION=1,FROZEN=null,STYLE={}
const cue=i=>i<0?0:i<LINES.length?LINES[i].start:DURATION
const cueEnd=i=>i<0?0:i<LINES.length?LINES[i].end:DURATION
const dur=i=>max(.3,cueEnd(i)-cue(i))
const since=(i,t)=>t-cue(i)
const lineAt=t=>{let k=0;for(let i=0;i<LINES.length;i++)if(t>=LINES[i].start)k=i;return k}
const during=(t,i,fadeIn=.4,fadeOut=.4)=>ramp(t,cue(i),cue(i)+fadeIn,cue(i+1)-fadeOut,cue(i+1))
const appear=(t,i,d=.6,offset=0)=>S(cue(i)+offset,cue(i)+offset+d,t)
// a scene shown from line i until line j starts; it fades out over the next scene's fade-in (a crossfade, no dark gap)
const between=(t,i,j,fadeIn=.5,fadeOut=.5)=>(i<=0?1:S(cue(i),cue(i)+fadeIn,t))*(j>=LINES.length?1:S(cue(j)+fadeOut,cue(j),t))
// ---------------------------------------------------------------------------------------------
// Harness: compile scene code and draw frames.
// ---------------------------------------------------------------------------------------------
const VTMA={
 draw:null,error:null,
 load(code,spec,frameURL){
  LINES=(spec&&spec.lines)||[];DURATION=(spec&&spec.duration)||1;STYLE=(spec&&spec.style)||{}
  this.error=null;this.draw=null
  const done=()=>{try{
    const fn=new Function(code+'\n;return typeof draw==="function"?draw:null;')
    const d=fn();if(!d)throw Error('Scene code must define function draw(t)')
    this.draw=d;return {ok:true}
   }catch(e){this.error=String(e&&e.stack||e);return {ok:false,error:this.error}}}
  const fonts=document.fonts&&document.fonts.load?Promise.all([600,700,800,900].map(w=>document.fonts.load(w+' 40px "Montserrat"'))).catch(()=>null):Promise.resolve()
  if(frameURL){return fonts.then(()=>new Promise(res=>{const img=new Image();img.onload=()=>{FROZEN=img;res(done())};img.onerror=()=>{FROZEN=null;res(done())};img.src=frameURL}))}
  FROZEN=null;return fonts.then(done)
 },
 render(t){
  if(!this.draw){rect(0,0,W,H,ink);return {ok:false,error:this.error||'not loaded'}}
  try{c.save();c.globalAlpha=1;rect(0,0,W,H,ink);this.draw(sat(t,0,DURATION-1e-6));c.restore();grain();return {ok:true}}
  catch(e){c=movie.getContext('2d',{alpha:false,willReadFrequently:true});if(c.reset)c.reset();else{c.setTransform(1,0,0,1,0,0);c.globalAlpha=1}
   return {ok:false,error:String(e&&e.stack||e)}}
 },
 layout(t){
  // Readability problems a viewer would notice: text over text, text off the frame, text under the captions.
  const b=TEXTS=[];let r;try{r=this.render(t)}finally{TEXTS=null}
  if(!r.ok)return {ok:false,issues:[]}
  const issues=[],q=s=>JSON.stringify(s.length>40?s.slice(0,40)+'…':s)
  for(let i=0;i<b.length;i++)for(let j=i+1;j<b.length;j++){
   const p=b[i],o=b[j];if(p.s===o.s&&abs(p.x0-o.x0)<8&&abs(p.y0-o.y0)<8)continue  // the same text drawn twice (shadow, glow)
   const ix=Math.min(p.x1,o.x1)-Math.max(p.x0,o.x0),iy=Math.min(p.y1,o.y1)-Math.max(p.y0,o.y0)
   if(ix>0&&iy>0&&ix*iy>.15*Math.min((p.x1-p.x0)*(p.y1-p.y0),(o.x1-o.x0)*(o.y1-o.y0)))issues.push(q(p.s)+' overlaps '+q(o.s))
  }
  const words=[...new Set(b.map(p=>p.s))].join(' ').split(/\s+/).filter(Boolean).length
  if(words>18)issues.push(words+' words of text on screen at once: let the picture explain and keep one or two short labels')
  for(const s of new Set(b.filter(p=>p.px<25).map(p=>q(p.s))))issues.push(s+' is too small to read (under 25 px)')
  for(const p of b){
   if(p.x0<-6||p.x1>W+6||p.y0<-6||p.y1>H+6)issues.push(q(p.s)+' runs off the frame')
   else if(p.y1>H-120&&p.x1>W*.15&&p.x0<W*.85)issues.push(q(p.s)+' sits in the caption strip at the bottom')
  }
  return {ok:true,issues}
 },
 stats(){
  // Cheap check that a frame is not blank: variance of a downsampled copy.
  const s=layer(64,36),d=s.getContext('2d');d.drawImage(movie,0,0,64,36);const px=d.getImageData(0,0,64,36).data
  let m=0,v=0,n=px.length/4;for(let i=0;i<px.length;i+=4)m+=(px[i]+px[i+1]+px[i+2])/3;m/=n
  for(let i=0;i<px.length;i+=4){const g=(px[i]+px[i+1]+px[i+2])/3-m;v+=g*g}
  return {mean:m,std:sqrt(v/n)}
 }
}
window.VTMA=VTMA
