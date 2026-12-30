const byId = id => document.getElementById(id);
const admin = document.body.dataset.admin === '1';
const csrf = document.body.dataset.csrf;
let menuKey = '';
let selected = 1;
let cameras = [];
let feedId = null;
let historyItems = [];
let lastTimeline = '';
let refreshId = 0;
const browserSessions = new Map();
let usbDevices = [];
let browserDevices = [];
let usbSelection = '';
let usbSavedName = '';
let usbLoading = false;
let areas = [], areaIndex = 0, adding = null, areaKey = '';
const names = {person:'Pessoa', vehicle:'Veículo', pool:'Piscina'};
const hints = {
  person:'Marque a região por onde a pessoa passa. A referência são os pés.',
  vehicle:'Contorne uma vaga por área. O alerta depende da presença do veículo.',
  pool:'Contorne a superfície da água. Aviso experimental de presença, possível queda ou perda de visão. Não detecta afogamento nem substitui a supervisão. Ativo mesmo nas pausas.'
};
const currentArea = () => adding || areas[areaIndex];
const currentCamera = () => cameras.find(c=>c.id===selected);
const colors = {person:'#52f3e8',vehicle:'#ffbe34',pool:'#aa92ff'};
let drawing = false;
let drag = null, draft = [], undo = [], saving = false;
const modes = {area: 'Áreas monitoradas', vehicle: 'Proximidade de veículo', fall: 'Postura e queda'};
const alarms = {area: 'Pessoa na área', vehicle: 'Pessoa próxima ao veículo', fall: 'Possível queda'};
const editor = byId('editor');
let video = byId('feed');
const feedObserver=new ResizeObserver(()=>paintZone());
function openFeed(key,id){
  const old=video;
  feedObserver.disconnect();
  editor.hidden=true;
  const next=new Image();
  next.id='feed';
  next.alt='Fluxo da câmera';
  next.className='loading';
  next.onload=()=>{
    if(next!==video || feedId!==key)return;
    next.onload=null;
    next.className='';
    paintZone();
  };
  next.onerror=()=>{
    if(next===video){feedId=null;editor.hidden=true;}
  };
  feedId=key;
  video=next;
  old.replaceWith(next);
  old.removeAttribute('src');
  feedObserver.observe(next);
  next.src='/stream/'+id+'?t='+Date.now();
}

const ratio = byId('ratio');
let ratioKey = '';
ratio.onchange = () => {
  localStorage.setItem(ratioKey, ratio.value);
  paintZone();
};
function paintZone() {
  if(video.naturalWidth && video.classList.contains('loading'))video.className='';
  const key = 'ratio/' + feedId;
  if (key !== ratioKey) {
    ratioKey = key;
    ratio.value = localStorage.getItem(key) || 'auto';
  }
  ratio.disabled = video.hidden;
  const natural = video.naturalWidth / video.naturalHeight;
  video.parentElement.style.setProperty('--ratio', ({wide: 16/9, classic: 4/3})[ratio.value] || natural || 16/9);
  byId('dimensions').textContent = !video.hidden && natural ? video.naturalWidth + ' × ' + video.naturalHeight : '';
  const enabled = byId('mode').value !== 'fall';
  byId('area-total').textContent = enabled ? areas.length : 0;
  byId('fall-options').hidden=enabled;
  byId('zone-fields').hidden = !enabled;
  byId('schedule').hidden = !enabled;
  byId('pause-fields').disabled = !enabled || !byId('pause-enabled').checked;
  byId('draw').hidden = !enabled || video.hidden;
  byId('area-switch').hidden = !enabled;
  const item = currentArea();
  if (!item) { editor.hidden=true; return; }
  byId('vehicle-hint').hidden = !enabled;
  byId('vehicle-hint').textContent = (adding ? item.name+' · ' : '') + hints[item.kind];
  byId('adjust').hidden = !enabled || video.hidden || drawing;
  byId('remove-vehicle').hidden = !enabled || drawing || areas.length < 2;
  byId('more-area').disabled = drawing || saving || video.hidden || areas.length>=32;
  byId('reset-zone').disabled = drawing || item.kind !== 'person';
  const camera = currentCamera();
  const states = camera?.live ? camera.area_states || {} : {};
  const outlineKey = JSON.stringify([areas.map(a=>a.name+a.kind),areaIndex,drawing,saving,states]);
  if (areaKey!==outlineKey) {
    areaKey=outlineKey;
    byId('area-list').replaceChildren(...areas.map((a,i)=>{
      const button = document.createElement('button');
      button.textContent=a.name;
      button.className=a.kind+(states[a.name]?.alert?' danger':'');
      button.setAttribute('aria-pressed',String(i===areaIndex && !adding));
      button.disabled = drawing || saving;
      button.onclick=()=>{areaIndex=i; editMode(false);};
      return button;
    }));
  }
  byId('guard-state').textContent = adding ? 'Novo contorno' : camera?.live ?
    states[item.name]?.status || 'Aguardando análise' : 'Sem vídeo';
  editor.hidden = (!byId('rotation-bar').hidden && !byId('show-areas').checked) ||
    !enabled || video.hidden || !video.naturalWidth || video.classList.contains('loading');
  if (editor.hidden) return;
  const points = drawing ? draft : polygon(item.zone);
  const w = editor.clientWidth, h = editor.clientHeight;
  const coords = points.map(([x,y]) => [x*w, y*h]);
  const path = coords.map(point => point.join(',')).join(' ');
  const list = adding ? [...areas,adding] : areas;
  byId('outlines').replaceChildren(...list.map(a=>{
    const el=document.createElementNS('http://www.w3.org/2000/svg','polygon');
    const state=states[a.name];
    const color = state?.alert || state?.pending ? '#ff3345' : colors[a.kind];
    el.setAttribute('points',a===item ? path : polygon(a.zone).map(([x,y])=>[x*w,y*h].join(',')).join(' '));
    el.setAttribute('stroke',color);
    el.setAttribute('stroke-width',a===item ? 2.5 : 1.6);
    el.setAttribute('fill',color);
    el.setAttribute('fill-opacity',a===item ? .1 : .035);
    if (a!==item || !drawing) el.setAttribute('stroke-dasharray','6 4');
    return el;
  }));
  byId('shade').setAttribute('d', points.length < 3 || (!drawing && list.length>1) ? '' : 'M0 0H' + w + 'V' + h + 'H0Z M' + path + 'Z');
  const handles = byId('handles');
  handles.replaceChildren();
  if (!drawing) return;
  for (const [x,y] of coords) {
    const dot = document.createElementNS('http://www.w3.org/2000/svg','circle');
    dot.setAttribute('cx', x);
    dot.setAttribute('cy', y);
    dot.setAttribute('r', 7);
    handles.append(dot);
  }
  byId('point-count').textContent = points.length + ' de 64 pontos · mínimo 3';
  byId('zone-save').disabled = points.length < 3 || saving;
  byId('zone-undo').disabled = !undo.length || saving;
}

function polygon(value) {
  if (Array.isArray(value[0])) return value.slice();
  const [x,y,r,b] = value;
  return [[x,y],[r,y],[r,b],[x,b]];
}

function editMode(active, initial = []) {
  if (!active) adding = null;
  drawing = active;
  if(!active)setTimeout(showPendingUpdate,0);
  draft = initial;
  undo = [];
  drag = null;
  byId('zone-message').textContent = '';
  byId('zone-tools').hidden = !active;
  editor.classList.toggle('drawing', active);
  byId('draw').textContent = active ? 'Cancelar' : 'Desenhar área';
  paintZone();
}

function coordinates(event) {
  const bounds = editor.getBoundingClientRect();
  const clamp = value => Math.max(0, Math.min(1, value));
  return [clamp((event.clientX - bounds.left) / bounds.width),
    clamp((event.clientY - bounds.top) / bounds.height)];
}

