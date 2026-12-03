(()=>{
'use strict';
const root=document.getElementById('device');if(!root)return;
const $=s=>root.querySelector(s),$$=s=>Array.from(root.querySelectorAll(s));
const make=(tag,cls,txt)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(txt!==undefined)n.textContent=txt;return n};
const TODAY='2026-11-12',timePad=n=>String(n).padStart(2,'0');
const isoDate=d=>d.getFullYear()+'-'+timePad(d.getMonth()+1)+'-'+timePad(d.getDate());
const dayDate=date=>new Date(date+'T12:00:00');
const dayAdd=(date,n)=>{const d=dayDate(date);d.setDate(d.getDate()+n);return isoDate(d)};
const weekdays=['日','一','二','三','四','五','六'];
const dateLabel=date=>{const d=dayDate(date);return `${d.getMonth()+1}月${d.getDate()}日 · 周${weekdays[d.getDay()]}`};
const foodDefs={
  chicken:{name:'鸡肉米饭与蔬菜',kcal:[560,740],carbon:[1.4,2.5]},
  tofu:{name:'豆腐蔬菜饭',kcal:[450,630],carbon:[.8,1.5]},
  beef:{name:'牛肉盖饭',kcal:[650,850],carbon:[3,5.1]},
  salad:{name:'沙拉和鸡蛋',kcal:[260,440],carbon:[.6,1.2]}
};
const modes={metro:'地铁',bus:'公交',car:'打车',walk:'步行/骑行'};
const emission={metro:.06,bus:.08,car:.22,walk:0};
let st;
function initState(){return{
  selected:TODAY,calendarYear:2026,calendarMonth:10,calendarMode:'month',reportDate:TODAY,reportTab:'daily',
  sleep:6,stress:4,focusCompleted:0,agentApplied:false,planDismissed:false,lunchDismissed:false,
  settings:{proactive:true,healthNudge:true,carbonNudge:true,health:true,carbon:true,weekly:true},
  meals:[{id:'breakfast',date:TODAY,time:'08:10',meal:'早餐',name:'鸡蛋、燕麦和牛奶',kcal:[390,490],carbon:[.7,1.1],photo:null}],
  exercises:[{id:'walk',date:TODAY,time:'11:50',type:'步行',minutes:20}],
  trips:[{date:TODAY,time:'11:15',mode:'metro',km:6,carbon:.36}],
  events:[{id:'course',date:TODAY,title:'结构工程课程',start:'09:00',end:'10:40',fixed:true},
    {id:'discussion',date:TODAY,title:'小组讨论',start:'15:00',end:'16:00',fixed:true},
    {id:'lab',date:'2026-11-14',title:'实验室讨论',start:'10:00',end:'12:00',fixed:false},
    {id:'review',date:'2026-11-20',title:'课程汇报',start:'14:00',end:'15:30',fixed:false},
    {id:'dec',date:'2026-12-03',title:'项目会议',start:'16:00',end:'17:00',fixed:false}],
  tasks:[{id:'paper',date:TODAY,title:'论文初稿',time:'14:30',minutes:90,done:false},
    {id:'email',date:TODAY,title:'回复导师邮件',time:'18:00',minutes:20,done:false},
    {id:'read',date:'2026-11-13',title:'阅读两篇论文',time:'19:00',minutes:40,done:false}],
  reminders:[{date:TODAY,time:'07:40',title:'起床提醒'}],
  logs:[{date:TODAY,time:'08:10',type:'health',icon:'🥣',title:'早餐 · 鸡蛋、燕麦和牛奶',detail:'饮食约 390–490 kcal，食材碳足迹为演示估值',photo:null},
    {date:TODAY,time:'08:25',type:'health',icon:'🌿',title:'晨间状态记录',detail:'睡眠 6 小时 · 压力自评 4/5',photo:null},
    {date:TODAY,time:'09:00',type:'plan',icon:'📚',title:'结构工程课程',detail:'日程安排 09:00–10:40；不代表已经实际出席',photo:null},
    {date:TODAY,time:'13:40',type:'agent',icon:'✦',title:'Agent 发现日程冲突',detail:'论文任务与固定讨论时间重叠，待确认调整',photo:null}],
  messages:[]
};}
function makeMockHistory(){const out={};
 for(let i=1;i<=6;i++){
  const date=dayAdd(TODAY,-i),done=[3,4,2,5,3,4][i-1],movement=[35,20,50,25,45,30][i-1];
  out[date]={done,focus:done*25,meals:2+i%2,movement,events:[
   {date,time:'08:00',type:'health',icon:'🌿',title:'晨间状态记录',detail:'历史演示 · 睡眠和压力自评'},
   {date,time:'09:30',type:'plan',icon:'📚',title:'学习与课程安排',detail:'历史演示 · 仅表示计划'},
   {date,time:'12:20',type:'health',icon:'🍱',title:'午餐记录',detail:'历史演示 · 食物与热量估计'},
   {date,time:'17:45',type:'health',icon:'🚶',title:`运动 ${movement} 分钟`,detail:'历史演示 · 活动记录'},
   {date,time:'21:00',type:'agent',icon:'✦',title:'Agent 日终总结',detail:'历史演示 · 学习与生活汇总'}]};
 }
 return out;
}
const mockPast=makeMockHistory();
let pendingImage=null,pendingReview=null,toastTimer=null,readingId=0,focusTime=1500,focusEnd=0,focusTimer=null,focusRunning=false;
function stamp(){return '13:'+timePad(Math.min(59,Math.floor(Date.now()%17000/500)+41))}
function addLog(type,icon,title,detail,date=TODAY,time=null,photo=null){st.logs.push({type,icon,title,detail,date,time:time||stamp(),photo})}
function toast(text){const t=$('#toast');t.textContent=text;t.classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove('show'),2600)}
function navigate(page){$$('[data-page]').forEach(n=>n.classList.toggle('active',n.dataset.page===page));$$('.bottom-nav [data-nav],.side-link').forEach(n=>n.classList.toggle('active',n.dataset.nav===page));$('#viewport').scrollTop=0;$('#attach-menu').hidden=true}
function switchReport(name){st.reportTab=name;$$('[data-report-tab]').forEach(n=>n.classList.toggle('active',n.dataset.reportTab===name));$$('[data-report-view]').forEach(n=>n.classList.toggle('active',n.dataset.reportView===name));renderMine();$('#viewport').scrollTop=0}
function openSheet(id){$('#modal').hidden=false;$$('.sheet-view').forEach(s=>s.classList.toggle('active',s.dataset.sheet===id));$('#attach-menu').hidden=true;
 if(id==='event')$('#event-day').value=st.selected;
 if(id==='task')$('#task-day').value=st.selected;
 if(id==='reminder')$('#reminder-day').value=st.selected;
 if(id==='checkin'){$('#sleep-input').value=st.sleep;$('#stress-input').value=st.stress;}
 if(id==='meal')renderMealEstimates();
 if(id==='photo-review')renderMealEstimates();
}
function closeSheet(){$('#modal').hidden=true}
function sumPairs(items,key){return items.reduce((a,x)=>[a[0]+x[key][0],a[1]+x[key][1]],[0,0])}
function todayTotals(){const meals=st.meals.filter(m=>m.date===TODAY),moves=st.exercises.filter(x=>x.date===TODAY),trips=st.trips.filter(x=>x.date===TODAY),tasks=st.tasks.filter(x=>x.date===TODAY),foodCarbon=sumPairs(meals,'carbon'),kmCarbon=trips.reduce((v,x)=>v+x.carbon,0);
return{meals:meals.length,calories:sumPairs(meals,'kcal'),carbon:[foodCarbon[0]+kmCarbon,foodCarbon[1]+kmCarbon],movement:moves.reduce((v,x)=>v+x.minutes,0),done:tasks.filter(x=>x.done).length,tasks:tasks.length};}
function infoRow(icon,title,detail,right='',image=null){const row=make('div','info-row'),ico=make('div','info-icon',image?'':icon);if(image){const img=make('img');img.src=image;img.alt='餐食照片';ico.append(img)}const main=make('div','info-main');main.append(make('strong','',title),make('small','',detail));row.append(ico,main,make('div','info-end',right));return row;}
function currentAgent(){if(!st.settings.proactive)return{type:'settings',title:'主动建议已关闭，需要时随时叫我。',desc:'健康记录、日历与日报仍然可以直接使用。你可以在「我的 → 设置」重新开启主动建议。',evidence:['设置由你掌控','基础功能独立'],label:'Agent 待命',action:'打开设置'};
 if(!st.agentApplied&&!st.planDismissed)return{type:'plan',title:'14:30 的论文任务，与 15:00 的讨论重叠了。',desc:'我对照了待办与固定日程，准备了一份保留小组讨论、给任务留出缓冲的调整方案。',evidence:['任务时间冲突','固定讨论不变','需要你的确认'],label:'Agent 主动发现 · 日程冲突',action:'查看调整建议 ↗'};
 if(st.settings.healthNudge&&!st.meals.some(m=>m.date===TODAY&&m.meal==='午餐')&&!st.lunchDismissed)return{type:'meal',title:'午餐还没记录，需要帮你补上吗？',desc:'我只能看到早餐记录，不能判断你有没有吃午饭。你可以手动填写，也可以在底部输入框里拍照或上传图片。',evidence:['午餐记录缺失','可以发图片','不重复催促'],label:'Agent 适时询问 · 不做假设',action:'记录午餐'};
 return{type:'report',title:'今天的记录已经同步，一起看看回顾吧。',desc:'日程、待办、运动与饮食记录已经进入当天的时间线。还可以随时用一句话让我帮你安排。',evidence:['健康与计划联动','不重复打扰'],label:'Agent 待命 · 状态已同步',action:'查看今日日报'};}
