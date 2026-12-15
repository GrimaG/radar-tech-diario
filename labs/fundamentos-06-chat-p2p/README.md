# Chat TCP P2P: peers independentes

> **Status da edição:** laboratório integrado novo, disponibilizado para estudo. A execução Docker end-to-end ainda não foi realizada; os outputs abaixo são esperados, não resultados medidos. Use somente em ambiente local.

Instale [Docker Compose](https://docs.docker.com/compose/install/); apenas [Python sockets](https://docs.python.org/3/library/socket.html), struct e threading da biblioteca padrão. Dois peers executam o mesmo binário, mas em containers independentes com endereços próprios; cada processo mantém um listener e envia conexões ao outro. A rede Docker não simula NAT real, e este laboratório não implementa WebRTC/ICE/STUN/TURN. A diferença é fundamental: não há servidor intermediário de mensagens, mas este TCP direto exige conectividade.

1. peer.py: framing com comprimento de quatro bytes em network byte order; recv_exact evita truncamento de mensagens; cada conexão recebe um ACK após validação.
2. compose.yaml: alice e bob ficam aguardando; use docker compose exec para enviar mensagens a partir de cada container.
```bash
docker compose config
docker compose up -d --build
docker compose exec alice python peer.py send bob "ola Bob"
docker compose exec bob python peer.py send alice "ola Alice"
docker compose logs alice bob
docker compose stop bob
docker compose exec alice python peer.py send bob "falha esperada"
docker compose start bob
docker compose exec alice python peer.py send bob "reconectado"
docker compose down
```
Esperado: ACK nas duas direções; logs do receptor mostram origem e mensagem; após parar bob, o envio termina com erro não zero e timeout limitado. Limites: sem TLS, autenticação, persistência, deduplicação ou entrega offline; a confirmação prova recebimento em memória, não durabilidade. Threads são limitadas pelo semáforo e cada socket tem timeout. Em Internet real, signaling e ICE negociam endereços; WebRTC DataChannel usa DTLS/SCTP e TURN pode retransmitir.
