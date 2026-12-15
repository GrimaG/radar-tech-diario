---
title: "Sistemas distribuídos: falhas parciais, consistência, replicação e retries"
description: "Aprenda a raciocinar sobre sistemas com vários nós e construa um cliente resiliente a falhas transitórias."
category: "Fundamentos"
date: "2026-12-15"
minutes: 6
tags: ["Sistemas Distribuídos","CAP","Resiliência","Idempotência","Cloud","Arquitetura","Python"]
cover: "/images/fundamentos-04-sistemas-distribuidos-cover.svg"
coverAlt: "Client, load balancer, serviços, partial failure e distinção entre replicação e particionamento."
foundationOrder: 4
draft: false
reviewed: true
---

## 1. Por que distribuir?

Um sistema distribuído possui componentes que executam em processos ou máquinas diferentes e cooperam por troca de mensagens. Separar serviços permite escalar partes de forma independente e isolar algumas falhas, mas introduz latência, redes instáveis e estados que não são observados simultaneamente.

Uma chamada local geralmente retorna um valor ou lança uma exceção. Em uma chamada remota, o cliente pode receber timeout mesmo se o servidor concluiu a operação. Esse é o problema das falhas parciais: um componente continua funcionando enquanto outro não consegue comunicar-se com ele.

![Client, load balancer, serviços, partial failure e distinção entre replicação e particionamento.](/radar-tech-diario/images/fundamentos-04-sistemas-distribuidos-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/). Não é uma figura oficial.*

## 2. Replicação e particionamento

Replicação cria cópias de um mesmo conjunto de dados, aumentando tolerância a certas falhas e capacidade de leitura. Particionamento divide os dados entre nós: por exemplo, o hash do customer_id escolhe um shard. Um shard pode, por sua vez, ser replicado.

A replicação síncrona espera a confirmação exigida pelo protocolo antes de reconhecer uma escrita; a assíncrona permite que réplicas fiquem atrasadas. Considere um cliente que atualiza o endereço em um nó líder e lê imediatamente uma réplica atrasada. A leitura pode devolver o endereço antigo. Read-your-writes é a garantia de que o cliente observa suas próprias escritas; não é automaticamente oferecida por toda arquitetura replicada.

O teorema CAP trata da impossibilidade de garantir simultaneamente consistência linearizável e disponibilidade no sentido formal durante uma partição de rede. Não é simplesmente "escolha dois de três" para toda operação em qualquer momento. Em condições normais há também decisões de latência e consistência. Um sistema pode adotar políticas diferentes para saldo e catálogo de produtos.

## 3. Ambiente e instalação

Instale [Python 3.11+](https://www.python.org/downloads/). Usaremos time, random, [urllib.request](https://docs.python.org/3/library/urllib.request.html), [urllib.error](https://docs.python.org/3/library/urllib.error.html), [http.server](https://docs.python.org/3/library/http.server.html) e threading, todos padrão, sem pip. O servidor ficará apenas no loopback; http.server não é adequado para produção.

```bash
mkdir distributed-lab
cd distributed-lab
# Salve o código como lab.py
python3 lab.py
```

No Windows use py -3 lab.py, se necessário.

## 4. Laboratório: timeout, backoff e retry

```python
import random, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread, Lock
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

class Handler(BaseHTTPRequestHandler):
    calls = 0
    lock = Lock()

    def do_GET(self):
        with Handler.lock:
            Handler.calls += 1
            attempt = Handler.calls
        status = 503 if attempt < 3 else 200
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b"ok" if status == 200 else b"retry")

def get_with_retry(url, budget=3.0, attempts=4):
    deadline = time.monotonic()+budget
    last = None
    for i in range(attempts):
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            break
        try:
            with urlopen(url,timeout=min(0.5,remaining)) as r:
                return r.read()
        except HTTPError as e:
            status = e.code
            e.close()
            if status not in (502,503,504):
                raise
            last = e
        except (URLError,TimeoutError) as e:
            last = e
        if i+1 < attempts:
            wait = min(random.uniform(0,min(0.1*2**i,0.5)),
                       max(0,deadline-time.monotonic()))
            time.sleep(wait)
    raise RuntimeError("retry budget exhausted") from last

with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
    worker = Thread(target=server.serve_forever,daemon=True)
    worker.start()
    try:
        host,port = server.server_address
        assert get_with_retry(f"http://{host}:{port}/")==b"ok"
        assert Handler.calls==3
        print("sucesso na terceira tentativa")
    finally:
        server.shutdown()
        worker.join()
```

A saída esperada contém duas respostas 503 e uma 200 no log do servidor, seguida de "sucesso na terceira tentativa". A porta zero pede ao sistema operacional uma porta livre.

## 5. Por que cada mecanismo existe?

Timeout limita quanto tempo uma tentativa fica aguardando. Retry recupera algumas falhas transitórias, mas multiplica a carga. Backoff exponencial aumenta o intervalo entre tentativas. Jitter randomiza o intervalo para reduzir sincronização entre clientes. O orçamento global controla quanto tempo o cliente decide dedicar a novas tentativas. No exemplo, o timeout de urllib é de operações de socket, não um deadline absoluto de toda a transferência; DNS, múltiplas leituras e outras fases podem exceder o orçamento. Uma biblioteca de produção deve permitir deadline ponta a ponta.

O cliente repete apenas GET, cujo efeito pretendido é seguro. Em operações que alteram estado, utilize idempotência e reconciliação. Não repita erros de validação nem falhas permanentes indiscriminadamente. Em produção, respeite Retry-After quando aplicável, use limites por dependência e evite repetir em todas as camadas.

Se três serviços encadeados fizerem até três tentativas cada, uma operação pode produzir até 27 chamadas ao último serviço. Circuit breakers interrompem temporariamente chamadas a uma dependência degradada; bulkheads isolam pools de recursos. Essas medidas são complementares a timeouts.

## 6. Consenso e observabilidade

Um protocolo como Raft ajuda nós a concordarem sobre uma sequência de operações apesar de certas falhas, sob hipóteses explícitas. Consenso não é o mesmo que um lock distribuído improvisado; tampouco resolve toda chamada externa. Leia o artigo de Raft para entender eleição de líder, termos e replicação de log.

Em produção, propague correlation IDs e traces entre serviços. Meça latência p95/p99, taxa de timeout, taxa de retry, saturação de pools, lag de replicação e erro por dependência. Não use IDs de cada requisição como dimensões de métricas agregadas sem considerar cardinalidade.

## Exercícios

1. Faça o servidor sempre devolver 503 e confirme que o cliente termina com erro após tentativas limitadas.
2. Troque o status por 400. Confirme que a chamada não é repetida.
3. Desenhe uma topologia com três réplicas e uma partição que isola o líder.
4. Modele um POST cujo servidor confirma a escrita e perde a resposta. Explique por que retry simples não é suficiente.

## Nota de validação

GET local com duas respostas 503 e uma 200 reproduzido em teste equivalente. Os exemplos representam laboratórios locais, não validação de sistemas de produção.

## Referências

- [AWS — timeouts, retries e backoff com jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)
- [Raft — artigo original](https://raft.github.io/raft.pdf)
- [CAP — artigo de Eric Brewer](https://www.infoq.com/articles/cap-twelve-years-later-how-the-rules-have-changed/)
- [Python — urllib.request](https://docs.python.org/3/library/urllib.request.html)

Veja [Idempotência](/radar-tech-diario/artigos/fundamentos-03-idempotencia/) e [Arquitetura de eventos da Netflix](/radar-tech-diario/artigos/fundamentos-05-netflix-eventos/).