function renderAgent(){const a=currentAgent(),t=todayTotals();$('#agent-state').textContent=a.label;$('#agent-title').textContent=a.title;$('#agent-description').textContent=a.desc;$('#agent-action').textContent=a.action;
const tags=$('#agent-evidence');tags.replaceChildren();a.evidence.forEach(x=>tags.append(make('span','',x)));
$('#agent-health-stat').textContent='睡眠 '+st.sleep.toFixed(1)+'h';$('#agent-plan-stat').textContent=(t.tasks-t.done)+' 项待办';
const panel=$('#agent-next');panel.replaceChildren();st.tasks.filter(x=>x.date===TODAY&&!x.done).sort((a,b)=>a.time.localeCompare(b.time)).slice(0,2).forEach(x=>panel.append(infoRow('📌',x.title,'待办 · 预计 '+x.minutes+' 分钟',x.time)));
const event=st.events.find(e=>e.id==='discussion');if(event)panel.append(infoRow('🗓',event.title,'固定日程',event.start));
renderChat();}
function renderChat(){const history=$('#chat-history'),heading=$('#chat-heading');heading.hidden=st.messages.length===0;history.hidden=st.messages.length===0;history.replaceChildren();st.messages.slice(-3).forEach(m=>{const item=make('div','info-row'),icon=make('div','info-icon',m.from==='user'?'☺':'✦'),main=make('div','info-main');main.append(make('strong','',m.from==='user'?'你':'交我衡 Agent'),make('small','',m.text));item.append(icon,main);if(m.photo){const thumb=make('div','info-icon'),img=make('img');img.src=m.photo;img.alt='对话附件';thumb.append(img);item.append(thumb)}history.append(item)})}
function renderHealth(){const t=todayTotals();$('#health-intake').textContent=Math.round(t.calories[0])+'–'+Math.round(t.calories[1]);$('#health-movement').textContent=t.movement+' 分钟';$('#health-stress').textContent='压力 '+st.stress+'/5';$('#health-sleep').textContent='睡眠 '+st.sleep.toFixed(1)+'h · 自报';$('#health-carbon').textContent=t.carbon[0].toFixed(2)+'–'+t.carbon[1].toFixed(2);
const meals=$('#meal-list'),ex=$('#exercise-list'),carbon=$('#carbon-list');meals.replaceChildren();ex.replaceChildren();carbon.replaceChildren();
st.meals.filter(x=>x.date===TODAY).forEach(x=>{meals.append(infoRow('🥣',x.meal+' · '+x.name,'热量和碳足迹均为示例估算',x.kcal.join('–')+' kcal',x.photo));carbon.append(infoRow('🥗',x.name,'食材碳排放区间',x.carbon.map(v=>v.toFixed(2)).join('–')+' kg'))});
const exercise=st.exercises.filter(x=>x.date===TODAY);if(!exercise.length)ex.append(make('p','microcopy','今天暂未记录额外运动。'));exercise.forEach(x=>ex.append(infoRow('🏃',x.type+' '+x.minutes+' 分钟','手动或演示记录','已记录')));
st.trips.filter(x=>x.date===TODAY).forEach(x=>carbon.append(infoRow('🚆',modes[x.mode]+' '+x.km+' km','交通演示排放系数',x.carbon.toFixed(2)+' kg')));
$('#health-meal-panel').style.display=st.settings.health?'block':'none';$('#health-carbon-tile').style.display=st.settings.carbon?'block':'none';$('#carbon-panel').style.display=st.settings.carbon?'block':'none';}
function hasDateActivity(date){return st.events.some(x=>x.date===date)||st.tasks.some(x=>x.date===date)||st.reminders.some(x=>x.date===date)}
function setCalendarMonth(y,m){const d=new Date(y,m,1);st.calendarYear=d.getFullYear();st.calendarMonth=d.getMonth();const selected=dayDate(st.selected);if(selected.getFullYear()!==st.calendarYear||selected.getMonth()!==st.calendarMonth)st.selected=isoDate(new Date(st.calendarYear,st.calendarMonth,1))}
function renderCalendar(){const y=st.calendarYear,m=st.calendarMonth;$('#calendar-month').textContent=y+'年'+(m+1)+'月';$$('[data-calendar-mode]').forEach(b=>b.classList.toggle('active',b.dataset.calendarMode===st.calendarMode));const grid=$('#calendar-grid');grid.replaceChildren();let days=[];
if(st.calendarMode==='month'){const shift=(new Date(y,m,1).getDay()+6)%7,last=new Date(y,m+1,0).getDate(),total=shift+last>35?42:35;for(let i=0;i<total;i++)days.push(new Date(y,m,1-shift+i));}
else{const d=dayDate(st.selected),shift=(d.getDay()+6)%7;d.setDate(d.getDate()-shift);for(let i=0;i<7;i++){const q=new Date(d);q.setDate(d.getDate()+i);days.push(q)}}
days.forEach(d=>{const k=isoDate(d),outside=d.getMonth()!==m,btn=make('button','calendar-day'+(outside?' outside':'')+(k===st.selected?' selected':'')+(k===TODAY?' today':''));btn.dataset.calDate=k;btn.setAttribute('aria-label',dateLabel(k));btn.append(make('b','',String(d.getDate())),make('span',hasDateActivity(k)?'dot':'no-dot'));grid.append(btn)});
$('#selected-date-title').textContent=dateLabel(st.selected);renderDay();}
function renderDay(){const date=st.selected,events=$('#selected-events'),tasks=$('#selected-tasks'),reminders=$('#reminder-list');events.replaceChildren();tasks.replaceChildren();reminders.replaceChildren();
const slots=[...st.events.filter(x=>x.date===date).map(x=>({time:x.start,icon:'🗓',title:x.title,detail:x.start+'–'+x.end+(x.fixed?' · 固定':'')})),...st.tasks.filter(x=>x.date===date).map(x=>({time:x.time,icon:'📌',title:x.title,detail:'待办 · '+x.minutes+' 分钟'+(x.done?' · 已完成':'')}))].sort((a,b)=>a.time.localeCompare(b.time));
if(!slots.length)events.append(make('p','microcopy','这一天还没有日程。选择任意日期后可以直接新建。'));slots.forEach(x=>events.append(infoRow(x.icon,x.title,x.detail,x.time)));
const dayTasks=st.tasks.filter(x=>x.date===date);if(!dayTasks.length)tasks.append(make('p','microcopy','当天暂时没有待办。'));
dayTasks.forEach(t=>{const row=make('div','info-row'),btn=make('button','task-check'+(t.done?' checked':''),t.done?'✓':'');btn.dataset.complete=t.id;btn.setAttribute('aria-label',(t.done?'取消完成 ':'完成 ')+t.title);const main=make('div','info-main');main.append(make('strong',t.done?'struck':'',t.title),make('small','',t.time+' · 预计 '+t.minutes+' 分钟'));row.append(btn,main);tasks.append(row)});
const rem=st.reminders.filter(x=>x.date===date);if(!rem.length)reminders.append(make('p','microcopy','所选日期暂无提醒。'));rem.forEach(x=>reminders.append(infoRow('⏰',x.title,'已保存的提醒设置 · 不会实际响铃',x.time)));}
function dailyRecords(date){if(mockPast[date])return mockPast[date].events.slice();return st.logs.filter(x=>x.date===date).sort((a,b)=>a.time.localeCompare(b.time));}
function reportMetrics(){const t=todayTotals();return{done:t.done,focus:st.focusCompleted*25,meals:t.meals,movement:t.movement};}
function renderDaily(){const date=st.reportDate,events=dailyRecords(date),past=mockPast[date],isToday=date===TODAY;$('#report-date-label').textContent=dateLabel(date)+(isToday?' · 今天':'');
$('#report-heading').textContent=events.length?'一天的经历，变成一条能回看的时间线。':'这一天还没有活动记录。';
const met=isToday?reportMetrics():past?{done:past.done,focus:past.focus,meals:past.meals,movement:past.movement}:{done:st.tasks.filter(x=>x.date===date&&x.done).length,focus:0,meals:st.meals.filter(x=>x.date===date).length,movement:st.exercises.filter(x=>x.date===date).reduce((a,b)=>a+b.minutes,0)};
$('#report-summary').textContent=events.length?(past?'这是明确标记的演示历史。':'只汇总已录入的健康、计划和 Agent 行动。')+` 已完成 ${met.done} 项任务，记录 ${met.meals} 餐、${met.movement} 分钟运动。`:'未来日期或没有录入的日期会保持空白，你可以从日历安排接下来的生活。';
const row=$('#daily-metrics');row.replaceChildren();[['✓ '+met.done,'已完成'],['⏱ '+met.focus,'专注 min'],['🍱 '+met.meals,'餐食'],['🏃 '+met.movement,'运动 min']].forEach(([v,label])=>{const block=make('div');block.append(make('b','',v),make('span','',label));row.append(block)});
const timeline=$('#daily-timeline');timeline.replaceChildren();if(!events.length){timeline.append(make('p','microcopy','这一天的时间线暂时没有记录。'));return}
events.forEach(e=>{const line=make('div','timeline-row'),time=make('div','timeline-time',e.time),dot=make('div','timeline-dot'+(e.type==='agent'?' agent':'')),card=make('div','timeline-card'),text=make('div','timeline-text');text.append(make('strong','',e.title),make('p','',e.detail),make('span','timeline-tag'+(e.type==='agent'?' agent':''),e.type==='agent'?'Agent':e.type==='health'?'健康':e.type==='focus'?'专注':'计划'));card.append(text);
if(e.photo){const thumb=make('div','timeline-thumb'),image=make('img');image.src=e.photo;image.alt='当日用户上传的餐食照片';thumb.append(image);card.append(thumb)}
else if(e.icon==='🍱'||e.icon==='🥣')card.append(make('div','timeline-thumb','🍱'));
line.append(time,dot,card);timeline.append(line)})}
function renderWeekly(){const t=todayTotals(),data=[4,3,5,2,4,3,t.done],total=data.reduce((a,b)=>a+b,0);$('#week-summary').textContent=st.settings.weekly?`近七天有 ${total} 项待办标记完成，今日记录 ${t.meals} 餐饮食，运动 ${t.movement} 分钟。过去六日为模拟数据。`:'周报功能已关闭，仍可以查看每日时间线。';const stats=$('#week-metrics');stats.replaceChildren();[['✓ '+total,'待办完成'],['⏱ '+(300+st.focusCompleted*25),'专注 min'],['🍱 '+t.meals,'今日饮食'],['✦ '+(st.agentApplied?1:0),'执行建议']].forEach(([v,label])=>{const block=make('div');block.append(make('b','',v),make('span','',label));stats.append(block)});
const bars=$('#week-bars');bars.replaceChildren();data.forEach((count,i)=>{const col=make('div','week-col'),bar=make('div','bar');bar.style.height=Math.max(3,count/6*70)+'px';col.append(bar,make('small','',['五','六','日','一','二','三','四'][i]));bars.append(col)})}
function renderSettings(){$$('[data-setting]').forEach(b=>{const on=st.settings[b.dataset.setting];b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on))})}
function renderMine(){renderDaily();renderWeekly();renderSettings()}
function render(){renderAgent();renderHealth();renderCalendar();renderMine()}
function applyAgentPlan(){if(st.agentApplied){closeSheet();return}const task=st.tasks.find(x=>x.id==='paper');if(task){task.time='13:30';task.minutes=60}st.agentApplied=true;addLog('agent','✦','Agent 方案已确认执行','将论文任务提前至 13:30，保留 15:00 固定讨论，并留出缓冲',TODAY,'13:42');closeSheet();render();navigate('plan');toast('已更新待办，日历和日报也同步了')}
function estimate(kind){const photo=kind==='photo',id=photo?'photo':'meal',spec=foodDefs[$('#'+id+'-food').value],portion=Number($('#'+id+'-portion').value);return{spec,portion,kcal:spec.kcal.map(n=>Math.round(n*portion)),carbon:spec.carbon.map(n=>Number((n*portion).toFixed(2)))};}
function renderMealEstimates(){for(const kind of ['meal','photo']){const e=estimate(kind),dest=$('#'+kind+'-estimate');dest.replaceChildren();dest.append(make('strong','',`能量约 ${e.kcal[0]}–${e.kcal[1]} kcal`),make('div','',`食材碳足迹约 ${e.carbon[0]}–${e.carbon[1]} kgCO₂e · 示例估算，非精确检测`))}}
function saveMeal(fromPhoto){const type=fromPhoto?'photo':'meal',e=estimate(type),meal=$('#'+type+(fromPhoto?'-meal-kind':'-kind')).value,photo=fromPhoto?pendingReview?.data:null,now=fromPhoto?'13:46':'13:45';
const rec={id:'meal'+Date.now(),date:TODAY,time:now,meal,name:e.spec.name,kcal:e.kcal,carbon:e.carbon,photo:photo||null};st.meals.push(rec);
addLog('health','🍱',meal+' · '+rec.name,`热量 ${e.kcal.join('–')} kcal；食材碳 ${e.carbon.join('–')} kgCO₂e · 演示估算`,TODAY,now,rec.photo);
if(fromPhoto)pendingReview=null;closeSheet();render();st.reportDate=TODAY;navigate('mine');switchReport('daily');toast('餐食已进入健康记录与时间线日报')}
function saveEvent(){const date=$('#event-day').value,title=$('#event-title').value.trim(),start=$('#event-start').value,end=$('#event-end').value;if(!date||!title||!start||!end||end<=start){toast('请填写正确的日程名称、日期和时间');return}const overlap=st.events.some(x=>x.date===date&&start<x.end&&end>x.start);st.events.push({id:'event'+Date.now(),date,title,start,end,fixed:false});st.selected=date;setCalendarMonth(dayDate(date).getFullYear(),dayDate(date).getMonth());addLog('plan','🗓','创建日程：'+title,date+' '+start+'–'+end);$('#event-title').value='';closeSheet();render();navigate('plan');toast(overlap?'日程已保存，注意与已有安排重叠':'日程已加入所选日期')}
function saveTask(){const date=$('#task-day').value,title=$('#task-title').value.trim(),time=$('#task-time').value;if(!date||!title||!time){toast('请完整填写待办');return}st.tasks.push({id:'task'+Date.now(),date,title,time,minutes:30,done:false});st.selected=date;setCalendarMonth(dayDate(date).getFullYear(),dayDate(date).getMonth());addLog('plan','✓','创建待办：'+title,date+' '+time);$('#task-title').value='';closeSheet();render();navigate('plan');toast('待办已保存，Agent 也能读取此记录')}
function saveExercise(){const minutes=Number($('#exercise-minutes').value),type=$('#exercise-type').value;if(!Number.isFinite(minutes)||minutes<1||minutes>240){toast('请输入 1–240 分钟');return}st.exercises.push({id:'exercise'+Date.now(),date:TODAY,time:'17:40',type,minutes});addLog('health','🏃','运动：'+type+' '+minutes+' 分钟','手动记录 · 不折算成碳减排',TODAY,'17:40');closeSheet();render();navigate('health');toast('运动已同步到时间线')}
function saveCheckin(){const sleep=Number($('#sleep-input').value),stress=Number($('#stress-input').value);if(!Number.isFinite(sleep)||sleep<0||sleep>16){toast('请输入合理的睡眠时长');return}st.sleep=sleep;st.stress=stress;addLog('health','🌿','更新身心状态',`睡眠 ${sleep} 小时，压力 ${stress}/5 · 自报`);closeSheet();render();navigate('agent');toast('身心状态已更新 Agent 上下文')}
function saveTrip(){const mode=$('#trip-mode').value,km=Number($('#trip-distance').value);if(!Number.isFinite(km)||km<=0||km>1000){toast('请输入合理的出行距离');return}const carbon=Number((km*emission[mode]).toFixed(3));st.trips.push({date:TODAY,time:'18:20',mode,km,carbon});addLog('health','🌱',modes[mode]+' '+km+' km',`出行碳足迹 ${carbon.toFixed(2)} kgCO₂e · 仅演示系数`,TODAY,'18:20');closeSheet();render();navigate('health');toast('出行与碳足迹已记录')}
function saveReminder(){const date=$('#reminder-day').value,title=$('#reminder-title').value.trim(),time=$('#reminder-time').value;if(!date||!title||!time){toast('请填写完整提醒');return}st.reminders.push({date,title,time});addLog('plan','⏰','创建提醒：'+title,date+' '+time+' · 原型不具备系统通知');closeSheet();render();navigate('plan');toast('提醒设置已保存（不实际响铃）')}
function updateTimer(){$('#timer-value').textContent=timePad(Math.floor(focusTime/60))+':'+timePad(focusTime%60)}
function stopTimer(){focusRunning=false;clearInterval(focusTimer);focusTimer=null;$('#timer-button').textContent='▶ 继续'}
function tickTimer(){focusTime=Math.max(0,Math.ceil((focusEnd-Date.now())/1000));updateTimer();if(focusTime===0){stopTimer();st.focusCompleted++;addLog('focus','⏱','完成 25 分钟专注','已写入每日日报和周报',TODAY,'16:20');focusTime=1500;updateTimer();$('#timer-button').textContent='▶ 再来一轮';render();toast('专注完成，已计入日报')}}
function closeAttachmentMenu(){$('#attach-menu').hidden=true;$('.attach-trigger').setAttribute('aria-expanded','false')}
function pendingDisplay(){const box=$('#attachment-preview');box.hidden=!pendingImage;if(pendingImage){$('#attachment-image').src=pendingImage.data;$('#attachment-name').textContent=pendingImage.name||'1 张图片待发送'}else $('#attachment-image').removeAttribute('src')}
function acceptImage(file){if(!file||!file.type.startsWith('image/')){toast('请选择图片文件');return}if(file.size>10*1024*1024){toast('请使用小于 10 MB 的图片');return}const rid=++readingId,reader=new FileReader();reader.onload=()=>{if(rid!==readingId)return;pendingImage={data:String(reader.result),name:file.name||'拍摄照片'};pendingDisplay();toast('图片已加入输入框，点击发送即可继续')};reader.onerror=()=>toast('图片读取失败，请换一张');reader.readAsDataURL(file)}
function sendCommand(raw){const text=raw.trim(),image=pendingImage;if(!text&&!image)return;$('#prompt').value='';pendingImage=null;pendingDisplay();closeAttachmentMenu();st.messages.push({from:'user',text:text||'发送了一张食物照片',photo:image?.data||null});
if(image){pendingReview=image;$('#review-image').src=image.data;$('#review-caption').textContent='图片来自你的本地选择 · 不会上传至服务器';st.messages.push({from:'agent',text:'已收到图片。请确认食物类型与份量以完成估算（当前未接入视觉识别）。'});renderAgent();navigate('agent');openSheet('photo-review');return}
if(/日报|总结|今天做|时间线/.test(text)){st.reportDate=TODAY;navigate('mine');switchReport('daily');return}
if(/周报|本周/.test(text)){navigate('mine');switchReport('weekly');return}
if(/设置|退出/.test(text)){navigate('mine');switchReport('settings');return}
if(/拍照|上传|照片|图片/.test(text)){st.messages.push({from:'agent',text:'请点击输入框左侧的 ＋ ，选择「拍照」或「上传图片」。'});renderAgent();navigate('agent');toast('点击输入框左侧 ＋ 选择照片');return}
if(/食物|午餐|早餐|晚餐|热量|卡路里/.test(text)){openSheet('meal');return}
if(/日程|开会|会议|下周|下月/.test(text)){navigate('plan');if(/新增|添加|安排|创建/.test(text))openSheet('event');return}
if(/待办|任务/.test(text)&&/新增|添加|创建/.test(text)){openSheet('task');return}
if(/提醒|闹钟/.test(text)){openSheet('reminder');return}
if(/运动|跑步|骑行/.test(text)){openSheet('exercise');return}
if(/压力|睡眠|心情/.test(text)&&/记|记录|更新/.test(text)){openSheet('checkin');return}
if(/低碳|碳足迹|打车|地铁/.test(text)){openSheet('trip');return}
if(/番茄|专注/.test(text)){navigate('plan');return}
st.messages.push({from:'agent',text:'可以协助你管理健康与计划，或生成时间线总结。目前仍是本地规则原型，需要接入 LLM 才能自由理解自然语言。'});renderAgent();navigate('agent');toast('已展示演示回复');}
function logout(){closeSheet();if(focusRunning)stopTimer();readingId++;pendingImage=null;pendingReview=null;pendingDisplay();$('#login-screen').hidden=false;toast('已退出演示账户')}
function login(){st=initState();pendingImage=null;pendingReview=null;focusTime=1500;focusRunning=false;$('#login-screen').hidden=true;st.selected=TODAY;render();navigate('agent');updateTimer()}
root.addEventListener('click',event=>{const b=event.target.closest('button');if(!b)return;
 if(b.hasAttribute('data-close')){closeSheet();return}
 if(b.dataset.nav){navigate(b.dataset.nav);return}
 if(b.dataset.report){st.reportDate=TODAY;navigate('mine');switchReport(b.dataset.report);return}
 if(b.dataset.open){openSheet(b.dataset.open);return}
 if(b.hasAttribute('data-focus-composer')){$('#prompt').focus();toast('在输入框左侧 ＋ 中选择拍照或上传');return}
 if(b.hasAttribute('data-agent-primary')){const a=currentAgent();if(a.type==='settings'){navigate('mine');switchReport('settings')}else if(a.type==='plan')openSheet('proposal');else if(a.type==='meal')openSheet('meal');else{st.reportDate=TODAY;navigate('mine');switchReport('daily')}return}
 if(b.hasAttribute('data-agent-dismiss')){const a=currentAgent();if(a.type==='plan')st.planDismissed=true;else if(a.type==='meal')st.lunchDismissed=true;else{st.reportDate=TODAY;navigate('mine');switchReport('daily');return}addLog('agent','✦','已忽略一条主动建议','按照用户意愿，本次不再重复提示');render();toast('已忽略，不会重复催促');return}
 if(b.hasAttribute('data-apply-plan')){applyAgentPlan();return}
 if(b.hasAttribute('data-save-meal')){saveMeal(false);return}
 if(b.hasAttribute('data-save-photo-meal')){saveMeal(true);return}
 if(b.hasAttribute('data-save-event')){saveEvent();return}
 if(b.hasAttribute('data-save-task')){saveTask();return}
 if(b.hasAttribute('data-save-exercise')){saveExercise();return}
 if(b.hasAttribute('data-save-checkin')){saveCheckin();return}
 if(b.hasAttribute('data-save-trip')){saveTrip();return}
 if(b.hasAttribute('data-save-reminder')){saveReminder();return}
 if(b.hasAttribute('data-prev-month')){setCalendarMonth(st.calendarYear,st.calendarMonth-1);renderCalendar();return}
 if(b.hasAttribute('data-next-month')){setCalendarMonth(st.calendarYear,st.calendarMonth+1);renderCalendar();return}
 if(b.hasAttribute('data-today')){st.selected=TODAY;setCalendarMonth(2026,10);renderCalendar();return}
 if(b.dataset.calendarMode){st.calendarMode=b.dataset.calendarMode;renderCalendar();return}
 if(b.dataset.calDate){st.selected=b.dataset.calDate;setCalendarMonth(dayDate(st.selected).getFullYear(),dayDate(st.selected).getMonth());renderCalendar();return}
 if(b.dataset.complete){const t=st.tasks.find(x=>x.id===b.dataset.complete);if(!t)return;t.done=!t.done;addLog('plan','✓',(t.done?'完成：':'重新打开：')+t.title,'手动更新待办状态');render();toast('待办已同步到日报');return}
 if(b.dataset.reportTab){switchReport(b.dataset.reportTab);return}
 if(b.hasAttribute('data-report-prev')){st.reportDate=dayAdd(st.reportDate,-1);renderDaily();return}
 if(b.hasAttribute('data-report-next')){st.reportDate=dayAdd(st.reportDate,1);renderDaily();return}
 if(b.hasAttribute('data-report-today')){st.reportDate=TODAY;renderDaily();return}
 if(b.dataset.setting){st.settings[b.dataset.setting]=!st.settings[b.dataset.setting];render();toast('已'+(st.settings[b.dataset.setting]?'开启':'关闭')+'此项功能');return}
 if(b.hasAttribute('data-logout')){openSheet('confirm-logout');return}
 if(b.hasAttribute('data-confirm-logout')){logout();return}
 if(b.hasAttribute('data-demo-login')){login();return}
 if(b.hasAttribute('data-attach-menu')){const menu=$('#attach-menu');menu.hidden=!menu.hidden;b.setAttribute('aria-expanded',String(!menu.hidden));return}
 if(b.hasAttribute('data-camera')){closeAttachmentMenu();$('#camera-file').click();return}
 if(b.hasAttribute('data-upload')){closeAttachmentMenu();$('#upload-file').click();return}
 if(b.hasAttribute('data-remove-attachment')){readingId++;pendingImage=null;pendingDisplay();return}
 if(b.hasAttribute('data-voice')){toast('语音输入尚未连接；可使用文字和图片');return}
 if(b.hasAttribute('data-send')){sendCommand($('#prompt').value);return}
 if(b.hasAttribute('data-timer-toggle')){if(focusRunning){focusTime=Math.max(0,Math.ceil((focusEnd-Date.now())/1000));stopTimer();return}focusRunning=true;focusEnd=Date.now()+focusTime*1000;$('#timer-button').textContent='Ⅱ 暂停';focusTimer=setInterval(tickTimer,300);return}
 if(b.hasAttribute('data-timer-reset')){stopTimer();focusTime=1500;updateTimer();$('#timer-button').textContent='▶ 开始专注';return}
});
for(const id of ['#meal-food','#meal-portion','#photo-food','#photo-portion'])$(id).addEventListener('change',renderMealEstimates);
for(const id of ['#camera-file','#upload-file'])$(id).addEventListener('change',event=>{const file=event.target.files?.[0];if(file)acceptImage(file);event.target.value=''});
$('#prompt').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();sendCommand(event.target.value)}});
window.addEventListener('keydown',event=>{if(event.key==='Escape'){closeAttachmentMenu();if(!$('#modal').hidden)closeSheet()}});
st=initState();render();updateTimer();
})();