byId('draw').onclick = () => editMode(!drawing);
byId('adjust').onclick = () => editMode(true, polygon(currentArea().zone));
byId('mode').onchange = () => { editMode(false); render(); };
byId('reset-zone').onclick = () => {
  editMode(true,polygon([0,0,1,1]));
  byId('zone-tools').scrollIntoView({block:'center'});
};
function suggestArea() {
  const kind = byId('area-kind').value;
  let n=1;
  while (areas.some(a=>a.name===names[kind]+' '+n)) n++;
  byId('area-name').value=names[kind]+' '+n;
  byId('area-description').textContent=hints[kind];
}
byId('more-area').onclick=()=>{suggestArea(); byId('area-dialog').showModal();};
byId('area-kind').onchange=suggestArea;
byId('area-form').onsubmit=event=>{
  event.preventDefault();
  const name=byId('area-name').value.trim();
  if (!name || areas.some(a=>a.name.toLowerCase()===name.toLowerCase())) {
    byId('area-description').textContent='Escolha um nome único para esta área.';
    return;
  }
  adding={name,kind:byId('area-kind').value};
  byId('area-dialog').close();
  editMode(true);
};
byId('zone-clear').onclick = () => {
  if (saving) return;
  undo.push(draft);
  draft = [];
  paintZone();
};
byId('zone-undo').onclick = () => {
  if (undo.length) draft = undo.pop();
  byId('zone-message').textContent = '';
  paintZone();
};
byId('zone-save').onclick = () => saveArea(false);
byId('remove-vehicle').onclick = () => saveArea(true);
async function saveArea(remove) {
  if (saving) return;
  const id = selected, points = draft;
  const camera = currentCamera(), previous=areas, next=areas.slice();
  if (remove) {
    if (!confirm('Remover a área “'+currentArea().name+'”?')) return;
    next.splice(areaIndex,1);
  } else if (adding) next.push({...adding,zone:points});
  else next[areaIndex]={...currentArea(),zone:points};
  saving = true;
  paintZone();
  try {
    await post('/api/cameras/' + id + '/organization', {areas:next,previous,channel:camera.channel});
    if (id === selected && points === draft) {
      areaIndex=adding ? next.length-1 : Math.min(areaIndex,next.length-1);
      areas=next;
      camera.areas=next;
      editMode(false);
      byId('zone-message').textContent = remove ? 'Área removida' : 'Área salva · '+areas[areaIndex].name;
    }
    await refresh();
  } catch (error) {
    if (id === selected) byId('zone-message').textContent = error.message;
  } finally {
    saving = false;
    paintZone();
  }
};

editor.onpointerdown = event => {
  if (!drawing || saving || drag || event.button !== 0) return;
  const p = coordinates(event);
  const w = editor.clientWidth, h = editor.clientHeight;
  const dist = ([x,y]) => Math.hypot((x-p[0])*w,(y-p[1])*h);
  let index = -1, best = event.pointerType === 'touch' ? 17 : 10;
  draft.forEach((q,i) => {
    if (dist(q) < best) { index = i; best = dist(q); }
  });
  const before = draft.slice();
  if (index < 0) {
    if (draft.length >= 64) return;
    index = draft.length;
    best = 8;
    if (draft.length >= 3) draft.forEach(([x,y],i) => {
      const next = draft[(i+1)%draft.length];
      const dx = next[0]-x, dy = next[1]-y;
      const t = ((p[0]-x)*dx*w*w + (p[1]-y)*dy*h*h) / ((dx*w)**2 + (dy*h)**2);
      const gap = dist([x+t*dx,y+t*dy]);
      if (t>0 && t<1 && gap<best) { best=gap; index=i+1; }
    });
    draft.splice(index,0,p);
  }
  drag = {id:event.pointerId,index,before};
  byId('zone-message').textContent = '';
  editor.setPointerCapture(event.pointerId);
  paintZone();
};
editor.onpointermove = event => {
  if (drag?.id !== event.pointerId) return;
  draft[drag.index] = coordinates(event);
  paintZone();
};
editor.onpointerup = event => {
  if (drag?.id !== event.pointerId) return;
  if (JSON.stringify(drag.before) !== JSON.stringify(draft)) undo.push(drag.before);
  drag = null;
  paintZone();
};
editor.onpointercancel = event => {
  if (drag?.id !== event.pointerId) return;
  draft = drag.before;
  drag = null;
  paintZone();
};

async function post(path, body = {}) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
    body: JSON.stringify(body),
  });
  if (response.status === 401) location.replace('/login');
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Falha na operação');
  return result;
}

function feedback(message) {
  byId('feedback').textContent = message;
}

function showFields() {
  const type = byId('type').value;
  byId('usb-fields').hidden = type !== 'usb';
  byId('ip-fields').hidden = !['rtsp', 'intelbras'].includes(type);
  byId('dvr-fields').hidden = type !== 'intelbras';
  byId('discover').hidden = type === 'intelbras';
  byId('results').hidden = type === 'intelbras';
  byId('stream-field').hidden = type === 'intelbras';
  if (admin && type === 'usb') {
    refreshUsb();
    listBrowserDevices();
  }
}

function fillForm() {
  const camera = cameras.find(item => item.id === selected);
  if (!camera) return;
  for (const key of ['name', 'host', 'port', 'stream', 'username']) {
    byId(key).value = camera[key] ?? '';
  }
  byId('type').value = camera.type === 'browser' ? 'usb' : camera.type;
  areas = camera.areas;
  areaIndex = 0;
  byId('fall-ai').value=camera.fall_ai===false?'off':(camera.fall_level||'high');
  byId('vehicle-ai').checked=!!camera.vehicle_ai;
  byId('record-vehicles').checked = Boolean(camera.record_vehicles);
  for (const key of ['mode', 'begin', 'end', 'dwell']) byId(key).value = camera[key];
  editMode(false);
  byId('password').value = '';
  byId('clear-password').checked = false;
  byId('channel').value = camera.channel || 1;
  byId('subtype').value = camera.subtype || 0;
  byId('quality').value = camera.quality || 80;
  loadSchedule(camera);
  usbSelection = camera.type === 'browser' ? 'browser:' + (camera.browser_device || 'default') :
    camera.usb_id ? 'system:' + camera.usb_id : '';
  usbSavedName = camera.usb_name || (camera.type === 'browser' ? 'Webcam do navegador' : '');
  renderUsb();
  byId('results').replaceChildren();
  feedback('');
  showFields();
}

function selectCamera(id) {
  selected = id;
  fillForm();
  render();
  refresh();
}

const collapsed = new Set();
function renderMenu() {
  const key = JSON.stringify([selected,cameras.map(c => [c.id,c.name,c.group,c.type,c.channel,c.mode,c.alerted,c.live,c.pause_name])]);
  if (menuKey === key) return;
  menuKey = key;
  const list = byId('camera-list');
  list.replaceChildren();
  const containers = new Map();
  for (const item of cameras) {
    if (item.group && !containers.has(item.group)) {
      const group = document.createElement('details');
      group.open = !collapsed.has(item.group);
      group.ontoggle = () => {
        if (group.isConnected) group.open ? collapsed.delete(item.group) : collapsed.add(item.group);
      };
      const title = document.createElement('summary');
      const members = cameras.filter(c=>c.group===item.group);
      title.textContent = item.group;
      if (members.some(c=>c.alerted && c.live)) title.className='group-alarm';
      group.append(title);
      containers.set(item.group,group);
      list.append(group);
    }
    const button = document.createElement('button');
    button.className = 'camera' + (item.id === selected ? ' active' : '');
    button.setAttribute('aria-current', item.id === selected ? 'true' : 'false');
    const dot = document.createElement('span');
    dot.className = 'dot' + (item.live ? item.alerted ? ' alarm' : ' on' : '');
    const label = document.createElement('span');
    const rule = document.createElement('small');
    rule.textContent = item.type === 'intelbras' ? 'Intelbras · Canal ' + item.channel : modes[item.mode];
    if (item.pause_name && item.live) rule.textContent += ' · Pausa';
    label.append(item.name, rule);
    button.append(dot, label);
    if (item.live && item.alerted) {
      const icon = document.createElement('span');
      icon.textContent = '⚠';
      icon.className = 'alarm-icon';
      icon.setAttribute('aria-label','Alerta ativo');
      button.append(icon);
    }
    button.addEventListener('click', () => selectCamera(item.id));
    const row=document.createElement('div');
    row.className='camera-row';
    row.append(button);
    if(admin) {
      const trash=document.createElement('button');
      trash.className='trash';
      trash.title='Excluir '+item.name;
      trash.setAttribute('aria-label',trash.title);
      trash.innerHTML='<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/></svg>';
      trash.onclick=()=>requestDeletion(item);
      row.append(trash);
    }
    (containers.get(item.group)||list).append(row);
  }
}

