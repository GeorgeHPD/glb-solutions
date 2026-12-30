'use strict';
const { Client, LocalAuth, MessageMedia } = require('whatsapp-web.js');
const QRCode = require('qrcode');
const readline = require('node:readline');

async function groups(client) {
  const chats = await client.getChats();
  return chats.filter(c => c.isGroup && !c.isReadOnly && c.id._serialized.endsWith('@g.us'))
    .map(c => ({id:c.id._serialized, name:c.name || 'Grupo sem nome'}))
    .sort((a,b)=>a.name.localeCompare(b.name,'pt-BR'));
}

async function send(client, command, allowed) {
  if (!allowed.has(command.group) || command.account !== client.info.wid._serialized)
    throw Error('Invalid destination');
  const options = {sendSeen:false, linkPreview:false};
  const body = command.photo
    ? new MessageMedia('image/jpeg',command.photo,'alerta.jpg')
    : command.text;
  if (command.photo) options.caption=command.text;
  const message=await client.sendMessage(command.group,body,options);
  if (!message) throw Error('No receipt');
}

function start() {
  const client = new Client({
    authStrategy: new LocalAuth({dataPath:process.argv[2]}),
    webVersionCache: {type:'none'},
    deviceName:'GLB Solutions', qrMaxRetries:6,
    puppeteer:{protocol:"cdp",headless:true,executablePath:process.argv[3]}
  });
  const output = data=>process.stdout.write(JSON.stringify(data)+'\n');
  let closing=false, ready=false, revision=0, allowed=new Set();
  async function stop(reason, logout=false) {
    if(closing)return;
    closing=true;
    output({state:reason});
    setTimeout(()=>process.exit(1),8000).unref();
    try{
      if(logout && ready) await client.logout();
      else await client.destroy();
    }catch{process.exit(1);}
    process.exit(0);
  }
  async function refresh(){
    const list=await groups(client);
    if(closing)return;
    allowed=new Set(list.map(g=>g.id));
    output({state:'ready',account:client.info.wid._serialized,groups:list});
  }
  client.on('qr',async value=>{
    const rev=++revision;
    ready=false;
    const code=await QRCode.toBuffer(value,{width:320,margin:4});
    if(!closing && rev===revision)output({state:'qr',qr:code.toString('base64')});
  });
  client.on('authenticated',()=>{revision++;output({state:'syncing'});});
  client.on('ready',async()=>{
    ready=true;
    try{await refresh();}catch{stop('error');}
  });
  client.on('auth_failure',()=>stop('expired'));
  client.on('disconnected',reason=>stop(reason==='LOGOUT'?'expired':'lost'));
  process.on('SIGTERM',()=>stop('stopped'));
  process.on('uncaughtException',()=>stop('error'));
  process.on('unhandledRejection',()=>stop('error'));
  const input=readline.createInterface({input:process.stdin,terminal:false});
  input.on('close',()=>stop('stopped'));
  input.on('line',async line=>{
    let cmd;
    try{
      cmd=JSON.parse(line);
      if(cmd.action==='stop')return stop('stopped',true);
      if(!ready || closing)throw Error();
      if(cmd.action==='refresh')await refresh();
      else if(cmd.action==='send')await send(client,cmd,allowed);
      else throw Error();
      output({reply:cmd.id,ok:true});
    }catch{if(cmd)output({reply:cmd.id,ok:false});}
  });
  client.initialize().catch(()=>stop('error'));
}

module.exports={groups,send};
if(require.main===module)start();
