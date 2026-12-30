# Acesso remoto opcional

O instalador atende a rede local. O administrador da rede decide como permitir acesso de fora. Não exponha o gravador ou a porta do painel diretamente na internet. O painel não tem autenticação de dois fatores.

## Rede privada ou túnel SSH

Use uma VPN privada com acesso ao IP do Ubuntu ou, em um computador com acesso SSH, substitua os dados abaixo.

```bash
ssh -N -L 127.0.0.1:8876:127.0.0.1:8766 USUARIO@IP_DO_UBUNTU
```

Com o terminal aberto, use https://127.0.0.1:8876 se o instalador exibiu um endereço HTTPS. Confira o certificado pelo terminal do Ubuntu com `openssl x509 -in data/server.pem -noout -fingerprint -sha256` na pasta do projeto. Se o instalador ficou somente no endereço HTTP local, use http://127.0.0.1:8876. O túnel dá acesso equivalente ao servidor local, inclusive para o primeiro cadastro. Proteja as contas SSH.

## Domínio e proxy administrado pelo operador

Crie o administrador localmente primeiro. Somente se você administra um proxy reverso no mesmo Ubuntu, defina `MONITOR_DOMAIN=painel.example.org` em `/etc/monitoramento-inteligente.env`, preserve as outras variáveis e reinicie com `sudo systemctl restart monitoramento-inteligente`. Substitua o domínio pelo seu.

O proxy deve terminar HTTPS com certificado válido, preservar o Host, substituir os cabeçalhos encaminhados, definir X-Forwarded-Proto como https e conectar em loopback. Se o instalador habilitou HTTPS, use https://127.0.0.1:8766 como destino, confie explicitamente no certificado público data/server.pem e renove a confiança quando ele mudar. Não copie a chave privada. Caso a instalação seja somente local HTTP, use http://127.0.0.1:8766 como destino. Desative o buffer do vídeo no proxy. Restrinja o acesso aos clientes autorizados e verifique que a API sem sessão responde 401.
