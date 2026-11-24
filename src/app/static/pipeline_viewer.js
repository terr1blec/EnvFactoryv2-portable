(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const colors={planner:'#ad884b',environment:'#59836d',task:'#597fa2',reward:'#8d739d',lifecycle:'#667e98'};
  const typeColors={Agent:'#7162a3',Host:'#9b6a28',Data:'#287e79'};
  const typeBadge=type=>`<span class="type-badge type-${type.toLowerCase()}">${esc(type)}</span>`;
  const ioList=items=>`<ul>${items.map(item=>`<li><strong>${esc(item.key)}:</strong> ${esc(item.value)}</li>`).join('')}</ul>`;
  let model,phase='initial',selected=null;
  const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)');
  const STEP_DURATION=3600;
  let playing=false,playbackFrame=null,stepStarted=0,stepProgress=0;
  const atEnd=()=>phase===model.phases.at(-1).id&&selected===current().walkthrough.at(-1);
  const motion=()=>reducedMotion.matches?'instant':'smooth';
  function fade(element,slide=false){
    if(reducedMotion.matches||!element.animate)return;
    element.getAnimations().forEach(animation=>animation.cancel());
    element.animate([{opacity:.45,transform:slide?'translateY(5px)':'none'},{opacity:1,transform:'none'}],{duration:260,easing:'cubic-bezier(.2,.7,.3,1)'});
  }
  function reveal(id,focus=false){
    const target=element(id);if(!target)return;
    if(focus)target.focus({preventScroll:true});
    target.scrollIntoView({block:'nearest',inline:'nearest',behavior:motion()});
  }
  function playbackControls(){
    $('autoplay').disabled=!model;
    $('autoplay').setAttribute('aria-pressed',String(playing));
    $('autoplay').setAttribute('aria-label',playing?'Pause walkthrough':model&&atEnd()?'Replay walkthrough':'Play walkthrough');
    $('autoplay').querySelector('.play-icon').textContent=playing?'Ⅱ':'▶';
    $('autoplay').querySelector('.play-label').textContent=playing?'Pause':model&&atEnd()?'Replay':'Play';
    document.body.classList.toggle('is-playing',playing);
  }
  function pause(){
    playing=false;cancelAnimationFrame(playbackFrame);playbackFrame=null;stepProgress=0;
    $('playback-progress').style.transform='scaleX(0)';playbackControls();
  }
  function tick(now){
    if(!playing)return;
    stepProgress=Math.min(1,(now-stepStarted)/(STEP_DURATION/Number($('playback-speed').value)));
    $('playback-progress').style.transform=`scaleX(${stepProgress})`;
    if(stepProgress>=1){
      walk(1,true);stepStarted=now;stepProgress=0;
      if(atEnd()){pause();return;}
    }
    playbackFrame=requestAnimationFrame(tick);
  }
  function play(){
    if(!model)return;
    playing=true;
    if(atEnd())switchPhase(model.phases[0].id,true,model.phases[0].walkthrough[0]);
    else if(!current().walkthrough.includes(selected))select(current().walkthrough[0]);
    playbackControls();reveal(selected);stepStarted=performance.now();stepProgress=0;
    playbackFrame=requestAnimationFrame(tick);
  }
  const get=id=>model.nodes.find(node=>node.id===id);
  const current=()=>model.phases.find(item=>item.id===phase);
  const edges=()=>model.edges.filter(edge=>edge.phases.includes(phase));
  const element=id=>Array.from(document.querySelectorAll('[data-node]')).find(node=>node.dataset.node===id);
  const visible=id=>!!element(id)&&!element(id).closest('[hidden]');
  function url() {const link=new URL(location.href);link.searchParams.set('phase',phase);link.hash=selected||'';history[playing?'replaceState':'pushState'](null,'',link.pathname+link.search+link.hash);}
  function button(id) {
    const node=get(id),reason=node.hint||(id==='reviews/route'?'Design / Propose':'');
    return `<button type="button" class="node ${node.kind} block-${node.type.toLowerCase()}" data-node="${id}" data-type="${node.type}" aria-pressed="false" style="--accent:${typeColors[node.type]}"><span class="node-label">${esc(node.label)}${reason?`<small class="repair-reason">${esc(reason)}</small>`:''}</span>${typeBadge(node.type)}</button>`;
  }
  const fill=(id,nodes)=>$(id).innerHTML=nodes.map(button).join('');
  function render(restore=null) {
    $('phase-tabs').innerHTML=model.phases.map((item,index)=>`<button type="button" role="tab" id="phase-${item.id}" data-phase="${item.id}" class="phase-tab" aria-selected="${phase===item.id}" aria-controls="diagram" tabindex="${phase===item.id?0:-1}"><span class="phase-index">0${index+1}</span><span><strong>${item.label}</strong><small>${item.caption}</small></span></button>`).join('');
    const steps=[['World',current().setup[0]],['Task','querygen/design'],['Reviews','querygen/review'],['Difficulty','querygen/difficulty'],['Task evolve','taskevo/redesign'],['Grader','gradegen/contrast'],['Final state','lifecycle/final'],...(phase==='final'?[['Evolve','envevo/critique']]:[])];
    $('phase-timeline').innerHTML=steps.map(([label,id],index)=>`${index?'<span class="timeline-arrow" aria-hidden="true">→</span>':''}<button type="button" class="timeline-step" data-jump="${id}"><span>${index+1}</span>${label}</button>`).join('');
    fill('planner-steps',phase==='initial'?['scengen/plan','scengen/seed']:['scengen/advance']);
    $('planner-caption').textContent=phase==='initial'?'Plan + Seed':'Advance';
    $('world-title').textContent=phase==='initial'?'Build environments':'Previous outcome';
    if(phase==='initial') {
      $('world-body').innerHTML=button('ecosystem/plan')+`<div class="component-box"><h3>EnvGen</h3><div class="vertical-flow">${['envgen/research','envgen/draft','envgen/code','envgen/admit'].map(button).join('')}</div></div>`;
    } else fill('world-body',['lifecycle/previous']);
    fill('world-milestone',phase==='initial'?['milestone/environment']:[]);
    $('world-milestone').hidden=phase!=='initial';
    fill('querygen-nodes',['querygen/design','querygen/propose','querygen/execute']);
    fill('querygen-reviews',['querygen/review','querygen/backward','querygen/forward']);
    fill('review-results',['reviews/pass','reviews/route']);
    fill('difficulty-node',['querygen/difficulty']);
    fill('difficulty-bands',['difficulty/easy','difficulty/medium','difficulty/hard']);
    fill('task-loop',['taskevo/redesign','taskevo/build','taskevo/witness']);fill('task-outcomes',['taskevo/child','taskevo/parent']);fill('task-milestone',['milestone/task']);
    fill('gradegen-nodes',['gradegen/contrast','gradegen/grade','gradegen/audit','gradegen/qualify']);
    fill('reward-milestone',['milestone/reward']);fill('grade-fallback',['gradegen/unqualified']);
    $('library-note').hidden=phase!=='initial';
    $('environment-evolution').hidden=phase!=='final';
    fill('env-critique',['envevo/critique']);fill('env-defects',['envevo/repair','envevo/clarify','envevo/extend','envevo/request']);
    fill('env-complexity',['envevo/decompose']);fill('env-unchanged',['envevo/unchanged']);fill('env-validation',['envevo/validate']);
    fill('library-outcomes',['milestone/evolved','milestone/library-kept','milestone/requested']);
    fill('lifecycle-nodes',['lifecycle/commit','lifecycle/final',...current().ending]);
    $('end-caption').textContent=phase==='final'?'LIFECYCLE OUTCOME · SAVED EVIDENCE FEEDS ENVGEN':'CARRY STATE TO THE NEXT PHASE';
    $('diagram').setAttribute('aria-labelledby','phase-'+phase);
    select(restore&&visible(restore)?restore:null,false);
  }
  function select(id,navigate=true) {
    if(!model)return;
    const changed=selected!==id,wasOverview=document.querySelector('.workspace').classList.contains('overview');
    selected=id;
    const node=id?get(id):null;
    document.querySelector('.workspace').classList.toggle('overview',!node);$('selection').hidden=!node;
    if(navigate)url();
    const related=new Set();edges().forEach(edge=>{if(edge.source===id)related.add(edge.target);if(edge.target===id)related.add(edge.source);});
    document.querySelectorAll('[data-node]').forEach(button=>{
      const own=button.dataset.node;button.classList.toggle('selected',own===id);button.classList.toggle('related',related.has(own));button.classList.toggle('faded',!!id&&own!==id&&!related.has(own));button.setAttribute('aria-pressed',String(own===id));
    });
    $('diagram').classList.toggle('tracing',!!id);
    const index=current().walkthrough.indexOf(id);
    $('position').textContent=index>=0?`${String(index+1).padStart(2,'0')} / ${current().walkthrough.length}`:id?'Branch':'Explore';
    $('previous').disabled=index<=0;
    const branchNext=node?.next||['difficulty/easy','difficulty/medium','difficulty/hard'].includes(id);
    $('next').disabled=(!!id&&index<0&&!branchNext)||(index===current().walkthrough.length-1&&id!=='lifecycle/next');
    document.querySelectorAll('[data-jump]').forEach(button=>button.classList.toggle('active',button.dataset.jump===id));
    if(node){
      $('selection').style.setProperty('--accent',typeColors[node.type]);
      $('selection').innerHTML=`${typeBadge(node.type)}<h2>${esc(node.label)}</h2><section class="description role"><h3>Role</h3><p>${esc(node.role)}</p></section><section class="description io"><h3>IN</h3>${ioList(node.input)}</section><section class="description io"><h3>OUT</h3>${ioList(node.output)}</section>${(node.returns||node.routes)?`<div class="return-options"><span>${esc(node.route_label||'ON REJECTION')}</span>${(node.returns||node.routes).map(route=>`<button type="button" data-jump="${route.target}"><strong>↶ ${esc(get(route.target).label)}</strong><small>${esc(route.when)}</small></button>`).join('')}</div>`:''}<button type="button" class="reset-selection" data-reset>Clear selection</button>`;
    }
    if(node&&changed)fade($('selection'),true);
    if(wasOverview!==!node)fade($('diagram'));
    playbackControls();drawEdges();
  }
  function drawEdges() {
    if(!model)return;
    const board=$('diagram'),svg=$('connections'),bounds=board.getBoundingClientRect();
    svg.style.height='0px';
    const width=Math.max(board.clientWidth,board.querySelector('.lanes').offsetWidth+50),height=board.scrollHeight;
    svg.setAttribute('viewBox',`0 0 ${width} ${height}`);svg.style.width=width+'px';svg.style.height=height+'px';
    const rectOf=node=>{const r=node.getBoundingClientRect();return {left:r.left-bounds.left+board.scrollLeft,top:r.top-bounds.top+board.scrollTop,width:r.width,height:r.height};};
    const positions=new Map(Array.from(board.querySelectorAll('[data-node]'),node=>[node.dataset.node,rectOf(node)]));
    positions.set('@reviews',rectOf($('querygen-reviews')));
    const world=rectOf(board.querySelector('.lane.environment'));
    const task=rectOf(board.querySelector('.lane.task'));
    const reward=rectOf(board.querySelector('.lane.reward'));
    const endRow=rectOf(board.querySelector('.phase-end'));
    const planner=rectOf(board.querySelector('.planner'));
    const port=(r,side,target=false)=>{
      const gap=target?2:1;
      return {x:r.left+(side==='left'?-gap:side==='right'?r.width+gap:r.width/2),y:r.top+(side==='top'?-gap:side==='bottom'?r.height+gap:r.height/2)};
    };
    const xy=(x,y)=>({x,y});
    const n=value=>Math.round(value*100)/100;
    const coordinate=p=>`${n(p.x)} ${n(p.y)}`;
    // One routing style: straight segments with small, rounded elbows.
    function rounded(points) {
      const clean=points.filter((p,i)=>!i||Math.hypot(p.x-points[i-1].x,p.y-points[i-1].y)>.2);
      for(let i=clean.length-2;i>0;i--){const a=clean[i-1],b=clean[i],c=clean[i+1];if((a.x===b.x&&b.x===c.x)||(a.y===b.y&&b.y===c.y))clean.splice(i,1);}
      if(clean.length<2)return '';
      let path=`M ${coordinate(clean[0])}`;
      for(let i=1;i<clean.length-1;i++){
        const a=clean[i-1],b=clean[i],c=clean[i+1],ab=Math.hypot(b.x-a.x,b.y-a.y),bc=Math.hypot(c.x-b.x,c.y-b.y);
        const radius=Math.min(6,ab/2,bc/2);
        const before=xy(b.x+(a.x-b.x)*radius/ab,b.y+(a.y-b.y)*radius/ab);
        const after=xy(b.x+(c.x-b.x)*radius/bc,b.y+(c.y-b.y)*radius/bc);
        path+=` L ${coordinate(before)} Q ${coordinate(b)} ${coordinate(after)}`;
      }
      return path+` L ${coordinate(clean[clean.length-1])}`;
    }
    const phaseEdges=edges().filter(edge=>!edge.detail||edge.source===selected||edge.target===selected);
    // Share one port per outcome, directly under the three reviewers.
    const outcomeKinds=['rejection','review_pass'];
    const rendered=phaseEdges.filter(edge=>!(outcomeKinds.includes(edge.kind)&&edge.source.startsWith('querygen/')));
    for(const kind of outcomeKinds){
      const grouped=phaseEdges.filter(edge=>edge.kind===kind&&edge.source.startsWith('querygen/'));
      if(grouped.length)rendered.push({...grouped[0],source:'@reviews',sources:grouped.map(edge=>edge.source)});
    }
    const paths=rendered.map(edge=>{
      const a=positions.get(edge.source),b=positions.get(edge.target);if(!a||!b)return '';
      let start=port(a,'bottom'),end=port(b,'top',true),points;
      const sources=edge.sources||[edge.source];
      const feedback=['evolution','repair','rejection','repair_owner','review_return','repeat','fallback','budget_exit','diagnostic'].includes(edge.kind);
      if(edge.kind==='planner_flow'){
        start=port(a,'right');end=port(b,'left',true);points=[start,end];
      }else if(edge.kind==='library_input'){
        start=port(a,'left');end=port(b,'top',true);const rail=12,above=planner.top-19;
        points=[start,xy(rail,start.y),xy(rail,above),xy(end.x,above),end];
      }else if(edge.kind==='seed_input'){
        // Keep the environment dependency outside the task and reviewer tracks.
        start=port(a,'left');end=port(b,'top',true);
        const rail=6,above=planner.top-11;
        points=[start,xy(rail,start.y),xy(rail,above),xy(end.x,above),end];
      }else if(edge.kind==='advance_input'){
        start=port(a,'right');end=port(b,'bottom',true);end.x=b.left+b.width*.15;
        const rail=world.left+world.width+6,y=planner.top+planner.height+15;
        points=[start,xy(rail,start.y),xy(rail,y),xy(end.x,y),end];
      }else if(edge.kind==='world_input'){
        if(edge.source.startsWith('scengen/')){
          end=port(b,'top',true);if(edge.source==='scengen/seed')end.x+=b.width*.2;
          const y=planner.top+planner.height+15;
          points=[start,xy(start.x,y),xy(end.x,y),end];
        }else{
          start=port(a,'right');end=port(b,'left',true);
          const rail=world.left+world.width+6;
          points=[start,xy(rail,start.y),xy(rail,end.y),end];
        }
      }else if(edge.kind==='plan'){
        if(edge.target==='querygen/design')points=[start,xy(start.x,end.y-12),xy(end.x,end.y-12),end];
        else{
          start=port(a,'left');end=port(b,phase==='initial'?'top':'left',true);
          const rail=10;
          points=phase==='initial'?[start,xy(rail,start.y),xy(rail,end.y-14),xy(end.x,end.y-14),end]:[start,xy(rail,start.y),xy(rail,end.y),end];
        }
      }else if(edge.kind==='handoff'){
        start=port(a,'right');end=port(b,'left',true);
        const rail=task.left+task.width+(reward.left-task.left-task.width)*.7;
        points=[start,xy(rail,start.y),xy(rail,end.y),end];
      }else if(edge.source==='@reviews'){
        start=port(a,'bottom');
        const y=(start.y+end.y)/2;
        points=[start,xy(start.x,y),xy(end.x,y),end];
      }else if(edge.kind==='review_return'){
        start=port(a,'right');end=port(b,'right',true);
        start.y+=edge.target==='querygen/design'?-4:4;
        const rail=task.left+task.width+(edge.target==='querygen/design'?14:21);
        points=[start,xy(rail,start.y),xy(rail,end.y),end];
      }else if(edge.source==='reviews/pass'){
        const y=(start.y+end.y)/2;
        points=[start,xy(start.x,y),xy(end.x,y),end];
      }else if(edge.kind==='repeat'){
        start=port(a,'left');end=port(b,'left',true);
        const rail=task.left-7;points=[start,xy(rail,start.y),xy(rail,end.y),end];
      }else if(edge.kind==='budget_exit'||edge.source==='difficulty/hard'){
        start=port(a,'right');end=port(b,'right',true);
        const rail=task.left+task.width-4;points=[start,xy(rail,start.y),xy(rail,end.y),end];
      }else if(edge.kind==='fallback'&&edge.source.startsWith('taskevo/')&&edge.source!=='taskevo/witness'){
        start=port(a,'left');end=port(b,'left',true);
        const rail=task.left+5;points=[start,xy(rail,start.y),xy(rail,end.y),end];
      }else if(edge.kind==='env_action'){
        const y=positions.get('envevo/critique').top+positions.get('envevo/critique').height+14;
        points=[start,xy(start.x,y),xy(end.x,y),end];
      }else if(edge.kind==='env_validate'){
        const y=b.top-12;points=[start,xy(start.x,y),xy(end.x,y),end];
      }else if(edge.kind==='env_request'){
        start=port(a,'bottom');end=port(b,'right',true);const rail=width-5,y=start.y+7;
        points=[start,xy(start.x,y),xy(rail,y),xy(rail,end.y),end];
      }else if(edge.kind==='env_unchanged'){
        start=port(a,'bottom');end=port(b,'top',true);const rail=width-12,y=b.top-12;
        points=[start,xy(start.x,start.y+12),xy(rail,start.y+12),xy(rail,y),xy(end.x,y),end];
      }else if(edge.kind==='repair'){
        start=port(a,'right');end=port(b,'right',true);
        const rail=Math.max(start.x,end.x)+7;points=[start,xy(rail,start.y),xy(rail,end.y),end];
      }else if(edge.source==='milestone/reward'||edge.kind==='diagnostic'){
        const rail=endRow.top-14;points=[start,xy(start.x,rail),xy(end.x,rail),end];
      }else if(edge.target==='envevo/critique'){
        const y=endRow.top+endRow.height+12;points=[start,xy(start.x,y),xy(end.x,y),end];
      }else if((edge.source.startsWith('lifecycle/')||edge.source==='envevo/critique')&&Math.abs(a.top-b.top)<5){
        start=port(a,'right');end=port(b,'left',true);points=[start,end];
      }
      if(!points){const y=(start.y+end.y)/2;points=[start,xy(start.x,y),xy(end.x,y),end];}
      const active=selected&&(sources.includes(selected)||edge.target===selected);
      const color=active?colors[get(selected).group]:['accept','review_pass'].includes(edge.kind)?'#7ba68a':feedback?'#b98269':'#9aafc2';
      const opacity=selected?(active?1:.16):feedback ? .82 : 1;
      const marker=active?'selected':['accept','review_pass'].includes(edge.kind)?'accept':feedback?'feedback':'flow';
      return `<g class="edge ${active?'active':''}" data-source="${edge.source}" data-sources="${sources.join(' ')}" data-target="${edge.target}"><path d="${rounded(points)}" fill="none" stroke="${color}" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round" opacity="${opacity}" ${feedback?'stroke-dasharray="3 4"':''} marker-end="url(#arrow-${marker})"/>${playing&&edge.target===selected?`<path class="edge-travel" d="${rounded(points)}" pathLength="1" fill="none" stroke="${color}" stroke-width="2.4" stroke-linecap="round"/>`:''}</g>`;
    }).join('');
    svg.innerHTML=`<defs>${[['flow','#9aafc2'],['feedback','#b98269'],['accept','#7ba68a'],['selected',selected?colors[get(selected).group]:'#597fa2']].map(([id,color])=>`<marker id="arrow-${id}" markerWidth="4.5" markerHeight="4" refX="4.3" refY="2" orient="auto"><path d="M0 0 L4.3 2 L0 4 Z" fill="${color}"/></marker>`).join('')}</defs>${paths}`;
  }
  function switchPhase(id,navigate=true,restore=null){phase=model.phases.some(item=>item.id===id)?id:'initial';render(restore);if(navigate){url();if(!playing)$('phase-tabs').scrollIntoView({block:'nearest',behavior:motion()});}$('diagram').scrollLeft=0;fade($('diagram'));}
  document.addEventListener('click',event=>{
    const phaseButton=event.target.closest('[data-phase]');if(phaseButton){pause();switchPhase(phaseButton.dataset.phase);return;}
    const step=event.target.closest('[data-node],[data-jump]');
    if(step){pause();const id=step.dataset.node||step.dataset.jump;if(id==='lifecycle/next'){switchPhase(phase==='initial'?'intermediate':'final',true,'lifecycle/previous');return;}select(id);if(step.dataset.jump)reveal(id);return;}
    if(event.target.closest('[data-reset]')){pause();select(null);}
  });
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&playing){pause();return;}
    if(!event.target.matches('[data-phase]')||!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
    event.preventDefault();pause();const index=model.phases.findIndex(item=>item.id===phase);
    const next=event.key==='Home'?0:event.key==='End'?2:(index+(event.key==='ArrowRight'?1:2))%3;
    switchPhase(model.phases[next].id);document.querySelector(`[data-phase="${phase}"]`).focus();
  });
  $('reset-view').addEventListener('click',()=>{pause();select(null);});
  function walk(delta,automatic=false){
    if(!model)return;
    let id;if(delta>0&&get(selected)?.next)id=get(selected).next;
    else if(delta>0&&['difficulty/easy','difficulty/medium'].includes(selected))id='taskevo/redesign';
    else if(delta>0&&selected==='difficulty/hard')id='milestone/task';
    else if(delta>0&&selected==='lifecycle/next'){switchPhase(phase==='initial'?'intermediate':'final',true,'lifecycle/previous');reveal(selected,!automatic);return;}
    else{const steps=current().walkthrough,index=steps.indexOf(selected);id=steps[Math.min(steps.length-1,Math.max(0,index+delta))];}
    select(id);reveal(id,!automatic);
  }
  $('previous').addEventListener('click',()=>{pause();walk(-1);});
  $('next').addEventListener('click',()=>{pause();walk(1);});
  $('autoplay').addEventListener('click',()=>playing?pause():play());
  $('playback-speed').addEventListener('change',()=>{stepStarted=performance.now();stepProgress=0;});
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&playing)pause();});
  window.addEventListener('resize',drawEdges);
  function restoreRoute(){pause();if(model)switchPhase(new URL(location.href).searchParams.get('phase')||'initial',false,location.hash.slice(1));}
  window.addEventListener('popstate',restoreRoute);window.addEventListener('hashchange',restoreRoute);
  async function load(){try{const response=await fetch(document.body.dataset.modelUrl);if(!response.ok)throw new Error('Could not load the workflow. Refresh to retry.');model=await response.json();restoreRoute();}catch(error){$('load-error').textContent=error.message;$('load-error').hidden=false;}}
  playbackControls();load();
})();
