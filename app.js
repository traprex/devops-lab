// A simulação é estritamente visual: não executa subprocessos, Docker ou GitHub Actions.
const $ = id => document.getElementById(id);
const stages = [
  {name:'Checkout',command:'git checkout --detach demo-a1b2c3',time:0.4,logs:['Código obtido (commit fictício demo-a1b2c3).']},
  {name:'Testes',command:'python -m unittest -v test_server.py',time:1.2,logs:['Executando testes de integração HTTP…','12 testes aprovados; contrato e persistência verificados (exemplo).']},
  {name:'Build Docker',command:'docker build --pull -t devops-lab:ci .',time:1.6,logs:['Construindo camada de aplicação…','Imagem de exemplo preparada; UID 10001, sem root.']},
  {name:'Smoke test',command:'python smoke.py http://127.0.0.1:8080',time:1.1,logs:['GET /healthz → 200 healthy','GET /readyz → 200 ready','POST /api/runs → 201; GET /api/runs → 200']},
];
const failures = {
  'test-fail':{stage:1,message:'Teste de contrato falhou: esperado HTTP 422, retorno 500.'},
  'build-fail':{stage:2,message:'Build Docker falhou ao preparar uma camada fictícia.'},
  'smoke-fail':{stage:3,message:'GET /healthz → 200, mas /readyz → 503: dependência indisponível.'},
};
const local = ['localhost','127.0.0.1','[::1]','::1'].includes(location.hostname);
let running = false, generation=0, lastResult=null, timer=null, wake=null, elapsed=0, passed=0;
const stageStatus = {
  pending:'⏳ Aguardando',running:'◉ Executando',success:'✓ Aprovada',failed:'✕ Falhou',skipped:'↷ Não executada',cancelled:'— Cancelada'
};
function stage(index,state){
  const el=$('stage-'+index);
  el.dataset.state=state;
  el.querySelector('.stage-status').textContent=stageStatus[state];
}
function log(type,text){
  const p=document.createElement('p');
  const stamp=document.createElement('span');
  stamp.className='log-time';stamp.textContent='['+elapsed.toFixed(1).padStart(4,'0')+'s] ';
  const tag=document.createElement('span');
  tag.className='log-'+type;tag.textContent='['+({info:'info',ok:'ok',error:'erro',warn:'aviso'})[type]+'] ';
  p.append(stamp,tag,document.createTextNode(text));$('log').append(p);$('log').scrollTop=$('log').scrollHeight;
}
function status(state,label){
  const el=$('pipeline-status');
  el.className='pill '+state;const dot=document.createElement('i');
  el.replaceChildren(dot,document.createTextNode(label));
}
function metrics(){
  $('passed').textContent=passed+' / 4';
  $('duration').textContent=elapsed.toFixed(1)+' s';
  $('progress').setAttribute('aria-valuenow',String(passed));
  // CSS only supports target width via inline styles if CSP permits; use a data-driven CSS rule instead.
  $('progress-fill').className='progress-'+passed;
}
function wait(ms){
  return new Promise(resolve=>{
    wake=resolve;timer=setTimeout(()=>{timer=null;wake=null;resolve();},ms);
  });
}
function cleanupTimer(){
  if(timer!==null)clearTimeout(timer);
  timer=null;if(wake)wake();wake=null;
}
function finish(result,label){
  running=false;lastResult=result;
  $('run').disabled=false;$('cancel').disabled=true;$('scenario').disabled=false;
  $('record').disabled=!local||!lastResult;
  $('result').textContent=label;status(result,label);
}
async function runPipeline(){
  if(running)return;
  const runId=++generation;
  running=true;lastResult=null;elapsed=0;passed=0;$('log').replaceChildren();
  $('run').disabled=true;$('cancel').disabled=false;$('scenario').disabled=true;$('record').disabled=true;
  $('result').textContent='Em execução';$('stored-run').textContent='';
  for(let i=0;i<stages.length;i++)stage(i,'pending');
  metrics();status('running','Em execução');
  const failure=failures[$('scenario').value];
  log('info','Início da simulação. Nenhum comando real será executado.');
  for(const [i,step] of stages.entries()){
    if(runId!==generation)return;
    stage(i,'running');log('info','$ '+step.command);
    await wait(Math.round(step.time*600));
    if(runId!==generation)return;
    elapsed+=step.time;metrics();
    if(failure&&failure.stage===i){
      log('error',failure.message);stage(i,'failed');
      for(let j=i+1;j<stages.length;j++)stage(j,'skipped');
      log('warn','Pipeline interrompida. Nenhuma etapa posterior foi simulada.');
      finish('failed','Falhou');return;
    }
    for(const line of step.logs)log('info',line);
    stage(i,'success');passed++;metrics();log('ok',step.name+' aprovada.');
  }
  log('ok','Simulação finalizada: as quatro etapas foram aprovadas. Consulte o pipeline real para evidências.');
  finish('success','Aprovada');
}
function cancel(){
  if(!running)return;
  generation++;cleanupTimer();
  for(let i=0;i<stages.length;i++){
    if($('stage-'+i).dataset.state==='running')stage(i,'cancelled');
    else if($('stage-'+i).dataset.state==='pending')stage(i,'skipped');
  }
  log('warn','Simulação cancelada pelo usuário.');finish('cancelled','Cancelada');
}
async function http(path,options={}){
  const response=await fetch(path,{...options,credentials:'omit',cache:'no-store',redirect:'error'});
  let data;try{data=await response.json();}catch{throw new Error('O servidor não retornou JSON.');}
  return {code:response.status,data};
}
function check(id,text,ok){
  const el=$(id);el.textContent=text;el.className='check '+(ok===null?'':ok?'ok':'fail');
}
async function probe(){
  if(!local)return;
  $('probe').disabled=true;$('api-message').textContent='Consultando o servidor local…';
  try{
    const [health,ready,release]=await Promise.all(['/healthz','/readyz','/api/release'].map(path=>http(path)));
    check('health-status',health.code+' · '+(health.data.status||'inválido'),health.code===200&&health.data.status==='healthy');
    check('ready-status',ready.code+' · '+(ready.data.status||'inválido'),ready.code===200&&ready.data.status==='ready');
    check('release-status',release.code+' · '+(release.data.version||'inválido'),release.code===200&&release.data.service==='devops-lab');
    $('api-message').textContent='Resposta HTTP real do serviço local. Commit: '+String(release.data.commit||'—').slice(0,64);
  }catch(err){
    check('health-status','Sem resposta',false);check('ready-status','Sem resposta',false);check('release-status','Sem resposta',false);
    $('api-message').textContent='Não há serviço DevOps Lab acessível nesta origem. Inicie python server.py (não o servidor estático).';
  }finally{$('probe').disabled=false;}
}
async function record(){
  if(!local||!lastResult)return;
  $('record').disabled=true;
  try{
    const response=await http('/api/runs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({workflow:'pipeline-simulado',result:lastResult})});
    if(response.code!==201)throw new Error('Não foi possível gravar a execução.');
    const list=await http('/api/runs?limit=1');
    if(list.code!==200||list.data.runs?.[0]?.id!==response.data.id)throw new Error('Não foi possível confirmar o registro.');
    $('stored-run').textContent='Registro local #'+response.data.id+' confirmado no SQLite. Origem: simulação.';
  }catch(err){$('stored-run').textContent='Falha ao registrar no servidor: '+err.message;}
  finally{$('record').disabled=!lastResult;}
}
$('run').addEventListener('click',runPipeline);
$('cancel').addEventListener('click',cancel);
$('clear-logs').addEventListener('click',()=>$('log').replaceChildren());
$('probe').addEventListener('click',probe);
$('record').addEventListener('click',record);
$('probe').disabled=!local;
$('api-mode').textContent=local?'API LOCAL':'CONTRATO';
if(!local)$('api-message').textContent='GitHub Pages: apenas simulação visual. Execute python server.py em sua máquina para consultar e gravar dados reais localmente.';