function render() {
  const camera = cameras.find(item => item.id === selected);
  if (!camera) return;
  updateTimeline(camera);
  renderHistory();
  renderMenu();
  byId('title').textContent = camera.name;
  byId('pause-banner').hidden = !camera.pause_name || !camera.live;
  byId('pause-banner').textContent = camera.pause_name ? 'Alertas de rua pausados · '+camera.pause_name+
    ' até '+camera.pause?.end+(camera.areas.some(a=>a.kind==='pool')?' · Piscina sem pausa':'') : '';
  const live = camera.live;
  byId('title-alarm').hidden = !(live && camera.alerted);
  byId('input-resolution').textContent = live && camera.type === 'intelbras' ?
    'Entrada atual · ' + camera.resolution + ' · ' + (camera.subtype ? 'Extra' : 'Principal') : '';
  byId('mode-label').textContent = (camera.group ? camera.group+' · ' : '') + modes[camera.mode];
  const alarmText = item => item.alert_text || alarms[item.mode];
  const alerts = cameras.filter(item => item.live && item.alerted)
    .map(item => alarmText(item) + ' · ' + item.name + (item.type === 'simulation' ? ' (simulação)' : ''));
  const banner = byId('alert-banner');
  banner.hidden = !alerts.length;
  const alertText = alerts.join('  /  ');
  if (banner.textContent !== alertText) banner.textContent = alertText;
  byId('connection').textContent = live ? 'Ao vivo' : camera.running ? 'Sem vídeo' : 'Desligada';
  byId('connection').className = 'badge' + (live ? ' live' : '');
  byId('source').textContent = {
    simulation: 'Simulação', usb: camera.usb_name || 'Câmera USB', rtsp: 'IP / RTSP',
    browser: 'Câmera USB · navegador', intelbras: 'Intelbras · Canal ' + (camera.channel || 1),
  }[camera.type];
  const status = camera.status;
  const intrusion = live && camera.mode !== 'fall' && (camera.pending || camera.alerted);
  byId('intrusion').hidden = !intrusion;
  const warning = (camera.alerted ? 'Alerta · ' : 'Verificando permanência · ') + alarmText(camera);
  const warningText = byId('intrusion').querySelector('span');
  if (warningText.textContent !== warning) warningText.textContent = warning;
  const guidance = {
    'Rosto visível · posição incerta': 'Enquadre os pés para confirmar a entrada na área.',
    'Rosto visível': 'Presença confirmada. Enquadre o corpo para avaliar quedas.',
    'Imagem muito escura': 'Confira a iluminação e a tampa da câmera.',
    'Imagem muito clara': 'Evite luz direta na lente.',
    'Corpo parcialmente visível': 'Afaste a câmera até incluir quadril, joelhos e pés.',
    'Postura vertical': 'Inclua joelhos e pés para distinguir caminhada e repouso.',
    'Postura incerta': 'Possível presença. Ainda não há detalhes suficientes para avaliar a postura.',
  };
  byId('guidance').textContent = !drawing && live ? guidance[status] || guidance[status.split(' · ')[0]] || '' : '';
  byId('posture').textContent = live ? status : '—';
  byId('motion').textContent = live ? camera.motion + '%' : '—';
  let detection = 'Monitorando';
  if (!live || status.startsWith('Imagem muito')) detection = 'Análise pausada';
  else if (status.startsWith('Nenhuma pessoa detectada')) detection = 'Aguardando presença';
  else if (status.startsWith('Postura incerta') || status === 'Corpo parcialmente visível') detection = 'Verificando postura';
  else if (status === 'Rosto visível') detection = 'Presença parcial';
  else if (status === 'Fora do horário') detection = 'Em espera';
  else if (camera.pause_name) detection = camera.areas.some(a=>a.kind==='pool') ? 'Somente piscina' : 'Pausa semanal';
  else if (camera.pending) detection = camera.mode === 'fall' ? 'Verificando queda' : 'Medindo permanência';
  byId('review-status').hidden=!live || !camera.review_status;
  byId('review-status').textContent=camera.review_status||'';
  byId('detection').textContent = live && camera.alerted ? alarmText(camera) : detection;
  byId('empty').textContent = camera.running ? (status === 'Conectando' || status.includes('Aguardando') || status.includes('Falha') ? status : 'Aguardando vídeo') : 'Inicie a câmera para visualizar o vídeo.';
  byId('connection').classList.toggle('warning', Boolean(camera.alerted));
  byId('detection').classList.toggle('danger', Boolean(camera.alerted));
  byId('start').disabled = camera.running && (camera.type !== 'browser' || browserSessions.has(selected));
  byId('stop').disabled = !camera.running;
  const streamKey = selected + '/' + camera.type + '/' + camera.channel;
  byId('listen').hidden=!live || !['rtsp','intelbras'].includes(camera.type) || !!rotation;
  if(audioKey && (audioKey!==streamKey || byId('listen').hidden)) stopAudio();
  if (live && feedId !== streamKey) {
    openFeed(streamKey,selected);
    byId('empty').hidden = true;
  } else if (!live && !video.hidden) {
    feedId = null;
    byId('feed').removeAttribute('src');
    byId('feed').hidden = true;
    byId('empty').hidden = false;
  }
  paintZone();
}

let audioKey='';
let audioGeneration=0;
function stopAudio(message=''){
  audioGeneration++;
  audioKey='';
  const sound=byId('audio');
  sound.onerror=sound.onended=sound.onplaying=null;
  sound.pause();
  sound.removeAttribute('src');
  sound.load();
  byId('listen').textContent='Ouvir câmera';
  byId('listen').setAttribute('aria-pressed','false');
  byId('audio-info').textContent=message;
}
byId('listen').onclick=async()=>{
  if(audioKey){stopAudio();return;}
  const sound=byId('audio');
  const generation=++audioGeneration;
  audioKey=feedId;
  const fail=()=>{
    if(generation===audioGeneration)stopAudio('Som indisponível. Confira se o fluxo RTSP deste canal inclui áudio.');
  };
  byId('audio-info').textContent='';
  byId('listen').textContent='Conectando…';
  byId('listen').setAttribute('aria-pressed','true');
  sound.onplaying=()=>{byId('listen').textContent='Silenciar';};
  sound.onerror=sound.onended=fail;
  sound.src='/audio/'+selected+'?t='+Date.now();
  try{await sound.play();}catch{fail();}
};
window.addEventListener('pagehide',()=>stopAudio());

function openPhoto(event){
  const url='/api/captures/'+encodeURIComponent(event.capture);
  const img=byId('photo-event'), link=byId('photo-download');
  byId('photo-title').textContent=event.message;
  byId('photo-caption').textContent=event.camera+' · '+event.time;
  byId('photo-error').textContent='';
  img.hidden=link.hidden=true;
  img.onload=()=>{img.hidden=link.hidden=false;};
  img.onerror=()=>{byId('photo-error').textContent='A captura expirou ou está indisponível.';};
  link.href=img.src=url;
  byId('photo-dialog').showModal();
}
byId('photo-dialog').onclose=()=>byId('photo-event').removeAttribute('src');

function renderHistory() {
  const camera=currentCamera();
  const entries = historyItems.filter(event => event.id === selected &&
    (event.channel??null)===(camera.type==='intelbras'?camera.channel:null));
  const key = JSON.stringify(entries);
  if (key === lastTimeline) return;
  lastTimeline = key;
  const events = byId('events');
  events.replaceChildren();
  for (const event of entries) {
    const item = document.createElement('li');
    const label = document.createElement('strong');
    label.textContent = event.message === 'Pessoa não identificada' ? 'Sem leitura de postura' : event.message;
    if (event.alarm || event.message === 'Possível queda') item.className = 'danger';
    const details = document.createElement('small');
    const channel = event.channel ? ' · Canal ' + event.channel : '';
    details.textContent = event.camera + channel + (event.simulation ? ' · Simulação' : '') + ' · ' + event.time;
    item.append(label, details);
    if(admin && event.alert_id){
      if(event.photo_ready){
        const button=document.createElement('button');
        button.className='secondary capture-link';
        button.textContent='Ver captura';
        button.onclick=()=>openPhoto(event);
        item.append(button);
      }else{
        const note=document.createElement('small');
        note.textContent=event.capture?'Captura expirada':'Falha ao salvar captura';
        item.append(note);
      }
      for(const [service,delivery] of [['Telegram',event.delivery],['WhatsApp',event.wa_delivery]]){
        if(!delivery || (service==='WhatsApp' && delivery.startsWith('Sem destino')))continue;
        const status=document.createElement('small');
        status.textContent=service+' · '+delivery;
        item.append(status);
      }
    }
    events.append(item);
  }
  byId('no-events').hidden = entries.length > 0;
}


