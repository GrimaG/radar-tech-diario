---
title: "Chat P2P: sockets TCP, protocolo de mensagens, NAT e WebRTC"
description: "Crie uma conversa direta entre dois processos e entenda como levar o modelo para navegadores e redes diferentes."
category: "Fundamentos"
date: "2026-12-15"
minutes: 6
tags: ["P2P","TCP","Sockets","WebRTC","Redes","Sistemas Distribuídos","Python"]
cover: "/images/fundamentos-06-chat-p2p-cover.svg"
coverAlt: "TCP direto no laboratório e negociação WebRTC com signaling, ICE, STUN e TURN."
foundationOrder: 6
draft: false
reviewed: true
---

## Laboratório TCP P2P em dois containers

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


### Código completo, arquivo por arquivo

[Abra o projeto no GitHub](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-06-chat-p2p). Na raiz do clone, execute `cd labs/fundamentos-06-chat-p2p` antes dos comandos acima.

- [Dockerfile](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-06-chat-p2p/Dockerfile)
- [compose.yaml](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-06-chat-p2p/compose.yaml)
- [peer.py](https://github.com/GrimaG/radar-tech-diario/blob/main/labs/fundamentos-06-chat-p2p/peer.py)

---

## Fundamentos e exemplos complementares


## 1. O que significa peer-to-peer?

Em um chat centralizado, os clientes enviam mensagens a um servidor que as encaminha. Em um chat P2P, os participantes podem estabelecer uma conexão para trocar dados diretamente. Isso não significa ausência de servidores: descoberta, autenticação, sinalização e até retransmissão podem depender de infraestrutura auxiliar.

Vamos começar com dois processos na mesma máquina. O objetivo é entender como a conexão transporta bytes, como delimitar mensagens e por que o modelo precisa de mecanismos adicionais quando atravessa a internet.

![TCP direto no laboratório e negociação WebRTC com signaling, ICE, STUN e TURN.](/radar-tech-diario/images/fundamentos-06-chat-p2p-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://developer.mozilla.org/en-US/docs/Web/API/WebRTC_API/Using_data_channels). Não é uma figura oficial.*

## 2. TCP, UDP e enquadramento

TCP fornece um fluxo de bytes ordenado e confiável enquanto a conexão estiver operacional. Não preserva fronteiras de mensagens. Uma chamada sendall com cem bytes pode ser lida em partes; duas mensagens podem chegar juntas em uma leitura. É responsabilidade da aplicação estabelecer framing: delimitadores, tamanho prefixado ou formato de protocolo.

UDP trabalha com datagramas e não oferece por si só as mesmas garantias de entrega ou ordem. Protocolos podem construir confiabilidade sobre UDP. WebRTC utiliza uma pilha própria para transporte de mídia e dados.

## 3. Ambiente e instalação

Instale [Python 3.11+](https://www.python.org/downloads/). Usaremos [socket](https://docs.python.org/3/library/socket.html), [struct](https://docs.python.org/3/library/struct.html), e argparse, todos módulos padrão. Não instale socket via pip. Não há dependências externas.

Crie um arquivo peer.py. O laboratório utiliza apenas 127.0.0.1, sem expor portas à internet. Não transmite dados sensíveis: este exemplo TCP não inclui autenticação nem criptografia.

## 4. Laboratório: chat com tamanho prefixado

```python
import socket, struct, argparse

LIMIT=4096

def receive_exact(sock,n):
    parts=bytearray()
    while len(parts)<n:
        chunk=sock.recv(n-len(parts))
        if not chunk:
            raise EOFError("conexao encerrada")
        parts.extend(chunk)
    return bytes(parts)

def send_message(sock,text):
    payload=text.encode("utf-8")
    if len(payload)>LIMIT:
        raise ValueError("mensagem muito grande")
    sock.sendall(struct.pack("!I",len(payload))+payload)

def receive_message(sock):
    n=struct.unpack("!I",receive_exact(sock,4))[0]
    if n>LIMIT:
        raise ValueError("tamanho invalido")
    return receive_exact(sock,n).decode("utf-8")

def conversation(sock,first):
    sock.settimeout(120)
    try:
        while True:
            if first:
                text=input("voce: ")
                send_message(sock,text)
                if text=="/quit":
                    break
            else:
                text=receive_message(sock)
                print("peer:",text)
                if text=="/quit":
                    break
            first=not first
    except (EOFError,OSError,ValueError) as e:
        print("conversa encerrada:",e)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["listen","connect"])
    args=parser.parse_args()
    if args.mode=="listen":
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(("127.0.0.1",9090))
            listener.listen(1)
            print("aguardando peer em 127.0.0.1:9090")
            conn,_=listener.accept()
            with conn:
                conversation(conn,False)
    else:
        with socket.create_connection(("127.0.0.1",9090),timeout=5) as conn:
            conversation(conn,True)

if __name__=="__main__":
    main()
```

Abra dois terminais na pasta onde salvou peer.py:

```bash
# Terminal A
python3 peer.py listen
# Terminal B (execute depois de A estar aguardando)
python3 peer.py connect
```

Windows: use py -3 no lugar de python3. No terminal B digite Olá; A imprime a mensagem e pode responder. Digite /quit quando for sua vez para encerrar. O chat alterna turnos propositalmente; não é full-duplex na interface. Para permitir digitação e recebimento simultâneos, use uma thread leitora ou I/O assíncrono, com coordenação de encerramento.

O cabeçalho contém quatro bytes representando um inteiro sem sinal em ordem de rede. receive_exact reúne os bytes necessários, mesmo que cheguem fragmentados. A validação do tamanho ocorre antes de ler o corpo, evitando aceitar uma alocação arbitrariamente grande indicada pelo peer. Um protocolo de produção também trata timeouts, valida UTF-8, autentica mensagens e aplica limites de taxa.

## 5. Por que funciona localmente e pode falhar na internet?

NAT traduz endereços e portas entre redes privadas e públicas. Firewalls e CGNAT podem impedir que uma conexão de entrada chegue ao dispositivo. Conhecer o endereço de outro peer nem sempre basta.

WebRTC resolve parte desse desafio usando ICE, que coleta e testa candidatos de conectividade. STUN ajuda a descobrir endereços mapeados externamente. TURN retransmite o tráfego quando uma rota direta não é viável. Uma camada de sinalização troca a oferta, resposta e candidatos; WebRTC não define uma única tecnologia para essa sinalização. Assim, um chat P2P pode precisar de relay e ainda usar uma arquitetura orientada a peers.

RTCDataChannel é a interface de dados dos navegadores e oferece transporte criptografado com DTLS. A criptografia do canal não prova sozinha que o outro peer é a pessoa esperada; vincule a sinalização a uma identidade autenticada. Para grupos grandes, uma malha completa exige até N(N-1)/2 conexões, tornando outras topologias mais atraentes.

Para começar no navegador, não precisa instalar uma biblioteca JavaScript: use as APIs nativas e o guia [MDN — WebRTC data channels](https://developer.mozilla.org/en-US/docs/Web/API/WebRTC_API/Using_data_channels). Para um ambiente de testes local com relay, veja [coturn](https://github.com/coturn/coturn); configure credenciais e limites antes de expor qualquer serviço.

## Exercícios

1. Teste uma mensagem de exatamente 4096 bytes e outra acima do limite.
2. Use socket.socketpair em um teste local para enviar cabeçalho e corpo em fragmentos e confirmar receive_exact.
3. Implemente recebimento simultâneo usando uma thread e defina um protocolo de encerramento.
4. Desenhe sinalização WebRTC entre dois navegadores, distinguindo o servidor de sinalização, STUN e TURN.
5. Defina como os peers autenticam identidades e como protegem mensagens armazenadas.

## Nota de validação

Framing de mensagem fragmentada e rejeição de tamanho acima do limite verificados em teste local com socketpair; a conversa interativa e WebRTC não foram executados. Os exemplos representam laboratórios locais, não validação de sistemas de produção.

## Referências

- [Python — socket](https://docs.python.org/3/library/socket.html)
- [Python — Socket Programming HOWTO](https://docs.python.org/3/howto/sockets.html)
- [MDN — WebRTC Data Channels](https://developer.mozilla.org/en-US/docs/Web/API/WebRTC_API/Using_data_channels)
- [RFC 8445 — ICE](https://www.rfc-editor.org/rfc/rfc8445)
- [RFC 8656 — TURN](https://www.rfc-editor.org/rfc/rfc8656)

Pré-requisito: [Sistemas distribuídos](/radar-tech-diario/artigos/fundamentos-04-sistemas-distribuidos/).
