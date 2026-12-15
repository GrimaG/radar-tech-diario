---
title: "Chat P2P: sockets TCP, protocolo de mensagens, NAT e WebRTC"
description: "Crie uma conversa direta entre dois processos e entenda como levar o modelo para navegadores e redes diferentes."
category: "Fundamentos"
date: "2026-12-15"
minutes: 14
tags: ["P2P","TCP","Sockets","WebRTC","Redes","Sistemas Distribuídos","Python"]
cover: "/images/fundamentos-06-chat-p2p-cover.svg"
coverAlt: "TCP direto no laboratório e negociação WebRTC com signaling, ICE, STUN e TURN."
foundationOrder: 6
draft: false
reviewed: false
---


## 1. O que significa peer-to-peer?

Em um chat centralizado, os clientes enviam mensagens a um servidor que as encaminha. Em um chat P2P, os participantes podem estabelecer uma conexão para trocar dados diretamente. Isso não significa ausência de servidores: descoberta, autenticação, sinalização e até retransmissão podem depender de infraestrutura auxiliar.

Vamos começar com dois processos na mesma máquina. O objetivo é entender como a conexão transporta bytes, como delimitar mensagens e por que o modelo precisa de mecanismos adicionais quando atravessa a internet.

![TCP direto no laboratório e negociação WebRTC com signaling, ICE, STUN e TURN.](/radar-tech-diario/images/fundamentos-06-chat-p2p-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://developer.mozilla.org/en-US/docs/Web/API/WebRTC_API/Using_data_channels). Não é uma figura oficial.*

## 2. TCP, UDP e enquadramento

TCP fornece um fluxo de bytes ordenado e confiável enquanto a conexão estiver operacional. Não preserva fronteiras de mensagens. Uma chamada sendall com cem bytes pode ser lida em partes; duas mensagens podem chegar juntas em uma leitura. É responsabilidade da aplicação estabelecer framing: delimitadores, tamanho prefixado ou formato de protocolo.

UDP trabalha com datagramas e não oferece por si só as mesmas garantias de entrega ou ordem. Protocolos podem construir confiabilidade sobre UDP. WebRTC utiliza uma pilha própria para transporte de mídia e dados.

## 5. Por que funciona localmente e pode falhar na internet?

NAT traduz endereços e portas entre redes privadas e públicas. Firewalls e CGNAT podem impedir que uma conexão de entrada chegue ao dispositivo. Conhecer o endereço de outro peer nem sempre basta.

WebRTC resolve parte desse desafio usando ICE, que coleta e testa candidatos de conectividade. STUN ajuda a descobrir endereços mapeados externamente. TURN retransmite o tráfego quando uma rota direta não é viável. Uma camada de sinalização troca a oferta, resposta e candidatos; WebRTC não define uma única tecnologia para essa sinalização. Assim, um chat P2P pode precisar de relay e ainda usar uma arquitetura orientada a peers.

RTCDataChannel é a interface de dados dos navegadores e oferece transporte criptografado com DTLS. A criptografia do canal não prova sozinha que o outro peer é a pessoa esperada; vincule a sinalização a uma identidade autenticada. Para grupos grandes, uma malha completa exige até N(N-1)/2 conexões, tornando outras topologias mais atraentes.



## Laboratório prático — dois peers TCP independentes

> **Validação:** os arquivos abaixo são do projeto no GitHub; a execução Docker end-to-end ainda não foi realizada. Outputs esperados, não medidos.

Alice e Bob são containers independentes, cada um com listener TCP na porta 9000. O comando send cria uma conexão real a partir do container de origem. O protocolo usa comprimento de quatro bytes em network byte order, payload JSON e ACK. Não há servidor central para encaminhar mensagens. A rede Docker fornece DNS e conectividade local; não implementa NAT traversal nem WebRTC.

```text
alice:9000 <--- conexão TCP direta ---> bob:9000
  send -> frame JSON -> receive -> ACK
  cada peer tem listener e cliente independentes
```

### Ambiente e instalação

Instale [Docker](https://docs.docker.com/get-docker/), [Docker Compose v2](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads). O Dockerfile fornece Python; socket, struct, threading e json fazem parte da biblioteca padrão, sem pip. Veja [socket](https://docs.python.org/3/library/socket.html), [struct](https://docs.python.org/3/library/struct.html) e [threading](https://docs.python.org/3/library/threading.html). [Projeto no GitHub](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-06-chat-p2p).

```bash
git clone https://github.com/GrimaG/radar-tech-diario.git
cd radar-tech-diario/labs/fundamentos-06-chat-p2p
```

### Infraestrutura

Cada container executa seu próprio listener e possui endereço independente. Não há portas expostas ao host. O healthcheck tenta estabelecer uma conexão TCP, sem enviar um frame, por isso pode gerar uma mensagem de fechamento nos logs.

### `compose.yaml`

```yaml
services:
  alice:
    build: .
    command: ["listen","alice"]
    healthcheck:
      test: ["CMD","python","-c","import socket; socket.create_connection(('localhost',9000),2).close()"]
      interval: 3s
      timeout: 3s
      retries: 10
  bob:
    build: .
    command: ["listen","bob"]
    healthcheck:
      test: ["CMD","python","-c","import socket; socket.create_connection(('localhost',9000),2).close()"]
      interval: 3s
      timeout: 3s
      retries: 10
```

### `Dockerfile`

```dockerfile
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY peer.py .
ENTRYPOINT ["python","peer.py"]
```

### Protocolo e implementação

A função exact lê até completar o comprimento requerido, já que TCP não preserva fronteiras de mensagens. receive valida o tamanho máximo do frame (65536 bytes, incluindo o JSON) antes de ler seu corpo. O listener limita a 16 conexões simultâneas via semáforo; cada socket tem timeout. O mesmo arquivo é usado como binário por ambos os peers, mas os processos, sockets, memória e endereços são independentes. O comando send é outro processo dentro do container de origem.

### `peer.py`

```python
import socket, struct, sys, threading, json, os
MAX = 65536
def exact(s,n):
    parts=bytearray()
    while len(parts)<n:
        chunk=s.recv(n-len(parts))
        if not chunk: raise EOFError("connection closed")
        parts.extend(chunk)
    return bytes(parts)
def receive(s):
    n=struct.unpack("!I",exact(s,4))[0]
    if n>MAX: raise ValueError("frame too large")
    return json.loads(exact(s,n))
def send(s,obj):
    b=json.dumps(obj).encode()
    if len(b)>MAX: raise ValueError("frame too large")
    s.sendall(struct.pack("!I",len(b))+b)
def listen(name):
    slots=threading.BoundedSemaphore(16)
    def handle(conn):
        try:
            with conn:
                conn.settimeout(5)
                msg=receive(conn)
                if not isinstance(msg,dict) or not isinstance(msg.get("text"),str):
                    raise ValueError("invalid message")
                print(f"{name} received {msg['text']!r} from {msg.get('from')!r}",flush=True)
                send(conn,{"ack":True})
        except (OSError,ValueError,EOFError) as e:
            print(f"connection closed: {e}",flush=True)
        finally:
            slots.release()
    with socket.create_server(("0.0.0.0",9000)) as server:
        while True:
            conn,_=server.accept()
            # Limita conexões concorrentes e evita crescimento ilimitado de threads.
            if slots.acquire(blocking=False):
                threading.Thread(target=handle,args=(conn,),daemon=True).start()
            else: conn.close()
if __name__=="__main__":
    if sys.argv[1]=="listen": listen(sys.argv[2])
    else:
        with socket.create_connection((sys.argv[2],9000),timeout=3) as s:
            s.settimeout(5)
            send(s,{"from":socket.gethostname(),"text":sys.argv[3]})
            assert receive(s)=={"ack":True}
            print("ACK")
```

### Execução em terminais separados

Terminal A:

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f alice bob
```

Terminal B, envie de Alice para Bob:

```bash
docker compose exec alice python peer.py send bob "ola Bob"
```

Terminal C, envie de Bob para Alice:

```bash
docker compose exec bob python peer.py send alice "ola Alice"
```

Cada comando deve imprimir ACK. Nos logs de Bob, a primeira mensagem aparece como recebida; nos logs de Alice, a segunda. O campo from é o hostname do container remetente, não necessariamente o nome amigável do peer. Os dois envios podem ocorrer simultaneamente, pois cada listener trabalha independentemente.

### Falha parcial e recuperação

```bash
docker compose stop bob
docker compose exec alice python peer.py send bob "falha esperada"
docker compose start bob
docker compose ps
docker compose exec alice python peer.py send bob "reconectado"
docker compose logs --tail=30 bob
```

Com Bob parado, a tentativa termina com erro de resolução/conexão ou timeout; após o restart e readiness, o envio deve retornar ACK. A aplicação não guarda mensagens para entrega posterior. Não confunda ACK em memória com confirmação durável.

Finalize com `docker compose down`.

### Trade-offs e extensões

Este laboratório implementa TCP direto, não signaling, ICE, STUN, TURN ou WebRTC DataChannel. Não inclui TLS, autenticação, persistência, deduplicação ou entrega offline. O próximo passo seria separar o protocolo em módulo compartilhado e os entrypoints de listener/client, adicionar IDs de mensagem e testes de fragmentação e falhas, depois construir um laboratório WebRTC distinto quando o objeto de estudo for NAT traversal.

## Exercícios

- Envie mensagens nas duas direções ao mesmo tempo e compare os logs.
- Teste frames truncados e frames acima de 65536 bytes.
- Teste contenção com mais de 16 conexões simultâneas.
- Desenhe uma extensão WebRTC com signaling, STUN e TURN, distinguindo o caminho dos dados.

## Referências

- [Python — socket](https://docs.python.org/3/library/socket.html)
- [Python — Socket Programming HOWTO](https://docs.python.org/3/howto/sockets.html)
- [MDN — WebRTC Data Channels](https://developer.mozilla.org/en-US/docs/Web/API/WebRTC_API/Using_data_channels)
- [RFC 8445 — ICE](https://www.rfc-editor.org/rfc/rfc8445)
- [RFC 8656 — TURN](https://www.rfc-editor.org/rfc/rfc8656)

Pré-requisito: [Sistemas distribuídos](/radar-tech-diario/artigos/fundamentos-04-sistemas-distribuidos/).
