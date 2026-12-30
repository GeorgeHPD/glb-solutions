const {test}=require('node:test');
const assert=require('node:assert/strict');
const {groups,send}=require('./bridge.cjs');
const room={id:{_serialized:'test@g.us'},name:'Exemplo',isGroup:true};
test('only writable groups',async()=>{
  const result=await groups({getChats:async()=>[room,{...room,isReadOnly:true},{isGroup:false}]});
  assert.deepEqual(result,[{id:'test@g.us',name:'Exemplo'}]);
});
test('restrict account and destination, attach only explicit images',async()=>{
  let calls=[];
  const client={info:{wid:{_serialized:'abc'}},sendMessage:async(...args)=>calls.push(args)};
  const allowed=new Set(['test@g.us']);
  const cmd={group:'test@g.us',account:'abc',text:'Teste'};
  await assert.rejects(send(client,{...cmd,account:'other'},allowed));
  await assert.rejects(send(client,{...cmd,group:'other@g.us'},allowed));
  await send(client,cmd,allowed);
  await send(client,{...cmd,photo:'ZmFrZQ=='},allowed);
  assert.equal(calls.length,2);
  assert.equal(calls[0][1],'Teste');
  assert.equal(calls[1][1].mimetype,'image/jpeg');
  assert.equal(calls[1][2].caption,'Teste');
});
