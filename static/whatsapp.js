// Shares the dashboard's camera picker and CSRF-protected JSON transport.
if (admin) {
  const dialog=byId('wa-dialog'), picker=byId('wa-group'), output=byId('wa-result');
  const qr=byId('wa-qr'), form=byId('wa-form');
  const states={stopped:'Desconectado',starting:'Abrindo WhatsApp Web…',qr:'Escaneie o código no celular',
    syncing:'Sincronizando…',ready:'Conectado',retry:'Reconectando…',lost:'Conexão perdida',
    stopping:'Encerrando…',expired:'Vínculo expirado',error:'Falha ao abrir o WhatsApp. Confira o instalador.'};
  let data=null, timer, revision=0, sending=false;
  function select(){
    const route=data.routes.find(r=>r.chat===picker.value && r.matches);
    form.hidden=!picker.value;
    if(form.hidden)return;
    cameraPicker(byId('wa-cameras'),route?.ids||[]);
    for(const el of byId('wa-events').querySelectorAll('input:not([id])'))
      el.checked=route?route.events.includes(el.value):true;
    for(const key of ['enabled','photos','offline'])byId('wa-'+key).checked=!!route?.[key];
  }
  function renderWhatsApp(next,action){
    const change=JSON.stringify(data?.groups)!==JSON.stringify(next.groups);
    data=next;
    byId('wa-state').textContent=states[data.state]||'Aguardando…';
    byId('wa-connect').hidden=data.active;
    byId('wa-disconnect').hidden=!data.active && data.state!=='retry';
    qr.hidden=!data.qr;
    if(!data.qr)qr.removeAttribute('src');
    else if(qr.dataset.rev!==String(data.qr)||!qr.hasAttribute('src')){
      qr.dataset.rev=data.qr;
      qr.src='/api/whatsapp/qr?v='+data.qr;
    }
    byId('wa-config').hidden=data.state!=='ready';
    const list=byId('wa-routes');
    list.replaceChildren();
    for(const r of data.routes){
      const row=document.createElement('div'), label=document.createElement('span');
      const state=!r.enabled?'Inativo':r.matches?'Ativo':'Sem vínculo';
      label.textContent=[r.name,state,r.status].filter(Boolean).join(' · ');
      row.append(label);
      if(r.matches){
        const edit=document.createElement('button');
        edit.textContent='Editar';
        edit.onclick=()=>{picker.value=r.chat;select();};
        row.append(edit);
      }
      const del=document.createElement('button');
      del.className='secondary';
      del.textContent='Remover';
      del.onclick=()=>{if(confirm('Remover os alertas para '+r.name+'?'))update('delete',{id:r.id});};
      row.append(del);
      list.append(row);
    }
    if(change||action==='delete'||action==='save'){
      const old=picker.value;
      picker.replaceChildren(new Option(data.groups.length?'Escolha um grupo':'Nenhum grupo disponível',''),
        ...data.groups.map(g=>new Option(g.name,g.id)));
      if(data.groups.some(g=>g.id===old))picker.value=old;
      select();
    }
  }
  async function update(action='',params={}){
    if(sending)return;
    clearTimeout(timer);
    const seq=++revision;
    if(action){sending=true;output.textContent='Aguarde…';}
    try{
      let next;
      if(action)next=await post('/api/whatsapp',{action,...params});
      else{
        const response=await fetch('/api/whatsapp',{cache:'no-store'});
        next=await response.json();
        if(!response.ok)throw Error(next.error||'Falha ao consultar WhatsApp.');
      }
      if(seq!==revision || !dialog.open)return;
      renderWhatsApp(next,action);
      if(action)output.textContent=({save:'Grupo salvo.',delete:'Destino removido.',test:'Teste enviado.',
        disconnect:'Confira no celular e remova o dispositivo se ainda estiver vinculado.'})[action]||'';
    }catch(e){if(seq===revision)output.textContent=e.message;}
    finally{
      if(action)sending=false;
      if(dialog.open && (seq===revision||action))timer=setTimeout(()=>update(),data?.state==='ready'?6000:2000);
    }
  }
  byId('whatsapp').onclick=()=>{
    data=null;
    picker.replaceChildren();
    byId('wa-config').hidden=true;
    byId('wa-routes').replaceChildren();
    output.textContent='';
    dialog.showModal();
    update();
  };
  dialog.onclose=()=>{revision++;clearTimeout(timer);qr.removeAttribute('src');qr.hidden=true;};
  picker.onchange=select;
  byId('wa-connect').onclick=()=>update('connect');
  byId('wa-refresh').onclick=()=>update('refresh');
  byId('wa-disconnect').onclick=()=>{
    if(confirm('Desconectar o WhatsApp e desativar todos os grupos?'))update('disconnect');
  };
  byId('wa-test').onclick=()=>{
    if(confirm('Enviar uma mensagem real de teste para '+picker.selectedOptions[0].text+'?'))
      update('test',{chat:picker.value});
  };
  form.onsubmit=e=>{
    e.preventDefault();
    const ids=[...byId('wa-cameras').querySelectorAll('.pick-camera:checked')].map(c=>Number(c.value));
    const events=[...byId('wa-events').querySelectorAll('input:not([id]):checked')].map(c=>c.value);
    const photos=byId('wa-photos').checked, enabled=byId('wa-enabled').checked;
    if(enabled && !confirm('Ativar alertas '+(photos?'com fotos ':'')+'para '+picker.selectedOptions[0].text+'?'))return;
    update('save',{ids,events,photos,enabled,offline:byId('wa-offline').checked,chat:picker.value});
  };
}