async function refresh() {
  const current = ++refreshId;
  try {
    const response = await fetch('/api/status?camera='+selected, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
    if (response.status === 401) { location.replace('/login'); return; }
    if (!response.ok) throw new Error('Falha ao consultar o servidor');
    const data = await response.json();
    if (current !== refreshId) return;
    const previous = cameras.find(item => item.id === selected);
    cameras = data.cameras;
    document.body.classList.toggle('no-cameras',!cameras.length);
    byId('empty-list').hidden=!!cameras.length;
    if (!cameras.length) {
      if(audioKey)stopAudio();
      if(rotation) endRotation();
      renderMenu();
      video.removeAttribute('src');
      feedId=null;
      return;
    }
    if(!cameras.some(c=>c.id===selected)) selected=cameras[0].id;
    const currentCamera = cameras.find(item => item.id === selected);
    historyItems = data.events;
    byId('clock').textContent = data.clock;
    byId('server-time').textContent = data.clock;
    byId('history-warning').hidden = !data.event_error;
    if (!previous || previous.id!==selected) fillForm();
    else if (previous.channel !== currentCamera.channel) fillForm();
    else if (!drawing && !saving) {
      areas=currentCamera.areas;
      areaIndex=Math.min(areaIndex,areas.length-1);
    }
    render();
  } catch (error) {
    if (current !== refreshId) return;
    if(audioKey)stopAudio();
    byId('connection').textContent = 'Servidor indisponível';
    byId('connection').className = 'badge warning';
    byId('detection').textContent = 'Sem atualização';
    byId('feed').hidden = true;
    byId('empty').hidden = false;
    byId('empty').textContent = 'Conexão interrompida';
    feedId = null;
  }
}

for (const action of ['start', 'stop']) {
  byId(action).addEventListener('click', async () => {
    const id = selected;
    const camera = cameras.find(item => item.id === id);
    try {
      if (action === 'start' && camera.type === 'browser') {
        await startBrowserCamera(id, camera.browser_device || '');
      } else {
        if (action === 'stop') releaseBrowserCamera(id);
        await post('/api/cameras/' + id + '/' + action);
      }
      await refresh();
    } catch (error) {
      feedback(error.message);
    }
  });
}

byId('type').addEventListener('change', showFields);
byId('config').addEventListener('submit', async event => {
  event.preventDefault();
  if (drawing) return feedback('Salve a área ou cancele o desenho antes de configurar a câmera.');
  const body = {};
  for (const key of ['name', 'type', 'host', 'port', 'stream', 'username', 'password']) {
    body[key] = byId(key).value;
  }
  body.mode = byId('mode').value;
  if(body.mode!=='fall') body.pause=scheduleValue();
  body.quality = Number(byId('quality').value);
  body.fall_ai=byId('fall-ai').value!=='off';
  if(body.fall_ai)body.fall_level=byId('fall-ai').value;
  body.vehicle_ai=byId('vehicle-ai').checked;
  body.record_vehicles = byId('record-vehicles').checked;
  body.begin = byId('begin').value;
  body.end = byId('end').value;
  body.dwell = Number(byId('dwell').value);
  body.clear_password = byId('clear-password').checked;
  body.channel = byId('channel').value;
  body.subtype = byId('subtype').value;
  if (['intelbras', 'rtsp'].includes(body.type)) {
    const address = body.host.trim();
    const parts = address.split('.');
    if (!address || parts.includes('') || (/^[0-9.]+$/.test(address) &&
        (parts.length !== 4 || parts.some(part => Number(part) > 255 || /^0\d/.test(part))))) {
      byId('host').focus();
      feedback('Endereço inválido. Confira os quatro números do IP e os pontos entre eles.');
      return;
    }
  }
  if (body.type === 'usb') {
    const device = combinedDevices().find(item => item.id === usbSelection);
    if (!device) {
      feedback('Selecione uma câmera USB conectada antes de salvar.');
      return;
    }
    body.type = device.source === 'browser' ? 'browser' : 'usb';
    body.usb_id = device.source === 'system' ? device.nativeId : '';
    body.usb_name = device.source === 'system' ? device.name : '';
    body.browser_device = device.source === 'browser' && device.nativeId !== 'default' ? device.nativeId : '';
  }
  const id = selected;
  try {
    await post('/api/cameras/' + id, body);
    if (id === selected) feedId = null;
    releaseBrowserCamera(id);
    byId('password').value = '';
    byId('clear-password').checked = false;
    feedback('Configuração salva.');
    await refresh();
  } catch (error) {
    feedback(error.message);
  }
});

function renderUsb() {
  const select = byId('usb-device');
  select.replaceChildren(new Option('Selecione uma câmera', ''));
  const devices = combinedDevices();
  for (const device of devices) select.add(new Option(device.name + ' · ' +
    (device.source === 'browser' ? 'navegador' : 'sistema'), device.id));
  if (usbSelection && !devices.some(device => device.id === usbSelection)) {
    select.add(new Option((usbSavedName || usbSelection) + ' · desconectada', usbSelection));
  }
  select.value = usbSelection;
}

function combinedDevices() {
  return [
    ...usbDevices.map(device => ({ ...device, nativeId: device.id, id: 'system:' + device.id, source: 'system' })),
    ...browserDevices.map(device => ({ ...device, nativeId: device.id || 'default',
      id: 'browser:' + (device.id || 'default'), source: 'browser' })),
  ];
}

async function listBrowserDevices() {
  if (byId('type').value !== 'usb' || !navigator.mediaDevices?.enumerateDevices) return;
  try {
    const devices = (await navigator.mediaDevices.enumerateDevices())
      .filter(device => device.kind === 'videoinput' && device.deviceId && device.label)
      .map(device => ({ id: device.deviceId, name: device.label }));
    if (JSON.stringify(devices) !== JSON.stringify(browserDevices)) {
      browserDevices = devices;
      renderUsb();
    }
  } catch {
    // A listagem do sistema continua disponível quando o navegador bloqueia acesso.
  }
}

async function refreshUsb() {
  if (usbLoading || byId('type').value !== 'usb') return;
  usbLoading = true;
  try {
    const response = await fetch('/api/usb-cameras');
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Falha ao consultar câmeras USB.');
    if (JSON.stringify(usbDevices) !== JSON.stringify(result.devices)) {
      usbDevices = result.devices;
      renderUsb();
    }
    byId('usb-feedback').textContent = combinedDevices().length
      ? 'Selecione a câmera e confira a origem indicada.'
      : 'Nenhuma câmera detectada. Conecte uma câmera ou permita o acesso do navegador.';
  } catch (error) {
    usbDevices = [];
    renderUsb();
    byId('usb-feedback').textContent = error.message;
  } finally {
    usbLoading = false;
  }
}

byId('usb-device').addEventListener('change', event => {
  usbSelection = event.target.value;
  usbSavedName = combinedDevices().find(device => device.id === usbSelection)?.name || '';
});
byId('refresh-usb').addEventListener('click', async () => {
  refreshUsb();
  if (!navigator.mediaDevices?.getUserMedia) {
    byId('usb-feedback').textContent = 'A webcam do navegador exige HTTPS ou localhost.';
    return;
  }
  let stream;
  try {
    byId('usb-feedback').textContent = 'Aguardando permissão do navegador…';
    stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
    await listBrowserDevices();
    byId('usb-feedback').textContent = 'Lista de câmeras atualizada.';
  } catch {
    byId('usb-feedback').textContent = 'Confira a permissão de câmera do navegador.';
  } finally {
    stream?.getTracks().forEach(track => track.stop());
  }
});
if (admin) {
  setInterval(refreshUsb, 5000);
  setInterval(listBrowserDevices, 5000);
  navigator.mediaDevices?.addEventListener('devicechange', listBrowserDevices);
}

function requireBrowserCamera() {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error('A webcam exige HTTPS ou localhost e um navegador compatível.');
  }
}

function releaseBrowserCamera(id) {
  const session = browserSessions.get(id);
  if (!session) return;
  browserSessions.delete(id);
  clearTimeout(session.timer);
  session.stream.getTracks().forEach(track => track.stop());
  session.video.srcObject = null;
}

async function startBrowserCamera(id, deviceId) {
  requireBrowserCamera();
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  const stream = await navigator.mediaDevices.getUserMedia({
    video: deviceId ? { deviceId: { exact: deviceId } } : true, audio: false,
  });
  let token;
  try {
    video.srcObject = stream;
    await video.play();
    ({ token } = await post('/api/cameras/' + id + '/start'));
    if (!token) throw new Error('Não foi possível iniciar a sessão de vídeo.');
    releaseBrowserCamera(id);
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    const session = { stream, video, token, timer: null };
    browserSessions.set(id, session);
    async function upload() {
      if (browserSessions.get(id) !== session) return;
      try {
        if (video.videoWidth && video.videoHeight) {
          canvas.width = Math.min(800, video.videoWidth);
          canvas.height = Math.round(canvas.width * video.videoHeight / video.videoWidth);
          context.drawImage(video, 0, 0, canvas.width, canvas.height);
          await post('/api/browser/' + id + '/frame', { token, image: canvas.toDataURL('image/jpeg', 0.75).split(',')[1] });
        }
        if (browserSessions.get(id) === session) session.timer = setTimeout(upload, 150);
      } catch (error) {
        releaseBrowserCamera(id);
        feedback('A transmissão da webcam foi interrompida. Inicie novamente.');
      }
    }
    stream.getVideoTracks()[0].addEventListener('ended', () => {
      if (browserSessions.get(id) === session) {
        releaseBrowserCamera(id);
        post('/api/browser/' + id + '/close', { token }).catch(() => {});
      }
    });
    upload();
  } catch (error) {
    stream.getTracks().forEach(track => track.stop());
    if (token) await post('/api/browser/' + id + '/close', { token }).catch(() => {});
    throw error;
  }
}

