---
title: "Sistemas distribuídos: falhas parciais, consistência, replicação e retries"
description: "Aprenda a raciocinar sobre sistemas com vários nós e construa um cliente resiliente a falhas transitórias."
category: "Fundamentos"
date: "2026-12-15"
minutes: 17
tags: ["Sistemas Distribuídos","CAP","Resiliência","Idempotência","Cloud","Arquitetura","Python"]
cover: "/images/fundamentos-04-sistemas-distribuidos-cover.svg"
coverAlt: "Client, load balancer, serviços, partial failure e distinção entre replicação e particionamento."
foundationOrder: 4
draft: false
reviewed: false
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

## 5. Por que cada mecanismo existe?

Timeout limita quanto tempo uma tentativa fica aguardando. Retry recupera algumas falhas transitórias, mas multiplica a carga. Backoff exponencial aumenta o intervalo entre tentativas. Jitter randomiza o intervalo para reduzir sincronização entre clientes. O orçamento global controla quanto tempo o cliente decide dedicar a novas tentativas. No exemplo, o timeout de urllib é de operações de socket, não um deadline absoluto de toda a transferência; DNS, múltiplas leituras e outras fases podem exceder o orçamento. Uma biblioteca de produção deve permitir deadline ponta a ponta.

O cliente repete apenas GET, cujo efeito pretendido é seguro. Em operações que alteram estado, utilize idempotência e reconciliação. Não repita erros de validação nem falhas permanentes indiscriminadamente. Em produção, respeite Retry-After quando aplicável, use limites por dependência e evite repetir em todas as camadas.

Se três serviços encadeados fizerem até três tentativas cada, uma operação pode produzir até 27 chamadas ao último serviço. Circuit breakers interrompem temporariamente chamadas a uma dependência degradada; bulkheads isolam pools de recursos. Essas medidas são complementares a timeouts.

## 6. Consenso e observabilidade

Um protocolo como Raft ajuda nós a concordarem sobre uma sequência de operações apesar de certas falhas, sob hipóteses explícitas. Consenso não é o mesmo que um lock distribuído improvisado; tampouco resolve toda chamada externa. Leia o artigo de Raft para entender eleição de líder, termos e replicação de log.

Em produção, propague correlation IDs e traces entre serviços. Meça latência p95/p99, taxa de timeout, taxa de retry, saturação de pools, lag de replicação e erro por dependência. Não use IDs de cada requisição como dimensões de métricas agregadas sem considerar cardinalidade.


## Laboratório prático

> **Validação:** código correspondente ao projeto no GitHub. Execução Docker end-to-end ainda não realizada; outputs esperados, não medidos.

O client consulta /catalog/book através do gateway Nginx, que distribui GET entre worker1 e worker2. Cada processo HTTP informa seu NODE. O client tem budget de 2,5 s, até três tentativas, jitter e circuit breaker após duas falhas lógicas. Este laboratório demonstra falhas parciais, não replicação de banco ou consenso.

### Ambiente e instalação

