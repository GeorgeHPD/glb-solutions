if(admin){
  const panel=byId('server-panel'), refreshLabel=byId('server-refresh');
  let timer, generation=0;
  const unit=n=>n===null?'—':n.toLocaleString('pt-BR',{maximumFractionDigits:1});
  const gb=n=>unit(n/1073741824)+' GiB';
  function textElement(tag,text){
    const el=document.createElement(tag);
    el.textContent=text;
    return el;
  }
  function card(label,value,detail,load){
    const section=document.createElement('section');
    section.append(textElement('small',label),textElement('strong',value));
    if(load!=null){
      const bar=document.createElement('progress');
      bar.max=100;
      bar.value=load;
      bar.setAttribute('aria-label',label);
      if(load>=85)bar.className='heavy';
      section.append(bar);
    }
    section.append(textElement('small',detail));
    return section;
  }
  function aiCard(label,s){
    const ms=s.mean===null?'Sem consultas':s.mean.toLocaleString('pt-BR')+' s em média';
    return card(label+' · '+s.active+' em análise',ms,
      s.total+' consultas · '+s.errors+' falhas · '+s.uncertain+' inconclusivas');
  }
  function renderStats(data){
    const up=Math.floor(data.uptime/60);
    refreshLabel.textContent='Atualizado às '+new Date().toLocaleTimeString('pt-BR')+
      ' · Servidor ligado há '+Math.floor(up/1440)+' d '+Math.floor(up%1440/60)+' h '+up%60+' min';
    byId('server-stats').replaceChildren(
      card('Processador',unit(data.cpu)+'%',data.cores+' núcleos lógicos',data.cpu),
      card('Memória RAM',unit(data.ram)+'%',gb(data.ramAvailable)+' livres de '+gb(data.ramTotal),data.ram),
      card('Volume de dados',unit(data.disk)+'%',gb(data.diskUsed)+' usados de '+gb(data.diskTotal),data.disk),
      card('Temperatura da CPU',data.temp==null?'—':unit(data.temp)+' °C',data.temp==null?'Sensor indisponível':'Maior leitura atual'));
    const reserved=data.diskTotal-data.diskUsed-data.diskFree;
    const physical=data.disks.length?'Discos associados ao volume (GB decimais) · '+
      data.disks.map(bytes=>unit(bytes/1e9)+' GB').join(' + '):'Capacidade física indisponível';
    byId('server-storage').textContent=physical+'. Volume da aplicação · '+gb(data.diskFree)+' disponíveis'+
      (reserved>1048576?' e '+gb(reserved)+' reservados':'')+'. A porcentagem considera apenas o volume, que pode ocupar parte do disco.';
    byId('server-processes').replaceChildren(...data.processes.map(proc=>{
      const row=document.createElement('tr');
      for(const value of [proc.name,proc.pid,unit(proc.cpu)+'%',unit(proc.rss/1048576)+' MiB']){
        row.append(textElement('td',value));
      }
      return row;
    }));
    byId('server-load').textContent=(data.cpu>=90?'CPU alta nesta leitura. Compare várias leituras para confirmar se o uso persiste. ':'')+
      (data.processes.length?'Amostra de 1 segundo · processos visíveis ao serviço. 100% equivale a todos os núcleos.':'Sem processos disponíveis para medição.');
    byId('server-model').textContent=data.model;
    byId('server-ai').replaceChildren(aiCard('Quedas',data.ai.falls),aiCard('Veículos',data.ai.vehicles));
    byId('server-streams').replaceChildren(...data.cameras.map(c=>{
      const row=document.createElement('tr');
      for(const value of [c.name,c.live?'Ao vivo':'Sem vídeo',c.resolution||'—',c.live?unit(c.fps):'—',c.review||c.status]){
        row.append(textElement('td',value));
      }
      if(c.live)row.children[1].className='perf-live';
      return row;
    }));
    byId('server-queues').textContent='Envios na fila · Telegram '+data.telegram+' · WhatsApp '+data.whatsapp;
  }
  async function sample(){
    clearTimeout(timer);
    const id=++generation;
    if(!panel.open || document.hidden)return;
    try{
      const response=await fetch('/api/performance',{cache:'no-store',signal:AbortSignal.timeout(8000)});
      if(!response.ok)throw Error();
      const data=await response.json();
      if(panel.open && id===generation)renderStats(data);
    }catch{
      if(id===generation)refreshLabel.textContent='Sem atualização. Tentando novamente…';
    }finally{
      if(panel.open && id===generation)timer=setTimeout(sample,5000);
    }
  }
  panel.onclose=()=>{generation++;clearTimeout(timer);};
  document.addEventListener('visibilitychange',sample);
  byId('server-open').onclick=()=>{panel.showModal();sample();};
}