window.addEventListener('pagehide', () => {
  for (const [id, session] of browserSessions) {
    fetch('/api/browser/' + id + '/close', {method:'POST',keepalive:true,
      headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({token:session.token})}).catch(()=>{});
    releaseBrowserCamera(id);
  }
});

byId('discover').addEventListener('click', async () => {
  const button = byId('discover');
  button.disabled = true;
  byId('results').textContent = 'Pesquisando na rede local…';
  try {
    const result = await post('/api/discover');
    const area = byId('results');
    area.replaceChildren();
    if (!result.addresses.length) area.textContent = 'Nenhuma câmera ONVIF encontrada. Informe o IP manualmente.';
    for (const address of result.addresses) {
      const choice = document.createElement('button');
      choice.type = 'button';
      choice.className = 'secondary';
      choice.textContent = address;
      choice.addEventListener('click', () => { byId('host').value = address; });
      area.append(choice);
    }
  } catch (error) {
    byId('results').textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

let visitCursor = '';
let previousPage = '';
let nextCursor = '';
let visitRequest = 0;
let timelineSource='';
function updateTimeline(camera){
  const key=[camera.id,camera.type,camera.channel].join('/');
  byId('timeline-source').textContent=camera.name+(camera.type==='intelbras'?' · Canal '+camera.channel:'');
  if(key===timelineSource)return;
  timelineSource=key;
  visitRequest++;
  previousPage=visitCursor=nextCursor=lastTimeline='';
  byId('events').scrollTop=0;
  byId('visits').replaceChildren();
  byId('reader-state').textContent='';
  byId('audio-info').textContent='';
  byId('no-visits').hidden=true;
  byId('newer').disabled=byId('older').disabled=true;
  if(!byId('vehicle-panel').hidden)readVisits();
}
async function readVisits() {
  const requestId = ++visitRequest;
  try {
    const response = await fetch('/api/vehicles?camera='+selected+visitCursor, {cache:'no-store', signal:AbortSignal.timeout(5000)});
    if (!response.ok) throw Error();
    const page = await response.json();
    if (requestId !== visitRequest) return;
    const camera=currentCamera();
    if(!camera || page.entries.some(row=>row.camera!==camera.id ||
      row.channel!==(camera.type==='intelbras'?camera.channel:null)))return;
    byId('reader-state').textContent = page.state;
    const key = JSON.stringify(page.entries) + visitCursor + page.more;
    if (previousPage === key) return;
    previousPage = key;
    byId('newer').disabled = !visitCursor;
    byId('older').disabled = !page.more;
    nextCursor = page.more ? '&before=' + page.entries.at(-1).id : '';
    byId('no-visits').hidden = !!page.entries.length;
    const list = byId('visits');
    const scroll = list.scrollTop;
    list.replaceChildren();
    for (const entry of page.entries) {
      const row = document.createElement('li');
      row.className = entry.kind.toLowerCase();
      const title = document.createElement('strong');
      title.textContent = entry.kind + ' · ' + entry.activity.toLowerCase();
      const detail = document.createElement('small');
      detail.textContent = entry.name + (entry.channel ? ' · Canal ' + entry.channel : '') +
        ' · ' + new Date(entry.stamp*1000).toLocaleString('pt-BR');
      row.append(title, detail);
      if(entry.estimate){
        const estimate=document.createElement('small');
        estimate.textContent=entry.estimate;
        row.append(estimate);
      }
      list.append(row);
    }
    list.scrollTop = scroll;
  } catch {
    if (requestId === visitRequest) byId('reader-state').textContent = 'Registros indisponíveis';
  }
}
function selectTimeline(vehicles) {
  byId('events-tab').setAttribute('aria-pressed', String(!vehicles));
  byId('vehicles-tab').setAttribute('aria-pressed', String(vehicles));
  byId('event-panel').hidden = vehicles;
  byId('vehicle-panel').hidden = !vehicles;
  if (vehicles) readVisits();
}
byId('vehicles-tab').onclick = () => selectTimeline(true);
byId('events-tab').onclick = () => selectTimeline(false);
byId('older').onclick = () => { visitCursor = nextCursor; byId('visits').scrollTop = 0; readVisits(); };
byId('newer').onclick = () => { visitCursor = ''; byId('visits').scrollTop = 0; readVisits(); };
setInterval(() => { if (!byId('vehicle-panel').hidden && !visitCursor) readVisits(); }, 2500);

let tgData, tgRoute;
function showDestination(route){
  tgRoute=route;
  const list=byId('tg-routes');
  list.replaceChildren();
  for(const item of tgData.routes){
    const button=document.createElement('button');
    button.textContent=item.name;
    button.setAttribute('aria-pressed',String(item===route));
    const info=document.createElement('small');
    const n=cameras.filter(c=>item.ids?.includes(c.id)).length;
    const count=item.ids===null?'Todas as câmeras':n===1?'1 câmera':n+' câmeras';
    info.textContent=(item.enabled?'Ativo':'Inativo')+' · '+count+' · '+(item.photos?'Com foto':'Só texto')+' · '+(item.falls_only?'Quedas':'Todos os alertas');
    button.append(info);
    button.onclick=()=>showDestination(item);
    list.append(button);
  }
  byId('tg-photos-all').hidden=!tgData.routes.some(r=>r.enabled && !r.photos);
  byId('tg-form').reset();
  byId('tg-name').value=route?.name||'';
  byId('tg-help').open=!tgData.routes.length;
  byId('tg-link').open=!route;
  byId('tg-chat').value=route?.chat||'';
  telegramInstructions();
  const bot=byId('tg-bot');
  bot.replaceChildren(new Option('Inserir novo token',''));
  for(const r of tgData.routes.filter(r=>r.saved)){
    bot.add(new Option(r===route?'Manter bot deste destino':'Usar bot de '+r.name,r.id));
  }
  bot.value=route?.saved?route.id:'';
  bot.onchange();
  byId('tg-future-label').hidden=route?.ids!==null;
  byId('tg-future').checked=route?.ids===null;
  byId('tg-future').onchange();
  cameraPicker(byId('tg-cameras'),route?.ids??(route?cameras.map(c=>c.id):[]));
  byId('tg-events').value=route?.falls_only?'fall':'all';
  byId('tg-photos').checked=route?!!route.photos:true;
  updatePhotoTest();
  byId('tg-offline').checked=!!route?.offline;
  byId('tg-enabled').checked=!!route?.enabled;
  byId('tg-delete').hidden=!route;
  byId('tg-result').textContent=route?.status||'';
  byId('tg-dialog').scrollTop=0;
}
function telegramInstructions(){
  const kind=byId('tg-kind').value;
  byId('tg-instructions').textContent={
    group:'Adicione seu bot ao grupo e permita que envie mensagens. No grupo, envie o comando abaixo trocando SeuBot pelo usuário do bot, sem repetir o @.',
    channel:'Adicione seu bot como administrador com permissão para publicar mensagens. Publique somente o código abaixo no canal, fora dos comentários. Após localizar, apague a publicação.',
    private:'Peça à pessoa que abra seu bot, toque em Iniciar e envie somente o código abaixo na conversa com ele.'
  }[kind];
  byId('tg-command').textContent=(kind==='group'?'/vincular@SeuBot ':'')+tgData.code;
}
byId('tg-kind').onchange=telegramInstructions;
byId('tg-renew').onclick=async()=>{
  const snapshot=tgData;
  try {
    const response=await fetch('/api/telegram',{cache:'no-store'});
    if(!response.ok)throw new Error();
    const data=await response.json();
    if(tgData!==snapshot)return;
    tgData.code=data.code;
    telegramInstructions();
    byId('tg-result').textContent='Novo código gerado. Envie no destino escolhido.';
  } catch { byId('tg-result').textContent='Não foi possível renovar o código.'; }
};
byId('tg-bot').onchange=()=>{
  byId('tg-token').value='';
  byId('tg-token').required=!byId('tg-bot').value;
  byId('tg-token-label').hidden=!!byId('tg-bot').value;
};
byId('tg-future').onchange=()=>byId('tg-cameras').hidden=byId('tg-future').checked;
byId('tg-photos-all').onclick=async()=>{
  const routes=tgData.routes.filter(r=>r.enabled && !r.photos);
  if(!routes.length || !confirm('Compartilhar fotos dos próximos alertas com '+routes.map(r=>r.name).join(', ')+'? As câmeras e filtros serão mantidos. Edições não salvas serão descartadas.'))return;
  try{
    tgData=await post('/api/telegram',{action:'enable_photos',routes:routes.map(r=>r.id)});
    showDestination(tgData.routes.find(r=>r.id===tgRoute?.id)||tgData.routes[0]);
    byId('tg-result').textContent='Fotos ativadas. Confira as câmeras e o filtro de ocorrências em cada destino.';
  }catch(e){byId('tg-result').textContent=e.message;}
};
byId('tg-new').onclick=()=>showDestination(null);
byId('telegram').onclick=async()=>{
  try {
    const response=await fetch('/api/telegram',{cache:'no-store'});
    const data=await response.json();
    if(!response.ok) throw new Error(data.error);
    tgData=data;
    showDestination(data.routes[0]);
    byId('tg-dialog').showModal();
  } catch(e){alert(e.message);}
};
function updatePhotoTest(){
  byId('tg-photo-test').hidden=!byId('tg-photos').checked;
  const checked=[...byId('tg-cameras').querySelectorAll('.pick-camera:checked')].map(el=>Number(el.value));
  const choices=cameras.filter(c=>c.live && c.type!=='simulation' && (byId('tg-future').checked || checked.includes(c.id)));
  byId('tg-photo-camera').replaceChildren(new Option('Escolha uma câmera ao vivo',''),...choices.map(c=>new Option(c.name,c.id)));
}
byId('tg-photos').onchange=updatePhotoTest;
byId('tg-cameras').addEventListener('change',updatePhotoTest);
byId('tg-future').addEventListener('change',updatePhotoTest);
byId('tg-send-photo').onclick=()=>telegramAction('test_photo');
byId('tg-dialog').onclose=()=>byId('tg-form').reset();
async function telegramAction(action){
  if(action==='delete' && !confirm('Excluir o destino “'+tgRoute.name+'”? As câmeras serão preservadas.'))return;
  const result=byId('tg-result');
  const future=byId('tg-future').checked;
  const ids=[...byId('tg-cameras').querySelectorAll('.pick-camera:checked')].map(i=>Number(i.value));
  const camera=Number(byId('tg-photo-camera').value);
  if(action==='test_photo'){
    if(!camera){result.textContent='Escolha uma câmera real ao vivo.';return;}
    if(!confirm('Enviar a imagem atual de '+byId('tg-photo-camera').selectedOptions[0].text+' para o chat '+byId('tg-chat').value+'?'))return;
    if(future && !ids.includes(camera))ids.push(camera);
  }
  const controls=byId('tg-dialog').querySelectorAll('button,input,select');
  controls.forEach(b=>b.disabled=true);
  const snapshot=tgData;
  result.textContent='Aguarde…';
  try {
    const data=await post('/api/telegram',{action,camera,id:tgRoute?.id||'',name:byId('tg-name').value,
      reuse:byId('tg-bot').value,token:byId('tg-token').value,chat:byId('tg-chat').value,
      kind:byId('tg-kind').value,code:tgData.code,enabled:byId('tg-enabled').checked,ids:future && action!=='test_photo'?null:ids,include_future:future,
      photos:byId('tg-photos').checked,offline:byId('tg-offline').checked,
      falls_only:byId('tg-events').value==='fall'});
    if(tgData!==snapshot)return;
    if(action==='find'){
      byId('tg-chat').value=data.chat;
      tgData.code=data.code;
      telegramInstructions();
      byId('tg-link').open=false;
      result.textContent='Chat encontrado. Envie um teste antes de salvar.';
    } else if(action==='test_photo')result.textContent='Foto enviada. Confira o destino e salve a configuração.';
    else if(action==='test') result.textContent='Teste enviado. Confira no Telegram.';
    else {
      tgData=data;
      showDestination(data.routes.find(r=>r.id===data.selected)||data.routes[0]);
      result.textContent=action==='delete'?'Destino excluído.':tgRoute?.enabled?'Destino salvo. Alertas ativos.':'Destino salvo sem envio de alertas.';
    }
  }catch(e){result.textContent=e.message;}
  finally{controls.forEach(b=>b.disabled=false);}
}
byId('tg-find').onclick=()=>telegramAction('find');
byId('tg-test').onclick=()=>telegramAction('test');
byId('tg-delete').onclick=()=>telegramAction('delete');
byId('tg-form').onsubmit=e=>{e.preventDefault();telegramAction('save');};

const ideaResult=byId('idea-result');
function feedbackReady(ready){
  byId('idea-submit').disabled=!ready;
  byId('idea-remove').hidden=!ready;
  byId('idea-settings').open=admin && !ready;
  ideaResult.textContent=ready?'':'Envio indisponível. Um administrador precisa configurar o GitHub.';
}
byId('suggestions').onclick=async()=>{
  byId('suggestion-dialog').showModal();
  byId('idea-submit').disabled=true;
  try{
    const response=await fetch('/api/suggestions',{cache:'no-store'});
    feedbackReady((await response.json()).ready);
  }catch{feedbackReady(false);}
};
byId('idea-kind').onchange=()=>{
  byId('idea-label').textContent=byId('idea-kind').value==='Erro'?
    'O que aconteceu? Quais passos reproduzem o erro?':'Qual melhoria você gostaria de ver?';
};
byId('suggestion-dialog').onclose=()=>{byId('idea-token').value='';byId('idea-confirm').checked=false;};
async function saveIntegration(remove){
  const token=remove?'':byId('idea-token').value.trim();
  if(!remove && !token){ideaResult.textContent='Informe um token.';return;}
  if(remove && !confirm('Desconectar o envio para todos?'))return;
  try{
    const data=await post('/api/suggestions',{token});
    feedbackReady(data.ready);
    ideaResult.textContent=data.ready?'Token salvo. As permissões serão verificadas no envio.':'Envio desconectado.';
  }catch(e){ideaResult.textContent=e.message;}
  finally{byId('idea-token').value='';}
}
byId('idea-save').onclick=()=>saveIntegration(false);
byId('idea-remove').onclick=()=>saveIntegration(true);
byId('feedback-form').onsubmit=async e=>{
  e.preventDefault();
  byId('idea-submit').disabled=true;
  ideaResult.textContent='Enviando…';
  try{
    const result=await post('/api/suggestions',{kind:byId('idea-kind').value,title:byId('idea-title').value,
      message:byId('idea-message').value,confirmed:byId('idea-confirm').checked});
    ideaResult.textContent='Publicado no GitHub · #'+result.number;
    byId('feedback-form').reset();
    byId('idea-kind').onchange();
  }catch(e){ideaResult.textContent=e.message;}
  finally{byId('idea-submit').disabled=false;}
};
document.querySelectorAll('[data-close]').forEach(button => {
  button.onclick = () => button.closest('dialog').close();
});
byId('logout').onclick = async () => {
  for (const [id,session] of browserSessions) {
    await post('/api/browser/' + id + '/close',{token:session.token}).catch(()=>{});
    releaseBrowserCamera(id);
  }
  await post('/logout');
  location.replace('/login');
};
byId('add-camera').onclick = () => {
  const source = byId('new-source');
  source.replaceChildren(new Option('Configurar nova fonte',''));
  for (const camera of cameras.filter(c => c.type === 'intelbras')) {
    source.add(new Option('Usar DVR de ' + camera.name, camera.id));
  }
  byId('new-name').value = 'Câmera ' + (Math.max(0,...cameras.map(c=>c.id))+1);
  byId('new-channel-field').hidden = true;
  byId('add-result').textContent = '';
  byId('camera-dialog').showModal();
};
byId('new-source').onchange = event => {
  byId('new-channel-field').hidden = !event.target.value;
};
byId('add-form').onsubmit = async event => {
  event.preventDefault();
  const source = Number(byId('new-source').value) || null;
  const button = event.submitter;
  button.disabled = true;
  try {
    const result = await post('/api/cameras', {name:byId('new-name').value,source,channel:Number(byId('new-channel').value)});
    byId('camera-dialog').close();
    selected = result.id;
    await refresh();
    selectCamera(result.id);
    if (!source) byId('config').scrollIntoView({block:'center'});
  } catch (error) { byId('add-result').textContent = error.message; }
  finally { button.disabled = false; }
};
function userList(data) {
  const list = byId('viewer-list');
  list.replaceChildren();
  for (const {name,admin:isAdmin} of data.users) {
    const row = document.createElement('div');
    row.className = 'user-row';
    const label = document.createElement('strong');
    label.textContent = name;
    const badge = document.createElement('span');
    badge.className = 'badge'+(isAdmin?' live':'');
    badge.textContent = isAdmin?'Administrador':'Visualizador';
    row.append(label,badge);
    list.append(row);
    if (name===document.querySelector('.account strong').textContent) continue;
    const role=document.createElement('button');
    role.className='secondary';
    role.textContent=isAdmin?'Tornar visualizador':'Tornar administrador';
    role.onclick=async()=>{
      if(!confirm(role.textContent+' · '+name+'? A sessão desse usuário será encerrada.'))return;
      try{ userList(await post('/api/users',{name,change_role:true,admin:!isAdmin})); }
      catch(e){ byId('user-result').textContent=e.message; }
    };
    row.append(role);
    if (isAdmin) continue;
    const button = document.createElement('button');
    button.className = 'secondary';
    button.textContent = 'Revogar acesso';
    button.onclick = async () => {
      if (confirm('Revogar o acesso de ' + name + '?')) userList(await post('/api/users',{name,remove:true}));
    };
    row.append(button);
  }
}
byId('users').onclick = async () => {
  byId('user-result').textContent = '';
  userList(await (await fetch('/api/users')).json());
  byId('user-dialog').showModal();
};
byId('user-form').onsubmit = async event => {
  event.preventDefault();
  try {
    const grant=byId('new-role').value==='admin';
    if(grant && !confirm('Conceder acesso administrativo total a esta conta?'))return;
    userList(await post('/api/users',{name:byId('viewer').value,admin:grant,password:byId('viewer-password').value}));
    byId('user-form').reset();
    byId('user-result').textContent = 'Usuário criado.';
  } catch (error) { byId('user-result').textContent = error.message; }
};

let deletion;
function requestDeletion(item){
  deletion=item;
  byId('delete-title').textContent='Excluir “'+item.name+'”?';
  byId('delete-detail').textContent='A câmera sairá do painel, perderá as configurações e deixará de ser monitorada.';
  byId('delete-error').textContent='';
  byId('delete-dialog').showModal();
}
byId('confirm-delete').onclick=async()=>{
  const item=deletion;
  byId('confirm-delete').disabled=true;
  try {
    await post('/api/cameras/'+item.id+'/delete',{name:item.name});
    releaseBrowserCamera(item.id);
    byId('delete-dialog').close();
    await refresh();
  } catch(e){byId('delete-error').textContent=e.message;}
  finally { byId('confirm-delete').disabled=false; }
};

let groupSnapshot=[];
const groupChecks=()=>[...byId('group-members').querySelectorAll('input')];
function syncMembers(){
  byId('toggle-members').textContent=groupChecks().every(c=>c.checked)?'Desmarcar todas':'Marcar todas';
}
function loadGroup(){
  const group=byId('group-select').value;
  byId('group-name').value=group;
  byId('ungroup').hidden=!group;
  byId('org-error').textContent='';
  const members=byId('group-members');
  members.replaceChildren();
  for(const camera of groupSnapshot){
    const row=document.createElement('label');
    row.className='check member';
    const check=document.createElement('input');
    check.type='checkbox';
    check.value=camera.id;
    check.checked=Boolean(group && camera.group===group);
    check.onchange=syncMembers;
    const name=document.createElement('span');
    name.textContent=camera.name;
    const info=document.createElement('small');
    info.textContent=[camera.group||'Sem grupo',camera.type==='intelbras'?'Canal '+camera.channel:''].filter(Boolean).join(' · ');
    name.append(info);
    row.append(check,name);
    members.append(row);
  }
  syncMembers();
}
byId('toggle-members').onclick=()=>{
  const checked=!groupChecks().every(c=>c.checked);
  groupChecks().forEach(i=>{i.checked=checked;});
  syncMembers();
};
byId('group-select').onchange=loadGroup;
byId('organize').onclick=()=>{
  groupSnapshot=cameras.slice();
  const groups=[...new Set(cameras.map(c=>c.group).filter(Boolean))];
  byId('group-select').replaceChildren(new Option('＋ Novo grupo',''),...groups.map(g=>new Option(g,g)));
  byId('group-select').value=currentCamera()?.group||'';
  loadGroup();
  byId('organization').showModal();
};
async function saveGroup(remove){
  const group=byId('group-select').value;
  const name=remove?'':byId('group-name').value.trim();
  const ids=groupChecks().filter(i=>i.checked).map(i=>Number(i.value));
  const moves=groupSnapshot.filter(c=>ids.includes(c.id) && c.group && c.group!==group);
  if(!remove && (!name||!ids.length)){
    byId('org-error').textContent='Informe o nome e marque pelo menos uma câmera.';
    return;
  }
  if(remove && !confirm('Desagrupar todas as câmeras de “'+group+'”? Nenhuma câmera será excluída.'))return;
  if(!remove && moves.length && !confirm('Mover de outros grupos para “'+name+'” as câmeras '+moves.map(c=>c.name).join(', ')+'?'))return;
  try{
    await post('/api/groups',{group,name,ids,previous:groupSnapshot.map(c=>[c.id,c.group||''])});
    collapsed.delete(name);
    byId('organization').close();
    await refresh();
  }catch(e){byId('org-error').textContent=e.message;}
}
byId('ungroup').onclick=()=>saveGroup(true);
byId('organization-form').onsubmit=event=>{event.preventDefault();saveGroup(false);};

function loadSchedule(item) {
  byId('pause-enabled').checked=!!item.pause;
  byId('pause-label').value=item.pause?.name || 'Feira';
  byId('pause-day').value=item.pause?.day ?? 4;
  byId('pause-start').value=item.pause?.start || '04:00';
  byId('pause-end').value=item.pause?.end || '17:00';
  byId('pause-enabled').onchange();
  byId('schedule-result').textContent='';
}
byId('pause-enabled').onchange=()=>{
  byId('pause-fields').hidden=byId('pause-fields').disabled=!byId('pause-enabled').checked;
};
function scheduleValue(){
  return byId('pause-enabled').checked ? {name:byId('pause-label').value.trim(),
    day:Number(byId('pause-day').value),start:byId('pause-start').value,end:byId('pause-end').value} : null;
}
byId('save-schedule').onclick=async()=>{
  const camera=currentCamera();
  try{
    await post('/api/cameras/'+camera.id+'/organization',{channel:camera.channel,pause:scheduleValue()});
    byId('schedule-result').textContent='Agenda salva.';
    await refresh();
  }catch(e){byId('schedule-result').textContent=e.message;}
};

let rotation=null;
const rotationKey='glb-rotation-'+document.querySelector('.account strong').textContent;
byId('sequence').onclick=()=>{
  let saved = {};
  try { saved=JSON.parse(localStorage.getItem(rotationKey)) || {}; } catch {}
  byId('seconds').value=saved.seconds || 30;
  byId('rotation-error').textContent=drawing ? 'Salve ou cancele o desenho antes de iniciar.' : '';
  cameraPicker(byId('rotation-options'),saved.ids);
  byId('rotation-dialog').showModal();
};
function cameraPicker(options,ids){
  options.replaceChildren();
  const groups=new Map();
  for (const c of cameras) {
    const group=c.group||'';
    if (!groups.has(group)) groups.set(group,[]);
    groups.get(group).push(c);
  }
  function checkbox(label) {
    const line=document.createElement('label');
    const input=document.createElement('input');
    input.type='checkbox';
    line.className='check';
    line.append(input,label);
    options.append(line);
    return input;
  }
  for(const [group,members] of groups){
    const all=checkbox(group || 'Sem grupo');
    all.parentElement.classList.add('check-group');
    const children=members.map(c=>{
      const child=checkbox(c.name+(c.live?'':' · sem vídeo'));
      child.value=c.id;
      child.className='pick-camera';
      child.checked=ids ? ids.includes(c.id) : c.live;
      return child;
    });
    const sync=()=>{
      all.checked=children.every(i=>i.checked);
      all.indeterminate=!all.checked && children.some(i=>i.checked);
    };
    all.onchange=()=>children.forEach(i=>{i.checked=all.checked;});
    children.forEach(i=>{i.onchange=sync;});
    sync();
  }
}
function advance(step=1){
  if(!rotation)return;
  const r=rotation;
  for(let n=0;n<r.ids.length;n++){
    r.index=(r.index+step+r.ids.length)%r.ids.length;
    const id=r.ids[r.index];
    if(cameras.some(c=>c.id===id && c.live)){
      if(selected!==id) selectCamera(id);
      r.remaining=r.seconds;
      r.until=Date.now()+r.seconds*1000;
      return;
    }
  }
}
function tick(){
  const r=rotation;
  if(!r)return;
  if(!r.paused && (Date.now()>=r.until || !currentCamera()?.live)) advance();
  const left=r.paused ? r.remaining : Math.max(0, Math.ceil((r.until-Date.now())/1000));
  byId('rotation-count').textContent=currentCamera()?.live ?
    (r.index+1)+' / '+r.ids.length+' · '+left+' s' : 'Aguardando vídeo';
}
byId('rotation-form').onsubmit=event=>{
  event.preventDefault();
  const ids=Array.from(byId('rotation-options').querySelectorAll('.pick-camera:checked'),i=>Number(i.value));
  const seconds=Number(byId('seconds').value);
  if(drawing || saving || !ids.some(id=>cameras.some(c=>c.id===id && c.live))){
    byId('rotation-error').textContent=drawing || saving ? 'Conclua a edição da área.' : 'Escolha pelo menos uma câmera ao vivo.';
    return;
  }
  localStorage.setItem(rotationKey,JSON.stringify({ids,seconds}));
  byId('rotation-dialog').close();
  rotation={ids,seconds,previous:selected,index:-1,paused:false};
  stopAudio();
  document.body.classList.add('rotating');
  byId('rotation-bar').hidden=false;
  paintZone();
  byId('hold-feed').textContent='Pausar';
  document.documentElement.requestFullscreen?.().catch(()=>{});
  advance();
  tick();
  rotation.timer=setInterval(tick,250);
};
byId('show-areas').onchange=paintZone;
byId('prev-feed').onclick=()=>{advance(-1);tick();};
byId('next-feed').onclick=()=>{advance();tick();};
byId('hold-feed').onclick=()=>{
  const r=rotation;
  if(!r)return;
  if(!r.paused) r.remaining=Math.max(1,Math.ceil((r.until-Date.now())/1000));
  else r.until=Date.now()+r.remaining*1000;
  r.paused=!r.paused;
  byId('hold-feed').textContent=r.paused?'Retomar':'Pausar';
  tick();
};
function endRotation(){
  if(!rotation)return;
  const previous=rotation.previous;
  clearInterval(rotation.timer);
  rotation=null;
  document.body.classList.remove('rotating');
  byId('rotation-bar').hidden=true;
  setTimeout(showPendingUpdate,0);
  paintZone();
  if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});
  if(cameras.length) selectCamera(cameras.some(c=>c.id===previous)?previous:cameras[0].id);
}
byId('end-feed').onclick=endRotation;
document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement)endRotation();});
document.addEventListener('keydown',e=>{if(e.key==='Escape')endRotation();});