Instale [Docker](https://docs.docker.com/get-docker/), [Compose](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads). Python e Nginx estão nos containers; urllib, http.server, random e time são módulos padrão. Veja [urllib](https://docs.python.org/3/library/urllib.request.html) e [Nginx upstream](https://nginx.org/en/docs/http/ngx_http_upstream_module.html).

[Projeto completo](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-04-sistemas-distribuidos/)

```bash
git clone https://github.com/GrimaG/radar-tech-diario.git
cd radar-tech-diario/labs/fundamentos-04-sistemas-distribuidos/
```

### Infraestrutura e arquivos do projeto

### `compose.yaml`

```yaml
services:
  worker1:
    build: .
    command: ["python","service.py"]
    environment: {NODE: worker1}
    healthcheck:
      test: ["CMD","python","-c","import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 3s
      timeout: 3s
      retries: 10
  worker2:
    build: .
    command: ["python","service.py"]
    environment: {NODE: worker2}
    healthcheck:
      test: ["CMD","python","-c","import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 3s
      timeout: 3s
      retries: 10
  gateway:
    image: nginx:1.27-alpine
    ports: ["127.0.0.1:8080:80"]
    volumes: ["./nginx.conf:/etc/nginx/conf.d/default.conf:ro"]
    depends_on:
      worker1: {condition: service_healthy}
      worker2: {condition: service_healthy}
  client:
    build: .
    command: ["python","client.py"]
    profiles: ["tools"]
```

### `Dockerfile`

```dockerfile
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY service.py client.py ./
```

### `nginx.conf`

```nginx
upstream catalog {
 server worker1:8000 max_fails=1 fail_timeout=3s;
 server worker2:8000 max_fails=1 fail_timeout=3s;
}
server {
 listen 80;
 location / {
  proxy_pass http://catalog;
  proxy_connect_timeout 1s;
  proxy_read_timeout 1s;
  proxy_next_upstream off;
 }
}
```

### `service.py`

```python
import os,json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=="/health": data={"ok":True}
        elif self.path=="/catalog/book": data={"sku":"book","price_cents":1200,"node":os.environ["NODE"]}
        else:
            self.send_error(404)
            return
        body=json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
ThreadingHTTPServer(("0.0.0.0",8000),Handler).serve_forever()
```

### `client.py`

```python
import json,random,time,urllib.request,urllib.error
class Circuit:
    def __init__(self):
        self.failures=0
        self.until=0
    def fetch(self):
        if time.monotonic()<self.until:
            raise RuntimeError("circuit open")
        deadline=time.monotonic()+2.5
        # O orçamento inclui todos os retries; somente GET seguro.
        for attempt in range(3):
            remaining=deadline-time.monotonic()
            if remaining<=0: break
            try:
                with urllib.request.urlopen("http://gateway/catalog/book",timeout=min(1.1,remaining)) as r:
                    data=json.load(r)
                    assert data["sku"]=="book" and data["price_cents"]==1200
                    self.failures=0
                    self.until=0
                    return data
            except urllib.error.HTTPError as e:
                if e.code not in (502,503,504): raise
                print("retry",attempt,e.code)
            except OSError as e: print("network",e)
            time.sleep(random.uniform(0,min(.15*2**attempt,max(0,deadline-time.monotonic()))))
        self.failures+=1
        if self.failures>=2: self.until=time.monotonic()+3
        raise RuntimeError("retry budget exhausted")
c=Circuit()
for i in range(40):
    try: print(i,c.fetch())
    except RuntimeError as e: print(i,e)
    time.sleep(.5)
```

### Execução, outputs e falhas

Terminal A:
```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f worker1 worker2 gateway
```
Terminal B: execute `docker compose run --rm client` para manter o mesmo processo ativo durante a demonstração. Ele realiza 40 chamadas lógicas e deve mostrar sku=book, price_cents=1200 e o nó que respondeu.

Terminal C, enquanto B está executando:
```bash
docker compose stop worker1
# observe a continuidade pelo outro nó
docker compose stop worker2
# observe retries, circuit open e falhas rápidas
docker compose start worker1 worker2
```
O circuit breaker deve voltar a tentar após cooldown; o processo não deve ser reiniciado no meio. Os tempos e códigos dependem do momento da falha. Se Nginx mantiver IP antigo após recriação, reinicie gateway. O timeout urllib é de socket, não deadline absoluto em todas as fases. Somente GET é repetido. Encerre com `docker compose down`.

## Exercícios

- Execute com os dois workers e compare os nomes dos nós retornados.
- Pare um worker, depois ambos, e observe retries e abertura do circuito; restaure um worker antes de o client terminar.
- Adicione instrumentação de latência por tentativa e um teste automatizado de budget.
- Compare comportamento de GET e POST idempotente.

## Referências

- [AWS — timeouts, retries e backoff com jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)
- [Raft — artigo original](https://raft.github.io/raft.pdf)
- [CAP — artigo de Eric Brewer](https://www.infoq.com/articles/cap-twelve-years-later-how-the-rules-have-changed/)
- [Python — urllib.request](https://docs.python.org/3/library/urllib.request.html)

Veja [Idempotência](/radar-tech-diario/artigos/fundamentos-03-idempotencia/) e [Arquitetura de eventos da Netflix](/radar-tech-diario/artigos/fundamentos-05-netflix-eventos/).
