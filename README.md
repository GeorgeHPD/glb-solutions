<div align="center">

# GLB Solutions

**Monitoramento de câmeras com análise local e alertas no Telegram e WhatsApp experimental**

[Instalar no Ubuntu](#instalar) · [Configurar câmeras](#cameras) · [Usar o Ollama](#ollama) · [Telegram](#telegram) · [WhatsApp](#whatsapp) · [Atualizações](#atualizações) · [Licença](LICENSE.md)

![Painel do GLB Solutions com câmera da sala, detecção de postura, grupos e histórico de eventos](docs/painel.png)

*Prévia do painel com cena ilustrativa e eventos fictícios.*

</div>

Acompanhe câmeras USB, IP e canais de DVR pelo navegador. Organize as câmeras por local, desenhe áreas sobre o vídeo e escolha quem recebe os alertas de cada câmera.

| Onde usar | O que configurar |
| --- | --- |
| Sala e quarto | **Postura e queda** com revisão opcional pelo Ollama |
| Portão e calçada | **Área pessoa** com horário, permanência e pausa semanal |
| Garagem | **Área veículo** por vaga e identificação visual opcional |
| Monitor dedicado | **Monitoramento sequencial** com grupos, intervalo e contornos opcionais |

> [!IMPORTANT]
> Os alertas são experimentais. Uma queda pode passar despercebida e uma ação cotidiana pode gerar um aviso. Confira a situação diretamente. Mantenha supervisão humana e outros meios de pedir ajuda.

<a id="instalar"></a>

## Instalar no Ubuntu 24.04 ou 26.04 LTS · x86_64

### 1. Cole este bloco no terminal do Ubuntu

Use uma conta comum com sudo, internet e systemd. Não precisa de conta GitHub. Para uma instalação nova use uma pasta vazia. O instalador usa Python 3.12. No Ubuntu 26.04 ele obtém uma cópia isolada por meio do uv na pasta do projeto, sem substituir o Python do sistema.

```bash
sudo apt-get update && sudo apt-get install -y git ca-certificates &&
git clone https://github.com/GeorgeHPD/glb-solutions.git "$HOME/glb-solutions" &&
cd "$HOME/glb-solutions" && bash instalar.sh
```

Aguarde o download dos modelos e os testes. Se a instalação for interrompida, retome com `cd "$HOME/glb-solutions" && bash instalar.sh`. Não apague a pasta. O serviço inicia com o Ubuntu.

### 2. Abra o endereço exibido pelo instalador

Na mesma rede, acesse **https://IP_DO_UBUNTU:8766**. Use o endereço impresso no fim da instalação. O certificado local é autoassinado. Confira se a impressão digital SHA-256 exibida no navegador coincide com a do terminal antes de confiar no certificado. Se for diferente, interrompa o acesso.

Digite o código de instalação exibido no terminal e crie o usuário administrador e a senha no navegador (mínimo de oito caracteres). O código só é necessário para o primeiro cadastro pela rede. Se perdeu o código, consulte `cat "$HOME/glb-solutions/data/setup-code"` no servidor antes de criar a conta.

O instalador detecta o IPv4 privado da rota padrão. Para escolher outra interface ou refazer o certificado após mudança de endereço, execute `MONITOR_LAN=IP_PRIVADO bash instalar.sh` na pasta original. Mantenha o endereço reservado no roteador. Execute o instalador novamente antes de o certificado de um ano expirar. Sem IP privado, o painel fica restrito a http://127.0.0.1:8766 no próprio servidor.

O instalador não abre o firewall nem altera o roteador. Se houver firewall, permita a porta TCP 8766 apenas para os clientes autorizados da rede. Para acesso remoto veja [HTTPS e acesso externo](HTTPS.md).

### 3. Configure suas câmeras

A câmera 1 começa em simulação. Confira os eventos, configure as fontes e inicie cada câmera real. Use a simulação para testar quedas. Para operação contínua, prefira câmeras IP ou USB conectadas ao servidor.

<a id="cameras"></a>

## Testar o painel

A Câmera 1 inicia em simulação. Um alerta aparece periodicamente em Eventos recentes. Selecione outra posição na lateral para editar o nome e a fonte. Salve e clique em Iniciar câmera. As posições podem funcionar simultaneamente. Parar encerra a análise daquela fonte. A escolha de iniciar ou parar é restaurada na próxima execução.

Selecione **Câmera USB conectada** para listar dispositivos do sistema e do navegador. A lista é atualizada a cada cinco segundos. O botão **Detectar câmeras USB** solicita a permissão do navegador para listar suas webcams. Escolha pelo nome e pela origem indicada, salve e inicie a câmera.

Webcams do navegador exigem localhost ou HTTPS. O navegador envia quadros ao servidor para análise e a aba precisa permanecer aberta durante a transmissão. Câmeras do sistema são capturadas pela máquina que executa o servidor.

## Tema e desempenho

Na barra lateral, escolha **Claro**, **Escuro** ou **Sistema**. A preferência fica salva no navegador e vale também para a tela de login.

Administradores podem abrir **Desempenho do servidor**. O painel consulta o servidor a cada cinco segundos enquanto estiver visível. Mostra CPU, RAM, disco, temperatura quando disponível, tempo ligado, resolução, FPS processados por câmera e filas de envio. Os indicadores do Ollama separam quedas e veículos e resumem as últimas 100 consultas de cada tipo desde a inicialização. A revisão de quedas usa uma fila curta e descarta tarefas que aguardaram mais de dez segundos antes de iniciar.

Sem espectadores, a câmera gera prévias JPEG a cada meio segundo. A análise continua na frequência normal e os alertas visuais usam o quadro do evento. Ao abrir a transmissão, a câmera retoma a codificação de cada quadro processado.

O **Top 5** ordena os processos visíveis pelo uso de CPU durante um segundo. A porcentagem considera todos os núcleos. Processos muito breves ou restritos podem faltar. A RAM residente inclui memória compartilhada. O painel não coleta argumentos de execução.

**Volume de dados** mostra o espaço usado dividido pela capacidade do sistema de arquivos que contém os dados. No Linux, o painel tenta localizar os discos associados usando `lsblk`, inclusive em volumes LVM. Um SSD de 1 TB decimal tem aproximadamente 931 GiB. O volume montado pode ser menor. A porcentagem inclui os demais arquivos desse volume. Para conferir no Ubuntu, dentro da pasta do projeto, execute `df -h data` e `lsblk -o NAME,TYPE,SIZE,MOUNTPOINTS`.

## Grupos, agenda e monitoramento sequencial

Em **Grupos**, escolha um grupo ou **Novo grupo**, informe o nome, marque as câmeras e salve. Desmarque câmeras para deixá-las soltas. Mover de outro grupo pede confirmação. **Desagrupar** mantém as câmeras. A lixeira ao lado de cada câmera remove o cadastro após confirmação e preserva o histórico e as gravações no DVR.

Na configuração da câmera, abra **Agenda da câmera**. A opção **Pausar alertas de rua semanalmente** é individual por câmera e canal. A sugestão Feira, sexta-feira das 04h às 17h, vem desativada. Ao ativar e salvar, o horário local do servidor controla a pausa. Verifique o fuso com `timedatectl`. Um horário final anterior ao inicial abrange a madrugada seguinte. Durante a pausa, a câmera mantém o vídeo, sem alertas de pessoas, veículos ou registro de passagens. Piscinas e câmeras no modo Postura e queda continuam com a análise ativa.

Para usar em um monitor, abra **Monitoramento sequencial**, marque grupos ou câmeras e escolha de 3 a 3600 segundos por imagem. O padrão é 30. As câmeras selecionadas e o intervalo ficam salvos por usuário no navegador. Confira a seleção após alterar grupos. Câmeras sem vídeo são puladas. Use **Áreas** para mostrar ou ocultar os contornos. A rotação só muda a imagem em exibição e preserva as análises em segundo plano. Use as setas, **Pausar**, **Retomar** e **Sair da sequência**. Se o navegador recusar a tela cheia, o painel ocupa a aba. A sessão de login continua com limite de 12 horas.

## Áreas e alertas

As duas primeiras posições começam em **Áreas**. As duas seguintes começam em **Postura e queda**. Para desenhar, selecione a regra Áreas e salve a configuração. Cada câmera ou canal mantém até 32 contornos independentes. Os anteriores são preservados. A primeira área pessoa usa o quadro inteiro até ser ajustada.

- Clique em **＋ Área**, escolha um tipo, dê um nome único e desenhe de 3 a 64 pontos em ordem. O último se liga ao primeiro. Arraste os pontos e toque nas linhas para inserir novos pontos. Escolha **Salvar área**. Para editar ou remover, selecione a área por nome. Mantenha ao menos uma área. Se quiser monitorar apenas a piscina, adicione a piscina antes de remover a área padrão.
- **Pessoa** usa o centro da base da caixa da pessoa. O alerta visual começa na entrada e o histórico considera o tempo de permanência. Um contador separado acompanha cada contorno. O sistema não identifica indivíduos.
- **Veículo** acompanha uma vaga por contorno. A proximidade pode gerar alerta pelos dois lados, inclusive fora das áreas de pessoa. Movimento na imagem pode indicar possível interação. A câmera não comprova contato físico.
- **Piscina** é um recurso experimental. Contorne a superfície da água. O painel alerta para presença no contorno, deslocamento rápido para baixo que pode indicar queda ou perda da detecção após presença. O horário de rua e a permanência não se aplicam. Reflexos, saltos, oclusões e pessoas sobrepostas podem gerar falsos alarmes e omissões. **Não detecta afogamento e não substitui supervisão direta e contínua.** Consulte as [orientações de prevenção do CDC](https://www.cdc.gov/drowning/prevention/index.html). Não simule acidentes na água.
- **Postura e queda** segue uma pessoa com base no tronco e nas pernas. Possíveis quedas geram alertas.

<a id="ollama"></a>

## IA local com Ollama

O painel básico funciona sem o Ollama. Para habilitar a análise visual, instale o [Ollama para Linux](https://ollama.com/download/linux) na mesma máquina do serviço. Confira os modelos disponíveis com `ollama list`. Se faltar o modelo de visão, execute

```bash
ollama pull gemma3:4b
```

### Revisão de quedas

1. Selecione uma câmera real e abra **Configuração da câmera → Postura e queda**.
2. Em **Nível de revisão de quedas com o Ollama**, escolha o nível por câmera. Salve a configuração e inicie a câmera. Para usar apenas na sala, selecione **Médio** nela e **Desligado** nas demais. A IA de veículos tem controle independente.
3. Confira o cartão **Monitoramento**. Quando o modelo está disponível, aparece **Ollama · aguardando movimento**. A simulação não consulta o Ollama.
4. Para receber a imagem, ative **Anexar foto** no destino do Telegram. O filtro de quedas inclui os avisos da IA.

| Nível | Intervalo mínimo entre consultas por câmera | Limite por quadro da revisão |
|---|---:|---:|
| Desligado | Sem consultas de queda | — |
| Baixo | 30 s | 256 × 192 |
| Médio | 15 s | 320 × 240 |
| Alto | 6 s | 416 × 312 |

As consultas dependem de indícios de queda. Cada revisão compara quatro quadros. Níveis menores podem perder detalhes ou deixar de revisar episódios próximos. A configuração anterior é preservada como Alto ou Desligado. Os níveis não alteram a frequência do detector de postura nem a qualidade da captura do alerta.

O detector de postura avisa imediatamente ao atingir seus critérios. Se houver indícios de descida sem alerta, a revisão compara quatro quadros reduzidos, em ordem temporal. O painel gera **Possível queda · IA local** se o modelo indicar pessoa, descida abrupta e término no chão sem sinalizar dúvida. O resultado pode chegar com atraso. A foto corresponde ao final da sequência analisada.

O servidor envia os quadros pela [API local do Ollama](https://docs.ollama.com/api/generate) em `127.0.0.1:11434`. Só uma revisão de queda é executada por vez. Se o modelo estiver ocupado ou indisponível, a análise de postura continua. Uma revisão inconclusiva não cancela alertas. Para interromper o uso do Ollama nessa câmera, desmarque a opção e salve.

| O painel mostra | O que conferir |
| --- | --- |
| **Instale gemma3:4b** | Confira o nome exato em `ollama list` no servidor. |
| **Ollama indisponível** | Confira `systemctl status ollama` e `curl http://127.0.0.1:11434/api/tags`. |
| **Ollama ocupado** | Verifique a memória e os modelos carregados com `ollama ps`. Experimente uma câmera por vez. |
| **Inconclusivo** | Confira se o chão e o corpo inteiro ficam visíveis, inclusive perto do sofá. |

> [!TIP]
> Valide o enquadramento com atividades normais e use gravações de teste para avaliar o detector. Evite provocar quedas reais. A simulação do painel permite verificar a interface sem disparar mensagens no Telegram.

## Enquadramento e veículos

1. Em **Enquadramento**, ajuste a proporção exibida. A escolha fica neste navegador por posição, fonte e canal.
2. Para as áreas de pessoa e veículo, defina horário e permanência em **Configuração da câmera**. Horas iguais cobrem o dia inteiro.
3. Contorne o veículo incluindo seu centro. A indicação muda para **Veículo monitorado** após 2 segundos de detecção estável. A ausência por mais de 1,25 segundo suspende os alertas daquela vaga.
4. Se mudar o enquadramento físico da câmera, revise as áreas.
5. Ative **Registrar passagens na área pessoa** para registrar veículos em movimento. A aba **Veículos** mostra passagens e interações da câmera selecionada. A limpeza de registros após 30 dias ocorre na inicialização e ao registrar passagens.
6. Para estimar marca, modelo e cor, instale o [Ollama](https://ollama.com/download/linux) no servidor e execute `ollama pull gemma3:4b`. Ative a opção de IA na câmera. O servidor usa a API local em `127.0.0.1:11434` para analisar um recorte do veículo estacionado por área ou em movimento na área pessoa. A opção ativa o registro de passagens. O processamento é assíncrono e pode exigir bastante memória e CPU. O tipo básico continua disponível sem Ollama. A estimativa pode errar ou chegar depois do alerta.
7. Na área de veículo, a pessoa precisa permanecer perto do veículo sem deslocamento significativo dos pés pelo tempo configurado. Comece com 3 segundos e ajuste conforme o movimento da rua. Uma passagem breve pode continuar gerando um alerta independente na área de pessoa. Proximidade não comprova contato.

## DVR Intelbras MHDX

O leitor RTSP usa TCP por padrão e mantém apenas o quadro mais recente para análise. Quadros com grandes faixas de verde saturado são descartados por uma heurística. Se persistirem por 1,5 segundo, o leitor reabre a conexão. As novas tentativas aguardam 1, 2, 4, 8 e depois 10 segundos entre falhas. O histórico registra a interrupção e a recuperação. Durante a interrupção não há detecção. Se as falhas persistirem, experimente o fluxo Extra e compare com a imagem no próprio gravador.

Em **Configuração da câmera**, selecione o canal uma vez. No MHDX 1208, use um canal disponível de 1 a 8. O formulário aceita até 128 para outros modelos. O painel mostra apenas o canal selecionado. Para ver dois canais ao mesmo tempo, use **Adicionar câmera → Usar DVR de…** e indique o outro canal. O servidor copia os dados de conexão sem devolver a senha ao navegador. Mudanças posteriores de senha devem ser aplicadas em cada posição. Cada canal mantém os dois desenhos quando você alterna na mesma posição. Um canal novo começa com a área pessoa no quadro inteiro.

Selecione **DVR Intelbras MHDX** e informe o IP local do gravador, a porta RTSP (normalmente 554), a conta do DVR e o canal. Configure uma posição para cada canal desejado. A opção Principal usa subtype=0 e Extra usa subtype=1. O painel utiliza o caminho RTSP /cam/realmonitor com o canal escolhido. O painel mostra a resolução recebida. Em **Qualidade do painel**, escolha a compressão JPEG para o navegador. A prévia tem largura de até 960 pixels. O aplicativo não muda resolução, taxa de quadros, codec ou gravação do DVR. Consulte o [manual do MHDX](https://backend.intelbras.com/sites/default/files/2025-01/Manual_MHDX_1204_1208_1216_01-25_site%201%20%281%29.pdf).

O servidor precisa alcançar o DVR pela rede. Se você usa somente o acesso Intelbras Cloud, verifique o modelo e a disponibilidade do IP local e da conta do gravador. O acesso pela nuvem precisa de uma integração específica e ainda não é suportado. Para acesso entre redes, use uma VPN. [Documentação HTTP/RTSP Intelbras](https://botminio.apps.intelbras.com.br/dvr/HTTP_API_V3_59_Intelbras.pdf)

## Câmeras IP via RTSP

No aplicativo Tapo, crie uma conta de câmera nas configurações avançadas. No painel, selecione Câmera IP / RTSP, informe o IP, a conta da câmera e a senha. A busca ONVIF procura dispositivos na rede local do servidor. Se a descoberta não retornar resultados, informe o IP manualmente. O fluxo padrão usa a porta 554 e o caminho stream1. Use stream2 para qualidade reduzida.

O servidor e as câmeras precisam ter conectividade na rede local. A configuração usa RTSP para vídeo e descoberta ONVIF para localizar endereços. [Guia da TP-Link](https://www.tp-link.com/br/support/faq/2680/)

## Escutar a câmera

Na câmera IP ou no canal de DVR ao vivo, clique em **Ouvir câmera**. O som começa desligado e para ao clicar em **Silenciar**, mudar de câmera ou entrar no monitoramento sequencial. Administradores e visualizadores autenticados podem ouvir. O painel não grava áudio nem abre o microfone do computador. A função é de escuta, sem envio de voz ao alto-falante da câmera.

É preciso que o canal RTSP escolhido ofereça áudio e permita uma conexão adicional. Se o DVR enviar apenas vídeo, confira o microfone, as permissões e a opção de áudio do fluxo principal ou extra no gravador. Pode haver atraso em relação ao vídeo. O recurso não se aplica à simulação nem às webcams USB.

## Telegram

Para receber fotos de todos os alertas de uma câmera, selecione a câmera, escolha **Todos os alertas**, marque **Anexar foto** e ative o destino. Para habilitar imagens em vários destinos existentes, use **Ativar fotos nos destinos ativos**. Confira quem receberá as imagens antes de confirmar. A ação preserva as câmeras e os tipos de ocorrência de cada destino.

Em **Eventos**, administradores podem abrir **Ver captura** e conferir o resultado do envio durante a sessão do servidor. O quadro corresponde à confirmação do alerta, após o tempo de permanência configurado para a área. Mudanças comuns de postura e avisos de conexão não geram foto. Alertas distintos da mesma área podem ter fotos diferentes mesmo com menos de 30 segundos de intervalo.

Os avisos são opcionais e vêm desativados. Entre como administrador e abra **Telegram**.

1. Clique em **Novo destino** e dê um nome à conversa. Para criar o bot, envie `/newbot` ao [BotFather](https://t.me/BotFather). Informe um nome e um usuário único terminado em `bot`. Cole o token apenas no painel. Também é possível usar o bot de um destino salvo. Cada destino guarda sua própria cópia do token.
2. Abra **Obter o ID pelo Telegram** e escolha o tipo de destino. O código é de uso único e vale dez minutos. Nunca envie o token no chat.
   - **Grupo** — adicione seu bot e permita que publique. Envie o comando mostrado trocando SeuBot pelo usuário real. Um grupo com cinco pessoas precisa de um único destino.
   - **Canal** — dê ao bot a permissão de administrador para publicar. Publique o código no canal e apague a postagem após localizar.
   - **Conversa privada** — cada pessoa precisa iniciar o bot e enviar o código da sua conversa. Para cinco pessoas, salve cinco destinos, reutilizando o bot.
3. Clique em **Localizar chat pelo código**. Caso o bot use webhook, outro serviço leia as mensagens ou haja muitas mensagens pendentes, informe o ID numérico manualmente. Clique em **Testar texto** e confira o destino antes de ativar.
4. Marque câmeras ou grupos e escolha as ocorrências. Marque **Ativar alertas neste destino** e clique em **Salvar destino**. Repita para outras conversas. Para interromper os envios a uma delas, desmarque a ativação e salve.

Uma câmera pode avisar vários destinos. Marcar um grupo seleciona as câmeras atuais. Ao mudar uma câmera de grupo ou trocar o canal do DVR, revise os destinos, pois o vínculo acompanha o cadastro da câmera. Destinos de versões anteriores mantêm a seleção de todas as câmeras atuais e futuras até que você desmarque essa opção.

Para verificar a imagem antes de salvar, marque **Anexar foto**, escolha uma câmera real ao vivo entre as selecionadas e use **Enviar foto de teste**. Confirme a câmera e o chat. O botão **Testar texto** envia apenas texto. O teste de foto compartilha o quadro atual mesmo com o destino inativo. Para receber fotos dos próximos alertas, salve com **Ativar alertas neste destino** marcado. Consulte o último resultado ao reabrir o destino.

Ative **Anexar foto** por destino se desejar compartilhar o quadro inteiro do alerta com todos os participantes. Fotos podem incluir pessoas e informações privadas. Simulações não enviam alertas. A fila mantém até 96 entregas em memória e é perdida ao reiniciar. Após falha, tenta novamente em 5, 20 e 60 segundos, com tentativa de envio como arquivo JPEG na terceira tentativa total e só texto na última. Pode haver duplicatas ou perdas. Alterar o destino cancela entregas pendentes para a configuração anterior.

Ative o aviso de conexão para receber uma mensagem após 60 segundos sem vídeo e outra quando a imagem voltar. Aplica-se a DVR, IP e USB do servidor enquanto o serviço estiver ativo. Não detecta desligamento do servidor inteiro.

O servidor grava a configuração cifrada em `data/telegram.enc` com a mesma chave das câmeras. Sem esse arquivo, as variáveis legadas `TELEGRAM_ENABLED=1`, `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` continuam enviando apenas possíveis quedas. Ao salvar pelo painel, a configuração local passa a ter prioridade.

## Atualizações

Ao abrir o painel como administrador, retornar à aba, recuperar a conexão e a cada dois minutos com a página visível, o painel consulta a última versão estável em [Releases](https://github.com/GeorgeHPD/glb-solutions/releases), com cache de 100 segundos. O aviso no canto superior direito permanece mesmo após fechar o pop-up. Clique nele para reabrir a atualização. Durante a sequência, o desenho de áreas ou outro diálogo, o pop-up aguarda o fim da atividade. **Verificar atualizações** força uma consulta. Só a versão do programa e os dados normais de uma conexão web são necessários para consultar o GitHub. Nenhuma imagem ou configuração das câmeras é enviada.

Se houver uma versão nova, clique em **Atualizar agora**. O processo baixa a tag oficial em uma pasta separada, valida a versão, instala dependências e executa testes enquanto o painel atual segue ativo. Na troca, o vídeo é interrompido e as sessões terminam. Se o novo serviço não responder à verificação inicial, o supervisor tenta reativar a versão anterior. Entre novamente para conferir a versão. O modo de desenvolvimento permite consultar versões, sem instalar pelo navegador.

- Antes de atualizar, guarde uma cópia segura de `data/` e da chave indicada adiante. Reverter o código não reverte alterações de dados.
- A pasta `.deploy/active` aponta para a versão em execução após a primeira atualização. As versões ficam em `.deploy/` e ocupam espaço em disco. O diretório original contém o supervisor e o instalador. Mudanças nesses componentes ou em pacotes do sistema podem exigir instruções adicionais nas notas da versão.
- Para atualizar uma instalação antiga, mantenha a pasta, a conta do serviço e a chave. Não clone por cima de uma instalação existente.

### Diagnóstico do servidor

```bash
sudo systemctl status monitoramento-inteligente --no-pager
sudo journalctl -u monitoramento-inteligente -n 40 --no-pager
```

Para interromper ou retomar, use `sudo systemctl stop monitoramento-inteligente` ou `sudo systemctl start monitoramento-inteligente`.

<a id="whatsapp"></a>

## WhatsApp · Beta

> [!WARNING]
> O [whatsapp-web.js](https://github.com/wwebjs/whatsapp-web.js) é um cliente não oficial. O vínculo pode parar de funcionar e o WhatsApp pode bloquear o número. Use um número dedicado e mantenha outro canal de alerta. O servidor vinculado passa a ter acesso à sessão da conta.

A auditoria de dependências desta versão sinalizou sete alertas de gravidade alta na árvore do Puppeteer, ligados a `extract-zip` e `zod`. O instalador omite dependências opcionais e scripts de instalação. O conector usa Chrome já instalado com o protocolo CDP. Essas medidas não corrigem os pacotes sinalizados. Se você não aceitar esse risco, mantenha o conector desativado e use apenas Telegram.

A integração vem desligada. No Ubuntu x86_64, instale o [Google Chrome estável para Linux](https://www.google.com/chrome/) pelo pacote oficial .deb. Depois de atualizar o painel, execute com o mesmo usuário que instalou o serviço. O script instala Node.js e npm se necessário e prepara o conector na versão ativa.

```bash
cd "$HOME/glb-solutions" &&
if [ -d .deploy/active ]; then cd .deploy/active; fi &&
bash instalar-whatsapp.sh
```

1. Entre como administrador e abra **WhatsApp · Beta → Vincular por QR Code**.
2. No celular, abra **Dispositivos conectados → Conectar dispositivo** e escaneie o código na sua tela. Não compartilhe o QR Code.
3. Selecione um grupo existente, marque as câmeras e os tipos de evento. **Testar texto** pede confirmação e envia uma mensagem real.
4. Ative fotos se todos os participantes puderem receber imagens da câmera. Marque **Ativar alertas neste grupo** e salve. Repita para cada grupo. Os destinos do Telegram são independentes.
5. Use **Desconectar** para suspender os grupos. Confirme a remoção do dispositivo também no celular.

O conector usa um navegador sem janela, com perfil privado em `~/.local/share/glb-solutions/`. Não copie nem compartilhe essa pasta. A sessão é retomada ao reiniciar o serviço após um vínculo bem-sucedido. Após falha temporária, há até quatro tentativas automáticas de reconexão. Se o vínculo expirar, volte ao painel. A fila é mantida em memória e pode perder ou duplicar mensagens. Uma mensagem enviada ao WhatsApp não confirma leitura pelos participantes.

## Administração e backup

Em **Usuários**, escolha o perfil no cadastro ou altere o de outra conta. Mudanças encerram as sessões da conta alterada. Administradores têm acesso total. Rebaixe outro administrador antes de revogar seu acesso.

Em **Backup e restauração**, salve o arquivo cifrado e guarde a chave `~/.config/monitoramento-inteligente/cameras.key` do usuário do serviço separadamente. A restauração exige a chave original, substitui câmeras, grupos, horários e destinos do Telegram e do WhatsApp e reinicia o monitoramento. Confira e reative os destinos. Contas, sessão do WhatsApp, integração GitHub e históricos ficam fora do backup.

## Acesso externo

Para acesso fora da rede, prefira VPN ou túnel SSH. Não encaminhe a porta 8766 nem portas do gravador para a internet. Consulte [Acesso remoto](HTTPS.md).

## Histórico e dados locais

O painel exibe mudanças de postura sustentadas, início e parada das câmeras, possíveis quedas e retorno à postura vertical. As abas Eventos e Veículos acompanham a câmera selecionada, sem filtros manuais. O histórico guarda os 200 eventos mais recentes em `data/events.json`. A hora corresponde ao relógio do servidor. O sistema não grava vídeo.

Cada alerta visual real com imagem disponível salva uma captura cifrada em `data/captures/`, mesmo sem destino externo. Apenas administradores podem consultá-la no painel, por até 24 horas ou até o evento sair do histórico de 200 registros. A limpeza periódica roda a cada dez minutos com o servidor ativo. Essa expiração não afeta downloads, backups ou imagens já enviadas aos grupos.

As senhas de câmeras são cifradas com Fernet ao salvar. A primeira inicialização migra o arquivo anterior. A chave fica em `~/.config/monitoramento-inteligente/cameras.key` na conta que executa o programa. Guarde uma cópia segura da chave separada do backup de `data/`. A chave original é necessária para restaurar as câmeras. A proteção não cobre cópias anteriores, o acesso à conta do sistema ou a memória do serviço. Endereços e nomes ficam na configuração local. Em instalação nova, configure tudo do zero.

O login usa hashes scrypt em `data/accounts.sqlite`. A configuração antiga `DASHBOARD_PASSWORD` foi substituída pelo cadastro local. O primeiro acesso local cria o primeiro administrador. Em **Usuários**, consulte as contas e seus perfis, crie usuários ou revogue o acesso deles. Visualizadores podem navegar pelos grupos e usar o monitoramento sequencial. Eles veem todas as câmeras, eventos e veículos e não podem configurar ou iniciar câmeras. Cada conta pode manter quatro sessões de até 12 horas. Reiniciar o serviço encerra as sessões. Use **Sair** em computadores compartilhados.

O diretório `data/`, arquivos de ambiente, chaves e modelos estão excluídos do Git. Evite colocar segredos no código ou usar `git add -f`. Use uma conta de DVR limitada à visualização e mantenha a rede de câmeras privada.

## Sugestões e erros

O administrador configura uma vez o envio no painel **Sugestões**. Use um [token fine-grained](https://github.com/settings/personal-access-tokens/new) de uma conta com acesso ao repositório GeorgeHPD/glb-solutions, limitado a esse repositório e a Issues com leitura e escrita. A credencial é cifrada no servidor. Qualquer usuário autenticado pode publicar pelo formulário usando a identidade dessa conta. As publicações são públicas. Não envie informações pessoais ou credenciais.

## Limitações da detecção

Em **Postura e queda**, um segundo modelo precisa detectar uma pessoa na posição do tronco em duas análises distintas. Com pouca luz, contraste baixo ou sobreposição a um veículo, são necessárias três confirmações e maior confiança. O rastreamento pode continuar por até 2,2 segundos durante uma perda breve de confirmação. Isso pode atrasar ou impedir a identificação, principalmente perto de veículos. A contagem de veículos é uma estimativa por quadro. “Nenhuma pessoa detectada” indica que o modelo não encontrou uma pessoa no quadro. Isso não garante que o ambiente esteja vazio. “Postura incerta” indica uma possível presença sem informações suficientes para avaliar a postura. O sistema não identifica quem é a pessoa. Quadros sem detecção não geram eventos repetidos.

O painel estima as posturas em pé, andando, sentado e deitado a partir dos pontos do corpo e do movimento dos pés. A regra experimental de queda procura uma descida rápida a partir da postura vertical e pelo menos 0,7 segundo de evidências de tronco baixo, horizontal ou diagonal. O caso diagonal exige maior deslocamento. A postura em pé precisa estar estável antes da descida. Outra regra experimental acompanha uma pessoa já sentada ou deitada. Se os ombros e o quadril descem juntos em pouco tempo e permanecem baixos por pelo menos 0,65 segundo, o sistema pode avisar mesmo com o tronco vertical. Essa regra considera o quadril no quinto inferior do quadro ao iniciar a confirmação. Depende do enquadramento, pode perder quedas mais distantes e pode confundir uma descida voluntária ao chão com queda. O retorno à altura anterior durante um segundo permite um novo alerta. Isso não comprova que a pessoa esteja bem. Uma pessoa já deitada pode ser classificada como deitada sem gerar um alerta de queda. Imagens muito escuras ou claras suspendem a análise.

O modelo analisa uma pessoa por quadro. Pessoas parcialmente ocultas, quedas fora do campo de visão e ângulos desfavoráveis podem impedir a detecção. Deitar ou sentar rapidamente pode gerar falsos alertas. A simulação valida o fluxo de eventos, sem medir a precisão do modelo. Faça testes supervisionados com a câmera posicionada e ajuste o enquadramento. Este protótipo não substitui um sistema de emergência.

## Execução manual para desenvolvimento

Use Python 3.12 e as bibliotecas de vídeo do sistema. Para o Ubuntu 26.04 prefira o instalador acima. Na pasta do projeto:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

No Windows, use `py -3.12 -m venv .venv`, ative com `.venv\Scripts\Activate.ps1` e execute os dois últimos comandos. Abra http://127.0.0.1:8766.

## Publicação oficial e uso do código

A publicação de atualizações fica com os mantenedores do repositório oficial. Uma alteração em outra cópia não muda as instalações. O canal estável usa publicações GitHub Releases com tag `vMAJOR.MINOR.PATCH` e o mesmo número, sem o prefixo v, no arquivo `VERSION`. Consulte os [termos de uso](LICENSE.md).

---

**GLB Solutions** · © George Luiz Batista · [Licença de uso](LICENSE.md) · [Versões oficiais](https://github.com/GeorgeHPD/glb-solutions/releases)