let updateVersion='', updateTimer, announcedVersion='', pendingUpdate=null;
const updateDialog=byId('update-dialog');
const updateNotice=byId('update-notice');
let lastRelease=null, updateRequest=0;
function updateBadge(data){
  if(data.error || (!data.busy && typeof data.available!=='boolean'))return;
  lastRelease=data.available && !data.busy?data:null;
  updateNotice.hidden=!lastRelease;
  updateNotice.textContent=lastRelease?'↑ Atualização disponível · v'+data.latest:'';
  if(!lastRelease)pendingUpdate=null;
}
updateNotice.onclick=()=>{if(lastRelease)displayUpdate(lastRelease);};
function displayUpdate(data){
  updateBadge(data);
  const available=data.available && !data.busy;
  updateVersion=data.latest;
  if(available){
    announcedVersion=data.latest;
    pendingUpdate=null;
  }
  byId('update-title').textContent=data.busy?'Atualizando GLB Solutions':available?'Atualização disponível':'Atualizações';
  byId('update-message').textContent=data.error || (data.busy?'Acompanhe o andamento abaixo.':
    available?'Nova versão oficial · '+data.latest+(data.managed?'':' · Instale pelo servidor.'):
    'Seu painel está atualizado.');
  byId('update-status').textContent=data.status||'';
  byId('update-apply').hidden=byId('update-warning').hidden=!(available && data.managed);
  if(!updateDialog.open)updateDialog.showModal();
  clearTimeout(updateTimer);
  if(data.busy)updateTimer=setTimeout(()=>checkUpdates('status'),3000);
}
async function checkUpdates(mode){
  if(!admin)return;
  if(mode==='auto' && (updateDialog.open || document.hidden))return;
  const requestId=++updateRequest;
  if(mode==='manual')displayUpdate({error:'Consultando versões oficiais…'});
  try{
    const query=mode==='status'?'?status=1':mode==='manual'?'?force=1':'';
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),15000);
    let response;
    try{response=await fetch('/api/updates'+query,{cache:'no-store',signal:controller.signal});}
    finally{clearTimeout(timeout);}
    if(response.status===401){location.replace('/login');return;}
    const data=await response.json();
    if(requestId!==updateRequest)return;
    if(!response.ok && mode==='status')throw new Error();
    if(response.ok)updateBadge(data);
    if(mode==='auto'){
      if(!data.available && !data.busy)return;
      if(data.available && announcedVersion===data.latest)return;
      pendingUpdate=data;
      showPendingUpdate();
      return;
    }
    if(mode==='status' && !data.busy){await checkUpdates('manual');return;}
    if(updateDialog.open)displayUpdate(data);
  }catch(e){
    if(requestId!==updateRequest)return;
    if(mode==='status' && updateDialog.open){
      byId('update-message').textContent='Aguardando o servidor reiniciar…';
      updateTimer=setTimeout(()=>checkUpdates('status'),3000);
    }else if(mode==='manual' && updateDialog.open)displayUpdate({error:'Não foi possível verificar atualizações.'});
  }
}
updateDialog.onclose=()=>clearTimeout(updateTimer);
byId('backup').onclick=()=>{
  byId('backup-status').textContent='';
  byId('backup-file').value='';
  byId('backup-dialog').showModal();
};
async function backupAction(restore){
  const status=byId('backup-status');
  const file=byId('backup-file').files[0];
  if(restore && (!file || file.size>1900000)){
    status.textContent='Selecione um backup .glb de até 1,9 MB.';
    return;
  }
  if(restore && !confirm('Substituir todas as configurações de câmera e Telegram pelo backup?'))return;
  byId('export-settings').disabled=byId('restore-settings').disabled=true;
  try{
    if(restore){
      await post('/api/backup',{action:'restore',backup:await file.text()});
      location.reload();
    }else{
      const data=await post('/api/backup',{action:'export'});
      const a=document.createElement('a');
      a.href=URL.createObjectURL(new Blob([data.backup],{type:'application/octet-stream'}));
      a.download='GLB-'+new Date().toISOString().replace(/[:.]/g,'-')+'.glb';
      a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      status.textContent='Confira o arquivo na pasta de downloads.';
    }
  }catch(error){status.textContent=error.message;}
  finally{byId('export-settings').disabled=byId('restore-settings').disabled=false;}
}
byId('export-settings').onclick=()=>backupAction(false);
byId('restore-settings').onclick=()=>backupAction(true);
byId('updates').onclick=()=>checkUpdates('manual');
byId('update-apply').onclick=async()=>{
  byId('update-apply').disabled=true;
  try{displayUpdate(await post('/api/updates',{version:updateVersion}));}
  catch(e){displayUpdate({error:e.message});}
  finally{byId('update-apply').disabled=false;}
};
if(new URLSearchParams(location.search).has('welcome')){
  history.replaceState(null,'','/');
}
function showPendingUpdate(){
  if(!pendingUpdate || document.hidden || drawing || rotation || document.querySelector('dialog[open]'))return;
  const data=pendingUpdate;
  pendingUpdate=null;
  displayUpdate(data);
}
if(admin){
  checkUpdates('auto');
  setInterval(()=>checkUpdates('auto'),120000);
  window.addEventListener('online',()=>checkUpdates('auto'));
  window.addEventListener('focus',()=>checkUpdates('auto'));
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden){showPendingUpdate();checkUpdates('auto');}
  });
  document.addEventListener('close',()=>setTimeout(showPendingUpdate,0),true);
}

async function poll() {
  await refresh();
  setTimeout(poll, 600);
}
poll();
